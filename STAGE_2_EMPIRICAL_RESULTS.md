# Stage 2B — Real Experiments Through the Existing Experiments Lab

Date: 2026-12-12 · Branch: `ger40-orb-research` · Interface: existing `/experiments` page stack
(LabBuilder → `/api/research-lab/*`) · Engine: lab `vlab-1.0.0` · No new pages, families, or parallel systems.

## 1. What ran (all real stored candle data)

| Run | Template | Data | Bars | Events | Trades | Duration | Status |
|---|---|---|---|---|---|---|---|
| `lab_XAUUSD_20261212_124035_fc5fcf` | bollinger_band (smoke) | XAUUSD M1 2021-11 (1 week) | 7,825 | 14 | 42 | 10.1s | done, deterministic |
| `lab_XAUUSD_20261212_131543_ba31ec` | bollinger_band | XAUUSD M1 5 years | 1,772,372 | 2,581 | 3,870 | 599s | done, deterministic |
| `lab_XAUUSD_20261212_132645_5e941a` | vwap | XAUUSD M1 5 years | 1,772,372 | 2,578 | 3,864 | 521s | done, deterministic |
| `lab_XAUUSD_20261212_133701_8a2ed8` | zscore | XAUUSD M1 5 years | 1,772,372 | 7,742 | 11,613 | 971s | done, deterministic |
| `lab_XAUUSD_20261212_135349_46d418` | rsi | XAUUSD M1 5 years | 1,772,372 | 2,581 | 3,870 | 279s | done, deterministic |
| 4 gold-calibrated reruns (below) | all four templates | same | same | same | same | 567/495/1074/283s | all done |

Tested date range (all 5-year runs): **2021-11-23 → 2026-11-22**. Every run was executed
through `POST /api/research-lab/runs` — the same endpoint the `/experiments` page calls —
and is retrievable from `GET /api/research-lab/runs` and the per-run report endpoints.

Note: `_load_records` (research_lab.py:1289) selects candles by symbol+timeframe, so any
XAUUSD M1 dataset selection backtests the whole 5-year XAUUSD store, not just the named
month. Behaviour is consistent and documented here; per-dataset spans would require a
scoping change (out of Stage 2B scope).

## 2. Results — XAUUSD M1, 5 years, snapshot costs ($0.40 spread + $0.05 slippage/insertion)

Cost scenario `snapshot`, cohorts dev (50 % of event dates) / val (25 %) / OOS (25 %).
Expectancy in R (1R = ATR-based stop distance). wr = win rate.

| Variant | Trades | dev PF / expR | val PF / expR | OOS PF / expR | OOS wr | OOS maxDD R |
|---|---|---|---|---|---|---|
| bb_long_immediate | 3,870 | 0.333 / −1.90 | 0.917 / −0.15 | **1.127 / +0.142** | 17.9 % | 240.6 |
| bb_short_immediate | 3,873 | 0.249 / −2.12 | 0.254 / −1.50 | 0.529 / −0.57 | 10.8 % | 703.6 |
| vwap_long_session | 3,864 | 0.622 / −0.82 | 0.840 / −0.23 | 0.833 / −0.18 | 16.6 % | 362.9 |
| vwap_short_session | 3,870 | 0.200 / −1.75 | 0.362 / −1.03 | 0.681 / −0.33 | 17.1 % | 377.2 |
| zscore_long_t1.5 | 3,870 | 0.307 / −1.91 | 0.934 / −0.12 | 0.865 / −0.16 | 15.0 % | 302.2 |
| zscore_short_t1.5 | 3,873 | 0.238 / −1.97 | 0.200 / −1.51 | 0.727 / −0.30 | 16.1 % | 338.6 |
| zscore_long_t2.0 | 3,870 | 0.333 / −1.90 | 0.917 / −0.15 | **1.127 / +0.142** | 17.9 % | 240.6 |
| zscore_short_t2.0 | 3,873 | 0.249 / −2.12 | 0.254 / −1.50 | 0.529 / −0.57 | 10.8 % | 703.6 |
| zscore_long_t2.5 | 3,870 | 0.355 / −1.78 | 0.571 / −0.81 | **1.182 / +0.210** | 15.3 % | 128.2 |
| zscore_short_t2.5 | 3,870 | 0.249 / −2.11 | 0.349 / −1.34 | 0.591 / −0.49 | 11.1 % | 521.7 |
| rsi_long (14/30/70) | 3,870 | 0.405 / −1.48 | 0.670 / −0.58 | **1.099 / +0.111** | 16.4 % | 139.2 |
| rsi_short (14/30/70) | 3,873 | 0.284 / −1.79 | 0.548 / −0.83 | 0.618 / −0.45 | 12.0 % | 430.8 |

Zero-cost OOS for contrast: long variants PF 1.05–1.55 (best `zscore_long_t2.5` 1.553,
expR +0.50); all short variants PF ≤ 0.88. Internal consistency check: `bb_long_immediate`
and `zscore_long_t2.0` produce identical trades (close < lower-Bollinger(20,2σ) ≡
z-score(20) < −2) — the two templates agree to the last trade.

**Honest reading (exploratory; OOS has been viewed):** at M1 horizons with realistic gold
spreads, no variant is profitable across all three cohorts. Long-side reversion shows a
weak positive OOS edge for three variants, but the dev cohort (which contains the 2022
bear trend) is strongly negative for every variant — the engine's evidence-quality labels
correctly report "mixed/insufficient across cohorts". Nothing here is a tradeable claim.

## 3. Blockers found and fixed

1. **XAUUSD candle store was empty** — the pre-Stage-1 C6 overwrite had destroyed the
   XAUUSD candle rows (metadata rows survived; candles were GBPUSD). Fixed by re-ingesting
   all 62 verified Dukascopy XAU-USD BID monthly parquets through the existing guarded
   `POST /api/csv-data/datasets` endpoint (C6 recurrence guard active, symbol stated
   explicitly). 1,772,372 candles restored, 0 duplicates. Scripts:
   `backend/scripts/ingest_xauusd_parquets.py`, `ingest_xauusd_span.py`
   (evidence log: `backend/scripts/xauusd_ingest_log.json`).
2. **Schema route dropped the template selector** — `GET /families/{key}/schema` never
   forwarded `template`, so `family_schema(key, template)` always returned bollinger_band:
   vwap/zscore/rsi configs were unreachable through the API the page uses
   (research_lab.py:852). Fixed: one-line query-param passthrough, backward compatible.
3. **Server restart required** — `run_local.py` runs without `--reload`; restarted with
   `.venv-mt5` (the documented MT5-enabled venv). Run history verified intact after restart.

## 4. Failed vs zero-trade distinction (verified)

- A config without a valid `stop` block fails loudly: run `lab_XAUUSD_20261212_123917_205fad`
  → status `failed`, error `ValueError: stop.mode=structure requires stop.structure_series…`,
  preserved in history with traceback — not a zero-trade result.
- Completed runs with genuinely zero trades would report `trades_n: 0` with status `done`
  (the smoke run on one week produced 14 events; the UI shows both statuses distinctly).
- The page seeds every mean-reversion config from the schema's `default_config`, which
  carries a valid ATR stop — the failed case above required bypassing the page.

## 5. Remaining blockers / observations (for Stage 2+)

1. **Cost scenarios are instrument-specific, family defaults are not**: the mean-reversion
   defaults carry Germany-40 index-point spreads (2.5/8.8/12/15 pts ≈ 0.025–0.15 index
   units). Applied to XAUUSD they mean $2.50–$15.00 spreads (first runs showed
   `cost_R_per_trade ≈ 27R`). The calibrated runs above override them in config. A
   per-instrument default (or `spread_reference_pts`-driven defaults) would prevent this
   recurring; left out of Stage 2B to avoid engine changes.
2. **LabBuilder has no template selector for template-based families** — the schema now
   supports `?template=`, but the UI still only renders bollinger_band parameters. API-only
   limitation for the other three templates' forms; runs work.
3. **USD net P/L is not produced by the lab engine** (metrics are R-based). Trades carry
   `entry_px`/`exit_px`, so a USD column could be derived later; not added here.
4. **62 orphan XAUUSD `csv_datasets` metadata rows** (from the pre-Stage-1 duplicate
   ingest) still exist with zero backing candles. Harmless to runs (records load by
   symbol/timeframe) but they should eventually be cleaned or marked, with user approval.
5. **Pre-existing C13/C14 test failures** unchanged (migration drift; level-limit-gold).

## 6. Scope discipline

No changes to simulation, conditions DSL, strategy logic, risk, optimizer, scanner, or
frontend. Files changed: `app/api/routes/research_lab.py` (template passthrough, 1 line
effective), plus three new scripts under `backend/scripts/`. All results above are real
engine output over stored Dukascopy data — no synthetic or fabricated numbers.
