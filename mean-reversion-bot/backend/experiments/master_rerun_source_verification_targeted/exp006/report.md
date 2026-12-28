# Experiment 006 — Fixed take-profit ladder

## Scope and evidence status

This research-only experiment tests eight independent full-position fixed take-profit levels using the exact frozen Experiment 004 Short B entry snapshot. The replay contains 224 short trades and 699,522 XAUUSD M1 bars, with 0 entry mismatches against Exp004. The chronological split is {'dev': 112, 'val': 56, 'oos': 56}. OOS was already inspected in Exp004 and is not untouched independent confirmation.

> USD figures are estimates. Spread and slippage are modelled; commission and swap are unverified and excluded from the arithmetic, not asserted to be zero. The contract convention is 100 oz per 1.00 lot and 1 pip = 0.10 price units.

The ladder does not replace partial profit-taking, break-even protection, or conditional exits. No dedicated Exp006 implementation was present in this checkout; the existing supply-demand partial-TP/break-even tests and all other existing tests were left untouched.

## Execution rules

For a short entry at `P`, target `T` pips is `P − T × 0.10`. The original ATR(60) ×2 stop is unchanged. The whole position closes at the target, at the stop, or at the original EOD bar, whichever comes first. If M1 OHLC touches both stop and target in one candle and their order is unknown, the stop is assumed first and the trade is flagged.

`Path reached` means the target was touched anywhere on the hypothetical entry-to-EOD path, even after a stop would have ended the trade. `TP before SL` and the TP hit rate use conservative first-touch execution. These are deliberately separate measures.

## Final target comparison (1.00 lot, snapshot costs)

| TP level | Trades reaching TP | TP hit rate | Net USD/lot | USD expectancy/trade | Expectancy R | PF | Max DD USD | OOS expectancy R |
|---|---|---|---|---|---|---|---|---|
| 200 pips | 41 | 18.30% | $21,894.87 | $97.74 | 0.095 | 1.324 | $9,926.56 | 0.343 |
| 300 pips | 26 | 11.61% | $29,073.70 | $129.79 | 0.135 | 1.406 | $13,065.39 | 0.706 |
| 400 pips | 18 | 8.04% | $34,308.26 | $153.16 | 0.183 | 1.477 | $14,371.32 | 0.809 |
| 500 pips | 11 | 4.91% | $38,021.70 | $169.74 | 0.236 | 1.522 | $16,174.37 | 0.940 |
| 600 pips | 7 | 3.12% | $38,704.70 | $172.79 | 0.249 | 1.532 | $16,174.37 | 1.092 |
| 700 pips | 5 | 2.23% | $42,129.70 | $188.08 | 0.272 | 1.579 | $16,174.37 | 1.051 |
| 800 pips | 1 | 0.45% | $36,502.00 | $162.96 | 0.218 | 1.501 | $16,174.37 | 1.008 |
| 900 pips | 1 | 0.45% | $37,502.00 | $167.42 | 0.226 | 1.515 | $16,174.37 | 1.008 |

EOD-only benchmark: net $38,350.70 per 1.00 lot, expectancy $171.21/trade, +0.233R, PF 1.5268532319218753, OOS +1.008R. The required table's `Trades reaching TP` is the conservative actual TP-before-SL count; hypothetical path touches are shown below.

## Target reach probability and holding exposure

| TP level | Path reached | Path reached % | TP before SL | TP before SL % | Same-bar ambiguity | Median minutes to target |
|---|---|---|---|---|---|---|
| 200 | 81 | 36.161 | 41 | 18.304 | 0 | 90.000 |
| 300 | 53 | 23.661 | 26 | 11.607 | 0 | 121.000 |
| 400 | 37 | 16.518 | 18 | 8.036 | 0 | 150.000 |
| 500 | 22 | 9.821 | 11 | 4.911 | 0 | 165.500 |
| 600 | 16 | 7.143 | 7 | 3.125 | 0 | 171.500 |
| 700 | 11 | 4.911 | 5 | 2.232 | 0 | 167.000 |
| 800 | 6 | 2.679 | 1 | 0.446 | 0 | 140.500 |
| 900 | 6 | 2.679 | 1 | 0.446 | 0 | 179.000 |

The largest adjacent drop in hypothetical target-touch probability is **200 → 300 pips**, falling **12.50 percentage points** (36.16% to 23.66%). This is descriptive; no sharp-drop threshold was tuned.

## Detailed performance and robustness

| Variant | Trades | Win rate | Net USD/lot | Expectancy USD | Expectancy R | PF | Max DD USD | Max DD % | Avg/median hold (min) | Losing streak | OOS R |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B_EOD_only | 224 | 21.88% | $38,350.70 | $171.21 | 0.233 | 1.527 | $16,174.37 | 94.69% | 96.7/19.0 | 26 | 1.008 |
| TP_200pip | 224 | 25.89% | $21,894.87 | $97.74 | 0.095 | 1.324 | $9,926.56 | 57.29% | 51.9/17.5 | 15 | 0.343 |
| TP_300pip | 224 | 22.77% | $29,073.70 | $129.79 | 0.135 | 1.406 | $13,065.39 | 85.83% | 66.2/18.5 | 21 | 0.706 |
| TP_400pip | 224 | 22.32% | $34,308.26 | $153.16 | 0.183 | 1.477 | $14,371.32 | 94.69% | 77.6/19.0 | 24 | 0.809 |
| TP_500pip | 224 | 21.88% | $38,021.70 | $169.74 | 0.236 | 1.522 | $16,174.37 | 94.69% | 85.2/19.0 | 26 | 0.940 |
| TP_600pip | 224 | 21.88% | $38,704.70 | $172.79 | 0.249 | 1.532 | $16,174.37 | 94.69% | 89.4/19.0 | 26 | 1.092 |
| TP_700pip | 224 | 21.88% | $42,129.70 | $188.08 | 0.272 | 1.579 | $16,174.37 | 94.69% | 91.4/19.0 | 26 | 1.051 |
| TP_800pip | 224 | 21.88% | $36,502.00 | $162.96 | 0.218 | 1.501 | $16,174.37 | 94.69% | 95.0/19.0 | 26 | 1.008 |
| TP_900pip | 224 | 21.88% | $37,502.00 | $167.42 | 0.226 | 1.515 | $16,174.37 | 94.69% | 95.3/19.0 | 26 | 1.008 |

| Variant | Net at 1.5× costs | Net at 2× costs | OOS R at 2× | Net after top 1 | Net after top 5 | Net after top 10 | Net after top 20 | Net after top 10% winners |
|---|---|---|---|---|---|---|---|---|
| B_EOD_only | $33,982.70 | $29,614.70 | 0.900 | $28,541.00 | $5,558.70 | $-15,587.30 | $-44,898.80 | $5,558.70 |
| TP_200pip | $17,526.87 | $13,158.87 | 0.235 | $19,933.87 | $12,089.87 | $2,284.87 | $-17,325.13 | $10,128.87 |
| TP_300pip | $24,705.70 | $20,337.70 | 0.598 | $26,112.70 | $14,268.70 | $-536.30 | $-30,146.30 | $11,307.70 |
| TP_400pip | $29,940.26 | $25,572.26 | 0.701 | $30,347.26 | $14,503.26 | $-5,301.74 | $-41,801.74 | $14,503.26 |
| TP_500pip | $33,653.70 | $29,285.70 | 0.833 | $33,060.70 | $13,216.70 | $-11,588.30 | $-44,898.80 | $13,216.70 |
| TP_600pip | $34,336.70 | $29,968.70 | 0.985 | $32,743.70 | $8,899.70 | $-15,587.30 | $-44,898.80 | $8,899.70 |
| TP_700pip | $37,761.70 | $33,393.70 | 0.943 | $35,168.70 | $7,324.70 | $-15,587.30 | $-44,898.80 | $7,324.70 |
| TP_800pip | $32,134.00 | $27,766.00 | 0.900 | $28,541.00 | $5,558.70 | $-15,587.30 | $-44,898.80 | $5,558.70 |
| TP_900pip | $33,134.00 | $28,766.00 | 0.900 | $28,541.00 | $5,558.70 | $-15,587.30 | $-44,898.80 | $5,558.70 |

Winner removal ranks net USD per 1.00 lot winners and recomputes the remaining ledger. Percentage removals use the ceiling of the requested fraction of winners. Full removal metrics, including expectancy, PF and drawdown, are in `concentration.csv` and `summary_metrics.json`.

## Fixed-dollar risk scenarios

Fixed-risk sizing sets lots = risk / (ATR stop distance × 100 oz/lot). A full initial stop therefore risks the selected dollar amount before transaction costs. The complete metrics for every scenario are in `usd_fixed_risk_scenarios.csv`.

| Variant | Risk/trade | Net USD | USD expectancy | PF | Max DD USD | Max DD % | Losing streak | Avg hold (min) | Trades |
|---|---|---|---|---|---|---|---|---|---|
| B_EOD_only | $10 | $520.95 | $2.33 | 1.264 | $476.23 | 4.76% | 26 | 96.665 | 224 |
| B_EOD_only | $25 | $1,302.37 | $5.81 | 1.264 | $1,190.58 | 11.91% | 26 | 96.665 | 224 |
| B_EOD_only | $50 | $2,604.73 | $11.63 | 1.264 | $2,381.17 | 23.81% | 26 | 96.665 | 224 |
| B_EOD_only | $100 | $5,209.47 | $23.26 | 1.264 | $4,762.34 | 47.62% | 26 | 96.665 | 224 |
| TP_200pip | $10 | $213.19 | $0.95 | 1.113 | $304.43 | 3.04% | 15 | 51.902 | 224 |
| TP_200pip | $25 | $532.98 | $2.38 | 1.113 | $761.08 | 7.61% | 15 | 51.902 | 224 |
| TP_200pip | $50 | $1,065.95 | $4.76 | 1.113 | $1,522.16 | 15.22% | 15 | 51.902 | 224 |
| TP_200pip | $100 | $2,131.90 | $9.52 | 1.113 | $3,044.32 | 30.44% | 15 | 51.902 | 224 |
| TP_300pip | $10 | $303.14 | $1.35 | 1.155 | $454.02 | 4.54% | 21 | 66.174 | 224 |
| TP_300pip | $25 | $757.85 | $3.38 | 1.155 | $1,135.06 | 11.35% | 21 | 66.174 | 224 |
| TP_300pip | $50 | $1,515.70 | $6.77 | 1.155 | $2,270.11 | 22.70% | 21 | 66.174 | 224 |
| TP_300pip | $100 | $3,031.40 | $13.53 | 1.155 | $4,540.23 | 45.40% | 21 | 66.174 | 224 |
| TP_400pip | $10 | $410.22 | $1.83 | 1.209 | $476.23 | 4.76% | 24 | 77.594 | 224 |
| TP_400pip | $25 | $1,025.55 | $4.58 | 1.209 | $1,190.58 | 11.91% | 24 | 77.594 | 224 |
| TP_400pip | $50 | $2,051.10 | $9.16 | 1.209 | $2,381.17 | 23.81% | 24 | 77.594 | 224 |
| TP_400pip | $100 | $4,102.20 | $18.31 | 1.209 | $4,762.34 | 47.62% | 24 | 77.594 | 224 |
| TP_500pip | $10 | $528.92 | $2.36 | 1.268 | $476.23 | 4.76% | 26 | 85.188 | 224 |
| TP_500pip | $25 | $1,322.31 | $5.90 | 1.268 | $1,190.58 | 11.91% | 26 | 85.188 | 224 |
| TP_500pip | $50 | $2,644.62 | $11.81 | 1.268 | $2,381.17 | 23.81% | 26 | 85.188 | 224 |
| TP_500pip | $100 | $5,289.24 | $23.61 | 1.268 | $4,762.34 | 47.62% | 26 | 85.188 | 224 |
| TP_600pip | $10 | $558.75 | $2.49 | 1.283 | $476.23 | 4.76% | 26 | 89.371 | 224 |
| TP_600pip | $25 | $1,396.88 | $6.24 | 1.283 | $1,190.58 | 11.91% | 26 | 89.371 | 224 |
| TP_600pip | $50 | $2,793.76 | $12.47 | 1.283 | $2,381.17 | 23.81% | 26 | 89.371 | 224 |
| TP_600pip | $100 | $5,587.53 | $24.94 | 1.283 | $4,762.34 | 47.62% | 26 | 89.371 | 224 |
| TP_700pip | $10 | $608.72 | $2.72 | 1.308 | $476.23 | 4.76% | 26 | 91.397 | 224 |
| TP_700pip | $25 | $1,521.80 | $6.79 | 1.308 | $1,190.58 | 11.91% | 26 | 91.397 | 224 |
| TP_700pip | $50 | $3,043.61 | $13.59 | 1.308 | $2,381.17 | 23.81% | 26 | 91.397 | 224 |
| TP_700pip | $100 | $6,087.22 | $27.18 | 1.308 | $4,762.34 | 47.62% | 26 | 91.397 | 224 |
| TP_800pip | $10 | $488.04 | $2.18 | 1.247 | $476.23 | 4.76% | 26 | 95.049 | 224 |
| TP_800pip | $25 | $1,220.11 | $5.45 | 1.247 | $1,190.58 | 11.91% | 26 | 95.049 | 224 |
| TP_800pip | $50 | $2,440.22 | $10.89 | 1.247 | $2,381.17 | 23.81% | 26 | 95.049 | 224 |
| TP_800pip | $100 | $4,880.44 | $21.79 | 1.247 | $4,762.34 | 47.62% | 26 | 95.049 | 224 |
| TP_900pip | $10 | $505.84 | $2.26 | 1.256 | $476.23 | 4.76% | 26 | 95.339 | 224 |
| TP_900pip | $25 | $1,264.60 | $5.65 | 1.256 | $1,190.58 | 11.91% | 26 | 95.339 | 224 |
| TP_900pip | $50 | $2,529.21 | $11.29 | 1.256 | $2,381.17 | 23.81% | 26 | 95.339 | 224 |
| TP_900pip | $100 | $5,058.42 | $22.58 | 1.256 | $4,762.34 | 47.62% | 26 | 95.339 | 224 |

## Statistical validation and multiple testing

OOS versus-zero p-values are Bonferroni-corrected across the eight fixed targets. Paired target-versus-EOD p-values are Holm-corrected across the same eight targets; a second Holm family compares the other seven targets with 200 pips. Block-bootstrap intervals use the frozen seed and chronological trade blocks.

| Target | OOS R | OOS raw p | OOS Bonferroni p | Paired R vs EOD | 95% t CI R | Holm p vs EOD | Dev/val/OOS paired R |
|---|---|---|---|---|---|---|---|
| 200 | 0.343 | 0.296 | 1.000 | -0.137 | [-0.42232401953831494, 0.14754154847930162] | 1.000 | [-0.00392075591132568, 0.12337200212065882, -0.665095432416034] |
| 300 | 0.706 | 0.102 | 0.820 | -0.097 | [-0.29839707788481806, 0.10392729032683247] | 1.000 | [-0.03544153251883107, -0.016212756786237674, -0.3018437532920713] |
| 400 | 0.809 | 0.099 | 0.791 | -0.049 | [-0.18613033358809056, 0.08726720442066915] | 1.000 | [0.06086251899045778, -0.1205338353196367, -0.1989174609961217] |
| 500 | 0.940 | 0.088 | 0.703 | 0.004 | [-0.10382646320661776, 0.11094932589122336] | 1.000 | [0.12363899003936862, -0.1652448140349061, -0.06778744067461998] |
| 600 | 1.092 | 0.079 | 0.635 | 0.017 | [-0.06698903867052328, 0.10074465324502471] | 1.000 | [0.05232077035984765, -0.12141391826017524, 0.08428360668948279] |
| 700 | 1.051 | 0.082 | 0.654 | 0.039 | [-0.044052312027417585, 0.12242294110798346] | 1.000 | [0.08989076828000582, -0.06588078416640426, 0.04284050576752436] |
| 800 | 1.008 | 0.083 | 0.666 | -0.015 | [-0.043634519345878156, 0.014257522577725893] | 1.000 | [0.0, -0.05875399353630452, 0.0] |
| 900 | 1.008 | 0.083 | 0.666 | -0.007 | [-0.020031706912342136, 0.006545334241205171] | 1.000 | [0.0, -0.026972745342273927, 0.0] |

## Research questions

1. **Highest net profit:** **TP_700pip** at **$42,129.70** per 1.00 lot. This is not, by itself, a selection rule.
2. **Highest expectancy per trade:** **TP_700pip** at **$188.08** per 1.00 lot per trade. The R leader is **TP_700pip** at **+0.272R**.
3. **Best profit factor:** **TP_700pip** at **1.579**.
4. **Most manageable drawdown:** **TP_200pip** at **$9,926.56**. Read this together with drawdown percentage and fixed-risk scenarios.
5. **Sharp target-probability drop:** 200 to 300 pips in this sample, a 12.50-percentage-point adjacent decline.
6. **Higher target versus exposure:** target-versus-net-USD correlation is 0.774; target-versus-average-holding-time correlation is 0.931. Higher targets can increase holding time and exposure even when their net-profit ranking is not monotonic.
7. **Least exceptional-winner dependence:** **TP_200pip** — top-10% winners generated 13.15% of gross profit; remaining net was $10,128.87. Compare this with post-removal net values rather than relying on gross profit alone.
8. **Consistent outperformance of EOD-only:** No target was positive versus EOD in dev, validation and OOS simultaneously. Positive cohort signs are descriptive; the Holm-adjusted full paired result is the corrected test.

## Recommendation

**EOD-only is the strongest evidence-based choice among the evaluated fixed-target/EOD variants.** No fixed target has a positive Holm-adjusted paired result versus EOD, and no target is positive versus EOD in all three chronological cohorts. **TP_600pip** is only a descriptive paper-validation candidate after cost and winner-removal checks, not a proven improvement.
At **$50 risk per trade**, EOD-only nets **$2,604.73**, versus **$2,793.76** for TP_600pip. This dollar difference is exploratory and is not statistically established.

Partial profit-taking and conditional exits were not re-run by this ladder, so this report does not claim they are stronger or weaker. A like-for-like comparison requires their original Experiment 006 implementation and assumptions. Existing tests for those behaviours remain preserved.

No live deployment is recommended from these exploratory results. If a candidate is carried forward, pre-register it for prospective paper trading, keep EOD-only as the benchmark, record every eligible/blocked signal, and verify commission and swap before live-risk consideration.

## Deliverables and reproduction

- `config.json`: frozen entry, target ladder, contract, costs, splits, bootstrap and preservation scope.
- `trades/`: one CSV per target plus EOD-only and a combined ledger.
- `summary_metrics.csv/.json`, `final_target_comparison.csv`, `target_touch_analysis.csv`, `concentration.csv`, `cost_sensitivity.csv`, `statistical_tests.csv/.json`, and USD scenario CSVs/JSON.
- `charts/`: equity curves, drawdowns, target-hit distribution and holding-time charts.
- `manifest.json`: deterministic content hash and file hashes.

Run from the repository root with the backend virtual environment and `PYTHONPATH=mean-reversion-bot/backend`: `python mean-reversion-bot/backend/scripts/run_exp006_fixed_tp_ladder.py`.
