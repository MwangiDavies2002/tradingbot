"""simulation.py
────────────────────────────────────────────────────────────────────────────────
Event / entry / exit simulation engine for the research lab.

Execution model (enforced & unit-tested):
  * decision time   = completion of the signal bar i (all indicator values
                      at bar i come from bars <= i)
  * order entry     = the OPEN of bar i+1 (next valid bar, same session)
  * fill time       = bar i+1's open price; nothing same-bar is filled at
                      signal time — no same-bar future information
  * exits           = fixed holding horizons, end-of-session, structural
                      stop (e.g. below the drive's low), ATR stop, fixed R
                      targets, and fixed pip targets (profit_target_pips ×
                      explicit pip_size). Intrabar ambiguity resolves
                      CONSERVATIVELY: if a bar touches both the stop and a
                      target, the stop wins (no lower-timeframe data to
                      disambiguate — documented limitation); if the exit
                      bar also breaches the stop, the stop exit is recorded.

Cost model mirrors the repo's ORB/momentum convention: half-spread +
slippage per fill, applied on entry AND exit, expressed in R via the
initial stop distance.

Research-only: this engine never produces orders.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from zoneinfo import ZoneInfo

from app.quant.lab import conditions as C
from app.quant.lab import stats as S

DEFAULT_TZ = "Europe/Berlin"


# ── frame preparation ─────────────────────────────────────────────────────────

def prepare_frame(records, session_tz: str = DEFAULT_TZ) -> tuple[pd.DataFrame, int]:
    """records: [(epoch_s, o, h, l, c, v)] → canonical lab frame.
    Dedupes timestamps, sorts, adds ts/date/mod columns."""
    tz = ZoneInfo(session_tz)
    df = pd.DataFrame(records, columns=["time", "open", "high", "low", "close", "volume"])
    n_raw = len(df)
    df = df.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    dupes = n_raw - len(df)
    df["ts"] = pd.to_datetime(df["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
    bt = df["ts"].dt.tz_convert(tz)
    df["date"] = bt.dt.date
    df["mod"] = bt.dt.hour * 60 + bt.dt.minute
    return df, dupes


# ── series computation ────────────────────────────────────────────────────────

def compute_series(usage: dict[str, dict | None], df: pd.DataFrame) -> tuple[dict[str, pd.Series], list[str]]:
    """usage: {series_name: params dict}. Returns (computed, warnings)."""
    from app.quant.lab import indicators as I
    warnings: list[str] = []
    if not usage:
        return {}, ["no indicators requested"]
    usable, why = I.volume_is_usable(df)
    for name in sorted(usage):
        if name not in I.SERIES:
            raise ValueError(f"unknown indicator '{name}' — available: {sorted(I.SERIES)}")
        if name in ("session_vwap", "anchored_vwap") and not usable:
            warnings.append(f"'{name}' falls back to typical-price mean: {why}")
    computed = {name: I.compute_series(name, df, params or {}) for name, params in usage.items()}
    # raw price series are always available as condition operands
    computed["close"] = df["close"]
    computed["open"] = df["open"]
    computed["high"] = df["high"]
    computed["low"] = df["low"]
    return computed, warnings


# ── splits ────────────────────────────────────────────────────────────────────

def chronological_splits(dates: list, embargo_days: int = 1,
                         fractions=(0.5, 0.25)) -> dict[str, set]:
    """Chronological dev/val/oos split over UNIQUE event dates. Boundary
    purging is applied afterwards by `purge_boundaries`."""
    uniq = sorted(set(dates))
    n = len(uniq)
    if n < 10:
        # too thin to split honestly: everything is dev-val, OOS empty
        return {"dev": set(uniq), "val": set(uniq), "oos": set()}
    i_val = int(n * fractions[0])
    i_oos = int(n * (fractions[0] + fractions[1]))
    return {"dev": set(uniq[:i_val]),
            "val": set(uniq[i_val:i_oos]),
            "oos": set(uniq[i_oos:])}


def purge_boundaries(splits: dict[str, set], embargo_days: int) -> dict[str, set]:
    """Drop event dates within `embargo_days` of a dev/val or val/oos
    boundary from ALL cohorts (overlapping-observation leakage guard)."""
    import datetime as _dt
    if embargo_days <= 0:
        return splits
    sample = next(iter(splits["dev"]), next(iter(splits["val"]), next(iter(splits["oos"]), None)))
    if not isinstance(sample, _dt.date):
        return splits
    boundaries = []
    if splits["dev"] and splits["val"]:
        boundaries += (max(splits["dev"]), min(splits["val"]))
    if splits["val"] and splits["oos"]:
        boundaries += (max(splits["val"]), min(splits["oos"]))
    for b in boundaries:
        for cohort in splits:
            splits[cohort] = {
                d for d in splits[cohort] if abs((d - b).days) > embargo_days or d == b
            }
    return splits


# ── simulation ────────────────────────────────────────────────────────────────

def cost_roundtrip_pts(spread_pts: float, slippage: float) -> float:
    """Half-spread + slippage per fill, entry AND exit."""
    return (spread_pts / 2.0 + slippage) * 2.0


def simulate_variant(df: pd.DataFrame, computed: dict[str, pd.Series],
                     entry_cond: dict, config: dict) -> dict:
    """Run one variant: triggers → trades with all exit horizons and cost
    scenarios. Returns a raw results dict with events, trades and cohort
    summaries."""
    from app.quant.lab import indicators as I

    direction = config.get("direction", "long")
    if direction not in ("long", "short"):
        raise ValueError(f"direction must be 'long' or 'short', got {direction!r}")

    entry_after = int(config.get("entry_after_min", 5))
    entry_until = int(config.get("entry_until_min", 16 * 60 + 30))
    eod_min = int(config.get("eod_min", 17 * 60 + 30))
    horizons = [h for h in (config.get("exit_horizons_min") or []) if h != "eod"]
    include_eod = "eod" in (config.get("exit_horizons_min") or ["eod"])
    horizons = [int(h) for h in horizons]

    stop_cfg = config.get("stop") or {}
    stop_mode = stop_cfg.get("mode", "structure")
    if stop_mode not in ("structure", "atr", "none"):
        raise ValueError(f"stop.mode must be structure|atr|none, got {stop_mode!r}")
    buffer_atr = float(stop_cfg.get("buffer_atr", 0.25))
    atr_n = int(stop_cfg.get("atr_n", 14))
    atr_mult = float(stop_cfg.get("atr_mult", 1.0))

    max_per_day = int(config.get("max_trades_per_day", 1))
    cost_scenarios = config.get("cost_scenarios") or {"snapshot": 8.8, "zero": 0.0}
    slippage = float(config.get("slippage_pts", 0.01))

    # fixed price target: profit_target_pips × pip_size (explicit, verified —
    # never assumed). Falls back to the legacy key fixed_target_pips.
    target_pips = config.get("profit_target_pips",
                             config.get("fixed_target_pips"))
    target_dist = None
    pip_size = None
    if target_pips is not None:
        pip_size = config.get("pip_size")
        if pip_size is None:
            raise ValueError(
                "profit_target_pips requires an explicit config['pip_size'] "
                "(verified instrument pip definition) — refusing to assume one")
        pip_size = float(pip_size)
        if pip_size <= 0:
            raise ValueError(f"pip_size must be > 0, got {pip_size}")
        target_dist = float(target_pips) * pip_size

    if stop_mode == "structure":
        structure_level = stop_cfg.get("structure_series")
        if not structure_level:
            raise ValueError("stop.mode=structure requires stop.structure_series (name of a computed series)")
        if structure_level not in computed:
            raise ValueError(f"stop.structure_series '{structure_level}' is not a computed series — add it to the config's indicators")

    cond = C.evaluate(entry_cond, computed)
    cond_np = cond.to_numpy()
    mods = df["mod"].to_numpy()
    dates = df["date"].to_numpy()
    ts = df["ts"]
    opens = df["open"].to_numpy(float)
    highs = df["high"].to_numpy(float)
    lows = df["low"].to_numpy(float)
    closes = df["close"].to_numpy(float)

    # candidate trigger bars = first condition bar per day (max-per-day caps trades)
    sig_idx = np.flatnonzero(cond_np & (mods >= entry_after) & (mods <= entry_until))
    if len(sig_idx) == 0:
        return {"events": [], "trades": [], "note": "no trigger bars qualified"}

    # per-day first trigger only when max_per_day == 1 (conventional single shot)
    if max_per_day == 1:
        first_of_day = {}
        for i in sig_idx:
            d = dates[i]
            if d not in first_of_day:
                first_of_day[d] = i
        sig_idx = np.array(sorted(first_of_day.values()))

    atr_series = None
    if stop_mode == "atr" or (stop_mode == "structure" and stop_cfg.get("buffer_mode", "atr") == "atr"):
        atr_series = I.compute_series("atr", df, {"n": atr_n})

    wins_bars = df["ts"].astype("int64").to_numpy()   # ns since epoch (tz-free ints)

    events = []
    trades = []
    per_day_taken: dict = {}
    busy_until_i = -1                     # position occupies trigger bars until this idx

    for i in sig_idx:
        d = dates[i]
        per_day_taken[d] = per_day_taken.get(d, 0)
        if per_day_taken[d] >= max_per_day:
            continue
        if i <= busy_until_i:
            continue
        j = i + 1
        if j >= len(df) or dates[j] != d:
            continue                       # no same-session next bar → no entry
        entry_px = opens[j]
        entry_ts = ts.iloc[j]
        # decide stop distance
        if stop_mode == "structure":
            lvl = float(computed[config["stop"]["structure_series"]].iloc[i])
            if not np.isfinite(lvl):
                continue                   # insufficient data — no fabricated stop
            eps = 0.0
            if stop_cfg.get("buffer_mode", "atr") == "atr":
                a_now = float(atr_series.iloc[i]) if atr_series is not None else float("nan")
                eps = buffer_atr * (a_now if np.isfinite(a_now) and a_now > 0 else 0.0)
            else:
                eps = float(stop_cfg.get("buffer_pts", 0.0))
            if direction == "long":
                stop_level = lvl - eps
            else:
                stop_level = lvl + eps
            stop_dist = abs(entry_px - stop_level)
        elif stop_mode == "atr":
            a_now = float(atr_series.iloc[i])
            if not np.isfinite(a_now) or a_now <= 0:
                continue
            stop_dist = atr_mult * a_now
            stop_level = entry_px - stop_dist if direction == "long" else entry_px + stop_dist
        else:                              # 'none' → R = 1 price-unit-scaled sigma via cost model only
            stop_dist = float(stop_cfg.get("r_distance_pts", 10.0))
            if stop_dist <= 0:
                raise ValueError("stop.mode=none requires stop.r_distance_pts > 0 (the R unit)")
            stop_level = None

        if stop_dist <= 0:
            continue

        ev = {"date": str(d),
              "trigger_ts": str(ts.iloc[i]), "entry_ts": str(entry_ts),
              "entry_px": round(entry_px, 6), "stop_dist": round(stop_dist, 6)}
        if target_dist is not None:
            tgt_px = entry_px + target_dist * (1 if direction == "long" else -1)
            ev["profit_target_pips"] = float(target_pips)
            ev["target_px"] = round(tgt_px, 6)
        events.append(ev)

        # exits per horizon — all horizons belong to ONE trade event, so the
        # daily budget is consumed once per event, not once per horizon row
        n_trades_before = len(trades)
        for h in (horizons + ["eod"] if include_eod else horizons):
            if h == "eod":
                e_row = _session_eod_index(dates, mods, j, eod_min)
            else:
                # last bar fully inside the horizon window after entry
                horizon_ts = entry_ts + pd.Timedelta(minutes=int(h))
                e_row = int(np.searchsorted(wins_bars, int(horizon_ts.value))) - 1
                if e_row < j:
                    e_row = j
                if e_row >= len(df) or dates[e_row] != d:
                    e_row = _last_index_of_date(dates, d, before=e_row)
            if e_row is None or e_row < j:
                continue
            e = e_row
            exit_reason = "eod" if h == "eod" else f"hold_{h}min"

            # stop scan between entry and exit bar (conservative first touch)
            exit_px = closes[e]
            exit_i = e
            stop_first = False
            if stop_level is not None:
                if direction == "long":
                    seg = lows[j:e + 1]
                    hit = np.flatnonzero(seg <= stop_level)
                else:
                    seg = highs[j:e + 1]
                    hit = np.flatnonzero(seg >= stop_level)
                if len(hit):
                    exit_i = j + int(hit[0])
                    exit_px = stop_level
                    exit_reason = "stop"
                    stop_first = True

            # fixed targets: pip-based (profit_target_pips) and/or R-based
            # (targets_R). The EARLIEST target touch wins. If a bar touches
            # both the stop and a target, the STOP wins (conservative
            # resolution — no lower-timeframe data available to
            # disambiguate; documented limitation).
            target_candidates = []
            if target_dist is not None and not stop_first:
                tp_px = entry_px + target_dist * (1 if direction == "long" else -1)
                if direction == "long":
                    seg = highs[j:e + 1]
                    hit = np.flatnonzero(seg >= tp_px)
                else:
                    seg = lows[j:e + 1]
                    hit = np.flatnonzero(seg <= tp_px)
                if len(hit):
                    m = j + int(hit[0])
                    if m <= e:
                        target_candidates.append(
                            (m, tp_px, f"target_{float(target_pips):g}pips"))
            for tp_mult in (config.get("targets_R") or []):
                if stop_first:
                    break
                tp_px = entry_px + tp_mult * stop_dist * (1 if direction == "long" else -1)
                if direction == "long":
                    seg = highs[j:e + 1]
                    hit = np.flatnonzero(seg >= tp_px)
                else:
                    seg = lows[j:e + 1]
                    hit = np.flatnonzero(seg <= tp_px)
                if len(hit):
                    m = j + int(hit[0])
                    if m <= e:
                        target_candidates.append((m, tp_px, f"target_{tp_mult:g}R"))
            if target_candidates:
                m, px, label = min(target_candidates, key=lambda c: c[0])
                exit_i = m
                exit_px = px
                exit_reason = label

            raw = (exit_px - entry_px) if direction == "long" else (entry_px - exit_px)
            gross_R = raw / stop_dist
            trades.append({
                "date": str(d), "trigger_ts": str(ts.iloc[i]),
                "entry_ts": str(entry_ts), "exit_ts": str(ts.iloc[exit_i]),
                "horizon": h, "exit_reason": exit_reason,
                "entry_px": round(entry_px, 6), "exit_px": round(exit_px, 6),
                "gross_R": round(gross_R, 6),
                "pip_movement": round(raw / pip_size, 2) if pip_size else None,
                "side": direction, "stop_dist": round(stop_dist, 6),
            })
            busy_until_i = max(busy_until_i, exit_i)
        # end horizons
        if len(trades) > n_trades_before:
            per_day_taken[d] += 1        # one event = one daily-budget unit

    return {"events": events, "trades": trades}


def _last_index_of_date(dates, d, before=None):
    idx = np.flatnonzero(dates == d)
    if len(idx) == 0:
        return None
    if before is not None:
        idx = idx[idx <= before]
    return int(idx[-1]) if len(idx) else None


def _session_eod_index(dates, mods, j, eod_min):
    d = dates[j]
    idx = np.flatnonzero((dates == d) & (mods <= eod_min))
    return int(idx[-1]) if len(idx) else None


# ── cohort assembly + metrics ─────────────────────────────────────────────────

def summarize_trades(events: list, trades: list, config: dict,
                     bootstrap: bool = False, seed: int = 1234) -> dict:
    """Split trades into chronological cohorts, apply cost scenarios, compute
    all metrics + independent-event counts + overlap detection."""
    spread_scenarios = config.get("cost_scenarios") or {"snapshot": 8.8}
    slippage = float(config.get("slippage_pts", 0.0))
    embargo = int(config.get("embargo_days", 1))

    trade_dates = [t["date"] for t in trades]
    splits = chronological_splits(trade_dates, embargo_days=embargo,
                                  fractions=tuple(config.get("split_fractions") or (0.5, 0.25)))
    splits = purge_boundaries(splits, embargo)

    # independent event dates (unique dates with a trade) + overlap detection
    def overlap_count(trs):
        ordered = sorted(trs, key=lambda t: t["entry_ts"])
        c = 0
        for a, b in zip(ordered, ordered[1:]):
            if b["entry_ts"] < a["exit_ts"]:
                c += 1
        return c

    out = {
        "events_n": len(events),
        "trades_n": len(trades),
        "independent_event_dates": len({t["date"] for t in trades}),
        "independent_event_dates_by_cohort": {
            k: len({t["date"] for t in trades if t["date"] in v})
            for k, v in splits.items()},
        "overlapping_trade_pairs": overlap_count(trades),
        "split_sizes": {k: len(v) for k, v in splits.items()},
        "split_dates_first_last": {
            k: ([min(v), max(v)] if v else []) for k, v in splits.items()},
        "cohorts": {},
    }

    for scenario, spread in spread_scenarios.items():
        cost_R = None
        per_cohort = {}
        for cohort, date_set in splits.items():
            trs = [t for t in trades if t["date"] in date_set]
            if not cost_R:
                cost_R = {}
            rs = []
            for t in trs:
                cpts = cost_roundtrip_pts(float(spread), slippage)
                cr = cpts / t["stop_dist"] if t["stop_dist"] > 0 else 0.0
                rs.append(t["gross_R"] - cr)
            per_cohort[cohort] = {
                **S.cohort_metrics(rs, bootstrap=bootstrap, seed=seed),
                "gross_expectancy_R": S.mean_r([t["gross_R"] for t in trs]),
                "cost_R_per_trade": round(cost_roundtrip_pts(float(spread), slippage) /
                                          (sum(t["stop_dist"] for t in trs) / len(trs)), 6) if trs else None,
            }
        out["cohorts"][scenario] = per_cohort

    # result concentration (top-1 / top-3 share of positive gross R, all trades)
    positives = sorted((t["gross_R"] for t in trades if t["gross_R"] > 0), reverse=True)
    total_pos = sum(positives)
    out["concentration"] = {
        "positive_gross_R_total": round(total_pos, 4),
        "top1_share": round(positives[0] / total_pos, 4) if total_pos > 0 else None,
        "top3_share": round(sum(positives[:3]) / total_pos, 4) if total_pos > 0 else None,
    }
    return out


# ── orchestration-level helper ────────────────────────────────────────────────

def cost_survival(cohort_block: dict, ordered_scenarios: list[str],
                  n_min: int = 10) -> bool | None:
    """True when OOS expectancy stays positive as costs step up through
    `ordered_scenarios` (e.g. optimistic → snapshot → stressed)."""
    oos = cohort_block.get("oos")
    if not oos:
        return None
    exps = [oos.get(s, {}).get("expectancy_R") for s in ordered_scenarios
            if s in oos]
    vals = [e for e in exps if e is not None]
    if len(vals) < 2 or any(m.get("n", 0) < n_min for m in (oos.get(s, {}) for s in ordered_scenarios if s in oos)):
        return None
    return all(v > 0 for v in vals)
