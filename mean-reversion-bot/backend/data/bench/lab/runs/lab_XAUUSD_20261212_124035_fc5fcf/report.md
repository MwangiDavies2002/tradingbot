# BB XAUUSD M1 2021-11 smoke — lab research report

*Family*: Mean Reversion · engine lab-1.0.0 · generated 2026-12-12T12:40:40.116585+00:00

*Data*: XAUUSD 2021-11 M1 (XAUUSD, unknown (unlabelled CSV), unknown prices) — 7,825 unique bars, fingerprint `15d2807e4ae1b70c…`

## Verdict
**INSUFFICIENT EVIDENCE** — No variant produced even one OOS event — the sample cannot support a claim.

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
 "name": "BB XAUUSD M1 2021-11 smoke",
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
 "take_profit_R": 2.0,
 "targets_R": [],
 "template": "bollinger_band",
 "timezone": "Europe/Berlin"
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| Bollinger Band Long (immediate) | 7 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| Bollinger Band Short (immediate) | 7 | 0 | — | — | — | — | mixed/insufficient across cohorts |

## Methodology

- **splits**: `"chronological dev/val/OOS over unique event dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 2, "method": "bonferroni on OOS p-values"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in dataset price units"`
- **cost scenarios**: `{"optimistic": 2.5, "pessimistic": 15.0, "snapshot": 8.8, "stressed": 12.0, "zero": 0.0}`
- **entry timing**: `"signal bar completes \u2192 order at NEXT bar's open (same session)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`

*Research only — no orders were placed by this run.*