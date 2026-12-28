"""Experiment 004 post-run analysis: tail-risk, bootstrap, cohorts, 2025 autopsy,
fixed-dollar-risk sizing. Reads results.json of the Exp004 run, writes
exp004_analysis.json next to it. Deterministic (seeded)."""
import json, sys, numpy as np, pandas as pd
sys.path.insert(0, r"C:\Users\win\Desktop\mean-reversion-bot_2\mean-reversion-bot\backend")
from app.quant.lab.usd_accounting import fixed_risk_sizing

RUN = r"C:\Users\win\Desktop\mean-reversion-bot_2\mean-reversion-bot\backend\data\bench\lab\runs\lab_XAUUSD_20261228_150703_290e4f"
r = json.load(open(RUN + r"\results.json"))


def ledger_df(v):
    return pd.DataFrame(v["usd_accounting"]["ledger"]).sort_values("entry_ts").reset_index(drop=True)


def acct(led, lots=1.0, capital=10000.0):
    nets = led["net_usd_per_lot"].to_numpy() * lots
    eq = np.cumsum(nets)
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    mdd = float(dd.max())
    wins = nets[nets > 0]
    losses = nets[nets < 0]
    return {
        "n": int(len(nets)), "net_usd": float(nets.sum()),
        "expectancy_usd": float(nets.mean()) if len(nets) else None,
        "gross_profit_usd": float(wins.sum()), "gross_loss_usd": float(losses.sum()),
        "profit_factor": float(wins.sum() / -losses.sum()) if losses.sum() < 0 else None,
        "max_drawdown_usd": mdd,
        "max_dd_pct_of_peak": float(mdd / max(peak.max(), 1e-9)),
        "max_dd_pct_of_10k": float(mdd / capital),
        "recovery_factor": float(nets.sum() / mdd) if mdd > 0 else None,
        "final_equity_10k": float(capital + nets.sum()),
    }


def costs_scaled(led, mult):
    led = led.copy()
    led["net_usd_per_lot"] = led["net_usd_per_lot"] \
        - led["spread_cost_usd_per_lot"] * (mult - 1.0) \
        - led["slippage_cost_usd_per_lot"] * (mult - 1.0)
    return led


def drop_top(led, k):
    led = led.copy()
    return led.drop(led.nlargest(k, "net_usd_per_lot").index)


def reduce_target_hits(led, frac):
    """Pessimistic approximation: demote the lowest-gross-R target-hit trades
    to a full stop-loss (-1R gross, same costs) until the target-hit count
    falls by frac. Lower bound on what losing that share of target hits costs."""
    led = led.copy()
    is_t = led["exit_reason"].astype(str).str.startswith("target")
    n_t = int(is_t.sum())
    n_demote = int(round(n_t * frac))
    if n_demote == 0:
        return led
    for i in led[is_t].nsmallest(n_demote, "gross_R").index:
        led.at[i, "net_usd_per_lot"] = (
            -1.0 * float(led.at[i, "initial_risk_usd_per_lot"])
            - float(led.at[i, "spread_cost_usd_per_lot"])
            - float(led.at[i, "slippage_cost_usd_per_lot"]))
        led.at[i, "exit_reason"] = "stop(demoted)"
    return led


def block_boot_ci(r_vals, n_boot=2000, block=10, seed=4321):
    rng = np.random.default_rng(seed)
    r_vals = np.asarray(r_vals, float)
    n = len(r_vals)
    means = np.empty(n_boot)
    nb = int(np.ceil(n / block))
    for b in range(n_boot):
        starts = rng.integers(0, n, size=nb)
        idx = ((starts[:, None] + np.arange(block)[None, :]) % n).ravel()[:n]
        means[b] = r_vals[idx].mean()
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": float(r_vals.mean()), "ci95": [float(lo), float(hi)],
            "p_negative": float((means < 0).mean()), "n": n, "n_boot": n_boot,
            "block": block, "seed": seed}


def cohort_labels(led, span_start, span_end, embargo_days=1):
    ts = pd.to_datetime(led["entry_ts"], utc=True)
    total = (span_end - span_start).total_seconds()
    frac = (ts - span_start).dt.total_seconds() / total
    lab = pd.Series("dev", index=led.index)
    lab[frac >= 0.5] = "val"
    lab[frac >= 0.75] = "oos"
    b1 = span_start + pd.Timedelta(seconds=total * 0.5)
    b2 = span_start + pd.Timedelta(seconds=total * 0.75)
    drop = (((frac >= 0.5) & (ts < b1 + pd.Timedelta(days=embargo_days)))
            | ((frac >= 0.75) & (ts < b2 + pd.Timedelta(days=embargo_days))))
    return lab, drop


span_start = pd.Timestamp("2024-12-01 23:00:00+00:00")
span_end = pd.Timestamp("2026-11-22 23:59:00+00:00")

out = {"run_id": "lab_XAUUSD_20261228_150703_290e4f", "variants": {}}
for v in r["variants"]:
    key = v["key"]
    led = ledger_df(v)
    led["net_R"] = led["gross_R"] - (
        led["spread_cost_usd_per_lot"] + led["slippage_cost_usd_per_lot"]) \
        / led["initial_risk_usd_per_lot"]
    entry = {}
    for k in (1, 5, 10):
        entry[f"drop_top{k}"] = acct(drop_top(led, k))
    for f in (0.10, 0.20, 0.30):
        entry[f"target_hits_down_{int(f * 100)}pct"] = acct(reduce_target_hits(led, f))
    for mult in (1.5, 2.0):
        entry[f"costs_x{mult:g}"] = acct(costs_scaled(led, mult))
    lab, drop = cohort_labels(led, span_start, span_end)
    oos_R = led.loc[(lab == "oos") & (~drop), "net_R"].to_numpy()
    entry["bootstrap_oos"] = block_boot_ci(oos_R)
    entry["bootstrap_full"] = block_boot_ci(led["net_R"].to_numpy())
    entry["cohorts_usd"] = {c: acct(led[(lab == c) & (~drop)])
                            for c in ("dev", "val", "oos")}
    yr = led.copy()
    yr["year"] = pd.to_datetime(yr["entry_ts"], utc=True).dt.year
    entry["by_year"] = {str(y): acct(g.reset_index(drop=True))
                        for y, g in yr.groupby("year")}
    m25 = led[pd.to_datetime(led["entry_ts"], utc=True).dt.year == 2025]
    entry["y2025"] = {
        "n": int(len(m25)), "net_usd": float(m25["net_usd_per_lot"].sum()),
        "stop_freq": float((m25["exit_reason"] == "stop").mean()) if len(m25) else None,
        "target_freq": float(m25["exit_reason"].astype(str).str.startswith("target").mean()) if len(m25) else None,
        "avg_stop_dist_usd_per_lot": float(m25["initial_risk_usd_per_lot"].mean()) if len(m25) else None,
    }
    entry["exit_mix"] = led["exit_reason"].value_counts().to_dict()
    entry["fixed_risk_sizing"] = fixed_risk_sizing(
        v["usd_accounting"]["ledger"], ruin_sims=2000, ruin_seed=4321)
    net_usd = float(led["net_usd_per_lot"].sum())
    sum_r_usd = float((led["net_R"] * led["initial_risk_usd_per_lot"]).sum())
    entry["reconciliation"] = {
        "net_usd_per_lot": net_usd,
        "sum_net_R_times_initial_risk_usd": sum_r_usd,
        "abs_diff_usd": abs(net_usd - sum_r_usd),
        "note": "net_usd == sum(net_R * initial_risk_usd) by construction; "
                "equality confirms R and USD describe the same ledger",
    }
    out["variants"][key] = entry

led0 = ledger_df(r["variants"][0])
out["pip_conversion_check"] = {
    "implied_pip_size": (led0["price_move"] / led0["pip_movement"]).round(9).unique().tolist(),
    "expected": 0.1}
out["data_quality"] = r.get("data_quality")
out["dataset"] = r.get("dataset")

with open(RUN + r"\exp004_analysis.json", "w") as f:
    json.dump(out, f, indent=1, default=str)
print("written")
for k, e in out["variants"].items():
    print(k, "| OOS boot mean", round(e["bootstrap_oos"]["mean"], 3),
          "CI", [round(x, 3) for x in e["bootstrap_oos"]["ci95"]],
          "P(neg)", round(e["bootstrap_oos"]["p_negative"], 4))
    print("   cohorts:", {c: round(e["cohorts_usd"][c]["net_usd"], 1) for c in ("dev", "val", "oos")})
    print("   by_year:", {y: round(a["net_usd"], 1) for y, a in e["by_year"].items()})
    print("   drop_top1/5/10:", [round(e[f"drop_top{k}"]["net_usd"], 1) for k in (1, 5, 10)])
    print("   th-10/20/30:", [round(e[f"target_hits_down_{p}pct"]["net_usd"], 1) for p in (10, 20, 30)])
    print("   costs x1.5/x2:", round(e["costs_x1.5"]["net_usd"], 1), round(e["costs_x2"]["net_usd"], 1))
    print("   recon diff:", round(e["reconciliation"]["abs_diff_usd"], 6))
    print("   y2025:", {k2: (round(x, 4) if isinstance(x, float) else x) for k2, x in e["y2025"].items()})
    for rk, s in e["fixed_risk_sizing"]["scenarios"].items():
        print(f"   {rk}: lots~{s['avg_lots_per_trade']:.3f} exp ${s['expectancy_usd_per_trade']:.2f} "
              f"expR {s['expectancy_R']:.3f} PF {s['profit_factor'] and round(s['profit_factor'],2)} "
              f"DD ${s['max_drawdown_usd']:.0f} ({s['max_drawdown_pct_of_peak_equity'] and round(s['max_drawdown_pct_of_peak_equity']*100,1)}%) "
              f"ruin {s['risk_of_ruin_estimate']['probability']}")
