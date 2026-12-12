# Stage 1 — Foundation Repair Report

**Branch:** `ger40-orb-research` · **Scope:** foundation only (no strategy, risk, scanner, optimizer, or live-trading changes) · **All work verified on Windows (this machine). Linux compatibility was verified by import-blocking simulation only — see Platform Verification.**

---

## 1. Summary

| Issue | Status | Result |
|---|---|---|
| P2 — Windows-only MetaTrader5 import | Fixed | API starts without MT5; controlled 503-style error on MT5-dependent paths |
| P3 — Missing aiosqlite dependency | Fixed | Added to `requirements.txt`; clean-venv install verified |
| P1 — Alembic revision pin (`0003` vs head `0006`) | Fixed | Head resolved dynamically; fresh + genuine 0003→head upgrades verified |
| C6 — 1,864,147 candles labelled `PARQUET` | Repaired | All 61 months verified and relabelled to GBPUSD; 0 quarantined; recurrence guard added |
| C9 — Bot trades missing user association | Fixed | Bot trades (`user_id NULL`) visible to admin + own trades only; tests added |
| C12 — Infinity/NaN in JSON responses | Fixed | Shared `json_safety` module; strict-JSON verified at unit + HTTP level |
| C8 — Missing `/api/analysis/parse` | Implemented | Contract matches frontend exactly; parser shared with backtest upload path |
| E1 — Env-coupled auth test failures | Fixed | Hermetic `testing` environment; 13 env-dependent failures eliminated |

Final suite: **800 passed / 3 failed / 3 skipped** (baseline: 762 / 17 / 3). The 3 remaining failures are pre-existing issues (C13 migration drift, C14 level-limit-gold) that were explicitly out of Stage 1 scope.

---

## 2. Per-issue detail

### P2 — Windows-only MetaTrader5 import

- **Root cause (verified):** `app/api/routes/research_lab.py` line 40 had `import MetaTrader5 as mt5` at module top level. `main.py` registers this router unconditionally, so `create_app()` raised `ModuleNotFoundError` on any machine without the Windows-only package. (The audit over-stated the breadth: `routes/mt5.py` and `mt5_demo.py` already lazy-import safely.)
- **Change:** `app/api/routes/research_lab.py` — removed the top-level import; added `_require_mt5()` which imports lazily and raises a clear `RuntimeError` ("MetaTrader5 is not available on this platform… no substitute data source was used") instead of faking data. The run executor surfaces this as a controlled failure.
- **Tests:** `tests/unit/test_mt5_optional.py` — blocks `MetaTrader5` at the import-system level (MetaPathFinder), reloads the module (fails before the fix), asserts `_require_mt5()` raises the controlled error, and asserts `create_app()` still builds all routes without MT5.

### P3 — Missing aiosqlite dependency

- **Root cause (verified):** `aiosqlite` was only in `requirements-mt5.txt`, while the active `DATABASE_URL` is `sqlite+aiosqlite://`.
- **Change:** `backend/requirements.txt` — added `aiosqlite>=0.20,<1`.
- **Verification:** clean venv created at `/tmp/stage1-clean-venv`; `pip install -r requirements.txt` succeeded, `aiosqlite 0.22.1` imports, `pip check` clean. No other dependencies added.

### P1 — Alembic migration revision pin

- **Root cause (verified):** `app/database/session.py::create_tables` compared `alembic_version` against the hard-coded string `"0003_instrument_catalog"` while the chain head is `0006_model_schema_alignment` — a stale database passed the production check.
- **Change:** added `_alembic_head_revision()` (resolves the head from `migrations/` via Alembic's `ScriptDirectory`, so it cannot go stale) and rewrote the production check to compare against it, naming both revisions in the error.
- **Verification (this session):**
  - Fresh DB: `alembic upgrade head` → `alembic_version = 0006_model_schema_alignment`, 22 tables.
  - Genuine stale DB: `alembic upgrade 0003_instrument_catalog` then `upgrade head` → reaches `0006` cleanly.
  - A DB at a non-head revision with production checks on → `RuntimeError` naming both revisions (covered by `tests/unit/test_migration_head_check.py`, 4 tests).
- **Note:** a database *created via `create_all`* and then artificially re-pinned to 0003 fails at 0006 (`ix_users_email already exists`) — this is an artifact of the artificial pin (0006's index already exists); it does not affect genuine alembic-managed databases. `local.db` (dev) has no `alembic_version` table and correctly follows the non-production `create_all` path.
- No migrations were deleted or rewritten; no existing migration content changed.

### C6 — Candles labelled `PARQUET`

- **Root cause (verified via git archaeology):** a batch upload applied the operator-typed symbol `PARQUET` to every file in the batch. Current `detect_symbol_from_filename` returns `None` for bare names like `2021-11.parquet`, so the label came from the typed field. 122 monthly `csv_datasets` rows were two interleaved ingest batches: **61 GBPUSD + 61 XAUUSD** files, all under symbol `PARQUET`. Because both instruments shared the same candle key, the GBPUSD ingest **overwrote the XAUUSD candle rows** before this repair — that data loss pre-dates Stage 1 and is not recoverable from the DB (source parquets still exist and can be re-ingested with the new guard in place).
- **Repair process:**
  - `backend/scripts/repair_parquet_symbols.py` (dry-run by default, `--apply` to execute): groups all `PARQUET` candles by month, samples up to 200 rows/month against each candidate instrument's Dukascopy source parquet (`data/m1/Forex/{Majors/EUR-USD,Majors/GBP-USD,Metals/XAU-USD}/BID/…`), requires a unique ≥99 % match to relabel; otherwise quarantines to `UNIDENTIFIED`. `csv_datasets` rows matched by exact row count. Runs inside `BEGIN EXCLUSIVE`, writes a JSON evidence report, and verifies 0 `PARQUET` rows remain and the total candle count is unchanged.
  - Dry run (61/61 months): **every month matched GBPUSD at ~100 %** of sampled rows, 0 % for EURUSD and 0–2 % for XAUUSD. No ambiguous months.
  - **Applied:** `1,864,147` candles relabelled `PARQUET` → `GBPUSD`; **0 quarantined**; total candle count **2,538,989 unchanged**.
  - Post-apply verification: `PARQUET` rows = 0; `candles` now contains only `GBPUSD` (1,864,147, M1) and `Germany 40` (674,842, M1); `csv_datasets` metadata relabelled 61→GBPUSD, 61→XAUUSD (honest metadata for files whose candle data was already overwritten), Germany 40 row untouched.
- **Backups (both 664,535,040 bytes):**
  - `backend/data/backups/local.db.pre-stage1-20261212`
  - `backend/data/backups/local.db.pre-parquet-relabel-20261212-122722`
  - Evidence reports: `backend/data/backups/repair_parquet_20261212_122658.json` (dry run), `repair_parquet_20261212_125307.json` (applied).
- **Recurrence guard:** `app/api/routes/csv_data.py` — `detect_symbol_from_filename` now skips file-extension tokens (`csv`, `parquet`, `xlsx`, …), and `upload_dataset` **rejects any symbol that looks like a data-file extension with a 422** explaining the C6 incident — whether typed by an operator or auto-detected. Unidentifiable uploads already fail with 422 rather than a silent fallback.
- **Tests:** `tests/unit/test_backtest_sources.py` — extension tokens never returned as symbols; upload route rejects `PARQUET` with 422; bare-date filename + no symbol → 422, never a fallback.

### C9 — Bot trades missing user association

- **Root cause (verified):** the Deriv execution worker (`safety.py` → `ExecutionStore.save`) journals bot trades with `user_id NULL`; `trades.py` filtered `user_id == current_user.id` on all four endpoints, making bot trades invisible.
- **Decision (user-approved):** bot trades are platform-level records; visible to **admin-role consumers plus the user's own trades**; everyone else sees only their own.
- **Change:** `app/api/routes/trades.py` — `_visible_trades(request, current_user)` helper; applied to list, stats, get, and export endpoints.
- **Tests:** `tests/unit/test_trades_visibility.py` (6 tests) — admin sees own + bot trades; non-admin sees only own; non-admin gets 404 on a bot trade; admin can fetch it; stats PF null-with-no-losses and computed-with-losses.

### C12 — Infinity/NaN in JSON responses

- **Root cause (verified):** `trades.py` emitted `float("inf")` profit factors; lab stats (`app/quant/lab/stats.py`) returned `inf`; backtest/optimization payloads could carry numpy non-finite values. Python's JSON encoder emits `Infinity`/`NaN` tokens, which are not valid JSON.
- **Changes:**
  - New shared module `app/api/json_safety.py` (`finite_or_none`, `sanitize_finite` — handles nested dicts/lists/tuples, numpy scalars and arrays). Policy: non-finite → explicit `null` ("unknown"), never a misleading finite number; callers needing "no losses" vs "not computed" carry a separate flag.
  - `trades.py`: profit factor `None` when there are no losses; conditional rounding.
  - `lab/stats.py::profit_factor`: returns `None` instead of `inf` (callers verified None-safe).
  - `backtest.py`: run results and results-list equity curves wrapped in `sanitize_finite`.
  - `optimization.py`: leaderboard wrapped in `sanitize_finite`.
- **Tests:** `tests/unit/test_json_safety.py` (6 tests) — inf/−inf/NaN → null; nested structures; numpy scalars/arrays; every sanitized payload survives `json.dumps(..., allow_nan=False)`; original payload not mutated.

### C8 — Missing `/api/analysis/parse`

- **Root cause (verified):** the frontend (`frontend/src/pages/Analyze.tsx`, import-mode file input) posts `{csv_data}` (CSV text or base64 data-URL for .xlsx) to `/api/analysis/parse` and consumes `{bars}`; the backend had no such endpoint, so the feature 404'd.
- **Change:** `app/api/routes/analysis.py` — `POST /parse` accepting `ParseRequest{csv_data}`, reusing the exact parser (`parse_uploaded_data`) the backtest upload path uses, returning `{count, bars}` with Bar-shaped rows (`timestamp/open/high/low/close/volume`), 422 on unparseable/OHLC-incomplete/empty input, output passed through `sanitize_finite`. No dummy success paths.
- **Tests:** `tests/unit/test_analysis_parse.py` (4 tests) — 200 with correct Bar rows; strict JSON (no Infinity/NaN constants); 422 on garbage and empty; output consistent with the backtest parser.

### E1 — Hermetic test environment

- **Root cause (verified):** `ENVIRONMENT=development` makes `app/api/security.py` auto-authenticate as admin (`protect_api` sets `role="admin"`). 13 tests asserting auth enforcement (401/403) failed wherever tests ran in development mode — an environment coupling, not a code defect.
- **Change:** `app/config.py` — `ENVIRONMENT` validator now also accepts `testing` (no dev auto-admin, no production-only startup checks). `tests/conftest.py` sets `ENVIRONMENT=testing`.
- **Result:** the 13 env-coupled failures disappeared with **no cascade** — no test depended on dev auto-admin (scanner tests already supply their own API keys).

### Collateral fix

`tests/unit/test_research_lab.py` — two gold-history tests monkeypatched `research_lab.mt5`, a module attribute that P2's lazy import removed. Patch target changed to `sys.modules["MetaTrader5"]`; both tests pass again. No production code touched beyond the listed files.

---

## 3. Files changed

**Production code** (minimal diffs; reviewed against strategy-logic changes — none):
- `backend/app/api/routes/research_lab.py` (P2)
- `backend/requirements.txt` (P3)
- `backend/app/database/session.py` (P1)
- `backend/app/api/routes/csv_data.py` (C6 guard)
- `backend/app/api/routes/trades.py` (C9, C12)
- `backend/app/api/json_safety.py` (new, C12)
- `backend/app/api/routes/backtest.py`, `optimization.py`, `app/quant/lab/stats.py` (C12)
- `backend/app/api/routes/analysis.py` (C8)
- `backend/app/config.py`, `backend/tests/conftest.py` (E1)

**Scripts:** `backend/scripts/repair_parquet_symbols.py` (new).

**Tests added:** `test_mt5_optional.py`, `test_migration_head_check.py`, `test_json_safety.py`, `test_trades_visibility.py`, `test_analysis_parse.py`, plus C6 regressions in `test_backtest_sources.py`.

**Untouched by me:** `app/quant/scanner.py` and the other pre-existing uncommitted files (`gold_liquidity_forward.py`, `fetch_fred_gold.py`, `test_gold_liquidity_forward.py`, `QUANT_SYSTEM_FEASIBILITY_AUDIT.md`) were preserved as found.

---

## 4. Test results

| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Audit baseline | 762 | 17 | 3 |
| After E1 + repairs (pre new tests) | 776 | 5 | 3 |
| **Final (all Stage 1 work in)** | **800** | **3** | **3** |

The 3 remaining failures are pre-existing and out of Stage 1 scope:
- 2 × `test_level_limit_gold.py` (C14: `89.0 == 90` boundary and `DataFrame.outcome` attribute — strategy-implementation vs test disagreement; deliberately not "fixed" by weakening tests or changing strategy logic).
- 1 × `test_migrations.py::test_migration_builds_schema_without_drift` (C13: models/migrations drift for `csv_datasets`; proper fix is a reviewed migration 0007).

None of the 3 relate to Stage 1 issues. The two `test_research_lab.py` gold-history tests that my P2 change initially broke are fixed and passing in the final run.

---

## 5. Platform verification — honest statement

- **Windows (this machine):** full test suite executed and passing as reported; MT5 package present and the research-lab MT5 tests run against fakes; no live account connected, no real orders placed.
- **Linux:** **not tested on real hardware.** Verified by simulation: `create_app()` and the research-lab module import cleanly with `MetaTrader5` import-blocked, and `_require_mt5()` fails with a controlled error. Real-Linux startup should be confirmed in Stage 2 (e.g. a Docker smoke run).
- **Fresh-database migration:** verified (0001→0006, 22 tables). **Upgrade from stale 0003:** verified via a genuine alembic-managed 0003 database.

---

## 6. Risks

- `lab/stats.py::profit_factor` now returns `None` where it returned `inf` — any consumer doing arithmetic on it directly would need a None check; all current callers were verified None-safe.
- The `testing` environment value is now accepted by config validation; it behaves as neither development nor production everywhere (only security.py branches on the value).
- The XAUUSD M1 candle data destroyed by the original PARQUET double-ingest **cannot be recovered from the database**; the dataset metadata rows for it were relabelled honestly (XAUUSD) and the source Dukascopy parquets remain available for re-ingestion with the new guard active.
- `sanitize_finite` adds a serialization pass on backtest/leaderboard payloads; cost is negligible at these payload sizes.

## 7. Not done (by scope)

No new strategies, optimizer, scanner worker, AI generation, live trading, or changes to entry/exit logic or risk parameters. No migrations rewritten. No fake responses. Stage 1 does **not** make the platform production- or live-trading-ready — see `STAGE_1_REMAINING_BLOCKERS.md`.
