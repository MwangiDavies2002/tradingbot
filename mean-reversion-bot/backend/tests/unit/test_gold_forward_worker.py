"""Focused regression tests for the Gold Breakout forward paper worker."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.quant import gold_liquidity_forward as FORWARD
from app.quant import gold_forward_worker as W


# ── session boundaries (EAT = UTC+3) ─────────────────────────────────────────
def test_market_open_boundaries():
    utc = timezone.utc
    # Sunday 23:10 UTC (Mon 02:10 EAT) — weekly reopen (observed Deriv schedule)
    assert W.is_market_open(datetime(2026, 12, 13, 23, 9, tzinfo=utc)) is False
    assert W.is_market_open(datetime(2026, 12, 13, 23, 10, tzinfo=utc)) is True
    # Monday any time open
    assert W.is_market_open(datetime(2026, 12, 14, 3, 0, tzinfo=utc)) is True
    # daily maintenance break 21:58 -> 23:05 UTC
    assert W.is_market_open(datetime(2026, 12, 14, 22, 30, tzinfo=utc)) is False
    assert W.is_market_open(datetime(2026, 12, 14, 23, 6, tzinfo=utc)) is True
    # Friday 21:43 open, 21:45 closed
    assert W.is_market_open(datetime(2026, 12, 18, 21, 43, tzinfo=utc)) is True
    assert W.is_market_open(datetime(2026, 12, 18, 21, 45, tzinfo=utc)) is False
    # Saturday closed all day
    assert W.is_market_open(datetime(2026, 12, 19, 12, 0, tzinfo=utc)) is False


def test_eat_conversion():
    dt = datetime(2026, 12, 14, 0, 30, tzinfo=timezone.utc)
    assert W.eat(dt).startswith("2026-12-14T03:30:00+03:00")


# ── ledger dedup ─────────────────────────────────────────────────────────────
def _mk_worker(tmp_path: Path) -> W.GoldForwardWorker:
    return W.GoldForwardWorker(
        ["C"], ledger_path=tmp_path / "ledger.sqlite3",
        status_path=tmp_path / "status.json", notify=False, bars=40_000)


def test_ledger_dedup(tmp_path):
    w = _mk_worker(tmp_path)
    rec = {
        "signal_id": "sig-1", "candidate": "C", "mode": "reversal",
        "direction": "long", "entry_type": "limit", "entry_price": 2100.0,
        "stop_price": 2095.0, "target_price": 2110.0,
        "signal_time_utc": "2026-12-14T06:00:00+00:00",
        "primary_level_type": "asia", "event_kind": "sweep_reversal",
        "deliverable": True, "entry_status": "eligible",
        "forward_config_version": FORWARD.FORWARD_CONFIG_VERSION,
    }
    # pretend detect returned this record by invoking the persistence path
    w._persist_signal(rec, now=time.time())
    assert w._persist_signal(rec, now=time.time()) is False  # duplicate ignored
    rows = w.con.execute("select count(*) from signals").fetchone()[0]
    assert rows == 1
    trades = w.con.execute("select count(*) from paper_trades").fetchone()[0]
    assert trades == 1


def test_non_eligible_records_not_persisted(tmp_path):
    w = _mk_worker(tmp_path)
    rec = {"signal_id": "sig-x", "deliverable": True, "entry_status": "waiting",
           "candidate": "C", "direction": "long"}
    assert w._persist_signal(rec, now=time.time()) is False
    assert w.con.execute("select count(*) from signals").fetchone()[0] == 0


def test_unknown_candidate_fails_closed(tmp_path):
    with pytest.raises(Exception):
        W.GoldForwardWorker(
            ["ZZ-NOPE"], ledger_path=tmp_path / "l2.sqlite3",
            status_path=tmp_path / "s2.json", notify=False)


# ── paper-trade resolution (stop-first conservative) ─────────────────────────
def _bars(times, opens, highs, lows, closes):
    return np.array(list(zip(times, opens, highs, lows, closes)),
                    dtype=[("time", "i8"), ("open", "f8"), ("high", "f8"),
                           ("low", "f8"), ("close", "f8")])


def test_paper_trade_stop_first_conservative(tmp_path):
    w = _mk_worker(tmp_path)
    entry, stop, target = 2100.0, 2095.0, 2110.0
    opened = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    w.con.execute(
        "insert into paper_trades (signal_id, candidate, direction, entry_price,"
        " stop_price, target_price, opened_at_utc, status)"
        " values ('t1','C','long',2100.0,2095.0,2110.0,?, 'open')", (opened.isoformat(),))
    w.con.commit()
    # one bar touching BOTH stop and target → stop-first conservative
    t0 = int(opened.timestamp()) + 60
    rates = _bars([t0], [2101.0], [2110.0], [2095.0], [2105.0])
    w._update_paper_trades(rates)
    row = w.con.execute("select status, close_reason, close_price, result_r, ambiguous_bar"
                        " from paper_trades where signal_id='t1'").fetchone()
    assert row == ("closed", "stop", 2095.0, -1.0, 1)


def test_paper_trade_target_hit(tmp_path):
    w = _mk_worker(tmp_path)
    opened = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    w.con.execute(
        "insert into paper_trades (signal_id, candidate, direction, entry_price,"
        " stop_price, target_price, opened_at_utc, status)"
        " values ('t2','C','short',2100.0,2105.0,2090.0,?, 'open')", (opened.isoformat(),))
    w.con.commit()
    t0 = int(opened.timestamp()) + 60
    t1 = t0 + 60
    rates = _bars([t0, t1],
                  [2099.0, 2098.0], [2101.0, 2095.0],
                  [2094.0, 2090.0], [2094.0, 2090.0])
    w._update_paper_trades(rates)
    row = w.con.execute("select status, close_reason, result_r, ambiguous_bar"
                        " from paper_trades where signal_id='t2'").fetchone()
    # short: risk 5, target 10 → +2R
    assert row == ("closed", "target", 2.0, 0)


def test_paper_trade_expiry_after_24h(tmp_path):
    w = _mk_worker(tmp_path)
    opened = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    w.con.execute(
        "insert into paper_trades (signal_id, candidate, direction, entry_price,"
        " stop_price, target_price, opened_at_utc, status)"
        " values ('t3','C','long',2100.0,2095.0,2110.0,?, 'open')", (opened.isoformat(),))
    w.con.commit()
    t0 = int(opened.timestamp()) + 60
    deadline = int(opened.timestamp()) + 96 * 15 * 60
    times = [t0, deadline]
    rates = _bars(times, [2101.0, 2102.0], [2102.0, 2103.0],
                  [2099.0, 2101.0], [2101.0, 2102.5])
    w._update_paper_trades(rates)
    row = w.con.execute("select status, close_reason, close_price, result_r"
                        " from paper_trades where signal_id='t3'").fetchone()
    assert row[0] == "closed" and row[1] == "expiry"
    assert row[2] == 2102.5
    assert abs(row[3] - 0.5) < 1e-6  # (2102.5-2100)/5 = 0.5R


def test_open_trade_before_deadline_stays_open(tmp_path):
    w = _mk_worker(tmp_path)
    opened = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
    w.con.execute(
        "insert into paper_trades (signal_id, candidate, direction, entry_price,"
        " stop_price, target_price, opened_at_utc, status)"
        " values ('t4','C','long',2100.0,2095.0,2110.0,?, 'open')", (opened.isoformat(),))
    w.con.commit()
    t0 = int(opened.timestamp()) + 60
    rates = _bars([t0], [2101.0], [2102.0], [2100.0], [2101.5])
    w._update_paper_trades(rates)
    row = w.con.execute("select status from paper_trades where signal_id='t4'").fetchone()
    assert row == ("open",)


# ── status file ──────────────────────────────────────────────────────────────
def test_status_written(tmp_path):
    w = _mk_worker(tmp_path)
    w._write_status(time.time())
    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["worker"] == "gold_forward"
    assert status["candidates"] == ["C"]
    assert "feed_ok" in status and "market_open_now" in status
    assert status["counts"]["signals"] == 0
