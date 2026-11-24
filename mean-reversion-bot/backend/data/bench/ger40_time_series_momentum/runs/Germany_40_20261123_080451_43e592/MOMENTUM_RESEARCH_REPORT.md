# GER40 Time-Series Momentum — Research Report (Chan, Chapter 6)

Base commit `52bbaab8`; this research was executed from commit `3d73ac30a1a9dec0f3a8f397d53f59b306763ddb`. Research-only: no orders, no runner activation, no execution-settings change; ORB / Asian / audit artifacts untouched.

## 1. Data provenance & daily-series construction

| item | value |
|---|---|
| Provider / feed | Dukascopy DEUIDXEUR (bid prices) |
| Source file | `deuidxeur-m1-bid-2024-11-22-2026-11-22.csv` |
| M1 unique bars | 674,842 |
| Span (UTC) | 2024-11-22 00:00:00+00:00 → 2026-11-20 20:59:00+00:00 |
| Candle sha256 | `f7495deff9d3fe6edbcaa113…` |
| Deriv / MT5 data | **not used** (provenance enforced in code) |

Daily-series rules:

- **Trading dates**: Europe/Berlin local dates; DST handled via tz-aware UTC timestamps (the ORB session-alignment audit shows both CEST and CET sessions appear, confirming correct DST handling).
- **Close convention**: close of the last valid M1 bar at or before 17:30 Berlin. No interpolation, no substitution, ever.
- **Flags**: {'thin_day': 4}; flagged dates: none.
- **Eligible days**: exactly the ORB primary gate result — 509 of 515 Berlin dates; ineligible: ['2025-01-16', '2025-03-03', '2025-12-05', '2025-12-24', '2026-06-09', '2026-06-17'].
- **Cohorts** (boundaries unchanged, identical date→cohort map to the ORB family): {'development': 254, 'validation': 127, 'out_of_sample': 128}.

## 2. Experiment A — does the past predict the future?

- 42 (lookback × holding) pairs, each with a non-overlapping sample (stride = max(L, H)) and a labelled overlapping (rolling) sample.
- Strongest non-overlapping pair: **L20 → H10**, Pearson r = -0.4262, p = 0.0378 (n = 26 independent obs), Spearman = -0.3026, sign agreement = 0.375.
- Pairs surviving Bonferroni (α = 0.00119): **0** of 42.
- Correlation sign across the 42 pairs: 10 positive / 10 negative.

| lookback \ holding | 1 | 5 | 10 | 20 | 40 | 60 |
|---|---:|---:|---:|---:|---:|---:|
| L5 | +0.048 | +0.080 | +0.005 | -0.147 | +0.312 | — |
| L10 | +0.235 | +0.146 | -0.018 | -0.332 | +0.263 | — |
| L20 | +0.384 | -0.354 | -0.426 | -0.426 | +0.044 | — |
| L40 | -0.167 | -0.086 | -0.269 | -0.364 | +0.230 | — |
| L60 | — | — | — | — | — | — |
| L120 | — | — | — | — | — | — |
| L250 | — | — | — | — | — | — |

Sign conventions: green/positive = past return predicts future return (momentum); red/negative = past return predicts reversal. Full JSON carries p-values, Spearman, sign correlations, and the overlapping variants.

**Overlapping rows are explicitly labelled** in the JSON (`sampling: `overlapping_rolling_stride1`` + warning); their p-values overstate significance. The **non-overlapping** rows (Chan's sampling, stride max(L, H)) are the inferential basis. No pair is auto-declared profitable from its correlation alone.

## 3. Experiment B — prespecified strategy configurations

| config | lookback | holding | accounting | trades (all) | all net % (snapshot) | OOS net % (snapshot) | OOS PF | OOS Sharpe | OOS maxDD % | time in market |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| B1 | 5 | 5 | single_position | 100 | 0.177 | 0.177 | 1.011 | -0.828 | 2.168 | 0.977 |
| B1 | 5 | 5 | staggered_cohort | 499 | 5.162 | 5.162 | 1.066 | -1.79 | 10.976 | 1.0 |
| B2 | 10 | 5 | single_position | 99 | 0.956 | 0.956 | 1.062 | 0.18 | 1.129 | 0.977 |
| B2 | 10 | 5 | staggered_cohort | 494 | 10.31 | 10.31 | 1.137 | -0.478 | 6.434 | 1.0 |
| B3 | 20 | 10 | single_position | 48 | -1.951 | -1.951 | 0.697 | 0.632 | 0.665 | 0.938 |
| B3 | 20 | 10 | staggered_cohort | 479 | -28.718 | -28.718 | 0.602 | -0.151 | 3.581 | 0.969 |
| B4 | 40 | 10 | single_position | 46 | -2.502 | -2.502 | 0.608 | -0.131 | 0.82 | 0.938 |
| B4 | 40 | 10 | staggered_cohort | 459 | -35.495 | -35.495 | 0.507 | -0.987 | 9.676 | 0.977 |
| B5 | 60 | 20 | single_position | 22 | -1.247 | -1.247 | 0.503 | 0.73 | 0.345 | 0.938 |
| B5 | 60 | 20 | staggered_cohort | 429 | -16.503 | -16.503 | 0.619 | 0.526 | 5.73 | 0.984 |
| B6 | 120 | 20 | single_position | 19 | -0.139 | -0.139 | 0.9 | 0.703 | 0.345 | 0.938 |
| B6 | 120 | 20 | staggered_cohort | 369 | -10.806 | -10.806 | 0.642 | 0.162 | 6.793 | 1.0 |
| B7 | 250 | 20 | single_position | 12 | 0.521 | 0.521 | 1.985 | 0.586 | 0.334 | 0.859 |
| B7 ◆ frozen selection | 250 | 20 | staggered_cohort | 239 | 8.63 | 8.63 | 1.614 | 0.74 | 6.793 | 1.0 |

Single-position and staggered-cohort accounting are reported separately for every configuration. **Difference vs Chan's worked example**: he divides capital across holding-period cohorts for a futures market with verified per-signal contracts; here each daily decision opens one cohort sized 1/H (or vol-normalized /H) of the notional, positions aggregate to at most the full notional, fills are at the next eligible day's opening M1 price on bid-only data, and fills at entry and exit carry the ORB cost model. Chan's example is not exactly reproducible with this dataset, and no claim is made that it was.

## 4. Experiment C — risk-normalized exposure (frozen selection only)

Frozen selection (rule: max validation-cohort net Sharpe (snapshot costs) among the prespecified B1..B7, staggered-cohort accounting; applied once) → **B7** (validation net Sharpe snapshot = 0.471).

| exposure mode | all net % | OOS net % | OOS Sharpe | OOS maxDD % |
|---|---:|---:|---:|---:|
| equal | 8.63 | 8.63 | 0.74 | 6.793 |
| inverse_vol | 2.982 | 2.982 | 0.462 | 5.923 |
| capped | 2.982 | 2.982 | 0.462 | 5.923 |

Vol normalization: trailing 20-day daily-return std (decision-time), annualization ×√252, target 10% ann. vol, exposure cap 1.0, min-vol floor 5% ann.; cohorts keep the 1/H division so total exposure never exceeds the cap. No additional indicators were introduced.

## 5. Robustness diagnostics (NOT proof of tradability)

- Hurst exponent (aggregate-variance): **0.5585** (≈0.5 random walk; <0.5 mean reversion; >0.5 persistence of returns).
- Lo-MacKinlay variance ratios (robust reference = permutation z): q=2: VR 0.9958 (z 0.024, p 0.9812); q=5: VR 0.9284 (z -0.681, p 0.4959); q=10: VR 0.9226 (z -0.377, p 0.7065); q=20: VR 0.849 (z -0.494, p 0.6212).
- Daily return ACF lag 1–5: 1:0.0024, 2:0.0093, 3:-0.0874, 4:0.0301, 5:0.0607 (±2σ ≈ 0.0887); Ljung-Box(10): {'lag10_stat': 10.93, 'lag10_p': 0.36321}.
- Sign autocorrelation lag 1–5: 1:0.5247 (p 0.2865), 2:0.4881 (p 0.6249), 3:0.4554 (p 0.0501), 4:0.5159 (p 0.5041), 5:0.5447 (p 0.0497).
- Stationary-block bootstrap (mean block 10, B=2000) 95% CI of the mean daily return: {'mean': 0.000494, 'ci95': [-0.000375, 0.001333], 'B': 2000, 'mean_block': 10, 'n': 508}.
  - Next-day return conditional on a 5-day up move: {'mean': 0.003666, 'ci95': [0.00295, 0.00435], 'B': 2000, 'mean_block': 10, 'n': 286}; after a 5-day down move: {'mean': -0.003686, 'ci95': [-0.004997, -0.002532], 'B': 2000, 'mean_block': 10, 'n': 218} (up−down = 0.007352).
  - Next-day return conditional on a 20-day up move: {'mean': 0.001797, 'ci95': [0.000939, 0.002592], 'B': 2000, 'mean_block': 10, 'n': 291}; after a 20-day down move: {'mean': -0.001549, 'ci95': [-0.003087, -5.8e-05], 'B': 2000, 'mean_block': 10, 'n': 198} (up−down = 0.003345).
  - Next-day return conditional on a 60-day up move: {'mean': 0.001092, 'ci95': [0.000145, 0.002168], 'B': 2000, 'mean_block': 10, 'n': 319}; after a 60-day down move: {'mean': -0.002045, 'ci95': [-0.004783, 0.000599], 'B': 2000, 'mean_block': 10, 'n': 130} (up−down = 0.003136).

**Explicit distinction:** this report separates evidence of return autocorrelation, evidence of directional persistence, and evidence of a profitable executable strategy — they are NOT the same claim, and only the third is a trading claim.

## 6. Costs & data limitations

| scenario | spread (index pts) | round-trip (index pts) |
|---|---:|---:|
| zero | 0.0 | 0.02 |
| optimistic | 2.5 | 2.52 |
| snapshot | 8.8 | 8.82 |
| stressed | 12.0 | 12.02 |
| pessimistic | 15.0 | 15.02 |

- **bid-only data**: asks are unavailable; the historical Dukascopy spread cannot be reconstructed from this dataset.
- The 8.8-pt 'snapshot' is a live Deriv MT5 spread snapshot used as a **cost scenario**, not a measurement — none of these rows are verified live execution results; they are broker-cost what-if overlays.
- Commission is **unverified**; excluded from the arithmetic but never assumed zero; true net results are at least as bad as shown.
- Entry/exit use the first/last valid M1 prices of eligible Berlin days; the position could in live trading span the 23:00 Berlin Dukascopy maintenance hour, which is inside a multi-day hold and adds execution risk the model does not price.
- Expectancy in R uses the predeclared unit: 1R = the trailing 20-day daily-return std (a decision-time quantity) × √H. Time-based exits have no stop distance, so an R defined from a stop is unavailable; this equivalent horizon-volatility unit is defensible and computed identically for every config. Results in % are also reported everywhere so no metric is hidden by the unit choice.

## 7. Overfitting & multiple-testing discipline

- Configurations tested and reported in total: **17** strategy rows (7 configs × 2 accounting + 3 risk-normalization variants) plus 42 correlation pairs — every one is in the JSON, none removed post hoc.
- ONE selection pass occurred, on the validation cohort only, using the predeclared max-validation-Sharpe rule; the OOS cohort was read once for the frozen table.
- The B-config grid shares market observations (overlapping holds): the 7 staggered rows are NOT independent evidence; a lucky grid row is expected by chance across 14 rows.
- No parameter was re-fitted against OOS results, no extra config was added after seeing them; history here gives ~128 OOS eligible days → only ~25 independent 60-day-horizon blocks — near the lower bound of what any single-cohort verdict can support.

## 8. Final verdict

**INCONCLUSIVE**

fewer than 30 independent OOS observation blocks and no Bonferroni-significant correlation: too little history to say anything defensible in either direction

## 9. Reproduction

- Script: `backend/tests/ger40_time_series_momentum.py`; deterministic, RNG seed 12345; rerun-verification inside `momentum_results.json`.
- Data fingerprint: `f7495deff9d3fe6edbcaa113…` (674,842 unique M1 bars).
- Costs identical to the ORB family (assertion: 8.8-pt spread → 8.82-pt round trip).
- Charts: `correlation_heatmap.png`, `equity_curves.png`, `drawdowns.png`.