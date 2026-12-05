"""Run the Gold Level Limit paper scenario and publish a read-only lab artifact.

The source is the connected MT5 terminal's completed XAUUSD M1 history.  MT5's
bar history is bid OHLC; a bar's recorded point spread is used to construct
the ask touch proxy needed by the model's limit-fill rule.  This is explicitly
recorded in the output and is not tick-level execution research.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd

from app.quant.level_limit_gold import LevelLimitGold, LevelLimitGoldConfig


def json_safe(value):
    """Convert pandas/numpy null-like values to strict JSON nulls."""
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def main() -> None:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialization failed: {mt5.last_error()}")
    try:
        symbol = "XAUUSD"
        info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"{symbol} is unavailable: {mt5.last_error()}")
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 60_000)
        if rates is None or len(rates) < 10_000:
            raise RuntimeError(f"Insufficient {symbol} M1 history: {mt5.last_error()}")
    finally:
        mt5.shutdown()

    raw = pd.DataFrame(rates)
    raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True)
    raw["volume"] = raw["tick_volume"].astype(float)
    point = float(info.point)
    spread = raw["spread"].astype(float) * point
    # MT5 bar history is bid OHLC.  Preserve the best observable M1 touch on
    # each side for the model's bid/ask fill predicate.
    m1 = pd.DataFrame({"timestamp": raw["timestamp"],
                       "bid": raw["high"].astype(float),
                       "ask": raw["low"].astype(float) + spread,
                       "high": raw["high"].astype(float),
                       "low": raw["low"].astype(float)})
    bars = (raw.set_index("timestamp")
            .resample("15min", label="right", closed="right")
            .agg(open=("open", "first"), high=("high", "max"),
                 low=("low", "min"), close=("close", "last"), volume=("volume", "sum"))
            .dropna().reset_index())
    cfg = LevelLimitGoldConfig(spread=float(spread.median()),
                               commission_per_lot=0.0)
    started = time.time()
    log = LevelLimitGold(cfg).run(bars, m1)
    duration = round(time.time() - started, 2)
    outcomes = log["outcome"].value_counts().to_dict() if not log.empty else {}
    realized = log[log["outcome"] == "tp"].copy() if not log.empty else log
    pnl = float(realized["outcome_usd"].sum()) if not realized.empty else 0.0
    wins = int(len(realized))
    submitted = int(len(log))
    first_ts, last_ts = bars.timestamp.iloc[0], bars.timestamp.iloc[-1]
    run_id = f"lab_XAUUSD_level_limit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    root = Path(__file__).resolve().parents[1] / "data" / "bench" / "lab" / "runs" / run_id
    root.mkdir(parents=True, exist_ok=False)
    config = {"engine": "paper_model", "family": "level_limit_gold", "name": "XAUUSD Level Limit — MT5 M1 bar proxy", **cfg.__dict__}
    results = {"meta": {"experiment_name": config["name"], "family": "level_limit_gold",
              "symbol": symbol, "mode": "paper", "generated_at": datetime.now(timezone.utc).isoformat(),
              "data": {"source": "connected MT5 demo completed M1 bars", "price_type": "bid OHLC + recorded-spread ask-touch proxy",
                       "first_ts": str(first_ts), "last_ts": str(last_ts), "m1_bars": int(len(raw)), "signal_bars": int(len(bars))},
              "limitations": ["M1 bar history, not tick history: intrabar fills use the observed high/low touch proxy.", "Paper research only; no orders were transmitted."]},
               "comparison_table": [{"experiment": "Level Limit Gold (default paper scenario)", "key": "default", "variant": "default",
                                     "independent_events_all": submitted, "independent_events_oos": None,
                                     "oos_expectancy_R": (pnl / cfg.nominal_risk_usd / wins) if wins else None,
                                     "oos_pf": None, "oos_max_dd_R": None, "oos_n": wins,
                                     "cost_sensitivity_R": None,
                                     "evidence_quality": "descriptive paper-model run; no OOS split"}],
               "answers": {"orders_logged": submitted, "outcomes": outcomes, "take_profit_exits": wins,
                           "realized_pnl_usd": pnl, "average_realized_r": (pnl / cfg.nominal_risk_usd / wins) if wins else None,
                           "configuration_fingerprint": cfg.fingerprint()},
               "verdict": {"outcome": "insufficient_evidence", "rationale": "Single descriptive paper-model scenario; requires tick-level fills and an OOS design before any inference."},
               "trades": json_safe(log.to_dict(orient="records"))}
    (root / "config.json").write_text(json.dumps(config, indent=2, default=str), encoding="utf-8")
    (root / "results.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    digest = sha256((root / "results.json").read_bytes()).hexdigest()
    status = {"run_id": run_id, "status": "done", "stage": None, "family": "level_limit_gold",
              "family_label": "Gold Level Limit (paper model)", "engine": "paper_model", "created_at": datetime.now(timezone.utc).isoformat(),
              "symbol": symbol, "dataset_name": "Connected MT5 demo · XAUUSD M1", "row_count": int(len(raw)),
              "duration_s": duration, "deterministic": True, "result_sha256": digest,
              "comparison_table": results["comparison_table"], "answers": results["answers"], "verdict": results["verdict"], "events_n": submitted}
    (root / "status.json").write_text(json.dumps(status, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"run_id": run_id, "m1_bars": len(raw), "m15_bars": len(bars), "outcomes": outcomes,
                      "tp_exits": wins, "realized_pnl_usd": pnl, "duration_s": duration}, indent=2))


if __name__ == "__main__":
    main()
