# M5 ATR Alignment Report — GER40 ORB (research only)

- Baseline (pre-correction, preserved): `Germany_40_20261122_174838_ef29a0` in `data/bench/ger40_orb/runs/` — left unmodified
- Corrected outputs (this directory): `corrected_results.json` (summary + evidence, committed); `corrected_orb_results_full.json` (full corrected pipeline result, kept on disk — regenerable bit-exact deterministically by running this audit script)
- Correction: **atr_at selects the last M5 candle with completion (= open + 5 min, absolute UTC) <= decision minute; atr_at(legacy=True) reproduces the pre-correction selection for auditing**
- No strategy rule, parameter, threshold, cost model or execution assumption changed; original results untouched.

## 1. Completion semantics (verified, not assumed)

- M5 stamps on the exact 300-s epoch grid: **True**; unique: **True**; sorted: **True**
- Session-first M5 stamp equals session-first M1 minute for every qualifying day: **True** => stamps are bar OPEN times; a bar stamped T covers [T, T+5min) UTC and is complete only at T+5min
- comp == open + 5 min in absolute UTC for all 136,743 bars: **True** (DST-safe: computed in UTC before any tz-localised comparison)
- Decision minutes checked (09:00-17:30 Berlin, all 509 qualifying days): **259,805**
- Minutes whose ATR selection changed vs the legacy (look-ahead) selection: **259,805** (100.0% of decision minutes — exactly the formerly exposed minutes); of these, the legacy selection read a forming bar on **259,805** minutes
- Decision minutes selecting an INCOMPLETE candle after the fix: **0**
- ATR selections served from partial M5 bars (<5 M1 sub-bars; data truncation caveat, never look-ahead): **178** of 259,805

## 2. Regression tests

| # | test | result |
|---|---|---|
| 1 | atr_at_start_of_m5_candle_selects_prior_completed | PASS |
| 2 | atr_at_mid_formation_selects_prior_completed | PASS |
| 3 | atr_at_immediately_before_completion_selects_prior | PASS |
| 4 | atr_at_completion_minute_selects_the_candle | PASS |
| 5 | atr_at_after_completion_phase_stable | PASS |
| 6 | legacy_selection_mid_formation_read_forming_atr | PASS |
| 7 | atr_across_session_boundary_selects_last_completed | PASS |
| 8 | dst_same_instant_different_tz_selects_same_bar | PASS |
| 9 | atr_at_does_not_mutate_m5_frame | PASS |
| 10 | dst_absolute_time_week_before_cest | PASS |
| 11 | dst_absolute_time_week_after_cest | PASS |
| 12 | all_decision_minutes_select_completed_m5_candle | PASS |
| 13 | decision_minutes_whose_selection_changed_vs_legacy | PASS |
| 14 | first_post_completion_minute_accesses_candle | PASS |
| 15 | minute_before_completion_cannot_access_candle | PASS |
| 16 | dst_CEST_start_2025-03-30_first_decision_uses_completed_atr | PASS |
| 17 | dst_CET_start_2025-10-26_first_decision_uses_completed_atr | PASS |
| 18 | session_boundary_first_decision_selects_completed_bar | PASS |

**18/18 tests passed.**

## 3. Baseline preservation & reproduction

- Stored pre-correction run untouched on disk.
- In-process legacy rerun (same candle-store data path, legacy atr_at) reproduces all **184** compared metric keys bit-exact vs the stored run: **True**.
- Therefore every before/after difference below is attributable to the ATR completion alignment alone.

## 4. Before/after comparison

| experiment | OOS 1.5R exp R before → after | OOS 1.5R PF before → after | OOS 1.5R maxDD before → after | trades all/x1.5 before → after | direction |
|---|---|---|---|---|---|
| S1_baseline | -1.058 → -1.058 | 0.164 → 0.164 | 134.79 → 134.79 | 502 → 502 | unchanged |
| S2_liquidity_continuation | -1.232 → -1.232 | 0.12 → 0.12 | 37.44 → 37.44 | 87 → 87 | unchanged |
| S2_liquidity_reversal | -0.338 → -0.338 | 0.565 → 0.565 | 42.53 → 42.53 | 458 → 458 | unchanged |
| S3_vwap_continuation | -0.783 → -0.783 | 0.269 → 0.269 | 43.5 → 43.5 | 202 → 202 | unchanged |
| S3_vwap_or_anchored_continuation | -0.895 → -0.895 | 0.217 → 0.217 | 49.99 → 49.99 | 231 → 231 | unchanged |
| S3_vwap_or_anchored_reversal | -0.138 → -0.138 | 0.791 → 0.791 | 13.97 → 13.97 | 248 → 248 | unchanged |
| S3_vwap_reversal | -0.034 → -0.034 | 0.941 → 0.941 | 10.42 → 10.42 | 242 → 242 | unchanged |
| S4_volume_profile_continuation | -0.811 → -0.811 | 0.252 → 0.252 | 22.17 → 22.17 | 119 → 119 | unchanged |
| S4_volume_profile_reversal | -0.072 → -0.072 | 0.853 → 0.853 | 7.43 → 7.43 | 202 → 202 | unchanged |
| S5_exhaustion_reversal | -1.091 → -1.062 (**Δ+0.029**) | 0.144 → 0.151 (**Δ+0.007**) | 33.99 → 31.99 (**Δ-2**) | 184 → 183 (**Δ-1**) | favoured_by_correction |
| S5_momentum_continuation | -1.178 → -1.187 (**Δ-0.009**) | 0.12 → 0.119 (**Δ-0.001**) | 111.06 → 113.06 (**Δ+2**) | 318 → 319 (**Δ+1**) | disadvantaged_by_correction |
| or15_0800 | -0.982 → -0.982 | 0.179 → 0.179 | 124.16 → 124.16 | 506 → 506 | unchanged |
| or30_0900 | -0.819 → -0.819 | 0.235 → 0.235 | 101.54 → 101.54 | 482 → 482 | unchanged |
| or5_0900 | -0.882 → -0.882 | 0.205 → 0.205 | 115.44 → 115.44 | 508 → 508 | unchanged |

Cost-scenario OOS expectancy (headline 1.5R), before → after:
- S5_exhaustion_reversal: optimistic -0.377 → -0.348 (Δ+0.029); pessimistic -1.794 → -1.765 (Δ+0.029); snapshot -1.091 → -1.062 (Δ+0.029); stressed -1.454 → -1.425 (Δ+0.029); zero -0.093 → -0.065 (Δ+0.028)
- S5_momentum_continuation: optimistic -0.475 → -0.483 (Δ-0.008); pessimistic -1.87 → -1.879 (Δ-0.009); snapshot -1.178 → -1.187 (Δ-0.009); stressed -1.535 → -1.544 (Δ-0.009); zero -0.196 → -0.204 (Δ-0.008)

## 5. S5 volatility-exhaustion classification

- Event dates whose S5 classification or trading eligibility flipped: **15** of 502 event dates
  - 2024-12-20: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2025-02-21: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2025-04-29: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2025-05-16: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2025-06-18: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2025-10-20: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2025-10-31: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2025-11-17: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2026-01-06: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2026-01-15: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2026-01-30: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2026-02-27: {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'} → {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'}
  - 2026-04-02: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2026-04-08: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}
  - 2026-09-08: {'S5_momentum_continuation': 'exhausted', 'S5_exhaustion_reversal': 'exhausted'} → {'S5_momentum_continuation': 'not_exhausted (ordinary or strong-but-not-extreme momentum)', 'S5_exhaustion_reversal': 'breakout_not_exhausted'}

## 6. Unaffected calculations

- Raw M1 candles unchanged (store vs source-CSV fingerprint equal): **True** (674,842 rows)
- Day gating / cohort boundaries unchanged: **True** (509 qualifying days)
- Absolute VWAP / volume-profile / sweep fields bit-identical on common events: **True**
- Meta cost/risk/split definitions unchanged: **True** / **True** / **True**
- Provenance: candle store 'Germany 40'/timeframe 60 — identical to the validated pre-correction run

## 7. Determinism

- Corrected pipeline ran twice in-process; serialized results identical: **True** (sha256 a1d70531e86c8037…)

## 8. Verdict

- Materially changed by the correction (|ΔOOS 1.5R expectancy| ≥ 0.05 R): **none**
- Full evidence: `corrected_results.json` (`before_after_metrics`, `before_after_events`, `s5_classification_flips`, `regression_tests`).

