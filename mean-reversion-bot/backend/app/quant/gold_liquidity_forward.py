"""Signal-only forward adapter for the pre-registered XAUUSD Liquidity v3 study.

This module deliberately imports the study engine rather than copying its event
rules.  It has no broker or notification imports: callers receive records and
decide whether to persist or deliver them.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json

import numpy as np
import pandas as pd

from app.quant import gold_liquidity_trading_v3 as study


FORWARD_CONFIG_VERSION = "xauusd-liquidity-v3-forward-all-modes-2026-12-07"
FORWARD_CONFIG_LOCKED_AT = "2026-12-07T00:00:00+00:00"
_BASE = {
    "family": "gold_liquidity_trading_v3",
    "level_categories": ["prior_month", "prior_week", "prior_day"],
    "target_pips": [1000], "stop_pips": 500, "max_hold_bars": 96,
    "cooldown_minutes": 60, "pyramid_enabled": False,
    "recovery_variants": [], "recovery_depths": [0],
    "preregistration_locked_at": FORWARD_CONFIG_LOCKED_AT,
}
FORWARD_CANDIDATES = {
    "A": {**_BASE, "candidate": "A", "mode": "trend_pullback"},
    "B": {**_BASE, "candidate": "B", "mode": "switch_3"},
    "C": {**_BASE, "candidate": "C", "mode": "trend_breakout"},
    "D": {**_BASE, "candidate": "D", "mode": "always_continuation"},
    "E": {**_BASE, "candidate": "E", "mode": "always_reversal"},
    "F": {**_BASE, "candidate": "F", "mode": "switch_5"},
}


def candidate_config(candidate: str) -> dict:
    """Return an immutable-copy candidate config; unknown/tuned variants fail closed."""
    try:
        config = deepcopy(FORWARD_CANDIDATES[candidate])
    except KeyError as exc:
        raise ValueError("Choose frozen forward candidate A through F") from exc
    config["forward_config_version"] = FORWARD_CONFIG_VERSION
    config["forward_config_sha256"] = hashlib.sha256(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return config


def closed_m1_frame(rows: list[dict], now: float) -> pd.DataFrame:
    """Validate and retain only M1 candles whose close is already known."""
    frame = pd.DataFrame(rows)
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"M1 records missing: {', '.join(sorted(missing))}")
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    cutoff = pd.Timestamp(datetime.fromtimestamp(now, timezone.utc)) - pd.Timedelta(minutes=1)
    frame = frame[frame["timestamp"] <= cutoff].copy()
    if len(frame) < 10_000:
        raise ValueError("XAUUSD v3 forward scanner requires 10,000 closed M1 bars")
    diffs = frame["timestamp"].diff().dropna() != pd.Timedelta(minutes=1)
    if diffs.any():
        # Gaps are tolerated ONLY when they flow into a scheduled reopen on
        # the live feed (observed on the Deriv MT5 XAUUSD symbol): the daily
        # maintenance reopen at ~23:05 UTC (after the ~21:58 break, or after
        # a holiday half-day such as Thanksgiving), or the weekend reopen at
        # Sun ~23:10 UTC (possibly after a Friday holiday early close).
        # Anything else — a mid-session gap or a missing trading day — means
        # missing data and stops forward signals (fail closed).
        for idx in diffs[diffs].index:
            prev_ts = frame.loc[idx - 1, "timestamp"]
            cur_ts = frame.loc[idx, "timestamp"]
            gap_len = cur_ts - prev_ts
            into_daily_reopen = (
                cur_ts.hour == 23 and cur_ts.minute <= 10
                and gap_len <= pd.Timedelta(hours=8)
            )
            into_weekend_reopen = (
                cur_ts.weekday() == 6 and cur_ts.hour >= 23
                and prev_ts.weekday() in (3, 4, 5)
                and gap_len <= pd.Timedelta(hours=64)
            )
            if not (into_daily_reopen or into_weekend_reopen):
                raise ValueError("XAUUSD M1 data gap; forward signals are stopped")
    return frame.reset_index(drop=True)


def _mode(mode_key: str) -> dict:
    return next(mode for mode in study.MODE_SPECS if mode["key"] == mode_key)


def _entry_record(event: dict, config: dict, m1: pd.DataFrame, m15: pd.DataFrame) -> dict:
    """Use the study's entry routine and expose its planned fixed-risk levels."""
    times = pd.to_datetime(m1["timestamp"], utc=True).astype("int64").to_numpy()
    search = study._M1Search(m1["high"].to_numpy(float), m1["low"].to_numpy(float))
    found = study._primary_entry(event, _mode(config["mode"]), m1, m15, times, search, config)
    if found is None:
        return {"entry_status": "waiting_or_filtered"}
    direction, entry_price, entry_index, entry_type = found
    stop_distance = int(config["stop_pips"]) * float(config["pip_size_usd"])
    target_distance = int(config["target_pips"][0]) * float(config["pip_size_usd"])
    return {
        "entry_status": "eligible",
        "direction": "long" if direction > 0 else "short",
        "entry_type": entry_type,
        "entry_price": float(entry_price),
        "entry_time": pd.Timestamp(times[entry_index], tz="UTC").isoformat(),
        "stop_price": float(entry_price - direction * stop_distance),
        "target_price": float(entry_price + direction * target_distance),
        "risk_usd_at_50_dollar_risk": 50.0,
        "suggested_lot": None,
        "lot_note": "Requires current broker contract, volume step and order_calc_profit; no order is placed.",
    }


def detect(frame: pd.DataFrame, candidate: str, *, now: float) -> list[dict]:
    """Emit only the newest closed-M15 v3 events for one frozen candidate.

    The event construction is exactly the study's `_build_events` call.  No
    entry, exit, broker action, or notification is performed here.
    """
    config = candidate_config(candidate)
    settings = study._default_config(config)
    closed = closed_m1_frame(frame.to_dict("records"), now)
    m1, m5, m15 = study._prepare_bars(closed)
    events, _ = study._build_events(m1, m5, m15, settings)
    if not len(m15):
        return []
    latest_closed_m15_end = int(pd.Timestamp(m15["end"].iloc[-1]).value)
    result = []
    for event in events:
        if event["signal_time_ns"] != latest_closed_m15_end:
            continue
        # Preserve controls and all sweep events in the ledger but only mark
        # the frozen M/W/D candidate set as deliverable.
        record = deepcopy(event)
        entry = _entry_record(event, settings, m1, m15)
        record.update(
            candidate=candidate,
            forward_config_version=FORWARD_CONFIG_VERSION,
            forward_config_sha256=config["forward_config_sha256"],
            signal_id=hashlib.sha256(
                f"{FORWARD_CONFIG_VERSION}:{candidate}:{event['event_id']}".encode()
            ).hexdigest(),
            event_kind=("control" if event["primary_level_type"] == "ordinary_control"
                        else "sweep_reversal" if event["flags"]["sweep_close_back_inside_3"]
                        else "liquidity_breakout"),
            deliverable=(not event["cooldown_suppressed"]
                         and event["primary_level_type"] in _BASE["level_categories"]),
            notification_mode="disabled",
        )
        record.update(entry)
        result.append(record)
    return result
