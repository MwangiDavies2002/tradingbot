# GER40 Intraday Momentum / News-Driven Momentum — Research Report

Base commit `52bbaab8`; run from `3d73ac30a1a9dec0f3a8f397d53f59b306763ddb`. Research-only: no orders, no runner activation, no execution-settings change; ORB / Asian / time-series-momentum artifacts untouched.

## 1. Data provenance & session construction

| item | value |
|---|---|
| Provider / feed | Dukascopy DEUIDXEUR (bid prices) |
| Source file | `deuidxeur-m1-bid-2024-11-22-2026-11-22.csv` |
| M1 unique bars | 674,842 |
| Span (UTC) | 2024-11-22 00:00 -> 2026-11-20 20:59 |
| Candle sha256 | `f7495deff9d3fe6edbcaa113cfe301ea437ff0e7...` |
| Deriv / MT5 data | **not used** (provenance enforced in code) |

Sessions: 515 Berlin dates, 509 eligible (ORB gate, unchanged) — cohorts {'development': 254, 'validation': 127, 'out_of_sample': 128}. No interpolation ever; horizons that cannot complete before 17:30 Berlin are discarded and counted.

## 2. Signals (predeclared)

- **IM_A** — morning drive at 09:45 Berlin, abnormal when |r| >= 1.5 x trailing 20-day median |window return| (prior days). - **IM_B** — ignition at 15-min grid 10:00-16:30 when |15-min move| >= 3.0 x trailing 60-min M1 sigma. 
- Entry = next valid M1 open after the trigger bar completes; exit = last completed M1 bar at or before the horizon end (30/60/120 min or 17:30 close). A trigger can never enter on its own close.
- One concurrent position per family; overlapping triggers are counted as events, not trades.

## 3. Do strong intraday moves continue? (the headline question)

- 16 predeclared cells (2 families x 2 directions x 4 horizons).
- OOS cells with uncorrected p < 0.05: **1**; surviving Bonferroni (a = 0.003125): **0** (none positive).

| cell (snapshot costs) | OOS events | OOS mean net pts | OOS p | OOS expectancy R | OOS win rate | verdict |
|---|---:|---:|---:|---:|---:|---|
| IM_A DEOD (snapshot) | 62 | 19.5737 | 0.3536 | 1.5192 | 0.4839 | mixed/no consistent continuation |
| IM_A UEOD (snapshot) | 66 | 9.9841 | 0.6041 | 0.7749 | 0.5152 | mixed/no consistent continuation |
| IM_A U120 (snapshot) | 66 | 6.3769 | 0.5071 | 0.4949 | 0.6212 | mixed/no consistent continuation |
| IM_A D120 (snapshot) | 62 | -0.8732 | 0.9424 | -0.0678 | 0.4839 | mixed/no consistent continuation |
| IM_A U60 (snapshot) | 66 | -3.6056 | 0.6742 | -0.3957 | 0.5 | mixed/no consistent continuation |
| IM_A D60 (snapshot) | 62 | -6.5083 | 0.4807 | -0.7143 | 0.3871 | mixed/no consistent continuation |
| IM_A U30 (snapshot) | 66 | -7.2313 | 0.2767 | -1.1225 | 0.3939 | mixed/no consistent continuation |
| IM_A D30 (snapshot) | 62 | -16.0954 | 0.0178 | -2.4984 | 0.4677 | consistent NEGATIVE (mean-reversion) continuation (OOS) |
| IM_B U30 (snapshot) | 4 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B U60 (snapshot) | 4 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B U120 (snapshot) | 3 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B UEOD (snapshot) | 4 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B D30 (snapshot) | 3 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B D60 (snapshot) | 3 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B D120 (snapshot) | 2 | None | None | None | — | insufficient (n<10 OOS events) |
| IM_B DEOD (snapshot) | 3 | None | None | None | — | insufficient (n<10 OOS events) |

## 4. Volatility expansion (measurement, not a trading claim)

Realized M1 sigma in the 60 minutes AFTER signal events vs the global baseline 60-min sigma (decision-time unit of the study):

| family | events with full post-window | median sigma after (pts) | x baseline 60-min sigma |
|---|---:|---:|---:|
| IM_A | 499 | 7.2902 | 0.8 |
| IM_B | 56 | 7.228 | 0.793 |

## 5. Scheduled-news vs ordinary sessions

- External calendar available: **False**.
- NO reliable historical event timestamps exist in this repository; the reported scheduled-news split is a documented time-of-day PROXY (14:00-16:30 Berlin), never attribution. Attach economic_calendar.csv to upgrade every row in place.

| cell | split counts |
|---|---|
| IM_A|up|30 | {'ordinary': 268} |
| IM_A|up|60 | {'ordinary': 268} |
| IM_A|up|120 | {'ordinary': 268} |
| IM_A|up|eod_1730 | {'ordinary': 268} |
| IM_A|down|30 | {'ordinary': 231} |
| IM_A|down|60 | {'ordinary': 231} |
| IM_A|down|120 | {'ordinary': 231} |
| IM_A|down|eod_1730 | {'ordinary': 231} |
| IM_B|up|30 | {'ordinary': 12, 'us_data_proxy_window': 15} |
| IM_B|up|60 | {'ordinary': 12, 'us_data_proxy_window': 15} |
| IM_B|up|120 | {'ordinary': 12, 'us_data_proxy_window': 15} |
| IM_B|up|eod_1730 | {'ordinary': 12, 'us_data_proxy_window': 15} |
| IM_B|down|30 | {'ordinary': 14, 'us_data_proxy_window': 15} |
| IM_B|down|60 | {'ordinary': 14, 'us_data_proxy_window': 15} |
| IM_B|down|120 | {'ordinary': 14, 'us_data_proxy_window': 15} |
| IM_B|down|eod_1730 | {'ordinary': 14, 'us_data_proxy_window': 15} |

### Threshold sensitivity (DESCRIPTIVE ONLY - post hoc, non-confirmatory)

The predeclared IM-A threshold (|z| >= 1.5 x trailing 20-day median window move) triggered on 499 of 509 sessions - it does not isolate 'unusually strong' moves. Higher thresholds are therefore shown for description only; they are excluded from the confirmatory grid and the Bonferroni denominator.

| threshold | horizon | events | OOS n | OOS mean net pts | OOS p |
|---:|---:|---:|---:|---:|---:|
| 2.0x | +30m | 94 | 20 | -22.0978 | 0.076 |
| 2.0x | +60m | 94 | 20 | -8.1238 | 0.6956 |
| 3.0x | +30m | 38 | 3 | None | - |
| 3.0x | +60m | 38 | 3 | None | - |

## 6. Costs & limitations

- Snapshot round trip (8.8-pt spread): **8.82 index pts** before a single point of continuation is earned; bid-only data cannot reconstruct the historical Dukascopy spread; commission unverified.
- OOS mean net continuation points by cell (zero->pessimistic all in JSON): see `intraday_momentum_results.json` -> answers.4_cost_survival.
- Expectancy in R uses the predeclared decision-time unit: baseline 60-min sigma x sqrt(horizon minutes/60) — identical for every cell, never fitted.

## 7. Overfitting & multiple-testing discipline

- 16 configurations tested, all reported. Bonferroni a = 0.003125 per cell; the grid is predeclared and nothing was added after results.
- The OOS cohort (128 days) is read once; cells with n<10 OOS events are flagged insufficient.

## 8. Verdict

**NO_MEANINGFUL_EVIDENCE**

no continuation cell survives multiple-comparison correction at snapshot costs; apparent positive cells are consistent with the selection noise expected across the tested grid

## 9. Reproduction

- Script: `backend/tests/ger40_intraday_momentum.py`; deterministic, RNG seed 4321.
- Data fingerprint: `f7495deff9d3fe6e...` (674,842 unique M1 bars).
- Costs identical to the ORB family (assertion: 8.8-pt spread -> 8.82-pt round trip).
