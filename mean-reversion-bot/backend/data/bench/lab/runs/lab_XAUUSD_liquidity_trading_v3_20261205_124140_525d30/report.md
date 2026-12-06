# XAUUSD Liquidity-Level Breakout Strategy Study v3

> **GROSS RESULTS ONLY: SPREAD, SLIPPAGE AND COMMISSION ARE IGNORED.**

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
- 51,714 qualifying level breaks were reduced to 22,688 deduplicated M15 signal bars.
- 12,916 signal bars were retained but suppressed by the 60-minute same-direction cooldown.
- Best development-selected setup: `trend_pullback|tp1500|pyramid1|recoverynone|rt0|depth0`; development expectancy 0.478 R.
- Development-selected setup evaluated on the chronological holdout: `trend_pullback|tp1500|pyramid1|recoverynone|rt0|depth0`; holdout expectancy 0.320 R, positive in 1 OOS quarter(s).
- Calendar-quarter walk-forward covers 5 observed quarters; every quarter's ATR terciles use prior-quarter data only.
- Worst chain observed across scenarios: -14.000 R; recovery and pyramid variants can materially increase tail exposure.
- These are gross bid-bar simulations, not net results or a validated live-trading strategy.

## Preregistration (locked before simulation)

- Locked at: 2026-12-05T12:41:40.188579+00:00; pip = $0.10; 500-pip stop = $50.00.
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
| Previous month high/low | always_reversal | none d0 | 9 | -0.520 | [-1.000, 0.262] | -1.000 |
| Previous month high/low | always_reversal | A d1 | 9 | -0.631 | [-1.234, 0.262] | -2.000 |
| Previous month high/low | always_reversal | A d2 | 9 | -0.631 | [-1.234, 0.262] | -2.000 |
| Previous month high/low | always_reversal | A d3 | 9 | -0.631 | [-1.234, 0.262] | -2.000 |
| Previous month high/low | always_reversal | B d1 | 9 | -0.743 | [-1.500, 0.223] | -2.000 |
| Previous month high/low | always_reversal | B d2 | 9 | -0.520 | [-1.000, 0.262] | -1.000 |
| Previous month high/low | always_reversal | B d3 | 9 | -0.520 | [-1.000, 0.262] | -1.000 |
| Previous week high/low | always_reversal | none d0 | 23 | 0.100 | [-0.268, 0.476] | -1.000 |
| Previous week high/low | always_reversal | A d1 | 23 | 0.144 | [-0.245, 0.521] | -2.000 |
| Previous week high/low | always_reversal | A d2 | 23 | 0.187 | [-0.155, 0.543] | -1.000 |
| Previous week high/low | always_reversal | A d3 | 23 | 0.187 | [-0.155, 0.543] | -1.000 |
| Previous week high/low | always_reversal | B d1 | 23 | 0.231 | [-0.118, 0.578] | -1.000 |
| Previous week high/low | always_reversal | B d2 | 23 | 0.231 | [-0.118, 0.578] | -1.000 |
| Previous week high/low | always_reversal | B d3 | 23 | 0.231 | [-0.118, 0.578] | -1.000 |
| Previous day high/low | always_reversal | none d0 | 150 | -0.073 | [-0.243, 0.093] | -1.000 |
| Previous day high/low | always_reversal | A d1 | 150 | -0.051 | [-0.234, 0.127] | -2.000 |
| Previous day high/low | always_reversal | A d2 | 150 | -0.051 | [-0.235, 0.127] | -3.000 |
| Previous day high/low | always_reversal | A d3 | 150 | -0.044 | [-0.221, 0.127] | -2.000 |
| Previous day high/low | always_reversal | B d1 | 150 | -0.064 | [-0.232, 0.103] | -2.000 |
| Previous day high/low | always_reversal | B d2 | 150 | -0.071 | [-0.244, 0.101] | -3.000 |
| Previous day high/low | always_reversal | B d3 | 150 | -0.064 | [-0.232, 0.103] | -2.000 |
| Equal highs/lows | always_reversal | none d0 | 1403 | 0.079 | [0.028, 0.129] | -1.234 |
| Equal highs/lows | always_reversal | A d1 | 1403 | 0.061 | [0.008, 0.123] | -2.042 |
| Equal highs/lows | always_reversal | A d2 | 1403 | 0.058 | [-0.005, 0.127] | -3.014 |
| Equal highs/lows | always_reversal | A d3 | 1403 | 0.057 | [-0.006, 0.127] | -4.000 |
| Equal highs/lows | always_reversal | B d1 | 1403 | 0.068 | [0.012, 0.122] | -2.072 |
| Equal highs/lows | always_reversal | B d2 | 1403 | 0.068 | [0.013, 0.123] | -3.313 |
| Equal highs/lows | always_reversal | B d3 | 1403 | 0.069 | [0.014, 0.123] | -4.313 |
| Confirmed M15 swing high/low | always_reversal | none d0 | 440 | 0.049 | [-0.026, 0.130] | -1.194 |
| Confirmed M15 swing high/low | always_reversal | A d1 | 440 | 0.040 | [-0.035, 0.121] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | A d2 | 440 | 0.045 | [-0.030, 0.128] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | A d3 | 440 | 0.045 | [-0.030, 0.128] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d1 | 440 | 0.052 | [-0.023, 0.129] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d2 | 440 | 0.052 | [-0.023, 0.129] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d3 | 440 | 0.052 | [-0.023, 0.129] | -2.000 |
| Previous completed M15 high/low (control) | always_reversal | none d0 | 7747 | 0.017 | [-0.009, 0.047] | -1.404 |
| Previous completed M15 high/low (control) | always_reversal | A d1 | 7747 | 0.011 | [-0.016, 0.040] | -2.032 |
| Previous completed M15 high/low (control) | always_reversal | A d2 | 7747 | 0.009 | [-0.019, 0.039] | -3.243 |
| Previous completed M15 high/low (control) | always_reversal | A d3 | 7747 | 0.007 | [-0.021, 0.038] | -4.243 |
| Previous completed M15 high/low (control) | always_reversal | B d1 | 7747 | 0.014 | [-0.011, 0.043] | -2.142 |
| Previous completed M15 high/low (control) | always_reversal | B d2 | 7747 | 0.014 | [-0.013, 0.043] | -3.142 |
| Previous completed M15 high/low (control) | always_reversal | B d3 | 7747 | 0.013 | [-0.013, 0.042] | -4.000 |
| Previous month high/low | always_continuation | none d0 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | always_continuation | A d1 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | always_continuation | A d2 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | always_continuation | A d3 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | always_continuation | B d1 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | always_continuation | B d2 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | always_continuation | B d3 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous week high/low | always_continuation | none d0 | 23 | -0.050 | [-0.421, 0.372] | -1.000 |
| Previous week high/low | always_continuation | A d1 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | always_continuation | A d2 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | always_continuation | A d3 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | always_continuation | B d1 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous week high/low | always_continuation | B d2 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous week high/low | always_continuation | B d3 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous day high/low | always_continuation | none d0 | 150 | 0.053 | [-0.082, 0.199] | -1.000 |
| Previous day high/low | always_continuation | A d1 | 150 | 0.053 | [-0.094, 0.214] | -2.000 |
| Previous day high/low | always_continuation | A d2 | 150 | 0.059 | [-0.087, 0.214] | -3.000 |
| Previous day high/low | always_continuation | A d3 | 150 | 0.053 | [-0.093, 0.209] | -4.000 |
| Previous day high/low | always_continuation | B d1 | 150 | 0.040 | [-0.099, 0.188] | -2.000 |
| Previous day high/low | always_continuation | B d2 | 150 | 0.040 | [-0.099, 0.188] | -2.000 |
| Previous day high/low | always_continuation | B d3 | 150 | 0.040 | [-0.099, 0.188] | -2.000 |
| Equal highs/lows | always_continuation | none d0 | 1403 | 0.027 | [-0.019, 0.072] | -1.005 |
| Equal highs/lows | always_continuation | A d1 | 1403 | -0.006 | [-0.060, 0.050] | -2.034 |
| Equal highs/lows | always_continuation | A d2 | 1403 | -0.012 | [-0.063, 0.043] | -3.000 |
| Equal highs/lows | always_continuation | A d3 | 1403 | -0.016 | [-0.065, 0.041] | -4.000 |
| Equal highs/lows | always_continuation | B d1 | 1403 | 0.016 | [-0.029, 0.066] | -2.028 |
| Equal highs/lows | always_continuation | B d2 | 1403 | 0.017 | [-0.025, 0.066] | -3.000 |
| Equal highs/lows | always_continuation | B d3 | 1403 | 0.019 | [-0.024, 0.066] | -4.000 |
| Confirmed M15 swing high/low | always_continuation | none d0 | 440 | -0.004 | [-0.063, 0.058] | -1.224 |
| Confirmed M15 swing high/low | always_continuation | A d1 | 440 | -0.019 | [-0.076, 0.039] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | A d2 | 440 | -0.019 | [-0.078, 0.038] | -3.000 |
| Confirmed M15 swing high/low | always_continuation | A d3 | 440 | -0.021 | [-0.084, 0.037] | -4.000 |
| Confirmed M15 swing high/low | always_continuation | B d1 | 440 | 0.000 | [-0.062, 0.062] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | B d2 | 440 | 0.002 | [-0.058, 0.065] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | B d3 | 440 | 0.002 | [-0.058, 0.065] | -2.000 |
| Previous completed M15 high/low (control) | always_continuation | none d0 | 7747 | 0.046 | [0.013, 0.085] | -1.328 |
| Previous completed M15 high/low (control) | always_continuation | A d1 | 7747 | 0.042 | [0.010, 0.079] | -2.041 |
| Previous completed M15 high/low (control) | always_continuation | A d2 | 7747 | 0.041 | [0.009, 0.078] | -3.067 |
| Previous completed M15 high/low (control) | always_continuation | A d3 | 7747 | 0.039 | [0.007, 0.076] | -4.067 |
| Previous completed M15 high/low (control) | always_continuation | B d1 | 7747 | 0.042 | [0.011, 0.081] | -2.122 |
| Previous completed M15 high/low (control) | always_continuation | B d2 | 7747 | 0.042 | [0.011, 0.080] | -3.083 |
| Previous completed M15 high/low (control) | always_continuation | B d3 | 7747 | 0.042 | [0.011, 0.081] | -4.000 |
| Previous month high/low | switch_3 | none d0 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | A d1 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | A d2 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | A d3 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | B d1 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | B d2 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_3 | B d3 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous week high/low | switch_3 | none d0 | 23 | 0.474 | [-0.008, 0.993] | -1.000 |
| Previous week high/low | switch_3 | A d1 | 23 | 0.431 | [-0.056, 0.964] | -2.000 |
| Previous week high/low | switch_3 | A d2 | 23 | 0.431 | [-0.056, 0.964] | -2.000 |
| Previous week high/low | switch_3 | A d3 | 23 | 0.431 | [-0.056, 0.964] | -2.000 |
| Previous week high/low | switch_3 | B d1 | 23 | 0.518 | [0.018, 1.021] | -1.000 |
| Previous week high/low | switch_3 | B d2 | 23 | 0.518 | [0.018, 1.021] | -1.000 |
| Previous week high/low | switch_3 | B d3 | 23 | 0.518 | [0.018, 1.021] | -1.000 |
| Previous day high/low | switch_3 | none d0 | 148 | 0.091 | [-0.079, 0.271] | -1.027 |
| Previous day high/low | switch_3 | A d1 | 148 | 0.113 | [-0.051, 0.285] | -2.000 |
| Previous day high/low | switch_3 | A d2 | 148 | 0.106 | [-0.058, 0.284] | -3.000 |
| Previous day high/low | switch_3 | A d3 | 148 | 0.113 | [-0.051, 0.285] | -2.000 |
| Previous day high/low | switch_3 | B d1 | 148 | 0.110 | [-0.065, 0.297] | -2.000 |
| Previous day high/low | switch_3 | B d2 | 148 | 0.110 | [-0.065, 0.297] | -2.000 |
| Previous day high/low | switch_3 | B d3 | 148 | 0.110 | [-0.065, 0.297] | -2.000 |
| Equal highs/lows | switch_3 | none d0 | 1393 | 0.090 | [0.030, 0.144] | -1.206 |
| Equal highs/lows | switch_3 | A d1 | 1393 | 0.067 | [0.020, 0.115] | -2.024 |
| Equal highs/lows | switch_3 | A d2 | 1393 | 0.063 | [0.017, 0.114] | -3.000 |
| Equal highs/lows | switch_3 | A d3 | 1393 | 0.060 | [0.013, 0.113] | -4.000 |
| Equal highs/lows | switch_3 | B d1 | 1393 | 0.078 | [0.020, 0.141] | -2.000 |
| Equal highs/lows | switch_3 | B d2 | 1393 | 0.079 | [0.019, 0.142] | -3.264 |
| Equal highs/lows | switch_3 | B d3 | 1393 | 0.078 | [0.018, 0.141] | -4.264 |
| Confirmed M15 swing high/low | switch_3 | none d0 | 428 | 0.095 | [-0.003, 0.220] | -1.000 |
| Confirmed M15 swing high/low | switch_3 | A d1 | 428 | 0.093 | [-0.011, 0.215] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | A d2 | 428 | 0.095 | [-0.009, 0.221] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | A d3 | 428 | 0.095 | [-0.009, 0.221] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d1 | 428 | 0.097 | [-0.006, 0.227] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d2 | 428 | 0.097 | [-0.006, 0.227] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d3 | 428 | 0.097 | [-0.006, 0.227] | -2.000 |
| Previous completed M15 high/low (control) | switch_3 | none d0 | 7687 | 0.069 | [0.026, 0.115] | -1.349 |
| Previous completed M15 high/low (control) | switch_3 | A d1 | 7687 | 0.061 | [0.020, 0.101] | -2.041 |
| Previous completed M15 high/low (control) | switch_3 | A d2 | 7687 | 0.060 | [0.019, 0.100] | -3.503 |
| Previous completed M15 high/low (control) | switch_3 | A d3 | 7687 | 0.057 | [0.018, 0.098] | -4.503 |
| Previous completed M15 high/low (control) | switch_3 | B d1 | 7687 | 0.064 | [0.025, 0.106] | -2.028 |
| Previous completed M15 high/low (control) | switch_3 | B d2 | 7687 | 0.064 | [0.025, 0.106] | -3.007 |
| Previous completed M15 high/low (control) | switch_3 | B d3 | 7687 | 0.064 | [0.025, 0.106] | -4.000 |
| Previous month high/low | switch_5 | none d0 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | A d1 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | A d2 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | A d3 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | B d1 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | B d2 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous month high/low | switch_5 | B d3 | 9 | 0.685 | [-0.476, 1.488] | -1.000 |
| Previous week high/low | switch_5 | none d0 | 23 | 0.502 | [0.032, 1.000] | -1.000 |
| Previous week high/low | switch_5 | A d1 | 23 | 0.458 | [-0.007, 0.976] | -2.000 |
| Previous week high/low | switch_5 | A d2 | 23 | 0.458 | [-0.007, 0.976] | -2.000 |
| Previous week high/low | switch_5 | A d3 | 23 | 0.458 | [-0.007, 0.976] | -2.000 |
| Previous week high/low | switch_5 | B d1 | 23 | 0.545 | [0.059, 1.032] | -1.000 |
| Previous week high/low | switch_5 | B d2 | 23 | 0.545 | [0.059, 1.032] | -1.000 |
| Previous week high/low | switch_5 | B d3 | 23 | 0.545 | [0.059, 1.032] | -1.000 |
| Previous day high/low | switch_5 | none d0 | 149 | 0.112 | [-0.051, 0.279] | -1.027 |
| Previous day high/low | switch_5 | A d1 | 149 | 0.133 | [-0.018, 0.295] | -2.000 |
| Previous day high/low | switch_5 | A d2 | 149 | 0.126 | [-0.031, 0.291] | -3.000 |
| Previous day high/low | switch_5 | A d3 | 149 | 0.133 | [-0.018, 0.295] | -2.000 |
| Previous day high/low | switch_5 | B d1 | 149 | 0.131 | [-0.025, 0.297] | -2.000 |
| Previous day high/low | switch_5 | B d2 | 149 | 0.131 | [-0.025, 0.297] | -2.000 |
| Previous day high/low | switch_5 | B d3 | 149 | 0.131 | [-0.025, 0.297] | -2.000 |
| Equal highs/lows | switch_5 | none d0 | 1395 | 0.115 | [0.043, 0.184] | -1.206 |
| Equal highs/lows | switch_5 | A d1 | 1395 | 0.092 | [0.029, 0.150] | -2.024 |
| Equal highs/lows | switch_5 | A d2 | 1395 | 0.088 | [0.030, 0.153] | -3.000 |
| Equal highs/lows | switch_5 | A d3 | 1395 | 0.087 | [0.028, 0.153] | -4.000 |
| Equal highs/lows | switch_5 | B d1 | 1395 | 0.102 | [0.035, 0.179] | -2.000 |
| Equal highs/lows | switch_5 | B d2 | 1395 | 0.103 | [0.034, 0.178] | -3.264 |
| Equal highs/lows | switch_5 | B d3 | 1395 | 0.102 | [0.034, 0.179] | -4.264 |
| Confirmed M15 swing high/low | switch_5 | none d0 | 431 | 0.111 | [0.007, 0.227] | -1.000 |
| Confirmed M15 swing high/low | switch_5 | A d1 | 431 | 0.114 | [0.014, 0.230] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | A d2 | 431 | 0.117 | [0.016, 0.233] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | A d3 | 431 | 0.117 | [0.016, 0.233] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d1 | 431 | 0.110 | [0.005, 0.228] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d2 | 431 | 0.110 | [0.005, 0.228] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d3 | 431 | 0.110 | [0.005, 0.228] | -2.000 |
| Previous completed M15 high/low (control) | switch_5 | none d0 | 7705 | 0.076 | [0.033, 0.125] | -1.349 |
| Previous completed M15 high/low (control) | switch_5 | A d1 | 7705 | 0.068 | [0.025, 0.110] | -2.041 |
| Previous completed M15 high/low (control) | switch_5 | A d2 | 7705 | 0.066 | [0.025, 0.107] | -3.503 |
| Previous completed M15 high/low (control) | switch_5 | A d3 | 7705 | 0.064 | [0.024, 0.105] | -4.503 |
| Previous completed M15 high/low (control) | switch_5 | B d1 | 7705 | 0.072 | [0.031, 0.117] | -2.028 |
| Previous completed M15 high/low (control) | switch_5 | B d2 | 7705 | 0.072 | [0.031, 0.117] | -3.000 |
| Previous completed M15 high/low (control) | switch_5 | B d3 | 7705 | 0.072 | [0.031, 0.117] | -4.000 |
| Previous month high/low | trend_breakout | none d0 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | trend_breakout | A d1 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | trend_breakout | A d2 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | trend_breakout | A d3 | 9 | 0.823 | [-0.480, 1.753] | -2.000 |
| Previous month high/low | trend_breakout | B d1 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | trend_breakout | B d2 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous month high/low | trend_breakout | B d3 | 9 | 0.934 | [-0.104, 1.753] | -1.000 |
| Previous week high/low | trend_breakout | none d0 | 23 | -0.050 | [-0.421, 0.372] | -1.000 |
| Previous week high/low | trend_breakout | A d1 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | trend_breakout | A d2 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | trend_breakout | A d3 | 23 | -0.050 | [-0.484, 0.408] | -2.000 |
| Previous week high/low | trend_breakout | B d1 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous week high/low | trend_breakout | B d2 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous week high/low | trend_breakout | B d3 | 23 | -0.007 | [-0.388, 0.388] | -2.000 |
| Previous day high/low | trend_breakout | none d0 | 123 | 0.061 | [-0.117, 0.256] | -1.000 |
| Previous day high/low | trend_breakout | A d1 | 123 | 0.069 | [-0.104, 0.274] | -2.000 |
| Previous day high/low | trend_breakout | A d2 | 123 | 0.069 | [-0.102, 0.269] | -3.000 |
| Previous day high/low | trend_breakout | A d3 | 123 | 0.061 | [-0.118, 0.269] | -4.000 |
| Previous day high/low | trend_breakout | B d1 | 123 | 0.038 | [-0.139, 0.230] | -2.000 |
| Previous day high/low | trend_breakout | B d2 | 123 | 0.038 | [-0.139, 0.230] | -2.000 |
| Previous day high/low | trend_breakout | B d3 | 123 | 0.038 | [-0.139, 0.230] | -2.000 |
| Equal highs/lows | trend_breakout | none d0 | 650 | 0.076 | [-0.097, 0.222] | -1.003 |
| Equal highs/lows | trend_breakout | A d1 | 650 | 0.046 | [-0.146, 0.202] | -2.034 |
| Equal highs/lows | trend_breakout | A d2 | 650 | 0.033 | [-0.152, 0.185] | -3.000 |
| Equal highs/lows | trend_breakout | A d3 | 650 | 0.033 | [-0.152, 0.185] | -4.000 |
| Equal highs/lows | trend_breakout | B d1 | 650 | 0.056 | [-0.110, 0.200] | -2.028 |
| Equal highs/lows | trend_breakout | B d2 | 650 | 0.057 | [-0.105, 0.203] | -3.000 |
| Equal highs/lows | trend_breakout | B d3 | 650 | 0.057 | [-0.105, 0.203] | -4.000 |
| Confirmed M15 swing high/low | trend_breakout | none d0 | 228 | 0.013 | [-0.139, 0.180] | -1.224 |
| Confirmed M15 swing high/low | trend_breakout | A d1 | 228 | 0.004 | [-0.138, 0.162] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | A d2 | 228 | 0.004 | [-0.138, 0.162] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | A d3 | 228 | 0.004 | [-0.138, 0.162] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d1 | 228 | 0.023 | [-0.142, 0.196] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d2 | 228 | 0.027 | [-0.135, 0.200] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d3 | 228 | 0.027 | [-0.135, 0.200] | -2.000 |
| Previous completed M15 high/low (control) | trend_breakout | none d0 | 3124 | 0.075 | [-0.010, 0.168] | -1.083 |
| Previous completed M15 high/low (control) | trend_breakout | A d1 | 3124 | 0.065 | [-0.020, 0.156] | -2.000 |
| Previous completed M15 high/low (control) | trend_breakout | A d2 | 3124 | 0.063 | [-0.019, 0.153] | -3.000 |
| Previous completed M15 high/low (control) | trend_breakout | A d3 | 3124 | 0.062 | [-0.020, 0.152] | -4.000 |
| Previous completed M15 high/low (control) | trend_breakout | B d1 | 3124 | 0.070 | [-0.011, 0.160] | -2.083 |
| Previous completed M15 high/low (control) | trend_breakout | B d2 | 3124 | 0.069 | [-0.012, 0.160] | -3.083 |
| Previous completed M15 high/low (control) | trend_breakout | B d3 | 3124 | 0.070 | [-0.012, 0.161] | -3.083 |
| Previous month high/low | trend_pullback | none d0 | 9 | 1.031 | [-0.072, 2.000] | -1.000 |
| Previous month high/low | trend_pullback | A d1 | 9 | 0.920 | [-0.430, 2.000] | -2.000 |
| Previous month high/low | trend_pullback | A d2 | 9 | 0.920 | [-0.430, 2.000] | -2.000 |
| Previous month high/low | trend_pullback | A d3 | 9 | 0.920 | [-0.430, 2.000] | -2.000 |
| Previous month high/low | trend_pullback | B d1 | 9 | 1.031 | [-0.072, 2.000] | -1.000 |
| Previous month high/low | trend_pullback | B d2 | 9 | 1.031 | [-0.072, 2.000] | -1.000 |
| Previous month high/low | trend_pullback | B d3 | 9 | 1.031 | [-0.072, 2.000] | -1.000 |
| Previous week high/low | trend_pullback | none d0 | 17 | 0.030 | [-0.452, 0.632] | -1.000 |
| Previous week high/low | trend_pullback | A d1 | 17 | 0.030 | [-0.541, 0.672] | -2.000 |
| Previous week high/low | trend_pullback | A d2 | 17 | 0.030 | [-0.541, 0.672] | -2.000 |
| Previous week high/low | trend_pullback | A d3 | 17 | 0.030 | [-0.541, 0.672] | -2.000 |
| Previous week high/low | trend_pullback | B d1 | 17 | -0.029 | [-0.583, 0.603] | -2.000 |
| Previous week high/low | trend_pullback | B d2 | 17 | -0.029 | [-0.583, 0.603] | -2.000 |
| Previous week high/low | trend_pullback | B d3 | 17 | -0.029 | [-0.583, 0.603] | -2.000 |
| Previous day high/low | trend_pullback | none d0 | 104 | 0.047 | [-0.137, 0.238] | -1.000 |
| Previous day high/low | trend_pullback | A d1 | 104 | 0.057 | [-0.134, 0.247] | -2.000 |
| Previous day high/low | trend_pullback | A d2 | 104 | 0.057 | [-0.138, 0.247] | -3.000 |
| Previous day high/low | trend_pullback | A d3 | 104 | 0.047 | [-0.161, 0.245] | -4.000 |
| Previous day high/low | trend_pullback | B d1 | 104 | 0.035 | [-0.140, 0.219] | -2.000 |
| Previous day high/low | trend_pullback | B d2 | 104 | 0.035 | [-0.140, 0.219] | -2.000 |
| Previous day high/low | trend_pullback | B d3 | 104 | 0.035 | [-0.140, 0.219] | -2.000 |
| Equal highs/lows | trend_pullback | none d0 | 561 | 0.065 | [-0.093, 0.202] | -1.003 |
| Equal highs/lows | trend_pullback | A d1 | 561 | 0.034 | [-0.132, 0.183] | -2.034 |
| Equal highs/lows | trend_pullback | A d2 | 561 | 0.029 | [-0.122, 0.167] | -3.005 |
| Equal highs/lows | trend_pullback | A d3 | 561 | 0.032 | [-0.122, 0.175] | -4.000 |
| Equal highs/lows | trend_pullback | B d1 | 561 | 0.052 | [-0.088, 0.177] | -2.000 |
| Equal highs/lows | trend_pullback | B d2 | 561 | 0.048 | [-0.086, 0.174] | -3.000 |
| Equal highs/lows | trend_pullback | B d3 | 561 | 0.048 | [-0.086, 0.174] | -4.000 |
| Confirmed M15 swing high/low | trend_pullback | none d0 | 210 | 0.024 | [-0.133, 0.193] | -1.223 |
| Confirmed M15 swing high/low | trend_pullback | A d1 | 210 | 0.017 | [-0.126, 0.169] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | A d2 | 210 | 0.017 | [-0.126, 0.169] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | A d3 | 210 | 0.017 | [-0.126, 0.169] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | B d1 | 210 | 0.034 | [-0.132, 0.205] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | B d2 | 210 | 0.034 | [-0.125, 0.201] | -3.000 |
| Confirmed M15 swing high/low | trend_pullback | B d3 | 210 | 0.034 | [-0.125, 0.201] | -3.000 |
| Previous completed M15 high/low (control) | trend_pullback | none d0 | 2850 | 0.089 | [0.003, 0.188] | -1.081 |
| Previous completed M15 high/low (control) | trend_pullback | A d1 | 2850 | 0.080 | [-0.004, 0.174] | -2.000 |
| Previous completed M15 high/low (control) | trend_pullback | A d2 | 2850 | 0.080 | [-0.004, 0.172] | -3.000 |
| Previous completed M15 high/low (control) | trend_pullback | A d3 | 2850 | 0.078 | [-0.004, 0.170] | -4.000 |
| Previous completed M15 high/low (control) | trend_pullback | B d1 | 2850 | 0.083 | [-0.000, 0.180] | -2.081 |
| Previous completed M15 high/low (control) | trend_pullback | B d2 | 2850 | 0.081 | [-0.000, 0.179] | -3.081 |
| Previous completed M15 high/low (control) | trend_pullback | B d3 | 2850 | 0.081 | [-0.000, 0.179] | -4.000 |

Expectancy differences against M15 control, weekly-block confidence intervals and Holm-adjusted p-values are in `expectancy_comparisons_vs_control` in results.json. Full comparisons include all tested target and pyramid settings.

## Flag analysis and quarter stability

The reference below is switch-3, 2R target, no recovery and no pyramiding. The structured `by_flag` table contains every flag across every mode/target/recovery/pyramid scenario.

| Flag/value | Filled chains | Expectancy R | 95% weekly-block CI | Profitable quarters |
|---|---:|---:|---:|---:|
| sweep_close_back_inside_3=false | 2843 | 0.168 | [0.112, 0.231] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_3=true | 6845 | 0.036 | [0.002, 0.074] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| sweep_close_back_inside_5=false | 2294 | 0.243 | [0.172, 0.325] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_5=true | 7394 | 0.022 | [-0.011, 0.058] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| structure_shift=false | 2099 | 0.159 | [0.110, 0.214] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| structure_shift=true | 7589 | 0.052 | [0.009, 0.097] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| wick_ratio_bin=high | 1318 | 0.033 | [-0.030, 0.095] | 2025-Q4, 2026-Q1, 2026-Q3, 2026-Q4 |
| wick_ratio_bin=low | 4974 | 0.093 | [0.052, 0.135] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| wick_ratio_bin=mid | 3396 | 0.064 | [0.001, 0.132] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| displacement_bin=0-100 | 9152 | 0.073 | [0.034, 0.118] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| displacement_bin=100-250 | 471 | 0.107 | [0.014, 0.188] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| displacement_bin=250-500 | 65 | 0.082 | [-0.294, 0.442] | 2026-Q1, 2026-Q2 |
| atr_regime=high | 2441 | 0.107 | [0.036, 0.157] | 2026-Q1, 2026-Q3, 2026-Q4 |
| atr_regime=low | 2867 | 0.055 | [0.003, 0.127] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=mid | 2635 | 0.087 | [0.033, 0.148] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=unavailable_first_quarter | 1745 | 0.044 | [-0.030, 0.175] | 2025-Q4 |
| trend_alignment=counter_trend | 3687 | 0.080 | [0.013, 0.152] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| trend_alignment=mixed | 2015 | 0.088 | [0.040, 0.143] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| trend_alignment=with_trend | 3986 | 0.063 | [0.016, 0.112] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| breakout_direction=down | 4626 | 0.057 | [0.007, 0.110] | 2025-Q4, 2026-Q1, 2026-Q3 |
| breakout_direction=up | 5062 | 0.091 | [0.026, 0.175] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=asia | 3767 | 0.088 | [0.039, 0.140] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=london | 2591 | 0.064 | [0.014, 0.118] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=new_york | 3330 | 0.068 | [0.019, 0.122] | 2025-Q4, 2026-Q1, 2026-Q4 |
| relative_tick_volume_bin=high | 2951 | 0.074 | [0.023, 0.131] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| relative_tick_volume_bin=low | 2715 | 0.065 | [0.011, 0.124] | 2025-Q4, 2026-Q1, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=normal | 4000 | 0.078 | [0.033, 0.125] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=unavailable | 22 | 0.734 | [0.734, 0.734] | 2025-Q4 |

Flag setups profitable in only one or two quarters with at least 20 chains (quarterly chain expectancy shown):

| Flag/value | Filled chains | Expectancy R | Profitable quarters | Quarter-by-quarter expectancy (R; chains) |
|---|---:|---:|---|---|
| displacement_bin=250-500 | 65 | 0.082 | 2026-Q1, 2026-Q2 | 2025-Q4: -0.222 (4); 2026-Q1: 0.158 (51); 2026-Q2: 0.298 (6); 2026-Q3: -0.862 (3); 2026-Q4: -1.000 (1) |
| atr_regime=unavailable_first_quarter | 1745 | 0.044 | 2025-Q4 | 2025-Q4: 0.044 (1745) |
| relative_tick_volume_bin=unavailable | 22 | 0.734 | 2025-Q4 | 2025-Q4: 0.734 (22) |

## Risk by recovery depth

| Scenario | Chains | Expectancy R | Worst chain R | 95th pct loss R | 99th pct loss R | Max DD R | Max concurrent recovery orders |
|---|---:|---:|---:|---:|---:|---:|---:|
| switch_3 / TP 1000 / A d1 / RT 500 | 9688 | 0.066 | -2.041 | 1.000 | 2.000 | 71.317 | 41 |
| switch_3 / TP 1000 / A d2 / RT 500 | 9688 | 0.064 | -3.503 | 1.000 | 2.000 | 80.571 | 41 |
| switch_3 / TP 1000 / A d3 / RT 500 | 9688 | 0.062 | -4.503 | 1.000 | 2.000 | 93.553 | 41 |
| switch_3 / TP 1000 / B d1 / RT 500 | 9688 | 0.070 | -2.028 | 1.000 | 2.000 | 70.955 | 33 |
| switch_3 / TP 1000 / B d2 / RT 500 | 9688 | 0.070 | -3.264 | 1.000 | 2.000 | 70.955 | 37 |
| switch_3 / TP 1000 / B d3 / RT 500 | 9688 | 0.070 | -4.264 | 1.000 | 2.000 | 70.955 | 37 |
| switch_3 / TP 1000 / none d0 / RT — | 9688 | 0.075 | -1.349 | 1.000 | 1.000 | 76.439 | 0 |

## Pyramiding on/off comparison

Every add is an equal-size independent 1R leg, first triggered at +500 pips and then every +100 pips while the primary remains open. This comparison shows the no-recovery 2R scenario by mode; the complete paired grid is in `comparative_tables.pyramiding_comparison`.

| Mode | Chains off/on | Expectancy off/on (R) | Change (R) | Worst chain loss off/on (R) | Max drawdown off/on (R) |
|---|---:|---:|---:|---:|---:|
| always_reversal | 9772 / 9772 | 0.026 / 0.211 | 0.185 | -1.404 / -6.000 | 77.725 / 478.976 |
| always_continuation | 9772 / 9772 | 0.042 / 0.212 | 0.171 | -1.328 / -6.038 | 98.812 / 482.986 |
| switch_3 | 9688 / 9688 | 0.075 / 0.273 | 0.198 | -1.349 / -6.036 | 76.439 / 513.055 |
| switch_5 | 9712 / 9712 | 0.085 / 0.290 | 0.205 | -1.349 / -6.000 | 80.896 / 501.918 |
| trend_breakout | 4157 / 4157 | 0.073 / 0.251 | 0.178 | -1.224 / -6.000 | 109.245 / 287.434 |
| trend_pullback | 3751 / 3751 | 0.082 / 0.276 | 0.193 | -1.223 / -6.000 | 89.485 / 259.101 |

## Walk-forward and chronological 70/30 validation

The quarterly tables in `by_level_type` and `by_flag` report each calendar quarter separately. ATR tercile boundaries are fitted only on bars from earlier quarters; all stop, target, recovery, cooldown and entry thresholds remain fixed. The 70/30 split is chronological and removes events within 48 hours of its boundary.

| Quarter | Event count |
|---|---:|
| 2025-Q4 | 2831 |
| 2026-Q1 | 3227 |
| 2026-Q2 | 4123 |
| 2026-Q3 | 4555 |
| 2026-Q4 | 2826 |

## Equity curves

Persisted curve points for the best three development-selected configurations and both always-reversal/always-continuation baselines are in `charts.json` under `equity_curves`; the Experiments Lab renders those points directly.

## Recovery and compounding interpretation

- Recovery chains are scored as one outcome: primary, filled pyramid add-ons, and the configured number of filled recovery legs each contribute their own R.
- Unfilled recovery limits expire after 24 hours; their open intervals count toward simultaneous recovery-order exposure.
- Pyramiding adds one equal-size 1R leg at +500 pips and then every +100 pips while the primary trade remains open. Each add-on has an independent 500-pip stop, scenario target and 24-hour maximum hold, and may outlive the primary.
- Each `events.jsonl.gz` record is one filled trade leg with its event flags and `chain_id`; `signals.jsonl.gz` contains every deduplicated breakout event, including cooldown-suppressed signals.

## Limitations

- SPREAD, SLIPPAGE AND COMMISSION ARE IGNORED; all results are gross and cannot establish net profitability.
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
