# Confirmed Defects and Unresolved Limitations — GER40 ORB research data path

Scope: Dukascopy dataset audit of the ORB research pipeline (run `Germany_40_20261122_174838_ef29a0`, dataset `deuidxeur-m1-bid-2024-11-22-2026-11-22.csv`). Strategy rules and parameters untouched; no promotion; no execution eligibility.

## A. Confirmed defects

| # | defect | status | impact |
|---|---|---|---|
| 1 | Report writer hardcoded "Germany 40 / Deriv-Demo / Broker" design row regardless of the dataset actually loaded, presenting Dukascopy candles as broker (Deriv-Demo) data | **FIXED** — design row is now dynamic/provider-aware (`ger40_orb_research.py`), and the API route also detects Dukascopy filenames and sets `data_provider*` metadata + a provenance warning (`orb_research.py`) | was a misrepresentation of provenance; no effect on numbers |
| 2 | `broker_spec` / `spread_source` fields (Deriv live snapshot notionals, 8.8-pt spread) rendered next to Dukascopy-backed results without qualification | **FIXED** — annotated as scenario overlay; spread-source narrative expanded to state that the Deriv MT5 live spread is not historical Dukascopy spread | none on metrics; prevents false "net historical broker performance" reading |
| 3 | Volume caveat labelled the feed as "MT5 tick volume" though the Dukascopy CSV volume unit is unlabelled | **FIXED** — caveat is now provider-gated; Dukascopy volume units flagged as unknown | none on metrics (VWAP is volume-weighted, so unit scale cancels within a session; relative weighting unchanged) |
| 4 | M5 ATR look-ahead (≤ 4 min): minute *t* used the ATR of an M5 bar that had not yet closed (~79.8% of trading-window minutes; mean ATR error 3.4%, p99 17%). Inherited from the original npy path. Affects `or_width_atr`, `dist_beyond_or_atr`, retest-tolerance zone, S5 exhaustion classification. | **DOCUMENTED, NOT CORRECTED** — bounded information leak, decision features only, not fill logic; fixing would change stored results and is out of audit scope | small feature distortion; flagged in `execution_checks.json` |
| 5 | pandas ≥ 3 built `datetime64[µs]` stamps that shrink the engine's nanosecond minute-math 1000× (gap gates pass 6–26-min holes, hold/retest mis-timed) | **FIXED** — both CSV loaders pin `datetime64[ns, UTC]`; stored run (pandas 2.2.3, ns) verified bit-exact | latent reproducibility hazard only; stored results unaffected |

**No arithmetic/calculation error was found in any performance statistic.** The full pipeline re-run with trade capture reproduced all 11 experiment variants bit-exact — event counts, per-target counts, expectancy, profit factor, max drawdown, Wilson CIs (all/development/validation/out_of_sample), and the S1 cost-sensitivity table. Stored metrics therefore stand unchanged.

## B. Unresolved limitations

1. **Bid-only data.** Historical ask is unrecoverable; no spread reconstruction is possible. All spread handling is an explicit scenario overlay (0 / 2.5 / 8.8 / 12.0 / 15.0 pts).
2. **Commission unverified on both Deriv and Dukascopy.** Excluded from all figures; true costs are at least as large as reported.
3. **Deriv live-spread snapshot is not historical spread.** The 8.8-pt scenario is broker-specific; using it as "Dukascopy historical net" is invalid. Gross (zero-cost) rows are the only pure market-behaviour results; every net row is a broker-specific what-if.
4. **Dukascopy volume units unlabelled** (likely tick volume; unconfirmed). Affects only the volume caveat wording, not results (see A#3).
5. **M1 intra-candle path invisible.** A bar touching both stop and target cannot be resolved; stop-first convention is used (conservative). At this dataset's granularity no gap-through-stop and no gap-through-target exits occurred at the 1.5R target (0 occurrences), so repricing error is nil in-sample, but the convention remains a structural limitation.
6. **Dukascopy-derived liquidity micro-hours** (0.5-min bands around holidays, reduced overnight session) handled by the existing gates, not by the data; the 2025-12-24 half-minute day and 5 gate-skipped days are exclusions, not costing models.
7. **Gross-vs-net separation is mandatory for any future use** of these results; nothing here is execution-eligible.

## C. Deliverables

- `DATA_QUALITY_REPORT.md` — corrected data-quality report (coverage, gaps, gates)
- `DATA_PROVENANCE_AUDIT.md` — dataset identity, label sites, fixed/held label inventory
- `execution_checks.json` / `EXECUTION_MODEL_AUDIT.md` — quantified execution-model findings
- `performance_reconciliation.json`, `gap_sensitivity.json` — replay evidence (11/11 variants bit-exact; 16 gap-affected 1.5R trades, ≤ 0.005 R expectancy effect)
- `provenance_audit.json`, `coverage_verification.json`, `gap_analysis.json` — raw audit data
