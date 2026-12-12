"""Forward paper-testing worker for the frozen XAUUSD Liquidity Breakout v3
candidates (the Gold Breakout strategy of record for forward testing).

Signal-only: no orders are ever placed. Each cycle:
  1. connect/reconnect to the local MT5 terminal (Deriv demo feed),
  2. refresh the persistent XAUUSD M1 cache with newly closed bars,
  3. run app.quant.gold_liquidity_forward.detect() for the selected frozen
     candidates on completed bars only,
  4. persist new signals (deduped by content-hash signal_id),
  5. track hypothetical trades (entry → stop/target/expiry) on closed bars,
  6. raise a native Windows toast notification for each new eligible signal,
  7. write a status file (feed state, latest candle, errors, EAT display).

The MetaTrader5 package is imported lazily so this module imports cleanly
(and is testable) on machines without the MT5 Python package.
"""
from __future__ import annotations

import json
import sqlite3
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.quant import gold_market_data as GOLD_DATA
from app.quant import gold_liquidity_forward as FORWARD

BACKEND = Path(__file__).resolve().parents[2]  # .../backend
LEDGER_PATH = BACKEND / "data" / "gold_forward.sqlite3"
STATUS_PATH = BACKEND / "data" / "gold_forward_status.json"
NOTIFY_SCRIPT = BACKEND / "scripts" / "notify_windows.ps1"
PLATFORM_URL = "http://localhost:3000/experiments"

EAT = timezone(timedelta(hours=3))  # Kenya time: UTC+3, no DST

STRATEGY_LABEL = "XAUUSD Liquidity Breakout v3 (Gold Breakout, forward candidate set)"

# Observed from the live Deriv MT5 XAUUSD feed (2026-11..2026-12):
# daily maintenance break ~21:58 -> ~23:05 UTC, weekly closure
# Fri ~21:44 UTC -> Sun ~23:10 UTC.  All times UTC; EAT = UTC+3.
DAILY_BREAK_UTC = (21, 58, 23, 5)   # (open_hour, open_min, close_hour, close_min)
WEEKEND_CLOSE_UTC = (4, 21, 44)     # Fri 21:44 UTC
WEEKEND_OPEN_UTC = (6, 23, 10)      # Sun 23:10 UTC (Mon 02:10 EAT)


def is_market_open(now: datetime) -> bool:
    """Approximate gold session state for the configured Deriv MT5 feed."""
    weekday = now.weekday()  # Mon=0 … Sun=6
    minutes = now.hour * 60 + now.minute
    brk = (DAILY_BREAK_UTC[0] * 60 + DAILY_BREAK_UTC[1],
           DAILY_BREAK_UTC[2] * 60 + DAILY_BREAK_UTC[3])
    if brk[0] <= minutes < brk[1]:
        return False  # daily maintenance break
    if weekday in (0, 1, 2, 3):        # Mon–Thu open (outside break)
        return True
    if weekday == 4:                   # Fri: until 21:44 UTC
        return minutes < WEEKEND_CLOSE_UTC[1] * 60 + WEEKEND_CLOSE_UTC[2]
    if weekday == 6:                   # Sun: from 23:10 UTC
        return minutes >= WEEKEND_OPEN_UTC[1] * 60 + WEEKEND_OPEN_UTC[2]
    return False                       # Sat: closed


def eat(ts: datetime | float | int | str) -> str:
    if isinstance(ts, str):
        return ts  # already an ISO string (e.g. signal_time_utc from detect)
    if isinstance(ts, (int, float)):
        ts = datetime.fromtimestamp(ts, timezone.utc)
    return ts.astimezone(EAT).isoformat()


def init_ledger(path: Path = LEDGER_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30)
    con.execute("""create table if not exists signals (
        signal_id text primary key,
        candidate text not null,
        mode text,
        direction text,
        entry_type text,
        entry_price real,
        stop_price real,
        target_price real,
        signal_time_utc text,
        signal_time_eat text,
        level_type text,
        event_kind text,
        detected_at_utc text,
        forward_config_version text,
        payload text)""")
    con.execute("""create table if not exists notifications (
        id integer primary key autoincrement,
        signal_id text not null,
        sent_at_utc text not null,
        title text,
        message text,
        delivery text,
        foreign key (signal_id) references signals(signal_id))""")
    con.execute("""create table if not exists paper_trades (
        signal_id text primary key,
        candidate text,
        direction text,
        entry_price real,
        stop_price real,
        target_price real,
        opened_at_utc text,
        status text not null,              -- open | closed
        close_reason text,                 -- stop | target | expiry
        close_price real,
        closed_at_utc text,
        result_r real,
        ambiguous_bar integer)""")
    con.execute("""create table if not exists meta (
        key text primary key, value text)""")
    con.commit()
    return con


class GoldForwardWorker:
    def __init__(self, candidates: list[str], *,
                 ledger_path: Path = LEDGER_PATH,
                 status_path: Path = STATUS_PATH,
                 poll_seconds: int = 20,
                 notify: bool = True,
                 bars: int = 40_000):
        for candidate in candidates:
            FORWARD.candidate_config(candidate)  # fail closed on unknown keys
        self.candidates = list(candidates)
        self.ledger_path = ledger_path
        self.status_path = status_path
        self.poll_seconds = poll_seconds
        self.notify_enabled = notify
        self.bars = bars
        self.con = init_ledger(ledger_path)
        self.started_at = datetime.now(timezone.utc)
        self.consecutive_errors = 0
        self.last_error: str | None = None
        self.mt5_connected = False
        self.last_candle: datetime | None = None
        self.bars_loaded = 0
        self._mt5 = None

    # ── MT5 feed ──────────────────────────────────────────────────────────
    def _connect(self) -> bool:
        import MetaTrader5 as mt5
        if self.mt5_connected:
            return True
        self._mt5 = mt5
        if not mt5.initialize():
            self.last_error = f"MT5 initialize failed: {mt5.last_error()}"
            self.mt5_connected = False
            return False
        terminal = mt5.terminal_info()
        self.mt5_connected = bool(terminal and terminal.connected)
        if not self.mt5_connected:
            self.last_error = "MT5 terminal is not connected to the broker"
        return self.mt5_connected

    def _fetch_rates(self):
        mt5 = self._mt5
        rates = mt5.copy_rates_from_pos("XAUUSD", mt5.TIMEFRAME_M1, 1, self.bars)
        if rates is None or not len(rates):
            raise RuntimeError(f"XAUUSD M1 fetch failed: {mt5.last_error()}")
        info = mt5.symbol_info("XAUUSD")
        if info is None:
            raise RuntimeError("XAUUSD symbol_info unavailable (market closed or symbol hidden)")
        return rates, float(info.point)

    # ── paper trades ──────────────────────────────────────────────────────
    def _open_paper_trade(self, record: dict) -> None:
        self.con.execute(
            "insert or ignore into paper_trades (signal_id, candidate, direction, entry_price,"
            " stop_price, target_price, opened_at_utc, status) values (?,?,?,?,?,?,?, 'open')",
            (record["signal_id"], record["candidate"], record.get("direction"),
             record.get("entry_price"), record.get("stop_price"),
             record.get("target_price"),
             datetime.now(timezone.utc).isoformat()))
        self.con.commit()

    def _update_paper_trades(self, rates) -> None:
        """Resolve open hypothetical trades against closed M1 bars.

        Stop-first conservative when a single bar touches both barriers."""
        import numpy as np
        open_rows = self.con.execute(
            "select signal_id, direction, entry_price, stop_price, target_price,"
            " opened_at_utc from paper_trades where status = 'open'").fetchall()
        if not open_rows:
            return
        times = rates["time"].astype("int64")
        for signal_id, direction, entry, stop, target, opened in open_rows:
            opened_ts = int(datetime.fromisoformat(opened).timestamp())
            mask = times > opened_ts
            if not mask.any():
                continue
            bars = rates[mask]
            long = direction == "long"
            hit_stop = (bars["low"] <= stop) if long else (bars["high"] >= stop)
            hit_target = (bars["high"] >= target) if long else (bars["low"] <= target)
            close_reason = close_px = closed_at = None
            ambiguous = 0
            first_stop = int(np.flatnonzero(hit_stop)[0]) if hit_stop.any() else None
            first_target = int(np.flatnonzero(hit_target)[0]) if hit_target.any() else None
            if first_stop is not None and (first_target is None or first_stop <= first_target):
                idx = first_stop
                if first_target is not None and first_stop == first_target:
                    ambiguous = 1
                close_reason, close_px = "stop", float(stop)
            elif first_target is not None:
                idx = first_target
                close_reason, close_px = "target", float(target)
            else:
                # expiry: 96 M15 bars = 24h after entry
                deadline = opened_ts + 96 * 15 * 60
                within = bars[bars["time"] <= deadline]
                if not len(within) or int(within[-1]["time"]) < deadline:
                    continue
                idx = len(within) - 1
                close_reason, close_px = "expiry", float(within[-1]["close"])
            closed_at = datetime.fromtimestamp(int(bars[idx]["time"]), timezone.utc).isoformat()
            risk = abs(entry - stop)
            result_r = ((close_px - entry) / risk) if (long and risk) else \
                       ((entry - close_px) / risk) if risk else 0.0
            self.con.execute(
                "update paper_trades set status='closed', close_reason=?, close_price=?,"
                " closed_at_utc=?, result_r=?, ambiguous_bar=? where signal_id=?",
                (close_reason, close_px, closed_at, round(result_r, 4), ambiguous, signal_id))
        self.con.commit()

    # ── notifications ─────────────────────────────────────────────────────
    def _notify(self, record: dict) -> str:
        side = (record.get("direction") or "?").upper()
        entry = record.get("entry_price")
        stop = record.get("stop_price")
        target = record.get("target_price")
        sig_time = record.get("signal_time_utc") or record.get("entry_time") or ""
        title = f"XAUUSD {side} — Gold Breakout ({record['candidate']})"
        message = (f"Entry {entry}  SL {stop}  TP {target}\n"
                   f"{record.get('event_kind', '')} · {record.get('entry_type', '')} · M15 signal\n"
                   f"{eat(sig_time) if sig_time else ''} EAT")
        delivery = "skipped"
        if self.notify_enabled and NOTIFY_SCRIPT.exists():
            import subprocess
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(NOTIFY_SCRIPT),
                 "-Title", title, "-Message", message,
                 "-LaunchUrl", PLATFORM_URL],
                capture_output=True, text=True, timeout=30)
            delivery = "toast" if proc.returncode == 0 else f"fallback(rc={proc.returncode})"
        self.con.execute(
            "insert into notifications (signal_id, sent_at_utc, title, message, delivery)"
            " values (?,?,?,?,?)",
            (record["signal_id"], datetime.now(timezone.utc).isoformat(),
             title, message, delivery))
        self.con.commit()
        return delivery

    # ── signal persistence ────────────────────────────────────────────────
    def _persist_signal(self, record: dict, now: float | None = None) -> bool:
        """Insert one detect() record if eligible; returns True when new.

        Only deliverable + entry_status=='eligible' records are persisted —
        anything else (waiting/invalid) never reaches the ledger, so stale or
        non-actionable signals cannot contaminate the forward history."""
        now = now if now is not None else time.time()
        if not record.get("deliverable"):
            return False
        if record.get("entry_status") != "eligible":
            return False
        cur = self.con.execute(
            "insert or ignore into signals (signal_id, candidate, mode, direction,"
            " entry_type, entry_price, stop_price, target_price, signal_time_utc,"
            " signal_time_eat, level_type, event_kind, detected_at_utc,"
            " forward_config_version, payload) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (record["signal_id"], record["candidate"], record.get("mode"),
             record.get("direction"), record.get("entry_type"),
             record.get("entry_price"), record.get("stop_price"),
             record.get("target_price"), record.get("signal_time_utc"),
             eat(record.get("signal_time_utc") or now),
             record.get("primary_level_type"), record.get("event_kind"),
             datetime.now(timezone.utc).isoformat(),
             record.get("forward_config_version"),
             json.dumps({k: str(v) for k, v in record.items()}, default=str)))
        if not cur.rowcount:
            return False
        self.con.commit()
        self._open_paper_trade(record)
        self._notify(record)
        return True

    # ── main cycle ────────────────────────────────────────────────────────
    def run_once(self, now: float | None = None) -> int:
        """One worker cycle. Returns the number of new signals persisted."""
        now = now if now is not None else time.time()
        new_signals = 0
        try:
            if not self._connect():
                raise RuntimeError(self.last_error)
            rates, point = self._fetch_rates()
            self.bars_loaded = int(len(rates))
            self.last_candle = datetime.fromtimestamp(
                int(rates[-1]["time"]), timezone.utc)

            # refresh the persistent cache (dedupes by timestamp internally)
            try:
                GOLD_DATA.store_rates(rates, point=point)
            except Exception as exc:  # cache refresh must not stop signal detection
                self.last_error = f"cache refresh: {exc}"

            import pandas as pd
            frame = pd.DataFrame(rates)
            frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
            # MT5 exposes tick_volume for XAUUSD; the detect() contract wants `volume`
            if "volume" not in frame.columns:
                frame["volume"] = frame["tick_volume"] if "tick_volume" in frame.columns else 0

            for candidate in self.candidates:
                records = FORWARD.detect(frame, candidate, now=now)
                for record in records:
                    if self._persist_signal(record, now=now):
                        new_signals += 1
            self._update_paper_trades(rates)
            self.consecutive_errors = 0
            self.last_error = None
        except Exception as exc:
            self.consecutive_errors += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            if self.consecutive_errors >= 3:
                # hard reconnect on repeated failures
                try:
                    if self._mt5 is not None:
                        self._mt5.shutdown()
                except Exception:
                    pass
                self.mt5_connected = False
                self._mt5 = None
        finally:
            self._write_status(now)
        return new_signals

    def _write_status(self, now: float) -> None:
        counts = {
            "signals": self.con.execute("select count(*) from signals").fetchone()[0],
            "notifications": self.con.execute("select count(*) from notifications").fetchone()[0],
            "open_trades": self.con.execute(
                "select count(*) from paper_trades where status='open'").fetchone()[0],
            "closed_trades": self.con.execute(
                "select count(*) from paper_trades where status='closed'").fetchone()[0],
        }
        last_candle_utc = self.last_candle.isoformat() if self.last_candle else None
        status = {
            "worker": "gold_forward",
            "strategy": STRATEGY_LABEL,
            "candidates": self.candidates,
            "pid": None,
            "started_at_utc": self.started_at.isoformat(),
            "started_at_eat": eat(self.started_at),
            "last_cycle_at_utc": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "last_cycle_at_eat": eat(now),
            "mt5_connected": self.mt5_connected,
            "feed_ok": self.mt5_connected and self.consecutive_errors == 0,
            "last_candle_utc": last_candle_utc,
            "last_candle_eat": eat(self.last_candle) if self.last_candle else None,
            "bars_loaded": self.bars_loaded,
            "market_open_now": is_market_open(datetime.fromtimestamp(now, timezone.utc)),
            "consecutive_errors": self.consecutive_errors,
            "last_error": self.last_error,
            "counts": counts,
            "ledger_path": str(self.ledger_path),
            "notify_enabled": self.notify_enabled,
        }
        self.status_path.write_text(json.dumps(status, indent=1), encoding="utf-8")

    def run_forever(self) -> None:
        while True:
            self.run_once()
            time.sleep(self.poll_seconds)
