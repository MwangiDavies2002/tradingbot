# zscore XAUUSD M1 5y goldcal — lab research report

*Family*: Mean Reversion · engine lab-1.0.0 · generated 2026-12-12T14:37:26.924532+00:00

*Data*: XAUUSD 2021-11..2022-04 M1 (XAUUSD, unknown (unlabelled CSV), unknown prices) — 1,772,372 unique bars, fingerprint `b46cda38c26e4071…`

## Verdict
**NO MEANINGFUL EVIDENCE** — OOS expectancy +0.210 R (n=969) shows no evidence of an exploitable edge after 6-hypothesis correction.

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
  "optimistic": 0.25,
  "pessimistic": 1.0,
  "snapshot": 0.4,
  "stressed": 0.7,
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
 "name": "zscore XAUUSD M1 5y goldcal",
 "price_input": "close",
 "slippage_pts": 0.05,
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
| Z-Score Long (±1.5σ) | 1290 | 323 | -0.156 | 0.865 | 302.192 | -0.314 | consistent NEGATIVE across cohorts |
| Z-Score Short (±1.5σ) | 1291 | 323 | -0.304 | 0.727 | 338.624 | -0.306 | consistent NEGATIVE across cohorts |
| Z-Score Long (±2.0σ) | 1290 | 323 | 0.142 | 1.127 | 240.562 | -0.323 | mixed/insufficient across cohorts |
| Z-Score Short (±2.0σ) | 1291 | 323 | -0.569 | 0.529 | 703.591 | -0.334 | consistent NEGATIVE across cohorts |
| Z-Score Long (±2.5σ) | 1290 | 323 | 0.210 | 1.182 | 128.185 | -0.327 | mixed/insufficient across cohorts |
| Z-Score Short (±2.5σ) | 1290 | 323 | -0.492 | 0.591 | 521.651 | -0.323 | consistent NEGATIVE across cohorts |

## Methodology

- **splits**: `"chronological dev/val/OOS over unique event dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 6, "method": "bonferroni on OOS p-values"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in dataset price units"`
- **cost scenarios**: `{"optimistic": 0.25, "pessimistic": 1.0, "snapshot": 0.4, "stressed": 0.7, "zero": 0.0}`
- **entry timing**: `"signal bar completes \u2192 order at NEXT bar's open (same session)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`

*Research only — no orders were placed by this run.*