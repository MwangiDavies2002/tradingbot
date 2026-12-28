"""families.py
────────────────────────────────────────────────────────────────────────────────
Strategy-family registry for the research lab.

A strategy family is a registered, discoverable category of research logic
built from the shared indicator + condition + simulation engines — never a
hardcoded script. Each family declares:

  * a JSON parameter schema (drives the frontend builder),
  * a default configuration (editable, never hidden),
  * `variants_of(config)`: the prespecified variant grid the run evaluates
    (variants × thresholds — declared BEFORE results are inspected),
  * data requirements (timeframe class, optional inputs like volume),
  * a verdict function (framework-level statistical integrity rules).

Legacy predeclared families (`orb`, `tsm`, `intraday_momentum`) are
registered here too, as script-backed research artifacts: they keep their
frozen laboratory implementations and reports and are NOT reimplemented on
this engine (their historical results are preserved as-is).

The lab's first fully-general family is `drive_reversal` — drive-magnitude
reversal research, expressed entirely through the indicator/condition
library and usable on any intraday OHLC(V) dataset.
"""
from __future__ import annotations

from app.quant.lab import conditions as C
from app.quant.lab import stats as S
from app.quant.lab import mean_reversion_templates as MR
from app.quant.lab import supply_demand as SDF

LAB_CODE_VERSION = "lab-1.0.0"


DRIVE_REVERSAL_DEFAULT = {
    "engine": "lab",
    "family": "drive_reversal",
    "direction": "long",
    "drive_window_min": 60,
    "baseline_days": 20,
    "drive_multipliers": [1.5, 2.0, 3.0],
    "confirmation": "close_inside_range",
    "variants": ["baseline", "vwap_reclaim", "prev_session_low_sweep", "vol_exhaustion"],
    "stop": {"mode": "structure", "structure_series": "window_low",
             "buffer_mode": "atr", "buffer_atr": 0.25, "atr_n": 14,
             "atr_mult": 1.0, "r_distance_pts": 10.0},
    "targets_R": [],
    "exit_horizons_min": [30, 60, 120, "eod"],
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


CUSTOM_DEFAULT = {
    "engine": "lab",
    "family": "custom_condition",
    "direction": "long",
    "usage": {"ema": {"span": 50}, "atr": {"n": 14}},
    "entry_cond": {"op": "crosses_above", "a": {"series": "close"},
                   "b": {"series": "ema", "params": {"span": 50}}},
    "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, "eod"],
    "entry_after_min": 5,
    "entry_until_min": 16 * 60 + 30,
    "eod_min": 17 * 60 + 30,
    "max_trades_per_day": 1,
    "cost_scenarios": {"zero": 0.0, "snapshot": 8.8, "stressed": 12.0},
    "slippage_pts": 0.01,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": False, "n_boot": 2000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
}


DRIVE_REVERSAL_SCHEMA = [
    {"name": "drive_direction", "group": "Drive", "type": "select",
     "label": "Drive direction to fade", "default": "down",
     "options": [ {"value": "down", "label": "Downward drive → long reversal"},
                  {"value": "up", "label": "Upward drive → short reversal"} ],
     "help": "Reversal direction. 'Down' fades a downward drive (going long after a confirmed close back inside the drive's range)."},
    {"name": "drive_window_min", "group": "Drive", "type": "int",
     "label": "Drive window (minutes)", "default": 60, "min": 5, "max": 480,
     "help": "Length of the impulse window (must be a multiple of the dataset timeframe)."},
    {"name": "baseline_days", "group": "Drive", "type": "int",
     "label": "Historical baseline window (days)", "default": 20, "min": 5, "max": 120,
     "help": "Trailing median |drive return| used as the historical baseline for magnitude thresholds."},
    {"name": "drive_multipliers", "group": "Drive", "type": "float_list",
     "label": "Drive-magnitude thresholds (× baseline)",
     "default": [1.5, 2.0, 3.0],
     "help": "Prespecified exploratory thresholds. Each is a SEPARATE hypothesis — all are reported, none is chosen after seeing results."},
    {"name": "confirmation", "group": "Drive", "type": "select",
     "label": "Reversal confirmation", "default": "close_inside_range",
     "options": [{"value": "close_inside_range",
                  "label": "Close back inside the preceding move's range"},
                 {"value": "close_above_range_mid",
                  "label": "Close above the range midpoint (≥50% retrace)"}],
     "help": "Confirmation bar: a close back inside the drive's range ([drive low … drive-start close]) means price has recovered into the prior move's territory."},
    {"name": "variants", "group": "Drive", "type": "multi_select",
     "label": "Filters (each becomes its own cohort row)",
     "default": ["baseline", "vwap_reclaim", "prev_session_low_sweep", "vol_exhaustion"],
     "options": [
         {"value": "baseline", "label": "Unfiltered (control)"},
         {"value": "vwap_reclaim", "label": "VWAP reclaim: confirmation close above session VWAP"},
         {"value": "prev_session_low_sweep", "label": "Sweep: drive traded below the previous session low"},
         {"value": "vol_exhaustion", "label": "Volatility exhaustion: recent vol < drive-window vol"}]},
    {"name": "stop", "group": "Exits & risk", "type": "stop", "help":
     "Stop distance defines 1R. Structural stops reference the drive's low; ATR stops scale with volatility."},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, 120, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day, session tz)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day & variant", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios", "help":
     "Spread scenarios in the dataset's price units (index pts for Germany 40). "
     "Round-trip = (spread/2 + slippage) × 2, applied in R against the stop distance."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap", "help":
     "Stationary-block bootstrap CI on OOS mean R (seeded → reproducible)."},
]


CUSTOM_SCHEMA = [
    {"name": "direction", "group": "Signal", "type": "select",
     "label": "Trade direction", "default": "long",
     "options": [{"value": "long", "label": "Long"}, {"value": "short", "label": "Short"}]},
    {"name": "usage", "group": "Signal", "type": "usage",
     "label": "Indicators to compute", "help": "Named indicator instances; entry conditions reference them by name."},
    {"name": "entry_cond", "group": "Signal", "type": "condition", "help":
     "Entry condition tree over the computed indicators (AND/OR/NOT, comparisons, crosses, within-range)."},
    {"name": "stop", "group": "Exits & risk", "type": "stop"},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list",
     "label": "Fixed R targets (optional)", "default": []},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, "eod"]},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day)", "default": 1050},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 5},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 990},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day", "default": 1, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios"},
    {"name": "slippage_pts", "group": "Costs", "type": "float", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap"},
]

LUXALGO_DEFAULT = {
    "engine": "lab",
    "family": "luxalgo_breaks",
    "direction": "long",
    "modes": ["trendline_break", "nw_envelope_reversion", "confluence"],
    "trendline_pivot_windows": [20, 50],
    "nw_lookback": 200,
    "nw_relative_weight": 8.0,
    "nw_envelope_multipliers": [2.0, 3.0],
    # Experiment 002: fixed 1,000-pip target on the verified XAUUSD pip
    # (1 pip = 0.10 USD/oz — see metadata.CURATED_SPECS.xauusd.pip_source).
    # 1,000 pips = $100/oz. The pip size is EXPLICIT, never assumed.
    "profit_target_pips": 1000,
    "pip_size": 0.10,
    "exp002_confirmations": ["immediate", "close_back_inside", "structure_shift"],
    "exp002_structure_window": 5,
    # gold units: spread + costs are USD/oz; stop distance = atr_mult x ATR(atr_n)
    # on the dataset bar timeframe (M1 gold: ATR(60) ~ $1.5-2.5, spread ~ $0.3)
    "stop": {"mode": "atr", "atr_mult": 2.0, "atr_n": 60,
             "buffer_atr": 0.25, "buffer_mode": "atr"},
    "targets_R": [],
    "exit_horizons_min": [30, 60, 120, "eod"],
    "headline_exit": 60,
    "entry_after_min": 0,
    "entry_until_min": 1200,
    "eod_min": 1395,
    "max_trades_per_day": 3,
    "cost_scenarios": {"zero": 0.0, "optimistic": 0.2, "snapshot": 0.35,
                       "stressed": 0.6, "pessimistic": 1.0},
    "slippage_pts": 0.02,
    "split_fractions": [0.5, 0.25],
    "embargo_days": 1,
    "bootstrap": {"enabled": True, "n_boot": 1000, "block": 10, "seed": 4321},
    "timezone": "Europe/Berlin",
    "max_trades": 3000,
}


LUXALGO_SCHEMA = [
    {"name": "direction", "group": "Signal", "type": "select",
     "label": "Default trade direction (per-variant direction is fixed by mode)",
     "default": "long",
     "options": [{"value": "long", "label": "Long"}, {"value": "short", "label": "Short"}]},
    {"name": "modes", "group": "Signal", "type": "multi_select",
     "label": "Entry modes (each mode × parameter becomes its own cohort row)",
     "default": ["trendline_break", "nw_envelope_reversion", "confluence"],
     "options": [
         {"value": "trendline_break",
          "label": "Trendline break: close breaks the confirmed two-pivot trendline (long on resistance break, short on support break)"},
         {"value": "nw_envelope_reversion",
          "label": "NW envelope reversion: long when close re-crosses above the lower NW band, short when it re-crosses below the upper band"},
         {"value": "confluence",
          "label": "Confluence: trendline break aligned with the NW envelope side (close beyond the mid estimate)"},
         {"value": "exp002_nw_reversion",
          "label": "Experiment 002 — NW envelope reversion with a fixed pip target: SHORT upper-band + LONG control, entry confirmations A/B/C"},
         {"value": "exp003_short_ab",
          "label": "Experiment 003 — Short A/B optimisation: baselines + independent session/volatility/frequency/stop filters + pre-registered improved combos (SHORT only)"},
         {"value": "exp004_short_b_validation",
          "label": "Experiment 004 — VALIDATION: frozen Short B improved control + separately-registered signed-ER direction hypothesis (SHORT only)"}]},
    {"name": "trendline_pivot_windows", "group": "Signal", "type": "float_list",
     "label": "Trendline pivot windows (bars each side)",
     "default": [20, 50],
     "help": "Pivot needs this many completed bars on each side; the line only becomes tradable after confirmation (causal)."},
    {"name": "nw_lookback", "group": "Signal", "type": "int",
     "label": "Nadaraya-Watson lookback (bars)", "default": 200, "min": 10, "max": 1000},
    {"name": "nw_relative_weight", "group": "Signal", "type": "float",
     "label": "NW kernel relative weighting (alpha)", "default": 8.0, "min": 0.5, "max": 50.0},
    {"name": "nw_envelope_multipliers", "group": "Signal", "type": "float_list",
     "label": "NW envelope band multipliers (× MAE)",
     "default": [2.0, 3.0]},
    {"name": "exp002_confirmations", "group": "Signal", "type": "multi_select",
     "label": "Experiment 002 entry confirmations (each becomes its own variant)",
     "default": ["immediate", "close_back_inside", "structure_shift"],
     "options": [
         {"value": "immediate",
          "label": "A — immediate: close beyond the band (breach state)"},
         {"value": "close_back_inside",
          "label": "B — close back inside the envelope after the breach"},
         {"value": "structure_shift",
          "label": "C — M1 micro-structure shift after the breach (close breaks the prior N-bar low/high)"}]},
    {"name": "exp002_structure_window", "group": "Signal", "type": "int",
     "label": "Experiment 002 structure-shift window (bars)",
     "default": 5, "min": 2, "max": 60},
    {"name": "profit_target_pips", "group": "Exits & risk", "type": "float",
     "label": "Fixed profit target (pips; requires pip_size)",
     "default": 1000, "min": 1},
    {"name": "pip_size", "group": "Exits & risk", "type": "float",
     "label": "Pip size in price units (XAUUSD verified: 0.10)",
     "default": 0.10, "min": 0.0001},
    {"name": "stop", "group": "Exits & risk", "type": "stop", "help":
     "Stop distance defines 1R. ATR stops scale with volatility."},
    {"name": "exit_horizons_min", "group": "Exits & risk", "type": "int_list",
     "label": "Exit horizons (minutes, plus 'eod')", "default": [30, 60, 120, "eod"]},
    {"name": "headline_exit", "group": "Exits & risk", "type": "int",
     "label": "Headline exit for the comparison table", "default": 60},
    {"name": "eod_min", "group": "Exits & risk", "type": "int",
     "label": "Session close (minutes-of-day, session tz)", "default": 1395},
    {"name": "entry_after_min", "group": "Exits & risk", "type": "int",
     "label": "Earliest entry minute-of-day", "default": 0},
    {"name": "entry_until_min", "group": "Exits & risk", "type": "int",
     "label": "Last entry minute-of-day", "default": 1200},
    {"name": "max_trades_per_day", "group": "Exits & risk", "type": "int",
     "label": "Max trades per day & variant", "default": 3, "min": 1, "max": 8},
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios", "help":
     "Spread scenarios in the dataset's price units (USD/oz for gold). "
     "Round-trip = (spread/2 + slippage) × 2, applied in R against the stop distance."},
    {"name": "slippage_pts", "group": "Costs", "type": "float",
     "label": "Slippage per fill (price units)", "default": 0.01},
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair",
     "label": "Chronological dev/val split (rest = OOS)", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int",
     "label": "Embargo days around cohort boundaries", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap", "help":
     "Stationary-block bootstrap CI on OOS mean R (seeded → reproducible)."},
]


# This model is intentionally constrained to the connected MT5 XAUUSD M1
# source.  Its limit-order fill semantics need M1 bid/ask touch data and must
# not be run through the generic OHLC event engine.
LEVEL_LIMIT_GOLD_DEFAULT = {
    "engine": "level_limit_gold", "family": "level_limit_gold",
    "name": "XAUUSD Level Limit paper scenario", "signal_tf": "15m",
    "tp_pips": 1000, "base_lots": 1.0, "reroll_lots": 2.0,
    "reroll_pips": 1000, "max_rerolls": 1, "order_ttl_bars": 1,
    "use_zscore_filter": True, "z_min": 1.5,
    "use_regime_gate": True, "vr_max": 0.95,
    "half_life_max_bars": 24.0, "history_bars": 60000,
}

LEVEL_LIMIT_GOLD_SCHEMA = [
    {"name": "history_bars", "group": "Data", "type": "int", "label": "MT5 M1 history bars", "default": 60000, "min": 10000, "max": 120000,
     "help": "Completed XAUUSD M1 bars read from the connected MT5 terminal. No order is sent."},
    {"name": "tp_pips", "group": "Orders", "type": "int", "label": "Take-profit (pips)", "default": 1000, "min": 1},
    {"name": "base_lots", "group": "Orders", "type": "float", "label": "Initial paper lots", "default": 1.0, "min": 0.01},
    {"name": "reroll_lots", "group": "Orders", "type": "float", "label": "Reroll paper lots", "default": 2.0, "min": 0.01},
    {"name": "reroll_pips", "group": "Orders", "type": "int", "label": "Reroll distance (pips)", "default": 1000, "min": 1},
    {"name": "max_rerolls", "group": "Orders", "type": "int", "label": "Maximum rerolls", "default": 1, "min": 0, "max": 5},
    {"name": "order_ttl_bars", "group": "Orders", "type": "int", "label": "Limit TTL (M15 bars)", "default": 1, "min": 1, "max": 20},
    {"name": "use_zscore_filter", "group": "Filters", "type": "bool", "label": "Require Z-score extreme", "default": True},
    {"name": "z_min", "group": "Filters", "type": "float", "label": "Minimum Z-score", "default": 1.5, "min": 0},
    {"name": "use_regime_gate", "group": "Filters", "type": "bool", "label": "Require mean-reverting regime", "default": True},
    {"name": "vr_max", "group": "Filters", "type": "float", "label": "Maximum variance ratio", "default": 0.95, "min": 0.01},
    {"name": "half_life_max_bars", "group": "Filters", "type": "float", "label": "Maximum half-life (M15 bars)", "default": 24.0, "min": 1},
]

GOLD_BREAKOUT_REVERSAL_DEFAULT = {
    "engine": "gold_breakout_reversal", "family": "gold_breakout_reversal",
    "name": "XAUUSD 500-pip breakout / 1,000-pip reversal — 1-year study",
    "history_bars": 400000, "pip_size_usd": 0.10,
    "max_breakout_pips": 500, "reversal_pips": 1000, "horizon_hours": 24,
}

GOLD_BREAKOUT_REVERSAL_SCHEMA = [
    {"name": "history_bars", "group": "Data", "type": "int",
     "label": "MT5 M1 history bars", "default": 400000, "min": 10000, "max": 500000,
     "help": "400,000 completed M1 bars targets at least one calendar year. MT5 must have enough chart history loaded."},
    {"name": "pip_size_usd", "group": "Event definition", "type": "float",
     "label": "USD per pip", "default": 0.10, "min": 0.001,
     "help": "At $0.10 per pip, 500 pips = $50 and 1,000 pips = $100."},
    {"name": "max_breakout_pips", "group": "Event definition", "type": "int",
     "label": "Maximum breakout beyond level (pips)", "default": 500, "min": 1},
    {"name": "reversal_pips", "group": "Event definition", "type": "int",
     "label": "Reversal from breakout extreme (pips)", "default": 1000, "min": 1},
    {"name": "horizon_hours", "group": "Event definition", "type": "int",
     "label": "Time allowed for reversal (hours)", "default": 24, "min": 1, "max": 168},
]

GOLD_LIQUIDITY_COMPARISON_DEFAULT = {
    "engine": "gold_liquidity_comparison",
    "family": "gold_liquidity_comparison",
    "name": "XAUUSD important liquidity levels vs ordinary breakouts",
    "history_bars": 400000,
    "pip_size_usd": 0.10,
    "max_breakout_pips": 500,
    "reversal_pips": 1000,
    "horizon_hours": 24,
    "swing_left_bars": 5,
    "swing_right_bars": 5,
    "equal_tolerance_pips": 5,
    "control_exclusion_pips": 5,
    "bootstrap_replicates": 1000,
    "bootstrap_block_weeks": 4,
    "seed": 20261205,
    "development_fraction": 0.70,
}

GOLD_LIQUIDITY_COMPARISON_SCHEMA = [
    {"name": "history_bars", "group": "Data", "type": "int",
     "label": "MT5 M1 history bars", "default": 400000, "min": 10000, "max": 500000,
     "help": "The stored local cache is reused when it contains enough bars; otherwise history is loaded and merged from MT5."},
    {"name": "pip_size_usd", "group": "Event definition", "type": "float",
     "label": "USD per pip", "default": 0.10, "min": 0.001,
     "help": "At $0.10 per pip, the breakout cap is $50 and the reversal target is $100."},
    {"name": "max_breakout_pips", "group": "Event definition", "type": "int",
     "label": "Maximum initial breakout (pips)", "default": 500, "min": 1},
    {"name": "reversal_pips", "group": "Event definition", "type": "int",
     "label": "Reversal from running extreme (pips)", "default": 1000, "min": 1},
    {"name": "swing_left_bars", "group": "Liquidity definitions", "type": "int",
     "label": "M15 swing bars to left", "default": 5, "min": 1, "max": 20},
    {"name": "swing_right_bars", "group": "Liquidity definitions", "type": "int",
     "label": "M15 swing confirmation bars", "default": 5, "min": 1, "max": 20,
     "help": "A pivot becomes available only after these completed right-side bars."},
    {"name": "equal_tolerance_pips", "group": "Liquidity definitions", "type": "int",
     "label": "Equal-high/low tolerance (pips)", "default": 5, "min": 1, "max": 50},
    {"name": "control_exclusion_pips", "group": "Control definition", "type": "int",
     "label": "Control confluence exclusion (pips)", "default": 5, "min": 1, "max": 50},
    {"name": "bootstrap_replicates", "group": "Statistics", "type": "int",
     "label": "Weekly block-bootstrap replicates", "default": 1000, "min": 100, "max": 10000},
    {"name": "bootstrap_block_weeks", "group": "Statistics", "type": "int",
     "label": "Moving-block length (weeks)", "default": 4, "min": 1, "max": 12},
    {"name": "seed", "group": "Statistics", "type": "int",
     "label": "Bootstrap seed", "default": 20261205},
    {"name": "development_fraction", "group": "Validation", "type": "float",
     "label": "Development fraction by time", "default": 0.70, "min": 0.50, "max": 0.85,
     "help": "Final sample portion is chronological out-of-sample; a 48-hour purge is applied around the split."},
]

GOLD_LIQUIDITY_TRADING_V3_DEFAULT = {
    "engine": "gold_liquidity_trading_v3",
    "family": "gold_liquidity_trading_v3",
    "name": "XAUUSD Liquidity Breakouts v3 — M15 gross fixed-risk and recovery",
    "history_bars": 400000,
    "level_categories": [
        "prior_month", "prior_week", "prior_day", "session_asia",
        "session_london", "session_new_york", "equal_high_low",
        "confirmed_swing", "ordinary_control",
    ],
    "pip_size_usd": 0.10,
    "point_usd": 0.01,
    "max_breakout_pips": 500,
    "stop_pips": 500,
    "target_pips": [500, 1000, 1500],
    "sweep_windows": [3, 5],
    "continuation_expiry_bars": 4,
    "max_hold_bars": 96,
    "recovery_distance_pips": 1000,
    "recovery_expiry_hours": 24,
    "recovery_targets_pips": [500, 1000],
    "recovery_depths": [0, 1, 2, 3],
    "recovery_variants": ["A", "B"],
    "cooldown_minutes": 60,
    "equal_tolerance_pips": 5,
    "control_exclusion_pips": 5,
    "pyramid_enabled": False,
    "pyramid_start_pips": 500,
    "pyramid_interval_pips": 100,
    "bootstrap_replicates": 1000,
    "bootstrap_block_weeks": 4,
    "seed": 20261205,
    "development_fraction": 0.70,
    "purge_hours": 48,
}

GOLD_LIQUIDITY_TRADING_V3_SCHEMA = [
    {"name": "history_bars", "group": "Data", "type": "int",
     "label": "MT5 M1 history bars", "default": 400000, "min": 10000, "max": 500000,
     "help": "Reuses the stored XAUUSD M1 cache when it has enough completed bars."},
    {"name": "pip_size_usd", "group": "Fixed risk", "type": "float",
     "label": "USD per XAUUSD pip", "default": 0.10, "min": 0.001,
     "help": "500 pips = $50, the fixed 1R stop distance."},
    {"name": "level_categories", "group": "Levels", "type": "multi_select",
     "label": "Level categories",
     "default": [
         "prior_month", "prior_week", "prior_day", "session_asia",
         "session_london", "session_new_york", "equal_high_low",
         "confirmed_swing", "ordinary_control",
     ],
     "options": [
         {"value": "prior_month", "label": "Previous month high/low"},
         {"value": "prior_week", "label": "Previous week high/low"},
         {"value": "prior_day", "label": "Previous day high/low"},
         {"value": "session_asia", "label": "Asia session high/low"},
         {"value": "session_london", "label": "London session high/low"},
         {"value": "session_new_york", "label": "New York session high/low"},
         {"value": "equal_high_low", "label": "Equal highs/lows"},
         {"value": "confirmed_swing", "label": "Confirmed M15 swing high/low"},
         {"value": "ordinary_control", "label": "M15 control"},
     ],
     "help": "Session levels use 00:00–09:00 Asia/Tokyo and 08:00–17:00 Europe/London or America/New_York, with IANA daylight-saving rules."},
    {"name": "recovery_variants", "group": "Compounding", "type": "multi_select",
     "label": "Recovery variants",
     "default": ["A", "B"],
     "options": [
         {"value": "A", "label": "Same-direction recovery"},
         {"value": "B", "label": "Opposite-direction recovery"},
     ],
     "help": "Choose none for the no-recovery baseline; recovery is separate from pyramiding."},
    {"name": "pyramid_enabled", "group": "Compounding", "type": "bool",
     "label": "Include pyramiding stress comparison", "default": False,
     "help": "Disabled by default. Enable only to run a separate on/off tail-risk comparison; it adds one equal-size 1R leg at +500 pips, then every +100 pips."},
    {"name": "bootstrap_replicates", "group": "Statistics", "type": "int",
     "label": "Weekly block-bootstrap replicates", "default": 1000, "min": 100, "max": 10000},
    {"name": "development_fraction", "group": "Validation", "type": "float",
     "label": "Development share", "default": 0.70, "min": 0.70, "max": 0.70,
     "help": "Locked chronological 70/30 split; final 30% is not tuned."},
]


SUPPLY_DEMAND_SCHEMA = [
    # ── zones ──
    {"name": "zone_tf_min", "group": "Zones", "type": "select",
     "label": "Zone timeframe (minutes)", "default": 60,
     "options": [{"value": 15, "label": "M15"}, {"value": 30, "label": "M30"},
                 {"value": 60, "label": "H1"}, {"value": 120, "label": "H2"},
                 {"value": 240, "label": "H4"}],
     "help": "Higher timeframe on which supply/demand zones are detected. Always a multiple of the entry timeframe."},
    {"name": "entry_tf_min", "group": "Zones", "type": "select",
     "label": "Entry timeframe (minutes, 0 = dataset native)", "default": 0,
     "options": [{"value": 0, "label": "Dataset native"}, {"value": 5, "label": "M5"},
                 {"value": 15, "label": "M15"}, {"value": 30, "label": "M30"},
                 {"value": 60, "label": "H1"}]},
    {"name": "base_candles_min", "group": "Zones", "type": "int", "default": 1, "min": 1, "max": 10,
     "label": "Min base candles"},
    {"name": "base_candles_max", "group": "Zones", "type": "int", "default": 6, "min": 1, "max": 15,
     "label": "Max base candles"},
    {"name": "base_max_range_atr", "group": "Zones", "type": "float", "default": 0.8,
     "label": "Base candle range ≤ k × ATR", "help": "ATR-normalised (cross-instrument safe)."},
    {"name": "base_max_body_frac", "group": "Zones", "type": "float", "default": 0.0,
     "label": "Max body fraction of base range (0 = any)"},
    {"name": "zone_boundary", "group": "Zones", "type": "select", "default": "range",
     "options": [{"value": "range", "label": "Wick range"}, {"value": "body", "label": "Bodies only"}]},
    {"name": "departure_candles", "group": "Zones", "type": "int", "default": 1, "min": 1, "max": 5,
     "label": "Departure candles"},
    {"name": "departure_min_atr", "group": "Zones", "type": "float", "default": 1.5,
     "label": "Min departure (× ATR)"},
    {"name": "departure_strong_atr", "group": "Zones", "type": "float", "default": 3.0,
     "label": "Strong departure (≥ × ATR)"},
    {"name": "require_structure_break", "group": "Zones", "type": "bool", "default": True,
     "label": "Departure must close beyond the base extreme"},
    {"name": "zone_age_max_bars", "group": "Zones", "type": "int", "default": 0, "min": 0,
     "label": "Max zone age (entry bars, 0 = unlimited)"},
    {"name": "atr_n", "group": "Zones", "type": "int", "default": 14, "min": 2, "max": 100},
    # ── entries ──
    {"name": "experiment_mode", "group": "Entries", "type": "select",
     "default": "controlled_comparisons",
     "options": [{"value": "controlled_comparisons", "label": "Controlled comparisons (staged, frozen baseline)"},
                 {"value": "custom_grid", "label": "Custom grid (capped by max variants)"}]},
    {"name": "sides", "group": "Entries", "type": "multi_select", "default": ["demand", "supply"],
     "options": [{"value": "demand", "label": "Demand (bullish departure)"},
                 {"value": "supply", "label": "Supply (bearish departure)"}],
     "help": "Select one side to test supply-only or demand-only; with both selected the "
             "staged grid runs the demand-vs-supply comparison. Unchecking both tests both sides."},
    {"name": "entry_models", "group": "Entries", "type": "multi_select", "default": ["first_touch"],
     "options": [{"value": "first_touch", "label": "S1 first touch"},
                 {"value": "rejection", "label": "S2 rejection candle"},
                 {"value": "structure", "label": "S3 structure confirmation (BoS/ChoCH)"},
                 {"value": "sweep_reclaim", "label": "S4 liquidity sweep + reclaim"}],
     "help": "Used by the custom grid; controlled comparisons test all four prespecified."},
    {"name": "first_touch_level", "group": "Entries", "type": "select", "default": "proximal",
     "options": [{"value": "proximal", "label": "Proximal boundary"},
                 {"value": "mid", "label": "Zone mid"},
                 {"value": "depth", "label": "Penetration depth"}]},
    {"name": "first_touch_depth_pct", "group": "Entries", "type": "float", "default": 50.0,
     "label": "Penetration depth (% of zone, first_touch_level=depth)"},
    {"name": "rejection_mode", "group": "Entries", "type": "select", "default": "close_back_outside",
     "options": [{"value": "close_back_outside", "label": "Close back outside the zone"},
                 {"value": "wick_rejection", "label": "Wick rejection (close in far third)"},
                 {"value": "engulfing", "label": "Engulfing confirmation"}]},
    {"name": "confirm_window", "group": "Entries", "type": "int", "default": 3, "min": 1, "max": 20,
     "label": "Confirmation window (bars)"},
    {"name": "entry_method", "group": "Entries", "type": "select", "default": "next_open",
     "options": [{"value": "next_open", "label": "Next open after confirmation"},
                 {"value": "confirm_close", "label": "At the confirmation close"}]},
    {"name": "structure_swing_lookback", "group": "Entries", "type": "int", "default": 3, "min": 1},
    {"name": "structure_swing_confirm", "group": "Entries", "type": "int", "default": 2, "min": 1},
    {"name": "structure_window", "group": "Entries", "type": "int", "default": 12, "min": 1},
    {"name": "liquidity_lookback", "group": "Entries", "type": "int", "default": 12, "min": 1},
    {"name": "reclaim_window", "group": "Entries", "type": "int", "default": 3, "min": 1},
    # ── filters (separate dimensions — never silently additive) ──
    {"name": "freshness", "group": "Filters", "type": "select", "default": "any",
     "options": [{"value": "any", "label": "Any"}, {"value": "fresh", "label": "Fresh only"},
                 {"value": "tested", "label": "Previously tested only"}]},
    {"name": "base_type_filter", "group": "Filters", "type": "select", "default": "any",
     "options": [{"value": "any", "label": "Any"}, {"value": "single", "label": "Single-candle bases"},
                 {"value": "multi", "label": "Multi-candle bases"}]},
    {"name": "strength_filter", "group": "Filters", "type": "select", "default": "any",
     "options": [{"value": "any", "label": "Any"}, {"value": "weak", "label": "Weak departures"},
                 {"value": "strong", "label": "Strong departures"}]},
    {"name": "htf_trend", "group": "Filters", "type": "select", "default": "off",
     "options": [{"value": "off", "label": "Off"}, {"value": "ema_align", "label": "HTF EMA aligned"},
                 {"value": "structure_align", "label": "HTF structure aligned"},
                 {"value": "ema_align+structure_align", "label": "EMA + structure aligned"},
                 {"value": "ema_counter", "label": "EMA counter-trend"}]},
    {"name": "htf_ema_period", "group": "Filters", "type": "int", "default": 20, "min": 2},
    {"name": "ref_level_filter", "group": "Filters", "type": "select", "default": "off",
     "options": [{"value": "off", "label": "Off"}, {"value": "pdh_pdl", "label": "Previous day high/low"},
                 {"value": "vwap_align", "label": "Session VWAP alignment"},
                 {"value": "atr_rank", "label": "Volatility rank (ATR ≥ trailing median)"}]},
    {"name": "entry_after_min", "group": "Filters", "type": "int", "default": 0,
     "label": "Entry window start (minute-of-day, session tz)"},
    {"name": "entry_until_min", "group": "Filters", "type": "int", "default": 1439,
     "label": "Entry window end (minute-of-day)"},
    # ── exits & risk ──
    {"name": "stop_mode", "group": "Exits & risk", "type": "select", "default": "distal",
     "options": [{"value": "distal", "label": "Beyond distal boundary"},
                 {"value": "trigger_bar", "label": "Beyond trigger/confirmation bar"},
                 {"value": "atr", "label": "ATR multiple from entry"}]},
    {"name": "stop_buffer_mode", "group": "Exits & risk", "type": "select", "default": "atr",
     "options": [{"value": "atr", "label": "ATR-normalised"}, {"value": "pts", "label": "Price units (pts)"}]},
    {"name": "stop_buffer_atr", "group": "Exits & risk", "type": "float", "default": 0.25},
    {"name": "stop_buffer_pts", "group": "Exits & risk", "type": "float", "default": 0.0},
    {"name": "atr_stop_distance_mult", "group": "Exits & risk", "type": "float", "default": 1.5,
     "label": "ATR stop distance multiplier (stop_mode=atr)"},
    {"name": "targets_R", "group": "Exits & risk", "type": "float_list", "default": [2.0],
     "label": "Fixed R targets"},
    {"name": "zone_target", "group": "Exits & risk", "type": "bool", "default": False,
     "label": "Target the opposing zone's proximal boundary"},
    {"name": "swing_target", "group": "Exits & risk", "type": "bool", "default": False,
     "label": "Target the previous confirmed swing"},
    {"name": "partial_tp_R", "group": "Exits & risk", "type": "float", "default": 0.0,
     "label": "Partial TP at R (0 = off)"},
    {"name": "partial_fraction", "group": "Exits & risk", "type": "float", "default": 0.5},
    {"name": "break_even_R", "group": "Exits & risk", "type": "float", "default": 0.0,
     "label": "Move stop to break-even at R (0 = off)"},
    {"name": "trailing_atr_mult", "group": "Exits & risk", "type": "float", "default": 0.0,
     "label": "ATR trailing stop (0 = off)"},
    {"name": "max_hold_bars", "group": "Exits & risk", "type": "int", "default": 96, "min": 1},
    {"name": "max_trades_per_zone", "group": "Exits & risk", "type": "int", "default": 1, "min": 1},
    {"name": "max_trades", "group": "Exits & risk", "type": "int", "default": 5000, "min": 100},
    # ── costs ──
    {"name": "cost_scenarios", "group": "Costs", "type": "cost_scenarios", "help":
     "Per-scenario spreads in the dataset's own price units — never pip-transferred across instruments."},
    {"name": "slippage_pts", "group": "Costs", "type": "float", "default": 0.0},
    # ── statistics ──
    {"name": "split_fractions", "group": "Statistics", "type": "frac_pair", "default": [0.5, 0.25]},
    {"name": "embargo_days", "group": "Statistics", "type": "int", "default": 1, "min": 0, "max": 10},
    {"name": "bootstrap", "group": "Statistics", "type": "bootstrap"},
    # ── run grid ──
    {"name": "max_variants", "group": "Run grid", "type": "int", "default": 40, "min": 1, "max": 200,
     "label": "Experiment-size limit (variants)"},
]


# ── variant construction ──────────────────────────────────────────────────────

def _raw(series: str) -> dict:
    return {"series": series}


def _ind(series: str, **params) -> dict:
    return {"series": series, "params": params}


def _nw_confirmation_cond(conf: str, direction: str, m_idx: int) -> dict:
    """NW-envelope reversion entry conditions (Exp002/003). All operand
    series are causal; shift-1 operands were fully formed before the signal
    bar — no look-ahead."""
    up = f"nw_envelope_upper_{m_idx}"
    lo = f"nw_envelope_lower_{m_idx}"
    # A — immediate: close beyond the band (breach state at bar close)
    if conf == "immediate":
        if direction == "short":
            return {"op": "gt", "left": {"series": "close"}, "right": {"series": up}}
        return {"op": "lt", "left": {"series": "close"}, "right": {"series": lo}}
    # B — the breach bar COMPLETED and price closed back inside
    if conf == "close_back_inside":
        if direction == "short":
            return {"op": "and", "children": [
                {"op": "gt", "left": {"series": "close", "shift": 1},
                 "right": {"series": up, "shift": 1}},
                {"op": "lt", "left": {"series": "close"}, "right": {"series": up}},
            ]}
        return {"op": "and", "children": [
            {"op": "lt", "left": {"series": "close", "shift": 1},
             "right": {"series": lo, "shift": 1}},
            {"op": "gt", "left": {"series": "close"}, "right": {"series": lo}},
        ]}
    # C — M1 micro-structure shift after the breach: the close breaks
    # the prior window's low (short) / high (long). The window level
    # is SHIFTED one bar: it was fully formed before the signal bar.
    if direction == "short":
        return {"op": "and", "children": [
            {"op": "gt", "left": {"series": "close", "shift": 1},
             "right": {"series": up, "shift": 1}},
            {"op": "lt", "left": {"series": "close"},
             "right": {"series": "window_low", "shift": 1}},
        ]}
    return {"op": "and", "children": [
        {"op": "lt", "left": {"series": "close", "shift": 1},
         "right": {"series": lo, "shift": 1}},
        {"op": "gt", "left": {"series": "close"},
         "right": {"series": "window_high", "shift": 1}},
    ]}


def drive_reversal_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Expand the drive-reversal config into the prespecified variant grid:
    (variant × multiplier) rows. Returns (variants, series_usage).

    Every variant's entry condition references completed bars only:
      * drive: |drive_return| ≥ m × baseline AND drive in the fade direction
      * confirmation: close back INSIDE the drive's range
        ([window low … close at the window start]), optionally weighted.
    """
    tf_min = max(1, int(timeframe_sec) // 60)
    window = int(config.get("drive_window_min", 60))
    if window <= 0 or window % tf_min:
        raise ValueError(f"drive_window_min ({window}) must be a positive multiple of the "
                         f"dataset timeframe ({tf_min} min)")
    w = window // tf_min
    baseline_days = int(config.get("baseline_days", 20))
    if baseline_days <= 0:
        raise ValueError(f"baseline_days ({baseline_days}) must be positive")
    direction = config.get("drive_direction", "down")
    if direction not in ("down", "up"):
        raise ValueError(f"drive_direction must be 'down' or 'up', got {direction!r}")
    KNOWN_VARIANTS = ("baseline", "vwap_reclaim", "prev_session_low_sweep",
                      "vol_exhaustion")
    variants = list(config.get("variants") or ["baseline"])
    unknown = [v for v in variants if v not in KNOWN_VARIANTS]
    if unknown:
        raise ValueError(f"unknown drive_reversal variant(s) {unknown} — "
                         f"allowed: {list(KNOWN_VARIANTS)}")
    conf_mode = config.get("confirmation", "close_inside_range")

    usage = {
        "drive_ratio": {"window": w, "baseline_days": baseline_days},
        "drive_return": {"window": w},
        "window_low": {"window": w},
        "window_high": {"window": w},
        "window_open": {"window": w},
        "window_mid": {"window": w},
        "vol_ratio": {"short": max(2, w // 4), "long": max(5, w)},
        "prev_session_low": {},
    }
    if "vwap_reclaim" in variants:
        usage["session_vwap"] = {}

    sig = "lt" if direction == "down" else "gt"

    # confirmation: close back inside the preceding move's range
    if conf_mode == "close_inside_range":
        lo, hi = _ind("window_low", window=w), _ind("window_open", window=w)
        if direction == "up":
            lo, hi = _ind("window_open", window=w), _ind("window_high", window=w)
        confirm = {"op": "within", "a": _raw("close"), "lo": lo, "hi": hi}
    elif conf_mode == "close_above_range_mid":
        # ≥50% retrace of the drive's range: close beyond the range midpoint
        if direction == "down":
            confirm = {"op": "gt", "left": _raw("close"), "right": _ind("window_mid", window=w)}
        else:
            confirm = {"op": "lt", "left": _raw("close"), "right": _ind("window_mid", window=w)}
    else:
        raise ValueError(f"unknown confirmation mode '{conf_mode}' — allowed: "
                         "close_inside_range, close_above_range_mid")

    out = []
    for mult in (config.get("drive_multipliers") or [1.5]):
        mult = float(mult)
        if mult <= 0:
            raise ValueError(f"drive multiplier must be > 0, got {mult}")
        drive_m = {"op": "and", "children": [
            {"op": "gt", "left": _ind("drive_ratio", window=w, baseline_days=baseline_days),
             "right": {"const": mult}},
            {"op": sig, "left": _ind("drive_return", window=w), "right": {"const": 0.0}},
        ]}
        for v in variants:
            filters = []
            if v == "vwap_reclaim":
                filters.append({"op": "gt", "left": _raw("close"), "right": _ind("session_vwap")})
            elif v == "prev_session_low_sweep":
                # the drive traded below the previous session low (level swept
                # and then reclaimed back inside the drive range)
                filters.append({"op": "lt", "left": _ind("window_low", window=w),
                                "right": _ind("prev_session_low")})
            elif v == "vol_exhaustion":
                # short-window realized vol below the drive-window baseline vol:
                # declining volatility after the initial impulse
                filters.append({"op": "lt", "left": _ind("vol_ratio", short=max(2, w // 4), long=max(5, w)),
                                "right": {"const": 1.0}})
            elif v != "baseline":
                raise ValueError(f"unknown variant '{v}' — allowed: baseline, "
                                 "vwap_reclaim, prev_session_low_sweep, vol_exhaustion")
            children = [drive_m] + ([confirm] if confirm else []) + filters
            cond = {"op": "and", "children": children}
            out.append({
                "key": f"{v}@x{mult:g}",
                "label": f"{v} (drive ≥ {mult:g}× baseline)",
                "variant": v, "multiplier": mult,
                "entry_cond": cond,
            })
    return out, usage


def luxalgo_variants(config: dict, timeframe_sec: int) -> tuple[list[dict], dict]:
    """Expand the LuxAlgo-style config into the variant grid:
    trendline-break × pivot window, NW-envelope reversion × band multiplier,
    and confluence rows. Returns (variants, series_usage)."""
    windows = config.get("trendline_pivot_windows") or [20]
    if not isinstance(windows, list) or not windows:
        raise ValueError("trendline_pivot_windows must be a non-empty list of integers")
    try:
        windows = sorted({int(w) for w in windows})
    except (TypeError, ValueError):
        raise ValueError("trendline_pivot_windows must contain integers")
    bad = [w for w in windows if w < 2]
    if bad:
        raise ValueError(f"trendline_pivot_windows entries must be >= 2 bars, got {bad}")

    nw_lookback = int(config.get("nw_lookback", 200))
    if nw_lookback < 5:
        raise ValueError(f"nw_lookback ({nw_lookback}) must be >= 5 bars")
    nw_alpha = float(config.get("nw_relative_weight", 8.0))
    if nw_alpha <= 0:
        raise ValueError("nw_relative_weight must be > 0")
    mults = config.get("nw_envelope_multipliers") or [2.0]
    if not isinstance(mults, list) or not mults:
        raise ValueError("nw_envelope_multipliers must be a non-empty list")
    try:
        mults = sorted({float(m) for m in mults})
    except (TypeError, ValueError):
        raise ValueError("nw_envelope_multipliers must contain numbers")
    bad = [m for m in mults if m <= 0]
    if bad:
        raise ValueError(f"nw_envelope_multipliers entries must be > 0, got {bad}")

    modes = list(config.get("modes") or
                 ["trendline_break", "nw_envelope_reversion", "confluence"])
    KNOWN_MODES = ("trendline_break", "nw_envelope_reversion", "confluence",
                   "exp002_nw_reversion", "exp003_short_ab",
                   "exp004_short_b_validation")
    unknown = [m for m in modes if m not in KNOWN_MODES]
    if unknown:
        raise ValueError(f"unknown luxalgo_breaks mode(s) {unknown} — "
                         f"allowed: {list(KNOWN_MODES)}")

    usage: dict[str, dict] = {}
    # the engine computes one params-set per series name, so each instance of
    # the same indicator (two pivot windows, two envelope multipliers) gets a
    # numbered alias registered in indicators.SERIES
    if any(m in ("trendline_break", "confluence") for m in modes):
        for idx, w in enumerate(windows, start=1):
            usage[f"trendline_upper_break_{idx}"] = {"pivot_window": w}
            usage[f"trendline_lower_break_{idx}"] = {"pivot_window": w}
            usage[f"trendline_upper_line_{idx}"] = {"pivot_window": w}
            usage[f"trendline_lower_line_{idx}"] = {"pivot_window": w}
    for idx, m in enumerate(mults, start=1):
        usage[f"nw_envelope_lower_{idx}"] = {"lookback": nw_lookback,
                                             "relative_weight": nw_alpha,
                                             "mult": m}
        usage[f"nw_envelope_upper_{idx}"] = {"lookback": nw_lookback,
                                             "relative_weight": nw_alpha,
                                             "mult": m}
        usage[f"nw_envelope_mid_{idx}"] = {"lookback": nw_lookback,
                                           "relative_weight": nw_alpha}

    def brk_up(idx):
        return {"op": "gt", "left": {"series": f"trendline_upper_break_{idx}"},
                "right": {"const": 0.5}}

    def brk_dn(idx):
        return {"op": "lt", "left": {"series": f"trendline_lower_break_{idx}"},
                "right": {"const": 0.5}}

    rows = []
    for w_idx, w in enumerate(windows, start=1):
        if "trendline_break" in modes:
            rows.append({
                "key": f"tl_break_up@w{w}",
                "label": f"Trendline break LONG (pivot window {w})",
                "variant": "trendline_break", "multiplier": float(w),
                "direction": "long", "entry_cond": brk_up(w_idx),
            })
            rows.append({
                "key": f"tl_break_dn@w{w}",
                "label": f"Trendline break SHORT (pivot window {w})",
                "variant": "trendline_break", "multiplier": float(w),
                "direction": "short", "entry_cond": brk_dn(w_idx),
            })
        if "nw_envelope_reversion" in modes:
            for m_idx, m in enumerate(mults, start=1):
                rows.append({
                    "key": f"nw_rev_long@{m:g}",
                    "label": f"NW envelope reversion LONG (lower band ×{m:g})",
                    "variant": "nw_envelope_reversion", "multiplier": m,
                    "direction": "long",
                    "entry_cond": {"op": "crosses_above", "a": {"series": "close"},
                                   "b": {"series": f"nw_envelope_lower_{m_idx}"}},
                })
                rows.append({
                    "key": f"nw_rev_short@{m:g}",
                    "label": f"NW envelope reversion SHORT (upper band ×{m:g})",
                    "variant": "nw_envelope_reversion", "multiplier": m,
                    "direction": "short",
                    "entry_cond": {"op": "crosses_below", "a": {"series": "close"},
                                   "b": {"series": f"nw_envelope_upper_{m_idx}"}},
                })
        if "confluence" in modes:
            for m_idx, m in enumerate(mults, start=1):
                rows.append({
                    "key": f"conf_long@w{w}@{m:g}",
                    "label": f"Confluence LONG (break w{w} + close > NW mid, bands ×{m:g})",
                    "variant": "confluence", "multiplier": m,
                    "direction": "long",
                    "entry_cond": {"op": "and", "children": [
                        brk_up(w_idx),
                        {"op": "gt", "left": {"series": "close"},
                         "right": {"series": f"nw_envelope_mid_{m_idx}"}},
                    ]},
                })
                rows.append({
                    "key": f"conf_short@w{w}@{m:g}",
                    "label": f"Confluence SHORT (break w{w} + close < NW mid, bands ×{m:g})",
                    "variant": "confluence", "multiplier": m,
                    "direction": "short",
                    "entry_cond": {"op": "and", "children": [
                        brk_dn(w_idx),
                        {"op": "lt", "left": {"series": "close"},
                         "right": {"series": f"nw_envelope_mid_{m_idx}"}},
                    ]},
                })
    if "exp002_nw_reversion" in modes:
        # Experiment 002: isolate the NW envelope reversion with a FIXED pip
        # target (target/stop/pip come from the family config → simulation).
        # Band multiplier = the FIRST configured multiplier (baseline 2.0).
        m = mults[0]
        m_idx = 1
        usage.setdefault(f"nw_envelope_upper_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        usage.setdefault(f"nw_envelope_lower_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        struct_w = int(config.get("exp002_structure_window", 5))
        if struct_w < 2:
            raise ValueError(f"exp002_structure_window must be >= 2, got {struct_w}")
        usage[f"window_low"] = {"window": struct_w}
        usage[f"window_high"] = {"window": struct_w}

        confirmations = list(config.get("exp002_confirmations") or
                             ["immediate", "close_back_inside", "structure_shift"])
        KNOWN_CONF = ("immediate", "close_back_inside", "structure_shift")
        unknown_c = [c for c in confirmations if c not in KNOWN_CONF]
        if unknown_c:
            raise ValueError(f"unknown exp002 confirmation(s) {unknown_c} — allowed: {list(KNOWN_CONF)}")

        def _conf_cond(conf: str, direction: str) -> dict:
            return _nw_confirmation_cond(conf, direction, m_idx)

        conf_labels = {"immediate": "A immediate (close beyond band)",
                       "close_back_inside": "B close back inside",
                       "structure_shift": f"C structure shift ({struct_w}-bar)"}
        for direction in ("short", "long"):
            for conf in confirmations:
                rows.append({
                    "key": f"exp002_{direction}@{conf}",
                    "label": f"Exp002 NW reversion {direction.upper()} — {conf_labels[conf]}, "
                             f"bands ×{m:g}, fixed {config.get('profit_target_pips')} pip target",
                    "variant": "exp002_nw_reversion", "multiplier": m,
                    "confirmation": conf, "direction": direction,
                    "entry_cond": _conf_cond(conf, direction),
                })

    # Direction consistency guard (Exp004 audit): the exp003/exp004 modes are
    # SHORT-ONLY and every row carries an explicit direction, but the shared
    # family default says "long" — a contradiction that audit must not leave
    # in the config. Force the effective family default to match execution.
    if "exp003_short_ab" in modes or "exp004_short_b_validation" in modes:
        config = dict(config, direction="short")

    if "exp003_short_ab" in modes:
        # Experiment 003: Short A / Short B optimisation on the extended
        # dataset. SHORT side only. Baselines are the Exp002 A/B definitions;
        # each filter is tested independently, plus the pre-registered
        # "improved" combos declared BEFORE this run (from the Exp002 regime
        # table: New York session strongest, London weakest, extreme
        # volatility unfavourable, over-trading penalised).
        m = mults[0]
        m_idx = 1
        usage.setdefault(f"nw_envelope_upper_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        usage.setdefault(f"nw_envelope_lower_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        struct_w = int(config.get("exp002_structure_window", 5))
        usage.setdefault("window_low", {"window": struct_w})
        usage.setdefault("window_high", {"window": struct_w})
        # causal filter series (UTC session tags match usd_accounting)
        atr_n = int((config.get("stop") or {}).get("atr_n", 60))
        usage["utc_minute_of_day"] = {}
        usage["atr_rank"] = {"n": atr_n,
                             "rank_window": int(config.get("exp003_atr_rank_window", 43200))}
        vol_cap = float(config.get("exp003_atr_rank_max", 0.75))

        def _utc_between(lo: int, hi: int) -> dict:
            return {"op": "and", "children": [
                {"op": "gte", "left": {"series": "utc_minute_of_day"}, "right": {"const": lo}},
                {"op": "lt", "left": {"series": "utc_minute_of_day"}, "right": {"const": hi}},
            ]}

        NY = _utc_between(13 * 60, 21 * 60)
        LONDON = _utc_between(7 * 60, 13 * 60)
        VOL_OK = {"op": "lt", "left": {"series": "atr_rank"}, "right": {"const": vol_cap}}
        improved_over = {
            "max_trades_per_day": 1,
            "session": "new_york_utc_only",
            "atr_rank_max": vol_cap,
        }

        def _filtered(base: dict, *extra: dict) -> dict:
            kids = [base] + [e for e in extra if e is not None]
            return kids[0] if len(kids) == 1 else {"op": "and", "children": kids}

        filters = [
            ("ny", "NY session only (13:00–21:00 UTC)", None, None),
            ("nolondon", "London session excluded", None, None),
            ("volmid", f"ATR rank < {vol_cap:g} (exclude extreme vol)", None, None),
            ("1pd", "max 1 trade/day", {"max_trades_per_day": 1}, None),
            ("stop150", "stop 1.5×ATR", {"stop": {"mode": "atr", "atr_n": atr_n,
                                                  "atr_mult": 1.5, "buffer_atr": 0.25,
                                                  "buffer_mode": "atr"}}, None),
            ("stop300", "stop 3.0×ATR", {"stop": {"mode": "atr", "atr_n": atr_n,
                                                  "atr_mult": 3.0, "buffer_atr": 0.25,
                                                  "buffer_mode": "atr"}}, None),
        ]
        tp = config.get("profit_target_pips")
        for conf, letter in (("immediate", "A"), ("close_back_inside", "B")):
            base = _nw_confirmation_cond(conf, "short", m_idx)
            rows.append({
                "key": f"exp003_short_{letter.lower()}",
                "label": f"Exp003 Short {letter} BASELINE — {conf}, bands ×{m:g}, "
                         f"fixed {tp} pip target",
                "variant": "exp003_short_ab", "multiplier": m,
                "confirmation": conf, "direction": "short",
                "entry_cond": base,
            })
            for fkey, flabel, sim_over, _ in filters:
                extra_cond = None
                if fkey == "ny":
                    extra_cond = NY
                elif fkey == "nolondon":
                    extra_cond = {"op": "not", "child": LONDON}
                elif fkey == "volmid":
                    extra_cond = VOL_OK
                rows.append({
                    "key": f"exp003_short_{letter.lower()}@{fkey}",
                    "label": f"Exp003 Short {letter} @{fkey} — {flabel}",
                    "variant": "exp003_short_ab", "multiplier": m,
                    "confirmation": conf, "direction": "short",
                    "entry_cond": _filtered(base, extra_cond),
                    **({"sim_overrides": sim_over} if sim_over else {}),
                })
            # pre-registered improved combo: NY session + vol cap + 1 trade/day
            rows.append({
                "key": f"exp003_short_{letter.lower()}@improved",
                "label": f"Exp003 Short {letter} IMPROVED (pre-registered: "
                         f"NY-only + ATR rank < {vol_cap:g} + 1 trade/day)",
                "variant": "exp003_short_ab", "multiplier": m,
                "confirmation": conf, "direction": "short",
                "entry_cond": _filtered(base, NY, VOL_OK),
                "sim_overrides": dict(improved_over),
            })

    if "exp004_short_b_validation" in modes:
        # Experiment 004 — VALIDATION, not optimisation. The frozen Exp003
        # Short B IMPROVED config is the control. One separately-registered
        # hypothesis (higher-timeframe direction at entry) is tested as two
        # variants: signed 240-bar efficiency ratio negative vs positive.
        # All operands causal; no parameter changes permitted here.
        m = mults[0]
        m_idx = 1
        usage.setdefault(f"nw_envelope_upper_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        usage.setdefault(f"nw_envelope_lower_{m_idx}",
                         {"lookback": nw_lookback, "relative_weight": nw_alpha, "mult": m})
        struct_w = int(config.get("exp002_structure_window", 5))
        usage.setdefault("window_low", {"window": struct_w})
        usage.setdefault("window_high", {"window": struct_w})
        atr_n = int((config.get("stop") or {}).get("atr_n", 60))
        usage["utc_minute_of_day"] = {}
        usage["atr_rank"] = {"n": atr_n,
                             "rank_window": int(config.get("exp003_atr_rank_window", 43200))}
        vol_cap = float(config.get("exp003_atr_rank_max", 0.75))
        er_window = int(config.get("exp004_er_window", 240))
        usage["efficiency_ratio"] = {"window": er_window}

        def _utc_between(lo: int, hi: int) -> dict:
            return {"op": "and", "children": [
                {"op": "gte", "left": {"series": "utc_minute_of_day"}, "right": {"const": lo}},
                {"op": "lt", "left": {"series": "utc_minute_of_day"}, "right": {"const": hi}},
            ]}

        NY = _utc_between(13 * 60, 21 * 60)
        VOL_OK = {"op": "lt", "left": {"series": "atr_rank"}, "right": {"const": vol_cap}}
        improved_over = {"max_trades_per_day": 1}

        def _filtered(base: dict, *extra: dict) -> dict:
            kids = [base] + [e for e in extra if e is not None]
            return kids[0] if len(kids) == 1 else {"op": "and", "children": kids}

        base_b = _nw_confirmation_cond("close_back_inside", "short", m_idx)
        frozen = _filtered(base_b, NY, VOL_OK)
        tp = config.get("profit_target_pips")
        rows.append({
            "key": "exp004_b_control",
            "label": f"Exp004 CONTROL — frozen Exp003 Short B improved, bands ×{m:g}, "
                     f"fixed {tp} pip target (FROZEN parameters)",
            "variant": "exp004_short_b_validation", "multiplier": m,
            "confirmation": "close_back_inside", "direction": "short",
            "entry_cond": frozen,
            "sim_overrides": dict(improved_over),
        })
        for er_key, er_label, er_op in (("er_neg", "signed ER < 0 (down-drift)", "lt"),
                                        ("er_pos", "signed ER > 0 (up-drift)", "gt")):
            rows.append({
                "key": f"exp004_b@{er_key}",
                "label": f"Exp004 H1 Short B @improved + {er_label} "
                         f"(ER({er_window}) at entry, causal)",
                "variant": "exp004_short_b_validation", "multiplier": m,
                "confirmation": "close_back_inside", "direction": "short",
                "entry_cond": {"op": "and", "children": [frozen, {
                    "op": er_op, "left": {"series": "efficiency_ratio"},
                    "right": {"const": 0.0}}]},
                "sim_overrides": dict(improved_over),
            })
    return rows, usage


def effective_variants(config: dict, timeframe_sec: int) -> dict:
    """Build variant rows and attach per-row simulation overrides."""
    fam = config.get("family")
    if fam == "drive_reversal":
        rows, usage = drive_reversal_variants(config, timeframe_sec)
        return {"rows": rows, "usage": usage}
    elif fam == "luxalgo_breaks":
        rows, usage = luxalgo_variants(config, timeframe_sec)
        return {"rows": rows, "usage": usage}
    elif fam == "mean_reversion":
        return MR.build_mean_reversion_variants(config, timeframe_sec)
    elif fam == "supply_demand":
        return SDF.build_variants(config, timeframe_sec)
    usage = dict(config.get("usage") or {})
    row = {
        "key": "single", "label": "entry condition as configured",
        "variant": "single", "multiplier": None,
        "entry_cond": config.get("entry_cond"),
    }
    return {"rows": [row], "usage": usage}


# ── registry ──────────────────────────────────────────────────────────────────

LAB_FAMILIES: dict[str, dict] = {
    "gold_liquidity_trading_v3": {
        "key": "gold_liquidity_trading_v3", "engine": "lab",
        "label": "XAUUSD Liquidity Breakouts v3 — M15 fixed-risk, recovery and trend",
        "description":
            "Pre-registered gross-only M15 XAUUSD breakout strategy study with causal liquidity levels, "
            "trend and confirmation flags, fixed 500-pip risk, recovery chains, USD risk scaling, and separately opt-in 500/100-pip pyramiding.",
        "params_schema": GOLD_LIQUIDITY_TRADING_V3_SCHEMA,
        "default_config": GOLD_LIQUIDITY_TRADING_V3_DEFAULT,
        "requires_volume": True, "timeframe_class": "intraday",
        "max_timeframe_sec": 60,
    },
    "gold_liquidity_comparison": {
        "key": "gold_liquidity_comparison", "engine": "lab",
        "label": "Gold Liquidity Levels vs Ordinary Breakouts",
        "description":
            "Compare prior day/week/month, confirmed M15 swings, and equal highs/lows "
            "against a confluence-filtered hourly breakout control. Causal XAUUSD M1 event "
            "study with block-bootstrap uncertainty; research only.",
        "params_schema": GOLD_LIQUIDITY_COMPARISON_SCHEMA,
        "default_config": GOLD_LIQUIDITY_COMPARISON_DEFAULT,
        "requires_volume": False, "timeframe_class": "intraday",
        "max_timeframe_sec": 60,
    },
    "gold_breakout_reversal": {
        "key": "gold_breakout_reversal", "engine": "lab",
        "label": "Gold Breakout / 1,000-Pip Reversal Event Study",
        "description":
            "Descriptive XAUUSD event study: test breaks of prior session/day/week/month "
            "highs and lows up to a configured extension, then measure reversals from "
            "the breakout extreme on completed MT5 M1 bars. Research only; no orders.",
        "params_schema": GOLD_BREAKOUT_REVERSAL_SCHEMA,
        "default_config": GOLD_BREAKOUT_REVERSAL_DEFAULT,
        "requires_volume": False, "timeframe_class": "intraday",
        "max_timeframe_sec": 60,
    },
    "level_limit_gold": {
        "key": "level_limit_gold", "engine": "lab",
        "label": "Gold Level Limit (MT5 paper model)",
        "description": "Causal XAUUSD prior-period and prior-session level-limit mean reversion. Uses connected MT5 completed M1 history and is research-only: no order placement.",
        "params_schema": LEVEL_LIMIT_GOLD_SCHEMA, "default_config": LEVEL_LIMIT_GOLD_DEFAULT,
        "requires_volume": True, "timeframe_class": "intraday", "max_timeframe_sec": 60,
    },
    "drive_reversal": {
        "key": "drive_reversal", "engine": "lab",
        "label": "Drive-Magnitude Reversal (generalized downward-drive study)",
        "description":
            "Fade unusually large drives (|return| ≥ k × trailing historical "
            "baseline) once price confirms a reversal by closing back inside "
            "the drive's range. Supports VWAP-reclaim, prior-session-low-sweep "
            "and volatility-exhaustion filter cohorts. First demonstrated as "
            "the GER40 downward-drive reversal study — works on any intraday dataset.",
        "direction": "long|short",
        "params_schema": DRIVE_REVERSAL_SCHEMA,
        "default_config": DRIVE_REVERSAL_DEFAULT,
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 900,
    },
    "custom_condition": {
        "key": "custom_condition", "engine": "lab",
        "label": "Custom condition-driven events (VWAP / mean-reversion / breakout)",
        "description":
            "Fully general event study: pick indicators and an entry condition "
            "tree from the library, choose stop/exits/costs — e.g. VWAP reclaim, "
            "Bollinger mean reversion or an opening-range breakout approximation.",
        "direction": "long|short",
        "params_schema": CUSTOM_SCHEMA,
        "default_config": CUSTOM_DEFAULT,
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 3600,
    },
    "luxalgo_breaks": {
        "key": "luxalgo_breaks", "engine": "lab",
        "label": "LuxAlgo Lab — Trendline Breaks × Nadaraya-Watson Envelope",
        "description":
            "Causal reimplementations of two popular LuxAlgo visuals — Trendline "
            "with Breaks (confirmed two-pivot projected trendlines with close-"
            "cross break events) and the Nadaraya-Watson Envelope (rational-"
            "quadratic kernel regression with kernel-weighted MAE bands, non-"
            "repainting) — evaluated as three entry modes: trendline break, "
            "envelope reversion, and their confluence. Works on any intraday "
            "OHLC dataset. Research only.",
        "direction": "long|short",
        "params_schema": LUXALGO_SCHEMA,
        "default_config": LUXALGO_DEFAULT,
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 3600,
    },
    "mean_reversion": {
        "key": "mean_reversion", "engine": "lab",
        "label": "Mean Reversion",
        "description":
            "Mean reversion strategies: Bollinger Band, VWAP, Z-Score, and RSI "
            "reversion approaches with configurable entry/exit rules, trend filters, "
            "volatility filters, and risk management. Works on any intraday OHLC(V) dataset.",
        "direction": "long|short|both",
        "params_schema": None,
        "default_config": None,
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 3600,
        "template_based": True,
    },
    "supply_demand": {
        "key": "supply_demand", "engine": "lab",
        "label": "Supply & Demand",
        "description":
            "Reproducible supply/demand zone research: causal base→departure zone "
            "detection on a higher timeframe (availability only after the departure "
            "completes), four independent entry models — first-touch, rejection "
            "candle, structure confirmation (confirmed-fractal BoS/ChoCH), liquidity "
            "sweep + reclaim — multi-timeframe alignment, filters as separate "
            "dimensions, and the 9 prespecified controlled comparisons against a "
            "frozen baseline. ATR-normalised thresholds keep parameters meaning-"
            "preserving across forex / metals / indices. Research only.",
        "direction": "demand|supply",
        "params_schema": SUPPLY_DEMAND_SCHEMA,
        "default_config": SDF.SD_DEFAULT,
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 3600,
    },
    "portfolio_multi": {
        "key": "portfolio_multi", "engine": "lab",
        "label": "Multi-Strategy Portfolio",
        "description":
            "Combined portfolio research: pick two or more lab strategies "
            "(drive-reversal, custom-condition, mean-reversion templates, plus "
            "the gold Level Limit and Liquidity Breakouts v3 engines on the "
            "connected MT5 XAUUSD M1 cache); their trades are merged and "
            "executed together on one dataset with shared risk-per-trade, max "
            "concurrent positions and total exposure caps. Every executed trade keeps "
            "its originating strategy for attribution. Research only.",
        "direction": "long|short|both",
        "params_schema": [
            {"key": "risk_per_trade_pct", "label": "Risk per trade (% equity, R units)",
             "type": "float", "min": 0.01, "max": 100.0, "step": 0.1,
             "help": "Position sizing weight per executed trade, in % of equity."},
            {"key": "max_concurrent_positions", "label": "Max concurrent positions",
             "type": "int", "min": 1, "max": 50,
             "help": "Portfolio-wide cap on simultaneously open positions."},
            {"key": "max_total_risk_pct", "label": "Max total risk (% equity)",
             "type": "float", "min": 0.01, "max": 500.0, "step": 0.1,
             "help": "Cap on the sum of open-position risk weights."},
            {"key": "cost_R_per_trade", "label": "Cost per trade (R)",
             "type": "float", "min": 0.0, "max": 10.0, "step": 0.01,
             "help": "Flat per-trade cost subtracted from each trade's gross R."},
            {"key": "date_start", "label": "Date start (optional, YYYY-MM-DD)",
             "type": "string",
             "help": "Only execute signals entering on/after this date."},
            {"key": "date_end", "label": "Date end (optional, YYYY-MM-DD)",
             "type": "string",
             "help": "Only execute signals entering on/before this date."},
            {"key": "portfolio_note", "type": "stop",
             "help": "Select the member strategies with the 'Portfolio members' selector above. At least two required."},
        ],
        "default_config": {
            "family": "portfolio_multi",
            "members": [],
            "risk_per_trade_pct": 1.0,
            "max_concurrent_positions": 3,
            "max_total_risk_pct": 5.0,
            "cost_R_per_trade": 0.0,
        },
        "requires_volume": False,
        "timeframe_class": "intraday",
        "max_timeframe_sec": 3600,
    },
    # ── legacy, script-backed families: historical research artifacts ──
    "orb": {"key": "orb", "engine": "legacy_script",
            "label": "Opening-Range Breakout (S1–S5) — legacy study artifact",
            "description": "The five predeclared ORB experiments (frozen design, "
                           "own pipeline in backend/tests/ger40_orb_research.py). Kept verbatim; not reimplemented on the lab engine."},
    "tsm": {"key": "tsm", "engine": "legacy_script",
            "label": "Time-Series Momentum (Chan ch.6) — legacy study artifact",
            "description": "Frozen TSM study (backend/tests/ger40_time_series_momentum.py); "
                           "pinned to the Dukascopy DEUIDXEUR bid export."},
    "intraday_momentum": {"key": "intraday_momentum", "engine": "legacy_script",
                          "label": "Intraday / News-Driven Momentum — legacy study artifact",
                          "description": "Frozen intraday momentum study "
                                         "(backend/tests/ger40_intraday_momentum.py); pinned to Dukascopy DEUIDXEUR bid."},
}


def family_list() -> list[dict]:
    return [{"key": f["key"], "engine": f["engine"], "label": f["label"],
             "description": f.get("description", "")}
            for f in LAB_FAMILIES.values()]


def get_family(key: str) -> dict:
    f = LAB_FAMILIES.get(key)
    if not f:
        raise ValueError(f"unknown strategy family '{key}' — registered: {sorted(LAB_FAMILIES)}")
    return f


def family_schema(key: str, template: str = None) -> dict:
    f = get_family(key)
    schema_dict = {"key": f["key"], "engine": f["engine"], "label": f["label"],
            "description": f.get("description", ""),
            "params_schema": f.get("params_schema", []),
            "default_config": f.get("default_config"),
            "requires_volume": f.get("requires_volume", False),
            "timeframe_class": f.get("timeframe_class"),
            "max_timeframe_sec": f.get("max_timeframe_sec"),
            "legacy_note": "Runs through the frozen legacy pipeline via the predeclared UI" if f["engine"] == "legacy_script" else None}
    
    # Handle mean_reversion dynamically based on template
    if key == "mean_reversion":
        template_key = template or "bollinger_band"  # Default to bollinger_band
        try:
            template_info = MR.get_mean_reversion_template(template_key)
            schema_dict["params_schema"] = template_info.get("params_schema", [])
            schema_dict["default_config"] = template_info.get("default_config")
            schema_dict["requires_volume"] = template_info.get("requires_volume", False)
            schema_dict["templates"] = list(MR.MEAN_REVERSION_TEMPLATES.keys())
            schema_dict["template_based"] = True
            schema_dict["current_template"] = template_key
        except ValueError:
            # Use first template as default
            first_template = list(MR.MEAN_REVERSION_TEMPLATES.keys())[0]
            template_info = MR.get_mean_reversion_template(first_template)
            schema_dict["params_schema"] = template_info.get("params_schema", [])
            schema_dict["default_config"] = template_info.get("default_config")
            schema_dict["requires_volume"] = template_info.get("requires_volume", False)
            schema_dict["templates"] = list(MR.MEAN_REVERSION_TEMPLATES.keys())
            schema_dict["template_based"] = True
            schema_dict["current_template"] = first_template
    
    return schema_dict


# ── verdict ───────────────────────────────────────────────────────────────────

def compute_verdict(variant_rows: list[dict], n_hypotheses: int) -> dict:
    """Framework-level verdict for a multi-variant run: driven by the OOS
    expectancy at the headline configuration with Bonferroni correction
    across the prespecified grid. OOS results are ALWAYS labelled
    exploratory for research runs (inspect-once discipline is enforced by
    the run metadata, not recreated here)."""
    best = None
    best_exp = None
    for row in variant_rows:
        oos = (row.get("cohort_summary") or {}).get("cohorts", {}).get("snapshot", {}).get("oos", {})
        if not oos or oos.get("n", 0) == 0:
            continue
        exp = oos.get("expectancy_R")
        # FIX (audit): compare on the row's actual OOS expectancy. The old
        # code compared against best.get("oos") — a key that never exists on
        # variant rows — so the comparison always read 0 and the "best"
        # variant silently became the LAST positive row, not the MAXIMUM
        # (this is the +0.254R vs +0.509R reconciliation from Experiment 001).
        if best is None or (exp or 0) > (best_exp or 0):
            best = row
            best_exp = exp
    if best is None:
        return {"outcome": "insufficient_evidence",
                "rationale": "No variant produced even one OOS event — the sample cannot support a claim."}
    oos = (best.get("cohort_summary") or {}).get("cohorts", {}).get("snapshot", {}).get("oos", {})
    n = oos.get("n", 0)
    exp = oos.get("expectancy_R")
    p_raw = oos.get("p_value")
    alpha = S.bonferroni_alpha(n_hypotheses)
    p_corr = (p_raw * n_hypotheses) if p_raw is not None else None
    if n < 10 or exp is None:
        return {"outcome": "insufficient_evidence",
                "rationale": f"Only n={n} OOS events at the headline variant — below any usable sample.", "best": best["key"]}
    if exp > 0 and p_raw is not None and p_raw < alpha:
        return {"outcome": "promising",
                "rationale": f"OOS expectancy {exp:+.3f} R (n={n}), raw p={p_raw:.4f}, "
                             f"Bonferroni-corrected p={p_corr:.4f} < 0.05 across {n_hypotheses} hypotheses.",
                "best": best["key"]}
    if exp > 0 and p_raw is not None and p_raw < 0.10:
        return {"outcome": "interesting_statistical_signal",
                "rationale": f"Positive OOS expectancy {exp:+.3f} R (n={n}) but the effect does not "
                             f"survive Bonferroni correction across {n_hypotheses} hypotheses (raw p={p_raw:.4f}).",
                "best": best["key"]}
    return {"outcome": "no_meaningful_evidence",
            "rationale": f"OOS expectancy {exp:+.3f} R (n={n}) shows no evidence of an exploitable edge "
                         f"after {n_hypotheses}-hypothesis correction.",
            "best": best["key"]}
