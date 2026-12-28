# Master XAUUSD Short Experiments 003–007 — $50 account rerun

## Scope and integrity

This is a historical account simulation, not a live-trading recommendation. The original entry, exit, dataset, cost, and chronological-split artifacts are preserved. The unrelated macro CPI studies with the same experiment numbers are excluded.

Source audit passed: **True**. Dataset fingerprint: `34920a6029b14868bcd037c155f7b90549ed255db441bf3f5c9c314396792d34`. The Exp004 frozen replay and the Exp003 improved/Exp005–007 entry-signature checks are recorded in `entry_audit.json`.

## Broker feasibility

The stored XAUUSD snapshot specifies 0.01 minimum lots, 0.01 lot steps, and 10 maximum lots with 100 oz per lot. It is not a live broker revalidation. Leverage, margin-call, and stop-out rules are unavailable; primary runs therefore leave margin unassessed. Separate leverage 100/200/500 scenarios are explicit assumptions, not broker facts. Commission and swap remain unverified and excluded from the original modelled costs.

A signal is marked untradeable when its risk-sized position is below the broker minimum. Partial target legs are floored and their residual is carried to the final leg; no upward rounding or double-counting is allowed. Depletion caps the account at zero and stops later trades.

## Headline results (1× costs, no winner removal, stored snapshot)

| Risk mode | Risk | Best final balance | Worst final balance | Scenarios with executions | Accounts depleted/margin-halted |
|---|---:|---:|---:|---:|---:|
| percent | 0.005 | 50.00 | 50.00 | 0/1 | 0/1 |

`survived_complete_period` means the account was not depleted or margin-halted. It does **not** mean every signal was executable; read `executed_trade_count`, `untradeable_signals`, and `tradable_signal_pct` together.

## Fixed-dollar versus percentage risk

Fixed-dollar scenarios keep the requested dollar risk constant while equity changes; percentage scenarios resize risk as equity changes. Fixed risk above current equity is flagged, and a loss that would make the account negative is capped at zero with the uncapped value retained for audit. Original fixed-dollar per-lot results did not impose a $50 equity, minimum-lot, margin, or depletion constraint, so their outcomes are not directly interchangeable with these account simulations.

## Capital required

The following is the minimum equity needed for every original signal to clear the stored minimum-lot formula before margin and partial-leg constraints. It is a feasibility estimate, not a recommended deposit.

| Risk % | Minimum across variants | Median across variants | Maximum across variants |
|---:|---:|---:|---:|
| 0.005 | 1939.95 | 1939.95 | 1939.95 |
| 0.01 | 969.97 | 969.97 | 969.97 |
| 0.02 | 484.99 | 484.99 | 484.99 |
| 0.05 | 193.99 | 193.99 | 193.99 |

## Monthly balances and detailed tables

`monthly_balances.csv` contains every scenario and month, including flat months. `master_comparison.csv` contains the required master table with additional cost, removal, and broker-scenario columns. Per-experiment tables are under `tables/`. Equity and drawdown data are in `equity_curves.csv.gz`; charts are under `charts/`.

## Interpretation guardrails

Do not select a winner solely by final balance. Compare execution counts, drawdown, losing streaks, cost multipliers, winner removal, chronological cohorts, and broker constraints. Previously inspected OOS results are not fresh independent confirmation. No strategy should be deployed live from this exploratory simulation alone.
