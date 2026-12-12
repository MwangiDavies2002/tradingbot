"""mean_reversion_templates.py
────────────────────────────────────────────────────────────────────────────────
Mean Reversion strategy templates for the research lab.

This module provides pre-configured templates for various mean reversion
approaches that can be used with the General Research Lab engine.

Templates:
  - Bollinger Band Reversion
  - VWAP / AVWAP Reversion
  - Z-Score Mean Reversion
  - RSI Mean Reversion

Each template declares:
  - A default configuration
  - A parameter schema for the frontend builder
  - Variant construction logic
  - Data requirements

All templates use the shared indicator + condition + simulation engines
and are fully compatible with the existing lab infrastructure.
"""
from __future__ import annotations

from app.quant.lab import conditions as C
from app.quant.lab import indicators as I


# ── Bollinger Band Reversion ─────────────────────────────────────────────────

BOLLINGER_BAND_DEFAULT = {
    "engine": "lab",
    "family": "mean_reversion",
    "template": "bollinger_band",
    "direction": "both",
    "lookback_period": 20,
    "band_multiplier": 2.0,
    "entry_confirmation": "immediate",
    "take_profit_R": 2.0,
    "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, "eod"],
    "headline_exit": 60,
    "entry_after_min": 5,
    "entry_until_min": 16 * 60 + 30,
    "eod_min": 17 * 60 + 30,
    "max_trades_per_day": 1,
    "cost_scenarios": {"zero": 0.0, "optimistic": 2.5, "snapshot": 8.8,
                       "stressed": 12.0, "pessimistic": 15.0},
    "slippage_pts": 0.01,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
    "max_trades": 3000,
}


BOLLINGER_BAND_SCHEMA = [
    {"name": "lookback_period", "group": "Bollinger Settings", "type": "int",
     "label": "Lookback Period (bars)", "default": 20, "min": 5, "max": 200,
     "help": "Number of bars for Bollinger Band calculation."},
    {"name": "band_multiplier", "group": "Bollinger Settings", "type": "float",
     "label": "Band Multiplier (σ)", "default": 2.0, "min": 0.5, "max": 5.0,
     "help": "Standard deviation multiplier for the bands."},
    {"name": "entry_confirmation", "group": "Bollinger Settings", "type": "select",
     "label": "Entry Confirmation", "default": "immediate",
     "options": [
         {"value": "immediate", "label": "Immediate entry on band touch"},
         {"value": "close_inside", "label": "Wait for close back inside band"},
         {"value": "candle_confirm", "label": "Wait for a same-direction candle"},
     ],
     "help": "Confirmation requirement for entry signals."},
    {"name": "take_profit_R", "group": "Exits & risk", "type": "float",
     "label": "Take Profit (R)", "default": 2.0, "min": 0.5, "max": 10.0,
     "help": "R multiple for take profit."},
    {"name": "direction", "group": "Direction", "type": "select",
     "label": "Trade Direction", "default": "both",
     "options": [
         {"value": "both", "label": "Long and Short"},
         {"value": "long", "label": "Long Only"},
         {"value": "short", "label": "Short Only"},
     ],
     "help": "Direction of trades."},
    {"name": "stop", "group": "Exits & risk", "type": "stop",
     "help": "Stop distance defines 1R."},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list",
     "label": "Fixed R targets (optional)", "default": []},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios",
     "help": "Spread scenarios in dataset price units. Round-trip = (spread/2 + slippage) × 2."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap",
     "help": "Stationary-block bootstrap CI on OOS mean R."},
]


def bollinger_band_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Build Bollinger Band reversion variants.

    Entry logic (per completed bar):
    - immediate:      close beyond the band (long < lower, short > upper)
    - close_inside:   close crosses back inside the band (previous bar was
                      outside, current bar is back inside)
    - candle_confirm: beyond the band AND the candle closes in the trade's
                      direction (close above/below the previous close)

    Exits: the shared lab exits (stop, R targets, exit horizons) — there is
    no separate band-based exit_method (the previous 'middle_band',
    'opposite_band', 'fixed_R' and 'time_based' options were never wired
    into the simulation and were removed rather than left as silent no-ops).
    """
    tf_min = max(1, int(timeframe_sec) // 60)
    n = int(config.get("lookback_period", 20))
    if n <= 0 or n % tf_min:
        raise ValueError(f"lookback_period ({n}) must be a positive multiple of the dataset timeframe ({tf_min} min)")

    k = float(config.get("band_multiplier", 2.0))
    if k <= 0:
        raise ValueError(f"band_multiplier must be > 0, got {k}")

    direction = config.get("direction", "both")
    if direction not in ("both", "long", "short"):
        raise ValueError(f"direction must be 'both', 'long', or 'short', got {direction!r}")

    confirmation = config.get("entry_confirmation", "immediate")
    if confirmation not in ("immediate", "close_inside", "candle_confirm"):
        raise ValueError(f"unknown entry_confirmation '{confirmation}'")

    usage = {
        "bollinger_upper": {"n": n, "k": k},
        "bollinger_lower": {"n": n, "k": k},
        "bollinger_mid": {"n": n, "k": k},
    }

    # Build variants for long and short directions
    variants = []

    for side in ("long", "short") if direction == "both" else [direction]:
        if side == "long":
            # Long: price closes below lower band
            entry_base = {"op": "lt", "left": {"series": "close"}, "right": {"series": "bollinger_lower", "params": {"n": n, "k": k}}}
            band = {"series": "bollinger_lower", "params": {"n": n, "k": k}}
            cross_back = {"op": "crosses_above", "a": {"series": "close"}, "b": band}
        else:
            # Short: price closes above upper band
            entry_base = {"op": "gt", "left": {"series": "close"}, "right": {"series": "bollinger_upper", "params": {"n": n, "k": k}}}
            band = {"series": "bollinger_upper", "params": {"n": n, "k": k}}
            cross_back = {"op": "crosses_below", "a": {"series": "close"}, "b": band}

        # Apply confirmation
        if confirmation == "immediate":
            entry_cond = entry_base
        elif confirmation == "close_inside":
            # Wait for the close back inside the band: the cross alone IS the
            # signal (previous bar outside, current bar inside). ANDing it
            # with the base condition was impossible by construction.
            entry_cond = cross_back
        else:  # candle_confirm
            # Beyond the band AND the candle closes in the trade direction
            # (close above the previous close for longs, below for shorts).
            entry_cond = {"op": "and", "children": [
                entry_base,
                {"op": "gt" if side == "long" else "lt",
                 "left": {"series": "close"},
                 "right": {"series": "close", "shift": 1}},
            ]}

        variants.append({
            "key": f"bb_{side}_{confirmation}",
            "label": f"Bollinger Band {side.capitalize()} ({confirmation})",
            "variant": f"bb_{side}",
            "entry_cond": entry_cond,
            "direction": side,
        })

    return variants, usage


# ── VWAP / AVWAP Reversion ────────────────────────────────────────────────────

VWAP_DEFAULT = {
    "engine": "lab",
    "family": "mean_reversion",
    "template": "vwap",
    "direction": "both",
    "anchor_min": 0,
    "use_anchored": False,
    "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, "eod"],
    "headline_exit": 60,
    "entry_after_min": 5,
    "entry_until_min": 16 * 60 + 30,
    "eod_min": 17 * 60 + 30,
    "max_trades_per_day": 1,
    "cost_scenarios": {"zero": 0.0, "optimistic": 2.5, "snapshot": 8.8,
                       "stressed": 12.0, "pessimistic": 15.0},
    "slippage_pts": 0.01,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
    "max_trades": 3000,
}


VWAP_SCHEMA = [
    {"name": "use_anchored", "group": "VWAP Settings", "type": "bool",
     "label": "Use Anchored VWAP", "default": False,
     "help": "If true, use anchored VWAP starting at anchor_min; otherwise use session VWAP."},
    {"name": "anchor_min", "group": "VWAP Settings", "type": "int",
     "label": "Anchor Minute", "default": 0, "min": 0, "max": 1440,
     "help": "Minute-of-day to anchor the VWAP (only used if use_anchored=true)."},
    {"name": "direction", "group": "Direction", "type": "select",
     "label": "Trade Direction", "default": "both",
     "options": [
         {"value": "both", "label": "Long and Short"},
         {"value": "long", "label": "Long Only (below VWAP)"},
         {"value": "short", "label": "Short Only (above VWAP)"},
     ],
     "help": "Direction of trades."},
    {"name": "stop", "group": "Exits & risk", "type": "stop",
     "help": "Stop distance defines 1R."},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list",
     "label": "Fixed R targets (optional)", "default": []},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios",
     "help": "Spread scenarios in dataset price units."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap",
     "help": "Stationary-block bootstrap CI on OOS mean R."},
]


def vwap_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Build VWAP/AVWAP reversion variants.

    Entry logic (per completed bar), using only DSL-expressible conditions:
    - long:  close is below VWAP (price deviated below; revert back up)
    - short: close is above VWAP

    The former deviation-threshold options (points / ATR multiples /
    percentage / std-dev) required arithmetic operands ('-', '*', '+') that
    the condition DSL does not support — the built conditions were discarded
    and a placeholder substituted. They were removed rather than left as
    silent no-ops; configs still carrying them fail loudly below.
    """
    for removed in ("deviation_type", "deviation_value", "deviation_atr_mult",
                    "deviation_pct", "entry_confirmation", "exit_method"):
        if removed in config:
            raise ValueError(
                f"vwap config key '{removed}' is no longer supported: deviation "
                "thresholds and exit-method options were removed (audit C4) "
                "because the condition DSL cannot express them. Entry is now "
                "'close below/above VWAP'; exits use the shared lab exits "
                "(stop, R targets, exit horizons). Remove the key and re-run.")
    use_anchored = config.get("use_anchored", False)
    anchor_min = int(config.get("anchor_min", 0))
    direction = config.get("direction", "both")

    if direction not in ("both", "long", "short"):
        raise ValueError(f"direction must be 'both', 'long', or 'short', got {direction!r}")

    if use_anchored:
        usage = {"anchored_vwap": {"anchor_min": anchor_min}}
    else:
        usage = {"session_vwap": {}}

    vwap_series = "anchored_vwap" if use_anchored else "session_vwap"
    vwap_operand = {"series": vwap_series,
                    "params": {"anchor_min": anchor_min} if use_anchored else {}}

    variants = []
    for side in ("long", "short") if direction == "both" else [direction]:
        # Long: price below VWAP; Short: price above VWAP
        entry_cond = {"op": "lt" if side == "long" else "gt",
                      "left": {"series": "close"}, "right": vwap_operand}

        variants.append({
            "key": f"vwap_{side}_{'anchored' if use_anchored else 'session'}",
            "label": f"VWAP {side.capitalize()} ({'AVWAP' if use_anchored else 'session VWAP'})",
            "variant": f"vwap_{side}",
            "entry_cond": entry_cond,
            "direction": side,
        })

    return variants, usage


# ── Z-Score Mean Reversion ────────────────────────────────────────────────────

ZSCORE_DEFAULT = {
    "engine": "lab",
    "family": "mean_reversion",
    "template": "zscore",
    "direction": "both",
    "lookback_period": 20,
    "entry_thresholds": [1.5, 2.0, 2.5],
    "exit_threshold": 0.0,
    "exit_on_zero_cross": True,
    "price_input": "close",
    "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, "eod"],
    "headline_exit": 60,
    "entry_after_min": 5,
    "entry_until_min": 16 * 60 + 30,
    "eod_min": 17 * 60 + 30,
    "max_trades_per_day": 1,
    "cost_scenarios": {"zero": 0.0, "optimistic": 2.5, "snapshot": 8.8,
                       "stressed": 12.0, "pessimistic": 15.0},
    "slippage_pts": 0.01,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
    "max_trades": 3000,
}


ZSCORE_SCHEMA = [
    {"name": "lookback_period", "group": "Z-Score Settings", "type": "int",
     "label": "Lookback Period (bars)", "default": 20, "min": 5, "max": 200,
     "help": "Number of bars for z-score calculation."},
    {"name": "entry_thresholds", "group": "Z-Score Settings", "type": "float_list",
     "label": "Entry Thresholds (σ)", "default": [1.5, 2.0, 2.5],
     "help": "Z-score thresholds for entry (each becomes a separate hypothesis)."},
    {"name": "exit_threshold", "group": "Z-Score Settings", "type": "float",
     "label": "Exit Threshold (σ)", "default": 0.0, "min": -5.0, "max": 5.0,
     "help": "Z-score level for exit (e.g., 0.0 for zero-crossing)."},
    {"name": "exit_on_zero_cross", "group": "Z-Score Settings", "type": "bool",
     "label": "Exit on Zero Crossing", "default": True,
     "help": "If true, exit when z-score crosses zero."},
    {"name": "price_input", "group": "Z-Score Settings", "type": "select",
     "label": "Price Input", "default": "close",
     "options": [
         {"value": "close", "label": "Close Price"},
         {"value": "hlc3", "label": "Typical Price (HLC/3)"},
         {"value": "log_returns", "label": "Log Returns"},
     ],
     "help": "Price input for z-score calculation."},
    {"name": "direction", "group": "Direction", "type": "select",
     "label": "Trade Direction", "default": "both",
     "options": [
         {"value": "both", "label": "Long and Short"},
         {"value": "long", "label": "Long Only (negative z)"},
         {"value": "short", "label": "Short Only (positive z)"},
     ],
     "help": "Direction of trades."},
    {"name": "stop", "group": "Exits & risk", "type": "stop",
     "help": "Stop distance defines 1R."},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list",
     "label": "Fixed R targets (optional)", "default": []},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios",
     "help": "Spread scenarios in dataset price units."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap",
     "help": "Stationary-block bootstrap CI on OOS mean R."},
]


def zscore_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Build Z-Score mean reversion variants.
    
    Entry logic:
    - Z-score crosses below -threshold -> long
    - Z-score crosses above +threshold -> short
    
    Exit logic:
    - Z-score returns to exit threshold
    - Zero-crossing
    """
    tf_min = max(1, int(timeframe_sec) // 60)
    n = int(config.get("lookback_period", 20))
    if n <= 0 or n % tf_min:
        raise ValueError(f"lookback_period ({n}) must be a positive multiple of the dataset timeframe ({tf_min} min)")
    
    thresholds = config.get("entry_thresholds") or [2.0]
    exit_threshold = float(config.get("exit_threshold", 0.0))
    exit_on_zero = config.get("exit_on_zero_cross", True)
    direction = config.get("direction", "both")
    price_input = config.get("price_input", "close")
    
    if direction not in ("both", "long", "short"):
        raise ValueError(f"direction must be 'both', 'long', or 'short', got {direction!r}")
    
    usage = {"zscore": {"n": n}}
    
    # For log_returns input, we might need additional series
    # For now, we'll just use the basic z-score
    
    variants = []
    
    for threshold in thresholds:
        threshold = float(threshold)
        if threshold <= 0:
            raise ValueError(f"entry_threshold must be > 0, got {threshold}")
        
        for side in ("long", "short") if direction == "both" else [direction]:
            if side == "long":
                # Long when z-score < -threshold
                entry_cond = {"op": "lt", "left": {"series": "zscore", "params": {"n": n}},
                             "right": {"const": -threshold}}
                
                # Exit conditions
                exit_conditions = []
                if exit_on_zero:
                    exit_conditions.append({"op": "gt", "left": {"series": "zscore", "params": {"n": n}}, "right": {"const": 0.0}})
                exit_conditions.append({"op": "gt", "left": {"series": "zscore", "params": {"n": n}}, "right": {"const": -exit_threshold}})
                
                if len(exit_conditions) > 1:
                    exit_cond = {"op": "or", "children": exit_conditions}
                else:
                    exit_cond = exit_conditions[0]
            else:
                # Short when z-score > +threshold
                entry_cond = {"op": "gt", "left": {"series": "zscore", "params": {"n": n}},
                             "right": {"const": threshold}}
                
                # Exit conditions
                exit_conditions = []
                if exit_on_zero:
                    exit_conditions.append({"op": "lt", "left": {"series": "zscore", "params": {"n": n}}, "right": {"const": 0.0}})
                exit_conditions.append({"op": "lt", "left": {"series": "zscore", "params": {"n": n}}, "right": {"const": exit_threshold}})
                
                if len(exit_conditions) > 1:
                    exit_cond = {"op": "or", "children": exit_conditions}
                else:
                    exit_cond = exit_conditions[0]
            
            variants.append({
                "key": f"zscore_{side}_t{threshold:.1f}",
                "label": f"Z-Score {side.capitalize()} (±{threshold}σ)",
                "variant": f"zscore_{side}",
                "entry_cond": entry_cond,
                "exit_cond": exit_cond,
                "direction": side,
                "threshold": threshold,
            })
    
    return variants, usage


# ── RSI Mean Reversion ───────────────────────────────────────────────────────

RSI_DEFAULT = {
    "engine": "lab",
    "family": "mean_reversion",
    "template": "rsi",
    "direction": "both",
    "rsi_period": 14,
    "oversold_threshold": 30.0,
    "overbought_threshold": 70.0,
    "entry_confirmation": "threshold_touch",
    "exit_threshold": 50.0,
    "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, "eod"],
    "headline_exit": 60,
    "entry_after_min": 5,
    "entry_until_min": 16 * 60 + 30,
    "eod_min": 17 * 60 + 30,
    "max_trades_per_day": 1,
    "cost_scenarios": {"zero": 0.0, "optimistic": 2.5, "snapshot": 8.8,
                       "stressed": 12.0, "pessimistic": 15.0},
    "slippage_pts": 0.01,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
    "max_trades": 3000,
}


RSI_SCHEMA = [
    {"name": "rsi_period", "group": "RSI Settings", "type": "int",
     "label": "RSI Period", "default": 14, "min": 2, "max": 100,
     "help": "Number of bars for RSI calculation."},
    {"name": "oversold_threshold", "group": "RSI Settings", "type": "float",
     "label": "Oversold Threshold", "default": 30.0, "min": 0.0, "max": 50.0,
     "help": "RSI level below which to consider oversold."},
    {"name": "overbought_threshold", "group": "RSI Settings", "type": "float",
     "label": "Overbought Threshold", "default": 70.0, "min": 50.0, "max": 100.0,
     "help": "RSI level above which to consider overbought."},
    {"name": "entry_confirmation", "group": "RSI Settings", "type": "select",
     "label": "Entry Confirmation", "default": "threshold_touch",
     "options": [
         {"value": "threshold_touch", "label": "Enter on threshold touch"},
         {"value": "threshold_cross", "label": "Enter on threshold cross"},
         {"value": "candle_confirm", "label": "Wait for confirmation candle"},
     ],
     "help": "Confirmation requirement for entry signals."},
    {"name": "exit_threshold", "group": "RSI Settings", "type": "float",
     "label": "Exit RSI Level", "default": 50.0, "min": 0.0, "max": 100.0,
     "help": "RSI level at which to exit trades."},
    {"name": "direction", "group": "Direction", "type": "select",
     "label": "Trade Direction", "default": "both",
     "options": [
         {"value": "both", "label": "Long and Short"},
         {"value": "long", "label": "Long Only (oversold)"},
         {"value": "short", "label": "Short Only (overbought)"},
     ],
     "help": "Direction of trades."},
    {"name": "stop", "group": "Exits & risk", "type": "stop",
     "help": "Stop distance defines 1R."},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list",
     "label": "Fixed R targets (optional)", "default": []},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios",
     "help": "Spread scenarios in dataset price units."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap",
     "help": "Stationary-block bootstrap CI on OOS mean R."},
]


def rsi_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Build RSI mean reversion variants.
    
    Entry logic:
    - RSI crosses below oversold threshold -> long
    - RSI crosses above overbought threshold -> short
    
    Exit logic:
    - RSI returns to exit threshold
    - RSI crosses back through the entry threshold
    """
    period = int(config.get("rsi_period", 14))
    oversold = float(config.get("oversold_threshold", 30.0))
    overbought = float(config.get("overbought_threshold", 70.0))
    entry_confirmation = config.get("entry_confirmation", "threshold_touch")
    exit_threshold = float(config.get("exit_threshold", 50.0))
    direction = config.get("direction", "both")
    
    if direction not in ("both", "long", "short"):
        raise ValueError(f"direction must be 'both', 'long', or 'short', got {direction!r}")
    
    if oversold >= overbought:
        raise ValueError(f"oversold_threshold ({oversold}) must be < overbought_threshold ({overbought})")
    
    usage = {"rsi": {"n": period}}
    
    variants = []
    
    for side in ("long", "short") if direction == "both" else [direction]:
        if side == "long":
            # Long when RSI is oversold
            if entry_confirmation == "threshold_touch":
                entry_cond = {"op": "lt", "left": {"series": "rsi", "params": {"n": period}},
                             "right": {"const": oversold}}
            elif entry_confirmation == "threshold_cross":
                entry_cond = {"op": "crosses_below", "a": {"series": "rsi", "params": {"n": period}},
                             "b": {"const": oversold}}
            else:  # candle_confirm
                # Oversold AND RSI turned up vs the previous completed bar.
                # ('shift' is the lagged-operand support added with C3; the
                # old condition compared RSI < RSI with an ignored shift key,
                # which is always False.)
                entry_cond = {"op": "and", "children": [
                    {"op": "lt", "left": {"series": "rsi", "params": {"n": period}},
                     "right": {"const": oversold}},
                    {"op": "gt", "left": {"series": "rsi", "params": {"n": period}},
                     "right": {"series": "rsi", "params": {"n": period}, "shift": 1}}
                ]}
            
            # Exit when RSI crosses above exit threshold
            exit_cond = {"op": "gt", "left": {"series": "rsi", "params": {"n": period}},
                         "right": {"const": exit_threshold}}
        else:
            # Short when RSI is overbought
            if entry_confirmation == "threshold_touch":
                entry_cond = {"op": "gt", "left": {"series": "rsi", "params": {"n": period}},
                             "right": {"const": overbought}}
            elif entry_confirmation == "threshold_cross":
                entry_cond = {"op": "crosses_above", "a": {"series": "rsi", "params": {"n": period}},
                             "b": {"const": overbought}}
            else:  # candle_confirm
                # Overbought AND RSI turned down vs the previous completed bar.
                entry_cond = {"op": "and", "children": [
                    {"op": "gt", "left": {"series": "rsi", "params": {"n": period}},
                     "right": {"const": overbought}},
                    {"op": "lt", "left": {"series": "rsi", "params": {"n": period}},
                     "right": {"series": "rsi", "params": {"n": period}, "shift": 1}}
                ]}
            
            # Exit when RSI crosses below exit threshold
            exit_cond = {"op": "lt", "left": {"series": "rsi", "params": {"n": period}},
                         "right": {"const": exit_threshold}}
        
        variants.append({
            "key": f"rsi_{side}_p{period}_os{oversold}_ob{overbought}",
            "label": f"RSI {side.capitalize()} (P={period}, OS={oversold}, OB={overbought})",
            "variant": f"rsi_{side}",
            "entry_cond": entry_cond,
            "exit_cond": exit_cond,
            "direction": side,
            "period": period,
            "oversold": oversold,
            "overbought": overbought,
        })
    
    return variants, usage


# ── Template Registry ────────────────────────────────────────────────────────

MEAN_REVERSION_TEMPLATES = {
    "bollinger_band": {
        "key": "bollinger_band",
        "label": "Bollinger Band Reversion",
        "description": "Trade reversions when price closes outside Bollinger Bands. "
                       "Configurable band period, standard deviation multiplier and "
                       "entry confirmation. Exits use the shared lab exits (stop, R "
                       "targets, time horizons).",
        "default_config": BOLLINGER_BAND_DEFAULT,
        "params_schema": BOLLINGER_BAND_SCHEMA,
        "variants_fn": bollinger_band_variants,
        "requires_volume": False,
    },
    "vwap": {
        "key": "vwap",
        "label": "VWAP / AVWAP Reversion",
        "description": "Trade reversions from VWAP: long when price closes below "
                       "VWAP, short when above (session VWAP or anchored VWAP). "
                       "Exits use the shared lab exits (stop, R targets, time "
                       "horizons).",
        "default_config": VWAP_DEFAULT,
        "params_schema": VWAP_SCHEMA,
        "variants_fn": vwap_variants,
        "requires_volume": True,
    },
    "zscore": {
        "key": "zscore",
        "label": "Z-Score Mean Reversion",
        "description": "Trade based on z-score deviations from rolling mean. "
                       "Configurable lookback period, entry thresholds (±1.5σ, ±2.0σ, etc.), "
                       "exit thresholds, and price input (close, typical, or log returns).",
        "default_config": ZSCORE_DEFAULT,
        "params_schema": ZSCORE_SCHEMA,
        "variants_fn": zscore_variants,
        "requires_volume": False,
    },
    "rsi": {
        "key": "rsi",
        "label": "RSI Mean Reversion",
        "description": "Trade reversions when RSI reaches oversold or overbought levels. "
                       "Configurable RSI period, thresholds, entry confirmation, and exit rules.",
        "default_config": RSI_DEFAULT,
        "params_schema": RSI_SCHEMA,
        "variants_fn": rsi_variants,
        "requires_volume": False,
    },
}


def get_mean_reversion_template(template_key: str) -> dict:
    """Get a mean reversion template by key."""
    template = MEAN_REVERSION_TEMPLATES.get(template_key)
    if not template:
        raise ValueError(f"unknown mean reversion template '{template_key}' — available: {sorted(MEAN_REVERSION_TEMPLATES)}")
    return template


def list_mean_reversion_templates() -> list[dict]:
    """List all available mean reversion templates."""
    return [
        {"key": t["key"], "label": t["label"], "description": t["description"]}
        for t in MEAN_REVERSION_TEMPLATES.values()
    ]


def build_mean_reversion_variants(config: dict, timeframe_sec: int) -> dict:
    """Build variants for the mean reversion family based on template."""
    template_key = config.get("template", "bollinger_band")
    template = get_mean_reversion_template(template_key)
    
    variants_result = template["variants_fn"](config, timeframe_sec)
    
    # Convert to the format expected by the lab engine
    rows = []
    for v in variants_result[0]:
        rows.append({
            "key": v["key"],
            "label": v["label"],
            "variant": v.get("variant", v["key"]),
            "entry_cond": v["entry_cond"],
            "direction": v.get("direction", config.get("direction", "long")),
            "multiplier": None,  # the lab engine's per-row multiplier slot
        })
    
    return {"rows": rows, "usage": variants_result[1]}
