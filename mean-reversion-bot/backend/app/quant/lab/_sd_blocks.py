
# ── entry-model building blocks ───────────────────────────────────────────────

from __future__ import annotations

import numpy as np
import pandas as pd

from app.quant.lab import indicators as I


def _s1_level(zone: dict, side: str, cfg: dict) -> float:
    """S1 entry price level: proximal boundary, zone midpoint, or a
    configurable penetration depth (fraction of the zone from proximal)."""
    level = cfg.get("first_touch_level", "proximal")
    prox, dist = zone["proximal"], zone["distal"]
    if level == "mid":
        return (prox + dist) / 2.0
    if level == "depth":
        frac = float(cfg.get("first_touch_depth_pct", 50.0)) / 100.0
        return dist + frac * (prox - dist) if side == "long" \
            else prox + frac * (dist - prox)
    return prox


def _rejection_bar(opens, highs, lows, closes, touch_b: int, direction: str,
                   zone: dict, mode: str, window: int, n: int) -> int | None:
    """First S2 confirmation bar within [touch_b, touch_b + window]:
      close_back_outside — closes back beyond the zone boundary it entered
                           (demand: close > proximal; supply: close < proximal)
      wick_rejection     — closes in the far third of its own range
      engulfing          — engulfing body in the expected direction that also
                           closes back beyond the zone boundary
    Confirmation is judged only on COMPLETED bars: the confirmation bar must
    close before any entry occurs."""
    end = min(n - 1, touch_b + max(1, window))
    for c in range(touch_b, end + 1):
        rng = highs[c] - lows[c]
        if mode == "wick_rejection":
            if rng > 0:
                pos = (closes[c] - lows[c]) / rng
                if (direction == "long" and pos >= 2.0 / 3.0) or \
                        (direction == "short" and pos <= 1.0 / 3.0):
                    return c
        elif mode == "engulfing":
            p = c - 1
            if p < 0 or rng <= 0:
                continue
            engulfs = (min(opens[c], closes[c]) <= min(opens[p], closes[p]) and
                       max(opens[c], closes[c]) >= max(opens[p], closes[p]))
            beyond = closes[c] > zone["proximal"] if direction == "long" \
                else closes[c] < zone["proximal"]
            if engulfs and beyond and (closes[c] > opens[c] if direction == "long"
                                       else closes[c] < opens[c]):
                return c
        else:   # close_back_outside
            if (direction == "long" and closes[c] > zone["proximal"]) or \
                    (direction == "short" and closes[c] < zone["proximal"]):
                return c
    return None


def _swing_arrays(df: pd.DataFrame, lookback: int, confirm: int) -> dict:
    """Confirmed fractal swings (the repo's shared implementation — the level
    appears only `lookback + confirm` bars AFTER the extreme, so reading a
    swing value at bar c can never see an unconfirmed future swing)."""
    return {
        "swing_high": I.swing_high(df, lookback=lookback, confirm=confirm).to_numpy(float),
        "swing_low": I.swing_low(df, lookback=lookback, confirm=confirm).to_numpy(float),
    }


def _structure_break(swing_high, swing_low, closes, touch_b: int, direction: str,
                     window: int, n: int) -> int | None:
    """First close beyond the most recent CONFIRMED swing in the expected
    direction (BoS continuation, or ChoCH when structure flips), within
    `window` bars of the zone touch. Swing levels at bar c are fully
    confirmed by bar c — no unconfirmed future swing point is ever used."""
    end = min(n - 1, touch_b + max(1, window))
    for c in range(touch_b, end + 1):
        if direction == "long":
            lvl = swing_high[c]
            if np.isfinite(lvl) and closes[c] > lvl:
                return c
        else:
            lvl = swing_low[c]
            if np.isfinite(lvl) and closes[c] < lvl:
                return c
    return None


def _sweep_reclaim(opens, highs, lows, closes, sw_high, sw_low, touch_b: int,
                   direction: str, zone: dict, lookback: int, reclaim_window: int,
                   n: int) -> tuple[int, int, float] | None:
    """Liquidity sweep + reclaim of an explicitly-defined level. Level
    precedence: the most recent CONFIRMED swing extreme; if none is
    available yet, the trailing N-bar extreme:
      demand: a bar's low trades STRICTLY below the level (sweep); a later
              bar CLOSES back above it (reclaim) within the window.
      supply: mirrored above.
    Returns (sweep_index, reclaim_index, level) — recorded separately."""
    level = None
    arr = sw_low if direction == "long" else sw_high
    start = min(touch_b, n - 1)
    for c in range(start, max(-1, start - lookback), -1):
        if np.isfinite(arr[c]):
            level = float(arr[c])
            break
        if start - c >= lookback:
            break
    if level is None:
        lo0 = max(0, touch_b - lookback + 1)
        seg = slice(lo0, touch_b + 1)
        level = float(np.min(lows[seg])) if direction == "long" else float(np.max(highs[seg]))
    sweep_i = None
    scan_end = min(n - 1, touch_b + max(1, lookback))
    for s in range(touch_b, scan_end + 1):
        if (direction == "long" and lows[s] < level) or \
                (direction == "short" and highs[s] > level):
            sweep_i = s
            break
    if sweep_i is None:
        return None
    for r in range(sweep_i, min(n - 1, sweep_i + max(1, reclaim_window)) + 1):
        if (direction == "long" and closes[r] > level) or \
                (direction == "short" and closes[r] < level):
            return sweep_i, r, level
    return None


def _simulate_trade(hi: np.ndarray, lo: np.ndarray, cl: np.ndarray, n: int,
                    entry_i: int, side: str, stop_px: float, cfg: dict,
                    atr: np.ndarray, entry_px: float,
                    targets: list[dict] | None = None):
    """Exit engine. Runs from the FILL bar (inclusive) — a stop hit on the
    fill bar itself is legitimate conservative handling (post-fill intrabar
    ordering is unknown). Same-bar stop/target contest → STOP wins.
    Returns (exit_i, exit_px, exit_reason, partials_done).

    targets: optional ABSOLUTE price levels {"px", "kind"} (zone/swing
             targets); fixed-R targets come from cfg["targets_R"].
    Supports: partial TP, break-even (after R or after a partial), ATR
    trailing stop (updated from the PREVIOUS bar — causal), max holding
    period, session-close exit."""
    stop_dist = abs(entry_px - stop_px)
    fixed_R = [float(x) for x in (cfg.get("targets_R") or []) if float(x) > 0]
    extra_t = sorted(targets or [], key=lambda t: t["px"])
    partial_R = float(cfg.get("partial_tp_R", 0.0) or 0.0)
    partial_frac = float(cfg.get("partial_fraction", 0.5))
    be_R = float(cfg.get("break_even_R", 0.0) or 0.0)
    trail = float(cfg.get("trailing_atr_mult", 0.0) or 0.0)
    move = 1.0 if side == "long" else -1.0
    partials_done: list[tuple[float, float]] = []
    stop = float(stop_px)
    last = min(n - 1, entry_i + max(1, int(cfg.get("max_hold_bars", 96))))
    be_armed = False
    for m in range(entry_i, last + 1):
        if m > entry_i:
            # stop updates use only data through bar m−1 (causal)
            if be_R > 0 and stop_dist > 0 and not be_armed:
                if (side == "long" and hi[m - 1] >= entry_px + move * be_R * stop_dist) \
                        or (side == "short" and lo[m - 1] <= entry_px + move * be_R * stop_dist):
                    stop = entry_px
                    be_armed = True
            if trail > 0 and np.isfinite(atr[m - 1]) and atr[m - 1] > 0:
                stop = (max(stop, cl[m - 1] - trail * atr[m - 1]) if side == "long"
                        else min(stop, cl[m - 1] + trail * atr[m - 1]))
        # stop first — conservative when intrabar ordering is unknown
        hit_stop = lo[m] <= stop if side == "long" else hi[m] >= stop
        if hit_stop:
            if abs(stop - entry_px) <= 1e-12 and (be_armed or partials_done):
                reason = "break_even_stop"
            elif trail > 0 and abs(stop - stop_px) > 1e-12:
                reason = "trailing_stop"
            else:
                reason = "stop"
            return m, stop, reason, partials_done
        if partial_R > 0 and not partials_done and stop_dist > 0:
            ppx = entry_px + move * partial_R * stop_dist
            if (side == "long" and hi[m] >= ppx) or (side == "short" and lo[m] <= ppx):
                partials_done.append((float(ppx), partial_frac))
                stop = entry_px                     # break-even after the partial
                be_armed = True
        for t in extra_t:                           # zone / swing targets first
            px = t["px"]
            if (side == "long" and hi[m] >= px) or (side == "short" and lo[m] <= px):
                return m, px, "zone_target" if t.get("kind") == "zone" else "swing_target", partials_done
        for tp in sorted(fixed_R):
            tpx = entry_px + move * tp * stop_dist
            if (side == "long" and hi[m] >= tpx) or (side == "short" and lo[m] <= tpx):
                reason = f"target_{tp:g}R" if not partials_done else f"partial_then_target_{tp:g}R"
                return m, tpx, reason, partials_done
    return last, float(cl[last]), "max_hold", partials_done


# ── HTF trend context ─────────────────────────────────────────────────────────

def _htf_trend_array(htf: pd.DataFrame, mode: str, cfg: dict) -> np.ndarray:
    """Boolean per-HTF-bar decision array (causal): whether a LONG-aligned
    setup is allowed on this HTF bar completion. Short sides mirror it."""
    ema_part = "ema" in mode
    struct_part = "structure" in mode
    counter = "counter" in mode
    allowed = None
    if ema_part:
        ema = I.ema(htf, int(cfg.get("htf_ema_period", 20)))
        up = (htf["close"] > ema).to_numpy()
        up = ~up if counter else up
        allowed = up
    if struct_part:
        sw = _swing_arrays(htf, lookback=max(2, int(cfg.get("structure_swing_lookback", 3))),
                           confirm=2)
        sl = sw["swing_low"]
        up = np.zeros(len(htf), dtype=bool)
        prev = np.nan
        for k in range(1, len(htf)):
            if np.isfinite(sl[k]) and np.isfinite(prev):
                up[k] = sl[k] > prev
            if np.isfinite(sl[k]):
                prev = sl[k]
        up = ~up if counter else up
        allowed = up if allowed is None else (allowed & up)
    if allowed is None:
        allowed = np.ones(len(htf), dtype=bool)
    return allowed
