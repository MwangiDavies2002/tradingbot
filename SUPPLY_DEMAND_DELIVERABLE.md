# Multi-Instrument Supply & Demand Research — Final Deliverables

*Task: extend the General Experiment Lab with a configurable Supply & Demand strategy
family (research/backtesting only, no live execution).*

## 1. Commit hash

- **Implementation**: `00cd48946079884d1c0e5e23cd7dc2e19ca07c62` — "Lab: Supply & Demand strategy family (research only)" (branch `ger40-orb-research`)
- **This report**: see `git log -1 --format=%H` for the commit that added this file.

## 2. Files changed (commit `00cd4894`)

| File | Change |
|---|---|
| `backend/app/quant/lab/supply_demand.py` | new — S&D engine (zone detection, 4 entry models, exits, filters, batch) |
| `backend/app/quant/lab/_sd_blocks.py` | new — staged controlled-comparison grid + prespecified answers |
| `backend/app/quant/lab/families.py` | new — strategy-family registry incl. the new `supply_demand` family |
| `backend/app/quant/lab/service.py` | new family wired into normalization/validation/code-version |
| `backend/app/api/routes/research_lab.py` | exposed the family in the lab API + comparisons |
| `frontend/src/components/lab/LabBuilder.tsx` | S&D parameters surfaced in the experiment builder UI |
| `backend/tests/unit/test_supply_demand.py` | new — 36 regression tests |
| `backend/tests/ger40_supply_demand_exploratory.py` | new — Phase 11 exploratory runner (not part of pytest suite) |

Reused (not duplicated): existing confirmed-fractal swing detection, ATR, indicator
and condition catalogue, lab simulation/stats/persistence, dataset store and
instrument metadata. Frozen ORB / Asian breakout / TSM / intraday-momentum /
mean-reversion studies were not modified.

## 3. Supported zone detection & entry models

**Zone detection (causal)** — single- and multi-candle consolidation bases
(configurable duration, range/body characteristics), ATR-normalized departure
strength with weak/strong threshold, optional structure-break requirement,
proximal/distal boundaries, formation/confirmation timestamps, availability only
after the departure completes (no future candles). Quality tracking: freshness,
touch count, full/partial mitigation, age, invalidation, distance from price.

**Entry models (independent, each separately reported)**
- **S1 first-touch**: limit at proximal / midpoint / configurable depth; no confirmation.
- **S2 rejection-candle**: wick rejection, engulfing, close-back-outside; entry after the confirmation candle closes (next open or confirmation close).
- **S3 market-structure**: confirmed lower-timeframe ChoCH/BoS within the zone window; confirmed swings only.
- **S4 liquidity sweep + reclaim**: sweep of a confirmed swing high/low, then reclaim confirmation; sweep and reclaim recorded separately.

**Exits/risk**: stop beyond distal / trigger bar / ATR·buffer; fixed R targets
(1–4R), opposing-zone and swing targets, partial TP, break-even, ATR trailing,
max holding period, optional EOD exit; position sizing from instrument spec with a
fixed risk budget (marked unverified where spec fields are missing).

**Multi-timeframe**: configurable `zone_tf_min` / `entry_tf_min` (e.g. H4/M15,
H1/M5, H1/M15, M15/M1); HTF zones computed only from completed candles at the
entry decision timestamp. Filters (separate experiment dimensions, never assumed
additive): HTF trend, structure alignment, PDH/PDL, PWH/PWL, sessions, VWAP
alignment, volatility.

## 4. Supported instrument/timeframe combinations

Any uploaded dataset for any supported instrument (forex, metals, indices, …):
the batch runner validates each dataset independently (OHLC & timestamp
integrity, instrument/timeframe compatibility, price/volume type), loads
instrument-specific specs, session/timezone and cost model, and runs the config
per dataset — never merging instruments into one series. Incompatible datasets
are rejected with explicit reasons. Zone/entry timeframes are configurable
multiples; ATR-normalized thresholds are available everywhere so identical
numerical parameters are not assumed to carry identical economic meaning across
asset classes. Pip/point-based settings remain available where verified.

## 5. Tests executed and results

| Check | Result |
|---|---|
| `pytest tests/unit/test_supply_demand.py` | **36/36 passed** (no look-ahead, boundaries, entry timing, exits, determinism, dataset isolation, research-only check) |
| Full `pytest tests/unit` | 715 passed, **15 failed — all pre-existing**, unrelated to the lab (auth/roles assertions in `test_execution_safety`, `test_institutional_research`, `test_instrument_catalog`, `test_paper_evidence`, `test_research_registry`, `test_scanner*`, plus `test_migrations` schema-drift flagging the earlier-added `csv_datasets` table). Verified pre-existing by running the same subset at the S&D commit's parent, which fails identically. |
| Legacy-study test subset (orb/asian/tsm/momentum/mean-reversion) | **53/53 passed** |
| Frontend `tsc --noEmit` | **0 errors** |
| Frontend `vite build` (production) | **succeeded** (931.99 kB JS bundle, chunk-size warning only) |

Live exploratory rerun vs stored run (`lab_Germany_40_sd_explore_20261123_134450`
vs `lab_Germany_40_sd_explore_20261123_165548`): all scientific result keys
identical (only `meta.created_at` and an intermediate pre-commit `code_version`
hash differ) → **deterministic**.

## 6. Exploratory results per dataset (Phase 11)

**Datasets uploaded: 1** → `LIMITATION: fewer than two compatible datasets are
uploaded — no genuine multi-instrument test is possible yet; each available
dataset is tested independently (results are NOT merged across instruments).`

### Germany 40 — H1 zones × M15 entries, frozen baseline + prespecified grid
- Data: 674,842 raw bars → 45,568 unique M15 bars, span ≈ 729 d, bid prices;
  fingerprint `f7495def…`; duplicates removed 0.
- Zones detected: **89** (40 demand / 49 supply); fresh: 5 demand / 2 supply;
  fully mitigated 37/48; invalidated 37/48; single-candle bases 17/22,
  multi-candle 23/27; weak departures 36/41, strong 4/8.
- Lower-timeframe (M15) zone set: 420 zones (for the HTF-vs-LTF comparison).
- Trades are very thin: baseline-config variants 3–5 events; the only rows with
  OOS events were **weak departures** (OOS n=10, exp +0.473 R, PF 2.152, maxDD
  1.044 R — *exploratory, not confirmatory*) and **LTF zones** (OOS n=7, exp
  −0.198 R, maxDD 3.287 R).
- **Verdict: NO MEANINGFUL EVIDENCE** — OOS expectancy shows no evidence of an
  exploitable edge after Bonferroni correction over 17 hypotheses.
- OOS cohorts are flagged `inspected_by_runner` → **exploratory forever**; no
  parameter was selected using OOS data (grid was frozen before execution).
- Sizing: unverified (`volume_min`/`volume_step` absent from the instrument spec,
  never invented). Cost scenarios zero/2.0/5.0 pts include spread; commission
  model absent → not silently assumed zero.

## 7. Known limitations

1. **Only one dataset uploaded** — genuine cross-instrument comparison
   (forex/metals/indices) impossible until more datasets are uploaded; results are per-dataset only.
2. **Very small samples** (≤ ~39 events per variant, 0–10 OOS) — the honest
   status of the whole grid is "insufficient sample size".
3. OOS was inspected during the exploratory run → permanently exploratory for
   these hypotheses; a fresh confirmation needs new untouched data.
4. Position sizing not verified against broker specs (`volume_min`, `volume_step` missing).
5. Instrument spec point/tick convention inherited from repo studies (point = tick = 0.01 for Germany 40); broker-snapshot autofill exists but values remain unverified.
6. 15 pre-existing unrelated backend test failures (auth/migration-drift) not addressed here — out of scope.
7. Blocked-labelling: single intrabar ordering unknown → conservative stop-wins rule applied.

## 8. Legacy studies unchanged

`git show --stat 00cd4894` touches only lab-family files, the lab API route, and
`LabBuilder.tsx`. No file belonging to frozen ORB, Asian breakout, TSM,
intraday-momentum or prior mean-reversion research was modified. All 53
legacy-study unit tests pass on the same working tree.

## 9. No live orders

The S&D family is registry-limited to the research lab path
(`experiment_mode`, `engine: lab`). The research-only invariant is asserted by a
dedicated unit test. The trading runner was not activated and no execution
settings were changed; every run is persisted under `data/bench/lab/runs/` with
`*Research only — no orders were placed by this run.*`.
