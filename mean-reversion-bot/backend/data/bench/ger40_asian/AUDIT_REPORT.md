# GER40 Asian Breakout Study — Second Research Pass (Audit Report)

Generated: 2026-11-22T12:52:04.544189+00:00 | base commit study: backend/tests/ger40_asian_study.py | ALL scenarios remain execution-ineligible (costs unverified).

## P1 — Retest classification audit

- Confirmed: **all** original retests fire exactly 1 M1 candle after breakout (63 classified events).
- Breakout candle itself already inside the open retest zone: 49.
- Root causes: (1) margin beyond the buffered boundary is frequently smaller than the 0.25-ATR tolerance, so the zone is pre-satisfied at breakout; (2) the original accepts the first zone touch with NO displacement and NO close-side requirement; (3) candle brk+1 opens at the breakout close, so its wick dips into the zone with near-certainty.

- disp_0.25: {"continuation_retest": {"pct": 9.5, "ci95": [4.4, 19.3], "k": 6, "n": 63}, "reversal": {"pct": 17.5, "ci95": [10.0, 28.6], "k": 11, "n": 63}, "no_retest": {"pct": 57.1, "ci95": [44.9, 68.6], "k": 36, "n": 63}, "inconclusive": {"pct": 15.9, "ci95": [8.9, 26.8], "k": 10, "n": 63}}
- disp_0.5: {"continuation_retest": {"pct": 9.5, "ci95": [4.4, 19.3], "k": 6, "n": 63}, "reversal": {"pct": 17.5, "ci95": [10.0, 28.6], "k": 11, "n": 63}, "no_retest": {"pct": 57.1, "ci95": [44.9, 68.6], "k": 36, "n": 63}, "inconclusive": {"pct": 15.9, "ci95": [8.9, 26.8], "k": 10, "n": 63}}
- disp_0.75: {"continuation_retest": {"pct": 9.5, "ci95": [4.4, 19.3], "k": 6, "n": 63}, "reversal": {"pct": 17.5, "ci95": [10.0, 28.6], "k": 11, "n": 63}, "no_retest": {"pct": 57.1, "ci95": [44.9, 68.6], "k": 36, "n": 63}, "inconclusive": {"pct": 15.9, "ci95": [8.9, 26.8], "k": 10, "n": 63}}

- Cross-tab (original -> strict), per displacement:
  - disp_0.25: {"A_retest_continuation -> A_retest_continuation": 6, "A_retest_continuation -> C_no_retest_continuation": 15, "B_reversal -> B_reversal": 11, "C_no_retest_continuation -> C_no_retest_continuation": 21, "D_inconclusive -> D_inconclusive": 10}
  - disp_0.5: {"A_retest_continuation -> A_retest_continuation": 6, "A_retest_continuation -> C_no_retest_continuation": 15, "B_reversal -> B_reversal": 11, "C_no_retest_continuation -> C_no_retest_continuation": 21, "D_inconclusive -> D_inconclusive": 10}
  - disp_0.75: {"A_retest_continuation -> A_retest_continuation": 6, "A_retest_continuation -> C_no_retest_continuation": 15, "B_reversal -> B_reversal": 11, "C_no_retest_continuation -> C_no_retest_continuation": 21, "D_inconclusive -> D_inconclusive": 10}

- Strict retest timing (fixes the 1-minute artifact):
  - disp_0.25: n_with_retest=6, offsets=min[2.0], median=2.0
  - disp_0.5: n_with_retest=6, offsets=min[2.0], median=2.0
  - disp_0.75: n_with_retest=6, offsets=min[2.0, 4.0, 8.0], median=2.0

- Displacement-grid bindingness: {"disp_0.25": {"displacement_confirmed_within_horizon": 63, "pre_retest_excursion_atr_median": 1.35, "pre_retest_excursion_atr_min": 0.0}, "disp_0.5": {"displacement_confirmed_within_horizon": 63, "pre_retest_excursion_atr_median": 1.35, "pre_retest_excursion_atr_min": 0.0}, "disp_0.75": {"displacement_confirmed_within_horizon": 62, "pre_retest_excursion_atr_median": 1.35, "pre_retest_excursion_atr_min": 0.0}}
- Downgrade reasons (original A -> strict): {"no_return_after_displacement_before_target": 15}

## P2 — Event & trade accounting audit

- `events_one_per_day`: pass=True — {"classified": 63, "duplicate_dates": []}
- `stored_results_reproduce`: pass=True — {"n_compared": 63, "mismatches": []}
- `A_retest_config_accounting`: pass=True — {"total_trade_rows": 75, "rows_per_mult": {"1.0": 25, "1.5": 25, "2.0": 25}, "underlying_configurations_per_mult": 25, "independent_events": 25, "duplicate_trades": [], "note": "75 A / 171 B reported rows == configs x 3 target multiples; event statistics must use per-mult counts as the independent sample"}
- `A_retest_pooled_vs_config_sample`: pass=n/a — {"unique_entry_triggers_per_mult": {"1.0": 25, "1.5": 25, "2.0": 25}, "pooled_rows_used_in_report_split_metrics": 75, "inflation_factor": 3.0, "finding": "all_rows metrics (A_retest_*/B_reversal_* split stats and equity curves) pool 3 correlated target-multiple variants; win-rate/expectancy there over-count one trade 3x"}
- `B_reversal_config_accounting`: pass=True — {"total_trade_rows": 171, "rows_per_mult": {"1.0": 57, "1.5": 57, "2.0": 57}, "underlying_configurations_per_mult": 57, "independent_events": 57, "duplicate_trades": [], "note": "75 A / 171 B reported rows == configs x 3 target multiples; event statistics must use per-mult counts as the independent sample"}
- `B_reversal_pooled_vs_config_sample`: pass=n/a — {"unique_entry_triggers_per_mult": {"1.0": 57, "1.5": 57, "2.0": 57}, "pooled_rows_used_in_report_split_metrics": 171, "inflation_factor": 3.0, "finding": "all_rows metrics (A_retest_*/B_reversal_* split stats and equity curves) pool 3 correlated target-multiple variants; win-rate/expectancy there over-count one trade 3x"}
- `a_b_same_trigger_days`: pass=n/a — {"overlap_trigger_candles": 0, "note": "A and B are distinct strategies; overlap is by design, not duplication"}
- `entry_stop_target_sequencing_deterministic`: pass=True — {"configs_checked_mult1": 82, "violations": [], "flag_entry_ts_label": "recorded entry_ts is the trigger candle close time; the fill happens at the open of the SECOND next candle (deterministic but mislabelled for timing analysis)"}
- `deterministic_rerun`: pass=True — {"detail": {"A_retest_development": {"n_stored": 30, "n_rerun": 30, "equal": true}, "B_reversal_development": {"n_stored": 90, "n_rerun": 90, "equal": true}, "A_retest_validation": {"n_stored": 21, "n_rerun": 21, "equal": true}, "B_reversal_validation": {"n_stored": 36, "n_rerun": 36, "equal": true}, "A_retest_out_of_sample": {"n_stored": 24, "n_rerun": 24, "equal": true}, "B_reversal_out_of_sampl
- `mfe_mae_anchoring`: pass=True — {"event_level": "measured from breakout close (unexecuted event excursion) \u2014 correct for event statistics, NOT a trade-entry MFE/MAE", "trade_level": "the committed report records no trade-level MFE/MAE; asian_reeval_audit.json adds per-trade MFE/MAE measured from the fill (open after confirmation) over the holding window"}

## P3 — Cost model & sensitivity (all execution-ineligible)

| scenario | config | n | expectancy_R | win_rate | avg cost |
|---|---|---|---|---|---|
| S1_optimistic_fair_spread | A_retest_x1.0 | 25 | -0.464 | 0.48 | 5.02 pts |
| S1_optimistic_fair_spread | B_reversal_x1.0 | 57 | 0.106 | 0.561 | 5.02 pts |
| S1_optimistic_fair_spread | B_reversal_x2.0 | 57 | 0.223 | 0.474 | 5.02 pts |
| S2_snapshot_asis_8.8 | A_retest_x1.0 | 25 | -0.966 | 0.4 | 8.82 pts |
| S2_snapshot_asis_8.8 | B_reversal_x1.0 | 57 | 0.064 | 0.561 | 8.82 pts |
| S2_snapshot_asis_8.8 | B_reversal_x2.0 | 57 | 0.18 | 0.456 | 8.82 pts |
| S3_stressed_spread | A_retest_x1.0 | 25 | -1.389 | 0.32 | 12.02 pts |
| S3_stressed_spread | B_reversal_x1.0 | 57 | 0.028 | 0.544 | 12.02 pts |
| S3_stressed_spread | B_reversal_x2.0 | 57 | 0.144 | 0.439 | 12.02 pts |
| S4_pessimistic_spread | A_retest_x1.0 | 25 | -1.786 | 0.28 | 15.02 pts |
| S4_pessimistic_spread | B_reversal_x1.0 | 57 | -0.006 | 0.526 | 15.02 pts |
| S4_pessimistic_spread | B_reversal_x2.0 | 57 | 0.11 | 0.404 | 15.02 pts |
| S5_snapshot_plus_eur1_commission | A_retest_x1.0 | 25 | -1.098 | 0.4 | 9.82 pts |
| S5_snapshot_plus_eur1_commission | B_reversal_x1.0 | 57 | 0.052 | 0.544 | 9.82 pts |
| S5_snapshot_plus_eur1_commission | B_reversal_x2.0 | 57 | 0.169 | 0.439 | 9.82 pts |
| S6_snapshot_plus_eur2.5_commission | A_retest_x1.0 | 25 | -1.297 | 0.32 | 11.32 pts |
| S6_snapshot_plus_eur2.5_commission | B_reversal_x1.0 | 57 | 0.035 | 0.544 | 11.32 pts |
| S6_snapshot_plus_eur2.5_commission | B_reversal_x2.0 | 57 | 0.152 | 0.439 | 11.32 pts |
| S7_pessimistic_all_in | A_retest_x1.0 | 25 | -2.119 | 0.28 | 17.54 pts |
| S7_pessimistic_all_in | B_reversal_x1.0 | 57 | -0.034 | 0.526 | 17.54 pts |
| S7_pessimistic_all_in | B_reversal_x2.0 | 57 | 0.082 | 0.404 | 17.54 pts |

## P4 — Session & timestamp validation

```json
{
 "mt5_timestamp_convention": {
  "finding": "MetaTrader5 Python returns POSIX seconds that encode the BROKER SERVER WALL CLOCK; naive conversion via utcfromtimestamp yields 'label-UTC' = server wall time. The study's berlin() subtracts the estimated server offset then converts to Europe/Berlin.",
  "server": "Deriv-Demo",
  "estimated_server_offset_hours_vs_utc": 0
 },
 "dst_consistency_test": {
  "CEST_summer.before_dst": {
   "burst_hour_label_utc": 7,
   "median_m1_range_at_burst": 13.0,
   "near_empty_hours_(<300 candles/counted)": []
  },
  "CET_winter.after_dst": {
   "burst_hour_label_utc": 8,
   "median_m1_range_at_burst": 15.0,
   "near_empty_hours_(<300 candles/counted)": [
    22
   ]
  }
 },
 "cash_open_anchor": {
  "label_utc_minute_burst_onset_summer": 420,
  "label_utc_minute_burst_onset_winter": 480,
  "interpretation": "cash open anchors one label-UTC hour later in winter \u2014 exactly the behaviour of EU DST: 09:00 Berlin = 07:00 UTC (CEST) vs 08:00 UTC (CET). Labels therefore track TRUE UTC and the Europe/Berlin conversion in build_days() is valid for this sample (zoneinfo handles both DST regimes)."
 },
 "asian_window_alignment": {
  "preset_window": "Berlin 00:00-08:00 (pre-declared)",
  "days": 67,
  "median_candles_in_window": 480,
  "p05_candles": 478,
  "fully_closed_for_window": true,
  "aligned": true
 },
 "uncertainty_statement": "Server offset = 0 (UTC labels) is confirmed by the DST shift of both the cash-open burst (07:00 summer -> 08:00 winter label-UTC) and the evening break, which track Berlin wall time exactly as EU DST requires. Remaining uncertainty is best inferred as +/- ~5-15 minutes (burst onset granularity), materially tighter than the prior +/-30-60 min. Session accuracy is now EVIDENCE-BASED but still broker-convention dependent; exact session accuracy is not claimed until the server convention is confirmed with the broker."
}
```

## P5 — Historical coverage

```json
{
 "m1_bars": 90000,
 "m1_first_label_utc": "2026-08-21 14:27:00+00:00",
 "m1_last_label_utc": "2026-11-20 21:59:00+00:00",
 "m1_broker_window_start": "2026-08-21T12:47:00+00:00 (hard cap: Deriv-Demo serves at most 90,000 M1 bars per symbol; requests beyond fail with 'Terminal: Call failed' / clamp)",
 "m5_bars": 90000,
 "m5_first": "2025-08-10 23:40:00+00:00",
 "h1_bars": 16542,
 "h1_first": "2024-01-22 10:00:00+00:00",
 "berlin_days_present": 67,
 "usable_breakout_days_classified": 63,
 "skipped_days": 2,
 "skip_reasons": {
  "asian window": 2
 }
}
```

- expansion attempts: [{"source": "MT5 copy_rates_from_pos start_pos>90000", "outcome": "fails / clamps back to broker window \u2014 no deeper M1 on Deriv-Demo"}, {"source": "MT5 copy_rates_range before 2026-08-21", "outcome": "MT5 error -2 'Terminal: Invalid params' \u2014 before the stored window"}, {"source": "Dukascopy datafeed (bid candles bi5)", "outcome": "datafeed.dukascopy.com unreachable from this network (connection timeout); freeserv JSON API reachable but returns 429 bot-blocked"}, {"source": "other free GER40 M1 feeds (stooq/histdata)", "outcome": "no M1 GER40 index CFD history available from those publishers"}]
- conclusion: Additional M1 GER40 depth is NOT retrievable through the available channels. The committed ~65 usable trading days (~3 months, 2026-08-21..2026-11-20) is the practical maximum for THIS broker feed. A different data vendor would change the price feed footprint and invalidate reproducibility/fingerprints, so no external candles are merged; nothing fabricated or interpolated. The 6-12 month target is infeasible here and is reported as such rather than approximated.

## P6 — Re-evaluation (original vs strict, chronological splits)

### Event statistics by definition and split

| sample | definition | cont-retest A | reversal B | no-retest C | inconcl D | n |
|---|---|---|---|---|---|---|
| original_development | original | 9 (28.1%, CI [15.6, 45.4]) | 6 (18.8%, CI [8.9, 35.3]) | 14 (43.8%) | 3 (9.4%) | 32 |
| original_validation | original | 6 (40.0%, CI [19.8, 64.3]) | 1 (6.7%, CI [1.2, 29.8]) | 4 (26.7%) | 4 (26.7%) | 15 |
| original_out_of_sample | original | 6 (37.5%, CI [18.5, 61.4]) | 4 (25.0%, CI [10.2, 49.5]) | 3 (18.8%) | 3 (18.8%) | 16 |
| strict_disp0.25_development | strict disp0.25 | 2 (6.2%, CI [1.7, 20.1]) | 6 (18.8%, CI [8.9, 35.3]) | 21 (65.6%) | 3 (9.4%) | 32 |
| strict_disp0.25_validation | strict disp0.25 | 1 (6.7%, CI [1.2, 29.8]) | 1 (6.7%, CI [1.2, 29.8]) | 9 (60.0%) | 4 (26.7%) | 15 |
| strict_disp0.25_out_of_sample | strict disp0.25 | 3 (18.8%, CI [6.6, 43.0]) | 4 (25.0%, CI [10.2, 49.5]) | 6 (37.5%) | 3 (18.8%) | 16 |
| strict_disp0.25_all | strict disp0.25 | 6 (9.5%, CI [4.4, 19.3]) | 11 (17.5%, CI [10.0, 28.6]) | 36 (57.1%) | 10 (15.9%) | 63 |
| strict_disp0.5_development | strict disp0.5 | 2 (6.2%, CI [1.7, 20.1]) | 6 (18.8%, CI [8.9, 35.3]) | 21 (65.6%) | 3 (9.4%) | 32 |
| strict_disp0.5_validation | strict disp0.5 | 1 (6.7%, CI [1.2, 29.8]) | 1 (6.7%, CI [1.2, 29.8]) | 9 (60.0%) | 4 (26.7%) | 15 |
| strict_disp0.5_out_of_sample | strict disp0.5 | 3 (18.8%, CI [6.6, 43.0]) | 4 (25.0%, CI [10.2, 49.5]) | 6 (37.5%) | 3 (18.8%) | 16 |
| strict_disp0.5_all | strict disp0.5 | 6 (9.5%, CI [4.4, 19.3]) | 11 (17.5%, CI [10.0, 28.6]) | 36 (57.1%) | 10 (15.9%) | 63 |
| strict_disp0.75_development | strict disp0.75 | 2 (6.2%, CI [1.7, 20.1]) | 6 (18.8%, CI [8.9, 35.3]) | 21 (65.6%) | 3 (9.4%) | 32 |
| strict_disp0.75_validation | strict disp0.75 | 1 (6.7%, CI [1.2, 29.8]) | 1 (6.7%, CI [1.2, 29.8]) | 9 (60.0%) | 4 (26.7%) | 15 |
| strict_disp0.75_out_of_sample | strict disp0.75 | 3 (18.8%, CI [6.6, 43.0]) | 4 (25.0%, CI [10.2, 49.5]) | 6 (37.5%) | 3 (18.8%) | 16 |
| strict_disp0.75_all | strict disp0.75 | 6 (9.5%, CI [4.4, 19.3]) | 11 (17.5%, CI [10.0, 28.6]) | 36 (57.1%) | 10 (15.9%) | 63 |

### Trade performance after costs (per target-multiple configuration)

| scenario | config | sample | n | expectancy_R | win_rate |
|---|---|---|---|---|---|
| S2_snapshot_asis_8.8 | A_retest | development_x1.0 | 10 | -1.131 | 0.3 |
| S2_snapshot_asis_8.8 | A_retest | development_x1.5 | 10 | -1.631 | 0.2 |
| S2_snapshot_asis_8.8 | A_retest | development_x2.0 | 10 | -1.831 | 0.1 |
| S2_snapshot_asis_8.8 | B_reversal | development_x1.0 | 30 | 0.158 | 0.633 |
| S2_snapshot_asis_8.8 | B_reversal | development_x1.5 | 30 | 0.131 | 0.5 |
| S2_snapshot_asis_8.8 | B_reversal | development_x2.0 | 30 | 0.107 | 0.433 |
| S2_snapshot_asis_8.8 | A_retest | validation_x1.0 | 7 | 0.276 | 0.857 |
| S2_snapshot_asis_8.8 | A_retest | validation_x1.5 | 7 | 0.776 | 0.857 |
| S2_snapshot_asis_8.8 | A_retest | validation_x2.0 | 7 | 0.847 | 0.714 |
| S2_snapshot_asis_8.8 | B_reversal | validation_x1.0 | 12 | -0.031 | 0.5 |
| S2_snapshot_asis_8.8 | B_reversal | validation_x1.5 | 12 | 0.136 | 0.5 |
| S2_snapshot_asis_8.8 | B_reversal | validation_x2.0 | 12 | 0.303 | 0.5 |
| S2_snapshot_asis_8.8 | A_retest | out_of_sample_x1.0 | 8 | -1.846 | 0.125 |
| S2_snapshot_asis_8.8 | A_retest | out_of_sample_x1.5 | 8 | -1.971 | 0.0 |
| S2_snapshot_asis_8.8 | A_retest | out_of_sample_x2.0 | 8 | -2.221 | 0.0 |
| S2_snapshot_asis_8.8 | B_reversal | out_of_sample_x1.0 | 15 | -0.049 | 0.467 |
| S2_snapshot_asis_8.8 | B_reversal | out_of_sample_x1.5 | 15 | 0.061 | 0.467 |
| S2_snapshot_asis_8.8 | B_reversal | out_of_sample_x2.0 | 15 | 0.228 | 0.467 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | development_x1.0 | 8 | -1.652 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | development_x1.5 | 8 | -2.027 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | development_x2.0 | 8 | -1.902 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | validation_x1.0 | 6 | -0.125 | 0.5 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | validation_x1.5 | 6 | 0.292 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | validation_x2.0 | 6 | 0.708 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | out_of_sample_x1.0 | 5 | -1.809 | 0.2 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | out_of_sample_x1.5 | 5 | -2.209 | 0.0 |
| S2_snapshot_asis_8.8 | Astrict_disp0.25 | out_of_sample_x2.0 | 5 | -2.209 | 0.0 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | development_x1.0 | 8 | -1.652 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | development_x1.5 | 8 | -2.027 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | development_x2.0 | 8 | -1.902 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | validation_x1.0 | 6 | -0.125 | 0.5 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | validation_x1.5 | 6 | 0.292 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | validation_x2.0 | 6 | 0.708 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | out_of_sample_x1.0 | 5 | -1.809 | 0.2 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | out_of_sample_x1.5 | 5 | -2.209 | 0.0 |
| S2_snapshot_asis_8.8 | Astrict_disp0.5 | out_of_sample_x2.0 | 5 | -2.209 | 0.0 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | development_x1.0 | 8 | -1.652 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | development_x1.5 | 8 | -2.027 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | development_x2.0 | 8 | -1.902 | 0.125 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | validation_x1.0 | 6 | -0.125 | 0.5 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | validation_x1.5 | 6 | 0.292 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | validation_x2.0 | 6 | 0.708 | 0.667 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | out_of_sample_x1.0 | 5 | -1.036 | 0.2 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | out_of_sample_x1.5 | 5 | -1.336 | 0.2 |
| S2_snapshot_asis_8.8 | Astrict_disp0.75 | out_of_sample_x2.0 | 5 | -1.236 | 0.2 |
| S7_pessimistic_all_in | A_retest | development_x1.0 | 10 | -2.249 | 0.2 |
| S7_pessimistic_all_in | A_retest | development_x1.5 | 10 | -2.749 | 0.0 |
| S7_pessimistic_all_in | A_retest | development_x2.0 | 10 | -2.949 | 0.0 |
| S7_pessimistic_all_in | B_reversal | development_x1.0 | 30 | 0.046 | 0.6 |
| S7_pessimistic_all_in | B_reversal | development_x1.5 | 30 | 0.019 | 0.467 |
| S7_pessimistic_all_in | B_reversal | development_x2.0 | 30 | -0.005 | 0.4 |
| S7_pessimistic_all_in | A_retest | validation_x1.0 | 7 | -0.44 | 0.571 |
| S7_pessimistic_all_in | A_retest | validation_x1.5 | 7 | 0.06 | 0.714 |
| S7_pessimistic_all_in | A_retest | validation_x2.0 | 7 | 0.131 | 0.714 |
| S7_pessimistic_all_in | B_reversal | validation_x1.0 | 12 | -0.109 | 0.417 |
| S7_pessimistic_all_in | B_reversal | validation_x1.5 | 12 | 0.058 | 0.417 |
| S7_pessimistic_all_in | B_reversal | validation_x2.0 | 12 | 0.224 | 0.417 |
| S7_pessimistic_all_in | A_retest | out_of_sample_x1.0 | 8 | -3.424 | 0.125 |
| S7_pessimistic_all_in | A_retest | out_of_sample_x1.5 | 8 | -3.549 | 0.0 |
| S7_pessimistic_all_in | A_retest | out_of_sample_x2.0 | 8 | -3.799 | 0.0 |
| S7_pessimistic_all_in | B_reversal | out_of_sample_x1.0 | 15 | -0.135 | 0.467 |
| S7_pessimistic_all_in | B_reversal | out_of_sample_x1.5 | 15 | -0.024 | 0.4 |
| S7_pessimistic_all_in | B_reversal | out_of_sample_x2.0 | 15 | 0.142 | 0.4 |
| S7_pessimistic_all_in | Astrict_disp0.25 | development_x1.0 | 8 | -3.286 | 0.125 |
| S7_pessimistic_all_in | Astrict_disp0.25 | development_x1.5 | 8 | -3.661 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.25 | development_x2.0 | 8 | -3.536 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.25 | validation_x1.0 | 6 | -0.908 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.25 | validation_x1.5 | 6 | -0.491 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.25 | validation_x2.0 | 6 | -0.074 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.25 | out_of_sample_x1.0 | 5 | -3.005 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.25 | out_of_sample_x1.5 | 5 | -3.405 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.25 | out_of_sample_x2.0 | 5 | -3.405 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.5 | development_x1.0 | 8 | -3.286 | 0.125 |
| S7_pessimistic_all_in | Astrict_disp0.5 | development_x1.5 | 8 | -3.661 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.5 | development_x2.0 | 8 | -3.536 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.5 | validation_x1.0 | 6 | -0.908 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.5 | validation_x1.5 | 6 | -0.491 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.5 | validation_x2.0 | 6 | -0.074 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.5 | out_of_sample_x1.0 | 5 | -3.005 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.5 | out_of_sample_x1.5 | 5 | -3.405 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.5 | out_of_sample_x2.0 | 5 | -3.405 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.75 | development_x1.0 | 8 | -3.286 | 0.125 |
| S7_pessimistic_all_in | Astrict_disp0.75 | development_x1.5 | 8 | -3.661 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.75 | development_x2.0 | 8 | -3.536 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.75 | validation_x1.0 | 6 | -0.908 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.75 | validation_x1.5 | 6 | -0.491 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.75 | validation_x2.0 | 6 | -0.074 | 0.5 |
| S7_pessimistic_all_in | Astrict_disp0.75 | out_of_sample_x1.0 | 5 | -1.862 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.75 | out_of_sample_x1.5 | 5 | -2.162 | 0.0 |
| S7_pessimistic_all_in | Astrict_disp0.75 | out_of_sample_x2.0 | 5 | -2.062 | 0.0 |

- (original/distance_beyond_range_vs_atr) low: n=21 cont=47.6% CI[28.3, 67.6] rev=28.6% CI[13.8, 50.0]
- (original/distance_beyond_range_vs_atr) mid: n=21 cont=42.9% CI[24.5, 63.5] rev=14.3% CI[5.0, 34.6]
- (original/distance_beyond_range_vs_atr) high: n=21 cont=9.5% CI[2.7, 28.9] rev=9.5% CI[2.7, 28.9]
- (original/asian_range_width_vs_atr) low: n=21 cont=38.1% CI[20.8, 59.1] rev=14.3% CI[5.0, 34.6]
- (original/asian_range_width_vs_atr) mid: n=21 cont=38.1% CI[20.8, 59.1] rev=23.8% CI[10.6, 45.1]
- (original/asian_range_width_vs_atr) high: n=21 cont=23.8% CI[10.6, 45.1] rev=14.3% CI[5.0, 34.6]
- (original/h1_direction) with_trend: n=41 cont=39.0% CI[25.7, 54.3] rev=14.6% CI[6.9, 28.4]
- (original/h1_direction) against_trend: n=22 cont=22.7% CI[10.1, 43.4] rev=22.7% CI[10.1, 43.4]
- (original/volume_expansion) expansion: n=43 cont=27.9% CI[16.7, 42.7] rev=18.6% CI[9.7, 32.6]
- (original/volume_expansion) no_expansion: n=20 cont=45.0% CI[25.8, 65.8] rev=15.0% CI[5.2, 36.0]
- (strict_0.5/distance_beyond_range_vs_atr) low: insufficient sample
- (strict_0.5/distance_beyond_range_vs_atr) mid: insufficient sample
- (strict_0.5/distance_beyond_range_vs_atr) high: insufficient sample
- (strict_0.5/asian_range_width_vs_atr) low: insufficient sample
- (strict_0.5/asian_range_width_vs_atr) mid: insufficient sample
- (strict_0.5/asian_range_width_vs_atr) high: insufficient sample
- (strict_0.5/h1_direction) with_trend: insufficient sample
- (strict_0.5/h1_direction) against_trend: insufficient sample
- (strict_0.5/volume_expansion) expansion: insufficient sample
- (strict_0.5/volume_expansion) no_expansion: insufficient sample

## Verdict — final question

**Does the evidence for GER40 breakout reversal remain positive after correcting retest classification, validating transaction costs and increasing the historical sample?**

- The REVERSAL event probability is structurally unchanged by the retest correction (B never used retest-zone logic): 11/63 = 17.5% (CI [10.0, 28.6], n=63).
- Trade-level evidence for Strategy B stays positive at the 2R target across all labelled cost scenarios (expectancy_R S1_optimistic_fair_spread: 0.223, S2_snapshot_asis_8.8: 0.18, S3_stressed_spread: 0.144, S4_pessimistic_spread: 0.11, S5_snapshot_plus_eur1_commission: 0.169, S6_snapshot_plus_eur2.5_commission: 0.152, S7_pessimistic_all_in: 0.082).
- Out-of-sample B reversal, 2R, S2_snapshot_asis_8.8: n=15, expectancy_R=0.228, win_rate=0.467, PF=1.51.
- Out-of-sample B reversal, 2R, S7_pessimistic_all_in: n=15, expectancy_R=0.142, win_rate=0.4, PF=1.303.
- BUT: the sample could NOT be expanded (broker serves only ~90k M1 bars ≈ 3 months; external feeds unavailable/unmergeable), so n=63 events / n=57 B-configurations remains binding; confidence intervals are wide and no result reaches statistical significance against a pre-declared no-effect baseline.
- Historical spread is unrecoverable and commission is unverified — every scenario stays execution-ineligible; do NOT treat the optimistic row as an expectation.
- The retest-continuation claim made previously is reclassified: strict retests occur at 2-8 minutes and only 6/21 (9.5%, CI [4.4, 19.3]) survive; Strategy A (retest entry) is strongly negative after costs under every scenario — earlier 'A' counts were next-candle touch artifacts, not entries.

**Answer:** Directionally yes — breakout reversal remains the only positive-tilted reading and it survives every labelled cost scenario at the 2R configuration — but it does NOT rise to decision-grade evidence: signs are not stable across the 1R target, sample size cannot be increased on this broker, costs remain unverified, and CIs span a wide range. It must stay in the research lane, execution-ineligible; do not activate a runner on it.

## P5 addendum — 150k ladder + paged depth probe (third pass)

**Request:** raise the fetch depth limit from 90,000 to 150,000 bars and re-check
section 6 (data requirements). Committed artifacts, classifications and the
original 63-event sample are untouched.

- Fetch change: `FALLBACK_LADDER = [150000, 100000, 90000, ...]`
  (`backend/tests/ger40_asian_study.py`), plus a paged backward walk
  (`copy_rates_from_pos` with `start_pos = 90000, 180000, ...`) for M1.
- Probe outcome (re-verified live, terminal build 6230): single requests above
  90,000 bars are terminal-rejected — `(-2, 'Terminal: Invalid params')` on every
  timeframe. The cap is per-request, not per-history: **paging recovers 100,000
  stored M1 bars** (2026-08-12 08:45 .. 2026-11-20 21:59 label-UTC), i.e.
  **+10,000 bars / +7 usable event days** beyond the committed window.
  `start_pos >= 100000` fails (`-1 'Terminal: Call failed'`) — 100k bars is the
  broker's total stored M1 depth. M5 reaches 2025-08-10 (1.2y) and H1 2024-01-22
  at the same single-request cap, but only M1 can define the event sample.
- The paged depth is saved as `cache/M1_full.npy`; the committed engine keeps
  reading `cache/M1.npy` (90k), so the committed window — and every committed
  result — remains bit-reproducible.
- Reproducibility guard: event detection re-run on the full 100k cache
  reproduces **all 65 committed event-day rows with 0 mismatches**
  (outcome / direction / width / ATR compared) — the 63-event committed sample
  is confirmed unchanged.
- Extension cohort (7 prior-period days, 2026-08-12..2026-08-20; 6 classified
  events incl. 1 B, 1 skipped for an incomplete Asian window): scored ONCE with
  the frozen pre-declared defaults (`asian_extension_audit.json`). Strategy B
  @2R: n=7 trades, expectancy_R +0.148 (S1) → +0.028 (S7 pessimistic) — positive
  in every labelled cost scenario, directionally consistent with the committed
  dev/val/OOS result. Win-rate CI [8.2%, 64.1%]: the group is far too small to
  confirm anything and no qualification requirement is lowered by it.
- Sample-size verdict (section 6, revised): the maximum M1 depth obtainable from
  this broker is 100,000 bars ≈ 3.3 months; n=63 committed events + 7 untouched
  prior-period days is the complete available sample. External feeds remain
  unavailable/unmergeable (P5). The 6-12 month target stays infeasible here and
  the OOS/deep-history limitation remains the binding constraint.
