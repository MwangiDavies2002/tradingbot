"""bench_lab.py — stage-level profiler for the research lab engine.

Instruments (wraps, does not modify) the lab pipeline's functions, then runs
SVC.execute_experiment end-to-end for a requested family and candle count.
Emits per-stage timings, call counts, indicator-computation counts, historical
scan counts, peak memory, and JSON output for the size-sweep runner.

Usage:
    python bench_lab.py --family supply_demand --n 10000 [--profile] [--json OUT]
    python bench_lab.py --family mean_reversion --n 10000
"""
from __future__ import annotations

import argparse
import cProfile
import ctypes
import json
import pstats
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import numpy as np  # noqa: E402

from app.quant.lab import conditions as C  # noqa: E402
from app.quant.lab import families as F  # noqa: E402
from app.quant.lab import indicators as I  # noqa: E402
from app.quant.lab import service as SVC  # noqa: E402
from app.quant.lab import simulation as SIM  # noqa: E402
from app.quant.lab import stats as S  # noqa: E402
from app.quant.lab import supply_demand as SD  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_data import make_m1_candles  # noqa: E402

# ── instrumentation ───────────────────────────────────────────────────────────

TIMES: dict[str, float] = {}
CALLS: dict[str, int] = {}
_IND_CALLS: list[tuple[str, int]] = []
_SCAN_STATS = {"scans": 0, "elements": 0}
_SIM_TRADE_BARS = {"calls": 0, "bars": 0}


def timed(name, fn):
    def wrapper(*args, **kwargs):
        t0 = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            TIMES[name] = TIMES.get(name, 0.0) + time.perf_counter() - t0
            CALLS[name] = CALLS.get(name, 0) + 1
    wrapper.__name__ = fn.__name__
    wrapper.__wrapped__ = fn
    return wrapper


def peak_rss_mb() -> float:
    """Peak working set (Windows) in MB."""
    psapi = ctypes.windll.psapi
    k32 = ctypes.windll.kernel32

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    h = k32.GetCurrentProcess()
    if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), ctypes.sizeof(pmc)):
        return pmc.PeakWorkingSetSize / (1024 * 1024)
    return -1.0


def instrument():
    """Monkeypatch timed wrappers around pipeline functions (counters only —
    the wrapped logic, and therefore results, is untouched)."""
    SIM.prepare_frame = timed("1_prepare_frame", SIM.prepare_frame)
    SD.prepare_frame = SIM.prepare_frame
    SD.aggregate = timed("2.aggregate_to_tfs", SD.aggregate)
    SD.detect_zones = timed("3.detect_zones", SD.detect_zones)
    SD.classify_zone_touches = timed("4.classify_zone_touches", SD.classify_zone_touches)
    SD.run_variant = timed("5.run_variant_rows", SD.run_variant)
    SD.zone_census = timed("6.zone_census", SD.zone_census)
    SIM.simulate_variant = timed("5.simulate_variant", SIM.simulate_variant)
    SIM.summarize_trades = timed("6.summarize_trades", SIM.summarize_trades)
    S.cohort_metrics = timed("7.cohort_metrics", S.cohort_metrics)
    S.block_bootstrap_mean_ci = timed("8.block_bootstrap", S.block_bootstrap_mean_ci)
    C.evaluate = timed("4b.condition_evaluate", C.evaluate)

    I.compute_series = timed("2b.indicator_compute_total", I.compute_series)
    _orig_cs = I.compute_series.__wrapped__

    def counting_compute_series(name, df, params=None):
        _IND_CALLS.append((name, 1))
        return _orig_cs(name, df, params or {})
    I.compute_series = counting_compute_series  # type: ignore

    # direct indicator calls made outside compute_series (repeat-per-row work)
    for nm, fn in (("I.atr", I.atr), ("I.session_vwap", I.session_vwap),
                   ("I.previous_day_high", I.previous_day_high),
                   ("I.previous_day_low", I.previous_day_low),
                   ("I.swing_high", I.swing_high), ("I.swing_low", I.swing_low)):
        setattr(I, nm.split(".")[1], timed(f"2c.{nm}_direct", fn))

    # historical-scan counters: _session_eod_index / _last_index_of_date
    orig_eod, orig_lid = SIM._session_eod_index, SIM._last_index_of_date

    def eod_index(dates, mods, j, eod_min):
        _SCAN_STATS["scans"] += 1
        _SCAN_STATS["elements"] += int((dates == dates[j]).sum())
        return orig_eod(dates, mods, j, eod_min)
    SIM._session_eod_index = eod_index

    def last_idx(dates, d, before=None):
        _SCAN_STATS["scans"] += 1
        _SCAN_STATS["elements"] += int((dates == d).sum())
        return orig_lid(dates, d, before)
    SIM._last_index_of_date = last_idx

    # trade-simulation inner loop cost (bars walked per trade)
    orig_sim = SD._simulate_trade

    def sim_trade(hi, lo, cl, n, entry_i, side, stop_px, cfg, atr, entry_px,
                  targets=None):
        _SIM_TRADE_BARS["calls"] += 1
        hold = min(n - 1, entry_i + max(1, int(cfg.get("max_hold_bars", 96))))
        _SIM_TRADE_BARS["bars"] += int(hold - entry_i + 1)
        return orig_sim(hi, lo, cl, n, entry_i, side, stop_px, cfg, atr,
                        entry_px, targets=targets)
    SD._simulate_trade = sim_trade


# ── configs ───────────────────────────────────────────────────────────────────

def sd_config() -> dict:
    cfg = dict(SD.SD_DEFAULT)
    # include the LTF-zone + all four entry models so the full comparison grid
    # (the lab's default controlled-comparisons experiment) is exercised
    return cfg


from app.quant.lab.mean_reversion_templates import ZSCORE_DEFAULT  # noqa: E402


def mr_config() -> dict:
    cfg = dict(ZSCORE_DEFAULT)
    cfg["name"] = "bench mr"
    return cfg


# ── runner ────────────────────────────────────────────────────────────────────

def run(family: str, n: int, do_profile: bool, bootstrap: bool | None,
        repetitions: int) -> dict:
    records = make_m1_candles(n)
    cfg = sd_config() if family == "supply_demand" else mr_config()
    if bootstrap is not None:
        cfg.setdefault("bootstrap", {})
        cfg["bootstrap"] = {**cfg.get("bootstrap", {}), "enabled": bootstrap}
    native_tf = 60
    desc = {"dataset_id": "bench", "name": f"bench_{n}", "symbol": "GER40",
            "timeframe": 60, "timeframe_label": "1M", "provider": "synthetic",
            "price_type": "bid", "span_days": (records[-1][0] - records[0][0]) / 86400.0,
            "source_filename": "bench"}
    instrument()

    times = []
    peak0 = peak_rss_mb()
    out = None
    for rep in range(repetitions):
        TIMES.clear(); CALLS.clear(); _IND_CALLS.clear()
        _SCAN_STATS.update(scans=0, elements=0)
        _SIM_TRADE_BARS.update(calls=0, bars=0)
        t0 = time.perf_counter()
        if do_profile and rep == repetitions - 1:
            pr = cProfile.Profile()
            results = pr.runcall(SVC.execute_experiment, cfg, records, native_tf, desc)
            pr.dump_stats(str(BACKEND / "data" / "bench" / "lab" /
                              f"profile_{family}_{n}_{rep}.prof"))
        else:
            results = SVC.execute_experiment(cfg, records, native_tf, desc)
        times.append(time.perf_counter() - t0)

    stages = {k: {"seconds": round(v, 4), "calls": CALLS.get(k, 0)}
              for k, v in sorted(TIMES.items(), key=lambda kv: -kv[1])}
    ind_counts: dict[str, int] = {}
    for name, _ in _IND_CALLS:
        ind_counts[name] = ind_counts.get(name, 0) + 1

    res = {
        "family": family, "n": n,
        "total_runtime_s": round(min(times), 4),
        "runtimes_s": [round(t, 4) for t in times],
        "peak_rss_mb": round(peak_rss_mb(), 1),
        "unique_bars": len(results.get("dataset", {}).get("unique_bars", 0) and []) or
                       (results.get("dataset") or {}).get("unique_bars"),
        "duplicates_removed": (results.get("dataset") or {}).get("duplicates_removed") if
                              (results.get("dataset") or {}).get("duplicates_removed") is not None
                              else (results.get("data_quality") or {}).get("duplicates_removed"),
        "variant_rows": len(results.get("variants", [])),
        "n_trades_last_variant": (results.get("variants") or [{}])[0].get("trades_n"),
        "zones_summary_total": (results.get("zones_summary") or {}).get("total"),
        "indicator_computations": ind_counts,
        "indicator_compute_calls": sum(ind_counts.values()),
        "eod_day_scans": _SCAN_STATS,
        "trade_sim_bar_walks": _SIM_TRADE_BARS,
        "stages": stages,
    }

    if do_profile:
        prof_path = BACKEND / "data" / "bench" / "lab" / f"profile_{family}_{n}.prof"
        st = pstats.Stats(pr)
        top = [(k, v) for k, v in sorted(st.stats.items(),
               key=lambda kv: -kv[1][3])[:30]]
        res["profile_top_tottime"] = [
            {"func": f"{p[0].split('app')[-1]}:{p[1]}({p[2]})",
             "tottime_s": round(v[2], 4), "cumtime_s": round(v[3], 4),
             "calls": v[1], "primitive_calls": v[0]} for p, v in top]
    return results, res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", default="supply_demand")
    ap.add_argument("--n", type=int, default=10000)
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--bootstrap", choices=["on", "off"], default=None)
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    results, res = run(args.family, args.n, args.profile,
                       None if args.bootstrap is None else args.bootstrap == "on",
                       args.reps)
    print(json.dumps(res, indent=1, default=str))
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=1, default=str),
                                   encoding="utf-8")


if __name__ == "__main__":
    main()
