"""supply_demand.py
────────────────────────────────────────────────────────────────────────────────
Supply & Demand strategy family for the General Research Lab.

Zones (Phase 3)
    A zone is a consolidation BASE immediately followed by an impulsive
    DEPARTURE. Detection is purely causal: a zone is only registered once
    its departure candles have COMPLETED, and its availability timestamp is
    that completion time. No candle after the departure is ever read, so a
    zone provably existed at every later decision time.

    * base candles: a trailing run of small-range candles (range ≤ k × ATR)
      immediately before the departure; configurable min/max duration,
      optional body/range characteristics; single- and multi-candle bases.
    * departure: ATR-normalised displacement |close[dep_end] − close[base_end]|
      / ATR[base_end] over a configurable number of departure candles.
      Classed weak vs strong by a configurable ATR threshold; optionally
      must close beyond the base's structure extreme.
    * demand = bullish departure, supply = bearish departure. Boundaries:
      proximal = base edge first reached on the return, distal = far edge
      (wick range or body-only, configurable).
    * quality (tracked causally on the entry timeframe): fresh vs tested,
      touch count, partial vs full mitigation, age, invalidation
      (close beyond distal), departure strength, distance from price.

Entry models (Phase 4) — independent rows, independently reported:
    S1 first_touch      — limit fill at proximal/mid/penetration depth on a
                          valid return; no confirmation candle required
    S2 rejection        — price enters the zone; confirmation candle
                          (close back outside / wick rejection / engulfing);
                          entry only after the confirmation candle closes
    S3 structure        — price enters the zone; entry after a close beyond
                          the most recent CONFIRMED lower-timeframe swing
                          (BoS continuation or ChoCH reversal) in the expected
                          direction — swings are the repo's confirmed fractals
    S4 sweep/reclaim    — sweep of an explicit liquidity level (most recent
                          confirmed swing extreme, or a trailing N-bar
                          extreme) reclaimed within a configurable window;
                          sweep and reclaim are timed and recorded separately

Multi-timeframe (Phase 5)
    Zones are aggregated from the dataset's native candles to `zone_tf_min`;
    entries run on `entry_tf_min` (native by default). Each aggregated HTF
    candle is used only after it is COMPLETE. The availability rule — an
    entry bar may act on a zone only if the entry bar COMPLETES strictly
    after the zone's availability timestamp — is enforced everywhere.
    HTF trend (EMA / confirmed-swing structure), previous day high/low,
    VWAP alignment and a volatility-rank filter are all pure functions of
    completed candles and are exposed as separate experiment dimensions via
    the variant grid — never silently additive confluence.

Risk & exits (Phase 6)
    Stop beyond the distal boundary (± ATR/point buffer), beyond the
    trigger/confirmation candle, or an ATR multiple from entry. Fixed-R
    targets, opposing-zone target, previous-swing target, partial TP,
    break-even, ATR trailing, maximum holding period, session-close exit.
    Intrabar ordering is unknown → the STOP always wins a same-bar contest
    with a target (conservative). Costs are half-spread + slippage per fill
    in the dataset's own price units; ATR-normalised thresholds are the
    default so no pip/point meaning is transferred across instruments.

Position sizing (research reporting only) uses the curated instrument spec;
missing spec fields are reported UNVERIFIED — never invented.

Research only: this module produces reports; it never places orders.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from app.quant.lab import indicators as I
from app.quant.lab import stats as S

SD_CODE_VERSION = "sd-1.0.0"

ENTRY_MODELS = ("first_touch", "rejection", "structure", "sweep_reclaim")
STRENGTH_MODES = ("any", "weak", "strong")
BASE_TYPE_MODES = ("any", "single", "multi")
REJECTION_MODES = ("close_back_outside", "wick_rejection", "engulfing")
STOP_MODES = ("distal", "trigger_bar", "atr")
BOUNDARY_MODES = ("range", "body")
HTF_TREND_MODES = ("off", "ema_align", "structure_align", "ema_align+structure_align",
                   "ema_counter")


# ── default configuration ─────────────────────────────────────────────────────

SD_DEFAULT = {
    "engine": "lab",
    "family": "supply_demand",
    "name": "Supply & Demand — controlled comparisons",
    "experiment_mode": "controlled_comparisons",   # staged grid, frozen baseline
    "sides": ["demand", "supply"],
    # zone detection
    "zone_tf_min": 60,              # H1 zones when the dataset is ≤ M15
    "entry_tf_min": 0,              # 0 = dataset native timeframe for entries
    "base_candles_min": 1,
    "base_candles_max": 6,
    "base_max_range_atr": 0.8,      # base candle range ≤ k × ATR (cross-instrument)
    "base_max_body_frac": 0.0,      # 0 = any body shape; else body ≤ frac × range
    "zone_boundary": "range",       # range (wicks) or body
    "departure_candles": 1,
    "departure_min_atr": 1.5,       # min ATR-normalised displacement (weak floor)
    "departure_strong_atr": 3.0,    # ≥ this is a strong impulsive departure
    "require_structure_break": True,  # departure close must exceed the base extreme
    "zone_age_max_bars": 0,         # 0 = unlimited (in entry bars)
    "atr_n": 14,
    # zone quality filters (each is an experiment dimension)
    "freshness": "any",
    "base_type_filter": "any",
    "strength_filter": "any",
    # entry
    "entry_models": ["first_touch"],        # custom grid expands these
    "first_touch_level": "proximal",        # proximal | mid | depth
    "first_touch_depth_pct": 50.0,          # % of zone depth beyond proximal
    "rejection_mode": "close_back_outside",
    "confirm_window": 3,
    "entry_method": "next_open",            # next_open | confirm_close
    "structure_swing_lookback": 3,
    "structure_swing_confirm": 2,
    "structure_window": 12,
    "liquidity_lookback": 12,
    "reclaim_window": 3,
    # higher-TF / reference filters (experiment dimensions)
    "htf_trend": "off",
    "htf_ema_period": 20,
    "ref_level_filter": "off",      # off | pdh_pdl | vwap_align | atr_rank
    # exits & risk
    "stop_mode": "distal",                  # distal | trigger_bar | atr
    "stop_buffer_mode": "atr",              # atr | pts
    "stop_buffer_atr": 0.25,
    "stop_buffer_pts": 0.0,
    "atr_stop_distance_mult": 1.5,          # only for stop_mode="atr"
    "targets_R": [2.0],
    "zone_target": False,                   # target the opposing zone's proximal
    "swing_target": False,
    "partial_tp_R": 0.0,                    # 0 = off
    "partial_fraction": 0.5,
    "break_even_R": 0.0,                    # 0 = off
    "trailing_atr_mult": 0.0,               # 0 = off
    "max_hold_bars": 96,
    "eod_exit": False,
    "eod_min": 23 * 60 + 59,
    # gating
    "max_trades_per_zone": 1,
    "max_open_positions": 1,                # enforced = 1 (overlap-free results)
    "max_trades": 5000,
    # entry window (minutes of day, session tz)
    "entry_after_min": 0,
    "entry_until_min": 24 * 60 - 1,
    # costs (dataset price units — never pip-transferred across instruments)
    "cost_scenarios": {"zero": 0.0, "snapshot": 2.0, "stressed": 5.0},
    "slippage_pts": 0.0,
    # statistics
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "UTC",
    "max_variants": 40,
    # sizing (report-only)
    "risk_pct": 0.5,
    "account_equity": 10000.0,
}


# ── frame aggregation ─────────────────────────────────────────────────────────

from app.quant.lab.simulation import prepare_frame  # noqa: E402  (shared, tested)


def aggregate(df: pd.DataFrame, native_sec: int, mult_sec: int,
              session_tz: str) -> tuple[pd.DataFrame, int]:
    """Aggregate a prepared lab frame to `mult_sec` candles. Buckets are
    floor-m-aligned on UTC epoch (exact when the bucket divides a day, which
    all supported zone timeframes do; whole-hour timezone offsets preserve the
    alignment). The aggregated candle's `time`/`ts` is its COMPLETION time —
    the end of the last native bucket it contains. Buckets that contain fewer
    than half the expected native bars are partial wrap-around sessions
    (session open/close, weekend stubs) and are DROPPED — conservative."""
    if mult_sec % native_sec:
        raise ValueError(f"aggregation factor mismatch: {mult_sec}s is not a "
                         f"multiple of {native_sec}s")
    if mult_sec == native_sec:
        return df.copy(), 0
    bucket = (df["time"].to_numpy() // mult_sec).astype("int64")
    g = df.assign(_bucket=bucket)
    # operate on numpy groups for speed
    t = df["time"].to_numpy()
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    v = df["volume"].to_numpy(float)
    from app.quant.lab.simulation import cost_roundtrip_pts  # noqa: F401 (anchor import)
    starts = np.flatnonzero(np.r_[True, bucket[1:] != bucket[:-1]])
    ends = np.r_[starts[1:], len(bucket)]
    recs = []
    dropped = 0
    n_expected = max(1, mult_sec // native_sec)
    for s, e in zip(starts, ends):
        count = e - s
        if count < max(1, n_expected // 2):
            dropped += 1
            continue
        recs.append((int((bucket[s] + 1) * mult_sec),
                     float(o[s]), float(h[s:e].max()), float(lo[s:e].min()),
                     float(c[e - 1]), float(v[s:e].sum())))
    out, _ = prepare_frame(recs, session_tz)
    return out, dropped


# ── zone detection (causal) ───────────────────────────────────────────────────

def detect_zones(htf: pd.DataFrame, cfg: dict) -> list[dict]:
    """Scan completed HTF bars for base→departure patterns.

    For each completed bar i (candidate LAST departure candle):
      base = the up-to-`base_candles_max` trailing run of consolidation
             candles ending at i−dep_len, each with range ≤ base_max_range_atr ×
             ATR computed causally (ATR at that candle uses data ≤ it);
      departure = the `departure_candles` candles i−dep_len+1 … i, accepted
             when the ATR-normalised displacement ≥ departure_min_atr,
             optionally closed beyond the base's structure extreme.
    The zone's availability timestamp is bar i's completion time. Accepted
    zones jump the cursor so bases never overlap a departure.
    """
    base_min = max(1, int(cfg.get("base_candles_min", 1)))
    base_max = max(base_min, int(cfg.get("base_candles_max", 6)))
    dep_len = max(1, int(cfg.get("departure_candles", 1)))
    max_range_atr = float(cfg.get("base_max_range_atr", 0.8))
    max_body_frac = float(cfg.get("base_max_body_frac", 0.0))
    body_only = cfg.get("zone_boundary", "range") == "body"
    dep_min_atr = float(cfg.get("departure_min_atr", 1.5))
    strong_atr = float(cfg.get("departure_strong_atr", 3.0))
    need_break = bool(cfg.get("require_structure_break", True))

    n = len(htf)
    if n < base_min + dep_len + int(cfg.get("atr_n", 14)) + 2:
        return []
    atr = I.atr(htf, int(cfg.get("atr_n", 14))).to_numpy(float)
    opens = htf["open"].to_numpy(float)
    highs = htf["high"].to_numpy(float)
    lows = htf["low"].to_numpy(float)
    closes = htf["close"].to_numpy(float)
    ts = htf["time"].to_numpy()   # completion epoch seconds

    zones: list[dict] = []
    i = int(cfg.get("atr_n", 14)) + 1
    while i < n:
        base_end = i - dep_len
        atr_ref = atr[base_end]
        if not np.isfinite(atr_ref) or atr_ref <= 0:
            i += 1
            continue
        run = 0
        while run < base_max:
            k = base_end - run
            if k < 1:
                break
            rng = highs[k] - lows[k]
            if not np.isfinite(rng) or rng <= 0 or rng > max_range_atr * atr[k]:
                break
            if max_body_frac > 0 and abs(closes[k] - opens[k]) > max_body_frac * rng:
                break
            run += 1
        if run < base_min:
            i += 1
            continue
        base_start = base_end - run + 1
        dep_start = i - dep_len + 1
        if dep_start <= base_end:
            i += 1
            continue
        b_hi = float(np.max(highs[base_start:base_end + 1]))
        b_lo = float(np.min(lows[base_start:base_end + 1]))
        if body_only:
            b_hi = float(np.max(np.maximum(opens[base_start:base_end + 1],
                                           closes[base_start:base_end + 1])))
            b_lo = float(np.min(np.minimum(opens[base_start:base_end + 1],
                                           closes[base_start:base_end + 1])))
        disp = closes[i] - closes[base_end]
        if disp == 0:
            i += dep_len
            continue
        strength = abs(disp) / atr_ref
        if strength < dep_min_atr:
            i += dep_len
            continue
        direction = "demand" if disp > 0 else "supply"
        if need_break:
            if direction == "demand" and closes[i] <= b_hi:
                i += dep_len
                continue
            if direction == "supply" and closes[i] >= b_lo:
                i += dep_len
                continue
        strength_class = "strong" if strength >= strong_atr else "weak"
        if direction == "demand":
            proximal, distal = b_hi, b_lo
        else:
            proximal, distal = b_lo, b_hi
        zones.append({
            "zone_id": len(zones),
            "direction": direction,
            "proximal": round(proximal, 8),
            "distal": round(distal, 8),
            "base_candles": int(run),
            "base_type": "single" if run == 1 else "multi",
            "base_start_ts": int(ts[base_start]),
            "base_end_ts": int(ts[base_end]),
            "departure_start_ts": int(ts[dep_start]),
            "confirmed_ts": int(ts[i]),     # availability = departure completion
            "departure_strength": round(float(strength), 6),
            "strength_class": strength_class,
            "timeframe": cfg.get("_zone_tf_label", ""),
            "distance_at_confirmation": 0.0,   # filled below
        })
        i += dep_len    # a departure belongs to exactly one zone
    return zones


# ── zone pass-1: quality timeline per zone (vectorised, causal) ───────────────

def classify_zone_touches(zones: list[dict], df_e: pd.DataFrame) -> dict:
    """Per-zone quality timeline over the ENTRY-timeframe frame.

    For every zone: all touch indices (bar range reaches into the zone) WITH
    their running touch numbers, the first full-mitigation bar (touch traded
    beyond the zone midline), and the invalidation bar (close beyond distal —
    after which every touch is dropped as the zone no longer exists).

    Touch events begin only at the first entry bar that COMPLETES strictly
    after the zone's confirmed_ts — the availability rule."""
    opens = df_e["open"].to_numpy(float)
    highs = df_e["high"].to_numpy(float)
    lows = df_e["low"].to_numpy(float)
    closes = df_e["close"].to_numpy(float)
    ts_e = df_e["time"].to_numpy()
    out = {}
    n = len(df_e)
    for z in zones:
        # first entry bar completing STRICTLY after the zone confirmation
        start = int(np.searchsorted(ts_e, z["confirmed_ts"], side="right"))
        st = {"available_index": start, "touch_bars": [], "touch_numbers": [],
              "invalidated_index": None, "fully_mitigated_index": None}
        if start >= n:
            out[z["zone_id"]] = st
            continue
        seg_o = slice(start, n)
        lo_seg, hi_seg, cl_seg = lows[seg_o], highs[seg_o], closes[seg_o]
        if z["direction"] == "demand":
            touched = (lo_seg <= z["proximal"]) & (hi_seg >= z["distal"])
            beyond_mid = lo_seg <= (z["proximal"] + z["distal"]) / 2.0
            invalid = cl_seg < z["distal"]
        else:
            touched = (hi_seg >= z["proximal"]) & (lo_seg <= z["distal"])
            beyond_mid = hi_seg >= (z["proximal"] + z["distal"]) / 2.0
            invalid = cl_seg > z["distal"]
        t_idx = np.flatnonzero(touched)
        if len(t_idx):
            st["touch_bars"] = (t_idx + start).tolist()
            st["touch_numbers"] = (np.arange(1, len(t_idx) + 1)).tolist()
            first_ts_str = str(df_e["ts"].iloc[t_idx[0] + start])
            st["first_touch_ts"] = first_ts_str
        m_idx = np.flatnonzero(beyond_mid)
        if len(m_idx):
            st["fully_mitigated_index"] = int(m_idx[0] + start)
        i_idx = np.flatnonzero(invalid)
        if len(i_idx):
            st["invalidated_index"] = int(i_idx[0] + start)
            # drop touches at/after invalidation (zone had already expired)
            inv = st["invalidated_index"]
            keep = [j for j, b in enumerate(st["touch_bars"]) if b < inv]
            st["touch_bars"] = [st["touch_bars"][j] for j in keep]
            st["touch_numbers"] = [st["touch_numbers"][j] for j in keep]
        out[z["zone_id"]] = st
    return out


def zone_census(zones: list[dict], quality: dict) -> dict:
    """End-of-data census (report-only): fresh vs tested, mitigation,
    invalidation — computed from the same causal touch timelines."""
    d = {side: {"n_zones": 0, "fresh": 0, "tested": 0, "mitigated": 0,
                "fully_mitigated": 0, "invalidated": 0, "single_candle_base": 0,
                "multi_candle_base": 0, "weak_departure": 0, "strong_departure": 0}
         for side in ("demand", "supply")}
    for z in zones:
        dd = d[z["direction"]]
        q = quality.get(z["zone_id"], {})
        dd["n_zones"] += 1
        dd["fresh" if len(q.get("touch_bars", [])) == 0 else "tested"] += 1
        if q.get("touch_bars"):
            dd["mitigated"] += 1
        if q.get("fully_mitigated_index") is not None:
            dd["fully_mitigated"] += 1
        if q.get("invalidated_index") is not None:
            dd["invalidated"] += 1
        dd["single_candle_base" if z["base_type"] == "single" else "multi_candle_base"] += 1
        dd["weak_departure" if z["strength_class"] == "weak" else "strong_departure"] += 1
    return d


# ── shared entry-model building blocks ────────────────────────────────────────

from app.quant.lab._sd_blocks import (  # noqa: E402
    _s1_level, _rejection_bar, _swing_arrays, _structure_break,
    _sweep_reclaim, _simulate_trade, _htf_trend_array,
)


# ── prespecified experiment design (Phase 8, staged) ──────────────────────────

# Frozen baseline: demand + supply, multi-candle-base capable, strong departures,
# fresh zones, first-touch entry at proximal, distal+ATR stop, 2R target, no filters.
BASELINE_OVERRIDES: dict = {
    "freshness": "fresh",
    "base_type_filter": "multi",
    "strength_filter": "strong",
    "entry_models": ["first_touch"],
    "first_touch_level": "proximal",
    "htf_trend": "off",
    "ref_level_filter": "off",
}

# The 9 prespecified controlled comparisons. Each non-baseline side keeps every
# other parameter frozen at the baseline — one dimension changes per comparison.
# Staged grid: expansion beyond these requires an explicit custom grid, and the
# total hypothesis count is shown before execution with a hard variant cap.
COMPARISON_PAIRS: list[tuple[str, str, str]] = [
    ("demand vs supply zones", "bl_demand_first_touch", "bl_supply_first_touch"),
    # 2. fresh vs previously tested zones
    ("fresh vs tested zones", "fresh_vs_tested_fresh", "fresh_vs_tested_tested"),
    # 3. single vs multi candle bases
    ("single vs multi candle base", "base_single", "base_multi"),
    # 4. weak vs strong departure
    ("weak vs strong departure", "dep_weak", "dep_strong"),
    # 5. first-touch vs rejection entry
    ("first-touch vs rejection entry", "bl_demand_first_touch", "rej_first_touch"),
    # 6. rejection vs structure confirmation
    ("rejection vs structure confirmation", "rej_vs_struct_rejection",
     "rej_vs_struct_structure"),
    # 7. structure confirmation vs sweep/reclaim
    ("structure vs sweep/reclaim", "struct_vs_sweep_structure", "struct_vs_sweep_sweep_reclaim"),
    # 8. HTF zone vs LTF zone (same entry model, zones on lower timeframe)
    ("HTF vs LTF zones", "bl_demand_first_touch", "ltf_zone_demand_first_touch"),
    # 9. trend-aligned vs countertrend (HTF EMA filter on/off)
    ("trend-aligned vs countertrend", "trend_align", "trend_counter"),
]

CUSTOM_GRID_DIMENSIONS: dict = {
    "sides": ("demand", "supply"),
    "entry_models": ENTRY_MODELS,
    "entry_models_level": ("proximal", "mid", "depth"),
    "freshness": ("fresh", "tested", "any"),
    "base_type_filter": ("single", "multi", "any"),
    "strength_filter": ("weak", "strong", "any"),
    "first_touch_level": ("proximal", "mid", "depth"),
    "rejection_mode": REJECTION_MODES,
    "stop_mode": STOP_MODES,
    "zone_boundary": BOUNDARY_MODES,
    "htf_trend": HTF_TREND_MODES,
    "ref_level_filter": ("off", "pdh_pdl", "vwap_align", "atr_rank"),
    "zone_tf_multiplier": (1.0, 0.25),      # 1 = zone tf as configured, 0.25 = LTF zones
}


def _normalize_sides(value) -> list[str]:
    """Validate + dedupe the `sides` selection; empty/None → both sides."""
    if value is None or value == []:
        return ["demand", "supply"]
    if not isinstance(value, (list, tuple)):
        raise ValueError("sides must be a list containing 'demand' and/or 'supply'")
    vals = list(dict.fromkeys(str(s) for s in value))
    bad = [s for s in vals if s not in ("demand", "supply")]
    if bad:
        raise ValueError(f"sides has invalid values {bad} — allowed: ['demand', 'supply']")
    if not vals:
        raise ValueError("sides must include at least one of 'demand'/'supply'")
    return vals


def build_variants(config: dict, native_tf_sec: int) -> dict:
    """Build the row list according to experiment_mode.

    controlled_comparisons (default/staged): the frozen baseline per side plus
    the 9 prespecified one-variable-at-a-time comparisons.
    custom_grid: a cartesian product over explicit grid lists, capped by
    max_variants. Rows carry per-row overrides; none touch the frozen
    zone-detection core (base/departure params stay global so zones are
    identical across rows and comparisons are apples-to-apples)."""
    rows: list[dict] = []
    base_grid = config.get("variant_grid") or {}

    def row(key: str, label: str, side: str, model: str,
            overrides: dict | None = None) -> dict:
        return {"key": key, "label": label, "side": side, "entry_model": model,
                "overrides": dict(overrides or {}), "entry_cond": None}

    mode = config.get("experiment_mode", "controlled_comparisons")
    if mode == "custom_grid":
        dims = {}
        for k, allowed in CUSTOM_GRID_DIMENSIONS.items():
            vals = base_grid.get(k)
            if not vals:
                continue
            if not isinstance(vals, (list, tuple)):
                vals = [vals]
            bad = [v for v in vals if v not in allowed]
            if bad:
                raise ValueError(f"grid dimension '{k}' has invalid values {bad} — "
                                 f"allowed: {list(allowed)}")
            dims[k] = list(vals)
        import itertools
        keys = sorted(dims)
        combos = list(itertools.product(*(dims[k] for k in keys)))
        cap = max(1, int(config.get("max_variants", 40)))
        if len(combos) > cap:
            raise ValueError(
                f"custom grid expands to {len(combos)} variants — above the "
                f"{cap}-variant experiment-size limit; shrink a dimension")
        for combo in combos:
            d = dict(zip(keys, combo))
            side = d.pop("sides", "demand")
            model = d.pop("entry_models", "first_touch")
            ltf = d.pop("zone_tf_multiplier", 1.0)
            overrides = {**d}
            if float(ltf) != 1.0:
                overrides["_zone_tf_multiplier"] = float(ltf)
            rows.append(row(f"grid_{side}_{model}_{'_'.join(f'{k}={v}' for k, v in sorted(d.items()))}",
                            f"grid {side}/{model} {d or ''}".strip(), side, model,
                            overrides))
        if not rows:
            raise ValueError("custom_grid produced no variants — provide variant_grid lists")
        return {"rows": rows, "usage": {}, "mode": mode}

    # ── controlled comparisons (staged grid: one variable at a time) ──
    # Comparison 1 (demand vs supply) needs both baselines. Comparisons 2–9 run
    # on the analysis side: the single selected side when `sides` names one of
    # demand/supply, otherwise the demand side — which keeps the frozen staged
    # design (and key names) of prior runs bit-identical for default configs.
    sides = _normalize_sides(config.get("sides"))
    both = sides == ["demand", "supply"]
    cmp_side = "demand" if both else sides[0]
    for side in sides:
        rows.append(row(f"bl_{side}_first_touch",
                        f"baseline {side} — fresh multi-candle strong-departure zone, "
                        "first touch at proximal", side, "first_touch",
                        dict(BASELINE_OVERRIDES)))
    rows.append(row("fresh_vs_tested_fresh", "fresh zones (baseline)", cmp_side,
                    "first_touch", dict(BASELINE_OVERRIDES)))
    rows.append(row("fresh_vs_tested_tested", "previously tested zones (touch ≥ 2)",
                    cmp_side, "first_touch", {**BASELINE_OVERRIDES, "freshness": "tested"}))
    rows.append(row("base_single", "single-candle bases", cmp_side, "first_touch",
                    {**BASELINE_OVERRIDES, "base_type_filter": "single"}))
    rows.append(row("base_multi", "multi-candle bases (baseline)", cmp_side,
                    "first_touch", dict(BASELINE_OVERRIDES)))
    rows.append(row("dep_weak", "weak departures", cmp_side, "first_touch",
                    {**BASELINE_OVERRIDES, "strength_filter": "weak"}))
    rows.append(row("dep_strong", "strong departures (baseline)", cmp_side,
                    "first_touch", dict(BASELINE_OVERRIDES)))
    # comparison 5: first-touch vs rejection
    rows.append(row("rej_first_touch", "first touch at proximal (baseline)", cmp_side,
                    "first_touch", dict(BASELINE_OVERRIDES)))
    rows.append(row("rej_first_touch_rej", "rejection-candle entry", cmp_side, "rejection",
                    {**BASELINE_OVERRIDES, "entry_models": ["rejection"]}))
    # comparison 6: rejection vs structure
    rows.append(row("rej_vs_struct_rejection", "rejection-candle entry", cmp_side,
                    "rejection", {**BASELINE_OVERRIDES, "entry_models": ["rejection"]}))
    rows.append(row("rej_vs_struct_structure", "structure confirmation (BoS/ChoCH)",
                    cmp_side, "structure", {**BASELINE_OVERRIDES, "entry_models": ["structure"]}))
    # comparison 7: structure vs sweep/reclaim
    rows.append(row("struct_vs_sweep_structure", "structure confirmation", cmp_side,
                    "structure", {**BASELINE_OVERRIDES, "entry_models": ["structure"]}))
    rows.append(row("struct_vs_sweep_sweep_reclaim", "liquidity sweep + reclaim",
                    cmp_side, "sweep_reclaim",
                    {**BASELINE_OVERRIDES, "entry_models": ["sweep_reclaim"]}))
    # comparison 8: HTF zone vs LTF zone (same first-touch model)
    rows.append(row(f"ltf_zone_{cmp_side}_first_touch", "zones on the entry timeframe (LTF)",
                    cmp_side, "first_touch",
                    {**BASELINE_OVERRIDES, "_zone_tf_multiplier": 0.25}))
    # comparison 9: trend-aligned vs countertrend
    rows.append(row("trend_align", "HTF EMA-aligned", cmp_side, "first_touch",
                    {**BASELINE_OVERRIDES, "htf_trend": "ema_align"}))
    rows.append(row("trend_counter", "HTF EMA-counter-trend", cmp_side, "first_touch",
                    {**BASELINE_OVERRIDES, "htf_trend": "ema_counter"}))
    return {"rows": rows, "usage": {}, "mode": "controlled_comparisons",
            "cmp_side": cmp_side, "sides": sides}


def validate_config(config: dict, dataset: dict, timeframe_sec: int) -> dict:
    """Family-aware validation for the Supply & Demand engine. Returns the
    lab's standard {ready, errors, warnings, blockers, summary} shape."""
    errors: list[str] = []
    warnings: list[str] = []
    blockers: list[str] = []
    summary: list[str] = []
    tf_min = max(1, int(timeframe_sec) // 60)
    native_min = max(1, int(timeframe_sec) // 60)

    entry_tf_min = int(config.get("entry_tf_min") or 0) or native_min
    zone_tf_min = int(config.get("zone_tf_min", 60))

    summary.append(f"Dataset: {dataset.get('name')} ({dataset.get('symbol')}, "
                   f"{dataset.get('timeframe_label')}, "
                   f"{dataset.get('row_count', 0):,} bars, {dataset.get('provider')}, "
                   f"{dataset.get('price_type')} prices)")

    if zone_tf_min % entry_tf_min or zone_tf_min < entry_tf_min:
        errors.append(f"zone_tf_min {zone_tf_min} must be a multiple of the entry "
                      f"timeframe {entry_tf_min}min")
    if entry_tf_min < native_min or entry_tf_min % native_min:
        errors.append(f"entry_tf_min {entry_tf_min}min cannot be built from this "
                      f"dataset's {native_min}min candles")
    try:
        sides_sel = _normalize_sides(config.get("sides"))
    except ValueError as exc:
        sides_sel = ["demand", "supply"]
        errors.append(str(exc))
    else:
        if sides_sel != ["demand", "supply"]:
            summary.append(f"Testing side(s): {', '.join(sides_sel)} — controlled "
                           f"comparisons 2–9 run on {sides_sel[0]} only")
    if not errors:
        summary.append(f"Zones on {zone_tf_min}min candles; entries on {entry_tf_min}min "
                       f"candles (dataset native: {native_min}min)")

    if entry_tf_min * 60 > 3600:
        errors.append("entry timeframe above H1 is outside the lab's intraday scope")
    if zone_tf_min * 60 > 24 * 3600:
        errors.append("zone timeframe above D1 is not supported")

    span = float(dataset.get("span_days") or 0)
    need_min_days = 30 + (zone_tf_min // (24 * 60)) * 0
    # half-day tolerance: a wall-clock month of M1 bars spans ~28–31 calendar
    # days; 30.0 exactly must not fail a float comparison against 30
    if span and span < need_min_days - 0.5:
        blockers.append(f"dataset spans {span:.0f} days but Supply & Demand zone statistics "
                        f"need at least ~{need_min_days} days of history")
    if not span:
        warnings.append("dataset span unknown — history sufficiency not checked")

    bs = config.get("cost_scenarios") or {}
    if set(bs) != {"zero", "snapshot", "stressed"}:
        errors.append("cost_scenarios must define exactly zero / snapshot / stressed")
    for k in ("zero", "snapshot", "stressed"):
        if k in bs and float(bs[k]) < 0:
            errors.append(f"cost scenario '{k}' spread cannot be negative")

    if float(config.get("slippage_pts", 0.0) or 0.0) > 0 and \
            dataset.get("asset_class") is None:
        warnings.append("slippage_pts is applied in the dataset's raw price units on an "
                        "instrument with an UNVERIFIED specification — check the magnitude")

    if config.get("stop_buffer_mode") == "pts" and float(config.get("stop_buffer_pts", 0) or 0) > 0 \
            and dataset.get("asset_class") is None:
        warnings.append("stop_buffer_pts uses raw price units on an instrument with an "
                        "UNVERIFIED specification — prefer stop_buffer_mode='atr' "
                        "(cross-instrument normalized)")

    try:
        built = build_variants(dict(config), timeframe_sec)
    except ValueError as e:
        errors.append(str(e))
        built = None
    if built:
        n = len(built["rows"])
        cap = max(1, int(config.get("max_variants", 40)))
        if n > cap:
            errors.append(f"experiment builds {n} variant rows — above the {cap} cap; "
                          f"use the staged controlled-comparisons mode or shrink the grid")
        summary.append(f"Experiment: {n} variant rows ({built['mode']}), "
                       f"n_hypotheses for Bonferroni = {n}")

    max_tf = 3600
    if int(timeframe_sec) > max_tf:
        blockers.append(f"Supply & Demand needs intraday data at or below H1; dataset is "
                        f"{dataset.get('timeframe_label')} — finer candles are required")

    return {"ready": not errors and not blockers, "errors": errors,
            "warnings": warnings, "blockers": blockers, "summary": summary}


# ── orchestration-level helpers ───────────────────────────────────────────────

def _session_label(mod: int) -> str:
    if mod < 7 * 60:
        return "asia"
    if mod < 13 * 60:
        return "london"
    if mod < 21 * 60:
        return "newyork"
    return "late"


def _trades_stats(trades: list[dict]) -> dict:
    rs = [t["gross_R"] for t in trades]
    return {
        "n": len(trades),
        "expectancy_R": S.mean_r(rs),
        "profit_factor": S.profit_factor(rs),
        "win_rate": S.win_rate(rs),
        "max_dd_R": S.max_drawdown_r(rs),
        "avg_win_R": (sum(r for r in rs if r > 0) / sum(1 for r in rs if r > 0)) if any(r > 0 for r in rs) else None,
        "avg_loss_R": (sum(r for r in rs if r < 0) / sum(1 for r in rs if r < 0)) if any(r < 0 for r in rs) else None,
    }


def _by_field(trades: list[dict], key_fn) -> dict:
    buckets: dict[str, list[dict]] = {}
    for t in trades:
        buckets.setdefault(key_fn(t), []).append(t)
    return {k: _trades_stats(v) for k, v in sorted(buckets.items())}


def _sign_bool(summary: dict) -> bool | None:
    coh = summary.get("cohorts", {}).get("snapshot", {})
    vals = [coh.get(c, {}).get("expectancy_R") for c in ("dev", "val", "oos")]
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return None
    return all(v > 0 for v in vals) or all(v < 0 for v in vals)


def _sizing_block(config: dict, dataset_desc: dict, stop_dists: list[float]) -> dict:
    """Position sizing derived from the instrument spec (research reporting
    only — never used to place orders). Missing spec fields are reported as
    UNVERIFIED; nothing is assumed."""
    from app.quant.lab.metadata import resolve_instrument
    spec = resolve_instrument(dataset_desc.get("symbol", ""))
    equity = float(config.get("account_equity", 10000.0))
    risk_pct = float(config.get("risk_pct", 0.5))
    risk_amount = equity * risk_pct / 100.0
    unknown = set(spec.unknown_fields())
    needed = ["tick_size", "point_value", "contract_size", "volume_min", "volume_step"]
    missing = sorted(n for n in needed if n in unknown)
    formula = ("volume = round_down(risk_amount / (1R distance × point_value × contract_size), "
               "volume_step); risk_amount = equity × risk_pct / 100")
    if missing:
        return {
            "status": "unverified",
            "formula": formula,
            "risk_amount": round(risk_amount, 4),
            "unverified_fields": missing,
            "note": "instrument specification is incomplete — NO volume numbers are computed "
                    "rather than inventing tick size / point value / contract size",
        }
    med = float(np.median(stop_dists)) if stop_dists else None
    vol = None
    if med and spec.point_value and spec.contract_size:
        raw = risk_amount / (med * spec.point_value * spec.contract_size)
        step = spec.volume_step or 0.01
        vol = float(np.floor(raw / step) * step)
        if spec.volume_min is not None:
            vol = max(vol, spec.volume_min)
    return {
        "status": "computable_from_curated_specs",
        "formula": formula,
        "risk_amount": round(risk_amount, 4),
        "tick_size": spec.tick_size,
        "point_value": spec.point_value,
        "contract_size": spec.contract_size,
        "volume_min": spec.volume_min,
        "volume_step": spec.volume_step,
        "median_1R_distance": None if med is None else round(med, 8),
        "example_volume_at_median_1R": vol,
        "verification_note": "values come from the lab's curated spec table — verify against "
                             "your broker's actual contract specifications before any use",
    }


# ── main entry-model scanner ──────────────────────────────────────────────────

def run_variant(df: pd.DataFrame, zones: list[dict], quality: dict,
                row: dict, cfg: dict) -> dict:
    """Run one entry-model row over the entry-timeframe frame against the
    pre-detected zones and their causal quality timelines.

    Per chronologically-ordered (touch bar, zone, touch number) event:
      static zone filters → availability / age → direction filters → model
      confirmation → fill → trade simulation (stop-first, conservative).
    One open position at a time; one trade per zone by default.
    """
    side = row["side"]
    model = row["entry_model"]
    over = dict(row.get("overrides") or {})
    rcfg = {**cfg, **over}

    direction = "long" if side == "demand" else "short"
    n = len(df)
    if n < 10:
        return {"events": [], "trades": [], "n_zones_considered": 0}

    opens = df["open"].to_numpy(float)
    hi = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float)
    cl = df["close"].to_numpy(float)
    ts_np = df["ts"].to_numpy()
    mods = df["mod"].to_numpy()
    dates = df["date"].to_numpy()

    atr_n = int(cfg.get("atr_n", 14))
    atr = I.atr(df, atr_n).to_numpy(float)

    # zone-timeframe trend decision mapped onto entry bars (completion times)
    htf_trend_mode = rcfg.get("htf_trend", "off")
    trend_mask = np.ones(n, dtype=bool)
    if htf_trend_mode not in ("off", None, ""):
        df_z = row["_htf_frame"]
        trend_htf = _htf_trend_array(df_z, htf_trend_mode, rcfg)
        if side == "short":
            trend_htf = ~trend_htf
        htf_ts = df_z["time"].to_numpy()
        idx_map = np.searchsorted(htf_ts, df["time"].to_numpy(), side="right") - 1
        trend_mask = np.where(idx_map >= 0,
                              trend_htf[np.clip(idx_map, 0, len(df_z) - 1)], False)

    # reference-level / volatility filter context (entry timeframe)
    ref_filter = rcfg.get("ref_level_filter", "off")
    vwap_arr = I.session_vwap(df).to_numpy(float) if ref_filter == "vwap_align" else None
    pdh_arr = I.previous_day_high(df).to_numpy(float) if ref_filter == "pdh_pdl" else None
    pdl_arr = I.previous_day_low(df).to_numpy(float) if ref_filter == "pdh_pdl" else None
    atr_med = pd.Series(atr).rolling(50, min_periods=20).median().to_numpy(float) \
        if ref_filter == "atr_rank" else None

    entry_after = int(cfg.get("entry_after_min", 0))
    entry_until = int(cfg.get("entry_until_min", 24 * 60 - 1))
    window_mask = (mods >= entry_after) & (mods <= entry_until)

    sw = _swing_arrays(df,
                       lookback=max(1, int(rcfg.get("structure_swing_lookback", 3))),
                       confirm=max(1, int(rcfg.get("structure_swing_confirm", 2))))
    sw_high, sw_low = sw["swing_high"], sw["swing_low"]

    zone_by_id = {z["zone_id"]: z for z in zones}
    max_pos = max(1, int(cfg.get("max_open_positions", 1)))
    max_per_zone = int(cfg.get("max_trades_per_zone", 1))
    max_trades = int(cfg.get("max_trades", 5000))
    confirm_window = int(rcfg.get("confirm_window", 3))
    entry_method = rcfg.get("entry_method", "next_open")

    # merged touch events from statically-passing zones
    freshness = rcfg.get("freshness", "any")
    events_sorted: list[tuple[int, int, int]] = []
    for z in zones:
        if rcfg.get("base_type_filter", "any") != "any" and z["base_type"] != rcfg["base_type_filter"]:
            continue
        if rcfg.get("strength_filter", "any") != "any" and z["strength_class"] != rcfg["strength_filter"]:
            continue
        q = quality.get(z["zone_id"], {})
        inv = q.get("invalidated_index")
        for bar_i, k in zip(q.get("touch_bars") or [], q.get("touch_numbers") or []):
            if inv is not None and bar_i >= inv:
                break
            if freshness == "fresh" and k != 1:
                continue
            if freshness == "tested" and k == 1:
                continue
            events_sorted.append((int(bar_i), z["zone_id"], int(k)))
    events_sorted.sort(key=lambda ev: (ev[0], ev[1]))

    traded_zones: set = set()
    busy_until = -1
    events: list[dict] = []
    trades: list[dict] = []
    entry_tf_sec = int(df["time"].iloc[1] - df["time"].iloc[0]) if len(df) > 1 else 0

    for b, zid, k in events_sorted:
        if len(trades) >= max_trades:
            break
        if b <= busy_until:
            continue
        if not window_mask[b] or not trend_mask[b]:
            continue
        zone = zone_by_id[zid]
        if zid in traded_zones and max_per_zone <= 1:
            continue
        age = b - quality[zid].get("available_index", 0)
        max_age = int(rcfg.get("zone_age_max_bars", 0) or 0)
        if max_age and age > max_age:
            continue

        # reference-level filter (causal values at the decision bar)
        if ref_filter == "vwap_align" and np.isfinite(vwap_arr[b]):
            ok = cl[b] > vwap_arr[b] if direction == "long" else cl[b] < vwap_arr[b]
            if not ok:
                continue
        elif ref_filter == "pdh_pdl":
            if direction == "long" and np.isfinite(pdl_arr[b]) and cl[b] < pdl_arr[b]:
                continue
            if direction == "short" and np.isfinite(pdh_arr[b]) and cl[b] > pdh_arr[b]:
                continue
        elif ref_filter == "atr_rank":
            if np.isfinite(atr[b]) and np.isfinite(atr_med[b]) and atr[b] < atr_med[b]:
                continue

        prox, dist = zone["proximal"], zone["distal"]
        ev_extra: dict = {}
        fill_i = ref_i = None
        entry_px = None

        if model == "first_touch":
            # S1: limit fill at the level; gap-through fills at the open
            p = _s1_level(zone, direction, rcfg)
            if not (lo[b] <= p <= hi[b]):
                continue
            entry_px = min(p, opens[b]) if direction == "long" else max(p, opens[b])
            fill_i, ref_i = b, b
            ev_extra["entry_level"] = rcfg.get("first_touch_level", "proximal")

        elif model == "rejection":
            c = _rejection_bar(opens, hi, lo, cl, b, direction, zone,
                               rcfg.get("rejection_mode", "close_back_outside"),
                               confirm_window, n)
            if c is None:
                continue
            if entry_method == "confirm_close":
                fill_i, ref_i, entry_px = c, c, float(cl[c])
            else:
                fill_i, ref_i = c + 1, c
                if fill_i >= n:
                    continue
                entry_px = float(opens[fill_i])
            ev_extra["confirmation_ts"] = str(ts_np[c])

        elif model == "structure":
            c = _structure_break(sw_high, sw_low, cl, b, direction,
                                 int(rcfg.get("structure_window", 12)), n)
            if c is None:
                continue
            if entry_method == "confirm_close":
                fill_i, ref_i, entry_px = c, c, float(cl[c])
            else:
                fill_i, ref_i = c + 1, c
                if fill_i >= n:
                    continue
                entry_px = float(opens[fill_i])
            ev_extra["confirmation_ts"] = str(ts_np[c])
            sv = sw_high[c] if direction == "long" else sw_low[c]
            ev_extra["broken_swing_level"] = round(float(sv), 8) if np.isfinite(sv) else None

        elif model == "sweep_reclaim":
            res = _sweep_reclaim(opens, hi, lo, cl, sw_high, sw_low, b, direction,
                                 zone, int(rcfg.get("liquidity_lookback", 12)),
                                 int(rcfg.get("reclaim_window", 3)), n)
            if res is None:
                continue
            sweep_i, reclaim_i, level = res
            if entry_method == "confirm_close":
                fill_i, ref_i, entry_px = reclaim_i, reclaim_i, float(cl[reclaim_i])
            else:
                fill_i, ref_i = reclaim_i + 1, reclaim_i
                if fill_i >= n:
                    continue
                entry_px = float(opens[fill_i])
            ev_extra.update({
                "sweep_ts": str(ts_np[sweep_i]),
                "reclaim_ts": str(ts_np[reclaim_i]),
                "sweep_level": round(level, 8),
            })
        else:
            raise ValueError(f"unknown entry model '{model}'")

        if fill_i <= busy_until:
            continue

        # ── stop level ──
        buf_mode = rcfg.get("stop_buffer_mode", "atr")
        a_ref = float(atr[ref_i]) if np.isfinite(atr[ref_i]) and atr[ref_i] > 0 else None
        if buf_mode == "atr":
            if a_ref is None:
                if float(rcfg.get("stop_buffer_atr", 0.25)) > 0:
                    continue     # cannot compute the required buffer — skip, don't guess
                buf = 0.0
            else:
                buf = float(rcfg.get("stop_buffer_atr", 0.25)) * a_ref
        else:
            buf = float(rcfg.get("stop_buffer_pts", 0.0))
        stop_mode = rcfg.get("stop_mode", "distal")
        stop_px_c = None
        if stop_mode == "distal":
            stop_px_c = dist - buf if direction == "long" else dist + buf
        elif stop_mode == "trigger_bar":
            t_bar = b if model == "first_touch" else ref_i
            stop_px_c = lo[t_bar] - buf if direction == "long" else hi[t_bar] + buf
        elif stop_mode == "atr":
            if a_ref is None or a_ref <= 0:
                continue
            mult = float(rcfg.get("atr_stop_distance_mult", 1.5))
            stop_px_c = entry_px - mult * a_ref if direction == "long" else entry_px + mult * a_ref
        else:
            raise ValueError(f"unknown stop mode '{stop_mode}'")
        if stop_px_c is None or not np.isfinite(stop_px_c) or entry_px == stop_px_c:
            continue
        stop_dist = abs(entry_px - stop_px_c)
        if stop_dist <= 0:
            continue

        # ── extra targets (opposing-zone proximal / previous confirmed swing) ──
        extra_targets = []
        if rcfg.get("zone_target"):
            opp = [z for z in zones if z["direction"] != zone["direction"]
                   and z["confirmed_ts"] <= ts_np[fill_i].astype("int64") // 1_000_000_000
                   and ((z["proximal"] > entry_px) if direction == "long"
                        else (z["proximal"] < entry_px))]
            if opp:
                tgt = (min(opp, key=lambda z: z["proximal"]) if direction == "long"
                       else max(opp, key=lambda z: z["proximal"]))
                extra_targets.append({"px": float(tgt["proximal"]), "kind": "zone"})
        if rcfg.get("swing_target"):
            sv = sw_high[ref_i] if direction == "long" else sw_low[ref_i]
            if np.isfinite(sv):
                extra_targets.append({"px": float(sv), "kind": "swing"})

        exit_i, exit_px, exit_reason, partials = _simulate_trade(
            hi, lo, cl, n, fill_i, direction, float(stop_px_c),
            rcfg, atr, float(entry_px), targets=extra_targets)

        # realized R: partials realized at their fraction, remainder at the final exit
        final_R = (exit_px - entry_px) if direction == "long" else (entry_px - exit_px)
        net_R = final_R / stop_dist
        if partials:
            pf_sum = 0.0
            acc = 0.0
            for px, frac in partials:
                acc += frac * ((px - entry_px) if direction == "long" else (entry_px - px)) / stop_dist
                pf_sum += frac
            net_R = acc + (1.0 - pf_sum) * final_R / stop_dist
        if busy_until < fill_i:      # single open position enforced
            pass

        events.append({
            "date": str(dates[fill_i]),
            "trigger_ts": str(ts_np[ref_i]), "entry_ts": str(ts_np[fill_i]),
            "entry_px": round(float(entry_px), 8), "stop_dist": round(stop_dist, 8),
        })
        trade = {
            "date": str(dates[fill_i]),
            "trigger_ts": str(ts_np[ref_i]),
            "entry_ts": str(ts_np[fill_i]),
            "exit_ts": str(ts_np[exit_i]),
            "horizon": model, "exit_reason": exit_reason,
            "entry_px": round(float(entry_px), 8), "exit_px": round(float(exit_px), 8),
            "gross_R": round(float(net_R), 6),
            "final_exit_R": round(float(final_R / stop_dist), 6),
            "side": direction, "stop_dist": round(stop_dist, 8),
            "zone_id": int(zid), "zone_touch_number": int(k),
            "zone_fresh": k == 1,
            "zone_age_bars": int(age),
            "session": _session_label(int(mods[b])),
            "strength_class": zone["strength_class"],
            "base_type": zone["base_type"],
        }
        for key in ("partials",):
            if partials:
                trade["partials"] = [(round(p, 8), f) for p, f in partials]
        trade.update({k2: v for k2, v in ev_extra.items() if v is not None})
        trades.append(trade)
        traded_zones.add(zid)
        busy_until = exit_i

    return {"events": events, "trades": trades, "n_zones_considered": len(zones)}


# ── experiment execution ──────────────────────────────────────────────────────

def _aggregation_error(config: dict, native_tf_sec: int) -> str | None:
    native_min = max(1, native_tf_sec // 60)
    entry_tf_min = int(config.get("entry_tf_min") or 0) or native_min
    zone_tf_min = int(config.get("zone_tf_min", 60))
    if entry_tf_min % native_min or entry_tf_min < native_min:
        return (f"entry timeframe {entry_tf_min}min cannot be built from this dataset's "
                f"{native_min}min candles")
    if zone_tf_min % entry_tf_min or zone_tf_min < entry_tf_min:
        return (f"zone timeframe {zone_tf_min}min cannot be built from the entry timeframe "
                f"{entry_tf_min}min")
    return None


def execute(config: dict, records: list, native_tf_sec: int, dataset_desc: dict) -> dict:
    """Full Supply & Demand experiment. Returns the lab's standard results
    payload plus the family-specific zones_summary and comparisons blocks."""
    from app.quant.lab import families as F
    from app.quant.lab import service as SVC
    from app.quant.lab.simulation import summarize_trades

    session_tz = config.get("timezone", "UTC")
    df, dupes = prepare_frame(records, session_tz)

    native_min = max(1, native_tf_sec // 60)
    entry_tf_min = int(config.get("entry_tf_min") or 0) or native_min
    zone_tf_min = int(config.get("zone_tf_min", 60))
    df_e, dropped_e = aggregate(df, native_tf_sec, entry_tf_min * 60, session_tz)
    df_z, dropped_z = aggregate(df, native_tf_sec, zone_tf_min * 60, session_tz)

    built = build_variants(config, native_tf_sec)

    # zone detection + causal quality timelines: once per distinct zone tf
    zcfg = {**config, "_zone_tf_label": f"{zone_tf_min}min", "entry_tf_min": entry_tf_min}
    zones = detect_zones(df_z, zcfg)
    quality = classify_zone_touches(zones, df_e)

    zones_ltf = None
    quality_ltf = None
    needs_ltf = any(r["overrides"].get("_zone_tf_multiplier") for r in built["rows"])
    if needs_ltf:
        lcfg = {**config, "_zone_tf_label": f"{entry_tf_min}min", "entry_tf_min": entry_tf_min}
        zones_ltf = detect_zones(df_e, lcfg)
        quality_ltf = classify_zone_touches(zones_ltf, df_e)

    bootstrap_cfg = config.get("bootstrap") or {}
    do_boot = bool(bootstrap_cfg.get("enabled"))
    seed = int(bootstrap_cfg.get("seed", 1234))

    variant_rows = []
    all_stop_dists: list[float] = []
    for row in built["rows"]:
        if row["overrides"].get("_zone_tf_multiplier"):
            row["_htf_frame"] = df_e
            zk, qk = zones_ltf or [], quality_ltf or {}
        else:
            row["_htf_frame"] = df_z
            zk, qk = zones, quality
        res = run_variant(df_e, zk, qk, row, config)
        all_stop_dists.extend(t["stop_dist"] for t in res["trades"])
        sim_params = dict(config)
        summary = summarize_trades(res["events"], res["trades"], sim_params,
                                   bootstrap=do_boot, seed=seed)
        oos = summary["cohorts"].get("snapshot", {}).get("oos", {})
        tr = res["trades"]
        sign = _sign_bool(summary)
        variant_rows.append({
            "key": row["key"], "label": row["label"], "variant": row["entry_model"],
            "multiplier": None, "side": row["side"],
            "events_n": summary["events_n"], "trades_n": summary["trades_n"],
            "zones_considered": res.get("n_zones_considered"),
            "independent_event_dates": summary["independent_event_dates"],
            "overlapping_trade_pairs": summary["overlapping_trade_pairs"],
            "cohort_summary": summary,
            "by_session": _by_field(tr, lambda t: t.get("session", "n/a")),
            "by_zone_quality": {
                "fresh": _trades_stats([t for t in tr if t.get("zone_fresh")]),
                "tested": _trades_stats([t for t in tr if not t.get("zone_fresh")]),
                "weak_departure": _trades_stats([t for t in tr if t.get("strength_class") == "weak"]),
                "strong_departure": _trades_stats([t for t in tr if t.get("strength_class") == "strong"]),
                "single_base": _trades_stats([t for t in tr if t.get("base_type") == "single"]),
                "multi_base": _trades_stats([t for t in tr if t.get("base_type") == "multi"]),
            },
            "oos_expectancy_R": oos.get("expectancy_R"),
            "oos_pf": oos.get("profit_factor"),
            "oos_max_dd_R": oos.get("max_dd_R"),
            "oos_n": oos.get("n", 0),
            "oos_p": oos.get("p_value"),
            "evidence_quality": (
                "consistent POSITIVE across cohorts" if sign and (oos.get("expectancy_R") or 0) > 0
                else "consistent NEGATIVE across cohorts" if sign and (oos.get("expectancy_R") or 0) < 0
                else "mixed/insufficient across cohorts"),
        })

    n_hyp = len(variant_rows)
    verdict = F.compute_verdict(variant_rows, n_hyp)

    sides_sel = _normalize_sides(config.get("sides"))
    single_side = sides_sel != ["demand", "supply"]
    cmp_side = "demand" if not single_side else sides_sel[0]
    comparisons = []
    pair_index = {r["key"]: r for r in variant_rows}
    if built["mode"] == "controlled_comparisons":
        for name, a, b in COMPARISON_PAIRS:
            if name == "demand vs supply zones" and single_side:
                continue  # the other side was not tested in this run
            # comparison rows run on the analysis side; map side-bearing keys
            ka = a if a in pair_index else a.replace("demand", cmp_side)
            kb = b if b in pair_index else b.replace("demand", cmp_side)
            ra, rb = pair_index.get(ka), pair_index.get(kb)
            if not ra or not rb:
                continue
            comparisons.append({
                "comparison": name, "row_a": ka, "row_b": kb, "cmp_side": cmp_side,
                "oos_expectancy_R_a": ra["oos_expectancy_R"], "oos_n_a": ra["oos_n"],
                "oos_expectancy_R_b": rb["oos_expectancy_R"], "oos_n_b": rb["oos_n"],
                "delta_oos_expectancy_R": (
                    round(rb["oos_expectancy_R"] - ra["oos_expectancy_R"], 4)
                    if ra["oos_expectancy_R"] is not None and rb["oos_expectancy_R"] is not None
                    else None),
                "note": "descriptive deltas — sample sizes reported alongside; differences "
                        "are not tested pairwise (multiple-testing discipline)",
            })

    results = {
        "meta": {
            "engine": "lab-supply-demand",
            "engine_version": SD_CODE_VERSION,
            "lab_engine_version": F.LAB_CODE_VERSION,
            "family": "supply_demand",
            "family_label": "Supply & Demand",
            "experiment_name": config.get("name") or "supply & demand experiment",
            "sides": sides_sel,
            "cmp_side": cmp_side,
            "code_version": SVC.code_version(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "seed": seed,
            "random_state_note": "numpy Generator seeded from config.bootstrap.seed "
                                 "(bootstrap CI); everything else is deterministic",
        },
        "config": config,
        "config_fingerprint": SVC.config_fingerprint(SVC.fingerprintable_view(config)),
        "dataset": {
            **{k: dataset_desc.get(k) for k in
               ("dataset_id", "name", "symbol", "timeframe", "provider", "price_type",
                "source_filename", "span_days")},
            "fingerprint": SVC.dataset_fingerprint(dataset_desc["symbol"], native_tf_sec, records),
            "unique_bars": len(df_e),
            "duplicates_removed": dupes,
            "span": [str(df_e["ts"].min()), str(df_e["ts"].max())],
        },
        "data_quality": {
            "native_bars": len(records),
            "unique_bars": len(df_e),
            "duplicates_removed": dupes,
            "sessions": int(df_e["date"].nunique()) if len(df_e) else 0,
            "entry_bars": len(df_e),
            "zone_bars": len(df_z),
            "partial_sessions_dropped_entry_tf": dropped_e,
            "partial_sessions_dropped_zone_tf": dropped_z,
            "instrument_spec": SVC.resolve_instrument(dataset_desc["symbol"]).to_dict(),
            "series_warnings": [],
        },
        "methodology": {
            "splits": "chronological dev/val/OOS over unique trade dates",
            "split_fractions": config.get("split_fractions"),
            "embargo_days": config.get("embargo_days", 1),
            "multiple_testing": {"n_hypotheses": n_hyp,
                                 "method": "bonferroni on OOS p-values across all variant rows"},
            "cost_model": "half-spread + slippage per fill, entry AND exit; per-scenario "
                          "spreads in the dataset's own price units (never pip-transferred)",
            "cost_scenarios": config.get("cost_scenarios"),
            "entry_timing": "touch/confirmation logic runs on COMPLETED bars; confirmation "
                            "fills at the next entry bar's open (or the confirmation close "
                            "for entry_method=confirm_close); S1 fills are limit fills at the "
                            "level with gap-through fills at the open",
            "intrabar_rule": "the STOP always wins a same-bar stop/target contest (conservative)",
            "zone_timing": "a zone is usable only for entry bars completing STRICTLY after "
                           "its departure completed — zones can never be known before they form",
            "swing_timing": "swings are the repo's confirmed fractals (value available only "
                            "lookback+confirm bars after the extreme)",
            "oos_exposure": {
                "status": "inspected_by_runner",
                "note": "OOS results are exploratory: once a run completes its OOS cohorts "
                        "have been viewed and can never be presented as an untouched "
                        "confirmation sample for hypotheses selected after viewing them.",
            },
            "sizing": _sizing_block(config, dataset_desc, all_stop_dists),
        },
        "zones_summary": {
            "total": len(zones),
            "zone_timeframe": f"{zone_tf_min}min",
            "entry_timeframe": f"{entry_tf_min}min",
            "lower_timeframe_zone_set": (
                {"total": len(zones_ltf), "zone_timeframe": f"{entry_tf_min}min"}
                if zones_ltf is not None else None),
            "by_direction": zone_census(zones, quality),
            "definitions": {
                "touch": "the entry-timeframe bar's range reaches into the zone",
                "partial_mitigation": "at least one touch",
                "full_mitigation": "a touch traded beyond the zone midline",
                "invalidated": "an entry-timeframe CLOSE beyond the distal boundary",
                "fresh": "no touches before the evaluated event",
            },
        },
        "variants": [{k: v for k, v in r.items() if not k.startswith("_")}
                     for r in variant_rows],
        "comparison_table": [
            {
                "experiment": r["label"], "key": r["key"], "variant": r["variant"],
                "multiplier": None, "side": r["side"],
                "independent_events_all": r["independent_event_dates"],
                "independent_events_oos": r["cohort_summary"].get(
                    "independent_event_dates_by_cohort", {}).get("oos"),
                "oos_expectancy_R": r["oos_expectancy_R"], "oos_pf": r["oos_pf"],
                "oos_max_dd_R": r["oos_max_dd_R"], "oos_n": r["oos_n"], "oos_p": r["oos_p"],
                "cost_sensitivity_R": None,
                "evidence_quality": r["evidence_quality"],
            } for r in variant_rows
        ],
        "answers": {
            "per_variant_oos": {
                r["key"]: {"oos_expectancy_R": r["oos_expectancy_R"], "oos_n": r["oos_n"],
                           "oos_pf": r["oos_pf"]}
                for r in variant_rows},
            "comparisons": comparisons,
            "n_hypotheses": n_hyp,
            "multiple_testing_note": "each variant row is a separate prespecified hypothesis; "
                                     "Bonferroni correction is applied across all rows",
            "verdict": verdict,
        },
        "verdict": verdict,
    }

    # attach per-row stop-distance series for the sizing block (then drop key)
    return results
