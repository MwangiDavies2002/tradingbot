# zscore XAUUSD M1 2021-11..2022-04 — lab research report

*Family*: Mean Reversion · engine lab-1.0.0 · generated 2026-12-12T13:46:28.413247+00:00

*Data*: XAUUSD 2021-11..2022-04 M1 (XAUUSD, unknown (unlabelled CSV), unknown prices) — 1,772,372 unique bars, fingerprint `b46cda38c26e4071…`

## Verdict
**NO MEANINGFUL EVIDENCE** — OOS expectancy -5.961 R (n=969) shows no evidence of an exploitable edge after 6-hypothesis correction.

## Configuration snapshot
```json
{
 "bootstrap": {
  "block": 10,
  "enabled": true,
  "n_boot": 2000,
  "seed": 4321
 },
 "cost_scenarios": {
  "optimistic": 2.5,
  "pessimistic": 15.0,
  "snapshot": 8.8,
  "stressed": 12.0,
  "zero": 0.0
 },
 "direction": "both",
 "embargo_days": 1,
 "engine": "lab",
 "entry_after_min": 5,
 "entry_thresholds": [
  1.5,
  2.0,
  2.5
 ],
 "entry_until_min": 990,
 "eod_min": 1050,
 "exit_horizons_min": [
  30,
  60,
  "eod"
 ],
 "exit_on_zero_cross": true,
 "exit_threshold": 0.0,
 "family": "mean_reversion",
 "headline_exit": 60,
 "lookback_period": 20,
 "max_trades": 3000,
 "max_trades_per_day": 1,
 "name": "zscore XAUUSD M1 2021-11..2022-04",
 "price_input": "close",
 "slippage_pts": 0.01,
 "split_fractions": [
  0.5,
  0.25
 ],
 "stop": {
  "atr_mult": 1.0,
  "atr_n": 14,
  "buffer_atr": 0.25,
  "buffer_mode": "atr",
  "mode": "atr"
 },
 "targets_R": [],
 "template": "zscore",
 "timezone": "Europe/Berlin"
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| Z-Score Long (±1.5σ) | 1290 | 323 | -5.961 | 0.088 | 5748.499 | -6.629 | consistent NEGATIVE across cohorts |
| Z-Score Short (±1.5σ) | 1291 | 323 | -5.970 | 0.062 | 5792.433 | -6.470 | consistent NEGATIVE across cohorts |
| Z-Score Long (±2.0σ) | 1290 | 323 | -5.821 | 0.103 | 5612.579 | -6.809 | consistent NEGATIVE across cohorts |
| Z-Score Short (±2.0σ) | 1291 | 323 | -6.736 | 0.042 | 6556.030 | -7.042 | consistent NEGATIVE across cohorts |
| Z-Score Long (±2.5σ) | 1290 | 323 | -5.832 | 0.125 | 5623.197 | -6.899 | consistent NEGATIVE across cohorts |
| Z-Score Short (±2.5σ) | 1290 | 323 | -6.461 | 0.054 | 6253.538 | -6.816 | consistent NEGATIVE across cohorts |

## Methodology

- **splits**: `"chronological dev/val/OOS over unique event dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 6, "method": "bonferroni on OOS p-values"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in dataset price units"`
- **cost scenarios**: `{"optimistic": 2.5, "pessimistic": 15.0, "snapshot": 8.8, "stressed": 12.0, "zero": 0.0}`
- **entry timing**: `"signal bar completes \u2192 order at NEXT bar's open (same session)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`

*Research only — no orders were placed by this run.*