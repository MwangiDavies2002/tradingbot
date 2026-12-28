"""Experiment 005: exit architecture validation for the frozen Exp004 Short B entry.

The entry snapshot is replayed with the existing Lab condition/indicator code.  The
original 43,200-bar ATR percentile is evaluated only at candidate bars; this is the
same causal calculation, but avoids sorting the full rolling window at every bar.
All exit variants then consume the same entry events.  This module is research-only.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from app.quant.lab import conditions as C
from app.quant.lab import families as F
from app.quant.lab import indicators as I
from app.quant.lab import simulation as SIM
from app.quant.lab import usd_accounting as USD

PIP_SIZE = 0.10                 # USD per troy ounce; repository XAUUSD convention
CONTRACT_SIZE_OZ = 100.0        # ounces per 1.0 lot; documented broker convention
FX_QUOTE_TO_USD = 1.0           # XAUUSD is USD-quoted
INITIAL_CAPITAL_USD = 10_000.0
SNAPSHOT_SPREAD_PTS = 0.35
SNAPSHOT_SLIPPAGE_PTS_PER_FILL = 0.02
BOOTSTRAP_SEED = 4321
BOOTSTRAP_REPS = 2000
BOOTSTRAP_BLOCK = 10

# The old Exp004 exit is deliberately not inherited.  Only entry/risk settings are
# frozen; each row below defines a new exit architecture.
EXIT_VARIANTS = [
    {"key": "A_200pip_TP", "architecture": "A", "label": "Fixed 200-pip TP",
     "target_pips": 200},
    {"key": "B_EOD_only", "architecture": "B", "label": "EOD-only"},
    {"key": "C_1R_TP", "architecture": "C", "label": "Fixed 1R target", "target_r": 1.0},
    {"key": "C_2R_TP", "architecture": "C", "label": "Fixed 2R target", "target_r": 2.0},
    {"key": "C_3R_TP", "architecture": "C", "label": "Fixed 3R target", "target_r": 3.0},
    {"key": "D_trail_after1R_0.5R", "architecture": "D", "label": "Trail after 1R by 0.5R",
     "trail_after_r": 1.0, "trail_distance_r": 0.5},
    {"key": "D_trail_after1R_1R", "architecture": "D", "label": "Trail after 1R by 1R",
     "trail_after_r": 1.0, "trail_distance_r": 1.0},
    {"key": "D_trail_after2R_0.5R", "architecture": "D", "label": "Trail after 2R by 0.5R",
     "trail_after_r": 2.0, "trail_distance_r": 0.5},
    {"key": "D_trail_after2R_1R", "architecture": "D", "label": "Trail after 2R by 1R",
     "trail_after_r": 2.0, "trail_distance_r": 1.0},
    {"key": "E_30m", "architecture": "E", "label": "Time exit 30 minutes", "time_exit_min": 30},
    {"key": "E_60m", "architecture": "E", "label": "Time exit 60 minutes", "time_exit_min": 60},
    {"key": "E_120m", "architecture": "E", "label": "Time exit 120 minutes", "time_exit_min": 120},
    {"key": "E_240m", "architecture": "E", "label": "Time exit 240 minutes", "time_exit_min": 240},
]
VARIANT_BY_KEY = {v["key"]: v for v in EXIT_VARIANTS}
LOT_SCENARIOS = (0.01, 0.05, 0.10, 0.50, 1.00)
FIXED_RISK_SCENARIOS = (10.0, 25.0, 50.0, 100.0)
TARGET_THRESHOLDS_PIPS = (50, 100, 150, 200, 250, 300)


def _replace_series(cond: dict, name: str, replacement: dict) -> dict:
    """Replace an operand without changing the condition's boolean structure."""
    if not isinstance(cond, dict):
        return cond
    out = dict(cond)
    if out.get("series") == name:
        return dict(replacement)
    for key in ("left", "right", "a", "b", "lo", "hi", "child"):
        if key in out:
            out[key] = _replace_series(out[key], name, replacement)
    if "children" in out:
        out["children"] = [_replace_series(c, name, replacement) for c in out["children"]]
    return out


def load_xauusd_records(db_path: Path, start: str = "2024-12-01 23:00:00",
                        end_exclusive: str = "2026-11-23 00:00:00") -> list[tuple]:
    """Read the exact Exp004 XAUUSD M1 span from the local candle store."""
    db_path = Path(db_path).resolve()
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute(
            """SELECT ts, open, high, low, close, volume
               FROM candles
               WHERE symbol='XAUUSD' AND timeframe=60
                 AND ts >= ? AND ts < ?
               ORDER BY ts""", (start, end_exclusive)).fetchall()
    finally:
        con.close()
    records = []
    for ts, o, h, low, c, v in rows:
        dt = datetime.fromisoformat(ts).replace(tzinfo=timezone.utc)
        records.append((int(dt.timestamp()), float(o), float(h), float(low), float(c), float(v or 0.0)))
    return records


def replay_frozen_entries(df: pd.DataFrame, config: dict, control_row: dict) -> tuple[list[dict], dict, list[str]]:
    """Replay the frozen Short B control and return its entry events.

    The ATR-rank operand is replaced by a true constant only to find candidate
    bars.  The actual rank is then calculated at those candidates with the same
    rolling-window formula as indicators.atr_rank, and the original simulator is
    called with the complete condition.
    """
    variants, usage = F.luxalgo_variants(config, 60)
    if control_row["key"] not in {v["key"] for v in variants}:
        raise ValueError("control row is not in the Exp004 variant grid")
    fast_usage = {k: v for k, v in usage.items() if k != "atr_rank"}
    computed, warnings = SIM.compute_series(fast_usage, df)
    base_condition = _replace_series(control_row["entry_cond"], "atr_rank", {"const": 0.0})
    base_mask = C.evaluate(base_condition, computed).to_numpy()
    mod = df["mod"].to_numpy()
    candidates = np.flatnonzero(
        base_mask & (mod >= int(config.get("entry_after_min", 0)))
        & (mod <= int(config.get("entry_until_min", 1200))))
    atr_n = int((config.get("stop") or {}).get("atr_n", 60))
    rank_window = int(config.get("exp003_atr_rank_window", 43200))
    atr = I.atr(df, n=atr_n)
    rank = np.full(len(df), np.nan, dtype=float)
    for i in candidates:
        if i + 1 < rank_window or not np.isfinite(atr.iloc[i]):
            continue
        window = atr.iloc[i - rank_window + 1:i + 1].to_numpy(dtype=float)
        rank[i] = (np.searchsorted(np.sort(window[:-1]), window[-1]) + 1) / len(window)
    computed["atr_rank"] = pd.Series(rank, index=df.index)
    sim_params = dict(config)
    # Exp004's persisted family default says long, but its short-only mode and
    # every control row execute short.  The effective frozen direction is short.
    sim_params["direction"] = "short"
    sim_params.update(control_row.get("sim_overrides") or {})
    result = SIM.simulate_variant(df, computed, control_row["entry_cond"], sim_params)
    return result["events"], computed, warnings


def entries_from_events(df: pd.DataFrame, events: list[dict], config: dict) -> list[dict]:
    """Attach bar indices and the frozen EOD/ATR risk to each entry event."""
    ts_to_i = {int(ts.value): i for i, ts in enumerate(df["ts"])}
    dates = df["date"].to_numpy()
    mods = df["mod"].to_numpy()
    entries = []
    for event in events:
        trigger_i = ts_to_i.get(int(pd.Timestamp(event["trigger_ts"]).value))
        entry_i = ts_to_i.get(int(pd.Timestamp(event["entry_ts"]).value))
        if trigger_i is None or entry_i is None:
            raise ValueError(f"entry timestamp missing from candle frame: {event}")
        if entry_i != trigger_i + 1 or dates[entry_i] != dates[trigger_i]:
            raise ValueError(f"entry is not the next same-session bar: {event}")
        eod_i = SIM._session_eod_index(dates, mods, entry_i, int(config.get("eod_min", 1395)))
        if eod_i is None or eod_i < entry_i:
            raise ValueError(f"no EOD bar for entry: {event}")
        entry = {
            "trigger_i": int(trigger_i), "entry_i": int(entry_i), "eod_i": int(eod_i),
            "date": dates[entry_i], "trigger_ts": str(df["ts"].iloc[trigger_i]),
            "entry_ts": str(df["ts"].iloc[entry_i]), "entry_px": float(df["open"].iloc[entry_i]),
            "stop_dist": float(event["stop_dist"]), "side": "short",
            "signal_utc_minute": int(df["ts"].iloc[trigger_i].hour * 60 + df["ts"].iloc[trigger_i].minute),
        }
        if not np.isclose(entry["entry_px"], float(event["entry_px"]), atol=1e-8):
            raise ValueError(f"entry price differs from event: {event}")
        entries.append(entry)
    if len({e["date"] for e in entries}) != len(entries):
        raise ValueError("frozen one-trade-per-day restriction violated")
    if any(e["side"] != "short" for e in entries):
        raise ValueError("frozen Short B entry produced a non-short trade")
    return entries


def audit_against_exp004(entries: list[dict], exp004_results: dict) -> dict:
    """Verify the replay against the stored Exp004 control ledger."""
    control = next(v for v in exp004_results["variants"] if v["key"] == "exp004_b_control")
    stored = sorted(control["usd_accounting"]["ledger"], key=lambda r: r["entry_ts"])
    current = sorted(entries, key=lambda e: e["entry_ts"])
    mismatches = []
    if len(stored) != len(current):
        mismatches.append({"count_stored": len(stored), "count_replayed": len(current)})
    for i, (old, new) in enumerate(zip(stored, current)):
        old_stop = float(old["initial_risk_usd_per_lot"]) / CONTRACT_SIZE_OZ
        checks = {
            "entry_ts": old["entry_ts"] == new["entry_ts"],
            "entry_px": math.isclose(float(old["entry_px"]), new["entry_px"], abs_tol=1e-8),
            "stop_dist": math.isclose(old_stop, new["stop_dist"], abs_tol=1e-5),
            "side": old["side"] == "short" and new["side"] == "short",
        }
        if not all(checks.values()):
            mismatches.append({"index": i, "checks": checks, "stored": old, "replayed": new})
    return {
        "stored_trades": len(stored), "replayed_trades": len(current),
        "all_short": all(e["side"] == "short" for e in current),
        "one_trade_per_day": len({e["date"] for e in current}) == len(current),
        "mismatches": mismatches, "passed": not mismatches,
        "source_config_direction": exp004_results["config"].get("direction"),
        "effective_direction": "short",
        "direction_resolution": "Exp004 short-only row/execution override; no entry rule changed",
    }


def _bar_arrays(df: pd.DataFrame) -> dict[str, np.ndarray]:
    """Reuse full-frame numeric arrays across all trades and exit variants."""
    cached = df.attrs.get("exp005_bar_arrays")
    if cached is None:
        cached = {
            "open": df["open"].to_numpy(float), "high": df["high"].to_numpy(float),
            "low": df["low"].to_numpy(float), "close": df["close"].to_numpy(float),
            "bar_ns": df["ts"].astype("int64").to_numpy(),
        }
        df.attrs["exp005_bar_arrays"] = cached
    return cached


def _first_hit(mask: np.ndarray, start: int, end: int) -> int | None:
    hits = np.flatnonzero(mask[start:end + 1])
    return start + int(hits[0]) if len(hits) else None


def _time_exit_index(df: pd.DataFrame, entry: dict, minutes: int) -> int:
    """Last M1 bar fully inside the horizon, matching the Lab's time convention."""
    entry_i = entry["entry_i"]
    entry_ts = df["ts"].iloc[entry_i]
    horizon_ns = int(entry_ts.value) + int(minutes) * 60 * 1_000_000_000
    bar_ns = _bar_arrays(df)["bar_ns"]
    e = int(np.searchsorted(bar_ns, horizon_ns) - 1)
    if e < entry_i:
        e = entry_i
    e = min(e, entry["eod_i"])
    return max(entry_i, e)


def _touch_resolution(stop_i: int | None, target_i: int | None) -> tuple[str | None, int | None, bool]:
    """Return exit kind/index and whether M1 OHLC order is ambiguous.

    A same-bar stop/target touch is resolved as stop-first, conservatively.
    """
    if stop_i is None and target_i is None:
        return None, None, False
    if target_i is not None and (stop_i is None or target_i < stop_i):
        return "target", target_i, False
    return "stop", stop_i, target_i is not None and stop_i == target_i


def _simulate_standard_exit(df: pd.DataFrame, entry: dict, variant: dict) -> dict:
    direction = 1 if entry["side"] == "long" else -1
    entry_i, eod_i = entry["entry_i"], entry["eod_i"]
    entry_px, stop_dist = entry["entry_px"], entry["stop_dist"]
    stop_px = entry_px - direction * stop_dist
    arrays = _bar_arrays(df)
    highs = arrays["high"]
    lows = arrays["low"]
    if variant.get("time_exit_min") is not None:
        limit_i = _time_exit_index(df, entry, int(variant["time_exit_min"]))
    else:
        limit_i = eod_i
    stop_mask = highs >= stop_px if direction == -1 else lows <= stop_px
    stop_i = _first_hit(stop_mask, entry_i, limit_i)
    target_i = None
    target_px = None
    if variant.get("target_pips") is not None:
        target_px = entry_px + direction * float(variant["target_pips"]) * PIP_SIZE
    elif variant.get("target_r") is not None:
        target_px = entry_px + direction * float(variant["target_r"]) * stop_dist
    if target_px is not None:
        target_mask = lows <= target_px if direction == -1 else highs >= target_px
        target_i = _first_hit(target_mask, entry_i, limit_i)
    kind, exit_i, ambiguous = _touch_resolution(stop_i, target_i)
    if kind == "target":
        exit_px = target_px
        exit_reason = (f"target_{variant['target_pips']:g}pips" if variant.get("target_pips") is not None
                       else f"target_{variant['target_r']:g}R")
    elif kind == "stop":
        exit_px = stop_px
        exit_reason = "stop"
    else:
        exit_i = limit_i
        exit_px = float(df["close"].iloc[exit_i])
        if variant.get("time_exit_min") is not None and limit_i < eod_i:
            exit_reason = f"time_{int(variant['time_exit_min'])}m"
        else:
            exit_reason = "eod"
    return {
        "exit_i": int(exit_i), "exit_px": float(exit_px), "exit_reason": exit_reason,
        "exit_kind": kind or ("time" if exit_reason.startswith("time_") else "eod"),
        "intrabar_ambiguous": bool(ambiguous), "stop_px": float(stop_px),
        "target_px": None if target_px is None else float(target_px),
        "trail_activated": False, "trail_stop_px": None,
    }


def _simulate_trailing_exit(df: pd.DataFrame, entry: dict, variant: dict) -> dict:
    """Causal M1 trailing-stop simulation.

    A trail activated by a completed M1 bar becomes effective on the next bar;
    this avoids using the same candle's future high/low to activate and exit.
    The initial ATR stop remains active.  If initial and trailing stops are both
    touched in one candle, the initial stop is used conservatively and flagged.
    """
    direction = 1 if entry["side"] == "long" else -1
    entry_i, eod_i = entry["entry_i"], entry["eod_i"]
    entry_px, stop_dist = entry["entry_px"], entry["stop_dist"]
    initial_stop = entry_px - direction * stop_dist
    activation_dist = float(variant["trail_after_r"]) * stop_dist
    trail_dist = float(variant["trail_distance_r"]) * stop_dist
    arrays = _bar_arrays(df)
    highs = arrays["high"]
    lows = arrays["low"]
    best_favourable = 0.0
    activated = False
    trail_stop = None
    ambiguous = False
    for k in range(entry_i, eod_i + 1):
        if direction == -1:
            bar_favourable = entry_px - float(lows[k])
            initial_hit = float(highs[k]) >= initial_stop
            trail_hit = activated and trail_stop is not None and float(highs[k]) >= trail_stop
        else:
            bar_favourable = float(highs[k]) - entry_px
            initial_hit = float(lows[k]) <= initial_stop
            trail_hit = activated and trail_stop is not None and float(lows[k]) <= trail_stop
        if initial_hit or trail_hit:
            # Initial stop is the more conservative choice when their order is
            # unknowable from OHLC.  Activation on this bar is not used for exit.
            if initial_hit:
                exit_px, reason, kind = initial_stop, "stop", "stop"
            else:
                exit_px, reason, kind = trail_stop, "trailing_stop", "trail_stop"
            return {
                "exit_i": k, "exit_px": float(exit_px), "exit_reason": reason,
                "exit_kind": kind, "intrabar_ambiguous": bool(initial_hit and trail_hit),
                "stop_px": float(initial_stop), "target_px": None,
                "trail_activated": activated,
                "trail_stop_px": None if trail_stop is None else float(trail_stop),
            }
        # Only completed-bar information updates the trail for the next bar.
        best_favourable = max(best_favourable, bar_favourable)
        if not activated and best_favourable + 1e-12 >= activation_dist:
            activated = True
            trail_stop = entry_px + direction * (best_favourable - trail_dist)
            if initial_hit:
                ambiguous = True
        elif activated and trail_stop is not None:
            if direction == -1:
                trail_stop = min(trail_stop, entry_px - best_favourable + trail_dist)
            else:
                trail_stop = max(trail_stop, entry_px + best_favourable - trail_dist)
    return {
        "exit_i": eod_i, "exit_px": float(df["close"].iloc[eod_i]), "exit_reason": "eod",
        "exit_kind": "eod", "intrabar_ambiguous": bool(ambiguous),
        "stop_px": float(initial_stop), "target_px": None,
        "trail_activated": activated, "trail_stop_px": None if trail_stop is None else float(trail_stop),
    }


def simulate_exit(df: pd.DataFrame, entry: dict, variant: dict) -> dict:
    if entry["side"] != "short":
        raise ValueError("Experiment 005 is frozen to Short B; non-short entry refused")
    if variant.get("trail_after_r") is not None:
        return _simulate_trailing_exit(df, entry, variant)
    return _simulate_standard_exit(df, entry, variant)


def path_metrics(df: pd.DataFrame, entry: dict) -> dict:
    """Hypothetical entry-to-EOD path statistics for every eligible entry."""
    entry_i, eod_i = entry["entry_i"], entry["eod_i"]
    entry_px, stop_dist = entry["entry_px"], entry["stop_dist"]
    stop_px = entry_px + stop_dist       # frozen strategy is short
    arrays = _bar_arrays(df)
    highs = arrays["high"][entry_i:eod_i + 1]
    lows = arrays["low"][entry_i:eod_i + 1]
    closes = arrays["close"][entry_i:eod_i + 1]
    favourable = entry_px - lows
    adverse = highs - entry_px
    close_favourable = entry_px - closes
    mfe = float(np.max(favourable))
    mae = float(np.max(adverse))
    stop_mask = highs >= stop_px
    stop_local = _first_hit(stop_mask, 0, len(highs) - 1)
    stop_i = None if stop_local is None else entry_i + stop_local
    out = {
        "path_window": "entry_bar_to_EOD_hypothetical",
        "mfe_pips": mfe / PIP_SIZE, "mae_pips": mae / PIP_SIZE,
        "max_profit_before_reversal_pips": mfe / PIP_SIZE,
        "eod_favourable_pips": float(close_favourable[-1]) / PIP_SIZE,
        "profit_given_back_before_eod_pips": max(0.0, (mfe - float(close_favourable[-1])) / PIP_SIZE),
        "stop_reached_in_path": stop_i is not None,
        "time_to_stop_min": (None if stop_i is None else
                             (df["ts"].iloc[stop_i] - df["ts"].iloc[entry_i]).total_seconds() / 60.0),
    }
    if stop_i is not None:
        stop_seg = slice(0, stop_i - entry_i + 1)
        out["mfe_until_stop_pips"] = float(np.max(favourable[stop_seg])) / PIP_SIZE
        out["mae_until_stop_pips"] = float(np.max(adverse[stop_seg])) / PIP_SIZE
    else:
        out["mfe_until_stop_pips"] = out["mfe_pips"]
        out["mae_until_stop_pips"] = out["mae_pips"]
    hit200 = None
    for threshold in TARGET_THRESHOLDS_PIPS:
        target_px = entry_px - threshold * PIP_SIZE
        hit_local = _first_hit(lows <= target_px, 0, len(lows) - 1)
        hit = None if hit_local is None else entry_i + hit_local
        out[f"reached_{threshold}pips"] = hit is not None
        out[f"minutes_to_{threshold}pips"] = (None if hit is None else
            (df["ts"].iloc[hit] - df["ts"].iloc[entry_i]).total_seconds() / 60.0)
        if threshold == 200:
            hit200 = hit
    out["reached_200pips"] = hit200 is not None
    if hit200 is None:
        out["tp200_before_sl_conservative"] = None
        out["stopped_before_200"] = stop_i is not None
        out["tp_sl_ambiguous_200"] = False
        out["reached_200_then_reversed"] = False
        out["reached_200_then_reversed_50pips"] = False
    else:
        kind, _, ambiguous = _touch_resolution(stop_i, hit200)
        out["tp200_before_sl_conservative"] = kind == "target"
        out["stopped_before_200"] = kind == "stop"
        out["tp_sl_ambiguous_200"] = bool(ambiguous)
        after_close = close_favourable[hit200 - entry_i:]
        out["reached_200_then_reversed"] = bool(np.any(after_close < 200 * PIP_SIZE - 1e-12))
        if len(after_close) > 1:
            peak = np.maximum.accumulate(after_close)
            out["reached_200_then_reversed_50pips"] = bool(np.any(after_close < peak - 50 * PIP_SIZE - 1e-12))
        else:
            out["reached_200_then_reversed_50pips"] = False
    return out


def make_trade_rows(df: pd.DataFrame, entries: list[dict], variant: dict,
                    spread_pts: float = SNAPSHOT_SPREAD_PTS,
                    slippage_pts: float = SNAPSHOT_SLIPPAGE_PTS_PER_FILL) -> list[dict]:
    rows = []
    roundtrip_cost = spread_pts + 2.0 * slippage_pts
    for entry in entries:
        exit_result = simulate_exit(df, entry, variant)
        exit_i = exit_result["exit_i"]
        direction = -1
        gross_move = direction * (float(exit_result["exit_px"]) - entry["entry_px"])
        gross_r = gross_move / entry["stop_dist"]
        initial_risk_usd = entry["stop_dist"] * CONTRACT_SIZE_OZ * FX_QUOTE_TO_USD
        net_r = gross_r - roundtrip_cost / entry["stop_dist"]
        row = {
            "variant": variant["key"], "architecture": variant["architecture"],
            "variant_label": variant["label"], "side": "short",
            "entry_date": str(entry["date"]), "trigger_ts": entry["trigger_ts"],
            "entry_ts": entry["entry_ts"], "exit_ts": str(df["ts"].iloc[exit_i]),
            "entry_px": entry["entry_px"], "exit_px": exit_result["exit_px"],
            "stop_dist": entry["stop_dist"], "stop_px": exit_result["stop_px"],
            "target_px": exit_result["target_px"], "initial_risk_usd_per_lot": initial_risk_usd,
            "gross_move_price_units": gross_move, "pip_movement": gross_move / PIP_SIZE,
            "gross_R": gross_r, "gross_usd_per_lot": gross_r * initial_risk_usd,
            "cost_roundtrip_price_units": roundtrip_cost,
            "cost_usd_per_lot_snapshot": roundtrip_cost * CONTRACT_SIZE_OZ * FX_QUOTE_TO_USD,
            "net_R_snapshot": net_r, "net_usd_per_lot_snapshot": net_r * initial_risk_usd,
            "exit_reason": exit_result["exit_reason"], "exit_kind": exit_result["exit_kind"],
            "tp_hit": exit_result["exit_kind"] == "target",
            "sl_hit": exit_result["exit_kind"] == "stop",
            "trailing_stop_hit": exit_result["exit_kind"] == "trail_stop",
            "eod_exit": exit_result["exit_kind"] == "eod",
            "time_exit": exit_result["exit_kind"] == "time",
            "intrabar_ambiguous": exit_result["intrabar_ambiguous"],
            "trail_activated": exit_result["trail_activated"],
            "trail_stop_px": exit_result["trail_stop_px"],
            "holding_minutes": (df["ts"].iloc[exit_i] - df["ts"].iloc[entry["entry_i"]]).total_seconds() / 60.0,
            "signal_utc_minute": entry["signal_utc_minute"],
            "commission_usd_per_lot": None, "swap_usd_per_lot": None,
            "cost_status": "spread+slippage modelled; commission and swap unverified/excluded",
        }
        row.update(path_metrics(df, entry))
        rows.append(row)
    return rows


def _net_values(rows: list[dict], cost_multiplier: float = 1.0,
                lots: float | None = 1.0, risk_usd: float | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    net_r, net_usd, initial_risk = [], [], []
    for row in rows:
        cost = float(row["cost_roundtrip_price_units"]) * float(cost_multiplier)
        nr = float(row["gross_R"]) - cost / float(row["stop_dist"])
        ir = float(row["initial_risk_usd_per_lot"])
        if risk_usd is None:
            usd = nr * ir * float(lots if lots is not None else 1.0)
        else:
            usd = nr * float(risk_usd)
        net_r.append(nr)
        net_usd.append(usd)
        initial_risk.append(ir)
    return np.asarray(net_r), np.asarray(net_usd), np.asarray(initial_risk)


def _max_drawdown(values: np.ndarray, capital: float = INITIAL_CAPITAL_USD) -> tuple[float, float | None]:
    if not len(values):
        return 0.0, None
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    peak = np.maximum.accumulate(cumulative)
    dd = peak - cumulative
    max_dd = float(np.max(dd))
    if capital:
        account = capital + cumulative
        account_peak = np.maximum.accumulate(account)
        pct = float(np.max(dd / account_peak)) if np.all(account_peak > 0) else None
    else:
        pct = None
    return max_dd, pct


def _losing_streak(values: np.ndarray) -> int:
    longest = current = 0
    for value in values:
        if value < 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def metrics_for_rows(rows: list[dict], cost_multiplier: float = 1.0,
                     lots: float | None = 1.0, risk_usd: float | None = None,
                     capital: float = INITIAL_CAPITAL_USD) -> dict:
    net_r, net_usd, initial_risk = _net_values(rows, cost_multiplier, lots, risk_usd)
    n = len(rows)
    if not n:
        return {"n_trades": 0, "net_usd": 0.0, "expectancy_usd": None, "expectancy_R": None,
                "profit_factor": None, "max_drawdown_usd": 0.0, "max_drawdown_pct": None}
    wins = net_usd[net_usd > 0]
    losses = net_usd[net_usd < 0]
    max_dd, max_dd_pct = _max_drawdown(net_usd, capital)
    gross_profit = float(wins.sum())
    gross_loss = float(losses.sum())
    exit_kinds = [r["exit_kind"] for r in rows]
    return {
        "n_trades": n,
        "net_usd": float(net_usd.sum()), "expectancy_usd": float(net_usd.mean()),
        "expectancy_R": float(net_r.mean()), "win_rate": float((net_usd > 0).mean()),
        "gross_profit_usd": gross_profit, "gross_loss_usd": gross_loss,
        "profit_factor": float(gross_profit / -gross_loss) if gross_loss < 0 else None,
        "max_drawdown_usd": max_dd, "max_drawdown_pct": max_dd_pct,
        "longest_losing_streak": _losing_streak(net_usd),
        "average_holding_minutes": float(np.mean([r["holding_minutes"] for r in rows])),
        "tp_hit_rate": float(np.mean([k == "target" for k in exit_kinds])),
        "sl_hit_rate": float(np.mean([k == "stop" for k in exit_kinds])),
        "trailing_stop_rate": float(np.mean([k == "trail_stop" for k in exit_kinds])),
        "eod_exit_rate": float(np.mean([k == "eod" for k in exit_kinds])),
        "time_exit_rate": float(np.mean([k == "time" for k in exit_kinds])),
        "intrabar_ambiguous_rate": float(np.mean([bool(r.get("intrabar_ambiguous")) for r in rows])),
        "average_lots_per_trade": (float(np.mean(risk_usd / initial_risk)) if risk_usd is not None else float(lots)),
        "max_lots_used": (float(np.max(risk_usd / initial_risk)) if risk_usd is not None else float(lots)),
        "initial_capital_usd": capital if risk_usd is None else capital,
        "cost_multiplier": float(cost_multiplier),
        "position_sizing": "fixed_lots" if risk_usd is None else "fixed_dollar_risk",
    }


def concentration_analysis(rows: list[dict], cost_multiplier: float = 1.0) -> dict:
    """Remove largest net-USD winners and recompute the remaining ledger."""
    _, values, _ = _net_values(rows, cost_multiplier, lots=1.0)
    order = np.argsort(-values, kind="stable")
    winners = [int(i) for i in order if values[i] > 0]
    total_profit = float(values[values > 0].sum())
    shares = {}
    for k in (1, 5, 10, 20):
        selected = winners[:k]
        shares[f"top_{k}"] = {
            "count": len(selected),
            "share_of_gross_profit": float(values[selected].sum() / total_profit) if total_profit > 0 else None,
            "share_of_gross_profit_pct": 100.0 * float(values[selected].sum() / total_profit) if total_profit > 0 else None,
        }
    removals = {}
    for k in (1, 5, 10, 20):
        selected = winners[:k]
        remaining = [r for i, r in enumerate(rows) if i not in set(selected)]
        removals[f"top_{k}"] = {"removed": len(selected), **metrics_for_rows(remaining)}
    for fraction in (0.01, 0.05, 0.10):
        count = int(math.ceil(fraction * len(winners))) if winners else 0
        selected = winners[:count]
        selected_set = set(selected)
        remaining = [r for i, r in enumerate(rows) if i not in selected_set]
        key = f"top_{int(fraction * 100)}pct_winners"
        removals[key] = {"removed": count, **metrics_for_rows(remaining)}
        shares[key] = {
            "count": count,
            "share_of_gross_profit": float(values[selected].sum() / total_profit) if total_profit > 0 else None,
            "share_of_gross_profit_pct": 100.0 * float(values[selected].sum() / total_profit) if total_profit > 0 else None,
        }
    return {"top_winner_shares": shares, "removals": removals,
            "method": "rank by net USD per 1.0 lot; percentage removals use ceil(fraction × winner count)"}


def cohort_assignments(entries: list[dict], config: dict) -> dict[str, str]:
    # Exp004 passed string dates into this helper.  Keep that exact input type:
    # its purge_boundaries implementation is a no-op for strings, which is why
    # the stored control has 112/56/56 cohort sizes rather than an embargoed split.
    dates = [str(e["date"]) for e in entries]
    splits = SIM.chronological_splits(dates, embargo_days=int(config.get("embargo_days", 1)),
                                      fractions=tuple(config.get("split_fractions", (0.5, 0.25))))
    splits = SIM.purge_boundaries(splits, int(config.get("embargo_days", 1)))
    result = {}
    for cohort, cohort_dates in splits.items():
        for date in cohort_dates:
            result[str(date)] = cohort
    return result


def _bootstrap_mean(values: Iterable[float], n_boot: int = BOOTSTRAP_REPS,
                    block: int = BOOTSTRAP_BLOCK, seed: int = BOOTSTRAP_SEED) -> dict:
    a = np.asarray(list(values), dtype=float)
    a = a[np.isfinite(a)]
    n = len(a)
    if n < 5:
        return {"n": n, "mean": float(a.mean()) if n else None, "ci95": [None, None],
                "p_negative": None, "n_boot": int(n_boot), "block": int(block), "seed": int(seed)}
    rng = np.random.default_rng(int(seed))
    bl = max(2, min(int(block), n // 2))
    n_blocks = int(math.ceil(n / bl))
    means = np.empty(int(n_boot))
    for b in range(int(n_boot)):
        starts = rng.integers(0, n, size=n_blocks)
        indices = ((starts[:, None] + np.arange(bl)[None, :]) % n).ravel()[:n]
        means[b] = a[indices].mean()
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"n": n, "mean": float(a.mean()), "ci95": [float(lo), float(hi)],
            "p_negative": float((means < 0).mean()), "p_positive": float((means > 0).mean()),
            "n_boot": int(n_boot), "block": int(bl), "seed": int(seed),
            "method": "circular moving-block bootstrap of chronological trades"}


def _mean_stats(values: Iterable[float], bootstrap: dict | None = None) -> dict:
    a = np.asarray(list(values), dtype=float)
    a = a[np.isfinite(a)]
    n = len(a)
    if not n:
        return {"n": 0, "mean": None, "t_ci95": [None, None], "p_value": None,
                "block_bootstrap": bootstrap}
    mean = float(a.mean())
    if n < 2 or float(a.std(ddof=1)) == 0:
        ci = [mean, mean]
        p = None
    else:
        half = float(scipy_stats.t.ppf(0.975, n - 1) * a.std(ddof=1) / math.sqrt(n))
        ci = [mean - half, mean + half]
        p = float(scipy_stats.ttest_1samp(a, 0.0).pvalue)
    return {"n": n, "mean": mean, "t_ci95": ci, "p_value": p,
            "block_bootstrap": bootstrap or _bootstrap_mean(a)}


def statistical_validation(rows_by_variant: dict[str, list[dict]], entries: list[dict],
                           config: dict) -> dict:
    """Cohort, bootstrap, paired-exit and cost-sensitivity statistics."""
    assignments = cohort_assignments(entries, config)
    for rows in rows_by_variant.values():
        for row in rows:
            row["cohort"] = assignments.get(row["entry_date"], "unassigned")
    keys = list(rows_by_variant)
    output = {"cohorts": {}, "paired_vs_eod": {}, "cost_sensitivity": {},
              "multiple_testing": {"method": "Bonferroni for OOS variant-vs-zero; Holm for paired exit comparisons",
                                   "n_variants": len(keys), "n_paired_comparisons": max(0, len(keys) - 1)}}
    for key, rows in rows_by_variant.items():
        output["cohorts"][key] = {}
        for cohort in ("dev", "val", "oos", "full"):
            selected = rows if cohort == "full" else [r for r in rows if r["cohort"] == cohort]
            values = [r["net_R_snapshot"] for r in selected]
            output["cohorts"][key][cohort] = _mean_stats(values)
        oos = output["cohorts"][key]["oos"]
        if oos.get("p_value") is not None:
            oos["bonferroni_p_value"] = min(1.0, oos["p_value"] * len(keys))
        output["cost_sensitivity"][key] = {}
        for multiplier in (1.5, 2.0):
            full = metrics_for_rows(rows, cost_multiplier=multiplier)
            oos_rows = [r for r in rows if r["cohort"] == "oos"]
            oos_metrics = metrics_for_rows(oos_rows, cost_multiplier=multiplier)
            oos_net_r = [r["gross_R"] - r["cost_roundtrip_price_units"] * multiplier / r["stop_dist"] for r in oos_rows]
            output["cost_sensitivity"][key][f"x{multiplier:g}"] = {
                "full": full, "oos": oos_metrics,
                "oos_expectancy_R": float(np.mean(oos_net_r)) if oos_net_r else None,
            }
    # All variants have identical entry timestamps, so paired comparisons are exact.
    reference_key = "B_EOD_only"
    reference = {r["entry_ts"]: r for r in rows_by_variant[reference_key]}
    paired_raw = {}
    for key, rows in rows_by_variant.items():
        if key == reference_key:
            continue
        differences = []
        usd_differences = []
        for row in rows:
            other = reference[row["entry_ts"]]
            differences.append(row["net_R_snapshot"] - other["net_R_snapshot"])
            usd_differences.append(row["net_usd_per_lot_snapshot"] - other["net_usd_per_lot_snapshot"])
        paired_raw[key] = (differences, usd_differences)
    # Holm adjustment across the secondary paired family.
    ordered = sorted(paired_raw, key=lambda k: (_mean_stats(paired_raw[k][0])["p_value"] if _mean_stats(paired_raw[k][0])["p_value"] is not None else 1.0, k))
    running_max = 0.0
    adjusted = {}
    m = len(ordered)
    for rank, key in enumerate(ordered):
        p = _mean_stats(paired_raw[key][0])["p_value"]
        p = 1.0 if p is None else p
        value = min(1.0, (m - rank) * p)
        running_max = max(running_max, value)
        adjusted[key] = running_max
    for key, (differences, usd_differences) in paired_raw.items():
        stats_r = _mean_stats(differences)
        stats_r["paired_usd_per_lot_mean_difference"] = float(np.mean(usd_differences))
        stats_r["paired_usd_per_lot_bootstrap"] = _bootstrap_mean(usd_differences)
        stats_r["holm_p_value"] = adjusted[key]
        output["paired_vs_eod"][key] = stats_r
    output["primary_comparison"] = {
        "comparison": "A_200pip_TP minus B_EOD_only",
        "result": output["paired_vs_eod"].get("A_200pip_TP"),
        "interpretation": "positive difference favours the fixed 200-pip TP",
    }
    return output


def add_regimes(df: pd.DataFrame, rows_by_variant: dict[str, list[dict]]) -> None:
    """Add causal regime tags and calendar/NY buckets to every trade row."""
    all_rows = [r for rows in rows_by_variant.values() for r in rows]
    # Tags are entry-specific and identical across variants; calculate once using
    # the first variant's ledger and reuse by entry timestamp.
    tags = USD.regime_tags(df, all_rows[:len(next(iter(rows_by_variant.values())))])
    for rows in rows_by_variant.values():
        for row in rows:
            tag = tags.get(row["entry_ts"], {})
            row["volatility_regime"] = tag.get("volatility", "unknown")
            row["trend_regime"] = tag.get("trend", "unknown")
            row["htf_bias"] = tag.get("htf_bias", "unknown")
            row["session_regime"] = tag.get("session", "other")
            minute = int(row["signal_utc_minute"])
            row["ny_bucket"] = ("ny_13_16_utc" if minute < 16 * 60 else
                                "ny_16_19_utc" if minute < 19 * 60 else "ny_19_21_utc")
            ts = pd.Timestamp(row["entry_ts"])
            row["entry_month"] = ts.strftime("%Y-%m")
            row["entry_year"] = str(ts.year)


def regime_analysis(rows_by_variant: dict[str, list[dict]]) -> list[dict]:
    dimensions = {
        "volatility": "volatility_regime", "trend": "trend_regime", "htf_bias": "htf_bias",
        "session": "session_regime", "ny_bucket": "ny_bucket",
        "month": "entry_month", "year": "entry_year",
    }
    output = []
    for key, rows in rows_by_variant.items():
        for dimension, field in dimensions.items():
            groups = sorted({str(r.get(field, "unknown")) for r in rows})
            for group in groups:
                selected = [r for r in rows if str(r.get(field, "unknown")) == group]
                oos = [r for r in selected if r.get("cohort") == "oos"]
                full_metrics = metrics_for_rows(selected)
                oos_metrics = metrics_for_rows(oos)
                output.append({
                    "variant": key, "dimension": dimension, "regime": group,
                    "n_trades": full_metrics["n_trades"], "net_usd_per_lot": full_metrics["net_usd"],
                    "expectancy_R": full_metrics["expectancy_R"], "profit_factor": full_metrics["profit_factor"],
                    "oos_n_trades": oos_metrics["n_trades"], "oos_net_usd_per_lot": oos_metrics["net_usd"],
                    "oos_expectancy_R": oos_metrics["expectancy_R"],
                })
    return output


def json_safe(value: Any) -> Any:
    """Convert numpy/pandas values and non-finite floats to strict JSON values."""
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime)):
        return str(value)
    return value
