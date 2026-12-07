# XAUUSD Liquidity-Level Breakout Strategy Study v3

> **Historical simulation only. USD cost scenarios model recorded spread and assumed slippage; commission and swap are unavailable and excluded.**

## Statistical terms (plain-language definitions)

- **R** is one unit of risk, fixed here at the $50 value of the 500-pip stop.
- **Expectancy** is the average total R earned or lost per filled trade chain; per-event expectancy separately counts an unfilled opportunity as zero.
- **Median** is the middle chain result after sorting the observed chain outcomes.
- **Win rate** is the share of filled chains whose total R is above zero; it does not measure net profitability.
- **Profit factor** is total positive chain R divided by the absolute total negative chain R.
- **Confidence interval (CI)** is a range of estimates reflecting sampling uncertainty, not a guarantee that future results lie inside it.
- **Weekly block-bootstrap CI** estimates expectancy uncertainty by resampling consecutive four-calendar-week blocks to preserve some time clustering.
- **p-value** measures how unusual an observed comparison would be under a no-difference assumption; it does not measure economic importance.
- **Holm-adjusted p-value** is a step-down multiple-testing correction across all level-versus-control expectancy comparisons.
- **Maximum drawdown** is the largest peak-to-trough decline in cumulative chain R, ordered by when each chain's final leg exits; open positions are not marked to market.
- **95th/99th percentile chain loss** is the loss threshold at or below which 95%/99% of observed chain-loss magnitudes fall.
- **Maximum adverse excursion (MAE)** is the largest temporary move against a trade, expressed in R.
- **Out-of-sample (OOS)** means a later chronological segment held out from development; it is not a new independent market sample.
- **Walk-forward** means evaluating later calendar quarters using only prior-quarter information for time-varying ATR cut points.

## Plain-English summary

- Verdict: **inconclusive** — The development-selected setup is positive in the chronological holdout, but one year of bid-only bars with costs ignored cannot establish tradability.
- 1,394 qualifying level breaks were reduced to 902 deduplicated M15 signal bars.
- 136 signal bars were retained but suppressed by the 60-minute same-direction cooldown.
- Best development-selected setup: `switch_5|tp1500|pyramid0|recoverynone|rt0|depth0`; development expectancy 0.164 R.
- Development-selected setup evaluated on the chronological holdout: `switch_5|tp1500|pyramid0|recoverynone|rt0|depth0`; holdout expectancy 0.089 R, positive in 2 OOS quarter(s).
- Calendar-quarter walk-forward covers 5 observed quarters; every quarter's ATR terciles use prior-quarter data only.
- Worst chain observed across scenarios: -1.374 R; recovery and pyramid variants can materially increase tail exposure.
- Core R statistics use gross bid-bar outcomes. Modeled USD results deduct only the specified spread/slippage assumptions and are not complete net results or verified live performance.

## Preregistration (locked before simulation)

- Locked at: 2026-12-06T18:16:29.725836+00:00; pip = $0.10; 500-pip stop = $50.00.
- Every qualifying M15 breakout is tagged; no event is pre-filtered by trend or confirmation flag.
- One event per breakout bar; month > week > day > equal highs/lows > confirmed swing > M15 control. Direction conflict uses the priority level's direction.
- Modes: always-reversal, always-continuation, 3/5-bar reversal/continuation switch, H1-trend breakout-close and H1-trend broken-level pullback.
- Targets 500/1,000/1,500 pips; primary stop 500 pips; 96-M15-bar maximum hold; continuation and pullback orders expire after 4 bars.
- Recovery A/B, 1R/2R recovery targets, depth 0/1/2/3. Recovery triggers only from the primary stop-out.
- Pyramiding on/off: first equal-size add at +500 pips, then every +100 pips while the primary is open.
- The top development-expectancy setup is evaluated once on the final 30%; scenarios are not ranked or selected using holdout outcomes. No additional exploratory variants were run.

## Dataset and method

- 400,000 M1 bid bars, 80,065 M5 bars, 26,584 M15 bars; 413.9 calendar days from 2025-10-17T00:08:00+00:00 to 2026-12-04T21:43:00+00:00.
- M5 and M15 candles aggregate available M1 bars; only bars with at least 4/5 M1 rows (M5) or 12/15 (M15) and a completed end time are retained.
- Previous day/week/month highs/lows, 5/5 confirmed M15 swings, equal 5-pip swing clusters and previous completed M15 high/low controls are causal; each level contributes only its first qualifying breakout.
- H1 trend uses completed H1 close vs EMA(20) with a 0.1% dead-band. M15 trend uses the sign of the completed 50-EMA slope. H1/M15 disagreement or flat states are mixed.
- Trend pullback orders use the broken level and expire after 4 M15 bars. Reversal entries use the first confirming M15 close inside the level; continuation stop entries track the post-breakout extreme and expire after 4 bars.
- Pyramiding add-ons are independent equal-size legs, each with a 500-pip stop, the scenario target and a 24-hour maximum hold; add-ons do not start recovery orders.

## Expectancy by level type, mode and recovery

The complete machine-readable table covers all targets, modes, recovery depths/variants and pyramiding settings. The following table shows all modes at the 2R target with pyramiding off, comparing no recovery with A/B recovery at depths 1–3 using the main 1R recovery target:

| Level type | Mode | Recovery | Chains | Expectancy R | 95% weekly-block CI | Worst chain R |
|---|---|---:|---:|---:|---:|---:|
| Previous month high/low | always_reversal | none d0 | 0 | — | — | — |
| Previous week high/low | always_reversal | none d0 | 0 | — | — | — |
| Previous day high/low | always_reversal | none d0 | 0 | — | — | — |
| Asia session high/low | always_reversal | none d0 | 373 | -0.011 | [-0.097, 0.073] | -1.374 |
| London session high/low | always_reversal | none d0 | 307 | -0.039 | [-0.165, 0.098] | -1.194 |
| New York session high/low | always_reversal | none d0 | 86 | -0.102 | [-0.286, 0.087] | -1.000 |
| Equal highs/lows | always_reversal | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | always_reversal | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | always_reversal | none d0 | 0 | — | — | — |
| Previous month high/low | always_continuation | none d0 | 0 | — | — | — |
| Previous week high/low | always_continuation | none d0 | 0 | — | — | — |
| Previous day high/low | always_continuation | none d0 | 0 | — | — | — |
| Asia session high/low | always_continuation | none d0 | 373 | 0.056 | [-0.059, 0.171] | -1.000 |
| London session high/low | always_continuation | none d0 | 307 | 0.130 | [-0.036, 0.288] | -1.224 |
| New York session high/low | always_continuation | none d0 | 86 | 0.152 | [-0.082, 0.397] | -1.005 |
| Equal highs/lows | always_continuation | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | always_continuation | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | always_continuation | none d0 | 0 | — | — | — |
| Previous month high/low | switch_3 | none d0 | 0 | — | — | — |
| Previous week high/low | switch_3 | none d0 | 0 | — | — | — |
| Previous day high/low | switch_3 | none d0 | 0 | — | — | — |
| Asia session high/low | switch_3 | none d0 | 368 | 0.135 | [0.030, 0.245] | -1.280 |
| London session high/low | switch_3 | none d0 | 303 | 0.089 | [0.006, 0.190] | -1.199 |
| New York session high/low | switch_3 | none d0 | 86 | 0.149 | [-0.047, 0.347] | -1.000 |
| Equal highs/lows | switch_3 | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | switch_3 | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | switch_3 | none d0 | 0 | — | — | — |
| Previous month high/low | switch_5 | none d0 | 0 | — | — | — |
| Previous week high/low | switch_5 | none d0 | 0 | — | — | — |
| Previous day high/low | switch_5 | none d0 | 0 | — | — | — |
| Asia session high/low | switch_5 | none d0 | 369 | 0.165 | [0.050, 0.286] | -1.280 |
| London session high/low | switch_5 | none d0 | 304 | 0.096 | [0.016, 0.193] | -1.199 |
| New York session high/low | switch_5 | none d0 | 86 | 0.097 | [-0.114, 0.287] | -1.000 |
| Equal highs/lows | switch_5 | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | switch_5 | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | switch_5 | none d0 | 0 | — | — | — |
| Previous month high/low | trend_breakout | none d0 | 0 | — | — | — |
| Previous week high/low | trend_breakout | none d0 | 0 | — | — | — |
| Previous day high/low | trend_breakout | none d0 | 0 | — | — | — |
| Asia session high/low | trend_breakout | none d0 | 294 | 0.089 | [-0.043, 0.213] | -1.000 |
| London session high/low | trend_breakout | none d0 | 267 | 0.154 | [-0.036, 0.357] | -1.224 |
| New York session high/low | trend_breakout | none d0 | 77 | 0.177 | [-0.043, 0.411] | -1.005 |
| Equal highs/lows | trend_breakout | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | trend_breakout | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | trend_breakout | none d0 | 0 | — | — | — |
| Previous month high/low | trend_pullback | none d0 | 0 | — | — | — |
| Previous week high/low | trend_pullback | none d0 | 0 | — | — | — |
| Previous day high/low | trend_pullback | none d0 | 0 | — | — | — |
| Asia session high/low | trend_pullback | none d0 | 257 | 0.058 | [-0.074, 0.196] | -1.000 |
| London session high/low | trend_pullback | none d0 | 232 | 0.156 | [-0.025, 0.341] | -1.223 |
| New York session high/low | trend_pullback | none d0 | 73 | 0.150 | [-0.071, 0.387] | -1.000 |
| Equal highs/lows | trend_pullback | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | trend_pullback | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | trend_pullback | none d0 | 0 | — | — | — |

Expectancy differences against M15 control, weekly-block confidence intervals and Holm-adjusted p-values are in `expectancy_comparisons_vs_control` in results.json. Full comparisons include all tested target and pyramid settings.

## Flag analysis and quarter stability

The reference below is switch-3, 2R target, no recovery and no pyramiding. The structured `by_flag` table contains every flag across every mode/target/recovery/pyramid scenario.

| Flag/value | Filled chains | Expectancy R | 95% weekly-block CI | Profitable quarters |
|---|---:|---:|---:|---:|
| sweep_close_back_inside_3=false | 239 | 0.328 | [0.192, 0.472] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_3=true | 518 | 0.022 | [-0.078, 0.119] | 2026-Q1, 2026-Q2, 2026-Q3 |
| sweep_close_back_inside_5=false | 198 | 0.443 | [0.304, 0.612] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_5=true | 559 | 0.003 | [-0.084, 0.090] | 2026-Q2, 2026-Q3 |
| structure_shift=false | 269 | 0.084 | [0.002, 0.172] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| structure_shift=true | 488 | 0.137 | [0.058, 0.232] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| wick_ratio_bin=high | 94 | 0.149 | [-0.105, 0.404] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| wick_ratio_bin=low | 415 | 0.127 | [0.019, 0.249] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| wick_ratio_bin=mid | 248 | 0.093 | [0.009, 0.185] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| displacement_bin=0-100 | 619 | 0.137 | [0.066, 0.215] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| displacement_bin=100-250 | 114 | 0.059 | [-0.122, 0.231] | 2026-Q1, 2026-Q2, 2026-Q4 |
| displacement_bin=250-500 | 24 | -0.070 | [-0.618, 0.334] | 2026-Q1, 2026-Q2 |
| atr_regime=high | 204 | 0.138 | [-0.046, 0.320] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=low | 222 | 0.128 | [0.058, 0.206] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=mid | 220 | 0.119 | [-0.025, 0.279] | 2026-Q1, 2026-Q2, 2026-Q3 |
| atr_regime=unavailable_first_quarter | 111 | 0.061 | [-0.036, 0.164] | 2025-Q4 |
| trend_alignment=counter_trend | 7 | 0.149 | [-0.745, 1.017] | 2026-Q1, 2026-Q4 |
| trend_alignment=mixed | 122 | 0.047 | [-0.155, 0.204] | 2026-Q2, 2026-Q3 |
| trend_alignment=with_trend | 628 | 0.132 | [0.061, 0.215] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| breakout_direction=down | 373 | 0.102 | [0.000, 0.236] | 2026-Q1, 2026-Q2, 2026-Q3 |
| breakout_direction=up | 384 | 0.135 | [0.057, 0.220] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=asia | 77 | 0.234 | [-0.006, 0.474] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=asia+london+new_york | 35 | 0.201 | [-0.185, 0.607] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| session=asia+new_york | 166 | 0.055 | [-0.140, 0.245] | 2026-Q1 |
| session=london | 76 | -0.124 | [-0.316, 0.130] | 2026-Q1, 2026-Q4 |
| session=london+new_york | 104 | 0.110 | [-0.096, 0.297] | 2025-Q4, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=off_session | 299 | 0.179 | [0.067, 0.315] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| relative_tick_volume_bin=high | 417 | 0.150 | [0.069, 0.238] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=low | 103 | 0.132 | [-0.055, 0.352] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| relative_tick_volume_bin=normal | 237 | 0.056 | [-0.056, 0.186] | 2026-Q1, 2026-Q2, 2026-Q4 |

Flag setups profitable in only one or two quarters with at least 20 chains (quarterly chain expectancy shown):

| Flag/value | Filled chains | Expectancy R | Profitable quarters | Quarter-by-quarter expectancy (R; chains) |
|---|---:|---:|---|---|
| sweep_close_back_inside_5=true | 559 | 0.003 | 2026-Q2, 2026-Q3 | 2025-Q4: -0.070 (81); 2026-Q1: -0.012 (103); 2026-Q2: 0.034 (134); 2026-Q3: 0.107 (133); 2026-Q4: -0.093 (108) |
| displacement_bin=250-500 | 24 | -0.070 | 2026-Q1, 2026-Q2 | 2025-Q4: -1.000 (1); 2026-Q1: 0.020 (16); 2026-Q2: 0.500 (2); 2026-Q3: 0.000 (3); 2026-Q4: -1.000 (2) |
| atr_regime=unavailable_first_quarter | 111 | 0.061 | 2025-Q4 | 2025-Q4: 0.061 (111) |
| trend_alignment=mixed | 122 | 0.047 | 2026-Q2, 2026-Q3 | 2025-Q4: -0.195 (13); 2026-Q1: -0.091 (25); 2026-Q2: 0.299 (32); 2026-Q3: 0.084 (27); 2026-Q4: -0.052 (25) |
| session=asia+new_york | 166 | 0.055 | 2026-Q1 | 2025-Q4: -0.186 (27); 2026-Q1: 0.520 (42); 2026-Q2: -0.036 (29); 2026-Q3: -0.011 (39); 2026-Q4: -0.218 (29) |
| session=london | 76 | -0.124 | 2026-Q1, 2026-Q4 | 2025-Q4: -0.192 (7); 2026-Q1: 0.200 (10); 2026-Q2: -0.337 (24); 2026-Q3: -0.169 (22); 2026-Q4: 0.131 (13) |

## Risk by recovery depth

| Scenario | Chains | Expectancy R | Worst chain R | 95th pct loss R | 99th pct loss R | Max DD R | Max concurrent recovery orders |
|---|---:|---:|---:|---:|---:|---:|---:|
| switch_3 / TP 1000 / none d0 / RT — | 757 | 0.118 | -1.280 | 1.000 | 1.000 | 9.940 | 0 |

## Pyramiding on/off comparison

Every add is an equal-size independent 1R leg, first triggered at +500 pips and then every +100 pips while the primary remains open. This comparison shows the no-recovery 2R scenario by mode; the complete paired grid is in `comparative_tables.pyramiding_comparison`.

| Mode | Chains off/on | Expectancy off/on (R) | Change (R) | Worst chain loss off/on (R) | Max drawdown off/on (R) |
|---|---:|---:|---:|---:|---:|

## Walk-forward and chronological 70/30 validation

The quarterly tables in `by_level_type` and `by_flag` report each calendar quarter separately. ATR tercile boundaries are fitted only on bars from earlier quarters; all stop, target, recovery, cooldown and entry thresholds remain fixed. The 70/30 split is chronological and removes events within 48 hours of its boundary.

| Quarter | Event count |
|---|---:|
| 2025-Q4 | 0 |
| 2026-Q1 | 0 |
| 2026-Q2 | 0 |
| 2026-Q3 | 0 |
| 2026-Q4 | 0 |

## Equity curves

Persisted curve points for the best three development-selected configurations and both always-reversal/always-continuation baselines are in `charts.json` under `equity_curves`; the Experiments Lab renders those points directly.

## Dollar performance — trend pullback, 1,000-pip target, no pyramiding/recovery

Dollar values are historical simulations, not live results. Risk is fixed per filled leg; modeled cost scenarios subtract recorded spread and assumed slippage. Commission and swap are excluded and broker margin is unverified.

| Level category | Risk/leg | Chains | Gross P&L | Median-spread modeled P&L | P90-spread modeled P&L | Median-case max DD |
|---|---:|---:|---:|---:|---:|---:|
| Previous month high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous month high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous month high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous month high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous week high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous week high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous week high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous week high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous day high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous day high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous day high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous day high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Asia session high/low | $10 | 257 | $149.28 | $131.29 | $121.01 | $116.93 |
| Asia session high/low | $25 | 257 | $373.21 | $328.24 | $302.53 | $292.33 |
| Asia session high/low | $50 | 257 | $746.42 | $656.47 | $605.07 | $584.67 |
| Asia session high/low | $100 | 257 | $1492.84 | $1312.94 | $1210.14 | $1169.34 |
| London session high/low | $10 | 232 | $362.04 | $345.80 | $336.52 | $140.59 |
| London session high/low | $25 | 232 | $905.10 | $864.50 | $841.30 | $351.47 |
| London session high/low | $50 | 232 | $1810.19 | $1728.99 | $1682.59 | $702.94 |
| London session high/low | $100 | 232 | $3620.38 | $3457.98 | $3365.18 | $1405.88 |
| New York session high/low | $10 | 73 | $109.78 | $104.67 | $101.75 | $71.05 |
| New York session high/low | $25 | 73 | $274.45 | $261.68 | $254.38 | $177.62 |
| New York session high/low | $50 | 73 | $548.91 | $523.36 | $508.76 | $355.23 |
| New York session high/low | $100 | 73 | $1097.82 | $1046.72 | $1017.52 | $710.46 |
| Equal highs/lows | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Equal highs/lows | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Equal highs/lows | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Equal highs/lows | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Confirmed M15 swing high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Confirmed M15 swing high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Confirmed M15 swing high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Confirmed M15 swing high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous completed M15 high/low (control) | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous completed M15 high/low (control) | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous completed M15 high/low (control) | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Previous completed M15 high/low (control) | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Asia + London + New York sessions | $10 | 562 | $621.10 | $581.76 | $559.28 | $215.45 |
| Asia + London + New York sessions | $25 | 562 | $1552.76 | $1454.41 | $1398.21 | $538.62 |
| Asia + London + New York sessions | $50 | 562 | $3105.52 | $2908.82 | $2796.42 | $1077.25 |
| Asia + London + New York sessions | $100 | 562 | $6211.04 | $5817.64 | $5592.84 | $2154.50 |

The gross column is not net profitability. Cost-adjusted columns remain incomplete because broker commission, financing, contract size, and margin terms are not verified. Capital and fixed-fractional projections are stored with each category's dollar performance in `results.json`.

## Recovery and compounding interpretation

- Recovery chains are scored as one outcome: primary, filled pyramid add-ons, and the configured number of filled recovery legs each contribute their own R.
- Unfilled recovery limits expire after 24 hours; their open intervals count toward simultaneous recovery-order exposure.
- Pyramiding adds one equal-size 1R leg at +500 pips and then every +100 pips while the primary trade remains open. Each add-on has an independent 500-pip stop, scenario target and 24-hour maximum hold, and may outlive the primary.
- Each `events.jsonl.gz` record is one filled trade leg with its event flags and `chain_id`; `signals.jsonl.gz` contains every deduplicated breakout event, including cooldown-suppressed signals.

## Limitations

- The primary R backtest is gross. Dollar scenarios model recorded spread and assumed slippage only; unavailable commission and financing are excluded, so modeled net results are not complete net profitability.
- Data is bid-only M1 OHLC, not tick replay; intrabar ordering is unresolved, so stop-first is applied when stop and target both touch in one M1 bar.
- The trade entry at M15 close uses the next available M1 bar; a four-bar stop-entry/pullback expiry is fixed by preregistration.
- For intrabar fills, a stop remains active on the fill bar but a same-bar favorable target is not credited; this avoids assuming target order before an intrabar fill.
- Pyramiding add-ons are equal-size independent 1R legs; each has its own stop, target, and 24-hour hold, and can outlive the primary leg.
- Recovery orders can create severe tail loss and overlapping orders; historical maxima do not bound future exposure.
- Signal groups overlap by their retained level-type flags; primary level tables use the specified priority for mutually exclusive counts.
- Structure-shift is a post-breakout descriptive flag; grouping on it is not proof of a signal available at the original breakout time.
- The final 30% is chronological holdout with a 48-hour purge; walk-forward quarter results still reuse the one historical dataset and are not independent future validation.

## Verdict

**INCONCLUSIVE** — The development-selected setup is positive in the chronological holdout, but one year of bid-only bars with costs ignored cannot establish tradability.
