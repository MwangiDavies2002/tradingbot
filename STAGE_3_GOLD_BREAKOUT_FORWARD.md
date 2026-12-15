# STAGE 3 — Gold Breakout: Backtests, Forward Paper Worker & Windows Notifications

Date: 2026-12-12 (all times EAT = UTC+3 unless marked UTC)
Scope: repeat Gold Breakout backtests, fix Experiments Lab visibility, forward
paper-testing worker, Windows notifications, Monday readiness. No real orders,
no strategy changes, no fabricated results.

## 1. Historical backtests (real, stored data)

### A. Executable trading study — v3 forward candidates (backtest of record)
Run `lab_XAUUSD_liquidity_trading_v3_20261212_165431_85d32a` (visible in `/experiments`).
400,000 closed XAUUSD M1 bars from the MT5 local cache; M/W/D levels; tp grid
500/1000/1500; stop 500 pips; max hold 24h; fixed-risk R model; purge-protected
70/30 chronological split (368 dev / 170 OOS events); 12 purge events.

Full-sample results per candidate (tp1000, no recovery, no pyramiding):

| Cand | Mode | Trades | Win rate | PF | Net | MaxDD | Dev expR | OOS expR |
|------|------|--------|----------|------|------|-------|----------|----------|
| A | trend_pullback | 351 | 47% (50% OOS) | 1.361 | +50.7R | 9.0R | +0.129 | **+0.108** |
| F | switch_5 | 481 | 52% (47% OOS) | 1.312 | +59.6R | 12.1R | +0.134 | +0.079 |
| C | trend_breakout | — | 47% (48% OOS) | — | — | 17.8R | +0.118 | +0.057 |
| D | always_continuation | — | 47% (46% OOS) | — | — | 23.5R | +0.118 | +0.034 |
| B | switch_3 | — | 52% (45% OOS) | — | — | 14.2R | +0.132 | +0.023 |
| E | always_reversal | 483 | 45% | 0.906 | −20.6R | 40.3R | −0.065 | +0.031 |

Honest reading:
- **Candidate A (trend_pullback, tp1000) is the only variant whose OOS
  expectancy (+0.108R @ 50% win rate, 170 OOS events) holds close to its dev
  figure.** It is selected as the primary forward candidate.
- F (switch_5, tp1000) is the secondary; its OOS degrades but stays positive.
- E (always_reversal) is negative full-sample — it is kept in the worker only
  as a live comparison, not a recommendation.
- These are R-multiple results with recorded costs on 1 minute data; they are
  modest, not a profitability promise. ~0.9 events/day ⇒ expect roughly one
  signal per day across the candidate set.

### B. Gold Breakout event study (descriptive hit rates, no execution model)
Run `lab_XAUUSD_breakout_reversal_5y_variations_20261213_031358_f986d6`
(visible and downloadable in `/experiments`). 5-year restored Dukascopy store
(1.77M M1 candles, 2021-11-23 → 2026-11-22); 11,394–11,407 qualifying
breakouts per variation. Conservative 1000-pip-reversal-within-24h hit rates:

| Variation | Qualifying breakouts | Hits | Hit rate |
|---|---|---|---|
| default (≤500-pip overshoot, 1000-pip reversal, 24h) | 11,394 | 405 | 3.55% |
| cap300 | 11,371 | 285 | 2.51% |
| rev1500 | 11,394 | 110 | 0.97% |
| rev500 | 11,394 | 1,762 | 15.47% |
| horizon12 | 11,394 | 160 | 1.40% |

These are hit-rate measurements only — no costs, fills, or P/L — so they
complement, not replace, the v3 trading-study results above. The two
persistence crashes that hit earlier attempts (missing `config` in the run
dict, missing comparison-table columns for the report writer) were fixed in
`backend/scripts/gold_breakout_5y_variations.py` and validated with a stub
before the final successful run.

## 2. Experiments Lab results visibility
- The earlier "completed runs invisible" issue was environmental: the backend
  API at `GET /api/research-lab/runs` serves all 27 run directories under
  `backend/data/bench/lab/runs/` and the frontend proxy now works (dev server
  running on :3000 → :8000). `/experiments` lists the new v3 run and older runs.
- No UI changes were needed or made.

## 3. Forward paper-testing worker (signal-only, no orders)
New files:
- `backend/app/quant/gold_forward_worker.py` — `GoldForwardWorker`: lazy MT5
  connect/reconnect (hard reconnect after 3 consecutive errors), refreshes the
  persistent M1 cache, runs `gold_liquidity_forward.detect()` for frozen
  candidates A–F on closed bars only, persists signals/paper trades/
  notifications to `backend/data/gold_forward.sqlite3`, writes live status to
  `backend/data/gold_forward_status.json`.
- `backend/scripts/run_gold_forward_worker.py` — CLI (`--once`, `--no-notify`,
  `--candidates`, `--poll`, `--bars`).
- `backend/scripts/gold_worker.ps1` — start / stop / check / test-toast helper.
- `backend/scripts/notify_windows.ps1` (earlier in stage) — native toast with
  alarm sound, click opens `http://localhost:3000/experiments`.

Ledger tables: `signals` (dedup by content-hash `signal_id`),
`notifications` (history incl. delivery mode), `paper_trades` (entry → stop /
target / 24h expiry, **stop-first conservative** when one bar touches both,
`ambiguous_bar` flag), `meta`. Only `deliverable` + `entry_status ==
"eligible"` records are persisted; waiting/filtered events never enter the
ledger, so forward history cannot be contaminated by non-actionable signals.

Verified live cycle (weekend, market closed): MT5 connect OK, 40,000 closed
bars fetched, detect ran for all 6 candidates, `feed_ok: true`,
`market_open_now: false`, 0 signals (correct — nothing eligible closed yet).

End-to-end demo (temp ledger): synthetic eligible signal → persisted → paper
trade opened → **real toast delivered** (`delivery='toast'`) → duplicate
rejected. Temp ledger deleted afterwards; the production ledger contains only
real detect() output (currently 0 signals).

### Fix in `gold_liquidity_forward.py` (blocking bug, minimal change)
`closed_m1_frame()` required strictly 1-minute contiguity, which is
mathematically impossible on the real feed: any ≥10,000-bar window spans the
weekend, and the observed Deriv MT5 XAUUSD feed also has a daily maintenance
break (21:58→23:05 UTC) plus two holiday half-days in the current window.
The gap policy now tolerates only gaps that **flow into a scheduled reopen**
(daily ~23:05 UTC reopen ≤8h, or Sun ~23:10 UTC weekend reopen from
Thu/Fri/Sat ≤64h). Mid-session gaps and missing trading days still fail
closed ("forward signals are stopped").

## 4. Windows notifications
- WinRT toast with looping alarm sound, XML-escaped fields, click opens the
  experiments page. Fired and confirmed delivered during the e2e demo and a
  manual test. NOTE: I cannot see your screen — confirm the two test toasts
  appeared. Fallback chain (balloon tip → console beeps) is in the script.
- Notification history persisted in the `notifications` ledger table.

## 5. Auto-start & recovery
- Scheduled task **`GoldForwardWorker`** registered (state: Ready): starts at
  logon, restarts on failure (retry every 1 min), no time limit. It was NOT
  possible to register it with highest privileges from this shell; it runs at
  normal user level, which is sufficient.
- Worker itself: hard MT5 reconnect after 3 consecutive failed cycles; status
  file always written (even on failure) so state is visible after crashes.

### Start / stop / check (PowerShell)
```powershell
cd C:\Users\win\Desktop\mean-reversion-bot_2\mean-reversion-bot\backend
.\scripts\gold_worker.ps1 check        # liveness, feed, last candle, counts
.\scripts\gold_worker.ps1 start        # start if not running
.\scripts\gold_worker.ps1 stop         # stop
.\scripts\gold_worker.ps1 test-toast   # fire a test notification
```
Manual start: `..\.venv-mt5\Scripts\python.exe scripts\run_gold_forward_worker.py`
from `backend\`. Ledger: `backend\data\gold_forward.sqlite3`;
status: `backend\data\gold_forward_status.json`.

## 6. Monday readiness (Kenya time)
- Feed schedule **measured from the actual Deriv MT5 feed**, not assumed:
  daily maintenance break 21:58→23:05 UTC; weekly closure Fri ~21:44 UTC →
  **Sun 23:10 UTC = Monday 02:10 EAT**. (The Dukascopy restored store closes
  slightly differently; the worker follows the live feed.)
- `is_market_open()` and the status file use this measured schedule.
- Readiness check: `.\scripts\gold_worker.ps1 check` → `feed_ok: true` and
  `market_open_now: true` shortly after 02:10 EAT Monday.
- Market opening does not guarantee a signal: eligible events occur on average
  ~0.9/day across candidates A–F; a quiet Monday may produce none.
- MT5 terminal must be running and logged in before Monday 02:10 EAT (the
  worker reconnects, but the terminal itself must be up). Credentials/broker
  config are already in place in the running terminal — no new secrets needed.

## 7. Tests
- New: `backend/tests/unit/test_gold_forward_worker.py` — 10 focused tests
  (session boundaries on the measured schedule, EAT conversion, ledger dedup,
  non-eligible rejection, unknown-candidate fail-closed, stop-first
  conservative resolution, target hit, 24h expiry, still-open before deadline,
  status file).
- Full suite: **825 passed, 3 failed, 3 skipped** (573s under CPU contention).
  Baseline was 815/3/3: +10 = new worker tests. The 3 failures are the
  pre-existing Stage 1 items (2× `test_level_limit_gold` C14,
  1× `test_migrations` C13). No strategy logic was modified.

## 8. What is verified vs unverified
Verified here: worker cycle on live MT5 feed (feed_ok), ledger dedup, paper
trade resolution, toast dispatch (exit 0 + delivery recorded), Task Scheduler
task Ready, full suite green except pre-existing failures.
Unverified / needs you:
- Whether the two test toasts actually appeared on screen (I cannot see it).
- Whether the toast's click action opens the browser correctly.
- Whether notifications appear with VS Code closed (design says yes — toast
  comes from PowerShell, not the editor — but that needs your confirmation).
- The first real signal path at Monday's open.
- The 5y event-study variations are complete and persisted (section 1B).

## 9. Known limitations
- Results are R-based with recorded costs; suggested lot size is intentionally
  `None` (no orders). Paper trade P/L is tracked in R only.
- `is_market_open()` is advisory (display + status); signal logic does not
  depend on it.
- The scheduled task starts the worker at logon; if the machine reboots and
  nobody logs in, the worker will not start until logon.
