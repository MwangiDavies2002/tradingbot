# Experiment 007 — Partial profit-taking and runner management

## Scope and frozen controls

This research-only experiment uses the exact 224 Experiment 006 Short B entries. Entry mismatches against Exp006: 0; Exp004 mismatches: 0. Dataset fingerprint: `34920a6029b14868bcd037c155f7b90549ed255db441bf3f5c9c314396792d34`. Chronological split: {'dev': 112, 'val': 56, 'oos': 56}. OOS was already inspected in earlier experiments and is not fresh independent confirmation.

> USD figures are estimates. Spread and slippage are charged on every leg. Commission and swap are unverified and excluded, not asserted to be zero. No live deployment is recommended.

## Execution and accounting rules

For each short trade, partial target legs close the specified fraction at `entry − pips × 0.10`. Remaining volume retains the original ATR(60) ×2 stop unless the variant explicitly moves it to entry after the first target. Break-even becomes effective on the next M1 bar after that partial. Active-stop/target contests in one M1 candle are stop-first. Targets touched only after an earlier stop are never executed.

Each leg carries its volume fraction, gross P&L, entry cost, exit cost and net P&L. Entry cost is allocated by leg volume for reconciliation only and is charged once in the trade total. If leg volumes reconcile to the initial volume, total spread+slippage equals the established full-roundtrip cost; it is not charged again per partial. Gross profit/loss in the summary are trade-level gross P&L before costs; profit factor uses net trade P&L after costs.

## Full architecture comparison (1.00 lot, snapshot costs)

| Architecture | Trades | Gross profit | Gross loss | Net USD/lot | Expectancy USD | Expectancy R | PF | Win rate | Max DD USD | Max DD % | Avg hold | Max losses | Partial targets | Stop/EOD/BE |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EOD-only | 224 | $113,053.70 | $-65,967.00 | $38,350.70 | $171.21 | 0.233 | 1.527 | 21.88% | $16,174.37 | 94.69% | 96.665 | 26 | 0 | 175/49/0 |
| Fixed 600-pip TP | 224 | $113,407.70 | $-65,967.00 | $38,704.70 | $172.79 | 0.249 | 1.532 | 21.88% | $16,174.37 | 94.69% | 89.371 | 26 | 0 | 175/42/0 |
| Fixed 700-pip TP | 224 | $116,832.70 | $-65,967.00 | $42,129.70 | $188.08 | 0.272 | 1.579 | 21.88% | $16,174.37 | 94.69% | 91.397 | 26 | 0 | 175/44/0 |
| 25% at 200 pips; original stop | 224 | $104,476.59 | $-61,503.85 | $34,236.74 | $152.84 | 0.198 | 1.502 | 24.11% | $12,681.64 | 84.47% | 96.665 | 18 | 41 | 175/49/0 |
| 25% at 300 pips; original stop | 224 | $109,619.65 | $-64,852.20 | $36,031.45 | $160.85 | 0.208 | 1.503 | 22.77% | $14,564.07 | 92.47% | 96.665 | 21 | 26 | 175/49/0 |
| 50% at 200 pips; original stop | 224 | $99,959.82 | $-61,101.03 | $30,122.79 | $134.48 | 0.164 | 1.446 | 25.89% | $10,808.59 | 74.26% | 96.665 | 15 | 41 | 175/49/0 |
| 50% at 300 pips; original stop | 224 | $107,300.40 | $-64,852.20 | $33,712.20 | $150.50 | 0.184 | 1.471 | 22.77% | $13,207.13 | 90.26% | 96.665 | 21 | 26 | 175/49/0 |
| 25% at 200 and 25% at 400 pips; original stop | 224 | $103,383.94 | $-61,421.81 | $33,226.13 | $148.33 | 0.186 | 1.489 | 24.55% | $12,354.54 | 84.47% | 96.665 | 16 | 59 | 175/49/0 |
| 25% at 200 pips; break-even | 224 | $99,526.73 | $-61,101.03 | $29,689.70 | $132.54 | 0.163 | 1.439 | 25.89% | $11,331.26 | 82.98% | 93.567 | 15 | 41 | 166/47/11 |
| 50% at 200 pips; break-even | 224 | $96,928.45 | $-61,101.03 | $27,091.42 | $120.94 | 0.141 | 1.401 | 25.89% | $10,249.66 | 73.27% | 93.567 | 15 | 41 | 166/47/11 |
| 25% at 200 and 25% at 400 pips; break-even after first | 224 | $99,784.28 | $-61,101.03 | $29,947.25 | $133.69 | 0.161 | 1.443 | 25.89% | $11,249.66 | 82.98% | 93.567 | 15 | 58 | 166/47/11 |

## Fixed-dollar risk scenarios

Position size is calculated from the original stop distance: `lots = risk / (ATR stop distance × 100)`. Net USD values below are actual scenario estimates; complete expectancy, PF, drawdown, losing-streak and exit-count metrics are in `usd_fixed_risk_scenarios.csv`.

| Architecture | $10 net | $25 net | $50 net | $100 net | $50 expectancy | $50 PF | $50 max DD |
|---|---|---|---|---|---|---|---|
| EOD-only | $520.95 | $1,302.37 | $2,604.73 | $5,209.47 | $11.63 | 1.264 | $2,381.17 |
| Fixed 600-pip TP | $558.75 | $1,396.88 | $2,793.76 | $5,587.53 | $12.47 | 1.283 | $2,381.17 |
| Fixed 700-pip TP | $608.72 | $1,521.80 | $3,043.61 | $6,087.22 | $13.59 | 1.308 | $2,381.17 |
| 25% at 200 pips; original stop | $444.01 | $1,110.02 | $2,220.04 | $4,440.08 | $9.91 | 1.236 | $2,166.42 |
| 25% at 300 pips; original stop | $466.50 | $1,166.24 | $2,332.48 | $4,664.95 | $10.41 | 1.239 | $2,353.41 |
| 50% at 200 pips; original stop | $367.07 | $917.67 | $1,835.34 | $3,670.68 | $8.19 | 1.195 | $1,951.67 |
| 50% at 300 pips; original stop | $412.04 | $1,030.11 | $2,060.22 | $4,120.44 | $9.20 | 1.211 | $2,325.64 |
| 25% at 200 and 25% at 400 pips; original stop | $416.33 | $1,040.81 | $2,081.63 | $4,163.26 | $9.29 | 1.221 | $2,166.42 |
| 25% at 200 pips; break-even | $365.59 | $913.97 | $1,827.94 | $3,655.87 | $8.16 | 1.195 | $2,128.92 |
| 50% at 200 pips; break-even | $314.79 | $786.97 | $1,573.94 | $3,147.88 | $7.03 | 1.168 | $1,926.67 |
| 25% at 200 and 25% at 400 pips; break-even after first | $361.43 | $903.57 | $1,807.14 | $3,614.28 | $8.07 | 1.192 | $2,128.92 |

## Winner concentration, costs and chronological cohorts

| Architecture | Net after top 2 | Net after top 10% winners | Top-10% winner share | Net at 2× costs | Dev R | Val R | OOS R |
|---|---|---|---|---|---|---|---|
| EOD-only | $22,507.00 | $5,558.70 | 29.504 | $29,614.70 | -0.104 | 0.131 | 1.008 |
| Fixed 600-pip TP | $26,782.70 | $8,899.70 | 26.732 | $29,968.70 | -0.052 | 0.009 | 1.092 |
| Fixed 700-pip TP | $28,207.70 | $7,324.70 | 30.286 | $33,393.70 | -0.014 | 0.065 | 1.051 |
| 25% at 200 pips; original stop | $21,373.47 | $3,351.74 | 30.170 | $25,500.74 | -0.105 | 0.162 | 0.842 |
| 25% at 300 pips; original stop | $22,668.18 | $3,646.45 | 30.089 | $27,295.45 | -0.113 | 0.127 | 0.933 |
| 50% at 200 pips; original stop | $20,239.94 | $5,610.79 | 25.090 | $21,386.79 | -0.106 | 0.192 | 0.675 |
| 50% at 300 pips; original stop | $22,829.35 | $6,200.20 | 26.124 | $24,976.20 | -0.122 | 0.123 | 0.857 |
| 25% at 200 and 25% at 400 pips; original stop | $22,343.28 | $5,714.13 | 27.175 | $24,490.13 | -0.090 | 0.131 | 0.792 |
| 25% at 200 pips; break-even | $19,741.45 | $2,829.72 | 27.615 | $20,953.70 | -0.105 | 0.021 | 0.842 |
| 50% at 200 pips; break-even | $19,151.92 | $5,262.77 | 23.058 | $18,355.42 | -0.106 | 0.098 | 0.675 |
| 25% at 200 and 25% at 400 pips; break-even after first | $21,007.75 | $5,118.60 | 25.459 | $21,211.25 | -0.090 | 0.032 | 0.792 |

Winner removal uses net USD per 1.00 lot and recomputes the remaining ledger. Top-10% removal uses the ceiling of 10% of winners. Full top-1/2/5/10/20 and percentage-removal metrics are in `concentration.csv`.

## Paired statistical comparison versus EOD-only

| Architecture | Paired mean R | 95% t CI R | Raw p | Holm p | Paired USD/lot mean | Dev/val/OOS paired R |
|---|---|---|---|---|---|---|
| Fixed 600-pip TP | 0.017 | [-0.06698903867052328, 0.10074465324502471] | 0.692 | 1.000 | 1.580 | [0.05232077035984765, -0.12141391826017524, 0.08428360668948279] |
| Fixed 700-pip TP | 0.039 | [-0.044052312027417585, 0.12242294110798346] | 0.355 | 1.000 | 16.871 | [0.08989076828000582, -0.06588078416640426, 0.04284050576752436] |
| 25% at 200 pips; original stop | -0.034 | [-0.1055810048845787, 0.0368853871198254] | 0.343 | 1.000 | -18.366 | [-0.0009801889778314357, 0.030843000530164748, -0.16627385810400844] |
| 25% at 300 pips; original stop | -0.024 | [-0.07459926947120447, 0.025981822581708124] | 0.342 | 1.000 | -10.354 | [-0.008860383129707786, -0.0040531891965594, -0.07546093832301773] |
| 50% at 200 pips; original stop | -0.069 | [-0.21116200976915744, 0.07377077423965078] | 0.343 | 1.000 | -36.732 | [-0.0019603779556628714, 0.061686001060329454, -0.332547716208017] |
| 50% at 300 pips; original stop | -0.049 | [-0.14919853894240898, 0.05196364516341625] | 0.342 | 1.000 | -20.708 | [-0.017720766259415547, -0.008106378393118776, -0.15092187664603562] |
| 25% at 200 and 25% at 400 pips; original stop | -0.047 | [-0.14230560024399325, 0.04889420018738462] | 0.337 | 1.000 | -22.878 | [0.014235440769782995, 0.0007095417002555797, -0.21600322335303887] |
| 25% at 200 pips; break-even | -0.069 | [-0.23531156404954723, 0.0965976876365492] | 0.411 | 1.000 | -38.665 | [-0.0004969554678701606, -0.11015998378624728, -0.16627385810400844] |
| 50% at 200 pips; break-even | -0.092 | [-0.28654455012018226, 0.10247447549184574] | 0.352 | 1.000 | -50.265 | [-0.0016382222823553322, -0.0323159884839453, -0.332547716208017] |
| 25% at 200 and 25% at 400 pips; break-even after first | -0.071 | [-0.24366646767949743, 0.10123953940655447] | 0.417 | 1.000 | -37.515 | [0.01471867427974427, -0.0982879817523356, -0.21600322335303887] |

Holm correction covers every non-EOD architecture. Block-bootstrap intervals and cohort-level statistics are in `statistical_tests.csv/.json`. A high full-sample net profit alone is not a winning criterion.

## USD reconciliation

All 77 baseline and fixed-risk reconciliation rows passed: True. The reconciliation checks initial versus exit volume, gross P&L, costs and net P&L at the leg and trade levels. See `usd_reconciliation.csv` and `legs/` for the underlying records.

## Decision rules and verdict

| Rule | Requirement |
|---|---|
| positive_after_2x_costs | full-sample net USD and expectancy R remain positive at 2× modelled costs |
| winner_resilience | net remains positive after removing both the top 2 and top 10% of winners |
| drawdown_rule | drawdown is not materially worse than EOD-only (> 25%) unless expectancy R improves |
| cohort_consistency | dev, validation and OOS expectancy R are all positive |
| statistical_improvement | paired mean R is positive and Holm-adjusted p < 0.05 versus EOD-only |

| Candidate | 2× costs positive | Winner resilient | Drawdown rule | Cohorts consistent | Holm improvement | Meets all |
|---|---|---|---|---|---|---|
| P_25_200 | True | True | True | False | False | False |
| P_25_300 | True | True | True | False | False | False |
| P_50_200 | True | True | True | False | False | False |
| P_50_300 | True | True | True | False | False | False |
| P_25_200_25_400 | True | True | True | False | False | False |
| BE_25_200 | True | True | True | False | False | False |
| BE_50_200 | True | True | True | False | False | False |
| BE_25_200_25_400 | True | True | True | False | False | False |

**Verdict: no_robust_improvement.** No partial-exit architecture meets all prespecified cost, winner-removal, drawdown, cohort and corrected paired-test gates. No robust improvement has been demonstrated.

If a candidate is carried forward, it requires prospective paper validation with verified commission and swap. This exploratory result does not justify live deployment.

## Deliverables and reproduction

- `config.json`: frozen entries, architectures, costs, splits, decision rules and command.
- `trades/` and `legs/`: trade-level and exit-leg CSVs for every architecture.
- `summary_metrics.csv/.json`, `architecture_comparison.csv`, `usd_accounting.json`, `usd_reconciliation.csv`, `concentration.csv`, `cost_sensitivity.csv`, `cohort_metrics.csv`, and `statistical_tests.csv/.json`.
- `charts/`: equity curves, drawdowns, partial-target counts and cohort expectancy.
- `manifest.json` and `reproducibility.json`: deterministic hashes and repeat verification.

Run from the repository root: `PYTHONPATH=mean-reversion-bot/backend backend/.venv/Scripts/python.exe backend/scripts/run_exp007_partial.py`
