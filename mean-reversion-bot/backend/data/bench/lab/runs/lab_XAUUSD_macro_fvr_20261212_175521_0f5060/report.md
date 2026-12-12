# Conditional Fair-Value Reversion — XAUUSD daily (macro residual model)

**Verdict: CRITERIA FAILED** — Pre-registered criteria NOT met on the holdout split. No post-hoc filters are applied and no additional tuning is performed.

## Data & substitutions
- Gold daily OHLC resampled from the stored 5-year Dukascopy M1 store: 2023-07-18 → 2026-11-22 (1044 trading days).
- Gold: stored Dukascopy XAUUSD M1 resampled to daily OHLC (2021-11..2026-11) instead of 2010-2026 daily — only 5 years exist in the platform store; the requested 2010-2026 spec cannot be run without new data licensing.
- 10Y real yield: US Treasury daily par real yield curve '10 YR' (home.treasury.gov) — the same series FRED publishes as DFII10; fred.stlouisfed.org is unreachable from this network (timeouts).
- Broad USD: ICE DX-Y.NYB via Yahoo in place of FRED DTWEXBGS (FRED blocked). DX-Y.NYB is a narrower major-currency index; results may not transfer to the broad trade-weighted index.
- GVZ: Yahoo Finance ^GVZ (full available history). Yahoo serves ^GVZ at MONTHLY granularity only (verified: 223 monthly bars 2008-2026); the series is forward-filled to trading days before the 504d percentile, so regime labels update monthly rather than daily.
- Splits: chronological 40/30/30 train/validation/holdout on post-burn-in days instead of 2010-2018/2019-2022/2023-2026 (5-year window).
- GVZ regime: 504d rolling percentile with min_periods=252 (expanding before that) — a strict 504d window would leave no regime labels for the first two years of a five-year sample.

## Design
Rolling OLS (fit strictly on prior data, shift(1)) of gold daily log returns on
d(10Y real yield) and d(log USD); residual = actual − predicted; 5-day
cumulative residual z-scored vs trailing 252d. Long z<−T, short z>+T, enter
next open, exit |z|<0.5 / max-hold / 3×ATR14 stop (stop-first conservative).
1% equity risk per trade; costs 0.40 USD/oz round trip + 0.02 USD/oz/day swap.
Grid 2×3×3 = 18 configs; selection on train+validation ONLY; holdout run once.
Splits: train ['2023-07-18', '2024-11-18'] · validation ['2024-11-19', '2025-11-19'] · holdout ['2025-11-20', '2026-11-22'].

## Grid — net Sharpe by split (18 configs)
| Config | Train | Validation | Holdout |
|---|---|---|---|
| W120_T1.5_H10 **SELECTED** | -0.106 | 0.526 | 0.105 |
| W120_T1.5_H15 | -0.106 | 0.342 | 0.105 |
| W120_T1.5_H20 | -0.106 | 0.335 | 0.105 |
| W120_T2.0_H10 | -0.342 | 0.502 | 0.054 |
| W120_T2.0_H15 | -0.342 | 0.319 | 0.054 |
| W120_T2.0_H20 | -0.342 | 0.319 | 0.054 |
| W120_T2.5_H10 | -0.025 | 0.452 | -0.009 |
| W120_T2.5_H15 | -0.025 | 0.289 | -0.009 |
| W120_T2.5_H20 | -0.025 | 0.289 | -0.009 |
| W252_T1.5_H10 | 0.0 | 0.4 | 0.1 |
| W252_T1.5_H15 | 0.0 | 0.271 | 0.1 |
| W252_T1.5_H20 | 0.0 | 0.266 | 0.1 |
| W252_T2.0_H10 | 0.0 | 0.424 | 0.115 |
| W252_T2.0_H15 | 0.0 | 0.273 | 0.115 |
| W252_T2.0_H20 | 0.0 | 0.273 | 0.115 |
| W252_T2.5_H10 | 0.0 | 0.372 | 0.008 |
| W252_T2.5_H15 | 0.0 | 0.266 | 0.008 |
| W252_T2.5_H20 | 0.0 | 0.266 | 0.008 |

## Selected config: W120_T1.5_H10 (W=120, T=1.5, hold=10)

| Split | Sharpe / CAGR / MaxDD / Trades / Hit% / avgR |
|---|---|
| Train (2010-18 analogue) | -0.106 / 0% / -2% / 3 / 0.667 / -0.068 |
| Validation | 0.526 / 4% / -8% / 16 / 0.75 / 0.306 |
| **Holdout** | 0.105 / 1% / -10% / 17 / 0.765 / 0.035 |

## Experiment 2 — GVZ regime terciles
Train+val: {"low": 0.0, "mid": 0.692, "high": 0.506} · Holdout: {"low": null, "mid": 0.83, "high": 0.122}
Note: low-GVZ tercile produced 0 trades in both train+val and holdout, so the
"high materially above low" criterion is not evaluable in a meaningful way —
recorded as failed.

## Experiment 3 — reversed-sign (momentum) control, full sample
Sharpe -0.071 · hit rate 0.206 · 34 trades. The sign flips as expected
(momentum version loses), which is consistent with the reversion direction but
with only 34 trades the evidence is weak.

## Experiment 4 — placebo (500 shuffles of factor returns)
Null Sharpe mean 0.165, 95th pct 0.257; actual full-sample Sharpe 0.227;
**one-sided p = 0.162** — the strategy's Sharpe is NOT distinguishable from
a shuffled-factor null at conventional levels.

## Uncertainty
Block bootstrap 95% CI on Sharpe (1000 reps, 20-day blocks): train [-0.674, 1.523],
validation [-0.584, 2.058], holdout [-0.684, 1.998].
Deflated Sharpe (18 trials): 1.0 — computed with
N=18 trials and Gaussian moments; with only 19 train+val trades it should not
be read as evidence of significance. The placebo p-value is the more honest
significance measure here.

## Pre-registered criteria
- high_gvz_sharpe_above_low_by_0.25: FAIL (observed None)
- holdout_net_sharpe_ge_0.5: FAIL (observed 0.105)
- holdout_trades_ge_60: FAIL (observed 17)

**Outcome: criteria_failed**. The strategy does not meet the pre-registered
bar. Trade count is far below 60 in every split (signal days cluster and exits
are fast), holdout Sharpe is 0.105, and the placebo test cannot separate the
strategy from chance. No post-hoc filters were applied.

## Limitations
- 5-year gold window with 40/30/30 splits gives a ~15-month holdout; statistical power is limited and the requested 2010-2026 design could not be run.
- DX-Y.NYB substitutes DTWEXBGS; real yield uses Treasury par real yields (DFII10 equivalent) — both documented, not identical data.
- Swap cost is a fixed 0.02 USD/oz/day estimate, not broker-specific.
- One position at a time; intraday stop path approximated with daily high/low (stop-first conservative).
- GVZ terciles use expanding percentiles before 504 observations.

## Files
- `results.json` — full machine-readable results incl. equity curve arrays.
- `config.json` — frozen configuration snapshot.
- Download via the Experiments Lab run detail view.
