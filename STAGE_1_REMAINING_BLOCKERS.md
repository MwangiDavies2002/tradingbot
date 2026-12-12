# Stage 1 — Remaining Blockers

Must be resolved before or during Stage 2. Ordered by priority.

## 1. C13 — Migration / models drift (`test_migrations.py::test_migration_builds_schema_without_drift`)

Alembic's schema and `app/database/models.py` have drifted; the no-drift test fails. Fresh databases migrate fine (verified), so this does not block startup, but every future migration is built on sand until reconciled.
**Fix:** a reviewed migration `0007_model_drift_alignment` that moves the schema to exactly match the models. Must not rewrite existing migrations. Effort: small–medium; requires the standard autogenerate-diff review.

## 2. C14 — `test_level_limit_gold.py` failures (2)

`test_prior_levels_are_not_available_inside_their_source_period` (level boundary `89.0 == 90`) and `test_expiry_rerolls_once_and_respects_cap` (`DataFrame.outcome` attribute missing). Either the level-limit-gold implementation regressed or the tests encode behaviour the implementation never had. Stage 1 deliberately did not touch strategy logic to make tests pass.
**Fix:** reconcile implementation and tests against the intended level-window semantics; needs a decision on which side is correct. Effort: small. Must precede any Stage 2 research work that uses this strategy path.

## 3. XAUUSD M1 candle data destroyed by the original PARQUET double-ingest

The GBPUSD ingest overwrote the XAUUSD rows under the shared `PARQUET` candle key before this repair. The DB now holds honest XAUUSD `csv_datasets` metadata but **zero XAUUSD candles**.
**Fix (Stage 2):** re-ingest from the intact Dukascopy sources at `C:/Users/win/Downloads/TradingData/data/m1/Forex/Metals/XAU-USD/BID/*.parquet`, one file per upload with symbol `XAUUSD` (the new 422 guard now blocks a repeat of the collision). Effort: small, mechanical.

## 4. Real-Linux startup not yet verified

P2 was verified by import-blocking simulation on Windows only. Before deploying anywhere off-Windows, run a container/native smoke test: `create_app()` boots, `/api/research-lab` MT5-dependent actions return the controlled failure, everything else serves.
**Fix:** one Docker run with the repo and `ENVIRONMENT` set; no MT5 installed. Effort: small.

## 5. Pre-existing environment dependencies in local development

`.env` contains live broker account identifiers (Deriv account `6294368`, real app id) and a Supabase host. Tests are hermetic now, but the dev environment still points at a real Deriv account; `LIVE_TRADING_ENABLED=false` is the only guard.
**Fix (before demo/live stages):** rotate these credentials out of the repo `.env`, add `.env` to `.gitignore` if not already, and keep demo/live accounts in environment-specific files. Effort: small, operational.

## 6. Verify `Germany 40` dataset ingest history

`csv_datasets` shows a single Germany 40 row (674,842 candles) versus 61 monthly rows for GBPUSD/XAUUSD — consistent with a one-shot ingest, but Stage 2 should confirm the source and timeframe mapping (M1) before research runs depend on it. Effort: trivial check.

---

None of these block the Stage 1 success criterion (reliable, installable, consistent foundation); items 1–3 should be scheduled early in Stage 2 because research correctness depends on them.
