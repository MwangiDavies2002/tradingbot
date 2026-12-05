"""Causal XAUUSD level-limit mean-reversion strategy and M1 backtest model.

The public entrypoint is :class:`LevelLimitGold`.  Its input is completed
signal-timeframe OHLCV bars and optional M1 bid/ask bars.  No row is allowed
to inspect a later bar: reference levels are only published after their
source period has closed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any, Iterable

import numpy as np
import pandas as pd


DEFAULT_SESSION_TIMES_UTC = {
    "asia": ("00:00", "08:00"), "london": ("08:00", "16:00"),
    "ny": ("16:00", "24:00"),
}


@dataclass(frozen=True)
class LevelLimitGoldConfig:
    mode: str = "paper"
    signal_tf: str = "15m"
    pip_size_usd: float = 0.10
    tp_pips: int = 1000
    base_lots: float = 1.0
    reroll_lots: float = 2.0
    reroll_pips: int = 1000
    max_rerolls: int = 1
    reroll_direction: str = "away"
    approach_distance: float | None = None  # None = 0.5 * ATR(14)
    order_ttl_bars: int = 1
    stop_loss_enabled: bool = False
    ignore_margin: bool = True
    use_zscore_filter: bool = True
    z_min: float = 1.5
    z_window: int = 96
    use_regime_gate: bool = True
    vr_q: int = 8
    vr_window: int = 500
    vr_max: float = 0.95
    use_hurst: bool = False
    hurst_max: float = 0.5
    half_life_max_bars: float = 24.0
    session_times_utc: dict[str, tuple[str, str]] = field(
        default_factory=lambda: dict(DEFAULT_SESSION_TIMES_UTC))
    slippage: float = 0.0
    spread: float = 0.0
    commission_per_lot: float = 0.0
    nominal_risk_usd: float = 100.0

    def fingerprint(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, default=str, separators=(",", ":"))
        return sha256(payload.encode()).hexdigest()[:16]


@dataclass
class Level:
    kind: str
    side: str                 # buy for lows, sell for highs
    price: float
    available_at: pd.Timestamp
    swept: bool = False
    submitted: bool = False


@dataclass
class PendingOrder:
    level: Level
    side: str
    entry: float
    lots: float
    tp: float
    created_at: pd.Timestamp
    expires_bar: int
    reroll_count: int
    metrics: dict[str, float]


def _utc(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, utc=True)


def _period_keys(ts: pd.Series) -> dict[str, pd.Series]:
    t = _utc(ts)
    return {
        "day": t.dt.strftime("%Y-%m-%d"),
        "week": t.dt.strftime("%G-W%V"),
        "month": t.dt.strftime("%Y-%m"),
    }


def prior_period_levels(bars: pd.DataFrame) -> list[Level]:
    """Return daily/weekly/monthly levels at the first bar AFTER each period.

    This deliberately groups only a completed period, then timestamps the
    level at the next period's first completed bar.  It is the no-lookahead
    boundary used by the strategy and tests.
    """
    df = bars.copy()
    df["timestamp"] = _utc(df["timestamp"])
    out: list[Level] = []
    for name, keys in _period_keys(df["timestamp"]).items():
        df["_key"] = keys
        groups = list(df.groupby("_key", sort=False))
        for pos in range(1, len(groups)):
            _, previous = groups[pos - 1]
            _, current = groups[pos]
            available = current.iloc[0]["timestamp"]
            out.extend((
                Level(f"prior_{name}_low", "buy", float(previous["low"].min()), available),
                Level(f"prior_{name}_high", "sell", float(previous["high"].max()), available),
            ))
    return out


def _session_key(ts: pd.Timestamp, cfg: LevelLimitGoldConfig) -> str:
    minute = ts.hour * 60 + ts.minute
    for name, (start, end) in cfg.session_times_utc.items():
        sh, sm = map(int, start.split(":")); eh, em = map(int, end.split(":"))
        a, b = sh * 60 + sm, eh * 60 + em
        if (a <= minute < b) or (b == 24 * 60 and minute >= a):
            return f"{ts.date()}:{name}"
    return f"{ts.date()}:other"


def prior_session_levels(bars: pd.DataFrame, cfg: LevelLimitGoldConfig) -> list[Level]:
    df = bars.copy(); df["timestamp"] = _utc(df["timestamp"])
    df["_session"] = [_session_key(t, cfg) for t in df["timestamp"]]
    groups = list(df.groupby("_session", sort=False))
    out: list[Level] = []
    for i in range(1, len(groups)):
        old_name, old = groups[i - 1]; _, current = groups[i]
        name = old_name.rsplit(":", 1)[-1]
        available = current.iloc[0]["timestamp"]
        out += [Level(f"prior_{name}_low", "buy", float(old.low.min()), available),
                Level(f"prior_{name}_high", "sell", float(old.high.max()), available)]
    return out


def add_indicators(bars: pd.DataFrame, cfg: LevelLimitGoldConfig) -> pd.DataFrame:
    """Indicators computed from each closed bar only."""
    df = bars.copy().reset_index(drop=True)
    df["timestamp"] = _utc(df["timestamp"])
    prev = df.close.shift()
    tr = pd.concat([df.high - df.low, (df.high - prev).abs(), (df.low - prev).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14, min_periods=14).mean()
    session = pd.Series([_session_key(x, cfg) for x in df.timestamp], index=df.index)
    typical = (df.high + df.low + df.close) / 3
    vol = df.volume.astype(float).where(df.volume.astype(float) > 0, 1.0)
    df["vwap"] = (typical * vol).groupby(session).cumsum() / vol.groupby(session).cumsum()
    deviation = df.close - df.vwap
    df["z"] = deviation / deviation.rolling(cfg.z_window, min_periods=cfg.z_window).std(ddof=0).replace(0, np.nan)
    returns = df.close.pct_change()
    # Lo-MacKinlay style overlapping variance ratio, rolling and causal.
    q = max(2, int(cfg.vr_q)); w = max(q + 2, int(cfg.vr_window))
    one = returns.rolling(w, min_periods=w).var(ddof=0)
    qret = df.close.pct_change(q) / q
    df["vr"] = qret.rolling(w, min_periods=w).var(ddof=0) / one.replace(0, np.nan)
    mean = df.close.rolling(w, min_periods=w).mean()
    x = df.close - mean
    # AR(1) phi with trailing covariance/variance; half-life in bars.
    phi = x.rolling(w, min_periods=w).cov(x.shift(1)) / x.shift(1).rolling(w, min_periods=w).var(ddof=0).replace(0, np.nan)
    df["half_life"] = np.where((phi > 0) & (phi < 1), -np.log(2) / np.log(phi), np.nan)
    if cfg.use_hurst:
        def hurst(a: np.ndarray) -> float:
            a = a[np.isfinite(a)]
            if len(a) < 20: return np.nan
            lags = np.arange(2, min(20, len(a) // 2))
            tau = np.array([np.std(a[k:] - a[:-k]) for k in lags])
            ok = tau > 0
            return float(np.polyfit(np.log(lags[ok]), np.log(tau[ok]), 1)[0]) if ok.sum() > 1 else np.nan
        df["hurst"] = df.close.rolling(w, min_periods=w).apply(hurst, raw=True)
    else:
        df["hurst"] = np.nan
    return df


def fill_limit(side: str, limit: float, m1: pd.Series, slippage: float = 0.0) -> float | None:
    """Bid/ask accurate fill rule. Slippage worsens every fill."""
    if side == "buy" and float(m1["ask"]) <= limit:
        return limit + slippage
    if side == "sell" and float(m1["bid"]) >= limit:
        return limit - slippage
    return None


class LevelLimitGold:
    def __init__(self, config: LevelLimitGoldConfig | None = None):
        self.config = config or LevelLimitGoldConfig()

    def _filters_pass(self, side: str, row: pd.Series) -> bool:
        c = self.config
        if c.use_zscore_filter and (not np.isfinite(row.z) or (row.z > -c.z_min if side == "buy" else row.z < c.z_min)):
            return False
        if c.use_regime_gate and (not np.isfinite(row.vr) or row.vr > c.vr_max): return False
        if c.use_hurst and (not np.isfinite(row.hurst) or row.hurst > c.hurst_max): return False
        return bool(np.isfinite(row.half_life) and row.half_life <= c.half_life_max_bars)

    def _record(self, order: PendingOrder, outcome: str, **extra: Any) -> dict[str, Any]:
        m = order.metrics
        return {"fingerprint": self.config.fingerprint(), "level_type": order.level.kind,
                "level_price": order.level.price, "side": order.side, "order_time": order.created_at,
                "fill_time": extra.get("fill_time"), "lots": order.lots, "entry": extra.get("entry", order.entry),
                "tp": order.tp, "z": m.get("z"), "vr": m.get("vr"), "hurst": m.get("hurst"),
                "half_life": m.get("half_life"), "atr": m.get("atr"), "spread": extra.get("spread", self.config.spread),
                "reroll_count": order.reroll_count, "outcome": outcome, "outcome_usd": extra.get("outcome_usd"),
                "r_equivalent": extra.get("outcome_usd", 0.0) / self.config.nominal_risk_usd if extra.get("outcome_usd") is not None else None,
                "mae": extra.get("mae"), "mfe": extra.get("mfe"), "time_to_tp": extra.get("time_to_tp")}

    def run(self, signal_bars: pd.DataFrame, m1_bars: pd.DataFrame | None = None) -> pd.DataFrame:
        required = {"timestamp", "open", "high", "low", "close", "volume"}
        if not required <= set(signal_bars): raise ValueError(f"signal bars need {sorted(required)}")
        bars = add_indicators(signal_bars, self.config)
        levels = prior_period_levels(bars) + prior_session_levels(bars, self.config)
        levels.sort(key=lambda x: x.available_at)
        m1 = (m1_bars.copy() if m1_bars is not None else pd.DataFrame(columns=["timestamp", "bid", "ask", "high", "low"]))
        if len(m1): m1["timestamp"] = _utc(m1.timestamp); m1 = m1.sort_values("timestamp")
        active: list[PendingOrder] = []; open_positions: list[dict[str, Any]] = []; logs: list[dict[str, Any]] = []
        for i, row in bars.iterrows():
            now = row.timestamp
            # A level swept by this *closed* bar cannot generate an order from it.
            for level in levels:
                if level.available_at <= now and not level.swept and ((level.side == "buy" and row.low < level.price) or (level.side == "sell" and row.high > level.price)):
                    level.swept = True
            for order in list(active):
                window = m1[(m1.timestamp > order.created_at) & (m1.timestamp <= now)]
                filled = next((fill_limit(order.side, order.entry, x, self.config.slippage) for _, x in window.iterrows() if fill_limit(order.side, order.entry, x, self.config.slippage) is not None), None)
                if filled is not None:
                    active.remove(order); open_positions.append({"order": order, "fill": filled, "time": now, "mae": 0.0, "mfe": 0.0})
                elif i >= order.expires_bar:
                    active.remove(order); logs.append(self._record(order, "cancelled"))
                    if order.reroll_count < self.config.max_rerolls:
                        delta = self.config.reroll_pips * self.config.pip_size_usd
                        entry = order.entry - delta if order.side == "buy" else order.entry + delta
                        active.append(PendingOrder(order.level, order.side, entry, self.config.reroll_lots,
                            entry + (1 if order.side == "buy" else -1) * self.config.tp_pips * self.config.pip_size_usd,
                            now, i + self.config.order_ttl_bars, order.reroll_count + 1, order.metrics))
            for pos in list(open_positions):
                order, fill = pos["order"], pos["fill"]
                adverse = (row.low - fill) if order.side == "buy" else (fill - row.high)
                favorable = (row.high - fill) if order.side == "buy" else (fill - row.low)
                pos["mae"] = min(pos["mae"], adverse); pos["mfe"] = max(pos["mfe"], favorable)
                hit = row.high >= order.tp if order.side == "buy" else row.low <= order.tp
                if hit:
                    open_positions.remove(pos); pnl = ((order.tp - fill) if order.side == "buy" else (fill - order.tp)) * order.lots - self.config.commission_per_lot * order.lots
                    logs.append(self._record(order, "tp", fill_time=now, entry=fill, outcome_usd=pnl, mae=pos["mae"], mfe=pos["mfe"], time_to_tp=(now - pos["time"]).total_seconds()))
            for level in levels:
                if level.swept or level.submitted or level.available_at > now or any(x.level is level for x in active): continue
                correct_side = row.close > level.price if level.side == "buy" else row.close < level.price
                approach = self.config.approach_distance if self.config.approach_distance is not None else 0.5 * row.atr
                if correct_side and np.isfinite(approach) and abs(row.close - level.price) <= approach and self._filters_pass(level.side, row):
                    entry = level.price; active.append(PendingOrder(level, level.side, entry, self.config.base_lots,
                        entry + (1 if level.side == "buy" else -1) * self.config.tp_pips * self.config.pip_size_usd,
                        now, i + self.config.order_ttl_bars, 0, {k: float(row[k]) for k in ["z", "vr", "hurst", "half_life", "atr"]}))
                    level.submitted = True
                elif correct_side and np.isfinite(approach) and abs(row.close - level.price) <= approach:
                    ghost = PendingOrder(level, level.side, level.price, self.config.base_lots, level.price, now, i, 0, {k: float(row[k]) for k in ["z", "vr", "hurst", "half_life", "atr"]})
                    logs.append(self._record(ghost, "skipped"))
                    level.submitted = True
        # Preserve an audit row for every order even when the requested data
        # range ends before a pending order expires or a fill reaches TP.
        for order in active:
            logs.append(self._record(order, "pending"))
        for pos in open_positions:
            order, fill = pos["order"], pos["fill"]
            logs.append(self._record(order, "open", fill_time=pos["time"], entry=fill,
                                     mae=pos["mae"], mfe=pos["mfe"]))
        return pd.DataFrame(logs)
