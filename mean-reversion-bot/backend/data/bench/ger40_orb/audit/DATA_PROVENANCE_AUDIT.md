# Data-Provenance Audit — GER40 ORB research

Audit date: 2026-11-22 · scope: the ORB research family only (`backend/tests/ger40_orb_research.py`, the ORB Experiments Lab route, its artifacts). No strategy rules, parameters, Asian-study files or baselines were modified. No orders, no runner activation, no promotion.

## 1. The dataset identity (explicit)

| item | value |
|---|---|
| Uploaded file | `deuidxeur-m1-bid-2024-11-22-2026-11-22.csv` |
| Provider | **Dukascopy** |
| Feed symbol | **DEUIDXEUR** |
| Instrument | **Dukascopy Germany 40 Index** (EUR-denominated) |
| Price type | **BID** (filename-declared; CSV contains OHLC against bid only — no ask/spread column) |
| Timeframe | M1 (median bar spacing 60 s, auto-detected at import) |
| Timestamps | epoch milliseconds, genuine UTC |
| Window | nominal 2024-11-22 .. 2026-11-22; actual bars 2024-11-22 00:00 .. 2026-11-20 20:59 UTC |
| Rows (excl. header) | 674,842 |
| Header | `timestamp,open,high,low,close,volume` |

**Conclusion: the dataset is Dukascopy Germany 40 Index bid-price M1 candle data. It is NOT Deriv, NOT Deriv-Demo and NOT MT5 broker history.** The original file is preserved byte-for-byte (in the user's Downloads folder); the app's candle store (`local.db`, symbol `Germany 40`, timeframe 60) was verified to be a row-for-row faithful copy (674,842 matched timestamps, OHLC+volume equality). The previous Deriv-Demo npy cache (`backend/data/bench/ger40_asian/cache/M1_full.npy`, 100,000 bars, 2026-08-12..2026-11-20) is untouched and remains correctly labelled.

## 2. Every location where the dataset is labelled — audit result

| location | text | verdict | action |
|---|---|---|---|
| `backend/tests/ger40_orb_research.py` `dq["source"]` (npy branch, ~line 1153) | "symbol 'Germany 40', server Deriv-Demo" | correct — describes the npy cache, which IS the Deriv-Demo MT5 download | kept |
| `backend/tests/ger40_orb_research.py` `write_report_md` design table (~line 1296) | "Germany 40, Deriv-Demo (point 0.01, tick 0.01)" | **DEFECT** — hardcoded row printed verbatim in the Dukascopy-run report → presents Dukascopy data as Deriv-Demo | **FIXED** — row now derived from run metadata: "Symbol (app label) Germany 40 / Data provider Dukascopy DEUIDXEUR (bid prices) CSV export" |
| `backend/tests/ger40_orb_research.py` `meta.broker_spec` | `Germany_40_spec.json` (Deriv MT5 contract spec) | **DEFECT for CSV runs** — Deriv contract spec presented next to Dukascopy prices | **ANNOTATED** — `broker_spec_note`: used only as point/tick sizing convention, not a property of the data |
| `backend/tests/ger40_orb_research.py` `meta.cost_model.spread_source` | "live MT5 symbol_info snapshot = 8.8 pts" | correct as a broker-cost scenario; misleading if read as this dataset's historical spread | **EXPANDED** — states explicitly the 8.8-pt snapshot is a Deriv scenario, historical Dukascopy spread unrecoverable from bid-only data |
| `backend/tests/ger40_orb_research.py` `dq["mt5_volume_caveat"]` | "MT5 tick volume is NOT exchange-traded volume…" | **DEFECT** — misdescribes Dukascopy feed volume as MT5 broker tick volume | **FIXED** — provider-aware caveat for CSV runs |
| `backend/tests/ger40_orb_research.py` maintenance-hour narrative (23:00 Berlin) | npy-cache-specific day-boundary description | stale for Dukascopy runs | **FIXED** — gated to npy runs; CSV runs get a Dukascopy-feed-break summary |
| `backend/app/api/routes/orb_research.py` `_postprocess` | source line without provider | incomplete provenance | **FIXED** — detects `deuidxeur-m1-bid-…` filenames, sets `meta.data_provider = "Dukascopy DEUIDXEUR (bid prices) CSV export"`, `data_provider_kind = third_party_data_vendor`, `data_provider_warning`, `price_type = bid` |
| `backend/app/api/routes/csv_data.py` / `csv_datasets` row | name/symbol "Germany 40", source filename recorded, notes empty | no false Deriv claim, but provider was unrecorded | supplemented by `audit/provenance_audit.json` (dataset notes not retro-rewritten) |
| `backend/app/api/routes/orb_research.py` `list_runs()` baseline chip | "original study cache (npy, Deriv-demo download)" | correct — that baseline IS Deriv-Demo npy data | kept |
| `frontend/src/pages/Experiments.tsx` (ORB Lab UI) | renders dataset name + source filename | no Deriv claim found | backend now supplies provider provenance through run metadata |

## 3. Provider separation (guarantee)

| artifact | provider | used by |
|---|---|---|
| npy cache, 100,000 bars, 2026-08-12..2026-11-20 | Deriv-Demo MT5 server | Asian-breakout study; ORB npy baseline (correctly labelled) |
| candle store, 674,842 bars, 2024-11-22..2026-11-20 | **Dukascopy DEUIDXEUR bid feed** | ORB Lab run `Germany_40_20261122_174838_ef29a0` (mislabeled before this audit; corrected) |

The candle store contains **only** the Dukascopy import for this symbol/timeframe (verified: 0 other rows) — no provider blending ever occurred, and the freeze gate `days`/`qualify_day` results of the existing run were reproduced bit-exact during this audit.

Machine-readable evidence: `backend/data/bench/ger40_orb/audit/provenance_audit.json`.
