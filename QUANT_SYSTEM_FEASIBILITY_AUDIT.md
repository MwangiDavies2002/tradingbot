# QUANT SYSTEM FEASIBILITY AUDIT

**Repository:** `mean-reversion-bot_2` (branch `ger40-orb-research`), main app in `mean-reversion-bot/`
**Audit date:** 2026-12-12 (codebase timestamps and logs run through 2026-12-12)
**Method:** full static read of `backend/app` (137 modules), `frontend/src`, configs, docs, SQLite stores, and git history; full unit/integration test run (`pytest tests/unit tests/integration`); venv/dependency inspection. No live accounts contacted, no orders placed, no files modified.
**Test result:** **762 passed, 17 failed, 3 skipped** in 4 min 46 s (failure analysis in §6.3).

---

## 1. Executive summary

The project is **not one system but three**, sharing a FastAPI backend:

1. **A strategy research platform** (the "Experiment/Research Lab", `backend/app/quant/lab/`, `backend/app/backtesting/`) — genuinely built, well-tested, causality-disciplined, and **the part that actually gets used**. It has run ~20 durable research studies on GER40 and XAUUSD against 2.5 M real M1 candles.
2. **A Deriv live-trading worker** (`app/bot.py`, `app/execution/`) — real, carefully engineered, fail-closed… and **empirically cold**: zero trades, zero signals, zero paper trades ever recorded in any store.
3. **An MT5 demo execution path** (`app/execution/mt5_demo.py`) — a real MetaTrader5 integration, demo-accounts-only by design — also never run (journal = 0 rows).

**The single most important fact:** the execution/safety architecture is complete but has never executed a single order, live, demo, or paper. The forward-scanner evidence gate the project's own docs define as the prerequisite for promotion (300–500 closed outcomes, `QUANT_CONTINUATION.md` item 8) has **not started**. The project's center of gravity is offline research on XAUUSD; the bot is a shell around it.

**No AI/LLM strategy generation exists anywhere** — no code, no dependency, and (in the corrected docs) no honest claim. The "ML" surface is a 60-line per-call refit logistic regression (`core/engine/ml_model.py`) and a 26-line hardcoded rule table (`core/engine/tree_model.py`).

**No true deadlocks were found.** There are no circular imports, no infinite blocking loops, no event-loop starvation in the async paths. The "deadlocks" the project hit are of a different kind: **unfinished subsystems that look finished** (the optimizer, the mean-reversion template family, the news pipeline, the forward scanner), **platform/packaging traps** (Windows-only import at API startup, missing `aiosqlite`, a production startup check pinned to a dead migration revision), and **methodological flaws** (verdict selection on OOS data).

**Verdict on the ultimate question:** yes — this codebase can realistically become a robust quant research → backtest → demo → live platform. The research half is ~80% there and is the best part of the repo. The shortest path is *not* more features: it is (1) fix ~15 small, well-localized bugs, (2) wire the already-built XAUUSD v3 forward candidates through the existing scanner and actually run it for weeks, (3) treat the "optimizer" and "AI generation" stories as out of scope until forward evidence exists.

---

## 2. Existing architecture and system inventory

### 2.1 Top-level layout

| Path | What it is | Status |
|---|---|---|
| `mean-reversion-bot/backend/app/` | FastAPI app (~105 routes), quant research lab, execution layer | Active, primary |
| `mean-reversion-bot/frontend/` | React 18 + Vite + zustand + recharts, 16 pages | Active, polling-only |
| `mean-reversion-bot/backend/data/` | SQLite stores: `local.db` (664 MB), `scanner.sqlite3`, `analysis.sqlite3` (37 MB), `mt5_journal.sqlite3`, `bench/` (1.1 GB) | Heavily used |
| `dukascopy_downloader/` | Standalone Dukascopy tick→M1 downloader (LZMA bi5 decode) | Real; the operative corpus came from an uncommitted variant writing monthly parquet |
| `mean-reversion-bot/*.md` | PHASE1–6 docs + corrected `PRODUCTION_READINESS.md` runbook | Layered; PHASE docs superseded |
| `mean-reversion-bot/backend/migrations/` | Alembic 0001→0006 | Head `0006_model_schema_alignment` |
| `.venv` / `.venv-mt5` / `.venv313` / `.micromamba` | Four Python environments | `.venv` (Python 3.12.1) is the working one |

### 2.2 Stack actually in use

- **API:** FastAPI 0.115.0, uvicorn 0.30.6, pydantic 2.11.7, 20+ routers.
- **DB:** **SQLite via `aiosqlite` is the operated configuration** (`backend/.env` line 48). Supabase Postgres exists as a commented-out/backup URL and a vestigial `supabase_client.py` used by exactly one diagnostic route. One hard exception: the Deriv worker's `ExecutionStore.acquire()` (`execution/safety.py`) **requires Postgres** (session-level advisory locks) — the bot cannot run on SQLite.
- **Broker:** Deriv WebSocket (`wss://ws.derivws.com/websockets/v3`) — primary; MetaTrader5 5.0.6180 — Windows demo-only; OANDA config fields exist but have **no adapter** (`broker_registry.py` is a 28-line validator, not an abstraction).
- **Optional:** Redis 5.1.1 (cache only; app degrades gracefully without it), Prometheus/Grafana (real, `docker-compose.monitoring.yml` + `ops/alerts.yml`), Sentry (unused), Telegram alerts (built, mostly unwired — §7 B5).
- **Data science:** numpy 2.5.3, pandas 2.2.3, statsmodels 0.14.6, scipy 1.18.1. **Note:** `requirements.txt` pins `numpy==1.26.4` while the working venv has 2.5.3 — the pin is not what runs.

### 2.3 Runtime process model

- API: `uvicorn app.main:app` — one process, 105 routes, lifespan does DB check + optional Redis ping + ForexFactory auto-sync.
- Deriv worker: `python -m app.bot` — **separate process**, owns the Postgres advisory lock, writes heartbeats; the API's start/stop endpoints only flip a durable `trading_control` row the worker observes. Correct process separation.
- MT5 demo runner: in-process thread of the API (Windows-only, localhost-locked), with a cross-process `msvcrt` file lock.
- Research jobs: `quant/jobs.py` — SQLite-backed queue, single worker, process lock, crash recovery.

### 2.4 What the logs and databases prove has actually run

| Evidence | Finding |
|---|---|
| `local.db` | 2,538,989 candles (5 years, 2021-11→2026-11, M1); 13 backtest_results; 123 csv_datasets; **0 rows** in `trades`, `signals`, `execution_records`, `paper_trades`, `bot_events`, `news_events`, `users`, `research_*`, `strategy_combinations`, `similarity_clusters`, `exploration_rounds` |
| `scanner.sqlite3` | **0 rows in all 6 tables** — the forward scanner has never observed anything |
| `mt5_journal.sqlite3` | 1 saved strategy config, **0 journal rows** — no demo session ever started |
| `analysis.sqlite3` | 49 analyses (48 complete) — but all backfilled `phase6 bench import`, not operator runs |
| `bench/` (1.1 GB) | Real completed studies: GER40 ORB (incl. an ATR look-ahead fix audit `52bbaab8`), Asian retest, intraday momentum, TSM, mean-reversion templates, Supply&Demand (honest negative result), XAUUSD level-limit ×3, breakout-reversal, liquidity-v3 ×4 |
| `logs/backend.err.log` | API running as of 2026-12-12; **only recurring content: ForexFactory sync failing 403 every 15 min for days** |

---

## 3. Features currently working (evidence-backed)

1. **The General Research Lab** (`app/quant/lab/` + `routes/research_lab.py`). Immutable config snapshots with SHA-256 verification on every read, dataset/config/code fingerprints, duplicate-run rejection, determinism re-runs, per-dataset batch isolation, chronological dev/val/OOS splits with boundary purging, Bonferroni across prespecified grids, and a test asserting the lab never imports the execution layer. Causality is unit-tested (`test_indicators_are_causal`, `test_future_data_cannot_change_past_trades`).
2. **Three real backtest engines**: `backtesting/backtest_engine.py` (Deriv multiplier semantics, next-open fills, gap-aware stops, stop-first intrabar policy), `backtesting/hybrid.py` (campaign A–D comparator with HTF regime gating, partial exits), and `app/quant/contracts.py::ContractBacktest` (the most honest cost model in the repo: spread basis, tick slippage, size-based impact, rollover financing, point-in-time FX with a staleness guard, refuses unconfirmed specs).
3. **Walk-forward + untouched holdout + Monte Carlo**: `backtesting/research.py::walk_forward` (train-only selection) and `quant/validation.py::validate_strategy` (3 folds on first 80%, frozen final 20% holdout, doubled-cost stressed holdout, sensitivity grid); seeded IID-bootstrap Monte Carlo in `research.py::monte_carlo`.
4. **One strategy interface across backtest and live** — `core/engine/signal_engine.py::SignalEngine.evaluate` is called by `bot.py`, `tick_consumer.py`, `mt5_demo.py`, and every backtest engine. Signals are shared; *execution semantics* are not (§10.3).
5. **The Deriv execution stack** (`execution/deriv_client.py`, `order_manager.py`, `safety.py`): intent-before-side-effect journalling, uncertain-timeout → UNKNOWN → operator reconciliation, full portfolio reconciliation every cycle, broker-side SL/TP via `limit_order`, client-side backup exits, durable kill switch, advisory-lock single ownership. Exceptionally well tested (`tests/unit/test_execution_safety.py`).
6. **The MT5 demo runner** (`execution/mt5_demo.py`, ~1000 lines, real `MetaTrader5` package): demo-account hard gate, broker-side SL/TP in `order_send`, cost-aware sizing via `order_calc_profit` binary search, filling-mode selection, `order_check` before send, at-most-once keyed decisions, 15 s deal reconciliation with event dedupe, daily equity-loss latch.
7. **Live candle pipeline with no look-ahead** (`data/tick_consumer.py`): evaluates only the previous completed candle on strictly-sequential epochs, rejects stale (>30 s) and invalid candles, gap → entries blocked.
8. **Circuit breaker with persistence** (`core/risk/circuit_breaker.py`): ACTIVE/PAUSED/HALTED/COOLDOWN, snapshot/restore through `trading_control.risk_state`, survives restarts.
9. **Data ingestion**: CSV/Excel/parquet upload with 100 MB cap, gzip middleware, symbol/timeframe auto-detection, epoch sanity checks, dialect-verified upserts — 2.5 M candles prove it works.
10. **Monitoring chain**: DB-backed `/api/metrics` Prometheus exposition + Grafana compose + 4 alert rules; `worker_health.py` heartbeat healthcheck wired into compose.
11. **Auth/roles + append-only research registry** with DB-level immutability triggers (both SQLite and Postgres DDL).
12. **The `institutional/` package** — 16 modules of honestly-scoped *offline* research calculators (market-making sim, order-lifecycle ledger, Black-Scholes marks, execution schedules), every entry returning `"live_authorized": False`. Real code, correctly scoped, despite the grandiose name.

---

## 4. Features partially implemented

| Feature | State | Where it stops |
|---|---|---|
| Trailing stops | Dead code | `order_manager.py::monitor_tick` gates on `Settings` fields that don't exist; new SL never pushed to broker (no Deriv modify endpoint); `PRODUCTION_READINESS.md` admits "not wired" |
| Deriv order modification | Absent | No update-SL/TP method in `deriv_client.py` at all |
| Strategy optimization loop | Scaffolding only | `quant/optimization/scheduler.py` queues candidates nothing consumes; `baseline.py::RandomBaselineEngine.run_random` returns the *real* engine's results; `FeedbackEngine` imported, never called; 0 rows in all three optimization tables |
| Telegram alerts | Built, unwired | `AlertManager` instantiated in `bot.py:175` but only `bot_started`/`bot_stopped` ever called; trade/CB/API-error alerts never fire |
| Equity curve persistence | Read, never written | No constructor call for `EquitySnapshot` anywhere; `/api/risk/equity` and the dashboard chart are permanently empty |
| News pipeline | Implemented, starved | ForexFactory RSS returns 403 since at least 2026-12-07; `news_events` = 0 rows; news-mode confluence permanently "unknown" (fail-closed, so not dangerous) |
| Forward scanner (XAUUSD v3) | Half-wired, fail-closed | Uncommitted `scanner.py` adds `gold_liquidity_v3_forward` mode but `Scanner.start()` deliberately raises "worker is not installed"; `gold_liquidity_forward.py` (untracked) has the six frozen candidates A–F |
| Multi-symbol execution | Absent by design | Deriv worker single-pair; MT5 runner single-symbol; docs admit "future work" |
| Vercel/Docker deployment | Config only | `vercel.json` + `api/index.py` exist but 60 s serverless cap contradicts worker loops; Docker engine unavailable locally; **prod startup is hard-broken** (§6 blocker P1) |
| DCA/safety orders, martingale | Implemented, contractually disabled | PHASE3 banner: "not supported"; research rejects scaling configs until simulator parity is validated |
| Frontend Logs page | Fake | `Logs.tsx` generates mock entries client-side every 5 s |

---

## 5. Features completely missing

- **AI/LLM strategy generation** — nothing: no package, no route, no code (grep across `backend/app` + `frontend/src` finds zero references). The commit "final with mistral" refers to the coding assistant used, not an AI feature.
- **Tick-level backtesting** — everything is OHLCV bar-based; raw ticks are decoded in memory by the Dukascopy tool and discarded.
- **Partial fills, queue position, order-book depth** — acknowledged in engine metadata as out of scope everywhere.
- **Portfolio-level multi-strategy allocation** — one strategy, one symbol, one engine at a time; exposure caps exist but no allocation logic.
- **A real WebSocket dashboard** — no `/ws` endpoint; the frontend polls every 5 s.
- **Live trading** — every enforcement point (`LIVE_TRADING_ENABLED`, demo gates, `trading_control.enabled=0`) works, and consequently nothing live has ever happened.

---

## 6. Critical bugs and deadlocks

### 6.1 No true deadlocks — then what stopped development?

There are **no circular dependencies** (the import graph is acyclic; the two documented cross-route imports in `instrument_catalog.py` work), no infinite blocking awaits in async paths, no unbounded loops outside the by-design reconnect/retry loops. The repeated "deadlock" experience almost certainly came from three structural patterns:

1. **Subsystems that look finished but have no loop-closer** — the optimizer queues candidates nobody consumes; the scanner raises "worker is not installed"; alerts are built but never called. Time spent "integrating" these feels like hitting a wall because there is genuinely nothing on the other side.
2. **Environment-dependent behavior** — tests and dev flows silently change behavior with `ENVIRONMENT=development` (auto-admin), the wrong venv, or SQLite vs Postgres. The same command works one day and 401s the next.
3. **Contract drift between frontend and backend, and between migrations and code** — endpoints called that don't exist (`/api/analysis/parse`), migrations missing for models that exist (`csv_datasets`), production startup pinned to a revision that is no longer head.

### 6.2 Blocker register

IDs P (production-blocking), C (capability bug), M (methodological), E (environment/packaging). Each: location → cause → classification → smallest viable fix → new dependencies.

| ID | Location | Cause | Class | Smallest fix | New deps |
|---|---|---|---|---|---|
| **P1** | `app/database/session.py::create_tables()` | Production check pins `alembic_version == "0003_instrument_catalog"` but head is `0006` → after the documented `alembic upgrade head`, the prod API and bot worker **always raise at startup** | Coding error (stale guard) | Accept any revision ≥ 0003 or import the head constant | No |
| **P2** | `app/api/routes/research_lab.py:40` (`import MetaTrader5 as mt5`, top-level) registered unconditionally in `app/main.py:247-248` | `create_app()` imports a Windows-only C extension at module import → **the API cannot start on Linux/Vercel/Docker at all** | Coding error (platform import not guarded) | Lazy-import MetaTrader5 inside the handlers that need it | No |
| **P3** | `backend/requirements.txt` | Missing `aiosqlite` while the shipped config uses `sqlite+aiosqlite` → clean install crashes at engine creation | Packaging error | Add `aiosqlite>=0.20,<1` | No |
| **C1** | `app/quant/lab/mean_reversion_templates.py` + `lab/service.py::execute_experiment` | Per-variant `direction` never read from rows → family default `"both"` raises `ValueError`; `direction: "long"` silently simulates short variants as longs | Coding error | `sim_params["direction"] = row.get("direction") or config.get("direction","long")` | No |
| **C2** | `mean_reversion_templates.py::bollinger_band_variants` | (a) `close_inside` ANDs mutually-exclusive conditions → always False → zero trades silently; (b) `opposite_band` exit references nonexistent indicator `bollinger_bandwidth` → run crashes; (c) all four `exit_method` values are cosmetic | Coding error + unfinished | Fix condition; drop the indicator line; remove fake options | No |
| **C3** | `mean_reversion_templates.py::rsi_variants` | `candle_confirm` builds `rsi < rsi` (the `shift:1` operand key is silently ignored by `conditions.resolve_operand`) → zero trades | Coding error + missing validation | Add lag support to operands; **reject unknown operand keys** so this class fails loudly | No |
| **C4** | `mean_reversion_templates.py::vwap_variants` | Deviation logic uses operators (`-`,`*`,`+`) that don't exist in the whitelist, is discarded, and returns a placeholder condition for both directions | Unfinished | Implement with existing primitives or delete the deviation options | No |
| **C5** | `app/quant/lab/simulation.py::simulate_variant` | `per_day_taken[d] += 1` inside the horizon loop → k horizons consume k daily-trade budget; `max_trades_per_day≥2` configs effectively unusable | Coding error | Increment once per event | No |
| **C6** | `app/api/routes/csv_data.py::detect_symbol_from_filename` (+ DB repair) | Extension token matched as symbol → **1,864,147 candles stored under `symbol='PARQUET'`**, unreachable by symbol-targeted backtests | Coding error + data corruption | Exclude extension tokens; one-off `UPDATE candles SET symbol=… WHERE symbol='PARQUET'` | No |
| **C7** | `app/data/historical_fetcher.py::PUBLIC_HISTORY_ENDPOINT` | Uses undocumented app-id-free endpoint `wss://api.derivws.com/trading/v1/options/ws/public`; documented API is `wss://ws.derivws.com/websockets/v3?app_id=…` | External limitation (unverified live) | Switch to documented endpoint with public `ticks_history` | No |
| **C8** | Missing `POST /api/analysis/parse`; caller `frontend/src/pages/Analyze.tsx:379` | Frontend/API contract drift → CSV-import preview broken | Unfinished | Add `/parse` reusing `parse_uploaded_data` (~10 lines) | No |
| **C9** | `app/api/routes/trades.py::list_trades` (+ stats/get/export) | Filters `Trade.user_id == current_user.id`; `ExecutionStore.save` writes `user_id=None` → **bot trades invisible in `/api/trades`** | Wiring defect | Include `user_id.is_(None)` for local scope, or stamp a system user | No |
| **C10** | `app/quant/optimization/baseline.py::run_random` | Returns the deterministic engine's report — the random baseline does not exist | Unfinished/misleading | Implement a random-entry engine or delete the class | No |
| **C11** | `app/main.py` lifespan → `sync_forex_factory_feed` | ForexFactory RSS bot-blocked (403) for days; `news_events` permanently empty | External limitation | Licensed calendar provider, or disable auto-sync (code already fail-closes on unknown news) | Optional subscription |
| **C12** | `app/api/routes/trades.py::trade_stats` | `profit_factor = float("inf")` serialized as non-strict JSON `Infinity` | Minor coding error | Return `None` (bot_control already does) | No |
| **C13** | `tests/unit/test_migrations.py::test_migration_builds_schema_without_drift` | `csv_datasets` model has **no Alembic migration** → schema drift detected | Migration debt | Add migration 0007 for `csv_datasets` | No |
| **C14** | `tests/unit/test_level_limit_gold.py` (2 failures) | Prior-day level off by one price increment; `DataFrame.outcome` attribute error | Coding error/test drift | Reconcile `level_limit_gold.py` level roll logic with the test | No |
| **M1** | `app/quant/lab/families.py::compute_verdict` | "Best" variant selected **on OOS expectancy**, then its own p-value tested → headline verdicts are anti-conservative; Bonferroni across the grid doesn't remove selection-on-OOS bias | Methodological flaw | Predeclare the headline variant or compute the verdict on dev/val-selected variant's OOS stats only | No |
| **M2** | `app/backtesting/backtest_engine.py` | `spread_pips` misnamed — it is price units; cross-engine cost confusion likely | Coding error (naming) | Rename to `spread_price` everywhere | No |
| **M3** | `quant/optimization/similarity.py` | Distance 0 for any parameter outside two hardcoded lists → clustering can merge materially different configs | Architectural limitation | Derive lists from `EngineConfig` ranges; warn on unlisted fields | No |
| **E1** | `pytest` run with shipped `.env` | 13 of 17 failures are auth-permission tests expecting 401/403 but getting 200/201/422 — because `ENVIRONMENT=development` auto-authenticates as admin (`app/api/security.py:18-21, 99-104`). **The suite is not hermetic against `.env`** | Environment coupling | Set `ENVIRONMENT=testing` in test setup or override settings in `conftest.py` | No |

### 6.3 Test-suite failure triage (762 pass / 17 fail / 3 skip)

- **E1 group (13 failures):** `test_institutional_research` (3), `test_instrument_catalog` (2), `test_paper_evidence`, `test_research_registry` (2), `test_scanner`, `test_scanner_mappings`, `test_scanner_sessions`, `test_scanner_spreads` — all are the same environment coupling; not product bugs.
- **Real failures (4):** C13 (migrations drift) and C14 (level-limit gold ×2) — plus one level-limit test asserting `89.0 == 90`, a genuine code/test disagreement on prior-day level construction.

---

## 7. Root causes of the major blockers

1. **Platform coupling grew silently.** MetaTrader5 entered the import graph of a route that is registered on every platform (`P2`), and SQLite became the operated DB without entering `requirements.txt` (`P3`). Both are consequences of developing exclusively on one machine with one working venv: the environment, not the code, carries the dependency truth.
2. **The "template family" layer was written against a condition DSL it doesn't fully respect.** `conditions.py` has a strict operator whitelist, but the mean-reversion templates emit operands with keys (`shift`) and operators (`-`) outside it, and the validator doesn't reject unknown keys — so impossible conditions compile to silently-False predicates instead of errors (C2, C3, C4). This is why those strategies "ran" and produced zero or nonsense trades.
3. **Selection bias crept into an otherwise-disciplined lab.** The lab's machinery (prespecified grids, Bonferroni, inspect-once) is real, but `compute_verdict` picks the max-OOS variant as the headline — reintroducing, at the last step, exactly the bias the rest of the pipeline exists to prevent (M1).
4. **Optimization was scaffolded, never closed.** Fingerprinting, similarity clustering, and a diversity scheduler were built as if a batch executor would follow; it never did. The leftover surface now misleads (`C10`, M3) and occupies three empty tables.
5. **Forward evidence collection never started**, so every downstream gate (demo eligibility, promotion) has nothing to consume. The scanner exists; the XAUUSD v3 forward adapter exists (untracked, SHA-pinned); the connecting worker was never written — and was deliberately made fail-closed so the half-wiring can't run.

---

## 8. Feasibility matrix (A–E)

A = achievable as-is · B = achievable with modification · C = achievable only via external service/alternative tech · D = impossible under current constraints · E = unverified.

| Capability | Cat | Basis |
|---|---|---|
| Historical candle acquisition (CSV/parquet/MT5) | **A** | Working; 2.5 M candles |
| Historical candle acquisition from Deriv API | **E** | `historical_fetcher.py` wired but endpoint suspect (C7); needs one live test |
| Tick-level backtesting | **B/C** | Dukascopy tick decode already exists in `dukascopy_downloader/download_hour`; would need a tick store + tick replay engine. Bar-level is sufficient for current strategies |
| Candle backtesting with realistic costs | **A** | `ContractBacktest` + lab R-based scenarios; stop-first policy is honest and conservative |
| Strategy development in Python | **A** | `SignalEngine` + lab families/conditions; genuinely shared backtest↔live |
| Technical indicators / custom signals | **A** | `core/indicators/*`, `quant/lab/indicators.py`, causal and tested |
| Rule-based & statistical strategies | **A** | 7 lab families with real runs |
| AI-assisted strategy generation | **B** | Nothing exists today, but nothing prevents it: the lab's `conditions.py` DSL + family registry is a safe, validatable target representation for LLM-generated candidates (generate config JSON, validate against the whitelist, run the lab). Do **not** let an LLM write free-form trading code |
| Automated strategy optimization | **B** | Engines + metrics exist; a batch runner over `strategy_combinations` is the missing ~200 lines; overfitting defenses (holdout, Bonferroni) already in place — but see M1 |
| Walk-forward / OOS validation | **A** | `research.py` + `validation.py` |
| Monte Carlo testing | **A** | Seeded IID bootstrap; per-trade independence assumption documented |
| Multiple instruments & timeframes | **A** (research) / **B** (live) | Lab is dataset-driven; live worker is single-symbol by design |
| Multiple strategies simultaneously | **B** | Scanner already supports candidate lists; portfolio layer absent |
| Portfolio-level risk management | **B** | Per-trade/per-symbol caps exist (`core/risk/position_sizer.py`, config caps); cross-strategy allocation does not |
| Demo/paper trading | **A** | MT5 demo runner + paper ledger + scanner paper evidence all built — never exercised, so allow a shakedown week |
| Live trading via MT5 | **B** | Real integration; demo-only by code; live = remove the gate + broker approval — technically trivial, procedurally not |
| Live trading via Deriv | **A** | Worker complete; validated against demo scope; never run (E for actual live behavior) |
| Automatic order placement/modification | **A** / **C** | Placement yes (both brokers); modification: MT5 yes, **Deriv no** (API contract has no SL-update for these products — external limitation) |
| SL/TP and position management | **A** | Broker-side both brokers + client-side backup on Deriv |
| Broker position reconciliation | **A** | Both stacks (Deriv 2 s cycle — over-aggressive, §10; MT5 15 s deal sync) |
| Live performance monitoring | **A** | `/api/metrics`, Prometheus/Grafana, decision receipts |
| Auto-shutdown on critical failure | **A** | Fail-closed everywhere: UNKNOWN blocks entries, gaps block entries, breaker halts, heartbeat kill switch |
| Deploy strategy without rewriting | **A** | Family/config registry + frozen SHA-pinned configs |
| 24/7 VPS operation | **B** | Compose + healthcheck exist; needs Linux build fixed (P2), Postgres for the worker, and the prod startup fix (P1) |
| GPU acceleration | **D (unnecessary)** | Nothing in the workload (bar loops, logistic regression) benefits; CPU is ample |
| Local LLM for research tasks | **C** | No local model runtime exists; feasible externally but the deterministic lab already covers validation — LLM belongs in *candidate generation* only |
| ForexFactory news feed | **C** | 403-bot-blocked; needs licensed calendar API |

---

## 9. External API, broker, hardware, and data limitations

**Confirmed from code/docs (not assumption):**
- **Deriv:** multiplier products settle in cash; the client implements proposal/buy/sell/portfolio/balance/subscriptions — **no SL-modify endpoint** used. `safety.py` pins USD-only, multiplier-only, demo/live flag matching. The public candle endpoint used by `historical_fetcher.py` doesn't match the documented API (C7, unverified live).
- **MT5:** `MetaTrader5` package is Windows-only; terminal must run locally; demo-mode hard gate; `trade_stops_level` respected; filling-mode negotiated.
- **Deriv worker requires PostgreSQL** (advisory locks in `ExecutionStore.acquire`) — a hard architectural constraint for VPS deployment.
- **ForexFactory RSS is bot-blocked** (403, days of log evidence).
- **Vercel:** 60 s function cap is incompatible with the worker/research loops; and with `P2` the API can't even import on Linux today. Dashboard-only deployment could work after P2 is fixed.
- **Data licensing:** Dukascopy data (5 years, 3 symbols) is the operative corpus; Deriv synthetics are proprietary feed data; no paid data subscriptions are wired.

**Needs verification (E):**
- Whether the documented Deriv WS endpoint serves the full 5-year M1 history needed (else CSV import remains the pipeline).
- Actual Deriv rate limits under the current 2 s reconciliation cadence (~2N+2 calls/cycle) — likely to matter with positions open.
- MT5 broker-specific behaviors (requotes, `TRADE_RETCODE_REQUOTE` handling — currently any rejection kills the worker by design).
- Live slippage/spread on XAUUSD vs the `ContractBacktest` assumptions — exactly what the forward scanner is for.

**Hardware:** 2.5 M-candle backtests and 1.1 GB of research artifacts ran on this desktop; nothing observed needs GPU or cloud. A $10–20 VPS with Postgres suffices for 24/7 operation of the current single-strategy worker.

---

## 10. Architectural weaknesses

1. **Two execution stacks, zero shared interface.** `DerivClient` and `MT5DemoRunner` share only `SignalEngine`. Different order models, sizers, journals, state machines. `broker_registry.py` validates broker names it cannot execute. A minimal `BrokerClient` protocol (connect, place, close, positions, balance) would let one order-manager serve both — but is only worth it when a second live venue is actually needed.
2. **Backtest/live parity exists at signal level only.** Signal selection is shared; sizing, fills, and P&L semantics differ per engine. The MT5 path is the closest (same ATR stops, same engine), and `PRODUCTION_READINESS.md` says this honestly. Closing this fully means driving the live path through `ContractBacktest`-equivalent semantics.
3. **Environment-as-truth.** Behavior depends on `.env` (`ENVIRONMENT=development` auto-admin; SQLite vs Postgres changes which subsystems even run — the bot *cannot* run on SQLite and the API *can't start* on non-Windows today). Tests inherit the developer's `.env` (E1).
4. **The optimizer is a façade** (§6 C10, M3, B8): worst kind of dead weight because it looks like a feature.
5. **Stale documentation layers:** PHASE1–6 read as capability claims; `PRODUCTION_READINESS.md` corrects them but is easy to miss. Source docstrings are worse (`bot.py` says MySQL; `models.py` claims TimescaleDB hypertables and synthetic-candle fallbacks that don't exist).
6. **Research/production coupling smells:** the ORB API loads a study script from `backend/tests/` by path; instrument routes import `_run` from sibling route modules.
7. **Reconciliation cadence:** full portfolio + equity reconciliation every 2 s is a rate-limit incident waiting to happen on Deriv.

---

## 11. Features to abandon or redesign

| Item | Recommendation |
|---|---|
| Optimization scheduler/similarity/feedback package | **Abandon as-is.** Delete or quarantine behind an "experimental" flag. Rebuild only as a thin batch runner over the existing lab, *after* forward evidence exists. Keep `fingerprint.py` (harmless dedup) |
| `RandomBaselineEngine` | Delete or implement for real; a fake baseline is worse than none |
| `tree_model.py` / `ml_model.py` as "models" | Demote: rename tree model to "rule filter", persist/logreg-fit caching or remove the model selector options that raise (`linear_regression`, `time_series_nn`) |
| Vercel deployment path | Drop until P2 is fixed and a dashboard-only scope is chosen; worker belongs on a VPS/home box |
| Supabase client + `/api/test` | Vestigial; keep only if Supabase Postgres becomes the deployment DB (which the Deriv worker needs anyway) |
| Trailing-stop code path | Delete from `order_manager.py` (or wire properly with a broker-side modify call — Deriv can't, so deletion is the honest fix) |
| Frontend Logs page | Wire to a real log endpoint or remove |
| VWAP deviation options, `exit_method` options, `entry_confirmation` variants | Remove until implemented (C2/C3/C4) — silent no-ops corrupt research conclusions |
| Root `requirements.txt`, `Makefile:db-shell` (MySQL) | Delete |

---

## 12. Recommended architecture

**Keep the current architecture. No rewrite is justified.** The bones are good: shared signal engine, durable journals, fail-closed gates, append-only research registry, deterministic run artifacts. What it needs is pruning and ~15 small fixes, not replacement.

Target shape (smallest reliable system):

```
Data:    CSV/parquet import (works) + documented Deriv public endpoint (fix C7)
         + MT5 local history (works)  →  candles table (SQLite/Postgres)
Research: Experiment Lab (keep as-is)  →  frozen SHA-pinned candidate configs
Gate:    quant/validation.py holdout pipeline (keep; fix M1 verdict bias)
Forward: scanner.sqlite3 ← XAUUSD v3 forward worker (the ~1 missing piece)
Demo:    MT5 demo runner (works) — adopt candidates through existing gates
Live:    Deriv worker or MT5 live (later) behind LIVE_TRADING_ENABLED + 300–500
         forward outcomes, as the project's own docs already demand
Ops:     VPS + Postgres + Docker compose (fix P1, P2, P3 first)
```

Introduce a shared `BrokerClient` protocol **only when** a second live venue is real. Do not introduce an event-driven framework — the current poll/candle-completion model is adequate and easier to reason about.

---

## 13. Prioritized recovery roadmap

**Wave 1 — Unblock and clean (1–2 days, no new deps):**
1. P2 (lazy MetaTrader5 import) — Linux/containers start again.
2. P3 (`aiosqlite` in requirements) — clean installs work.
3. P1 (production alembic pin) — prod path viable.
4. E1 (hermetic tests: force `ENVIRONMENT=testing` in `conftest.py`) — 13 spurious failures disappear; suite becomes a regression net again.
5. C6 (symbol='PARQUET' repair + detector fix) — 1.86 M candles become usable.
6. C9 (bot trades invisible), C12 (Infinity JSON), C8 (`/api/analysis/parse`).

**Wave 2 — Research integrity (2–4 days):**
7. C1–C5: fix the mean-reversion family; add unknown-operand-key rejection to `conditions.py` so silent-False predicates become loud errors.
8. M1: de-bias `compute_verdict` (predeclared headline variant).
9. C13 (csv_datasets migration), C14 (level-limit gold tests green).
10. Delete the façades listed in §11.

**Wave 3 — Forward evidence (1 week to build, then weeks of running):**
11. Write the missing scanner worker that consumes `gold_liquidity_forward.py` candidates A–F (the file and the scanner schema both exist; `Scanner.start()` already anticipates it).
12. Fix C7 (Deriv history endpoint) or keep CSV/MT5 as the data source.
13. Reduce Deriv reconciliation cadence (2 s → 30 s / event-driven).
14. Run the scanner continuously on XAUUSD M1; wire `AlertManager` into trade/CB events (small, already-built).

**Wave 4 — Demo execution (after forward evidence):**
15. Shakedown the MT5 demo runner end-to-end on a real demo terminal (it has never run).
16. Follow the project's own `QUANT_CONTINUATION.md` gate: 300–500 closed forward outcomes before promotion.

**Wave 5 — Live (procedurally gated):**
17. Only after demo parity: enable live on the smallest size, one symbol, with the existing kill switch, breaker, and reconciliation already in place.

---

## 14. Minimum viable working trading system

The smallest system that satisfies "research → backtest → demo → live" with what already exists:

- **Data:** CSV/parquet import (works today).
- **Research:** one lab family, fixed per Wave 2 (mean-reversion is the natural choice once C1–C5 land).
- **Validation:** `validate_strategy()` holdout pipeline (works).
- **Forward test:** scanner + XAUUSD v3 worker (one new file of glue).
- **Execution:** MT5 demo runner on Windows (works, never run) or Deriv worker on Postgres (works, never run).
- **Control:** existing API + kill switch + breaker + Prometheus.
- **Excluded from MVP:** optimizer, AI generation, multi-strategy portfolio, Vercel, tick backtesting, Telegram (optional).

Everything in that MVP exists today except the scanner worker (§13 item 11) and the ~15 fixes.

---

## 15. Path from backtesting → demo → live

The path is already designed **in the project's own documents and code gates** — the audit confirms it is sound and merely untraveled:

1. **Backtest** via lab family with costs, splits, and Bonferroni → frozen candidate config (SHA-pinned, as `gold_liquidity_forward.py` already does).
2. **Holdout** via `validate_strategy()`; treat the holdout as spent after one inspection.
3. **Forward paper** via scanner paper evidence until the evidence gate (300–500 outcomes, `QUANT_CONTINUATION.md` item 8) is met.
4. **Demo adoption** through `instrument_catalog` + `mt5_demo` preflight (candidate fingerprint must match, session gates, daily equity latch).
5. **Live** only after demo parity review: flip `LIVE_TRADING_ENABLED`, keep breaker + kill switch + reconciliation; one symbol; minimal size; Prometheus alerts armed.

The two things currently missing from this pipeline are behavioral, not architectural: nobody has run step 3 for even one day, and the demo runner has never been started against a real terminal.

---

## 16. Estimated implementation complexity

| Task | Effort | Risk |
|---|---|---|
| P1/P2/P3 fixes | Hours each | Trivial |
| Test hermeticity (E1) | Half day | Low |
| PARQUET symbol repair (C6) | Hours + one SQL | Low |
| Mean-reversion family fixes (C1–C5) + operand validation | 1–2 days | Medium (changes research results) |
| Verdict de-biasing (M1) | 1 day | Medium — re-interpret past verdicts |
| Scanner forward worker (§13.11) | 2–3 days | Medium — first long-running live process |
| Deriv endpoint fix + live verification (C7) | 1 day + live test | Low |
| Alert wiring, equity snapshots | 1 day | Low |
| `BrokerClient` protocol unification | 1–2 weeks | Deferred — not needed yet |
| Batch optimizer runner (if ever) | 1 week | Deferred |
| LLM candidate generation over the conditions DSL | 1–2 weeks incl. validation harness | Deferred; DSL makes it safe |
| VPS deployment (Postgres + compose + P-fixes) | 2–3 days | Low |

---

## 17. Dependencies and risks of the proposed solutions

- **No new third-party dependencies are required for Waves 1–3.** Everything is fixable in-repo. Optional: a licensed economic-calendar API (news), `pyarrow` pinning for parquet (already present in the venv, absent from requirements — add it when P3 is touched).
- **Risk: fixing the mean-reversion family changes its published numbers.** The zero-trade results were artifacts; post-fix results will differ. Re-run and re-freeze artifacts.
- **Risk: de-biasing M1 may demote previously "promising" verdicts.** That is the point; document it.
- **Risk: the scanner worker is the first 24/7 process.** Put it under the existing heartbeat/worker-health pattern; fail-closed on gaps as `tick_consumer.py` does.
- **Risk: Deriv rate limits** under reconciliation load; mitigate by cadence reduction before any live run with open positions.
- **Risk: Windows-only MT5 path** concentrates demo execution on one machine; acceptable until VPS (Linux → Deriv worker + Postgres becomes the deployment line).
- **Data risk:** the 5-year corpus is one source (Dukascopy, uncommitted downloader variant). Commit the operative downloader and its provenance logs.

---

## 18. Questions that cannot be answered without further testing or external verification

1. Does the documented Deriv WS endpoint (`wss://ws.derivws.com/websockets/v3?app_id=…`) serve the needed history depth for EURUSD/XAUUSD M1 — and does the current `historical_fetcher.py` request shape work against it at all? *(One live read-only test.)*
2. What are the actual Deriv API rate limits for `portfolio`/`proposal_open_contract` under a 2 s reconciliation cadence with open positions? *(Live demo test.)*
3. Does the MT5 demo runner complete a full session on the real terminal — `initialize`, quoting, `order_send` retcodes on the operator's specific broker — given it has never run? *(Demo terminal test.)*
4. What is real XAUUSD spread/slippage distribution vs the `ContractBacktest` stress scenarios? *(Answered only by running the forward scanner.)*
5. Will the fixed mean-reversion family produce statistically meaningful candidates at all? *(Post-fix lab run.)*
6. Do the operator's Supabase Postgres credentials still work (the commented-out `.env` URL), since the Deriv worker requires Postgres for VPS deployment? *(Connection test.)*
7. Is there a viable licensed replacement for the ForexFactory RSS feed within budget? *(External.)*
8. Can `api/index.py` on Vercel even import the app after P2 is fixed (serverless Python 3.11 vs the 3.12 venv behavior differences)? *(Deployment test, low priority.)*

---

### Final assessment

The system is **substantially more real than its own oldest documents claim, and substantially less finished than its newest files imply.** The research platform works and is methodologically careful; the execution platforms are built, safe, and completely unexercised; the optimizer and any notion of AI strategy generation are not real. There is no architectural dead end here — there is a short, concrete list of fixes and one missing worker between the current state and a functioning research→forward→demo pipeline. The shortest reliable path is the roadmap in §13, and its first wave can be done in days.
