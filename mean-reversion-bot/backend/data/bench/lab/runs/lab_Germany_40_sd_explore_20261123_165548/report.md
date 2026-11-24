# Supply & Demand — controlled comparisons — lab research report

*Family*: Supply & Demand · engine sd-1.0.0 · generated 2026-11-23T16:55:47.126007+00:00

*Data*: Germany 40 (Germany 40, uploaded, bid prices) — 45,568 unique bars, fingerprint `f7495deff9d3fe6e…`

## Verdict
**NO MEANINGFUL EVIDENCE** — OOS expectancy +0.473 R (n=10) shows no evidence of an exploitable edge after 17-hypothesis correction.

## Configuration snapshot
```json
{
 "engine": "lab",
 "family": "supply_demand",
 "name": "Supply & Demand \u2014 controlled comparisons",
 "experiment_mode": "controlled_comparisons",
 "sides": [
  "demand",
  "supply"
 ],
 "zone_tf_min": 60,
 "entry_tf_min": 15,
 "base_candles_min": 1,
 "base_candles_max": 6,
 "base_max_range_atr": 0.8,
 "base_max_body_frac": 0.0,
 "zone_boundary": "range",
 "departure_candles": 1,
 "departure_min_atr": 1.5,
 "departure_strong_atr": 3.0,
 "require_structure_break": true,
 "zone_age_max_bars": 0,
 "atr_n": 14,
 "freshness": "any",
 "base_type_filter": "any",
 "strength_filter": "any",
 "entry_models": [
  "first_touch"
 ],
 "first_touch_level": "proximal",
 "first_touch_depth_pct": 50.0,
 "rejection_mode": "close_back_outside",
 "confirm_window": 3,
 "entry_method": "next_open",
 "structure_swing_lookback": 3,
 "structure_swing_confirm": 2,
 "structure_window": 12,
 "liquidity_lookback": 12,
 "reclaim_window": 3,
 "htf_trend": "off",
 "htf_ema_period": 20,
 "ref_level_filter": "off",
 "stop_mode": "distal",
 "stop_buffer_mode": "atr",
 "stop_buffer_atr": 0.25,
 "stop_buffer_pts": 0.0,
 "atr_stop_distance_mult": 1.5,
 "targets_R": [
  2.0
 ],
 "zone_target": false,
 "swing_target": false,
 "partial_tp_R": 0.0,
 "partial_fraction": 0.5,
 "break_even_R": 0.0,
 "trailing_atr_mult": 0.0,
 "max_hold_bars": 96,
 "eod_exit": false,
 "eod_min": 1439,
 "max_trades_per_zone": 1,
 "max_open_positions": 1,
 "max_trades": 5000,
 "entry_after_min": 0,
 "entry_until_min": 1439,
 "cost_scenarios": {
  "zero": 0.0,
  "snapshot": 2.0,
  "stressed": 5.0
 },
 "slippage_pts": 0.0,
 "split_fractions": [
  0.5,
  0.25
 ],
 "embargo_days": 1,
 "bootstrap": {
  "enabled": true,
  "n_boot": 2000,
  "block": 10,
  "seed": 4321
 },
 "timezone": "Europe/Berlin",
 "max_variants": 40,
 "risk_pct": 0.5,
 "account_equity": 10000.0
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| baseline demand — fresh multi-candle strong-departure zone, first touch at proximal | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| baseline supply — fresh multi-candle strong-departure zone, first touch at proximal | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| fresh zones (baseline) | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| previously tested zones (touch ≥ 2) | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| single-candle bases | 3 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| multi-candle bases (baseline) | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| weak departures | 39 | 10 | 0.473 | 2.152 | 1.044 | — | consistent POSITIVE across cohorts |
| strong departures (baseline) | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| first touch at proximal (baseline) | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| rejection-candle entry | 3 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| rejection-candle entry | 3 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| structure confirmation (BoS/ChoCH) | 1 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| structure confirmation | 1 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| liquidity sweep + reclaim | 0 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| zones on the entry timeframe (LTF) | 27 | 7 | -0.198 | 0.671 | 3.287 | — | mixed/insufficient across cohorts |
| HTF EMA-aligned | 5 | 0 | — | — | — | — | mixed/insufficient across cohorts |
| HTF EMA-counter-trend | 0 | 0 | — | — | — | — | mixed/insufficient across cohorts |

## Zones detected

Zone timeframe `60min` · entry timeframe `15min` · total **89** zones (lower-TF zone set: 420)

| Direction | Zones | Fresh | Single-candle base | Multi-candle base | Strong departure | Mitigated | Fully mitigated | Invalidated |
|---|---|---|---|---|---|---|---|---|
| demand | 40 | 5 | 17 | 23 | 4 | 35 | 37 | 37 |
| supply | 49 | 2 | 22 | 27 | 8 | 47 | 48 | 48 |

Definitions: touch: the entry-timeframe bar's range reaches into the zone · partial_mitigation: at least one touch · full_mitigation: a touch traded beyond the zone midline · invalidated: an entry-timeframe CLOSE beyond the distal boundary · fresh: no touches before the evaluated event

## Methodology

- **splits**: `"chronological dev/val/OOS over unique trade dates"`
- **split fractions**: `[0.5, 0.25]`
- **embargo days**: `1`
- **multiple testing**: `{"n_hypotheses": 17, "method": "bonferroni on OOS p-values across all variant rows"}`
- **cost model**: `"half-spread + slippage per fill, entry AND exit; per-scenario spreads in the dataset's own price units (never pip-transferred)"`
- **cost scenarios**: `{"zero": 0.0, "snapshot": 2.0, "stressed": 5.0}`
- **entry timing**: `"touch/confirmation logic runs on COMPLETED bars; confirmation fills at the next entry bar's open (or the confirmation close for entry_method=confirm_close); S1 fills are limit fills at the level with gap-through fills at the open"`
- **intrabar rule**: `"the STOP always wins a same-bar stop/target contest (conservative)"`
- **zone timing**: `"a zone is usable only for entry bars completing STRICTLY after its departure completed \u2014 zones can never be known before they form"`
- **swing timing**: `"swings are the repo's confirmed fractals (value available only lookback+confirm bars after the extreme)"`
- **oos exposure**: `{"status": "inspected_by_runner", "note": "OOS results are exploratory: once a run completes its OOS cohorts have been viewed and can never be presented as an untouched confirmation sample for hypotheses selected after viewing them."}`
- **sizing**: `{"status": "unverified", "formula": "volume = round_down(risk_amount / (1R distance \u00d7 point_value \u00d7 contract_size), volume_step); risk_amount = equity \u00d7 risk_pct / 100", "risk_amount": 50.0, "unverified_fields": ["volume_min", "volume_step"], "note": "instrument specification is incom`

*Research only — no orders were placed by this run.*