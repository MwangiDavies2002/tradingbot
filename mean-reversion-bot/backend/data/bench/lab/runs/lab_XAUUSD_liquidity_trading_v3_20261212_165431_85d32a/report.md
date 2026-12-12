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
- 749 qualifying level breaks were reduced to 550 deduplicated M15 signal bars.
- 67 signal bars were retained but suppressed by the 60-minute same-direction cooldown.
- Best development-selected setup: `trend_pullback|tp1500|pyramid0|recoverynone|rt0|depth0`; development expectancy 0.158 R.
- Development-selected setup evaluated on the chronological holdout: `trend_pullback|tp1500|pyramid0|recoverynone|rt0|depth0`; holdout expectancy 0.101 R, positive in 1 OOS quarter(s).
- Calendar-quarter walk-forward covers 5 observed quarters; every quarter's ATR terciles use prior-quarter data only.
- Worst chain observed across scenarios: -1.027 R; recovery and pyramid variants can materially increase tail exposure.
- Core R statistics use gross bid-bar outcomes. Modeled USD results deduct only the specified spread/slippage assumptions and are not complete net results or verified live performance.

## Preregistration (locked before simulation)

- Locked at: 2026-12-12T16:54:31.282275+00:00; pip = $0.10; 500-pip stop = $50.00.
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
| Previous month high/low | always_reversal | none d0 | 14 | -0.462 | [-0.841, 0.060] | -1.000 |
| Previous week high/low | always_reversal | none d0 | 52 | -0.010 | [-0.232, 0.215] | -1.000 |
| Previous day high/low | always_reversal | none d0 | 417 | -0.033 | [-0.157, 0.092] | -1.000 |
| Asia session high/low | always_reversal | none d0 | 0 | — | — | — |
| London session high/low | always_reversal | none d0 | 0 | — | — | — |
| New York session high/low | always_reversal | none d0 | 0 | — | — | — |
| Equal highs/lows | always_reversal | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | always_reversal | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | always_reversal | none d0 | 0 | — | — | — |
| Previous month high/low | always_continuation | none d0 | 14 | 0.533 | [-0.278, 1.191] | -1.000 |
| Previous week high/low | always_continuation | none d0 | 52 | 0.019 | [-0.252, 0.280] | -1.000 |
| Previous day high/low | always_continuation | none d0 | 417 | 0.103 | [-0.015, 0.230] | -1.022 |
| Asia session high/low | always_continuation | none d0 | 0 | — | — | — |
| London session high/low | always_continuation | none d0 | 0 | — | — | — |
| New York session high/low | always_continuation | none d0 | 0 | — | — | — |
| Equal highs/lows | always_continuation | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | always_continuation | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | always_continuation | none d0 | 0 | — | — | — |
| Previous month high/low | switch_3 | none d0 | 14 | 0.320 | [-0.467, 0.968] | -1.000 |
| Previous week high/low | switch_3 | none d0 | 51 | 0.096 | [-0.197, 0.429] | -1.000 |
| Previous day high/low | switch_3 | none d0 | 413 | 0.095 | [0.003, 0.195] | -1.027 |
| Asia session high/low | switch_3 | none d0 | 0 | — | — | — |
| London session high/low | switch_3 | none d0 | 0 | — | — | — |
| New York session high/low | switch_3 | none d0 | 0 | — | — | — |
| Equal highs/lows | switch_3 | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | switch_3 | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | switch_3 | none d0 | 0 | — | — | — |
| Previous month high/low | switch_5 | none d0 | 14 | 0.263 | [-0.623, 0.985] | -1.000 |
| Previous week high/low | switch_5 | none d0 | 52 | 0.141 | [-0.155, 0.473] | -1.000 |
| Previous day high/low | switch_5 | none d0 | 415 | 0.117 | [0.024, 0.215] | -1.027 |
| Asia session high/low | switch_5 | none d0 | 0 | — | — | — |
| London session high/low | switch_5 | none d0 | 0 | — | — | — |
| New York session high/low | switch_5 | none d0 | 0 | — | — | — |
| Equal highs/lows | switch_5 | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | switch_5 | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | switch_5 | none d0 | 0 | — | — | — |
| Previous month high/low | trend_breakout | none d0 | 14 | 0.533 | [-0.278, 1.191] | -1.000 |
| Previous week high/low | trend_breakout | none d0 | 52 | 0.019 | [-0.252, 0.280] | -1.000 |
| Previous day high/low | trend_breakout | none d0 | 350 | 0.114 | [-0.009, 0.259] | -1.022 |
| Asia session high/low | trend_breakout | none d0 | 0 | — | — | — |
| London session high/low | trend_breakout | none d0 | 0 | — | — | — |
| New York session high/low | trend_breakout | none d0 | 0 | — | — | — |
| Equal highs/lows | trend_breakout | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | trend_breakout | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | trend_breakout | none d0 | 0 | — | — | — |
| Previous month high/low | trend_pullback | none d0 | 14 | 0.633 | [-0.165, 1.338] | -1.000 |
| Previous week high/low | trend_pullback | none d0 | 39 | 0.142 | [-0.190, 0.457] | -1.000 |
| Previous day high/low | trend_pullback | none d0 | 298 | 0.122 | [0.029, 0.231] | -1.021 |
| Asia session high/low | trend_pullback | none d0 | 0 | — | — | — |
| London session high/low | trend_pullback | none d0 | 0 | — | — | — |
| New York session high/low | trend_pullback | none d0 | 0 | — | — | — |
| Equal highs/lows | trend_pullback | none d0 | 0 | — | — | — |
| Confirmed M15 swing high/low | trend_pullback | none d0 | 0 | — | — | — |
| Previous completed M15 high/low (control) | trend_pullback | none d0 | 0 | — | — | — |

Expectancy differences against M15 control, weekly-block confidence intervals and Holm-adjusted p-values are in `expectancy_comparisons_vs_control` in results.json. Full comparisons include all tested target and pyramid settings.

## Flag analysis and quarter stability

The reference below is switch-3, 2R target, no recovery and no pyramiding. The structured `by_flag` table contains every flag across every mode/target/recovery/pyramid scenario.

| Flag/value | Filled chains | Expectancy R | 95% weekly-block CI | Profitable quarters |
|---|---:|---:|---:|---:|
| sweep_close_back_inside_3=false | 164 | 0.308 | [0.156, 0.479] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_3=true | 314 | -0.006 | [-0.124, 0.114] | 2025-Q4, 2026-Q3 |
| sweep_close_back_inside_5=false | 141 | 0.413 | [0.255, 0.589] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_5=true | 337 | -0.029 | [-0.144, 0.090] | 2025-Q4, 2026-Q2, 2026-Q3 |
| structure_shift=false | 201 | 0.052 | [-0.106, 0.212] | 2025-Q4, 2026-Q1, 2026-Q3, 2026-Q4 |
| structure_shift=true | 277 | 0.137 | [0.003, 0.274] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| wick_ratio_bin=high | 63 | -0.011 | [-0.249, 0.228] | 2025-Q4, 2026-Q2, 2026-Q3 |
| wick_ratio_bin=low | 255 | 0.083 | [-0.062, 0.242] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| wick_ratio_bin=mid | 160 | 0.175 | [0.040, 0.304] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| displacement_bin=0-100 | 373 | 0.140 | [0.029, 0.266] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| displacement_bin=100-250 | 86 | -0.047 | [-0.224, 0.134] | 2025-Q4, 2026-Q1, 2026-Q4 |
| displacement_bin=250-500 | 19 | 0.017 | [-0.518, 0.327] | 2026-Q1, 2026-Q4 |
| atr_regime=high | 140 | 0.099 | [-0.095, 0.289] | 2026-Q1, 2026-Q2, 2026-Q4 |
| atr_regime=low | 118 | 0.161 | [-0.001, 0.419] | 2026-Q1, 2026-Q2, 2026-Q3 |
| atr_regime=mid | 144 | -0.010 | [-0.126, 0.104] | 2026-Q1, 2026-Q2 |
| atr_regime=unavailable_first_quarter | 76 | 0.226 | [0.041, 0.463] | 2025-Q4 |
| trend_alignment=counter_trend | 23 | 0.283 | [-0.036, 0.563] | 2026-Q1, 2026-Q2, 2026-Q3 |
| trend_alignment=mixed | 45 | -0.027 | [-0.295, 0.207] | 2025-Q4, 2026-Q3 |
| trend_alignment=with_trend | 410 | 0.105 | [0.009, 0.216] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| breakout_direction=down | 245 | 0.062 | [-0.065, 0.202] | 2025-Q4, 2026-Q1, 2026-Q3 |
| breakout_direction=up | 233 | 0.143 | [0.027, 0.279] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=asia | 23 | 0.179 | [-0.129, 0.542] | 2025-Q4, 2026-Q1, 2026-Q2 |
| session=asia+london+new_york | 31 | -0.124 | [-0.403, 0.223] | none |
| session=asia+new_york | 40 | 0.124 | [-0.186, 0.492] | 2025-Q4, 2026-Q1, 2026-Q4 |
| session=london | 51 | -0.295 | [-0.536, -0.062] | none |
| session=london+new_york | 76 | 0.138 | [-0.032, 0.332] | 2025-Q4, 2026-Q1, 2026-Q2 |
| session=off_session | 257 | 0.186 | [0.051, 0.325] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=high | 311 | 0.084 | [0.010, 0.161] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| relative_tick_volume_bin=low | 35 | 0.258 | [-0.122, 0.586] | 2025-Q4, 2026-Q1, 2026-Q2 |
| relative_tick_volume_bin=normal | 132 | 0.101 | [-0.104, 0.326] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |

Flag setups profitable in only one or two quarters with at least 20 chains (quarterly chain expectancy shown):

| Flag/value | Filled chains | Expectancy R | Profitable quarters | Quarter-by-quarter expectancy (R; chains) |
|---|---:|---:|---|---|
| sweep_close_back_inside_3=true | 314 | -0.006 | 2025-Q4, 2026-Q3 | 2025-Q4: 0.164 (39); 2026-Q1: -0.067 (54); 2026-Q2: -0.003 (77); 2026-Q3: 0.088 (85); 2026-Q4: -0.204 (59) |
| atr_regime=mid | 144 | -0.010 | 2026-Q1, 2026-Q2 | 2026-Q1: 0.015 (15); 2026-Q2: 0.131 (47); 2026-Q3: -0.009 (50); 2026-Q4: -0.232 (32) |
| atr_regime=unavailable_first_quarter | 76 | 0.226 | 2025-Q4 | 2025-Q4: 0.226 (76) |
| trend_alignment=mixed | 45 | -0.027 | 2025-Q4, 2026-Q3 | 2025-Q4: 0.526 (5); 2026-Q1: -0.030 (8); 2026-Q2: -0.196 (13); 2026-Q3: 0.062 (12); 2026-Q4: -0.258 (7) |

## Risk by recovery depth

| Scenario | Chains | Expectancy R | Worst chain R | 95th pct loss R | 99th pct loss R | Max DD R | Max concurrent recovery orders |
|---|---:|---:|---:|---:|---:|---:|---:|
| switch_3 / TP 1000 / none d0 / RT — | 478 | 0.101 | -1.027 | 1.000 | 1.000 | 14.194 | 0 |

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
| Previous month high/low | $10 | 14 | $88.57 | $87.59 | $87.03 | $11.75 |
| Previous month high/low | $25 | 14 | $221.43 | $218.98 | $217.58 | $29.37 |
| Previous month high/low | $50 | 14 | $442.86 | $437.96 | $435.16 | $58.73 |
| Previous month high/low | $100 | 14 | $885.72 | $875.92 | $870.32 | $117.46 |
| Previous week high/low | $10 | 39 | $55.19 | $52.46 | $50.90 | $36.31 |
| Previous week high/low | $25 | 39 | $137.97 | $131.15 | $127.25 | $90.79 |
| Previous week high/low | $50 | 39 | $275.94 | $262.29 | $254.49 | $181.57 |
| Previous week high/low | $100 | 39 | $551.88 | $524.58 | $508.98 | $363.14 |
| Previous day high/low | $10 | 298 | $363.14 | $342.28 | $330.36 | $87.93 |
| Previous day high/low | $25 | 298 | $907.86 | $855.71 | $825.91 | $219.84 |
| Previous day high/low | $50 | 298 | $1815.71 | $1711.41 | $1651.81 | $439.67 |
| Previous day high/low | $100 | 298 | $3631.42 | $3422.82 | $3303.62 | $879.34 |
| Asia session high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Asia session high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Asia session high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| Asia session high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| London session high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| London session high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| London session high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| London session high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| New York session high/low | $10 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| New York session high/low | $25 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| New York session high/low | $50 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
| New York session high/low | $100 | 0 | $0.00 | $0.00 | $0.00 | $0.00 |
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
| Previous month + week + day | $10 | 351 | $506.90 | $482.33 | $468.29 | $92.88 |
| Previous month + week + day | $25 | 351 | $1267.26 | $1205.83 | $1170.73 | $232.20 |
| Previous month + week + day | $50 | 351 | $2534.51 | $2411.66 | $2341.46 | $464.40 |
| Previous month + week + day | $100 | 351 | $5069.02 | $4823.32 | $4682.92 | $928.80 |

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
