# Experiment 005 — Exit architecture validation

## Scope and evidence status

This is a research-only comparison of exit architectures using the exact frozen Experiment 004 Short B entry snapshot. The entry condition, NY UTC session restriction, one-trade-per-day cap, next-bar-open execution, ATR(60) ×2 stop, dataset, and chronological splits were preserved. Every replayed trade is short. The source Exp004 configuration contains a stale family-level `direction: long`; the short-only mode and control row execute short, and this run explicitly resolves the effective direction to `short` without changing the entry rule.

Dataset: 699,522 XAUUSD M1 bars, 2024-12-01 23:00:00+00:00 through 2026-11-22 23:59:00+00:00, fingerprint `34920a6029b14868bcd037c155f7b90549ed255db441bf3f5c9c314396792d34`. The frozen replay matched all 224 stored Exp004 control entries with 0 mismatches. The chronological split audit also matches Exp004: {'dev': 112, 'val': 56, 'oos': 56}.

> OOS was already inspected in Experiment 004 and is inspected again here. It is exploratory, not untouched independent confirmation. USD figures are estimates: spread and slippage are modelled, while commission and swap are unverified and excluded from the arithmetic rather than asserted to be zero.

## Primary question: 200-pip TP versus EOD-only

At 1.00 lot under snapshot costs, A makes **$21,894.87** versus B at **$38,350.70**, a difference of **$-16,455.83**. The paired mean difference is **-0.137R** (-73.46 USD/lot per trade), with t 95% CI [-0.422, +0.148]R and Holm-adjusted p=1.
OOS expectancy is A +0.343R (n=56) versus B +1.008R (n=56). A positive paired difference means the fixed target helped in this sample; it does not by itself establish a durable edge.

## Consolidated comparison (1.00 lot, snapshot costs)

| Metric | A 200pip | B EOD | C 1R | C 2R | C 3R | D trail 1R/0.5R | D trail 1R/1R | D trail 2R/0.5R | D trail 2R/1R | E 30m | E 60m | E 120m | E 240m |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Trades | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 | 224 |
| Net USD | 21,894.870 | 38,350.700 | -3,795.160 | 3,244.110 | 7,802.913 | 24.845 | -4,916.019 | 6,782.102 | 7,455.961 | 2,836.690 | 17,091.327 | 21,559.294 | 30,477.804 |
| USD expectancy/trade | 97.745 | 171.208 | -16.943 | 14.483 | 34.834 | 0.111 | -21.947 | 30.277 | 33.286 | 12.664 | 76.301 | 96.247 | 136.062 |
| Expectancy (R) | 0.095 | 0.233 | -0.116 | -0.067 | -0.036 | -0.078 | -0.120 | -0.031 | -0.017 | -0.016 | 0.086 | 0.137 | 0.208 |
| Profit factor | 1.324 | 1.527 | 0.916 | 1.055 | 1.117 | 1.001 | 0.893 | 1.114 | 1.125 | 1.053 | 1.278 | 1.304 | 1.424 |
| Max DD USD | 9,926.557 | 16,174.370 | 7,573.710 | 10,381.127 | 12,150.513 | 6,569.135 | 9,631.299 | 10,381.927 | 11,678.380 | 9,199.473 | 11,597.967 | 14,700.057 | 14,700.057 |
| Max DD % | 57.294 | 94.687 | 75.737 | 95.615 | 76.106 | 65.691 | 88.481 | 81.587 | 72.745 | 63.449 | 61.643 | 63.591 | 80.167 |
| Win rate | 25.893 | 21.875 | 50.446 | 35.268 | 27.679 | 50.446 | 42.411 | 35.268 | 35.268 | 35.714 | 29.464 | 23.661 | 22.768 |
| TP hit rate | 18.304 | 0.000 | 50.446 | 35.268 | 26.339 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| SL hit rate | 74.107 | 78.125 | 49.554 | 64.732 | 72.321 | 49.554 | 50.000 | 64.732 | 64.732 | 55.804 | 66.071 | 75.446 | 76.786 |
| Avg holding min | 51.902 | 96.665 | 9.750 | 21.732 | 31.246 | 10.871 | 14.192 | 22.732 | 25.487 | 17.634 | 29.344 | 46.116 | 73.103 |
| Top-1 winner share % | 2.192 | 8.826 | 2.247 | 3.031 | 3.602 | 4.975 | 6.100 | 3.397 | 5.677 | 4.793 | 6.197 | 7.856 | 6.681 |

SL hit rate means the initial ATR stop. Trailing-stop exits are reported separately in `summary_metrics.csv` and the trade CSVs. Drawdown percentage uses a fixed $10,000 starting account and peak-to-trough equity, including the initial capital peak. Rates in this table are percentages; the JSON/CSV rate fields retain fractional units. EOD preserves Exp004's Europe/Berlin session-date/minute-1395 rule and uses the last available bar if the feed ends earlier. USD-per-lot and R rankings can differ because ATR stop distances vary across trades.

## 200-pip target investigation

Of 224 eligible entries, 81 (36.2%) reached +200 pips on the hypothetical entry-to-EOD path. The 200-pip target was reached before the initial stop in 41 cases (50.6% of those reaching 200). 166 trades (74.1% of all) were stopped before reaching 200. Same-M1-candle TP/SL ambiguity affects 0 reaching trades; stop-first was used conservatively.

| Target (pips) | Trades reached | % of all | Median minutes |
|---|---|---|---|
| 50 | 167 | 74.554 | 18.000 |
| 100 | 124 | 55.357 | 47.000 |
| 150 | 102 | 45.536 | 70.000 |
| 200 | 81 | 36.161 | 90.000 |
| 250 | 66 | 29.464 | 109.000 |
| 300 | 53 | 23.661 | 121.000 |

Among trades reaching 200 pips, 96.3% subsequently gave back the 200-pip level and 97.5% gave back at least 50 pips from their running peak close. Median time to 200 pips was 90.0 minutes; median MFE/MAE was 118.4/108.5 pips. Median profit given back before EOD was 124.9 pips. These path statistics are hypothetical and can include movement after a stop or target would have exited the trade.

## Profit concentration and robustness

| Variant | Top 1 winner % | Top 5 winner % | Net after top 20 | Net after top 10% winners | OOS expectancy R |
|---|---|---|---|---|---|
| A_200pip_TP | 2.192 | 10.959 | -17,325.130 | 10,128.870 | 0.343 |
| B_EOD_only | 8.826 | 29.504 | -44,898.800 | 5,558.700 | 1.008 |
| C_1R_TP | 2.247 | 10.111 | -17,355.770 | -12,867.070 | -0.001 |
| C_2R_TP | 3.031 | 13.136 | -22,552.683 | -9,422.563 | 0.232 |
| C_3R_TP | 3.602 | 15.708 | -28,646.877 | -7,913.657 | 0.107 |
| D_trail_after1R_0.5R | 4.975 | 17.590 | -19,464.631 | -14,178.433 | 0.074 |
| D_trail_after1R_1R | 6.100 | 22.200 | -28,167.386 | -20,225.276 | 0.102 |
| D_trail_after2R_0.5R | 3.397 | 14.649 | -22,963.823 | -7,774.846 | 0.254 |
| D_trail_after2R_1R | 5.677 | 19.675 | -26,469.629 | -10,593.843 | 0.291 |
| E_30m | 4.793 | 19.930 | -29,306.410 | -13,650.310 | 0.301 |
| E_60m | 6.197 | 26.590 | -31,470.673 | -9,320.973 | 0.575 |
| E_120m | 7.856 | 26.321 | -40,640.606 | -5,993.906 | 0.646 |
| E_240m | 6.681 | 28.610 | -44,459.096 | -3,033.496 | 1.121 |

The removal tables in `summary_metrics.json` also remove the top 1, 5 and 10 winners and the top 1% of winners, and recompute expectancy, profit factor and drawdown. A fixed 200-pip target can reduce dependence on a few runners only if its concentration shares and post-removal results are better than EOD-only; the table should be read directly rather than assumed.

## USD sizing and costs

Contract conversion: 1 pip = 0.10 USD/oz; 1.00 lot = 100 oz; 1 pip = $10 per 1.00 lot; 200 pips = $2,000 gross per 1.00 lot before costs. Lot scenarios are linear: 0.01, 0.05, 0.10, 0.50 and 1.00 lot. Fixed-risk scenarios set lots = risk / (ATR stop distance × 100), so a full initial stop loses the selected risk before transaction costs.

| Variant | $10 risk net | $25 risk net | $50 risk net | $100 risk net | $50 risk expectancy | $50 risk max DD |
|---|---|---|---|---|---|---|
| A_200pip_TP | 213.190 | 532.976 | 1,065.951 | 2,131.903 | 4.759 | 1,522.161 |
| B_EOD_only | 520.947 | 1,302.367 | 2,604.733 | 5,209.466 | 11.628 | 2,381.170 |
| C_1R_TP | -260.481 | -651.203 | -1,302.406 | -2,604.812 | -5.814 | 1,528.774 |
| C_2R_TP | -150.481 | -376.203 | -752.406 | -1,504.812 | -3.359 | 1,850.224 |
| C_3R_TP | -80.411 | -201.026 | -402.053 | -804.106 | -1.795 | 1,818.153 |
| D_trail_after1R_0.5R | -175.574 | -438.934 | -877.868 | -1,755.736 | -3.919 | 1,311.332 |
| D_trail_after1R_1R | -268.228 | -670.569 | -1,341.138 | -2,682.275 | -5.987 | 1,803.103 |
| D_trail_after2R_0.5R | -69.195 | -172.986 | -345.973 | -691.945 | -1.545 | 1,562.423 |
| D_trail_after2R_1R | -38.833 | -97.083 | -194.167 | -388.334 | -0.867 | 1,477.490 |
| E_30m | -34.892 | -87.229 | -174.458 | -348.916 | -0.779 | 1,362.848 |
| E_60m | 193.342 | 483.355 | 966.710 | 1,933.421 | 4.316 | 1,602.291 |
| E_120m | 306.606 | 766.515 | 1,533.031 | 3,066.062 | 6.844 | 1,603.295 |
| E_240m | 466.167 | 1,165.416 | 2,330.833 | 4,661.666 | 10.406 | 2,103.489 |

In plain dollars at **$50 risk per trade**, A/B/E_240m net **$1,065.95 / $2,604.73 / $2,330.83**, with expectancies of **$4.76 / $11.63 / $10.41 per trade**. Their maximum drawdowns are **$1,522.16 / $2,381.17 / $2,103.49**.

Complete lot and fixed-risk metrics—including expectancy, profit factor, drawdown USD/%; losing streak; holding time; trade count; and TP/SL/EOD rates—are in `usd_lot_scenarios.csv`, `usd_fixed_risk_scenarios.csv`, and `usd_accounting.json`.

## Statistical and regime results

`statistical_tests.csv` contains dev/validation/OOS/full expectancy, t intervals, circular block-bootstrap intervals, OOS Bonferroni corrections, and paired Holm corrections versus EOD-only. `regime_metrics.csv` contains descriptive high/low volatility, trending/ranging, bullish/bearish HTF, UTC session/NY bucket, monthly and yearly results. No exit parameter was optimised separately by regime.

Higher-cost sensitivity multiplies the modelled spread+slippage round trip by 1.5 and 2.0. It does not hide unknown commission or swap; those remain additional unmodelled costs.

## Decision

### 1. Does the fixed 200-pip TP beat EOD-only?

**No in this sample.** A trails B by **$16,455.83 per 1.00 lot** over the full ledger and by **-0.137R** per paired trade. The paired t interval is [-0.422, +0.148]R and the Holm-adjusted p-value is 1; this is not statistically significant evidence for A.

### 2. Does it improve consistency or merely cut runners short?

It improves two consistency measures: A's largest-winner share is **2.19%** versus B's **8.83%**, and A's maximum drawdown is **$9,926.56** versus **$16,174.37**. After removing the top 10% of winners, A retains **$10,128.87** versus B's **$5,558.70**. But A also gives up **$16,455.83** of total full-sample profit and has lower OOS expectancy (+0.343R versus +1.008R). The path data show why: 81 trades reached 200 pips, but only 41 reached it before the stop; 78 of the 200-pip hits subsequently gave back that level. So the target reduces dependence on a few runners, but in this ledger it cuts off more profitable continuation than it saves.

### 3. Which architecture has the strongest risk-adjusted performance?

There is no statistically corrected single winner. Descriptively, **B_EOD_only** has the highest full-sample net USD and profit factor, while **E_240m** has the highest OOS expectancy. The comparison below keeps those claims separate; fixed-risk results use a different position-size weighting and are not interchangeable with 1.00-lot results.

| Variant | Full net USD/lot | OOS expectancy R | Profit factor | Max DD USD/lot | Net after top 10% winners | Net at 2× costs |
|---|---|---|---|---|---|---|
| A_200pip_TP | 21,894.870 | 0.343 | 1.324 | 9,926.557 | 10,128.870 | 13,158.870 |
| B_EOD_only | 38,350.700 | 1.008 | 1.527 | 16,174.370 | 5,558.700 | 29,614.700 |
| E_240m | 30,477.804 | 1.121 | 1.424 | 14,700.057 | -3,033.496 | 21,741.804 |

All paired alternatives versus EOD-only have Holm-adjusted p=1.0 in this run, and the OOS Bonferroni family does not establish a significant winner. E_240m is therefore an exploratory OOS candidate, not a proven improvement over B.

### 4. Do results survive costs and exceptional-winner removal?

At 2× modelled spread+slippage, the positive full-sample variants are: A_200pip_TP, B_EOD_only, E_60m, E_120m, E_240m. After also requiring positive net after removing the top 10% of winners and positive OOS expectancy, the surviving variants are: A_200pip_TP, B_EOD_only. After removing the top 20 winners, the positive variants are: none. Thus the result is not robust to every reasonable definition of exceptional-winner dependence. Unknown commission and swap would reduce these figures further.

### 5. Is prospective paper trading justified?

**At most, yes as a new prospective validation experiment—not as confirmation and not for live deployment.** If a paper-trading step is desired, pre-register B_EOD_only and E_240m as separate candidates, keep A_200pip_TP as the benchmark, record every eligible and blocked signal, and supply verified commission/swap before evaluating live risk. The current OOS window was already inspected and no parameter should be tuned on it.

### Descriptive regime read (not optimised)

| Variant | Dimension | Regime | Trades | Net USD/lot | Expectancy R |
|---|---|---|---|---|---|
| A_200pip_TP | volatility | high | 195 | 26,248.320 | 0.228 |
| A_200pip_TP | volatility | low | 29 | -4,353.450 | -0.796 |
| A_200pip_TP | trend | trending | 83 | 17,062.390 | 0.387 |
| A_200pip_TP | trend | ranging | 141 | 4,832.481 | -0.076 |
| A_200pip_TP | htf_bias | bearish | 98 | 12,321.284 | 0.177 |
| A_200pip_TP | htf_bias | bullish | 126 | 9,573.587 | 0.032 |
| B_EOD_only | volatility | high | 195 | 42,704.150 | 0.386 |
| B_EOD_only | volatility | low | 29 | -4,353.450 | -0.796 |
| B_EOD_only | trend | trending | 83 | 34,535.610 | 0.709 |
| B_EOD_only | trend | ranging | 141 | 3,815.091 | -0.048 |
| B_EOD_only | htf_bias | bearish | 98 | 32,413.554 | 0.719 |
| B_EOD_only | htf_bias | bullish | 126 | 5,937.147 | -0.146 |
| E_240m | volatility | high | 195 | 34,831.254 | 0.358 |
| E_240m | volatility | low | 29 | -4,353.450 | -0.796 |
| E_240m | trend | trending | 83 | 26,328.567 | 0.592 |
| E_240m | trend | ranging | 141 | 4,149.237 | -0.018 |
| E_240m | htf_bias | bearish | 98 | 27,134.430 | 0.618 |
| E_240m | htf_bias | bullish | 126 | 3,343.373 | -0.110 |

Monthly and yearly breakdowns, NY buckets, and OOS regime columns are in `regime_metrics.csv`. These are descriptive associations, not separately optimised exit rules.

## Deliverables and reproduction

- `config.json`: complete frozen entry, exit, contract, cost, split and bootstrap configuration.
- `trades/`: one trade-level CSV per exit variant plus `trades_all_variants.csv`.
- `summary_metrics.csv/.json`, `statistical_tests.csv/.json`, `usd_accounting.json`, `regime_metrics.csv`, and `target_investigation.json`.
- `charts/`: equity curves, drawdowns, MFE/MAE and target-hit distribution.
- `manifest.json`: file hashes and deterministic result fingerprint.

Run from the repository root with the backend virtual environment and `PYTHONPATH=mean-reversion-bot/backend`: `python mean-reversion-bot/backend/scripts/run_exp005_exit_architecture.py`.
