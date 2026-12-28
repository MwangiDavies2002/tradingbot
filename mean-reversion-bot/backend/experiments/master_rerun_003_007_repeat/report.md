# Master XAUUSD Short Experiments 003–007 — $50 account rerun

## Scope and integrity

This is a historical account simulation, not a live-trading recommendation. It uses the XAUUSD Short A/B lab lineage and excludes the unrelated macro CPI studies with the same experiment numbers. The original entries, exits, dataset, cost assumptions, and chronological splits are preserved.

Source audit passed: **True**. Dataset fingerprint: `34920a6029b14868bcd037c155f7b90549ed255db441bf3f5c9c314396792d34`. The audit covers 52 variants, the Exp004 frozen-entry replay, the Exp003 improved/Exp005–007 entry-signature chain, cohort counts, and non-overlapping trades.

The account grid replays the immutable original trade ledgers. It does not silently regenerate or optimise entries or exits. A separate original-engine replay utility is provided at `backend/scripts/verify_master_rerun_sources.py`; its results are referenced below when available.

## Broker and accounting assumptions

The stored XAUUSD snapshot specifies 100 oz per 1.00 lot, 0.01 minimum lots, 0.01 lot steps, and 10 maximum lots. It is a stored snapshot, not a live broker revalidation. Primary runs leave margin unassessed because leverage, margin-call, and stop-out rules are unavailable. Separate 100/200/500-leverage runs are explicit assumptions with a 100% margin-call threshold and zero-equity stop-out threshold.

Original spread and slippage ledgers are preserved. Commission and swap are unverified and excluded from the original modelled arithmetic; they are not asserted to be zero in live trading. Cost multipliers 1.5× and 2× multiply the original gross cost components, never net P&L.

Position size is requested risk divided by the original stop distance times 100, then floored to the broker step. It is never rounded upward. Below-minimum signals are retained as untradeable with zero P&L; later signals are still evaluated. Margin failures, margin calls, stop-outs, and depletion halt later execution. An exact zero balance is depletion immediately. Partial target legs are floored and their rounding residual is carried to the final leg.

`survived_complete_period` means no depletion or margin halt. It does **not** mean every signal was executable. `executed_complete_period` is the stricter field; no primary stored-snapshot scenario executes every source signal.

## Headline results — 1× costs, no winner removal, stored snapshot

| Risk | Variants | With executions | All signals executed | Final > $50 | Depleted/margin-halted | Best final with executions | Worst final |
|---|---|---|---|---|---|---|---|
| 0.5% | 52 | 0 | 0 | 0 | 0 | — | $50.00 |
| 1% | 52 | 2 | 0 | 0 | 0 | $45.10 | $44.21 |
| 2% | 52 | 12 | 0 | 0 | 0 | $43.75 | $21.63 |
| 5% | 52 | 52 | 0 | 0 | 0 | $31.84 | $7.74 |
| $10 | 52 | 52 | 0 | 0 | 52 | $0.00 | $0.00 |
| $25 | 52 | 52 | 0 | 0 | 52 | $0.00 | $0.00 |
| $50 | 52 | 52 | 0 | 0 | 52 | $0.00 | $0.00 |
| $100 | 52 | 52 | 0 | 0 | 52 | $0.00 | $0.00 |

The $50 starting balance is not a viable full-signal account under the stored minimum-lot rule. Low percentage-risk rows often contain only untradeable signals, which is why a flat $50 balance must not be interpreted as a profitable backtest.

## Master comparison — primary 5% risk scenarios

The complete 6,240-row scenario grid is in `master_comparison.csv`; this table is the primary 5% subset. Risk percentages in CSV files are fractions of current equity (0.05 = 5%).

| Strategy | Risk | Start | Final | Net P/L | Return % | Max DD % | Blow-up? | Survived? |
|---|---|---|---|---|---|---|---|---|
| Exp003 exp003_short_a | 5% | $50.00 | $10.98 | -$39.02 | -78.04 | 78.04 | no | yes |
| Exp003 exp003_short_a@1pd | 5% | $50.00 | $11.26 | -$38.74 | -77.47 | 77.47 | no | yes |
| Exp003 exp003_short_a@improved | 5% | $50.00 | $23.82 | -$26.18 | -52.36 | 52.36 | no | yes |
| Exp003 exp003_short_a@nolondon | 5% | $50.00 | $11.26 | -$38.74 | -77.47 | 77.47 | no | yes |
| Exp003 exp003_short_a@ny | 5% | $50.00 | $25.60 | -$24.40 | -48.81 | 76.30 | no | yes |
| Exp003 exp003_short_a@stop150 | 5% | $50.00 | $7.84 | -$42.16 | -84.32 | 84.32 | no | yes |
| Exp003 exp003_short_a@stop300 | 5% | $50.00 | $17.10 | -$32.90 | -65.81 | 65.81 | no | yes |
| Exp003 exp003_short_a@volmid | 5% | $50.00 | $12.80 | -$37.20 | -74.40 | 78.70 | no | yes |
| Exp003 exp003_short_b | 5% | $50.00 | $10.78 | -$39.22 | -78.44 | 78.44 | no | yes |
| Exp003 exp003_short_b@1pd | 5% | $50.00 | $12.49 | -$37.51 | -75.02 | 75.02 | no | yes |
| Exp003 exp003_short_b@improved | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp003 exp003_short_b@nolondon | 5% | $50.00 | $11.10 | -$38.90 | -77.81 | 77.81 | no | yes |
| Exp003 exp003_short_b@ny | 5% | $50.00 | $24.40 | -$25.60 | -51.20 | 85.35 | no | yes |
| Exp003 exp003_short_b@stop150 | 5% | $50.00 | $7.74 | -$42.26 | -84.52 | 84.52 | no | yes |
| Exp003 exp003_short_b@stop300 | 5% | $50.00 | $16.83 | -$33.17 | -66.34 | 66.34 | no | yes |
| Exp003 exp003_short_b@volmid | 5% | $50.00 | $13.77 | -$36.23 | -72.46 | 76.86 | no | yes |
| Exp004 exp004_b@er_neg | 5% | $50.00 | $27.26 | -$22.74 | -45.48 | 45.48 | no | yes |
| Exp004 exp004_b@er_pos | 5% | $50.00 | $30.80 | -$19.20 | -38.41 | 38.41 | no | yes |
| Exp004 exp004_b_control | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp005 A_200pip_TP | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp005 B_EOD_only | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp005 C_1R_TP | 5% | $50.00 | $29.31 | -$20.69 | -41.38 | 41.38 | no | yes |
| Exp005 C_2R_TP | 5% | $50.00 | $30.61 | -$19.39 | -38.78 | 38.78 | no | yes |
| Exp005 C_3R_TP | 5% | $50.00 | $27.92 | -$22.08 | -44.16 | 44.16 | no | yes |
| Exp005 D_trail_after1R_0.5R | 5% | $50.00 | $30.33 | -$19.67 | -39.34 | 39.34 | no | yes |
| Exp005 D_trail_after1R_1R | 5% | $50.00 | $31.67 | -$18.33 | -36.67 | 36.67 | no | yes |
| Exp005 D_trail_after2R_0.5R | 5% | $50.00 | $30.34 | -$19.66 | -39.33 | 39.33 | no | yes |
| Exp005 D_trail_after2R_1R | 5% | $50.00 | $30.53 | -$19.47 | -38.95 | 41.80 | no | yes |
| Exp005 E_120m | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 51.45 | no | yes |
| Exp005 E_240m | 5% | $50.00 | $25.22 | -$24.78 | -49.57 | 50.13 | no | yes |
| Exp005 E_30m | 5% | $50.00 | $31.08 | -$18.92 | -37.84 | 37.84 | no | yes |
| Exp005 E_60m | 5% | $50.00 | $31.84 | -$18.16 | -36.32 | 40.58 | no | yes |
| Exp006 B_EOD_only | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_200pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_300pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_400pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_500pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_600pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_700pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_800pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp006 TP_900pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 BE_25_200 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 BE_25_200_25_400 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 BE_50_200 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 B_EOD_only | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 P_25_200 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 P_25_200_25_400 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 P_25_300 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 P_50_200 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 P_50_300 | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 TP_600pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |
| Exp007 TP_700pip | 5% | $50.00 | $24.82 | -$25.18 | -50.37 | 50.37 | no | yes |

## Robustness to costs and winner removal

The following aggregates cover all primary stored-snapshot risk scenarios. Winner removal removes only the highest original net-USD winners and preserves chronological order; it does not remove losses.

| Cost | Winners removed | Rows | Final > $50 | Depleted/margin-halted | Best final with executions |
|---|---|---|---|---|---|
| 1× | 0 | 416 | 0 | 208 | $45.10 |
| 1× | 1 | 416 | 0 | 208 | $45.10 |
| 1× | 5 | 416 | 0 | 208 | $45.10 |
| 1× | 10 | 416 | 0 | 208 | $45.10 |
| 1.5× | 0 | 416 | 0 | 208 | $44.17 |
| 1.5× | 1 | 416 | 0 | 208 | $44.17 |
| 1.5× | 5 | 416 | 0 | 208 | $44.17 |
| 1.5× | 10 | 416 | 0 | 208 | $44.17 |
| 2× | 0 | 416 | 0 | 208 | $43.95 |
| 2× | 1 | 416 | 0 | 208 | $43.95 |
| 2× | 5 | 416 | 0 | 208 | $43.95 |
| 2× | 10 | 416 | 0 | 208 | $43.95 |

No primary stored-snapshot scenario finishes above $50, including the 1.5× and 2× cost cases and the winner-removal cases. This is a robustness result for the account simulation, not a substitute for the original per-lot statistical tests preserved under `original_statistics/`.

## Monthly balances

Monthly balances use actual cash-flow/exit timestamps and carry flat balances through months without trades. The table shows the best primary 5% account with executions and the frozen Exp004 control. `monthly_balances.csv` contains every scenario and month.

| Month | Exp005 E_60m — 5% | Exp004 exp004_b_control — 5% |
|---|---|---|
| 2024-12 | $50.00 | $50.00 |
| 2025-01 | $53.32 | $44.68 |
| 2025-02 | $41.18 | $34.86 |
| 2025-03 | $43.65 | $31.82 |
| 2025-04 | $50.52 | $31.82 |
| 2025-05 | $40.60 | $31.82 |
| 2025-06 | $40.60 | $31.82 |
| 2025-07 | $33.51 | $26.49 |
| 2025-08 | $33.51 | $26.49 |
| 2025-09 | $31.84 | $24.82 |
| 2025-10 | $31.84 | $24.82 |
| 2025-11 | $31.84 | $24.82 |
| 2025-12 | $31.84 | $24.82 |
| 2026-01 | $31.84 | $24.82 |
| 2026-02 | $31.84 | $24.82 |
| 2026-03 | $31.84 | $24.82 |
| 2026-04 | $31.84 | $24.82 |
| 2026-05 | $31.84 | $24.82 |
| 2026-06 | $31.84 | $24.82 |
| 2026-07 | $31.84 | $24.82 |
| 2026-08 | $31.84 | $24.82 |
| 2026-09 | $31.84 | $24.82 |
| 2026-10 | $31.84 | $24.82 |
| 2026-11 | $31.84 | $24.82 |

## Capital required

These are minimum-equity estimates for every original signal to clear the stored minimum-lot formula before margin and partial-leg constraints. They are feasibility estimates, not recommended deposits. Actual broker margin, commission, swap, and execution constraints can require more capital.

| Risk | Minimum across variants | Median across variants | Maximum across variants | Exp004 control |
|---|---|---|---|---|
| 0.5% | $1,809.03 | $1,939.95 | $10,963.77 | $1,939.95 |
| 1% | $904.51 | $969.97 | $5,481.89 | $969.97 |
| 2% | $452.26 | $484.99 | $2,740.94 | $484.99 |
| 5% | $180.90 | $193.99 | $1,096.38 | $193.99 |

## Leverage sensitivity is not broker verification

| Assumed broker | Risk | Completed | Margin call | Margin failure | Depleted | Highest final (not necessarily survived) |
|---|---|---|---|---|---|---|
| assumed_leverage_100 | 0.5% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_100 | 1% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_100 | 2% | 50 | 2 | 0 | 0 | $50.00 |
| assumed_leverage_100 | 5% | 0 | 22 | 30 | 0 | $53.12 |
| assumed_leverage_200 | 0.5% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_200 | 1% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_200 | 2% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_200 | 5% | 42 | 10 | 0 | 0 | $39.35 |
| assumed_leverage_500 | 0.5% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_500 | 1% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_500 | 2% | 52 | 0 | 0 | 0 | $50.00 |
| assumed_leverage_500 | 5% | 52 | 0 | 0 | 0 | $31.84 |
| assumed_leverage_100 | $10 fixed | 0 | 26 | 26 | 0 | $65.17 |
| assumed_leverage_100 | $25 fixed | 0 | 26 | 26 | 0 | $65.17 |
| assumed_leverage_100 | $50 fixed | 0 | 26 | 26 | 0 | $65.17 |
| assumed_leverage_100 | $100 fixed | 0 | 26 | 26 | 0 | $65.17 |
| assumed_leverage_200 | $10 fixed | 0 | 52 | 0 | 0 | $71.66 |
| assumed_leverage_200 | $25 fixed | 0 | 52 | 0 | 0 | $71.66 |
| assumed_leverage_200 | $50 fixed | 0 | 52 | 0 | 0 | $71.66 |
| assumed_leverage_200 | $100 fixed | 0 | 52 | 0 | 0 | $71.66 |
| assumed_leverage_500 | $10 fixed | 0 | 52 | 0 | 0 | $41.04 |
| assumed_leverage_500 | $25 fixed | 0 | 52 | 0 | 0 | $41.04 |
| assumed_leverage_500 | $50 fixed | 0 | 52 | 0 | 0 | $41.04 |
| assumed_leverage_500 | $100 fixed | 0 | 52 | 0 | 0 | $41.04 |

A positive final balance in a leverage-sensitivity row with a margin halt is not a completed-period result. These rows demonstrate sensitivity to unverified margin assumptions, not achievable live performance.

## Answers to the master-rerun questions

1. **Which strategy grows $50 the most?** None in the primary stored-snapshot grid: 0 of 4992 primary rows finish above $50 (0 of 416 baseline rows). The highest final balance among accounts with any execution is $45.10 for Exp003 exp003_short_b@stop150 at 1%, but it executes only 6 of 1454 signals and is therefore not a full-period validation. At 5% risk, the best is Exp005 E_60m at $31.84 (-$18.16).
2. **Which loses the least?** Among primary accounts with executions, the smallest observed loss depends on the risk/trade subset; the best overall executable row is Exp003 exp003_short_b@stop150 at $45.10 (-$4.90), with only 6 executions. Every fixed-dollar scenario loses the entire $50 and is depleted. No strategy has a demonstrated positive full-period result.
3. **Which risk percentage offers the best balance?** None is validated. At 0.5% no variant executes; at 1% only 2 variants execute; at 2% only 12 execute; at 5% all variants execute at least one signal but none finishes above $50. Fixed $10/$25/$50/$100 risk depletes all 2496 fixed-risk variant rows.
4. **Can any strategy realistically trade XAUUSD with $50 under the minimum-lot constraint?** Not the complete signal set. For the frozen Exp004 control at 5% risk, only 17 of 224 signals are executable, 207 are untradeable, and the account ends at $24.82. The minimum-lot capital estimate for that control is $193.99 at 5% risk, before margin and other live constraints.
5. **Does compounding create a reliable edge?** No. It resizes risk with equity but does not create an edge. In the primary grid it either leaves signals untradeable, produces losses, or—under fixed-dollar risk—depletes the account. Leverage-sensitive positive balances are associated with margin halts and are not evidence of survival.
6. **Which exit architecture is strongest?** No exit architecture demonstrates sufficient risk-adjusted evidence for a $50 live account. Fixed-TP and partial-exit variants can be identical on the small tradeable subset because none of their targets is reached; that is a constraint of the account simulation, not proof that the exits are equivalent. The original per-lot statistics remain in `original_statistics/` and should not be presented as fresh OOS confirmation.
7. **What capital is needed?** The table above gives minimum-lot estimates. For the frozen Short B lineage, approximately $193.99 at 5% risk, $484.99 at 2%, $969.97 at 1%, and $1,939.95 at 0.5% is needed just to make every signal clear the stored minimum-lot formula. This is not a recommendation to deposit that amount; live margin, costs, and broker rules require separate verification.

## Fixed-dollar versus percentage risk

Fixed-dollar scenarios keep requested risk constant while equity changes; percentage scenarios resize risk with equity. Fixed risk above current equity is flagged, and a loss that would make the account negative is capped at zero with the uncapped value retained for audit. Original fixed-dollar per-lot results did not impose a $50 equity, minimum-lot, margin, or depletion constraint, so their outcomes are not directly interchangeable with these account simulations.

## Artifacts and reproducibility

- `account_summary.csv`, `master_comparison.csv`, and `tables/`: scenario-level account results.
- `ledgers/`: complete account and leg ledgers for every variant and scenario.
- `monthly_balances.csv`: 24 monthly rows per variant-scenario.
- `equity_curves.csv.gz` and `charts/`: selected primary equity/drawdown data and charts; full scenario cash flows remain in the ledgers.
- `original_statistics/`: preserved original statistical artifacts; previously inspected OOS data is not fresh independent confirmation.
- `entry_audit.json`, `broker_assumptions.json`, `accounting_reconciliation.csv`, and `manifest.json`: integrity and accounting evidence.
- `reproducibility.json`: independent-repeat certificate, generated by `backend/scripts/compare_master_rerun.py`.

Reproduction command: `PYTHONPATH=backend backend/.venv/Scripts/python.exe backend/scripts/run_master_rerun.py --output-dir backend/experiments/master_rerun_003_007`.

## Original-engine replay verification (partial)

Executed replay checks passed: **True**. Exp004 and Exp005–007 were regenerated into a separate directory and compared with their original trade ledgers. `source_verification.json` contains the variant-level results.

Full Experiment 003 grid not regenerated; immutable ledger and frozen entry-chain audits passed.

The master account grid therefore remains a frozen-ledger account simulation, not a claim that every original bootstrap/statistical run was regenerated.

## Decision

Do not deploy live or paper-trade a claim of proven profitability from this exploratory $50 simulation. The historical account constraints dominate the results, no primary scenario grows the account, and broker margin/cost specifications remain unverified. An adequately capitalized, broker-verified prospective paper test is required before any further trading decision.
