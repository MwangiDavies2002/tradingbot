"""Portfolio combiner engine for the Research Lab.

Executes the signals of several lab strategies (member streams) as one
combined portfolio on a single dataset, with shared risk controls and
per-stream attribution.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from app.quant.lab import families as F
from app.quant.lab import indicators as I
from app.quant.lab import simulation as SIM
from app.quant.lab.metadata import config_fingerprint, dataset_fingerprint

# Families whose signals can be combined by this engine (generic SIM engine,
# no bespoke dataset or execution model).
SUPPORTED_MEMBER_FAMILIES = ("drive_reversal", "custom_condition", "mean_reversion")
# Dedicated gold families with an execution model: their own engines run on the
# connected MT5 XAUUSD M1 cache and contribute engine-executed trades that join
# the same merge/dedup/risk-cap pipeline (they keep their engine's own exits).
GOLD_MEMBER_FAMILIES = ("level_limit_gold", "gold_liquidity_trading_v3")
# Descriptive event studies without an execution model — combining them would
# require inventing fills, so they stay excluded from portfolios.
GOLD_EVENT_STUDY_FAMILIES = ("gold_breakout_reversal", "gold_liquidity_comparison")
ALL_MEMBER_FAMILIES = SUPPORTED_MEMBER_FAMILIES + GOLD_MEMBER_FAMILIES

ENGINE_NAME = "lab"
ENGINE_VERSION = "portfolio-1.0.0"

_RAW_SIGNAL_CAP = 20000


# ---------------------------------------------------------------------------
# Member configs and streams
# ---------------------------------------------------------------------------

def _normalize_member(member: dict) -> dict:
    if not isinstance(member, dict) or not member.get("family"):
        raise ValueError("Each portfolio member must be an object with a 'family' key")
    family = member["family"]
    if family in GOLD_EVENT_STUDY_FAMILIES:
        raise ValueError(
            f"Family '{family}' is a descriptive event study without an execution "
            f"model and cannot be combined in a portfolio. "
            f"Combinable families: {', '.join(ALL_MEMBER_FAMILIES)}"
        )
    if family not in ALL_MEMBER_FAMILIES:
        raise ValueError(
            f"Family '{family}' cannot be combined in a portfolio. "
            f"Combinable families: {', '.join(ALL_MEMBER_FAMILIES)}"
        )
    from app.quant.lab import service as SVC  # local import to avoid cycles

    cfg = SVC.normalize_config(member)
    if family == "mean_reversion":
        from app.quant.lab import mean_reversion_templates as MR
        if not cfg.get("template"):
            cfg["template"] = "bollinger_band"
        tpl = MR.get_mean_reversion_template(cfg["template"])
        merged = dict(tpl.get("default_config") or {})
        merged.update({k: v for k, v in cfg.items() if v is not None})
        cfg = merged
    return cfg


def _member_label(member_cfg: dict, idx: int) -> str:
    name = member_cfg.get("name") or member_cfg.get("experiment_name")
    base = str(name) if name else member_cfg["family"]
    return f"M{idx + 1} {base}"[:60]


def _member_streams(
    member_cfg: dict, timeframe_sec: int, df: pd.DataFrame
) -> tuple[list[dict], list[str]]:
    """Build one signal stream per (member, variant row) pair."""
    built = F.effective_variants(member_cfg, timeframe_sec)
    computed, warns = SIM.compute_series(built["usage"], df)

    headline = member_cfg.get("headline_exit")
    horizons = member_cfg.get("exit_horizons_min") or []
    chosen = headline if headline is not None else (horizons[0] if horizons else "eod")
    sim_cfg = {**member_cfg, "exit_horizons_min": [chosen]}

    streams = []
    for row in built["rows"]:
        row_cfg = {**sim_cfg, "direction": row.get("direction") or member_cfg.get("direction", "long")}
        res = SIM.simulate_variant(df, computed, row["entry_cond"], row_cfg)
        streams.append({
            "row": row,
            "res": res,
            "label": _member_label(member_cfg, len(streams)),
            "member": member_cfg,
            "exit_horizon": chosen,
        })
    return streams, warns


# ---------------------------------------------------------------------------
# Gold member adapters (dedicated engines on the connected MT5 XAUUSD M1 cache)
# ---------------------------------------------------------------------------

def _gold_m1_frame(rates):
    """Mirror the dedicated gold workers' cache → DataFrame preparation."""
    raw = pd.DataFrame(rates)
    raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True)
    raw["volume"] = raw["tick_volume"].astype(float)
    return raw


def _level_limit_gold_trades(member_cfg: dict) -> tuple[list[dict], list[str]]:
    """Run the Gold Level Limit paper engine and return its realized (TP) trades."""
    from dataclasses import fields as dataclass_fields
    from app.api.routes import research_lab as RL
    from app.quant.level_limit_gold import LevelLimitGold, LevelLimitGoldConfig

    config = dict(member_cfg)
    info, rates = RL._read_gold_m1_history(int(config.get("history_bars") or 400000))
    raw = _gold_m1_frame(rates)
    spread = raw["spread"].astype(float) * float(info.point)
    m1 = pd.DataFrame({
        "timestamp": raw["timestamp"],
        "bid": raw["high"].astype(float),
        "ask": raw["low"].astype(float) + spread,
        "high": raw["high"].astype(float),
        "low": raw["low"].astype(float),
    })
    bars = (raw.set_index("timestamp").resample("15min", label="right", closed="right")
            .agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                 close=("close", "last"), volume=("volume", "sum")).dropna().reset_index())
    allowed = {f.name for f in dataclass_fields(LevelLimitGoldConfig)}
    cfg = LevelLimitGoldConfig(
        **{k: v for k, v in config.items() if k in allowed and k != "spread"},
        spread=float(spread.median()))
    log = LevelLimitGold(cfg).run(bars, m1)

    notes: list[str] = []
    trades: list[dict] = []
    if log is None or log.empty:
        return trades, ["Level Limit engine produced no order-log rows"]
    closed = log[log["outcome"] == "tp"]
    counts = log["outcome"].value_counts().to_dict()
    notes.append(
        "Level Limit member: only realized take-profit exits join the portfolio "
        f"(the paper model has no stop-loss); order-log outcomes: "
        + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    )
    for _, r in closed.iterrows():
        entry_ts, exit_ts = r.get("order_time"), r.get("fill_time")
        if entry_ts is None or exit_ts is None or pd.isna(entry_ts) or pd.isna(exit_ts):
            continue
        entry_px = float(r["entry"])
        exit_px = float(r["tp"])
        trades.append({
            "side": "long" if str(r["side"]) == "buy" else "short",
            "entry_ts": entry_ts,        # order placement time (fill time not logged on TP rows)
            "exit_ts": exit_ts,
            "entry_px": entry_px,
            "exit_px": exit_px,
            "exit_reason": "tp",
            "stop_dist": abs(entry_px - exit_px),
            "gross_R": float(r["r_equivalent"]) if r.get("r_equivalent") is not None else 0.0,
        })
    trades.sort(key=lambda t: pd.Timestamp(t["entry_ts"]))
    return trades, notes


def _gold_liquidity_v3_trades(member_cfg: dict) -> tuple[list[dict], list[str]]:
    """Run the pre-registered v3 study and return its baseline-configuration
    chains (first entry mode, first target, no recovery/pyramid) as trades."""
    from app.api.routes import research_lab as RL
    from app.quant.gold_liquidity_trading_v3 import MODE_SPECS, run_study

    config = dict(member_cfg)
    history_bars = int(config.get("history_bars") or 400000)
    info, rates = RL._read_gold_m1_history(history_bars)
    raw = _gold_m1_frame(rates)
    bars = raw.loc[:, ["timestamp", "open", "high", "low", "close", "volume"]].copy()
    first_ts, last_ts = bars["timestamp"].iloc[0], bars["timestamp"].iloc[-1]
    span_days = (last_ts - first_ts).total_seconds() / 86400
    if span_days < 365:
        raise ValueError(
            f"gold_liquidity_trading_v3 member requires at least one year of M1 "
            f"history; the cache holds {span_days:.1f} calendar days")

    # Portfolio membership needs one trade stream per member, so the study runs
    # its baseline pre-registered configuration only. The bootstrap affects
    # uncertainty bands, not trades, and is disabled for runtime.
    targets = [int(t) for t in (config.get("target_pips") or [500])]
    config["target_pips"] = targets[:1]
    config["pyramid_enabled"] = False
    config["recovery_variants"] = []
    config["recovery_depths"] = [0]
    config["bootstrap_replicates"] = 0
    base_mode = MODE_SPECS[0]["key"]
    base_target = targets[0]

    leg_records: list[dict] = []

    def _writer(record: dict) -> None:
        leg_records.append(record)

    run_study(bars, config=config, signal_writer=None, trade_writer=_writer,
              cost_assumptions=None)

    notes = [
        "v3 member: baseline pre-registered configuration only "
        f"(entry mode '{base_mode}', target {base_target} pips, no recovery/"
        "pyramiding; bootstrap off); gross chain R with the portfolio cost "
        "applied per chain"
    ]
    trades: list[dict] = []
    for rec in leg_records:
        sc = rec.get("scenario") or {}
        if (sc.get("mode") != base_mode
                or int(sc.get("target_pips", -1)) != base_target
                or sc.get("pyramiding")
                or sc.get("recovery_variant") != "none"):
            continue
        leg = rec.get("leg") or {}
        if not leg.get("filled"):
            continue
        direction = int(leg["direction"])
        entry_px = float(leg["entry_price"])
        trades.append({
            "side": "long" if direction > 0 else "short",
            "entry_ts": leg["entry_time"],
            "exit_ts": leg["exit_time"],
            "entry_px": entry_px,
            "exit_px": float(leg["exit_price"]),
            "exit_reason": leg["exit_reason"],
            "stop_dist": abs(entry_px - float(leg["stop_price"])),
            "gross_R": float(rec["chain_r"]),
        })
    trades.sort(key=lambda t: pd.Timestamp(t["entry_ts"]))
    return trades, notes


def _gold_member_trades(member_cfg: dict) -> tuple[list[dict], list[str]]:
    if member_cfg["family"] == "level_limit_gold":
        return _level_limit_gold_trades(member_cfg)
    if member_cfg["family"] == "gold_liquidity_trading_v3":
        return _gold_liquidity_v3_trades(member_cfg)
    raise ValueError(f"Family '{member_cfg['family']}' has no portfolio adapter")


# ---------------------------------------------------------------------------
# Signal extraction and portfolio execution
# ---------------------------------------------------------------------------

def _ts(value: Any) -> pd.Timestamp:
    return pd.Timestamp(value)


def _extract_candidates(streams: list[dict]) -> list[dict]:
    """Flatten stream trades into raw signal candidates, preserving origin."""
    candidates = []
    for si, st in enumerate(streams):
        for tr in st["res"].get("trades", []):
            candidates.append({
                "stream_idx": si,
                "stream": st["label"],
                "family": st["member"]["family"],
                "variant": st["row"].get("variant"),
                "key": st["row"].get("key"),
                "multiplier": st["row"].get("multiplier"),
                "side": tr["side"],
                "entry_ts": tr["entry_ts"],
                "exit_ts": tr["exit_ts"],
                "entry_px": tr["entry_px"],
                "exit_px": tr["exit_px"],
                "exit_reason": tr["exit_reason"],
                "stop_dist": tr["stop_dist"],
                "gross_R": tr["gross_R"],
            })
    candidates.sort(key=lambda c: (_ts(c["entry_ts"]), c["stream_idx"]))
    return candidates


def _dup_key(c: dict) -> tuple:
    return (c["side"], str(c["entry_ts"]), round(float(c["entry_px"]), 6), round(float(c["stop_dist"]), 6))


def _in_range(c: dict, start: str | None, end: str | None, tz: str = "Europe/Berlin") -> bool:
    t = _ts(c["entry_ts"])
    if t.tzinfo is not None:
        t = t.tz_convert(tz)
    if start and t.date() < datetime.strptime(str(start), "%Y-%m-%d").date():
        return False
    if end and t.date() > datetime.strptime(str(end), "%Y-%m-%d").date():
        return False
    return True


def _execute(candidates: list[dict], cfg: dict) -> dict:
    risk_pct = float(cfg.get("risk_per_trade_pct", 1.0) or 1.0)
    max_conc = int(cfg.get("max_concurrent_positions", 3) or 3)
    max_risk = float(cfg.get("max_total_risk_pct", 5.0) or 5.0)
    cost_r = float(cfg.get("cost_R_per_trade", 0.0) or 0.0)
    date_start = cfg.get("date_start")
    date_end = cfg.get("date_end")

    skipped = {
        "outside_date_range": 0,
        "duplicate": 0,
        "conflict": 0,
        "max_concurrent_positions": 0,
        "max_total_risk_pct": 0,
    }

    executed: list[dict] = []
    open_pos: list[dict] = []
    seen_dup: set[tuple] = set()
    overlaps = 0
    raw = 0

    for cand in candidates:
        raw += 1
        if not _in_range(cand, date_start, date_end, cfg.get("timezone", "Europe/Berlin")):
            skipped["outside_date_range"] += 1
            continue

        # Realize positions whose exit happened at or before this entry.
        t_entry = _ts(cand["entry_ts"])
        still_open = []
        for p in open_pos:
            if _ts(p["exit_ts"]) <= t_entry:
                executed.append({**p, "status": "closed"})
            else:
                still_open.append(p)
        open_pos = still_open

        k = _dup_key(cand)
        if k in seen_dup or any(_dup_key(p) == k for p in open_pos):
            skipped["duplicate"] += 1
            continue
        if any(p["side"] != cand["side"] for p in open_pos):
            skipped["conflict"] += 1
            continue
        if len(open_pos) >= max_conc:
            skipped["max_concurrent_positions"] += 1
            continue
        exposure = sum(float(p.get("risk_pct", 0.0)) for p in open_pos)
        if exposure + risk_pct > max_risk + 1e-9:
            skipped["max_total_risk_pct"] += 1
            continue

        if open_pos and open_pos[-1]["side"] == cand["side"]:
            overlaps += 1

        seen_dup.add(k)
        open_pos.append({
            "stream": cand["stream"],
            "stream_idx": cand["stream_idx"],
            "family": cand["family"],
            "variant": cand["variant"],
            "key": cand["key"],
            "multiplier": cand["multiplier"],
            "side": cand["side"],
            "entry_ts": cand["entry_ts"],
            "exit_ts": cand["exit_ts"],
            "entry_px": cand["entry_px"],
            "exit_px": cand["exit_px"],
            "exit_reason": cand["exit_reason"],
            "stop_dist": cand["stop_dist"],
            "gross_R": cand["gross_R"],
            "net_R": cand["gross_R"] - cost_r,
            "risk_pct": risk_pct,
            "status": "open",
        })
        if len(executed) >= _RAW_SIGNAL_CAP:
            break
    executed.extend(open_pos)  # positions still open at data end

    return {
        "executed": executed,
        "skipped": skipped,
        "raw_signals": raw,
        "overlapping_entries": overlaps,
        "open_at_end": len(open_pos),
        "risk_per_trade_pct": risk_pct,
        "max_concurrent_positions": max_conc,
        "max_total_risk_pct": max_risk,
        "cost_R_per_trade": cost_r,
        "date_start": date_start,
        "date_end": date_end,
    }


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def _max_dd(curve: list[float]) -> float:
    peak = float("-inf")
    dd = 0.0
    for v in curve:
        peak = max(peak, v)
        dd = min(dd, v - peak)
    return round(dd, 4)


def _portfolio_metrics(executed: list[dict], dataset_desc: dict, timeframe_sec: int) -> dict:
    if not executed:
        return {
            "total_net_R": 0.0, "total_sized_R": 0.0, "trades": 0, "wins": 0,
            "win_rate": 0.0, "profit_factor": 0.0, "expectancy_R": 0.0,
            "sharpe": 0.0, "max_drawdown_R": 0.0, "max_drawdown_sized_R": 0.0,
            "trades_per_week": 0.0, "trades_per_month": 0.0, "monthly": [],
            "equity_curve": [],
        }

    net = [float(t["net_R"]) for t in executed]
    sized = [float(t["net_R"]) * float(t["risk_pct"]) / 100.0 for t in executed]
    wins = [r for r in net if r > 0]
    losses = [r for r in net if r <= 0]
    total_net = sum(net)
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    pf = round(gross_win / gross_loss, 3) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    expectancy = total_net / len(net)

    eq, eqs = [], []
    c = ce = 0.0
    for t in executed:  # executed is exit-ordered by construction
        c += float(t["net_R"])
        eq.append(round(c, 4))
        ce += float(t["net_R"]) * float(t["risk_pct"]) / 100.0
        eqs.append(round(ce, 4))

    tf = _ts(executed[0]["entry_ts"])
    tl = _ts(executed[-1]["exit_ts"])
    span_days = max((tl - tf).total_seconds() / 86400.0, 1.0)
    years = span_days / 365.25
    std = float(np.std(net, ddof=1)) if len(net) > 1 else 0.0
    trades_per_year = len(net) / years if years > 0 else 0.0
    sharpe = round(float(np.mean(net)) / std * np.sqrt(trades_per_year), 3) if std > 0 else 0.0

    monthly: dict[str, dict] = {}
    for t in executed:
        m = _ts(t["exit_ts"]).strftime("%Y-%m")
        b = monthly.setdefault(m, {"month": m, "trades": 0, "net_R": 0.0, "wins": 0})
        b["trades"] += 1
        b["net_R"] = round(b["net_R"] + float(t["net_R"]), 4)
        if float(t["net_R"]) > 0:
            b["wins"] += 1
    monthly_rows = sorted(monthly.values(), key=lambda r: r["month"])

    return {
        "total_net_R": round(total_net, 4),
        "total_sized_R": round(sum(sized), 4),
        "trades": len(net),
        "wins": len(wins),
        "win_rate": round(100.0 * len(wins) / len(net), 1),
        "profit_factor": pf,
        "expectancy_R": round(expectancy, 4),
        "sharpe": sharpe,
        "max_drawdown_R": _max_dd(eq),
        "max_drawdown_sized_R": _max_dd(eqs),
        "trades_per_week": round(len(net) / (span_days / 7.0), 2),
        "trades_per_month": round(len(net) / (span_days / 30.44), 2),
        "monthly": monthly_rows,
        "equity_curve": eq,
        "period": {"start": str(tf), "end": str(tl), "days": round(span_days, 1)},
    }


def _attribution(executed: list[dict], streams: list[dict], skipped: dict, candidates: list[dict]) -> list[dict]:
    by_stream: dict[int, dict] = defaultdict(lambda: {"raw_signals": 0, "executed": 0, "net_R": 0.0, "wins": 0})
    dup_by_stream: dict[int, int] = defaultdict(int)
    executed_keys = {(t["stream_idx"], str(t["entry_ts"]), round(float(t["entry_px"]), 6)) for t in executed}
    for cand in candidates:
        by_stream[cand["stream_idx"]]["raw_signals"] += 1
        sig_key = (cand["stream_idx"], str(cand["entry_ts"]), round(float(cand["entry_px"]), 6))
        if sig_key not in executed_keys:
            dup_by_stream[cand["stream_idx"]] += 1
    for t in executed:
        b = by_stream[t["stream_idx"]]
        b["executed"] += 1
        b["net_R"] = round(b["net_R"] + float(t["net_R"]), 4)
        if float(t["net_R"]) > 0:
            b["wins"] += 1

    rows = []
    for si, st in enumerate(streams):
        b = by_stream.get(si, {"raw_signals": 0, "executed": 0, "net_R": 0.0, "wins": 0})
        trades = b["executed"]
        rows.append({
            "stream": st["label"],
            "family": st["member"]["family"],
            "variant": st["row"].get("variant"),
            "raw_signals": b["raw_signals"],
            "duplicates_skipped": dup_by_stream.get(si, 0),
            "trades": trades,
            "wins": b["wins"],
            "win_rate": round(100.0 * b["wins"] / trades, 1) if trades else 0.0,
            "net_R": b["net_R"],
            "expectancy_R": round(b["net_R"] / trades, 4) if trades else 0.0,
        })
    return rows


# ---------------------------------------------------------------------------
# Results payload
# ---------------------------------------------------------------------------

def _comparison_rows(streams: list[dict], attribution: list[dict]) -> list[dict]:
    rows = []
    for st, att in zip(streams, attribution):
        rows.append({
            "experiment": att["stream"],
            "key": st["row"].get("key") or "portfolio",
            "variant": att["variant"],
            "multiplier": st["row"].get("multiplier"),
            "independent_events_all": att["raw_signals"],
            "independent_events_oos": None,
            "oos_expectancy_R": att["expectancy_R"],
            "oos_pf": None,
            "oos_max_dd_R": None,
            "oos_n": att["trades"],
            "oos_p": None,
            "cost_sensitivity_R": None,
            "evidence_quality": "portfolio member (full sample, combined execution)",
        })
    return rows


def _verdict(metrics: dict, attribution: list[dict]) -> dict:
    net = metrics["total_net_R"]
    pf = metrics["profit_factor"]
    if net > 0 and pf > 1.0:
        outcome = "POSITIVE"
    elif net < 0 or (pf < 1.0 and metrics["trades"] >= 10):
        outcome = "NEGATIVE"
    else:
        outcome = "FLAT"
    best = max(attribution, key=lambda a: a["net_R"]) if attribution else None
    rationale = (
        f"Combined portfolio: {metrics['trades']} executed trades, net {net:+.1f}R, "
        f"PF {pf if pf != float('inf') else 'inf'}, max DD {metrics['max_drawdown_R']:+.1f}R."
    )
    if best and best["trades"]:
        rationale += f" Top contributor: {best['stream']} ({best['net_R']:+.1f}R over {best['trades']} trades)."
    return {"outcome": outcome, "rationale": rationale}


def execute(config: dict, records, timeframe_sec: int, dataset_desc: dict) -> dict:
    cfg = {**config}
    members_in = cfg.pop("members", None)
    if not members_in or not isinstance(members_in, list) or len(members_in) < 2:
        raise ValueError("portfolio_multi requires a 'members' list with at least 2 strategies")

    df, dupes = SIM.prepare_frame(records, cfg.get("timezone", "Europe/Berlin"))
    dataset_desc = {**(dataset_desc or {})}
    bars_fp = dataset_fingerprint(dataset_desc["symbol"], timeframe_sec, records)

    streams: list[dict] = []
    gold_notes: list[str] = []
    for member in members_in:
        member_cfg = _normalize_member(member)
        if member_cfg["family"] in GOLD_MEMBER_FAMILIES:
            trades, notes = _gold_member_trades(member_cfg)
            gold_notes.extend(notes)
            streams.append({
                "row": {"variant": "engine", "key": member_cfg["family"],
                        "multiplier": None},
                "res": {"trades": trades},
                "label": _member_label(member_cfg, len(streams)),
                "member": member_cfg,
                "exit_horizon": "engine",
            })
            continue
        st, _warns = _member_streams(member_cfg, timeframe_sec, df)
        streams.extend(st)

    if not streams:
        raise ValueError("No portfolio streams could be built from the selected members")

    candidates = _extract_candidates(streams)
    ex = _execute(candidates, cfg)
    metrics = _portfolio_metrics(ex["executed"], dataset_desc, timeframe_sec)
    attribution = _attribution(ex["executed"], streams, ex["skipped"], candidates)
    comp_rows = _comparison_rows(streams, attribution)
    comp_rows.append({
        "experiment": "PORTFOLIO (combined)",
        "key": "portfolio",
        "variant": "combined",
        "multiplier": None,
        "independent_events_all": ex["raw_signals"],
        "independent_events_oos": None,
        "oos_expectancy_R": metrics["expectancy_R"],
        "oos_pf": metrics["profit_factor"] if metrics["profit_factor"] != float("inf") else None,
        "oos_max_dd_R": metrics["max_drawdown_R"],
        "oos_n": metrics["trades"],
        "oos_p": None,
        "cost_sensitivity_R": None,
        "evidence_quality": "combined portfolio, full sample",
    })

    fp_src = json.dumps({
        "family": "portfolio_multi",
        "members": [m for m in members_in],
        "risk_per_trade_pct": ex["risk_per_trade_pct"],
        "max_concurrent_positions": ex["max_concurrent_positions"],
        "max_total_risk_pct": ex["max_total_risk_pct"],
        "cost_R_per_trade": ex["cost_R_per_trade"],
        "date_start": ex["date_start"],
        "date_end": ex["date_end"],
    }, sort_keys=True, default=str)
    fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:16]

    raw_signals_out = candidates[:_RAW_SIGNAL_CAP]

    return {
        "meta": {
            "engine": ENGINE_NAME,
            "engine_version": ENGINE_VERSION,
            "family": "portfolio_multi",
            "family_label": "Multi-Strategy Portfolio",
            "experiment_name": cfg.get("name") or "unnamed portfolio experiment",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "config_fingerprint": fingerprint,
        },
        "config": {**cfg, "members": members_in},
        "config_fingerprint": fingerprint,
        "dataset_fingerprint": bars_fp,
        "dataset": {
            "dataset_id": dataset_desc.get("dataset_id"),
            "name": dataset_desc.get("name"),
            "symbol": dataset_desc.get("symbol"),
            "provider": dataset_desc.get("provider"),
            "price_type": dataset_desc.get("price_type"),
            "timeframe": timeframe_sec,
            "fingerprint": bars_fp,
            "unique_bars": len(df),
            "duplicates_removed": dupes,
            "span": [str(df["ts"].min()), str(df["ts"].max())],
        },
        "methodology": {
            "engine": "multi-strategy portfolio combiner (full-sample, combined execution)",
            "signal_generation": (
                "every member strategy's variants are backtested independently on the "
                "selected dataset; each stream keeps its headline exit horizon"),
            "execution": (
                "merged signals are executed as one portfolio: positions close at their "
                "engine exit; a new signal is skipped when it duplicates an executed/open "
                "signal, conflicts with an open position, or breaches the shared risk caps"),
            "risk_controls": {
                "risk_per_trade_pct": ex["risk_per_trade_pct"],
                "max_concurrent_positions": ex["max_concurrent_positions"],
                "max_total_risk_pct": ex["max_total_risk_pct"],
                "cost_R_per_trade": ex["cost_R_per_trade"],
            },
            "cost_model": f"flat {ex['cost_R_per_trade']} R per trade subtracted from gross R",
            "attribution": "each executed trade records its originating strategy stream",
            **({"gold_members": gold_notes} if gold_notes else {}),
        },
        "variants": [
            {
                "key": att["stream"],
                "label": att["stream"],
                "variant": att["variant"],
                "multiplier": None,
                "events_n": att["raw_signals"],
                "trades_n": att["trades"],
                "net_R": att["net_R"],
                "attribution": att,
            }
            for att in attribution
        ],
        "comparison_table": comp_rows,
        "verdict": _verdict(metrics, attribution),
        "answers": [
            {
                "q": "How do the selected strategies perform as one combined portfolio?",
                "a": f"{metrics['trades']} executed trades, net {metrics['total_net_R']:+.1f}R "
                     f"(sized {metrics['total_sized_R']:+.2f}% equity), win rate {metrics['win_rate']}%, "
                     f"PF {metrics['profit_factor'] if metrics['profit_factor'] != float('inf') else 'inf'}.",
            }
        ],
        "portfolio": {
            "metrics": metrics,
            "executed_trades": ex["executed"],
            "attribution": attribution,
            "skipped": ex["skipped"],
            "overlapping_entries": ex["overlapping_entries"],
            "open_at_end": ex["open_at_end"],
            "risk_controls": {
                "risk_per_trade_pct": ex["risk_per_trade_pct"],
                "max_concurrent_positions": ex["max_concurrent_positions"],
                "max_total_risk_pct": ex["max_total_risk_pct"],
                "cost_R_per_trade": ex["cost_R_per_trade"],
            },
            "date_range": {"start": ex["date_start"], "end": ex["date_end"]},
            "raw_signals": raw_signals_out,
            "raw_signal_count": len(candidates),
            "raw_signals_truncated": len(candidates) > _RAW_SIGNAL_CAP,
        },
    }
