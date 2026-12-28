"""Source loading and scenario definitions for the master $50 account rerun."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from app.quant.lab.compound_account import (
    AccountScenario, BrokerSpec, FrozenTrade, TradeLeg,
)
from app.quant.lab import simulation as SIM

DATASET_FINGERPRINT = "34920a6029b14868bcd037c155f7b90549ed255db441bf3f5c9c314396792d34"
EXPECTED_VARIANTS = {"003": 16, "004": 3, "005": 13, "006": 9, "007": 11}
RISK_PERCENTAGES = (0.005, 0.01, 0.02, 0.05)
FIXED_RISK_USD = (10.0, 25.0, 50.0, 100.0)
COST_MULTIPLIERS = (1.0, 1.5, 2.0)
WINNER_REMOVALS = (0, 1, 5, 10)
STARTING_BALANCE_USD = 50.0

LAB_SOURCES = {
    "003": "lab_XAUUSD_20261228_131125_fd3607",
    "004": "lab_XAUUSD_20261228_150703_290e4f",
}
CSV_SOURCES = {
    "005": "exp005_exit_architecture",
    "006": "exp006_fixed_tp_ladder",
    "007": "exp007_partial_profit_taking",
}


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _float(row: dict[str, Any], key: str, default: float = 0.0) -> float:
    value = row.get(key, default)
    if value is None:
        return default
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return default if not math.isfinite(value) else value


def _text(row: dict[str, Any], key: str, default: str = "") -> str:
    value = row.get(key, default)
    if value is None:
        return default
    try:
        if math.isnan(float(value)):
            return default
    except (TypeError, ValueError):
        pass
    return str(value)


def _signature(trade: FrozenTrade) -> tuple:
    return (trade.entry_ts, round(trade.entry_px, 8), trade.side,
            round(trade.stop_distance_price, 8))


def _assign_cohorts(trades: list[FrozenTrade], rows: list[dict[str, Any]],
                    config: dict[str, Any]) -> list[FrozenTrade]:
    if all(_text(row, "cohort") for row in rows):
        return trades
    dates = [_text(row, "date", trade.entry_ts[:10]) for row, trade in zip(rows, trades)]
    splits = SIM.chronological_splits(
        dates, embargo_days=int(config.get("embargo_days", 1)),
        fractions=tuple(config.get("split_fractions") or (0.5, 0.25)))
    splits = SIM.purge_boundaries(splits, int(config.get("embargo_days", 1)))
    assigned = []
    for trade, date in zip(trades, dates):
        matches = [name for name in ("dev", "val", "oos") if date in splits[name]]
        cohort = "|".join(matches) if matches else "excluded"
        assigned.append(replace(trade, cohort=cohort))
    return assigned


def _normalize_lab_variant(experiment: str, variant: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    rows = sorted(variant["usd_accounting"]["ledger"], key=lambda row: row["entry_ts"])
    trades = []
    for row in rows:
        risk = _float(row, "initial_risk_usd_per_lot")
        gross = _float(row, "gross_usd_per_lot")
        cost = sum(_float(row, key) for key in (
            "spread_cost_usd_per_lot", "slippage_cost_usd_per_lot",
            "commission_usd_per_lot", "swap_usd_per_lot"))
        net = _float(row, "net_usd_per_lot")
        if abs((gross - cost) - net) > 1e-6:
            raise ValueError(f"{experiment}/{variant['key']}: source net does not reconcile")
        stop_distance = risk / 100.0
        if _float(row, "stop_dist", 0.0) and abs(_float(row, "stop_dist") - stop_distance) > 1e-5:
            raise ValueError(f"{experiment}/{variant['key']}: stop distance mismatch")
        leg = TradeLeg(row["exit_ts"], 1.0, gross, cost, net)
        trades.append(FrozenTrade(
            experiment=experiment, variant=variant["key"], label=variant.get("label", variant["key"]),
            entry_ts=row["entry_ts"], exit_ts=row["exit_ts"], entry_px=_float(row, "entry_px"),
            side=_text(row, "side", "short").lower(), stop_distance_price=stop_distance,
            risk_per_lot=risk, cohort="", legs=(leg,), original_net_per_lot=net,
            exit_reason=_text(row, "exit_reason"), entry_date=_text(row, "date", row["entry_ts"][:10]),
        ))
    trades = _assign_cohorts(trades, rows, config)
    return {
        "experiment": experiment, "key": variant["key"], "label": variant.get("label", variant["key"]),
        "architecture": "original_lab_variant", "config": config, "trades": trades,
        "source_variant": variant,
    }


def _normalize_csv_variant(experiment: str, key: str, rows: list[dict[str, Any]],
                           config: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
    rows = sorted(rows, key=lambda row: row["entry_ts"])
    trades = []
    for row in rows:
        initial_lots = _float(row, "initial_lots", 1.0) or 1.0
        if abs(initial_lots - 1.0) > 1e-8:
            raise ValueError(f"{experiment}/{key}: expected normalized initial_lots=1")
        risk = _float(row, "initial_risk_usd_per_lot")
        stop_distance = _float(row, "stop_dist", risk / 100.0)
        if abs(stop_distance - risk / 100.0) > 1e-5:
            raise ValueError(f"{experiment}/{key}: stop distance/risk mismatch")
        gross = _float(row, "gross_usd_per_lot")
        cost = _float(row, "cost_usd_per_lot_snapshot")
        net = _float(row, "net_usd_per_lot_snapshot")
        raw_legs = _text(row, "legs_json")
        legs = []
        if raw_legs:
            for leg in json.loads(raw_legs):
                leg_gross = _float(leg, "gross_usd_per_lot")
                leg_cost = _float(leg, "cost_usd_per_lot_snapshot")
                leg_net = _float(leg, "net_usd_per_lot")
                if abs((leg_gross - leg_cost) - leg_net) > 1e-6:
                    raise ValueError(f"{experiment}/{key}: leg net does not reconcile")
                legs.append(TradeLeg(leg["exit_ts"], _float(leg, "lots", 1.0),
                                     leg_gross, leg_cost, leg_net))
        if not legs:
            if abs((gross - cost) - net) > 1e-6:
                raise ValueError(f"{experiment}/{key}: source net does not reconcile")
            legs = [TradeLeg(row["exit_ts"], 1.0, gross, cost, net)]
        elif abs(sum(leg.gross_usd for leg in legs) - gross) > 1e-5 \
                or abs(sum(leg.cost_usd for leg in legs) - cost) > 1e-5 \
                or abs(sum(leg.net_usd for leg in legs) - net) > 1e-5:
            raise ValueError(f"{experiment}/{key}: legs do not reconcile to whole trade")
        trades.append(FrozenTrade(
            experiment=experiment, variant=key,
            label=_text(row, "variant_label", key), entry_ts=row["entry_ts"], exit_ts=row["exit_ts"],
            entry_px=_float(row, "entry_px"), side=_text(row, "side", "short").lower(),
            stop_distance_price=stop_distance, risk_per_lot=risk,
            cohort=_text(row, "cohort"), legs=tuple(legs), original_net_per_lot=net,
            exit_reason=_text(row, "exit_reason"),
            entry_date=_text(row, "entry_date", row["entry_ts"][:10]),
        ))
    trades = _assign_cohorts(trades, rows, config)
    return {
        "experiment": experiment, "key": key, "label": rows[0].get("variant_label", key),
        "architecture": _text(rows[0], "architecture"), "config": config,
        "dataset": results["dataset"], "trades": trades,
    }


def load_master_sources(backend_root: Path, replay_frozen: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load and audit the five original lab-lineage experiment artifacts."""
    backend_root = Path(backend_root)
    runs = backend_root / "data/bench/lab/runs"
    experiments = backend_root / "experiments"
    sources: list[dict[str, Any]] = []
    source_metadata = {}
    for experiment, run_id in LAB_SOURCES.items():
        path = runs / run_id / "results.json"
        result = read_json(path)
        config = result["config"]
        variants = [_normalize_lab_variant(experiment, variant, config) for variant in result["variants"]]
        for variant in variants:
            variant["dataset"] = result["dataset"]
            variant["source_path"] = path
            variant["source_sha256"] = sha256(path)
        sources.extend(variants)
        source_metadata[experiment] = {
            "run_id": run_id, "results_path": str(path), "results_sha256": sha256(path),
            "config": config, "dataset": result["dataset"], "result": result,
        }
    for experiment, directory in CSV_SOURCES.items():
        source_dir = experiments / directory
        config = read_json(source_dir / "config.json")
        result = read_json(source_dir / "results.json")
        frame = pd.read_csv(source_dir / "trades/trades_all_variants.csv")
        for key, group in frame.groupby("variant", sort=False):
            variant = _normalize_csv_variant(experiment, key, group.to_dict(orient="records"), config, result)
            variant["source_path"] = source_dir / "trades/trades_all_variants.csv"
            variant["source_sha256"] = sha256(variant["source_path"])
            sources.append(variant)
        source_metadata[experiment] = {
            "directory": str(source_dir), "config": config, "dataset": result["dataset"],
            "result": result, "trades_path": str(source_dir / "trades/trades_all_variants.csv"),
            "trades_sha256": sha256(source_dir / "trades/trades_all_variants.csv"),
        }

    audit = _audit_sources(sources, source_metadata)
    if replay_frozen:
        audit["frozen_replay"] = replay_exp004_frozen_entries(backend_root, source_metadata["004"]["result"])
        if not audit["frozen_replay"]["passed"]:
            raise RuntimeError("Frozen Exp004 entry replay failed")
    if not audit["passed"]:
        raise RuntimeError(f"Master source audit failed: {audit}")
    for variant in sources:
        variant["dataset"] = source_metadata[variant["experiment"]]["dataset"]
    return sources, {"audit": audit, "metadata": source_metadata}


def _audit_sources(sources: list[dict[str, Any]], metadata: dict[str, Any]) -> dict[str, Any]:
    by_experiment: dict[str, list[dict[str, Any]]] = {key: [] for key in EXPECTED_VARIANTS}
    for variant in sources:
        by_experiment[variant["experiment"]].append(variant)
    counts = {key: len(value) for key, value in by_experiment.items()}
    count_passed = counts == EXPECTED_VARIANTS
    fingerprints = {key: value["dataset"].get("fingerprint") for key, value in metadata.items()}
    fingerprint_passed = all(value == DATASET_FINGERPRINT for value in fingerprints.values())
    control = next(v for v in by_experiment["004"] if v["key"] == "exp004_b_control")
    control_signatures = [_signature(trade) for trade in control["trades"]]
    chain = {"exp003_short_b@improved": None}
    improved = next(v for v in by_experiment["003"] if v["key"] == "exp003_short_b@improved")
    chain["exp003_short_b@improved"] = {
        "matches_exp004_control": [_signature(trade) for trade in improved["trades"]] == control_signatures,
        "trades": len(improved["trades"]),
    }
    for experiment in ("005", "006", "007"):
        chain[experiment] = {
            "all_variants_match_exp004_control": all(
                [_signature(trade) for trade in variant["trades"]] == control_signatures
                for variant in by_experiment[experiment]),
            "variants": len(by_experiment[experiment]),
            "trades_per_variant": sorted({len(variant["trades"]) for variant in by_experiment[experiment]}),
        }
    nonoverlap = {}
    for variant in sources:
        ordered = sorted(variant["trades"], key=lambda trade: trade.entry_ts)
        overlaps = sum(1 for first, second in zip(ordered, ordered[1:]) if second.entry_ts < first.exit_ts)
        nonoverlap[f"{variant['experiment']}/{variant['key']}"] = overlaps
    nonoverlap_passed = all(value == 0 for value in nonoverlap.values())
    cohort_audit = {}
    for variant in sources:
        key = f"{variant['experiment']}/{variant['key']}"
        if "source_variant" in variant:
            expected = variant["source_variant"]["cohort_summary"]["split_sizes"]
            actual = {
                cohort: len({trade.entry_date for trade in variant["trades"]
                             if cohort in trade.cohort.split("|")})
                for cohort in ("dev", "val", "oos")
            }
            cohort_audit[key] = {"expected_unique_dates": expected, "actual_unique_dates": actual,
                                 "passed": actual == expected}
        else:
            stats = metadata[variant["experiment"]]["result"].get("statistical_validation", {})
            expected = stats.get("cohorts", {}).get(variant["key"], {})
            actual = {cohort: sum(1 for trade in variant["trades"] if trade.cohort == cohort)
                      for cohort in ("dev", "val", "oos")}
            expected_counts = {cohort: expected.get(cohort, {}).get("n") for cohort in ("dev", "val", "oos")}
            cohort_audit[key] = {"expected_trade_counts": expected_counts, "actual_trade_counts": actual,
                                 "passed": actual == expected_counts}
    cohort_passed = all(item["passed"] for item in cohort_audit.values())
    passed = count_passed and fingerprint_passed and nonoverlap_passed and cohort_passed and all(
        item.get("matches_exp004_control", item.get("all_variants_match_exp004_control", False))
        for item in chain.values())
    return {
        "passed": passed, "variant_counts": counts, "expected_variant_counts": EXPECTED_VARIANTS,
        "cohort_audit": cohort_audit, "cohort_audit_passed": cohort_passed,
        "variant_count_passed": count_passed, "dataset_fingerprints": fingerprints,
        "dataset_fingerprint_passed": fingerprint_passed,
        "frozen_entry_chain": chain, "nonoverlapping_trade_pairs": nonoverlap,
        "nonoverlap_passed": nonoverlap_passed,
        "control_entry_count": len(control_signatures),
        "control_first_entry": control_signatures[0][0], "control_last_entry": control_signatures[-1][0],
        "lineage": "XAUUSD Short A/B quant-lab lineage; unrelated cross_asset_macro studies excluded",
    }


def replay_exp004_frozen_entries(backend_root: Path, exp004_result: dict[str, Any]) -> dict[str, Any]:
    from app.quant.lab import exp005_exit as E
    from app.quant.lab import families as F

    records = E.load_xauusd_records(Path(backend_root) / "data/local.db")
    config = exp004_result["config"]
    df, duplicates = SIM.prepare_frame(records, config.get("timezone", "Europe/Berlin"))
    variants, _ = F.luxalgo_variants(config, 60)
    control = next(variant for variant in variants if variant["key"] == "exp004_b_control")
    events, _, warnings = E.replay_frozen_entries(df, config, control)
    entries = E.entries_from_events(df, events, config)
    audit = E.audit_against_exp004(entries, exp004_result)
    fingerprint = E.dataset_fingerprint("XAUUSD", 60, records) if hasattr(E, "dataset_fingerprint") else None
    if fingerprint is None:
        from app.quant.lab.metadata import dataset_fingerprint
        fingerprint = dataset_fingerprint("XAUUSD", 60, records)
    return {
        "passed": bool(audit["passed"] and fingerprint == exp004_result["dataset"]["fingerprint"]),
        "entry_audit": audit, "dataset_fingerprint": fingerprint,
        "expected_fingerprint": exp004_result["dataset"]["fingerprint"],
        "bars": len(records), "duplicates_removed": int(duplicates),
        "series_warnings": warnings,
    }


def broker_specs(backend_root: Path) -> dict[str, BrokerSpec]:
    raw = read_json(Path(backend_root) / "data/bench/XAUUSD_spec.json")
    stored = BrokerSpec(
        name="stored_snapshot", contract_size=Decimal(str(raw["contract_size"])),
        volume_min=Decimal(str(raw["volume_min"])), volume_max=Decimal(str(raw["volume_max"])),
        volume_step=Decimal(str(raw["volume_step"])),
    )
    specs = {"stored_snapshot": stored}
    for leverage in (100, 200, 500):
        specs[f"assumed_leverage_{leverage}"] = BrokerSpec(
            name=f"assumed_leverage_{leverage}", contract_size=stored.contract_size,
            volume_min=stored.volume_min, volume_max=stored.volume_max, volume_step=stored.volume_step,
            leverage=Decimal(leverage), margin_call_ratio=Decimal("1"),
            stop_out_ratio=Decimal("0"),
        )
    return specs


def scenario_grid(specs: dict[str, BrokerSpec]) -> list[tuple[AccountScenario, BrokerSpec, str]]:
    """Return full primary grid plus bounded leverage sensitivity scenarios."""
    output = []
    primary = specs["stored_snapshot"]
    for risk_mode, values in (("percent", RISK_PERCENTAGES), ("fixed", FIXED_RISK_USD)):
        for value in values:
            for cost in COST_MULTIPLIERS:
                for removal in WINNER_REMOVALS:
                    scenario = AccountScenario(risk_mode, value, cost, removal, primary.name)
                    output.append((scenario, primary, "primary"))
    for name, spec in specs.items():
        if name == "stored_snapshot":
            continue
        for risk_mode, values in (("percent", RISK_PERCENTAGES), ("fixed", FIXED_RISK_USD)):
            for value in values:
                scenario = AccountScenario(risk_mode, value, 1.0, 0, name)
                output.append((scenario, spec, "leverage_sensitivity"))
    return output


def dataset_months(dataset: dict[str, Any]) -> list[str]:
    start, end = dataset["span"]
    return _months_between(start, end)


def _months_between(start: str, end: str) -> list[str]:
    from app.quant.lab.compound_account import _months_between as months
    return months(start, end)


def capital_requirements(sources: list[dict[str, Any]], specs: dict[str, BrokerSpec]) -> list[dict[str, Any]]:
    """Estimate equity needed for every signal to clear minimum-lot sizing."""
    output = []
    stored = specs["stored_snapshot"]
    for variant in sources:
        for risk_pct in RISK_PERCENTAGES:
            required = max(
                (float(stored.volume_min) * trade.risk_per_lot / risk_pct for trade in variant["trades"]),
                default=0.0,
            )
            output.append({
                "experiment": variant["experiment"], "variant": variant["key"],
                "risk_mode": "percent", "risk_percentage": risk_pct,
                "broker_scenario": stored.name, "minimum_equity_for_all_signals_usd": round(required, 2),
                "basis": "max(volume_min × original stop risk per lot / risk percentage); margin and partial-leg constraints additional",
            })
    return output
