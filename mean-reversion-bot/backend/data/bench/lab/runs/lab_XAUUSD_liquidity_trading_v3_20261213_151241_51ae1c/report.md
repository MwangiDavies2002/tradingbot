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
- 52,800 qualifying level breaks were reduced to 22,701 deduplicated M15 signal bars.
- 12,924 signal bars were retained but suppressed by the 60-minute same-direction cooldown.
- Best development-selected setup: `trend_pullback|tp1500|pyramid0|recoverynone|rt0|depth0`; development expectancy 0.104 R.
- Development-selected setup evaluated on the chronological holdout: `trend_pullback|tp1500|pyramid0|recoverynone|rt0|depth0`; holdout expectancy 0.076 R, positive in 1 OOS quarter(s).
- Calendar-quarter walk-forward covers 5 observed quarters; every quarter's ATR terciles use prior-quarter data only.
- Worst chain observed across scenarios: -4.503 R; recovery and pyramid variants can materially increase tail exposure.
- Core R statistics use gross bid-bar outcomes. Modeled USD results deduct only the specified spread/slippage assumptions and are not complete net results or verified live performance.

## Preregistration (locked before simulation)

- Locked at: 2026-12-13T15:12:41.285815+00:00; pip = $0.10; 500-pip stop = $50.00.
- Every qualifying M15 breakout is tagged; no event is pre-filtered by trend or confirmation flag.
- One event per breakout bar; month > week > day > equal highs/lows > confirmed swing > M15 control. Direction conflict uses the priority level's direction.
- Modes: always-reversal, always-continuation, 3/5-bar reversal/continuation switch, H1-trend breakout-close and H1-trend broken-level pullback.
- Targets 500/1,000/1,500 pips; primary stop 500 pips; 96-M15-bar maximum hold; continuation and pullback orders expire after 4 bars.
- Recovery A/B, 1R/2R recovery targets, depth 0/1/2/3. Recovery triggers only from the primary stop-out.
- Pyramiding on/off: first equal-size add at +500 pips, then every +100 pips while the primary is open.
- The top development-expectancy setup is evaluated once on the final 30%; scenarios are not ranked or selected using holdout outcomes. No additional exploratory variants were run.

## Dataset and method

- 400,000 M1 bid bars, 80,064 M5 bars, 26,582 M15 bars; 413.9 calendar days from 2025-10-23T23:47:00+00:00 to 2026-12-11T21:43:00+00:00.
- M5 and M15 candles aggregate available M1 bars; only bars with at least 4/5 M1 rows (M5) or 12/15 (M15) and a completed end time are retained.
- Previous day/week/month highs/lows, 5/5 confirmed M15 swings, equal 5-pip swing clusters and previous completed M15 high/low controls are causal; each level contributes only its first qualifying breakout.
- H1 trend uses completed H1 close vs EMA(20) with a 0.1% dead-band. M15 trend uses the sign of the completed 50-EMA slope. H1/M15 disagreement or flat states are mixed.
- Trend pullback orders use the broken level and expire after 4 M15 bars. Reversal entries use the first confirming M15 close inside the level; continuation stop entries track the post-breakout extreme and expire after 4 bars.
- Pyramiding add-ons are independent equal-size legs, each with a 500-pip stop, the scenario target and a 24-hour maximum hold; add-ons do not start recovery orders.

## Expectancy by level type, mode and recovery

The complete machine-readable table covers all targets, modes, recovery depths/variants and pyramiding settings. The following table shows all modes at the 2R target with pyramiding off, comparing no recovery with A/B recovery at depths 1–3 using the main 1R recovery target:

| Level type | Mode | Recovery | Chains | Expectancy R | 95% weekly-block CI | Worst chain R |
|---|---|---:|---:|---:|---:|---:|
| Previous month high/low | always_reversal | none d0 | 9 | -0.354 | [-0.876, 0.568] | -1.000 |
| Previous month high/low | always_reversal | A d1 | 9 | -0.465 | [-1.101, 0.568] | -2.000 |
| Previous month high/low | always_reversal | A d2 | 9 | -0.465 | [-1.101, 0.568] | -2.000 |
| Previous month high/low | always_reversal | A d3 | 9 | -0.465 | [-1.101, 0.568] | -2.000 |
| Previous month high/low | always_reversal | B d1 | 9 | -0.576 | [-1.400, 0.568] | -2.000 |
| Previous month high/low | always_reversal | B d2 | 9 | -0.354 | [-0.876, 0.568] | -1.000 |
| Previous month high/low | always_reversal | B d3 | 9 | -0.354 | [-0.876, 0.568] | -1.000 |
| Previous week high/low | always_reversal | none d0 | 24 | 0.054 | [-0.299, 0.470] | -1.000 |
| Previous week high/low | always_reversal | A d1 | 24 | 0.096 | [-0.268, 0.538] | -2.000 |
| Previous week high/low | always_reversal | A d2 | 24 | 0.138 | [-0.189, 0.544] | -1.000 |
| Previous week high/low | always_reversal | A d3 | 24 | 0.138 | [-0.189, 0.544] | -1.000 |
| Previous week high/low | always_reversal | B d1 | 24 | 0.179 | [-0.175, 0.575] | -1.000 |
| Previous week high/low | always_reversal | B d2 | 24 | 0.179 | [-0.175, 0.575] | -1.000 |
| Previous week high/low | always_reversal | B d3 | 24 | 0.179 | [-0.175, 0.575] | -1.000 |
| Previous day high/low | always_reversal | none d0 | 152 | -0.008 | [-0.200, 0.177] | -1.000 |
| Previous day high/low | always_reversal | A d1 | 152 | 0.008 | [-0.193, 0.193] | -2.000 |
| Previous day high/low | always_reversal | A d2 | 152 | 0.008 | [-0.190, 0.191] | -3.000 |
| Previous day high/low | always_reversal | A d3 | 152 | 0.014 | [-0.174, 0.193] | -2.000 |
| Previous day high/low | always_reversal | B d1 | 152 | 0.001 | [-0.185, 0.187] | -2.000 |
| Previous day high/low | always_reversal | B d2 | 152 | -0.006 | [-0.195, 0.187] | -3.000 |
| Previous day high/low | always_reversal | B d3 | 152 | 0.001 | [-0.185, 0.187] | -2.000 |
| Asia session high/low | always_reversal | none d0 | 62 | 0.089 | [-0.199, 0.447] | -1.000 |
| Asia session high/low | always_reversal | A d1 | 62 | 0.057 | [-0.247, 0.395] | -2.000 |
| Asia session high/low | always_reversal | A d2 | 62 | 0.041 | [-0.271, 0.385] | -3.000 |
| Asia session high/low | always_reversal | A d3 | 62 | 0.041 | [-0.271, 0.385] | -3.000 |
| Asia session high/low | always_reversal | B d1 | 62 | 0.057 | [-0.240, 0.416] | -2.000 |
| Asia session high/low | always_reversal | B d2 | 62 | 0.057 | [-0.240, 0.416] | -2.000 |
| Asia session high/low | always_reversal | B d3 | 62 | 0.057 | [-0.240, 0.416] | -2.000 |
| London session high/low | always_reversal | none d0 | 75 | 0.172 | [-0.063, 0.375] | -1.194 |
| London session high/low | always_reversal | A d1 | 75 | 0.172 | [-0.071, 0.392] | -2.000 |
| London session high/low | always_reversal | A d2 | 75 | 0.196 | [-0.040, 0.408] | -2.000 |
| London session high/low | always_reversal | A d3 | 75 | 0.196 | [-0.040, 0.408] | -2.000 |
| London session high/low | always_reversal | B d1 | 75 | 0.168 | [-0.068, 0.369] | -2.000 |
| London session high/low | always_reversal | B d2 | 75 | 0.168 | [-0.068, 0.369] | -2.000 |
| London session high/low | always_reversal | B d3 | 75 | 0.168 | [-0.068, 0.369] | -2.000 |
| New York session high/low | always_reversal | none d0 | 51 | 0.114 | [-0.176, 0.431] | -1.000 |
| New York session high/low | always_reversal | A d1 | 51 | 0.114 | [-0.199, 0.440] | -2.000 |
| New York session high/low | always_reversal | A d2 | 51 | 0.134 | [-0.158, 0.440] | -1.000 |
| New York session high/low | always_reversal | A d3 | 51 | 0.134 | [-0.158, 0.440] | -1.000 |
| New York session high/low | always_reversal | B d1 | 51 | 0.070 | [-0.243, 0.408] | -2.000 |
| New York session high/low | always_reversal | B d2 | 51 | 0.072 | [-0.243, 0.408] | -2.000 |
| New York session high/low | always_reversal | B d3 | 51 | 0.072 | [-0.243, 0.408] | -2.000 |
| Equal highs/lows | always_reversal | none d0 | 1387 | 0.044 | [0.001, 0.084] | -1.234 |
| Equal highs/lows | always_reversal | A d1 | 1387 | 0.030 | [-0.011, 0.079] | -2.042 |
| Equal highs/lows | always_reversal | A d2 | 1387 | 0.024 | [-0.024, 0.078] | -3.014 |
| Equal highs/lows | always_reversal | A d3 | 1387 | 0.023 | [-0.025, 0.076] | -4.000 |
| Equal highs/lows | always_reversal | B d1 | 1387 | 0.033 | [-0.005, 0.070] | -2.072 |
| Equal highs/lows | always_reversal | B d2 | 1387 | 0.034 | [-0.006, 0.072] | -3.313 |
| Equal highs/lows | always_reversal | B d3 | 1387 | 0.035 | [-0.005, 0.073] | -4.313 |
| Confirmed M15 swing high/low | always_reversal | none d0 | 339 | 0.032 | [-0.063, 0.132] | -1.013 |
| Confirmed M15 swing high/low | always_reversal | A d1 | 339 | 0.032 | [-0.064, 0.129] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | A d2 | 339 | 0.038 | [-0.058, 0.142] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | A d3 | 339 | 0.038 | [-0.058, 0.142] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d1 | 339 | 0.042 | [-0.052, 0.142] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d2 | 339 | 0.042 | [-0.052, 0.142] | -2.000 |
| Confirmed M15 swing high/low | always_reversal | B d3 | 339 | 0.042 | [-0.052, 0.142] | -2.000 |
| Previous completed M15 high/low (control) | always_reversal | none d0 | 7678 | 0.016 | [-0.012, 0.046] | -1.404 |
| Previous completed M15 high/low (control) | always_reversal | A d1 | 7678 | 0.010 | [-0.018, 0.039] | -2.032 |
| Previous completed M15 high/low (control) | always_reversal | A d2 | 7678 | 0.008 | [-0.022, 0.038] | -3.243 |
| Previous completed M15 high/low (control) | always_reversal | A d3 | 7678 | 0.006 | [-0.025, 0.037] | -4.243 |
| Previous completed M15 high/low (control) | always_reversal | B d1 | 7678 | 0.011 | [-0.015, 0.040] | -2.142 |
| Previous completed M15 high/low (control) | always_reversal | B d2 | 7678 | 0.011 | [-0.015, 0.040] | -3.142 |
| Previous completed M15 high/low (control) | always_reversal | B d3 | 7678 | 0.011 | [-0.016, 0.040] | -4.000 |
| Previous month high/low | always_continuation | none d0 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | always_continuation | A d1 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | always_continuation | A d2 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | always_continuation | A d3 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | always_continuation | B d1 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | always_continuation | B d2 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | always_continuation | B d3 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous week high/low | always_continuation | none d0 | 24 | 0.035 | [-0.338, 0.435] | -1.000 |
| Previous week high/low | always_continuation | A d1 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | always_continuation | A d2 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | always_continuation | A d3 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | always_continuation | B d1 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous week high/low | always_continuation | B d2 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous week high/low | always_continuation | B d3 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous day high/low | always_continuation | none d0 | 152 | -0.011 | [-0.180, 0.144] | -1.000 |
| Previous day high/low | always_continuation | A d1 | 152 | -0.011 | [-0.186, 0.156] | -2.000 |
| Previous day high/low | always_continuation | A d2 | 152 | -0.005 | [-0.182, 0.156] | -3.000 |
| Previous day high/low | always_continuation | A d3 | 152 | -0.011 | [-0.196, 0.154] | -4.000 |
| Previous day high/low | always_continuation | B d1 | 152 | -0.023 | [-0.195, 0.133] | -2.000 |
| Previous day high/low | always_continuation | B d2 | 152 | -0.023 | [-0.195, 0.133] | -2.000 |
| Previous day high/low | always_continuation | B d3 | 152 | -0.023 | [-0.195, 0.133] | -2.000 |
| Asia session high/low | always_continuation | none d0 | 62 | -0.077 | [-0.398, 0.214] | -1.000 |
| Asia session high/low | always_continuation | A d1 | 62 | -0.158 | [-0.549, 0.174] | -2.000 |
| Asia session high/low | always_continuation | A d2 | 62 | -0.190 | [-0.610, 0.158] | -3.000 |
| Asia session high/low | always_continuation | A d3 | 62 | -0.190 | [-0.610, 0.158] | -3.000 |
| Asia session high/low | always_continuation | B d1 | 62 | -0.060 | [-0.373, 0.219] | -2.000 |
| Asia session high/low | always_continuation | B d2 | 62 | -0.044 | [-0.347, 0.226] | -1.000 |
| Asia session high/low | always_continuation | B d3 | 62 | -0.044 | [-0.347, 0.226] | -1.000 |
| London session high/low | always_continuation | none d0 | 75 | -0.014 | [-0.232, 0.240] | -1.224 |
| London session high/low | always_continuation | A d1 | 75 | -0.020 | [-0.240, 0.254] | -2.000 |
| London session high/low | always_continuation | A d2 | 75 | -0.034 | [-0.262, 0.246] | -3.000 |
| London session high/low | always_continuation | A d3 | 75 | -0.034 | [-0.262, 0.246] | -3.000 |
| London session high/low | always_continuation | B d1 | 75 | 0.013 | [-0.204, 0.270] | -1.224 |
| London session high/low | always_continuation | B d2 | 75 | 0.013 | [-0.204, 0.270] | -1.224 |
| London session high/low | always_continuation | B d3 | 75 | 0.013 | [-0.204, 0.270] | -1.224 |
| New York session high/low | always_continuation | none d0 | 51 | 0.074 | [-0.262, 0.438] | -1.000 |
| New York session high/low | always_continuation | A d1 | 51 | 0.062 | [-0.302, 0.411] | -2.000 |
| New York session high/low | always_continuation | A d2 | 51 | 0.062 | [-0.302, 0.411] | -2.000 |
| New York session high/low | always_continuation | A d3 | 51 | 0.062 | [-0.302, 0.411] | -2.000 |
| New York session high/low | always_continuation | B d1 | 51 | 0.054 | [-0.280, 0.421] | -2.000 |
| New York session high/low | always_continuation | B d2 | 51 | 0.034 | [-0.303, 0.409] | -3.000 |
| New York session high/low | always_continuation | B d3 | 51 | 0.034 | [-0.303, 0.409] | -3.000 |
| Equal highs/lows | always_continuation | none d0 | 1387 | 0.028 | [-0.018, 0.085] | -1.005 |
| Equal highs/lows | always_continuation | A d1 | 1387 | 0.005 | [-0.052, 0.068] | -2.041 |
| Equal highs/lows | always_continuation | A d2 | 1387 | 0.000 | [-0.054, 0.063] | -3.000 |
| Equal highs/lows | always_continuation | A d3 | 1387 | -0.003 | [-0.055, 0.059] | -4.000 |
| Equal highs/lows | always_continuation | B d1 | 1387 | 0.014 | [-0.030, 0.074] | -2.028 |
| Equal highs/lows | always_continuation | B d2 | 1387 | 0.016 | [-0.027, 0.077] | -3.000 |
| Equal highs/lows | always_continuation | B d3 | 1387 | 0.017 | [-0.027, 0.077] | -4.000 |
| Confirmed M15 swing high/low | always_continuation | none d0 | 339 | -0.007 | [-0.064, 0.052] | -1.000 |
| Confirmed M15 swing high/low | always_continuation | A d1 | 339 | -0.026 | [-0.087, 0.040] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | A d2 | 339 | -0.026 | [-0.089, 0.040] | -3.000 |
| Confirmed M15 swing high/low | always_continuation | A d3 | 339 | -0.029 | [-0.095, 0.039] | -4.000 |
| Confirmed M15 swing high/low | always_continuation | B d1 | 339 | -0.004 | [-0.056, 0.052] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | B d2 | 339 | -0.001 | [-0.052, 0.054] | -2.000 |
| Confirmed M15 swing high/low | always_continuation | B d3 | 339 | -0.001 | [-0.052, 0.054] | -2.000 |
| Previous completed M15 high/low (control) | always_continuation | none d0 | 7678 | 0.038 | [0.004, 0.076] | -1.328 |
| Previous completed M15 high/low (control) | always_continuation | A d1 | 7678 | 0.034 | [0.002, 0.070] | -2.004 |
| Previous completed M15 high/low (control) | always_continuation | A d2 | 7678 | 0.033 | [0.002, 0.067] | -3.067 |
| Previous completed M15 high/low (control) | always_continuation | A d3 | 7678 | 0.031 | [0.001, 0.064] | -4.067 |
| Previous completed M15 high/low (control) | always_continuation | B d1 | 7678 | 0.033 | [0.002, 0.069] | -2.122 |
| Previous completed M15 high/low (control) | always_continuation | B d2 | 7678 | 0.033 | [0.002, 0.069] | -3.083 |
| Previous completed M15 high/low (control) | always_continuation | B d3 | 7678 | 0.033 | [0.002, 0.069] | -4.000 |
| Previous month high/low | switch_3 | none d0 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | A d1 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | A d2 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | A d3 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | B d1 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | B d2 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_3 | B d3 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous week high/low | switch_3 | none d0 | 23 | 0.474 | [0.017, 0.931] | -1.000 |
| Previous week high/low | switch_3 | A d1 | 23 | 0.431 | [-0.033, 0.905] | -2.000 |
| Previous week high/low | switch_3 | A d2 | 23 | 0.431 | [-0.033, 0.905] | -2.000 |
| Previous week high/low | switch_3 | A d3 | 23 | 0.431 | [-0.033, 0.905] | -2.000 |
| Previous week high/low | switch_3 | B d1 | 23 | 0.518 | [0.047, 0.966] | -1.000 |
| Previous week high/low | switch_3 | B d2 | 23 | 0.518 | [0.047, 0.966] | -1.000 |
| Previous week high/low | switch_3 | B d3 | 23 | 0.518 | [0.047, 0.966] | -1.000 |
| Previous day high/low | switch_3 | none d0 | 151 | 0.051 | [-0.108, 0.223] | -1.027 |
| Previous day high/low | switch_3 | A d1 | 151 | 0.079 | [-0.064, 0.241] | -2.000 |
| Previous day high/low | switch_3 | A d2 | 151 | 0.072 | [-0.075, 0.237] | -3.000 |
| Previous day high/low | switch_3 | A d3 | 151 | 0.079 | [-0.064, 0.241] | -2.000 |
| Previous day high/low | switch_3 | B d1 | 151 | 0.063 | [-0.108, 0.247] | -2.000 |
| Previous day high/low | switch_3 | B d2 | 151 | 0.063 | [-0.108, 0.247] | -2.000 |
| Previous day high/low | switch_3 | B d3 | 151 | 0.063 | [-0.108, 0.247] | -2.000 |
| Asia session high/low | switch_3 | none d0 | 62 | -0.019 | [-0.250, 0.210] | -1.000 |
| Asia session high/low | switch_3 | A d1 | 62 | -0.018 | [-0.258, 0.219] | -2.000 |
| Asia session high/low | switch_3 | A d2 | 62 | -0.034 | [-0.288, 0.207] | -3.000 |
| Asia session high/low | switch_3 | A d3 | 62 | -0.034 | [-0.288, 0.207] | -3.000 |
| Asia session high/low | switch_3 | B d1 | 62 | -0.035 | [-0.298, 0.218] | -2.000 |
| Asia session high/low | switch_3 | B d2 | 62 | -0.051 | [-0.327, 0.211] | -3.007 |
| Asia session high/low | switch_3 | B d3 | 62 | -0.051 | [-0.327, 0.211] | -3.007 |
| London session high/low | switch_3 | none d0 | 74 | 0.048 | [-0.165, 0.276] | -1.199 |
| London session high/low | switch_3 | A d1 | 74 | 0.069 | [-0.145, 0.292] | -2.000 |
| London session high/low | switch_3 | A d2 | 74 | 0.069 | [-0.145, 0.292] | -2.000 |
| London session high/low | switch_3 | A d3 | 74 | 0.069 | [-0.145, 0.292] | -2.000 |
| London session high/low | switch_3 | B d1 | 74 | 0.048 | [-0.174, 0.284] | -2.000 |
| London session high/low | switch_3 | B d2 | 74 | 0.048 | [-0.174, 0.284] | -2.000 |
| London session high/low | switch_3 | B d3 | 74 | 0.048 | [-0.174, 0.284] | -2.000 |
| New York session high/low | switch_3 | none d0 | 50 | 0.327 | [0.050, 0.643] | -1.000 |
| New York session high/low | switch_3 | A d1 | 50 | 0.327 | [0.018, 0.646] | -2.000 |
| New York session high/low | switch_3 | A d2 | 50 | 0.347 | [0.072, 0.649] | -1.000 |
| New York session high/low | switch_3 | A d3 | 50 | 0.347 | [0.072, 0.649] | -1.000 |
| New York session high/low | switch_3 | B d1 | 50 | 0.306 | [-0.001, 0.636] | -2.000 |
| New York session high/low | switch_3 | B d2 | 50 | 0.306 | [-0.001, 0.636] | -2.000 |
| New York session high/low | switch_3 | B d3 | 50 | 0.306 | [-0.001, 0.636] | -2.000 |
| Equal highs/lows | switch_3 | none d0 | 1378 | 0.059 | [0.003, 0.107] | -1.206 |
| Equal highs/lows | switch_3 | A d1 | 1378 | 0.042 | [-0.007, 0.079] | -2.041 |
| Equal highs/lows | switch_3 | A d2 | 1378 | 0.037 | [-0.008, 0.073] | -3.000 |
| Equal highs/lows | switch_3 | A d3 | 1378 | 0.034 | [-0.010, 0.071] | -4.000 |
| Equal highs/lows | switch_3 | B d1 | 1378 | 0.046 | [-0.004, 0.091] | -2.000 |
| Equal highs/lows | switch_3 | B d2 | 1378 | 0.047 | [-0.004, 0.094] | -3.264 |
| Equal highs/lows | switch_3 | B d3 | 1378 | 0.046 | [-0.006, 0.092] | -4.264 |
| Confirmed M15 swing high/low | switch_3 | none d0 | 331 | 0.113 | [0.009, 0.233] | -1.000 |
| Confirmed M15 swing high/low | switch_3 | A d1 | 331 | 0.112 | [0.005, 0.238] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | A d2 | 331 | 0.115 | [0.006, 0.243] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | A d3 | 331 | 0.115 | [0.006, 0.243] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d1 | 331 | 0.124 | [0.017, 0.244] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d2 | 331 | 0.124 | [0.017, 0.244] | -2.000 |
| Confirmed M15 swing high/low | switch_3 | B d3 | 331 | 0.124 | [0.017, 0.244] | -2.000 |
| Previous completed M15 high/low (control) | switch_3 | none d0 | 7621 | 0.064 | [0.020, 0.114] | -1.349 |
| Previous completed M15 high/low (control) | switch_3 | A d1 | 7621 | 0.057 | [0.016, 0.100] | -2.006 |
| Previous completed M15 high/low (control) | switch_3 | A d2 | 7621 | 0.055 | [0.014, 0.098] | -3.503 |
| Previous completed M15 high/low (control) | switch_3 | A d3 | 7621 | 0.053 | [0.013, 0.095] | -4.503 |
| Previous completed M15 high/low (control) | switch_3 | B d1 | 7621 | 0.058 | [0.019, 0.106] | -2.028 |
| Previous completed M15 high/low (control) | switch_3 | B d2 | 7621 | 0.058 | [0.018, 0.105] | -3.007 |
| Previous completed M15 high/low (control) | switch_3 | B d3 | 7621 | 0.058 | [0.018, 0.105] | -4.000 |
| Previous month high/low | switch_5 | none d0 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | A d1 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | A d2 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | A d3 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | B d1 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | B d2 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous month high/low | switch_5 | B d3 | 9 | 0.871 | [-0.092, 1.559] | -1.000 |
| Previous week high/low | switch_5 | none d0 | 23 | 0.502 | [0.055, 0.942] | -1.000 |
| Previous week high/low | switch_5 | A d1 | 23 | 0.458 | [0.007, 0.924] | -2.000 |
| Previous week high/low | switch_5 | A d2 | 23 | 0.458 | [0.007, 0.924] | -2.000 |
| Previous week high/low | switch_5 | A d3 | 23 | 0.458 | [0.007, 0.924] | -2.000 |
| Previous week high/low | switch_5 | B d1 | 23 | 0.545 | [0.092, 0.974] | -1.000 |
| Previous week high/low | switch_5 | B d2 | 23 | 0.545 | [0.092, 0.974] | -1.000 |
| Previous week high/low | switch_5 | B d3 | 23 | 0.545 | [0.092, 0.974] | -1.000 |
| Previous day high/low | switch_5 | none d0 | 152 | 0.072 | [-0.075, 0.224] | -1.027 |
| Previous day high/low | switch_5 | A d1 | 152 | 0.099 | [-0.035, 0.238] | -2.000 |
| Previous day high/low | switch_5 | A d2 | 152 | 0.093 | [-0.047, 0.235] | -3.000 |
| Previous day high/low | switch_5 | A d3 | 152 | 0.099 | [-0.035, 0.238] | -2.000 |
| Previous day high/low | switch_5 | B d1 | 152 | 0.084 | [-0.066, 0.248] | -2.000 |
| Previous day high/low | switch_5 | B d2 | 152 | 0.084 | [-0.066, 0.248] | -2.000 |
| Previous day high/low | switch_5 | B d3 | 152 | 0.084 | [-0.066, 0.248] | -2.000 |
| Asia session high/low | switch_5 | none d0 | 62 | 0.053 | [-0.147, 0.257] | -1.000 |
| Asia session high/low | switch_5 | A d1 | 62 | 0.037 | [-0.181, 0.259] | -2.000 |
| Asia session high/low | switch_5 | A d2 | 62 | 0.005 | [-0.253, 0.239] | -3.000 |
| Asia session high/low | switch_5 | A d3 | 62 | 0.035 | [-0.182, 0.256] | -3.000 |
| Asia session high/low | switch_5 | B d1 | 62 | 0.037 | [-0.185, 0.255] | -2.000 |
| Asia session high/low | switch_5 | B d2 | 62 | 0.021 | [-0.207, 0.244] | -3.007 |
| Asia session high/low | switch_5 | B d3 | 62 | 0.021 | [-0.207, 0.244] | -3.007 |
| London session high/low | switch_5 | none d0 | 74 | 0.040 | [-0.168, 0.262] | -1.199 |
| London session high/low | switch_5 | A d1 | 74 | 0.060 | [-0.146, 0.279] | -2.000 |
| London session high/low | switch_5 | A d2 | 74 | 0.060 | [-0.146, 0.279] | -2.000 |
| London session high/low | switch_5 | A d3 | 74 | 0.060 | [-0.146, 0.279] | -2.000 |
| London session high/low | switch_5 | B d1 | 74 | 0.040 | [-0.174, 0.266] | -2.000 |
| London session high/low | switch_5 | B d2 | 74 | 0.040 | [-0.174, 0.266] | -2.000 |
| London session high/low | switch_5 | B d3 | 74 | 0.040 | [-0.174, 0.266] | -2.000 |
| New York session high/low | switch_5 | none d0 | 50 | 0.284 | [-0.038, 0.639] | -1.000 |
| New York session high/low | switch_5 | A d1 | 50 | 0.284 | [-0.053, 0.645] | -2.000 |
| New York session high/low | switch_5 | A d2 | 50 | 0.304 | [-0.013, 0.645] | -1.000 |
| New York session high/low | switch_5 | A d3 | 50 | 0.304 | [-0.013, 0.645] | -1.000 |
| New York session high/low | switch_5 | B d1 | 50 | 0.264 | [-0.083, 0.636] | -2.000 |
| New York session high/low | switch_5 | B d2 | 50 | 0.264 | [-0.083, 0.636] | -2.000 |
| New York session high/low | switch_5 | B d3 | 50 | 0.264 | [-0.083, 0.636] | -2.000 |
| Equal highs/lows | switch_5 | none d0 | 1381 | 0.082 | [0.015, 0.137] | -1.206 |
| Equal highs/lows | switch_5 | A d1 | 1381 | 0.066 | [0.011, 0.108] | -2.041 |
| Equal highs/lows | switch_5 | A d2 | 1381 | 0.060 | [0.010, 0.100] | -3.000 |
| Equal highs/lows | switch_5 | A d3 | 1381 | 0.057 | [0.009, 0.096] | -4.000 |
| Equal highs/lows | switch_5 | B d1 | 1381 | 0.068 | [0.008, 0.119] | -2.000 |
| Equal highs/lows | switch_5 | B d2 | 1381 | 0.069 | [0.009, 0.119] | -3.264 |
| Equal highs/lows | switch_5 | B d3 | 1381 | 0.068 | [0.009, 0.119] | -4.264 |
| Confirmed M15 swing high/low | switch_5 | none d0 | 333 | 0.137 | [0.027, 0.257] | -1.000 |
| Confirmed M15 swing high/low | switch_5 | A d1 | 333 | 0.143 | [0.032, 0.271] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | A d2 | 333 | 0.146 | [0.034, 0.274] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | A d3 | 333 | 0.146 | [0.034, 0.274] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d1 | 333 | 0.148 | [0.039, 0.269] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d2 | 333 | 0.148 | [0.039, 0.269] | -2.000 |
| Confirmed M15 swing high/low | switch_5 | B d3 | 333 | 0.148 | [0.039, 0.269] | -2.000 |
| Previous completed M15 high/low (control) | switch_5 | none d0 | 7638 | 0.070 | [0.025, 0.123] | -1.349 |
| Previous completed M15 high/low (control) | switch_5 | A d1 | 7638 | 0.062 | [0.020, 0.107] | -2.006 |
| Previous completed M15 high/low (control) | switch_5 | A d2 | 7638 | 0.061 | [0.019, 0.105] | -3.503 |
| Previous completed M15 high/low (control) | switch_5 | A d3 | 7638 | 0.059 | [0.018, 0.102] | -4.503 |
| Previous completed M15 high/low (control) | switch_5 | B d1 | 7638 | 0.065 | [0.024, 0.112] | -2.028 |
| Previous completed M15 high/low (control) | switch_5 | B d2 | 7638 | 0.065 | [0.024, 0.112] | -3.000 |
| Previous completed M15 high/low (control) | switch_5 | B d3 | 7638 | 0.065 | [0.024, 0.113] | -4.000 |
| Previous month high/low | trend_breakout | none d0 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | trend_breakout | A d1 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | trend_breakout | A d2 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | trend_breakout | A d3 | 9 | 0.546 | [-0.999, 1.478] | -2.000 |
| Previous month high/low | trend_breakout | B d1 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | trend_breakout | B d2 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous month high/low | trend_breakout | B d3 | 9 | 0.657 | [-0.622, 1.480] | -1.000 |
| Previous week high/low | trend_breakout | none d0 | 24 | 0.035 | [-0.338, 0.435] | -1.000 |
| Previous week high/low | trend_breakout | A d1 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | trend_breakout | A d2 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | trend_breakout | A d3 | 24 | 0.035 | [-0.395, 0.466] | -2.000 |
| Previous week high/low | trend_breakout | B d1 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous week high/low | trend_breakout | B d2 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous week high/low | trend_breakout | B d3 | 24 | 0.077 | [-0.325, 0.471] | -2.000 |
| Previous day high/low | trend_breakout | none d0 | 124 | -0.008 | [-0.211, 0.191] | -1.000 |
| Previous day high/low | trend_breakout | A d1 | 124 | -0.000 | [-0.201, 0.205] | -2.000 |
| Previous day high/low | trend_breakout | A d2 | 124 | -0.000 | [-0.197, 0.198] | -3.000 |
| Previous day high/low | trend_breakout | A d3 | 124 | -0.008 | [-0.214, 0.193] | -4.000 |
| Previous day high/low | trend_breakout | B d1 | 124 | -0.031 | [-0.242, 0.165] | -2.000 |
| Previous day high/low | trend_breakout | B d2 | 124 | -0.031 | [-0.242, 0.165] | -2.000 |
| Previous day high/low | trend_breakout | B d3 | 124 | -0.031 | [-0.242, 0.165] | -2.000 |
| Asia session high/low | trend_breakout | none d0 | 39 | -0.255 | [-0.588, 0.097] | -1.000 |
| Asia session high/low | trend_breakout | A d1 | 39 | -0.332 | [-0.739, 0.051] | -2.000 |
| Asia session high/low | trend_breakout | A d2 | 39 | -0.383 | [-0.836, 0.025] | -3.000 |
| Asia session high/low | trend_breakout | A d3 | 39 | -0.383 | [-0.836, 0.025] | -3.000 |
| Asia session high/low | trend_breakout | B d1 | 39 | -0.227 | [-0.546, 0.088] | -2.000 |
| Asia session high/low | trend_breakout | B d2 | 39 | -0.201 | [-0.527, 0.131] | -1.000 |
| Asia session high/low | trend_breakout | B d3 | 39 | -0.201 | [-0.527, 0.131] | -1.000 |
| London session high/low | trend_breakout | none d0 | 63 | 0.069 | [-0.174, 0.350] | -1.224 |
| London session high/low | trend_breakout | A d1 | 63 | 0.077 | [-0.175, 0.367] | -1.483 |
| London session high/low | trend_breakout | A d2 | 63 | 0.077 | [-0.175, 0.367] | -1.483 |
| London session high/low | trend_breakout | A d3 | 63 | 0.077 | [-0.175, 0.367] | -1.483 |
| London session high/low | trend_breakout | B d1 | 63 | 0.069 | [-0.173, 0.351] | -1.224 |
| London session high/low | trend_breakout | B d2 | 63 | 0.069 | [-0.173, 0.351] | -1.224 |
| London session high/low | trend_breakout | B d3 | 63 | 0.069 | [-0.173, 0.351] | -1.224 |
| New York session high/low | trend_breakout | none d0 | 46 | 0.105 | [-0.242, 0.447] | -1.000 |
| New York session high/low | trend_breakout | A d1 | 46 | 0.122 | [-0.216, 0.433] | -2.000 |
| New York session high/low | trend_breakout | A d2 | 46 | 0.122 | [-0.216, 0.433] | -2.000 |
| New York session high/low | trend_breakout | A d3 | 46 | 0.122 | [-0.216, 0.433] | -2.000 |
| New York session high/low | trend_breakout | B d1 | 46 | 0.084 | [-0.260, 0.431] | -2.000 |
| New York session high/low | trend_breakout | B d2 | 46 | 0.062 | [-0.283, 0.415] | -3.000 |
| New York session high/low | trend_breakout | B d3 | 46 | 0.062 | [-0.283, 0.415] | -3.000 |
| Equal highs/lows | trend_breakout | none d0 | 624 | 0.070 | [-0.115, 0.228] | -1.003 |
| Equal highs/lows | trend_breakout | A d1 | 624 | 0.057 | [-0.152, 0.220] | -2.034 |
| Equal highs/lows | trend_breakout | A d2 | 624 | 0.049 | [-0.152, 0.206] | -3.000 |
| Equal highs/lows | trend_breakout | A d3 | 624 | 0.049 | [-0.152, 0.206] | -4.000 |
| Equal highs/lows | trend_breakout | B d1 | 624 | 0.051 | [-0.117, 0.197] | -2.028 |
| Equal highs/lows | trend_breakout | B d2 | 624 | 0.053 | [-0.115, 0.198] | -3.000 |
| Equal highs/lows | trend_breakout | B d3 | 624 | 0.053 | [-0.115, 0.198] | -4.000 |
| Confirmed M15 swing high/low | trend_breakout | none d0 | 149 | 0.065 | [-0.092, 0.232] | -1.000 |
| Confirmed M15 swing high/low | trend_breakout | A d1 | 149 | 0.043 | [-0.106, 0.196] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | A d2 | 149 | 0.043 | [-0.106, 0.196] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | A d3 | 149 | 0.043 | [-0.106, 0.196] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d1 | 149 | 0.067 | [-0.100, 0.237] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d2 | 149 | 0.074 | [-0.087, 0.247] | -2.000 |
| Confirmed M15 swing high/low | trend_breakout | B d3 | 149 | 0.074 | [-0.087, 0.247] | -2.000 |
| Previous completed M15 high/low (control) | trend_breakout | none d0 | 3086 | 0.070 | [-0.016, 0.168] | -1.083 |
| Previous completed M15 high/low (control) | trend_breakout | A d1 | 3086 | 0.061 | [-0.021, 0.153] | -2.000 |
| Previous completed M15 high/low (control) | trend_breakout | A d2 | 3086 | 0.058 | [-0.020, 0.146] | -3.000 |
| Previous completed M15 high/low (control) | trend_breakout | A d3 | 3086 | 0.057 | [-0.021, 0.145] | -4.000 |
| Previous completed M15 high/low (control) | trend_breakout | B d1 | 3086 | 0.065 | [-0.017, 0.162] | -2.083 |
| Previous completed M15 high/low (control) | trend_breakout | B d2 | 3086 | 0.064 | [-0.017, 0.160] | -3.083 |
| Previous completed M15 high/low (control) | trend_breakout | B d3 | 3086 | 0.064 | [-0.017, 0.161] | -3.083 |
| Previous month high/low | trend_pullback | none d0 | 9 | 0.753 | [-0.500, 1.660] | -1.000 |
| Previous month high/low | trend_pullback | A d1 | 9 | 0.642 | [-0.920, 1.644] | -2.000 |
| Previous month high/low | trend_pullback | A d2 | 9 | 0.642 | [-0.920, 1.644] | -2.000 |
| Previous month high/low | trend_pullback | A d3 | 9 | 0.642 | [-0.920, 1.644] | -2.000 |
| Previous month high/low | trend_pullback | B d1 | 9 | 0.753 | [-0.500, 1.660] | -1.000 |
| Previous month high/low | trend_pullback | B d2 | 9 | 0.753 | [-0.500, 1.660] | -1.000 |
| Previous month high/low | trend_pullback | B d3 | 9 | 0.753 | [-0.500, 1.660] | -1.000 |
| Previous week high/low | trend_pullback | none d0 | 17 | 0.030 | [-0.450, 0.678] | -1.000 |
| Previous week high/low | trend_pullback | A d1 | 17 | 0.030 | [-0.517, 0.728] | -2.000 |
| Previous week high/low | trend_pullback | A d2 | 17 | 0.030 | [-0.517, 0.728] | -2.000 |
| Previous week high/low | trend_pullback | A d3 | 17 | 0.030 | [-0.517, 0.728] | -2.000 |
| Previous week high/low | trend_pullback | B d1 | 17 | -0.029 | [-0.521, 0.655] | -2.000 |
| Previous week high/low | trend_pullback | B d2 | 17 | -0.029 | [-0.521, 0.655] | -2.000 |
| Previous week high/low | trend_pullback | B d3 | 17 | -0.029 | [-0.521, 0.655] | -2.000 |
| Previous day high/low | trend_pullback | none d0 | 104 | -0.027 | [-0.232, 0.176] | -1.000 |
| Previous day high/low | trend_pullback | A d1 | 104 | -0.017 | [-0.240, 0.182] | -2.000 |
| Previous day high/low | trend_pullback | A d2 | 104 | -0.017 | [-0.242, 0.183] | -3.000 |
| Previous day high/low | trend_pullback | A d3 | 104 | -0.027 | [-0.268, 0.182] | -4.000 |
| Previous day high/low | trend_pullback | B d1 | 104 | -0.029 | [-0.208, 0.163] | -2.000 |
| Previous day high/low | trend_pullback | B d2 | 104 | -0.029 | [-0.208, 0.163] | -2.000 |
| Previous day high/low | trend_pullback | B d3 | 104 | -0.029 | [-0.208, 0.163] | -2.000 |
| Asia session high/low | trend_pullback | none d0 | 39 | -0.163 | [-0.557, 0.261] | -1.000 |
| Asia session high/low | trend_pullback | A d1 | 39 | -0.240 | [-0.691, 0.220] | -2.000 |
| Asia session high/low | trend_pullback | A d2 | 39 | -0.291 | [-0.803, 0.204] | -3.000 |
| Asia session high/low | trend_pullback | A d3 | 39 | -0.291 | [-0.803, 0.204] | -3.000 |
| Asia session high/low | trend_pullback | B d1 | 39 | -0.111 | [-0.481, 0.280] | -1.000 |
| Asia session high/low | trend_pullback | B d2 | 39 | -0.111 | [-0.481, 0.280] | -1.000 |
| Asia session high/low | trend_pullback | B d3 | 39 | -0.111 | [-0.481, 0.280] | -1.000 |
| London session high/low | trend_pullback | none d0 | 59 | 0.061 | [-0.168, 0.328] | -1.223 |
| London session high/low | trend_pullback | A d1 | 59 | 0.095 | [-0.136, 0.354] | -1.223 |
| London session high/low | trend_pullback | A d2 | 59 | 0.095 | [-0.136, 0.354] | -1.223 |
| London session high/low | trend_pullback | A d3 | 59 | 0.095 | [-0.136, 0.354] | -1.223 |
| London session high/low | trend_pullback | B d1 | 59 | 0.064 | [-0.163, 0.331] | -1.223 |
| London session high/low | trend_pullback | B d2 | 59 | 0.064 | [-0.163, 0.331] | -1.223 |
| London session high/low | trend_pullback | B d3 | 59 | 0.064 | [-0.163, 0.331] | -1.223 |
| New York session high/low | trend_pullback | none d0 | 43 | 0.077 | [-0.273, 0.444] | -1.000 |
| New York session high/low | trend_pullback | A d1 | 43 | 0.049 | [-0.279, 0.380] | -2.000 |
| New York session high/low | trend_pullback | A d2 | 43 | 0.049 | [-0.279, 0.380] | -2.000 |
| New York session high/low | trend_pullback | A d3 | 43 | 0.049 | [-0.279, 0.380] | -2.000 |
| New York session high/low | trend_pullback | B d1 | 43 | 0.054 | [-0.283, 0.417] | -2.000 |
| New York session high/low | trend_pullback | B d2 | 43 | 0.031 | [-0.318, 0.396] | -3.000 |
| New York session high/low | trend_pullback | B d3 | 43 | 0.031 | [-0.318, 0.396] | -3.000 |
| Equal highs/lows | trend_pullback | none d0 | 542 | 0.061 | [-0.099, 0.211] | -1.003 |
| Equal highs/lows | trend_pullback | A d1 | 542 | 0.051 | [-0.123, 0.202] | -2.034 |
| Equal highs/lows | trend_pullback | A d2 | 542 | 0.047 | [-0.118, 0.193] | -3.000 |
| Equal highs/lows | trend_pullback | A d3 | 542 | 0.051 | [-0.116, 0.198] | -4.000 |
| Equal highs/lows | trend_pullback | B d1 | 542 | 0.049 | [-0.096, 0.192] | -2.000 |
| Equal highs/lows | trend_pullback | B d2 | 542 | 0.048 | [-0.094, 0.190] | -3.000 |
| Equal highs/lows | trend_pullback | B d3 | 542 | 0.048 | [-0.094, 0.190] | -4.000 |
| Confirmed M15 swing high/low | trend_pullback | none d0 | 134 | 0.043 | [-0.124, 0.213] | -1.000 |
| Confirmed M15 swing high/low | trend_pullback | A d1 | 134 | 0.018 | [-0.147, 0.184] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | A d2 | 134 | 0.018 | [-0.147, 0.184] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | A d3 | 134 | 0.018 | [-0.147, 0.184] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | B d1 | 134 | 0.044 | [-0.128, 0.221] | -2.000 |
| Confirmed M15 swing high/low | trend_pullback | B d2 | 134 | 0.044 | [-0.124, 0.221] | -3.000 |
| Confirmed M15 swing high/low | trend_pullback | B d3 | 134 | 0.044 | [-0.124, 0.221] | -3.000 |
| Previous completed M15 high/low (control) | trend_pullback | none d0 | 2812 | 0.083 | [-0.003, 0.186] | -1.081 |
| Previous completed M15 high/low (control) | trend_pullback | A d1 | 2812 | 0.076 | [-0.008, 0.175] | -2.000 |
| Previous completed M15 high/low (control) | trend_pullback | A d2 | 2812 | 0.075 | [-0.008, 0.170] | -3.000 |
| Previous completed M15 high/low (control) | trend_pullback | A d3 | 2812 | 0.074 | [-0.009, 0.168] | -4.000 |
| Previous completed M15 high/low (control) | trend_pullback | B d1 | 2812 | 0.077 | [-0.005, 0.175] | -2.081 |
| Previous completed M15 high/low (control) | trend_pullback | B d2 | 2812 | 0.076 | [-0.006, 0.176] | -3.081 |
| Previous completed M15 high/low (control) | trend_pullback | B d3 | 2812 | 0.076 | [-0.006, 0.176] | -4.000 |

Expectancy differences against M15 control, weekly-block confidence intervals and Holm-adjusted p-values are in `expectancy_comparisons_vs_control` in results.json. Full comparisons include all tested target and pyramid settings.

## Flag analysis and quarter stability

The reference below is switch-3, 2R target, no recovery and no pyramiding. The structured `by_flag` table contains every flag across every mode/target/recovery/pyramid scenario.

| Flag/value | Filled chains | Expectancy R | 95% weekly-block CI | Profitable quarters |
|---|---:|---:|---:|---:|
| sweep_close_back_inside_3=false | 2839 | 0.157 | [0.095, 0.221] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_3=true | 6860 | 0.030 | [-0.002, 0.069] | 2026-Q1, 2026-Q2, 2026-Q4 |
| sweep_close_back_inside_5=false | 2294 | 0.228 | [0.150, 0.310] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| sweep_close_back_inside_5=true | 7405 | 0.017 | [-0.013, 0.055] | 2026-Q1, 2026-Q4 |
| structure_shift=false | 2087 | 0.148 | [0.088, 0.207] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| structure_shift=true | 7612 | 0.045 | [0.006, 0.095] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| wick_ratio_bin=high | 1316 | 0.022 | [-0.043, 0.084] | 2025-Q4, 2026-Q1 |
| wick_ratio_bin=low | 5001 | 0.086 | [0.042, 0.128] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| wick_ratio_bin=mid | 3382 | 0.056 | [-0.001, 0.124] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| displacement_bin=0-100 | 9167 | 0.064 | [0.025, 0.111] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| displacement_bin=100-250 | 470 | 0.131 | [0.008, 0.221] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3 |
| displacement_bin=250-500 | 62 | 0.094 | [-0.430, 0.439] | 2026-Q1, 2026-Q2 |
| atr_regime=high | 2628 | 0.099 | [0.024, 0.149] | 2026-Q1, 2026-Q3, 2026-Q4 |
| atr_regime=low | 2760 | 0.055 | [0.001, 0.126] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=mid | 2734 | 0.077 | [0.020, 0.142] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| atr_regime=unavailable_first_quarter | 1577 | 0.019 | [-0.018, 0.070] | 2025-Q4 |
| trend_alignment=counter_trend | 3677 | 0.071 | [0.010, 0.146] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| trend_alignment=mixed | 2026 | 0.085 | [0.036, 0.141] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| trend_alignment=with_trend | 3996 | 0.055 | [0.010, 0.106] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| breakout_direction=down | 4636 | 0.052 | [-0.002, 0.109] | 2025-Q4, 2026-Q1, 2026-Q3 |
| breakout_direction=up | 5063 | 0.081 | [0.019, 0.164] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=asia | 715 | 0.111 | [0.032, 0.213] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| session=asia+london+new_york | 636 | 0.104 | [0.009, 0.201] | 2026-Q1, 2026-Q2, 2026-Q4 |
| session=asia+new_york | 2000 | 0.034 | [-0.022, 0.092] | 2025-Q4, 2026-Q1, 2026-Q3, 2026-Q4 |
| session=london | 2117 | 0.079 | [0.025, 0.138] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| session=london+new_york | 1111 | 0.059 | [-0.006, 0.132] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q4 |
| session=off_session | 3120 | 0.065 | [0.010, 0.123] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=high | 2955 | 0.067 | [0.021, 0.122] | 2025-Q4, 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=low | 2704 | 0.061 | [0.003, 0.118] | 2025-Q4, 2026-Q1, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=normal | 4019 | 0.072 | [0.024, 0.123] | 2026-Q1, 2026-Q2, 2026-Q3, 2026-Q4 |
| relative_tick_volume_bin=unavailable | 21 | -0.025 | [-0.025, -0.025] | none |

Flag setups profitable in only one or two quarters with at least 20 chains (quarterly chain expectancy shown):

| Flag/value | Filled chains | Expectancy R | Profitable quarters | Quarter-by-quarter expectancy (R; chains) |
|---|---:|---:|---|---|
| sweep_close_back_inside_5=true | 7405 | 0.017 | 2026-Q1, 2026-Q4 | 2025-Q4: -0.011 (1176); 2026-Q1: 0.057 (1618); 2026-Q2: -0.002 (1662); 2026-Q3: -0.015 (1626); 2026-Q4: 0.058 (1323) |
| wick_ratio_bin=high | 1316 | 0.022 | 2025-Q4, 2026-Q1 | 2025-Q4: 0.004 (242); 2026-Q1: 0.139 (308); 2026-Q2: -0.045 (272); 2026-Q3: -0.000 (266); 2026-Q4: -0.012 (228) |
| displacement_bin=250-500 | 62 | 0.094 | 2026-Q1, 2026-Q2 | 2025-Q4: -0.502 (2); 2026-Q1: 0.196 (49); 2026-Q2: 0.298 (6); 2026-Q3: -0.793 (2); 2026-Q4: -1.000 (3) |
| atr_regime=unavailable_first_quarter | 1577 | 0.019 | 2025-Q4 | 2025-Q4: 0.019 (1577) |

## Risk by recovery depth

| Scenario | Chains | Expectancy R | Worst chain R | 95th pct loss R | 99th pct loss R | Max DD R | Max concurrent recovery orders |
|---|---:|---:|---:|---:|---:|---:|---:|
| switch_3 / TP 1000 / A d1 / RT 500 | 9699 | 0.060 | -2.041 | 1.000 | 2.000 | 70.347 | 43 |
| switch_3 / TP 1000 / A d2 / RT 500 | 9699 | 0.058 | -3.503 | 1.000 | 2.000 | 80.571 | 43 |
| switch_3 / TP 1000 / A d3 / RT 500 | 9699 | 0.056 | -4.503 | 1.000 | 2.000 | 91.024 | 43 |
| switch_3 / TP 1000 / B d1 / RT 500 | 9699 | 0.061 | -2.028 | 1.000 | 2.000 | 62.564 | 33 |
| switch_3 / TP 1000 / B d2 / RT 500 | 9699 | 0.061 | -3.264 | 1.000 | 2.000 | 62.564 | 38 |
| switch_3 / TP 1000 / B d3 / RT 500 | 9699 | 0.061 | -4.264 | 1.000 | 2.000 | 62.564 | 38 |
| switch_3 / TP 1000 / none d0 / RT — | 9699 | 0.067 | -1.349 | 1.000 | 1.000 | 69.564 | 0 |

## Pyramiding on/off comparison

Every add is an equal-size independent 1R leg, first triggered at +500 pips and then every +100 pips while the primary remains open. This comparison shows the no-recovery 2R scenario by mode; the complete paired grid is in `comparative_tables.pyramiding_comparison`.

| Mode | Chains off/on | Expectancy off/on (R) | Change (R) | Worst chain loss off/on (R) | Max drawdown off/on (R) |
|---|---:|---:|---:|---:|---:|

## Walk-forward and chronological 70/30 validation

The quarterly tables in `by_level_type` and `by_flag` report each calendar quarter separately. ATR tercile boundaries are fitted only on bars from earlier quarters; all stop, target, recovery, cooldown and entry thresholds remain fixed. The 70/30 split is chronological and removes events within 48 hours of its boundary.

| Quarter | Event count |
|---|---:|
| 2025-Q4 | 2500 |
| 2026-Q1 | 3205 |
| 2026-Q2 | 4069 |
| 2026-Q3 | 4509 |
| 2026-Q4 | 3097 |

## Equity curves

Persisted curve points for the best three development-selected configurations and both always-reversal/always-continuation baselines are in `charts.json` under `equity_curves`; the Experiments Lab renders those points directly.

## Dollar performance — trend pullback, 1,000-pip target, no pyramiding/recovery

Dollar values are historical simulations, not live results. Risk is fixed per filled leg; modeled cost scenarios subtract recorded spread and assumed slippage. Commission and swap are excluded and broker margin is unverified.

| Level category | Risk/leg | Chains | Gross P&L | Median-spread modeled P&L | P90-spread modeled P&L | Median-case max DD |
|---|---:|---:|---:|---:|---:|---:|
| Previous month high/low | $10 | 9 | $67.80 | $67.17 | $66.81 | $10.07 |
| Previous month high/low | $25 | 9 | $169.49 | $167.91 | $167.01 | $25.17 |
| Previous month high/low | $50 | 9 | $338.98 | $335.83 | $334.03 | $50.35 |
| Previous month high/low | $100 | 9 | $677.96 | $671.66 | $668.06 | $100.70 |
| Previous week high/low | $10 | 17 | $5.02 | $3.83 | $3.15 | $35.82 |
| Previous week high/low | $25 | 17 | $12.56 | $9.59 | $7.89 | $89.54 |
| Previous week high/low | $50 | 17 | $25.12 | $19.17 | $15.77 | $179.08 |
| Previous week high/low | $100 | 17 | $50.24 | $38.34 | $31.54 | $358.16 |
| Previous day high/low | $10 | 104 | $-27.84 | $-35.12 | $-39.28 | $76.79 |
| Previous day high/low | $25 | 104 | $-69.59 | $-87.79 | $-98.19 | $191.98 |
| Previous day high/low | $50 | 104 | $-139.18 | $-175.58 | $-196.38 | $383.95 |
| Previous day high/low | $100 | 104 | $-278.36 | $-351.16 | $-392.76 | $767.90 |
| Asia session high/low | $10 | 39 | $-63.66 | $-66.39 | $-67.95 | $70.18 |
| Asia session high/low | $25 | 39 | $-159.16 | $-165.99 | $-169.89 | $175.45 |
| Asia session high/low | $50 | 39 | $-318.32 | $-331.97 | $-339.77 | $350.91 |
| Asia session high/low | $100 | 39 | $-636.64 | $-663.94 | $-679.54 | $701.82 |
| London session high/low | $10 | 59 | $35.92 | $31.79 | $29.43 | $65.94 |
| London session high/low | $25 | 59 | $89.80 | $79.47 | $73.57 | $164.85 |
| London session high/low | $50 | 59 | $179.59 | $158.94 | $147.14 | $329.71 |
| London session high/low | $100 | 59 | $359.18 | $317.88 | $294.28 | $659.42 |
| New York session high/low | $10 | 43 | $33.26 | $30.25 | $28.53 | $62.25 |
| New York session high/low | $25 | 43 | $83.16 | $75.63 | $71.33 | $155.62 |
| New York session high/low | $50 | 43 | $166.32 | $151.27 | $142.67 | $311.24 |
| New York session high/low | $100 | 43 | $332.64 | $302.54 | $285.34 | $622.48 |
| Equal highs/lows | $10 | 542 | $329.21 | $291.27 | $269.59 | $346.42 |
| Equal highs/lows | $25 | 542 | $823.02 | $728.17 | $673.97 | $866.05 |
| Equal highs/lows | $50 | 542 | $1646.04 | $1456.34 | $1347.94 | $1732.10 |
| Equal highs/lows | $100 | 542 | $3292.09 | $2912.69 | $2695.89 | $3464.19 |
| Confirmed M15 swing high/low | $10 | 134 | $57.66 | $48.28 | $42.92 | $95.16 |
| Confirmed M15 swing high/low | $25 | 134 | $144.14 | $120.69 | $107.29 | $237.90 |
| Confirmed M15 swing high/low | $50 | 134 | $288.28 | $241.38 | $214.58 | $475.81 |
| Confirmed M15 swing high/low | $100 | 134 | $576.56 | $482.76 | $429.16 | $951.62 |
| Previous completed M15 high/low (control) | $10 | 2812 | $2339.71 | $2142.87 | $2030.39 | $783.81 |
| Previous completed M15 high/low (control) | $25 | 2812 | $5849.26 | $5357.16 | $5075.96 | $1959.52 |
| Previous completed M15 high/low (control) | $50 | 2812 | $11698.53 | $10714.33 | $10151.93 | $3919.03 |
| Previous completed M15 high/low (control) | $100 | 2812 | $23397.06 | $21428.66 | $20303.86 | $7838.06 |
| Previous month + week + day | $10 | 130 | $44.98 | $35.88 | $30.68 | $79.85 |
| Previous month + week + day | $25 | 130 | $112.46 | $89.71 | $76.71 | $199.62 |
| Previous month + week + day | $50 | 130 | $224.92 | $179.42 | $153.42 | $399.24 |
| Previous month + week + day | $100 | 130 | $449.84 | $358.84 | $306.84 | $798.48 |
| Previous month + week + day + equal highs/lows | $10 | 672 | $374.19 | $327.15 | $300.27 | $345.19 |
| Previous month + week + day + equal highs/lows | $25 | 672 | $935.48 | $817.88 | $750.68 | $862.98 |
| Previous month + week + day + equal highs/lows | $50 | 672 | $1870.96 | $1635.76 | $1501.36 | $1725.96 |
| Previous month + week + day + equal highs/lows | $100 | 672 | $3741.93 | $3271.53 | $3002.73 | $3451.92 |
| Asia + London + New York sessions | $10 | 141 | $5.52 | $-4.35 | $-9.99 | $111.61 |
| Asia + London + New York sessions | $25 | 141 | $13.79 | $-10.88 | $-24.98 | $279.02 |
| Asia + London + New York sessions | $50 | 141 | $27.59 | $-21.76 | $-49.96 | $558.04 |
| Asia + London + New York sessions | $100 | 141 | $55.18 | $-43.52 | $-99.92 | $1116.08 |
| Previous month + week + day + sessions | $10 | 271 | $50.50 | $31.53 | $20.69 | $118.18 |
| Previous month + week + day + sessions | $25 | 271 | $126.26 | $78.83 | $51.73 | $295.45 |
| Previous month + week + day + sessions | $50 | 271 | $252.51 | $157.66 | $103.46 | $590.91 |
| Previous month + week + day + sessions | $100 | 271 | $505.02 | $315.32 | $206.92 | $1181.82 |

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
