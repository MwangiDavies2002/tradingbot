# Corrected Data-Quality Report — GER40 ORB (Dukascopy DEUIDXEUR bid M1)

Supersedes the data-quality sections of `backend/data/bench/ger40_orb/runs/Germany_40_20261122_174838_ef29a0/ORB_RESEARCH_REPORT.md`. Machine-readable evidence: `audit/coverage_verification.json`, `audit/gap_analysis.json`. Produced by `backend/tests/ger40_orb_integrity_audit.py` (research-only; no strategy rules or parameters touched).

## 1. Dataset identity

Dukascopy **Germany 40 Index (DEUIDXEUR), bid prices, M1**, file `deuidxeur-m1-bid-2024-11-22-2026-11-22.csv`. Not Deriv/Deriv-Demo/MT5 history. Details in `DATA_PROVENANCE_AUDIT.md`.

## 2. Date coverage — verified and reconciled

| item | value |
|---|---|
| M1 bars | **674,842** (0 duplicate timestamps) |
| Actual span (UTC) | **2024-11-22 00:00 .. 2026-11-20 20:59** |
| Calendar span | 728.9 days ≈ **2.0 years** (filename window nominally 2024-11-22..2026-11-22) |
| Trading dates (Europe/Berlin) | **515** |
| Weekdays in period | 521 |
| Missing weekday dates | 6: `2024-12-25`, `2025-01-01`, `2025-04-18`, `2025-12-25`, `2026-01-01`, `2026-04-03` (Christmas ×2, New Year ×2, Good Friday ×2 — consistent with Eurex holidays) |
| Days passing the primary OR gate | **509 / 515** |
| Skipped days (gate reasons) | 2025-01-16 (6-min gap in operating window), 2025-03-03 (26 min), 2025-12-05 (12 min), 2025-12-24 (OR window 14/15 candles), 2026-06-09 (20 min), 2026-06-17 (22 min) |
| Candles/day | min 1,114 · median 1,318 · max 1,335 · mean 1,310 |

**Confirmed: the imported data is a ~two-year dataset.** The stale statements in the previous report ("~70 days", "OOS samples of 10–20 events", "a full day is ~1380 candles = 23 h") described the *old one-year-fraction* 100k-bar Deriv-Demo npy baseline (74 days total / 72 qualifying, few OOS events per variant). All such methodology statements have been regenerated in the report writer (`ger40_orb_research.py`):

- design-table provider row → Dukascopy DEUIDXEUR bid;
- caveats section → "…on the same 509 qualifying days";
- OOS statement → "OOS samples per variant span 29–126 independent events on this dataset";
- full-day reference → derived from the observed distribution (observed max 1,335 candles; the Dukascopy feed carries a daily maintenance break);
- `gap_2026-09-04` note → marked npy-only, not applicable.

A corrected, regenerated report for the current run is at `audit/ORB_RESEARCH_REPORT_corrected.md` (metrics byte-identical to the run; only provenance/methodology text differs).

## 3. Gap analysis (no interpolation anywhere)

Method: consecutive-bar spacing inside each Berlin date; windows: OR 09:00–09:15, operating 09:15–12:00, trading 09:00–17:30.

| count | value |
|---|---|
| Total intraday gaps > 1 min | 6,476 |
| … inside trading window 09:00–17:30 | 52 (mostly ≤ 5 min; 15 gaps > 5 min) |
| … inside operating window 09:15–12:00 | 23 (5 of them > 5 min → all 5 days gate-skipped) |
| … inside OR window 09:00–09:15 | 1 (2025-12-24 half-minute OR partial day → skipped) |
| 2–5-min gaps in trading window | 37 |
| Largest in-window gaps | 2025-01-20 13:22–15:46 (144 min, outside operating window, after 12:00 — day still qualifies); 2025-03-03 11:31–11:57 (26 min, day skipped); 2026-04-10 14:00–14:26 (26 min); 2026-07-20 16:39–17:03 (24 min); 2026-06-17 11:32–11:54 (22 min, skipped); 2026-06-09 09:40–10:00 (20 min, skipped) |

The bulk of the 6,476 gaps is the Dukascopy feed's recurring daily maintenance break (modal patterns: 2 min @ 02:13 (223 days), 2 min @ 01:13 (173 days), plus ~1.5–2 h daily session close) and weekends/holidays — all outside the 09:00–17:30 trading window and structurally harmless for the strategies.

### Effect of gaps on each strategy (1.5R headline, snapshot costs)

A trade is "gap-affected" when a trading-window gap intersects its holding period. All gaps on qualifying days are ≤ 5 min (larger ones are excluded by the study's gate) except day-level holes after 12:00. Sensitivity excludes affected events; the frozen study's headline results are NOT modified (exclusion is reported as a sensitivity only):

| experiment | events | gap-affected | expectancy full → excl. | Δ (R) |
|---|---:|---:|---|---:|
| S1_baseline | 502 | 2 | −0.974 → −0.975 | −0.001 |
| S2_liquidity_continuation | 87 | 0 | −1.128 → −1.128 | 0.000 |
| S2_liquidity_reversal | 458 | 3 | −0.440 → −0.439 | +0.001 |
| S3_vwap_continuation | 202 | 0 | −0.869 → −0.869 | 0.000 |
| S3_vwap_or_anchored_continuation | 231 | 2 | −0.889 → −0.890 | −0.001 |
| S3_vwap_or_anchored_reversal | 248 | 2 | −0.151 → −0.152 | −0.001 |
| S3_vwap_reversal | 242 | 3 | −0.071 → −0.076 | −0.005 |
| S4_volume_profile_continuation | 119 | 0 | −0.591 → −0.591 | 0.000 |
| S4_volume_profile_reversal | 202 | 2 | −0.165 → −0.165 | 0.000 |
| S5_momentum_continuation | 318 | 1 | −1.021 → −1.017 | +0.004 |
| S5_exhaustion_reversal | 184 | 1 | −1.009 → −1.004 | +0.005 |

16 gap-affected trades in total across all eleven variant rows (detail in `audit/gap_sensitivity.json`); the largest single effect is −0.005 R of OOS/all expectancy. **Gaps are immaterial to every conclusion of the study.** No missing price was interpolated anywhere; incomplete days were gate-excluded, never filled.

## 4. Volume field

0 of 674,842 bars have zero volume; the Dukascopy CSV volume column carries feed volume in unlabelled units (median 0.0044/bar) — **not** MT5 tick volume and **not** verified exchange volume. VWAP / Value-Area results remain proxies weighted by an unverified field (caveat corrected in the report writer).
