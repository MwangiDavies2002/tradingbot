"""Experiment 005 runner.

Builds a new, uniquely-identified run row (never touches Experiments 001-004
or any live trading state), assembles event records with reactions and
cross-asset confirmations, executes the frozen trading simulation, computes
statistics with multiple-comparison correction, and persists everything.

Models:
  A = CPI-only, B = FOMC-only, C = NFP-only, D = CPI + FOMC + NFP combined.

Honest-data handling: NFP has no verifiable historical consensus, so Model C
runs with zero surprise-eligible events and is reported as Insufficient
data. Model D combines whatever families have eligible events (currently A
plus the FOMC decision-direction events).
"""

import json
from datetime import date, datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.cross_asset_macro.models.models import (
    Exp005Run, Exp005EventRecord, Exp005Trade, MacroObservation,
)
from app.database.sync_session import SyncSessionLocal

from . import classification as clf
from . import config as cfg
from . import surprise as sup
from . import alignment as align
from . import confirmation as conf
from . import simulation as sim
from . import statistics as stats
from . import data_import as di


def _split_for(ts: datetime) -> Optional[str]:
    for name, (start, end) in cfg.SPLITS.items():
        if date.fromisoformat(start) <= ts.date() <= date.fromisoformat(end):
            return name
    return None


class Exp005Runner:
    def __init__(self, db: Optional[Session] = None):
        self.db = db or SyncSessionLocal()
        self._owns_db = db is None

    # ── event assembly ────────────────────────────────────────────────────
    def _cpi_events(self) -> List[Dict]:
        rows = self.db.query(MacroObservation).filter(
            MacroObservation.event_id == 1  # US CPI (headline YoY)
        ).order_by(MacroObservation.release_date).all()
        out = []
        for r in rows:
            s = sup.raw_surprise(r.actual, r.forecast)
            out.append({
                "family": "CPI",
                "component": "CPI_HEADLINE_YOY",
                "scheduled_ts": r.release_date.replace(tzinfo=None) if r.release_date.tzinfo else r.release_date,
                "actual_ts": None,  # release timestamp precision not available in source CSV
                "actual": r.actual,
                "consensus": r.forecast,
                "previous": r.previous,
                "revised": None,     # revision field not present in source; limitation
                "surprise": s,
                "consensus_source": di.CONSENSUS_SOURCE_CPI,
            })
        stds = sup.standardized_surprises([e["surprise"] for e in out])
        for e, std in zip(out, stds):
            e["surprise_std"] = std
        return out

    def _fomc_events(self) -> List[Dict]:
        out = []
        for row in di.load_fomc_schedule():
            out.append({
                "family": "FOMC",
                "component": "FOMC_DECISION",
                "scheduled_ts": row["decision_time_utc"],
                "actual_ts": None,
                "actual": row["change_bps"],
                "consensus": None,               # no market-implied expectation dataset
                "previous": None,
                "revised": None,
                "surprise": None,                # excluded from surprise testing
                "surprise_std": None,
                "consensus_source": None,
                "decision": row["decision"],
                "change_bps": row["change_bps"],
                "target_range_after": row["target_range_after"],
                "sep_published": row["sep_published"],
                "presser_ts": row["presser_time_utc"],
                "tone": clf.fomc_tone(row["decision"], row["change_bps"]),
            })
        return out

    def _nfp_events(self) -> List[Dict]:
        # No verifiable historical consensus reachable -> zero eligible events.
        return []

    # ── market data + reactions ───────────────────────────────────────────
    def _enrich(self, events: List[Dict], daily: Dict[str, Dict]) -> List[Dict]:
        gold_cache: Dict[date, Dict] = {}
        silver_cache: Dict[date, Dict] = {}

        def get_gold(ts: datetime):
            d = ts.date()
            if d not in gold_cache:
                gold_cache[d] = di.load_gold_m1_window(ts)
            return gold_cache[d]

        def get_silver(ts: datetime):
            d = ts.date()
            if d not in silver_cache:
                silver_cache[d] = di.load_silver_m1_window(ts)
            return silver_cache[d]

        for e in events:
            ts = e["scheduled_ts"]
            gold = get_gold(ts)
            if gold:
                e["reaction"] = align.compute_reaction(gold, ts)
            else:
                e["reaction"] = {"ref_price": None, "ref_status": "no_market_data_window"}
                for w in cfg.HORIZONS_MIN:
                    e["reaction"][f"return_{w}m"] = None

            silver = get_silver(ts)
            direction = self._direction(e)
            e["confirmation"] = {
                "pre_silver_60m": conf.pre_silver_signal(silver, ts) if silver else None,
                "pre_us2y_daily": conf.pre_daily_signal(daily["DGS2"], ts) if daily.get("DGS2") else None,
                "pre_us10y_daily": conf.pre_daily_signal(daily["DGS10"], ts) if daily.get("DGS10") else None,
                "pre_dxy_daily": conf.pre_daily_signal(daily["DTWEXBGS"], ts) if daily.get("DTWEXBGS") else None,
                "post_silver_15m": conf.post_silver_signal(silver, ts) if silver else None,
            }
            e["split"] = _split_for(ts)
            e["atr"] = sim.atr_pre_event(gold, ts) if gold else None
            e["stop_distance"] = sim.stop_distance(gold, ts) if gold else None
        return events

    def _direction(self, e: Dict) -> Optional[str]:
        if e["family"] == "FOMC":
            return cfg.DIRECTION_RULES["FOMC"](e.get("decision"))
        if e["surprise"] is None:
            return None
        return cfg.DIRECTION_RULES[e["family"]](e["surprise"])

    # ── simulation ────────────────────────────────────────────────────────
    def _run_model(self, model: str, events: List[Dict], gold_by_ts: Dict) -> Dict:
        """model: 'A' | 'B' | 'C' | 'D'"""
        if model == "D":
            use = [e for e in events if e["family"] in ("CPI", "FOMC")]
        else:
            fam = {"A": "CPI", "B": "FOMC", "C": "NFP"}[model]
            use = [e for e in events if e["family"] == fam]

        eligible = [e for e in use if e.get("reaction", {}).get("ref_price") is not None
                    and (self._direction(e) is not None or e["family"] == "FOMC")]
        # FOMC with no surprise data: only the decision-direction hypothesis
        # is testable (HOLD = no trade). Surprise-magnitude testing excluded.

        results = {"model": model, "eligible_events": 0, "variants": {}}
        trades_all = []
        for variant in cfg.ENTRY_VARIANTS:
            for r in cfg.R_MULTIPLES:
                key = f"{variant}_R{r}"
                trades = []
                correct = []
                for e in use:
                    direction = self._direction(e)
                    gold = gold_by_ts.get(e["scheduled_ts"].isoformat())
                    if direction is None or gold is None:
                        reason = ("zero_surprise_no_signal" if e.get("surprise") == 0
                                  else "no_direction_or_data")
                        trades.append({"no_trade": True, "reason": reason, "event": e["component"],
                                       "ts": e["scheduled_ts"].isoformat(), "model": model,
                                       "entry_variant": variant, "r_multiple": r, "split": e["split"]})
                        continue
                    if e["family"] == "FOMC" and e.get("surprise") is None and direction is None:
                        trades.append({"no_trade": True, "reason": "hold_decision", "event": e["component"],
                                       "ts": e["scheduled_ts"].isoformat(), "model": model,
                                       "entry_variant": variant, "r_multiple": r, "split": e["split"]})
                        continue
                    stop_dist = e.get("stop_distance")
                    if stop_dist is None:
                        trades.append({"no_trade": True, "reason": "no_stop_distance", "event": e["component"],
                                       "ts": e["scheduled_ts"].isoformat(), "model": model,
                                       "entry_variant": variant, "r_multiple": r, "split": e["split"]})
                        continue
                    silver = e.get("_silver_m1")
                    trade = sim.simulate_trade(gold, e["scheduled_ts"], direction, variant, stop_dist, r, silver)
                    if trade is None:
                        trade = {"no_trade": True,
                                 "reason": "no_silver_confirmation" if variant == "confirm_15m" else "no_entry_candle",
                                 "event": e["component"],
                                 "ts": e["scheduled_ts"].isoformat(), "model": model,
                                 "entry_variant": variant, "r_multiple": r, "split": e["split"]}
                    else:
                        trade.update({"model": model, "entry_variant": variant, "r_multiple": r,
                                      "ts": e["scheduled_ts"].isoformat(), "event": e["component"],
                                      "split": e["split"]})
                        if not trade.get("no_trade"):
                            # Directional accuracy: did the hypothesis direction
                            # match the realised 60m move sign?
                            ret60 = e["reaction"].get("return_60m")
                            if ret60 is not None:
                                correct.append((ret60 > 0) == (direction == "long"))
                    trades.append(trade)
                closed = [t for t in trades if not t.get("no_trade")]
                by_split = {}
                for sp in ("development", "validation", "test"):
                    sc = [t for t in closed if t.get("split") == sp]
                    scorr = []
                    for t in sc:
                        ev_ts = t["ts"]
                        ret60 = next((e["reaction"].get("return_60m") for e in use
                                      if e["scheduled_ts"].isoformat() == ev_ts), None)
                        if ret60 is not None:
                            scorr.append((ret60 > 0) == (t.get("direction") == "long"))
                    by_split[sp] = {
                        "simulated": stats.trade_metrics([t["net_pnl"] for t in sc]),
                        "directional": stats.accuracy_metrics(scorr) if scorr else {
                            "predictions": 0, "correct": 0, "accuracy": None,
                            "baseline": 0.5, "ci95_low": None, "ci95_high": None, "p_value": None,
                        },
                    }
                results["variants"][key] = {
                    "simulated": stats.trade_metrics([t["net_pnl"] for t in closed]),
                    "directional": stats.accuracy_metrics(correct) if correct else {
                        "predictions": 0, "correct": 0, "accuracy": None,
                        "baseline": 0.5, "ci95_low": None, "ci95_high": None, "p_value": None,
                    },
                    "by_split": by_split,
                }
                trades_all.extend(trades)
        results["eligible_events"] = len([e for e in use if e.get("reaction", {}).get("ref_price") is not None])
        results["trades"] = trades_all
        return results

    # ── orchestration ─────────────────────────────────────────────────────
    def run(self, title: str = "Experiment 005: Multi-Event Macro Research (CPI vs FOMC vs NFP)") -> Dict:
        run = Exp005Run(
            exp_id=cfg.EXP_ID, code_version=cfg.CODE_VERSION, title=title,
            status="RUNNING", config_json=cfg.as_dict(),
            provenance_json=di.provenance(),
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        try:
            daily = {n: di.load_fred_series(n) for n in ("DGS2", "DGS10", "DTWEXBGS")}
            events = self._cpi_events() + self._fomc_events() + self._nfp_events()
            events = self._enrich(events, daily)

            gold_by_ts = {}
            for e in events:
                gold = di.load_gold_m1_window(e["scheduled_ts"])
                if gold:
                    gold_by_ts[e["scheduled_ts"].isoformat()] = gold
                if e["family"] == "FOMC":
                    e["_silver_m1"] = di.load_silver_m1_window(e["scheduled_ts"])
                else:
                    e["_silver_m1"] = di.load_silver_m1_window(e["scheduled_ts"])

            records = []
            for e in events:
                eligible, reason = sup.surprise_eligible(e["actual"], e["consensus"], e["consensus_source"])
                rec = Exp005EventRecord(
                    run_id=run.id, event_family=e["family"], component=e["component"],
                    scheduled_ts=e["scheduled_ts"], actual_ts=e.get("actual_ts"),
                    actual=e["actual"], consensus=e["consensus"], previous=e["previous"],
                    revised=e["revised"], surprise=e["surprise"], surprise_std=e["surprise_std"],
                    consensus_source=e["consensus_source"], eligible=eligible,
                    exclusion_reason=reason if not eligible else None,
                    reaction_json=self._jsonable(e["reaction"]),
                    confirmation_json=self._jsonable(e["confirmation"]),
                    split=e["split"],
                )
                records.append(rec)
                e["_record"] = rec
            self.db.add_all(records)
            self.db.commit()

            models = {m: self._run_model(m, events, gold_by_ts) for m in ("A", "B", "C", "D")}

            trade_rows = []
            for m, res in models.items():
                for t in res["trades"]:
                    ev = next(e for e in events if e["component"] == t.get("event") and e["scheduled_ts"].isoformat() == t["ts"])
                    trade_rows.append(Exp005Trade(
                        run_id=run.id, event_id=ev["_record"].id, model=m,
                        entry_variant=t["entry_variant"], r_multiple=t["r_multiple"],
                        direction=t.get("direction"), no_trade=bool(t.get("no_trade")),
                        no_trade_reason=t.get("reason"),
                        entry_ts=datetime.fromisoformat(t["entry_ts"]) if t.get("entry_ts") else None,
                        entry_price=t.get("entry_price"), exit_ts=datetime.fromisoformat(t["exit_ts"]) if t.get("exit_ts") else None,
                        exit_price=t.get("exit_price"), exit_reason=t.get("exit_reason"),
                        stop_price=t.get("stop_price"), target_price=t.get("target_price"),
                        lots=t.get("lots"), gross_pnl=t.get("gross_pnl"), net_pnl=t.get("net_pnl"),
                        costs_json=t.get("costs"), trade_json=self._jsonable(t), split=ev["split"],
                    ))
            self.db.add_all(trade_rows)

            # Multiple-comparison correction across the horizon x variant family
            pvals, keys = [], []
            for m, res in models.items():
                for vkey, v in res["variants"].items():
                    p = v["directional"].get("p_value")
                    if p is not None and p == p:
                        pvals.append(p)
                        keys.append(f"{m}:{vkey}")
            qvals = stats.benjamini_hochberg(pvals)
            bh = dict(zip(keys, [round(q, 4) for q in qvals]))
            for m, res in models.items():
                for vkey, v in res["variants"].items():
                    v["directional"]["q_value_bh"] = bh.get(f"{m}:{vkey}")

            summary = {
                "exp_id": cfg.EXP_ID,
                "code_version": cfg.CODE_VERSION,
                "data": {
                    "candle_source": "Local broker XAUUSD M1 candles (user's MT5 export, DB candles table; ts = candle open time, UTC)",
                    "confirmation_sources": {k: "FRED daily" for k in ("DGS2", "DGS10", "DTWEXBGS")},
                    "silver_source": "Unavailable: Dukascopy unreachable and MT5 broker returns no XAGUSD M1 history; all silver confirmation signals are None",
                    "cpi_consensus": di.CONSENSUS_SOURCE_CPI,
                    "nfp_limitation": "No verifiable historical consensus available -> excluded from surprise testing",
                    "fomc_limitation": "No market-implied expectations dataset -> surprise-magnitude testing excluded; decision-direction tested",
                    "historical_range": "2021-11-23 .. 2024-12-31 (intersection of event data and candle coverage)",
                    "splits": cfg.SPLITS,
                },
                "counts": self._counts(events),
                "models": {m: {k: v for k, v in res.items() if k != "trades"} for m, res in models.items()},
                "dollar_scenarios": {
                    m: sim.dollar_scenarios(res["variants"]["at_release_R1"]["simulated"]["net_pnl"] or 0.0,
                                            cfg.XAUUSD_SPEC)
                    for m, res in models.items()
                },
                "multiple_comparisons": "Benjamini-Hochberg across all model x variant directional tests",
                "hypothesis_direction_mapping": "frozen in config.py (CPI hot -> short gold; FOMC hike -> short, cut -> long; NFP hot -> short)",
                "limitations": [
                    "NFP excluded: no verifiable historical consensus source reachable",
                    "FOMC surprise magnitude untestable: no market-implied expectations dataset",
                    "FOMC statement/press-conference tone not classifiable (no text dataset); decision tone by documented rate rule only",
                    "CPI testable component limited to headline YoY (MoM/Core not in source data)",
                    "Silver (XAGUSD) M1 unavailable from every reachable source: silver confirmation signals are None; the 15-minute confirmation variant was still tested on daily FRED context only where applicable",
                    "US2Y/US10Y/dollar-index confirmations are daily granularity (previous trading day), not intra-hour",
                    "CPI revision field not present in source data",
                    "Scheduled vs actual release timestamps: actual stamp precision unavailable; scheduled used throughout",
                    "Intrabar SL/TP ambiguity resolved pessimistically (stop assumed first)",
                ],
                "generated_at": datetime.utcnow().isoformat(),
            }

            run.summary_json = summary
            run.status = "COMPLETED"
            run.completed_at = datetime.utcnow()
            self.db.commit()
            return {"run_id": run.id, "summary": summary}

        except Exception as exc:
            run.status = "FAILED"
            run.error_message = str(exc)[:500]
            run.completed_at = datetime.utcnow()
            self.db.commit()
            raise

    def _counts(self, events: List[Dict]) -> Dict:
        counts = {}
        for fam in ("CPI", "FOMC", "NFP"):
            fam_events = [e for e in events if e["family"] == fam]
            eligible = [e for e in fam_events if sup.surprise_eligible(e["actual"], e["consensus"], e["consensus_source"])[0]]
            with_market = [e for e in fam_events if e.get("reaction", {}).get("ref_price") is not None]
            excluded = {}
            for e in fam_events:
                r = e.get("reaction", {}).get("ref_status")
                if r and r != "ok":
                    excluded[r] = excluded.get(r, 0) + 1
                if not sup.surprise_eligible(e["actual"], e["consensus"], e["consensus_source"])[0]:
                    reason = sup.surprise_eligible(e["actual"], e["consensus"], e["consensus_source"])[1]
                    excluded[reason] = excluded.get(reason, 0) + 1
            counts[fam] = {
                "scheduled": len(fam_events),
                "surprise_eligible": len(eligible),
                "with_market_data": len(with_market),
                "excluded": excluded,
            }
        return counts

    @staticmethod
    def _jsonable(obj):
        if obj is None:
            return None
        if isinstance(obj, dict):
            return {k: Exp005Runner._jsonable(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [Exp005Runner._jsonable(v) for v in obj]
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, float) and (obj != obj or obj in (float("inf"), float("-inf"))):
            return None
        return obj


def run_experiment() -> Dict:
    runner = Exp005Runner()
    try:
        return runner.run()
    finally:
        if runner._owns_db:
            runner.db.close()
