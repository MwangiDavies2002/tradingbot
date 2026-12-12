# bollinger_band XAUUSD M1 5y goldcal — lab research report

*Family*: Mean Reversion · engine lab-1.0.0 · generated 2026-12-12T14:14:00.837327+00:00

*Data*: XAUUSD 2021-11..2022-04 M1 (XAUUSD, unknown (unlabelled CSV), unknown prices) — 1,772,372 unique bars, fingerprint `b46cda38c26e4071…`

## Verdict
**NO MEANINGFUL EVIDENCE** — OOS expectancy +0.142 R (n=969) shows no evidence of an exploitable edge after 2-hypothesis correction.

## Configuration snapshot
```json
{
 "band_multiplier": 2.0,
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
 "entry_confirmation": "immediate",
 "entry_until_min": 990,
 "eod_min": 1050,
 "exit_horizons_min": [
  30,
  60,
  "eod"
 ],
 "family": "mean_reversion",
 "headline_exit": 60,
 "lookback_period": 20,
 "max_trades": 3000,
 "max_trades_per_day": 1,
 "name": "bollinger_band XAUUSD M1 5y goldcal",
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
 "take_profit_R": 2.0,
 "targets_R": [],
 "template": "bollinger_band",
 "timezone": "Europe/Berlin"
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| Bollinger Band Long (immediate) | 1290 | 323 | 0.142 | 1.127 | 240.562 | -0.323 | mixed/insufficient across cohorts |
| Bollinger Band Short (immediate) | 1291 | 323 | -0.569 | 0.529 | 703.591 | -0.334 | consistent NEGATIVE across cohorts |

## Methodology

- **splits**: `"chronological dev/val/OOS over unique event dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 2, "method": "bonferroni on OOS p-values"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in dataset price units"`
- **cost scenarios**: `{"optimistic": 0.25, "pessimistic": 1.0, "snapshot": 0.4, "stressed": 0.7, "zero": 0.0}`
- **entry timing**: `"signal bar completes \u2192 order at NEXT bar's open (same session)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`

*Research only — no orders were placed by this run.*