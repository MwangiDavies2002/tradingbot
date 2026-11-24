# GER40 downward-drive reversal — lab engine (Phase 4) — lab research report

*Family*: Drive-Magnitude Reversal (generalized downward-drive study) · engine lab-1.0.0 · generated 2026-11-23T10:14:20.429012+00:00

*Data*: Germany 40 (Germany 40, Dukascopy, bid prices) — 674,842 unique bars, fingerprint `f7495deff9d3fe6e…`

## Verdict
**NO MEANINGFUL EVIDENCE** — OOS expectancy -7.405 R (n=516) shows no evidence of an exploitable edge after 12-hypothesis correction.

## Configuration snapshot
```json
{
 "baseline_days": 20,
 "bootstrap": {
  "block": 10,
  "enabled": true,
  "n_boot": 2000,
  "seed": 4321
 },
 "confirmation": "close_inside_range",
 "cost_scenarios": {
  "optimistic": 2.5,
  "pessimistic": 15.0,
  "snapshot": 8.8,
  "stressed": 12.0,
  "zero": 0.0
 },
 "direction": "long",
 "drive_multipliers": [
  1.5,
  2.0,
  3.0
 ],
 "drive_window_min": 60,
 "embargo_days": 1,
 "engine": "lab",
 "entry_after_min": 5,
 "entry_until_min": 990,
 "eod_min": 1050,
 "exit_horizons_min": [
  30,
  60,
  120,
  "eod"
 ],
 "family": "drive_reversal",
 "headline_exit": 60,
 "max_trades": 3000,
 "max_trades_per_day": 1,
 "name": "GER40 downward-drive reversal \u2014 lab engine (Phase 4)",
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
  "mode": "structure",
  "r_distance_pts": 10.0,
  "structure_series": "window_low"
 },
 "targets_R": [],
 "timezone": "Europe/Berlin",
 "variants": [
  "baseline",
  "vwap_reclaim",
  "prev_session_low_sweep",
  "vol_exhaustion"
 ]
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| baseline (drive ≥ 1.5× baseline) | 514 | 129 | -7.405 | 0.054 | 3814.509 | -7.656 | consistent NEGATIVE across cohorts |
| vwap_reclaim (drive ≥ 1.5× baseline) | 415 | 104 | -1.505 | 0.221 | 628.480 | -1.449 | mixed/insufficient across cohorts |
| prev_session_low_sweep (drive ≥ 1.5× baseline) | 205 | 52 | -2.766 | 0.034 | 586.329 | -2.076 | consistent NEGATIVE across cohorts |
| vol_exhaustion (drive ≥ 1.5× baseline) | 514 | 129 | -3.815 | 0.128 | 1961.858 | -4.071 | consistent NEGATIVE across cohorts |
| baseline (drive ≥ 2× baseline) | 511 | 128 | -2.985 | 0.126 | 1547.890 | -2.887 | consistent NEGATIVE across cohorts |
| vwap_reclaim (drive ≥ 2× baseline) | 347 | 87 | -0.921 | 0.418 | 328.033 | -1.106 | consistent NEGATIVE across cohorts |
| prev_session_low_sweep (drive ≥ 2× baseline) | 204 | 51 | -2.296 | 0.104 | 466.073 | -1.830 | consistent NEGATIVE across cohorts |
| vol_exhaustion (drive ≥ 2× baseline) | 506 | 127 | -2.339 | 0.160 | 1207.575 | -2.254 | consistent NEGATIVE across cohorts |
| baseline (drive ≥ 3× baseline) | 469 | 118 | -2.372 | 0.261 | 1162.636 | -2.742 | consistent NEGATIVE across cohorts |
| vwap_reclaim (drive ≥ 3× baseline) | 199 | 50 | -0.832 | 0.471 | 171.264 | -1.033 | consistent NEGATIVE across cohorts |
| prev_session_low_sweep (drive ≥ 3× baseline) | 191 | 48 | -3.474 | 0.020 | 672.253 | -2.785 | consistent NEGATIVE across cohorts |
| vol_exhaustion (drive ≥ 3× baseline) | 445 | 112 | -1.819 | 0.240 | 851.074 | -1.797 | consistent NEGATIVE across cohorts |

## Methodology

- **splits**: `"chronological dev/val/OOS over unique event dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 12, "method": "bonferroni on OOS p-values"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in dataset price units"`
- **cost scenarios**: `{"optimistic": 2.5, "pessimistic": 15.0, "snapshot": 8.8, "stressed": 12.0, "zero": 0.0}`
- **entry timing**: `"signal bar completes \u2192 order at NEXT bar's open (same session)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`

*Research only — no orders were placed by this run.*