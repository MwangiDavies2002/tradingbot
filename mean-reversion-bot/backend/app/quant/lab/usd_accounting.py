"""usd_accounting.py
────────────────────────────────────────────────────────────────────────────────
Permanent USD performance accounting for every lab experiment.

Design contract:
  * ONE trade ledger feeds both R and USD reporting — the R multiples come
    from the simulation engine unchanged; USD is derived from the SAME trades
    via verified instrument specifications. The two views can never diverge.
  * Instrument specs come from metadata.CURATED_SPECS. When a field needed
    for conversion is unknown (contract size, quote currency, FX), the USD
    result is explicitly marked an ESTIMATE (or unavailable) — never silently
    fabricated.
  * All conversion components (price move, spread, slippage, commission,
    swap) are linear in position size, so the ledger is built on a per-1.0-lot
    basis and every lot scenario is an exact linear scaling.
  * Commission and swap default to 0 and are flagged as unverified unless a
    broker fee schedule is configured.

No live trading: pure functions, no side effects.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Position-size REPORTING scenarios (not recommendations).
LOT_SCENARIOS = (0.01, 0.05, 0.10, 0.50, 1.00)

# Default reporting capital base for drawdown percentages. This is a REPORTING
# assumption, not a trading recommendation; it only scales dd%.
DEFAULT_INITIAL_CAPITAL_USD = 10_000.0

# Session definitions in UTC minutes-of-day (gold trades ~23h; these are the
# conventional liquidity windows). Configurable via config["sessions_utc"].
DEFAULT_SESSIONS_UTC = [
    ("asian", 0, 7 * 60),
    ("london", 7 * 60, 13 * 60),
    ("new_york", 13 * 60, 21 * 60),
    ("late", 21 * 60, 24 * 60),
]

# Volatility / trend regime parameters (causal: expanding stats only)
VOL_LOOKBACK_BARS = 60          # ATR-style window for the volatility proxy
TREND_WINDOW_BARS = 240         # efficiency-ratio window (4h on M1)
TREND_ER_THRESHOLD = 0.30       # legacy fixed threshold (degenerate on M1;
                                # the trend split now uses the causal
                                # expanding-median of ER — see regime_tags)
HTF_EMA_BARS = 50               # EMA length on the HOURLY grid for HTF bias


# ── specification helpers ─────────────────────────────────────────────────────

def pip_size_for(spec, config: dict | None = None) -> float | None:
    """Pip size in price units: config override > curated spec > None."""
    cfg = config or {}
    if cfg.get("pip_size") is not None:
        try:
            v = float(cfg["pip_size"])
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    return getattr(spec, "pip_size", None)


def usd_units(spec, lots: float, fx_rate: float | None) -> float | None:
    """USD P&L per 1.0 unit of price movement at `lots`.

    USD-quoted instruments: value = lots × contract_size (oz, units…).
    Non-USD quotes need an FX rate (quote→USD); without one → None."""
    cs = getattr(spec, "contract_size", None)
    if cs is None or fx_rate is None:
        return None
    return float(lots) * float(cs) * float(fx_rate)


def resolve_fx_rate(spec, config: dict | None = None) -> float | None:
    """Quote-currency → USD rate. USD quote = 1.0; otherwise the config may
    supply one explicitly (`usd_fx_rate`); else None (USD marked unavailable)."""
    cfg = config or {}
    quote = (getattr(spec, "price_currency", None) or "").upper()
    if quote == "USD":
        return 1.0
    v = cfg.get("usd_fx_rate")
    if v is not None:
        try:
            v = float(v)
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    return None


# ── ledger construction ───────────────────────────────────────────────────────

def build_trade_ledger(trades: list, spec, config: dict | None = None,
                       cost_scenario: str = "snapshot",
                       cost_scenarios: dict | None = None) -> dict:
    """Per-trade USD ledger on a per-1.0-lot basis (scale exactly by lots).

    `trades`: the simulation engine's trade dicts (gross_R, entry/exit px/ts,
    stop_dist, side). Cost scenario mirrors the R cost model so R and USD
    always describe the same economics."""
    cfg = config or {}
    cost_scenarios = cost_scenarios or cfg.get("cost_scenarios") or {}
    spread = float(cost_scenarios.get(cost_scenario, 0.0))
    slippage = float(cfg.get("slippage_pts", 0.0))
    fx = resolve_fx_rate(spec, cfg)
    pip = pip_size_for(spec, cfg)
    cs = getattr(spec, "contract_size", None)   # price units → USD per 1.0 lot
    commission_per_lot = cfg.get("commission_per_lot_roundtrip")
    commission_per_lot = float(commission_per_lot) if commission_per_lot is not None else 0.0
    swap_per_lot_night = cfg.get("swap_per_lot_night")
    swap_per_lot_night = float(swap_per_lot_night) if swap_per_lot_night is not None else 0.0

    assumptions = {
        "cost_scenario": cost_scenario,
        "spread_price_units": spread,
        "slippage_per_fill_price_units": slippage,
        "commission_per_lot_roundtrip": commission_per_lot,
        "commission_verified": commission_per_lot is not None and cfg.get("commission_per_lot_roundtrip") is not None,
        "swap_per_lot_night": swap_per_lot_night,
        "swap_verified": cfg.get("swap_per_lot_night") is not None,
        "fx_rate_quote_to_usd": fx,
        "quote_currency": getattr(spec, "price_currency", None),
        "contract_size": getattr(spec, "contract_size", None),
        "pip_size": pip,
        "pip_source": getattr(spec, "pip_source", None),
        "is_estimate": bool(
            getattr(spec, "contract_size", None) is None
            or fx is None
            or not (commission_per_lot is not None and cfg.get("commission_per_lot_roundtrip") is not None)
        ),
        "estimate_reasons": [],
    }
    if getattr(spec, "contract_size", None) is None:
        assumptions["estimate_reasons"].append("contract_size unknown — USD P&L unavailable")
    if fx is None:
        assumptions["estimate_reasons"].append(
            f"quote currency {getattr(spec, 'price_currency', '?')} with no usd_fx_rate configured")
    if not (commission_per_lot is not None and cfg.get("commission_per_lot_roundtrip") is not None):
        assumptions["estimate_reasons"].append("commission unverified — modelled as 0")
    if not cfg.get("swap_per_lot_night"):
        assumptions["estimate_reasons"].append("swap/financing unverified — modelled as 0")

    ledger = []
    for t in trades:
        side = t.get("side") or ("long" if t.get("gross_R", 0) >= 0 else "short")
        direction = 1.0 if side == "long" else -1.0
        entry = float(t["entry_px"])
        exitp = float(t["exit_px"])
        move = (exitp - entry) * direction                    # favourable +ve
        stop_dist = float(t.get("stop_dist") or 0.0)
        roundtrip_cost_pts = (spread / 2.0 + slippage) * 2.0
        gross_usd = (move * cs * fx
                     if (fx is not None and cs is not None) else None)
        # round-trip = spread (half per fill) + 2 × slippage → USD via contract
        spread_cost_usd = (spread * cs * fx
                           if (fx is not None and cs is not None) else None)
        slip_usd = (slippage * 2.0 * cs * fx
                    if (fx is not None and cs is not None) else None)
        # overnight count for swap: calendar days between entry and exit
        nights = 0
        try:
            nights = max(0, (pd.Timestamp(t["exit_ts"]) - pd.Timestamp(t["entry_ts"])).days)
        except Exception:
            nights = 0
        commission_usd = commission_per_lot if fx is not None else None
        swap_usd = swap_per_lot_night * nights if fx is not None else None
        net_usd = (None if gross_usd is None else
                   gross_usd - spread_cost_usd - slip_usd
                   - commission_usd - swap_usd)
        ledger.append({
            "instrument": getattr(spec, "symbol", None),
            "side": side,
            "entry_ts": t["entry_ts"],
            "exit_ts": t["exit_ts"],
            "entry_px": entry,
            "exit_px": exitp,
            "pip_movement": (move / pip) if pip else None,
            "price_move": move,
            "gross_usd_per_lot": gross_usd,
            "spread_cost_usd_per_lot": spread_cost_usd,
            "slippage_cost_usd_per_lot": slip_usd,
            "commission_usd_per_lot": commission_usd,
            "swap_usd_per_lot": swap_usd,
            "net_usd_per_lot": net_usd,
            "initial_risk_usd_per_lot": (stop_dist * cs * fx)
            if (fx is not None and cs is not None) else None,
            "gross_R": t.get("gross_R"),
            "exit_reason": t.get("exit_reason"),
            "horizon": t.get("horizon"),
            "nights_held": nights,
            "date": t.get("date"),
        })
    # most recent trade first (permanent presentation rule)
    ledger.sort(key=lambda r: r["entry_ts"], reverse=True)
    return {"assumptions": assumptions, "ledger": ledger}


def scale_usd(per_lot: float | None, lots: float) -> float | None:
    return None if per_lot is None else per_lot * lots


# ── USD statistics ────────────────────────────────────────────────────────────

def _consecutive(ledger: list, key: str) -> tuple[int, int]:
    """(max consecutive wins, max consecutive losses) in chronological order."""
    ledger_chrono = sorted(ledger, key=lambda r: r["entry_ts"])
    cw = cl = mw = ml = 0
    for r in ledger_chrono:
        v = r.get(key)
        if v is None:
            continue
        if v > 0:
            cw += 1
            cl = 0
        elif v < 0:
            cl += 1
            cw = 0
        else:
            cw = cl = 0
        mw, ml = max(mw, cw), max(ml, cl)
    return mw, ml


def usd_performance(ledger: list, lots: float,
                    initial_capital: float = DEFAULT_INITIAL_CAPITAL_USD) -> dict:
    """The mandatory USD statistic block for one position-size scenario.

    `ledger` rows carry per-1.0-lot USD values; everything scales exactly
    linearly with `lots` (price move, costs, commission, swap all linear).
    Drawdown percent is measured against a fixed account of
    `initial_capital` USD (default $10,000) trading `lots`: equity =
    initial_capital + cumsum(net_usd_per_lot * lots), dd% = maxDD / peak
    equity. max_drawdown_usd is the same peak-to-trough depth in USD."""
    vals = [r["net_usd_per_lot"] for r in ledger if r.get("net_usd_per_lot") is not None]
    n = len(vals)
    if n == 0:
        return {"lots": lots, "n_trades": 0, "net_profit_usd": None,
                "note": "no USD-convertible trades"}
    scaled = np.array(vals, dtype=float) * lots
    chrono = sorted([r for r in ledger if r.get("net_usd_per_lot") is not None],
                    key=lambda r: r["entry_ts"])
    gross_profit = float(scaled[scaled > 0].sum())
    gross_loss = float(scaled[scaled < 0].sum())          # negative
    eq = np.cumsum(scaled)
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    max_dd = float(dd.max())
    # Account-level drawdown percent: walk the account equity (fixed starting
    # capital + scaled trade P&L) so dd% is consistent with max_drawdown_usd
    # and answers "drawdown relative to starting capital" for each scenario.
    if initial_capital:
        eq_path = initial_capital + eq
        peak_path = np.maximum.accumulate(eq_path)
        peak_equity = float(peak_path.max())
        max_dd_pct = (max_dd / peak_equity) if peak_equity > 0 else None
        final_equity = float(eq_path[-1])
    else:
        peak_equity = max_dd_pct = final_equity = None
    mw, ml = _consecutive(ledger, "net_usd_per_lot")
    wins = scaled[scaled > 0]
    losses = scaled[scaled < 0]
    by_side = {}
    for side in ("long", "short"):
        s_vals = [r["net_usd_per_lot"] for r in ledger
                  if r.get("net_usd_per_lot") is not None and r.get("side") == side]
        by_side[side] = {
            "n": len(s_vals),
            "net_profit_usd": float(sum(s_vals) * lots) if s_vals else 0.0,
            "expectancy_usd": float(np.mean(s_vals) * lots) if s_vals else None,
        }
    return {
        "lots": lots,
        "n_trades": n,
        "gross_profit_usd": gross_profit,
        "gross_loss_usd": gross_loss,
        "net_profit_usd": float(scaled.sum()),
        "avg_profit_per_trade_usd": float(wins.mean()) if len(wins) else None,
        "avg_loss_per_trade_usd": float(losses.mean()) if len(losses) else None,
        "expectancy_usd": float(scaled.mean()),
        "total_return_usd": float(scaled.sum()),
        "max_drawdown_usd": max_dd,
        "max_drawdown_pct": max_dd_pct,
        "peak_equity_usd": peak_equity,
        "final_equity_usd": final_equity,
        "avg_winning_trade_usd": float(wins.mean()) if len(wins) else None,
        "avg_losing_trade_usd": float(losses.mean()) if len(losses) else None,
        "largest_winning_trade_usd": float(wins.max()) if len(wins) else None,
        "largest_losing_trade_usd": float(losses.min()) if len(losses) else None,
        "max_consecutive_wins": mw,
        "max_consecutive_losses": ml,
        "long_side": by_side["long"],
        "short_side": by_side["short"],
        "initial_capital_assumption_usd": initial_capital,
    }


def monthly_usd(ledger: list, lots: float) -> list[dict]:
    by_month: dict[str, list] = {}
    for r in ledger:
        v = r.get("net_usd_per_lot")
        if v is None:
            continue
        month = str(r["entry_ts"])[:7]
        by_month.setdefault(month, []).append(v)
    return [{"month": m, "n": len(v),
             "net_profit_usd": round(sum(v) * lots, 2),
             "expectancy_usd": round(float(np.mean(v)) * lots, 4)}
            for m, v in sorted(by_month.items())]


def session_usd(ledger: list, lots: float,
                sessions: list | None = None) -> list[dict]:
    sessions = sessions or DEFAULT_SESSIONS_UTC
    out = []
    for name, lo, hi in sessions:
        vals = []
        for r in ledger:
            v = r.get("net_usd_per_lot")
            if v is None:
                continue
            try:
                mod = pd.Timestamp(r["entry_ts"]).hour * 60 + pd.Timestamp(r["entry_ts"]).minute
            except Exception:
                continue
            if lo <= mod < hi:
                vals.append(v)
        out.append({"session": name, "n": len(vals),
                    "net_profit_usd": round(sum(vals) * lots, 2) if vals else 0.0,
                    "expectancy_usd": round(float(np.mean(vals)) * lots, 4) if vals else None})
    return out


def equity_curves(ledger: list, lots: float, max_points: int = 1500) -> dict:
    """Cumulative net-USD and cumulative-R equity + drawdown curves on the
    SAME chronological trade sequence (most recent first in the stored
    ledger; curves are chronological). Downsampled for storage."""
    chrono = sorted([r for r in ledger if r.get("net_usd_per_lot") is not None
                     and r.get("gross_R") is not None],
                    key=lambda r: r["entry_ts"])
    if not chrono:
        return {}
    usd = np.array([r["net_usd_per_lot"] for r in chrono]) * lots
    rs = np.array([r["gross_R"] for r in chrono], dtype=float)
    ts = [r["entry_ts"] for r in chrono]
    eq_usd = np.cumsum(usd)
    eq_r = np.cumsum(rs)
    dd_usd = np.maximum.accumulate(eq_usd) - eq_usd
    dd_r = np.maximum.accumulate(eq_r) - eq_r
    step = max(1, math.ceil(len(chrono) / max_points))
    idx = list(range(0, len(chrono), step))
    if idx[-1] != len(chrono) - 1:
        idx.append(len(chrono) - 1)
    return {
        "points": [
            {"entry_ts": ts[i],
             "equity_usd": round(float(eq_usd[i]), 2),
             "equity_R": round(float(eq_r[i]), 4),
             "drawdown_usd": round(float(dd_usd[i]), 2),
             "drawdown_R": round(float(dd_r[i]), 4)}
            for i in idx
        ],
        "n_trades": len(chrono),
        "downsampled": step > 1,
    }


# ── regime tagging (causal) ───────────────────────────────────────────────────

def regime_tags(df: pd.DataFrame, ledger: list) -> dict:
    """Tag each ledger trade with market regime at ENTRY, using only data
    available at that moment:
      * session — UTC time of day (trade's own timestamp, no estimation)
      * volatility — ATR(VOL_LOOKBACK_BARS) vs its EXPANDING median (causal)
      * trend/range — efficiency ratio over the trailing TREND_WINDOW_BARS
      * HTF bias — EMA(HTF_EMA_BARS) on the last COMPLETED hourly bar before
        entry (hourly grid shifted one bar → no partial-hour lookahead)"""
    from app.quant.lab import indicators as I
    if not ledger:
        return {}
    closes = df["close"].to_numpy(dtype=float)
    atr = I.compute_series("atr", df, {"n": VOL_LOOKBACK_BARS}).to_numpy(dtype=float)

    # expanding median of ATR (strictly prior values) → causal high/low vol
    atr_s = pd.Series(atr)
    atr_med = atr_s.expanding(min_periods=50).median().shift(1).to_numpy()

    # efficiency ratio over the trailing window (causal)
    diff = np.abs(np.diff(closes, prepend=closes[0]))
    s_close = pd.Series(closes)
    s_diff = pd.Series(diff)
    net_move = (s_close - s_close.shift(TREND_WINDOW_BARS)).abs()
    path = s_diff.rolling(TREND_WINDOW_BARS).sum()
    er = (net_move / path.replace(0, np.nan)).to_numpy()

    # Trend/range split: ER vs its EXPANDING median (strictly prior values,
    # causal). A fixed threshold is degenerate on intraday data — on XAUUSD M1
    # a 240-bar ER essentially never reaches 0.30, which tagged 100% of
    # Experiment 003's trades "ranging". The median split adapts to the
    # instrument/timeframe while remaining look-ahead-free.
    er_med = (pd.Series(er).expanding(min_periods=500)
              .median().shift(1).to_numpy())

    # HTF bias: hourly resample of completed hours, EMA, shifted 1 hour
    ts_utc = pd.to_datetime(df["ts"], utc=True)
    h_close = s_close.groupby(ts_utc.dt.floor("h")).last()
    h_ema = h_close.ewm(span=HTF_EMA_BARS, adjust=False).mean().shift(1)
    h_ema_val = h_ema.reindex(ts_utc.dt.floor("h")).to_numpy()
    ts_ns = ts_utc.astype("int64").to_numpy()

    sessions = DEFAULT_SESSIONS_UTC
    out = {}
    for r in ledger:
        try:
            e_ts = pd.Timestamp(r["entry_ts"])
        except Exception:
            continue
        i = int(np.searchsorted(ts_ns, e_ts.value)) - 1
        if i < 0:
            continue
        mod = (e_ts.hour * 60 + e_ts.minute)
        session = next((name for name, lo, hi in sessions if lo <= mod < hi), "other")
        vol = ("unknown" if not np.isfinite(atr[i]) or not np.isfinite(atr_med[i])
               else ("high" if atr[i] > atr_med[i] else "low"))
        trend = ("unknown" if not np.isfinite(er[i]) or not np.isfinite(er_med[i])
                 else ("trending" if er[i] >= er_med[i] else "ranging"))
        htf = ("unknown" if h_ema_val is None or i >= len(h_ema_val)
               or not np.isfinite(h_ema_val[i]) or not np.isfinite(closes[i])
               else ("bullish" if closes[i] > h_ema_val[i] else "bearish"))
        out[r["entry_ts"]] = {"session": session, "volatility": vol,
                              "trend": trend, "htf_bias": htf}
    return out


def regime_breakdown(ledger: list, tags: dict, lots: float) -> dict:
    """Per-regime net USD + expectancy + n (all trades; exploratory — regime
    columns are descriptive and carry NO multiple-testing confirmation)."""
    dims = ("session", "volatility", "trend", "htf_bias")
    out = {}
    for dim in dims:
        usd_buckets: dict[str, list] = {}
        r_buckets: dict[str, list] = {}
        for r in ledger:
            tag = tags.get(r["entry_ts"], {}).get(dim, "other")
            v = r.get("net_usd_per_lot")
            if v is not None:
                usd_buckets.setdefault(tag, []).append(v)
            g = r.get("gross_R")
            if g is not None:
                r_buckets.setdefault(tag, []).append(g)
        rows = []
        for k in sorted(set(usd_buckets) | set(r_buckets)):
            u = usd_buckets.get(k, [])
            g = r_buckets.get(k, [])
            rows.append({
                "regime": k, "n_usd": len(u), "n_R": len(g),
                "net_profit_usd": round(sum(u) * lots, 2) if u else 0.0,
                "expectancy_usd": round(float(np.mean(u)) * lots, 4) if u else None,
                "expectancy_R": round(float(np.mean(g)), 4) if g else None,
            })
        out[dim] = rows
    return out


# ── one-call variant block (used by the service for EVERY experiment) ─────────

def variant_usd_block(trades: list, df: pd.DataFrame, spec, config: dict,
                      cost_scenario: str = "snapshot") -> dict:
    """Complete USD accounting block for one variant's trade list:
    ledger (most recent first), lot scenarios, monthly/session splits,
    regime breakdowns and equity curves — all from the SAME trades the R
    statistics were computed on."""
    built = build_trade_ledger(trades, spec, config, cost_scenario=cost_scenario)
    ledger = built["ledger"]
    tags = regime_tags(df, ledger)
    lot_stats = {str(lots): usd_performance(ledger, lots) for lots in LOT_SCENARIOS}
    return {
        "assumptions": built["assumptions"],
        "ledger": ledger,
        "lot_scenarios": lot_stats,
        "monthly_usd": monthly_usd(ledger, 1.0),
        "session_usd": session_usd(ledger, 1.0),
        "regimes": regime_breakdown(ledger, tags, 1.0),
        "equity_curves": equity_curves(ledger, 1.0),
    }


# ── Fixed-dollar-risk position sizing (Exp004, reusable) ─────────────────────

FIXED_RISK_PER_TRADE_USD = (10.0, 25.0, 50.0, 100.0)
TARGET_REASONS_PREFIX = "target"
DEFAULT_RUIN_DRAWDOWN_R = 20.0  # account depleted if cumulative loss hits 20R


def _exit_bucket(exit_reason) -> str:
    r = str(exit_reason or "")
    if r == "stop":
        return "stop"
    if r.startswith(TARGET_REASONS_PREFIX):
        return "target"
    return r or "unknown"


def fixed_risk_sizing(ledger: list,
                      risks_usd: tuple = FIXED_RISK_PER_TRADE_USD,
                      initial_capital: float = DEFAULT_INITIAL_CAPITAL_USD,
                      ruin_drawdown_R: float = DEFAULT_RUIN_DRAWDOWN_R,
                      ruin_sims: int = 2000,
                      ruin_seed: int = 4321) -> dict:
    """Fixed-dollar-risk sizing scenarios from the SAME per-1.0-lot ledger.

    For each scenario, every trade's lots = risk_usd / initial_risk_usd_per_lot
    (i.e. a full stop-out loses exactly `risk_usd` before costs). Trades whose
    initial risk is unknown are excluded and counted. R multiples under this
    sizing are net_usd / risk_usd. Risk-of-ruin is a seeded Monte-Carlo
    resample of the scenario's per-trade R outcomes: the account is
    "depleted" when cumulative R drawdown reaches `ruin_drawdown_R`."""
    ledger_chrono = sorted(
        [r for r in ledger if r.get("net_usd_per_lot") is not None],
        key=lambda r: r["entry_ts"])
    scenarios = {}
    for risk in risks_usd:
        trades_out = []
        skipped = 0
        for r in ledger_chrono:
            ir = r.get("initial_risk_usd_per_lot")
            if not ir or ir <= 0:
                skipped += 1
                continue
            lots = risk / float(ir)
            net = r["net_usd_per_lot"] * lots
            trades_out.append({
                "entry_ts": r["entry_ts"], "exit_ts": r["exit_ts"],
                "lots": lots, "net_usd": net,
                "net_R": net / risk,
                "exit_reason": r.get("exit_reason"),
                "nights_held": r.get("nights_held"),
            })
        n = len(trades_out)
        if n == 0:
            scenarios[f"risk_{risk:g}usd"] = {
                "risk_per_trade_usd": risk, "n_trades": 0,
                "skipped_unknown_stop": skipped, "note": "no trades with known stop distance"}
            continue
        nets = np.array([t["net_usd"] for t in trades_out])
        rs = np.array([t["net_R"] for t in trades_out])
        eq = np.cumsum(nets)
        peak = np.maximum.accumulate(eq)
        dd = peak - eq
        max_dd = float(dd.max())
        eq_path = initial_capital + eq
        peak_path = np.maximum.accumulate(eq_path)
        max_dd_pct = float(max_dd / peak_path.max()) if peak_path.max() > 0 else None
        # time underwater: share of holding time with equity below running peak
        underwater = 0.0
        total_span = 0.0
        for idx, (t, e_lvl) in enumerate(zip(trades_out, eq)):
            try:
                span = (pd.Timestamp(t["exit_ts"]) - pd.Timestamp(t["entry_ts"])).total_seconds()
            except Exception:
                span = 0.0
            total_span += span
            if e_lvl < peak[idx]:
                underwater += span
        time_underwater_pct = (underwater / total_span) if total_span > 0 else None
        # risk of ruin: seeded MC resample of per-trade R outcomes
        rng = np.random.default_rng(ruin_seed)
        ruined = 0
        for _ in range(ruin_sims):
            cum = 0.0
            dd_r = 0.0
            peak_r = 0.0
            for v in rng.choice(rs, size=n, replace=True):
                cum += float(v)
                peak_r = max(peak_r, cum)
                dd_r = max(dd_r, peak_r - cum)
                if dd_r >= ruin_drawdown_R:
                    ruined += 1
                    break
        # recovery factor & streaks
        wins = nets[nets > 0]
        losses = nets[nets < 0]
        cl = mw = 0
        ml = cw = 0
        for t in trades_out:
            if t["net_usd"] > 0:
                cw += 1; cl = 0
            elif t["net_usd"] < 0:
                cl += 1; cw = 0
            mw, ml = max(mw, cw), max(ml, cl)
        targets = sum(1 for t in trades_out
                      if _exit_bucket(t["exit_reason"]) == "target")
        stops = sum(1 for t in trades_out
                    if _exit_bucket(t["exit_reason"]) == "stop")
        scenarios[f"risk_{risk:g}usd"] = {
            "risk_per_trade_usd": risk,
            "n_trades": n,
            "skipped_unknown_stop": skipped,
            "avg_lots_per_trade": float(np.mean([t["lots"] for t in trades_out])),
            "max_lots_used": float(np.max([t["lots"] for t in trades_out])),
            "win_rate": float(len(wins) / n),
            "avg_winner_usd": float(wins.mean()) if len(wins) else None,
            "avg_loser_usd": float(losses.mean()) if len(losses) else None,
            "expectancy_R": float(rs.mean()),
            "expectancy_usd_per_trade": float(nets.mean()),
            "gross_profit_usd": float(wins.sum()),
            "gross_loss_usd": float(losses.sum()),
            "net_profit_usd": float(nets.sum()),
            "profit_factor": (float(wins.sum() / -losses.sum())
                              if losses.sum() < 0 else None),
            "max_drawdown_usd": max_dd,
            "max_drawdown_pct_of_peak_equity": max_dd_pct,
            "max_consecutive_losses": ml,
            "longest_losing_streak": ml,
            "recovery_factor": (float(nets.sum() / max_dd)
                                if max_dd > 0 else None),
            "target_hit_frequency": float(targets / n),
            "stop_hit_frequency": float(stops / n),
            "time_underwater_pct": time_underwater_pct,
            "risk_of_ruin_estimate": {
                "method": "monte_carlo_resample_of_per_trade_R",
                "ruin_definition": f"cumulative R drawdown >= {ruin_drawdown_R:g}R",
                "sims": ruin_sims, "seed": ruin_seed,
                "probability": ruined / ruin_sims,
            },
            "final_equity_usd": float(initial_capital + nets.sum()),
            "initial_capital_assumption_usd": initial_capital,
        }
    return {
        "method": ("lots = risk_usd / (stop_distance * contract_size * fx); "
                   "a full stop-out loses exactly risk_usd before costs"),
        "ruin_drawdown_R": ruin_drawdown_R,
        "scenarios": scenarios,
    }
