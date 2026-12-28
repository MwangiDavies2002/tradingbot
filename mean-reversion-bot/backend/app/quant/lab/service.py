"""service.py
────────────────────────────────────────────────────────────────────────────────
Experiment orchestration for the research lab:

  validate → fingerprint → execute (variant grid) → persist immutable
  snapshot → reproduce-check → report.

Integrity rules enforced here (framework-level, apply to every family):
  * configuration snapshots are IMMUTABLE: `config.json` is written once and
    verified by SHA-256 on every read; a mismatch is flagged, never repaired.
  * every run records dataset fingerprint, code version, config fingerprint,
    seed, cost assumptions, cohort methodology and a result fingerprint.
  * accidental duplicate submissions of the same (config, dataset) are
    rejected with the existing run id unless `force` is set.
  * determinism verification reruns the whole experiment and compares
    content fingerprints (timestamps stripped).
  * OOS cohorts are recorded as inspected as soon as a run completes — an
    inspected OOS cohort can never be presented as an untouched
    confirmation sample for a new hypothesis.

Research-only: nothing here places orders or touches the execution layer.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

from app.quant.lab import conditions as C
from app.quant.lab import families as F
from app.quant.lab import indicators as I
from app.quant.lab import simulation as SIM
from app.quant.lab import stats as S
from app.quant.lab import supply_demand as SD_v
from app.quant.lab import usd_accounting as USD
from app.quant.lab.metadata import config_fingerprint, dataset_fingerprint, resolve_instrument

BACKEND_ROOT = Path(__file__).resolve().parents[3]
LAB_DIR = BACKEND_ROOT / "data" / "bench" / "lab"
RUNS_DIR = LAB_DIR / "runs"
TEMPLATES_PATH = LAB_DIR / "templates.json"
LEGACY_SEED_DIR = BACKEND_ROOT / "data" / "bench"


# ── code version ──────────────────────────────────────────────────────────────

def code_version() -> dict:
    """Hash of the lab engine sources — the 'code version' of a run."""

    def h(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]

    files = {}
    lab = Path(__file__).resolve().parent
    for py in sorted(lab.glob("*.py")):
        files[py.name] = h(py)
    return {"label": F.LAB_CODE_VERSION, "files": files}


# ── config normalization + validation ────────────────────────────────────────

def normalize_config(config: dict) -> dict:
    """Fill family defaults; never rewrite the caller's dict."""
    fam = F.get_family(config.get("family"))
    merged = dict(fam.get("default_config") or {})
    merged.update({k: v for k, v in config.items() if v is not None})
    merged["engine"] = "lab"
    merged["family"] = fam["key"]
    # Short-only modes (Exp003/Exp004 audit): the persisted config snapshot,
    # fingerprint and validation summary must agree with actual execution.
    # Every variant row carries an explicit "short" direction; a stale
    # family-default "long" here contradicts it (regression-tested).
    if any(m in ("exp003_short_ab", "exp004_short_b_validation")
           for m in (merged.get("modes") or [])):
        merged["direction"] = "short"
    return merged


def fingerprintable_view(config: dict) -> dict:
    """Config minus display-only fields — the run identity for duplicate
    detection (a renamed experiment is still the same experiment)."""
    view = {k: v for k, v in config.items() if k != "name"}
    if config.get("family") == "gold_liquidity_trading_v3":
        view.pop("preregistration_locked_at", None)
    return view


def validate_config(config: dict, dataset: dict,
                    timeframe_sec: int) -> dict:
    """Full validation. Returns {ready, errors, warnings, blockers, summary}.

    Blockers = dataset/family incompatibilities ('missing data' class);
    errors = invalid configuration. Both prevent execution."""
    errors: list[str] = []
    warnings: list[str] = []
    blockers: list[str] = []
    summary: list[str] = []

    try:
        fam = F.get_family(config.get("family"))
    except ValueError as e:
        return {"ready": False, "errors": [str(e)], "warnings": warnings,
                "blockers": [], "summary": []}

    # family-specific validation: Supply & Demand has its own engine and rules
    if config.get("family") == "supply_demand":
        return SD_v.validate_config(config, dataset, timeframe_sec)

    # family-specific validation: portfolio_multi validates its member
    # strategies recursively plus the shared portfolio risk controls
    if config.get("family") == "portfolio_multi":
        from app.quant.lab import portfolio as PORT  # local import to avoid cycles
        members = config.get("members")
        if not isinstance(members, list) or len(members) < 2:
            errors.append("portfolio_multi requires a 'members' list with at least 2 strategies")
        else:
            for i, member in enumerate(members):
                if not isinstance(member, dict) or not member.get("family"):
                    errors.append(f"member {i + 1} must be an object with a 'family' key")
                    continue
                mfam = member["family"]
                if mfam in PORT.GOLD_EVENT_STUDY_FAMILIES:
                    errors.append(
                        f"member {i + 1} family '{mfam}' is a descriptive event study "
                        f"without an execution model and cannot be combined "
                        f"(combinable: {', '.join(PORT.ALL_MEMBER_FAMILIES)})"
                    )
                    continue
                if mfam not in PORT.ALL_MEMBER_FAMILIES:
                    errors.append(
                        f"member {i + 1} family '{mfam}' cannot be combined "
                        f"(combinable: {', '.join(PORT.ALL_MEMBER_FAMILIES)})"
                    )
                    continue
                if mfam in PORT.GOLD_MEMBER_FAMILIES and \
                        dataset.get("dataset_id") != "connected-mt5-xauusd-m1":
                    # research_lab.GOLD_MT5_DATASET_ID — the gold engines read the
                    # connected MT5 cache themselves and cannot run on uploads
                    errors.append(
                        f"member {i + 1} ({mfam}): gold portfolio members require the "
                        "connected MT5 XAUUSD M1 dataset (connected-mt5-xauusd-m1)"
                    )
                    continue
                member_cfg = dict(member)
                if mfam in PORT.GOLD_MEMBER_FAMILIES:
                    # gold engines have strict pinned configs; validate the member
                    # with its family defaults merged (mirrors PORT._normalize_member)
                    member_cfg = normalize_config(member_cfg)
                if member_cfg["family"] == "mean_reversion" and not member_cfg.get("template"):
                    member_cfg["template"] = "bollinger_band"
                sub = validate_config(member_cfg, dataset, timeframe_sec)
                for e in sub.get("errors", []):
                    errors.append(f"member {i + 1} ({member['family']}): {e}")
                for b in sub.get("blockers", []):
                    blockers.append(f"member {i + 1} ({member['family']}): {b}")
                for s in sub.get("summary", [])[:2]:
                    summary.append(f"member {i + 1} ({member['family']}): {s}")
                if mfam in PORT.GOLD_MEMBER_FAMILIES:
                    warnings.append(
                        f"member {i + 1} ({mfam}): dedicated gold engine runs its own "
                        "pipeline on the connected MT5 cache — expect a long run"
                    )
        for key, lo, hi in (("risk_per_trade_pct", 0.01, 100.0),
                            ("max_total_risk_pct", 0.01, 500.0),
                            ("cost_R_per_trade", 0.0, 10.0)):
            try:
                v = float(config.get(key, 0) or 0)
                if not lo <= v <= hi:
                    errors.append(f"{key} must be between {lo} and {hi}")
            except (TypeError, ValueError):
                errors.append(f"{key} must be a number")
        try:
            mc = int(config.get("max_concurrent_positions", 0) or 0)
            if not 1 <= mc <= 50:
                errors.append("max_concurrent_positions must be between 1 and 50")
        except (TypeError, ValueError):
            errors.append("max_concurrent_positions must be an integer")
        for key in ("date_start", "date_end"):
            v = config.get(key)
            if v:
                try:
                    datetime.strptime(str(v), "%Y-%m-%d")
                except ValueError:
                    errors.append(f"{key} must be YYYY-MM-DD")
        summary.append(
            f"Portfolio: {len(members) if isinstance(members, list) else 0} member strategies "
            f"on {dataset.get('name')} ({dataset.get('symbol')})"
        )
        return {"ready": not errors and not blockers, "errors": errors,
                "warnings": warnings, "blockers": blockers, "summary": summary}

    if config.get("family") == "gold_liquidity_trading_v3":
        if dataset.get("symbol") != "XAUUSD":
            errors.append("Gold Liquidity Breakouts v3 is pinned to connected MT5 XAUUSD M1 history")
        if int(timeframe_sec) != 60:
            errors.append("Gold Liquidity Breakouts v3 requires completed M1 bars")
        try:
            history_bars = int(config.get("history_bars", 0) or 0)
        except (TypeError, ValueError):
            history_bars = 0
        if not 10000 <= history_bars <= 500000:
            errors.append("history_bars must be between 10,000 and 500,000")
        for key, expected in (
            ("pip_size_usd", 0.10),
            ("point_usd", 0.01),
            ("max_breakout_pips", 500),
            ("stop_pips", 500),
            ("continuation_expiry_bars", 4),
            ("max_hold_bars", 96),
            ("recovery_distance_pips", 1000),
            ("recovery_expiry_hours", 24),
            ("cooldown_minutes", 60),
            ("equal_tolerance_pips", 5),
            ("control_exclusion_pips", 5),
            ("pyramid_start_pips", 500),
            ("pyramid_interval_pips", 100),
            ("bootstrap_block_weeks", 4),
            ("purge_hours", 48),
        ):
            try:
                if float(config.get(key)) != float(expected):
                    errors.append(f"{key} is locked at {expected} for this preregistered study")
            except (TypeError, ValueError):
                errors.append(f"{key} must equal {expected}")
        for key, expected in (
            ("target_pips", [500, 1000, 1500]),
            ("sweep_windows", [3, 5]),
            ("recovery_targets_pips", [500, 1000]),
            ("recovery_depths", [0, 1, 2, 3]),
        ):
            if config.get(key) != expected:
                errors.append(f"{key} is locked at {expected} for this preregistered study")
        allowed_level_categories = {
            "prior_month", "prior_week", "prior_day", "session_asia",
            "session_london", "session_new_york", "equal_high_low",
            "confirmed_swing", "ordinary_control",
        }
        level_categories = config.get("level_categories")
        if (
            not isinstance(level_categories, list)
            or not level_categories
            or not all(isinstance(category, str) for category in level_categories)
            or len(level_categories) != len(set(level_categories))
            or not set(level_categories).issubset(allowed_level_categories)
        ):
            errors.append("level_categories must be a non-empty list of unique known level categories")
        recovery_variants = config.get("recovery_variants")
        if recovery_variants not in ([], ["A", "B"]):
            errors.append("recovery_variants must be empty or include both preregistered variants A and B")
        try:
            bootstrap_replicates = int(config.get("bootstrap_replicates", 0))
            if not 100 <= bootstrap_replicates <= 10000:
                errors.append("bootstrap_replicates must be between 100 and 10,000")
        except (TypeError, ValueError):
            errors.append("bootstrap_replicates must be between 100 and 10,000")
        try:
            if float(config.get("development_fraction")) != 0.70:
                errors.append("development_fraction is locked at 0.70")
        except (TypeError, ValueError):
            errors.append("development_fraction is locked at 0.70")
        if not isinstance(config.get("pyramid_enabled"), bool):
            errors.append("pyramid_enabled must be a boolean")
        return {
            "ready": not errors,
            "errors": errors,
            "warnings": [
                "Dollar cost scenarios model recorded spread and assumed slippage; commission and swap are unavailable and excluded.",
                "Bid-only M1 OHLC is not tick replay; stop-first resolves same-bar stop/target ambiguity.",
                "Recovery and pyramiding add tail risk; this study is research-only, not a live execution model.",
            ],
            "blockers": [],
            "summary": [
                "Connected/persisted XAUUSD M1 bid history",
                f"Requested history: {history_bars:,} bars",
                "Causal M15 levels; fixed 500-pip risk; recovery depths 0–3",
                "Pyramiding comparison: first add +500 pips, then every +100 pips",
                "Gross results only; costs ignored",
            ],
        }

    if config.get("family") == "gold_liquidity_comparison":
        if dataset.get("symbol") != "XAUUSD":
            errors.append("Gold Liquidity Comparison is pinned to connected MT5 XAUUSD M1 history")
        if int(timeframe_sec) != 60:
            errors.append("Gold Liquidity Comparison requires completed M1 bars")
        try:
            history_bars = int(config.get("history_bars", 0) or 0)
        except (TypeError, ValueError):
            history_bars = 0
        if not 10000 <= history_bars <= 500000:
            errors.append("history_bars must be between 10,000 and 500,000")
        for key in ("max_breakout_pips", "reversal_pips", "horizon_hours", "swing_left_bars",
                    "swing_right_bars", "equal_tolerance_pips",
                    "control_exclusion_pips", "bootstrap_replicates",
                    "bootstrap_block_weeks"):
            try:
                value = int(config.get(key, 0) or 0)
                if value <= 0:
                    errors.append(f"{key} must be a positive integer")
                if key in {"swing_left_bars", "swing_right_bars"} and value > 20:
                    errors.append(f"{key} must not exceed 20")
                if key in {"equal_tolerance_pips", "control_exclusion_pips"} and value > 50:
                    errors.append(f"{key} must not exceed 50")
                if key == "bootstrap_replicates" and not 100 <= value <= 10000:
                    errors.append("bootstrap_replicates must be between 100 and 10,000")
                if key == "bootstrap_block_weeks" and value > 12:
                    errors.append("bootstrap_block_weeks must not exceed 12")
                if key == "horizon_hours" and value != 24:
                    errors.append("horizon_hours is fixed at 24 for the primary comparison")
            except (TypeError, ValueError):
                errors.append(f"{key} must be a positive integer")
        try:
            pip_size = float(config.get("pip_size_usd", 0))
            if not (0 < pip_size < float("inf")):
                errors.append("pip_size_usd must be finite and positive")
        except (TypeError, ValueError):
            errors.append("pip_size_usd must be finite and positive")
        try:
            development_fraction = float(config.get("development_fraction", 0))
            if not 0.5 <= development_fraction <= 0.85:
                errors.append("development_fraction must be between 0.5 and 0.85")
        except (TypeError, ValueError):
            errors.append("development_fraction must be between 0.5 and 0.85")
        return {
            "ready": not errors,
            "errors": errors,
            "warnings": [
                "Descriptive event study only; overlapping levels and M1 OHLC prevent trade-level profitability inference.",
                "A full one-year result requires at least 365 calendar days in the selected cached/MT5 history.",
            ],
            "blockers": [],
            "summary": [
                "Connected/persisted XAUUSD M1 history",
                f"Requested history: {history_bars:,} bars",
                "Six causal level/control categories; weekly moving-block uncertainty",
                "No execution or cost model",
            ],
        }

    if config.get("family") == "gold_breakout_reversal":
        if dataset.get("symbol") != "XAUUSD":
            errors.append("Gold Breakout / Reversal study is pinned to connected MT5 XAUUSD M1 history")
        if int(timeframe_sec) != 60:
            errors.append("Gold Breakout / Reversal study requires completed M1 bars")
        try:
            bars = int(config.get("history_bars", 0) or 0)
        except (TypeError, ValueError):
            bars = 0
        if not 10000 <= bars <= 500000:
            errors.append("history_bars must be between 10,000 and 500,000")
        for key in ("max_breakout_pips", "reversal_pips", "horizon_hours"):
            try:
                if int(config.get(key, 0) or 0) <= 0:
                    errors.append(f"{key} must be positive")
            except (TypeError, ValueError):
                errors.append(f"{key} must be a positive integer")
        try:
            pip_size = float(config.get("pip_size_usd", 0))
            if not (0 < pip_size < float("inf")):
                errors.append("pip_size_usd must be finite and positive")
        except (TypeError, ValueError):
            errors.append("pip_size_usd must be finite and positive")
        return {"ready": not errors, "errors": errors,
                "warnings": ["Descriptive event study only; M1 OHLC is not tick replay or an executable fill model."],
                "blockers": [],
                "summary": ["Connected MT5 demo XAUUSD M1 history",
                            f"Requested history: {bars:,} bars",
                            f"Breakout ≤ {config.get('max_breakout_pips')} pips; reversal {config.get('reversal_pips')} pips",
                            f"Time horizon: {config.get('horizon_hours')} hours"]}

    if config.get("family") == "level_limit_gold":
        errors = []
        if dataset.get("symbol") != "XAUUSD":
            errors.append("Gold Level Limit is pinned to the connected MT5 XAUUSD M1 dataset")
        if int(timeframe_sec) != 60:
            errors.append("Gold Level Limit requires completed M1 bars for its bid/ask touch proxy")
        bars = int(config.get("history_bars", 0) or 0)
        if not 10000 <= bars <= 120000:
            errors.append("history_bars must be between 10,000 and 120,000")
        return {"ready": not errors, "errors": errors,
                "warnings": ["Paper research only. MT5 bar history uses a recorded-spread M1 touch proxy, not tick replay."],
                "blockers": [],
                "summary": ["Connected MT5 demo XAUUSD M1 history", f"History: {bars:,} bars", "Signal timeframe: completed M15 bars"]}

    if fam["engine"] == "legacy_script":
        blockers.append(f"Family '{fam['key']}' is a legacy script-backed artifact — run it from its "
                        "predeclared lab section; it is not configurable here.")

    tf_label = dataset.get("timeframe_label")
    tf_min = max(1, int(timeframe_sec) // 60)
    summary.append(f"Dataset: {dataset.get('name')} ({dataset.get('symbol')}, "
                   f"{tf_label}, {dataset.get('row_count', 0):,} bars, "
                   f"{dataset.get('provider')}, {dataset.get('price_type')} prices)")
    if fam["engine"] == "lab":
        direction = config.get("direction", "long")
        summary.append(f"Direction: {direction}; engine: lab v{F.LAB_CODE_VERSION}")

    # timeframe class compat
    max_tf = fam.get("max_timeframe_sec")
    if max_tf and int(timeframe_sec) > max_tf:
        blockers.append(
            f"{fam['label']} needs intraday data at or below {tf_label_for(max_tf)}; dataset is "
            f"{tf_label} — finer candles are required for the requested horizon granularity.")

    # edition checks
    for key in ("eod_min", "entry_after_min", "entry_until_min"):
        if key in config and not isinstance(config[key], int):
            errors.append(f"{key} must be an integer minute-of-day")

    horizons = config.get("exit_horizons_min") or []
    for h in horizons:
        if h == "eod":
            continue
        if not isinstance(h, int) or h <= 0:
            errors.append(f"exit horizon {h!r} must be a positive integer (minutes) or \"eod\"")
        elif h % tf_min:
            errors.append(f"exit horizon {h} min is not a multiple of the dataset timeframe "
                          f"({tf_min} min) — horizons use completed bars only")

    if config.get("headline_exit") is not None and config.get("family") == "drive_reversal":
        he = config["headline_exit"]
        if he not in horizons:
            errors.append(f"headline_exit {he} must be one of the configured exit horizons")

    # condition / indicator validation (lab families only)
    if fam["engine"] == "lab":
        tf = int(timeframe_sec)
        try:
            built = F.effective_variants(normalize_config(config), tf)
        except ValueError as e:
            errors.append(str(e))
            built = None
        if built:
            usage_names = set(built["usage"])
            available = usage_names | set(I.RAW_SERIES)
            for row in built["rows"]:
                c_errors = C.validate(row["entry_cond"], available)
                errors += [f"variant '{row['key']}': {m}" for m in c_errors]
            summary.append(f"Variants: {len(built['rows'])} rows "
                           f"({', '.join(sorted({r['variant'] for r in built['rows']}))})")

        # volume requirements surface as warnings (fallback is explicit), but
        # explicit volume *blocking* for volume-profile style usage:
        vol_needed = any(k in " ".join(usage_names) for k in ("vwap",))
        if vol_needed and dataset.get("price_type") in ("bid", "ask") and not dataset.get("has_volume"):
            warnings.append(
                "bid/ask export without a usable volume field: VWAP falls back to the "
                "cumulative typical-price mean (surfaced in run warnings)")

        # dataset history sufficiency
        baseline_days = int(config.get("baseline_days", 0) or 0)
        if baseline_days and dataset.get("span_days"):
            need = baseline_days + 30
            if dataset["span_days"] < need:
                blockers.append(
                    f"dataset spans {dataset['span_days']:.0f} days but the experiment needs at "
                    f"least ~{need} days ({baseline_days}-day baseline + analysis window)")

        # cost assumption warnings for unknown instruments
        inst_unknown = dataset.get("asset_class") is None
        if inst_unknown and config.get("cost_scenarios"):
            warnings.append(
                "instrument specification unknown — cost scenario values are interpreted in the "
                "dataset's own price units; verify the magnitudes before reading net results")

        # condition summary (before-running rule text)
        if built:
            for row in built["rows"][:3]:
                summary.append(f"Rule [{row['key']}]:")
                summary.append(C.describe(row["entry_cond"], 1))
            if len(built["rows"]) > 3:
                summary.append(f"… and {len(built['rows']) - 3} more variants")
    else:
        if config.get("usage") or config.get("entry_cond"):
            errors.append(f"family '{fam['key']}' is legacy — usage/entry_cond are not configurable")

    return {"ready": not errors and not blockers, "errors": errors,
            "warnings": warnings, "blockers": blockers, "summary": summary}


def tf_label_for(seconds: int) -> str:
    if seconds % 3600 == 0:
        return f"{seconds // 3600}H"
    return f"{seconds // 60}M"


# ── execution ─────────────────────────────────────────────────────────────────

def execute_experiment(config: dict, records: list, timeframe_sec: int,
                       dataset_desc: dict) -> dict:
    """Execute the full variant grid; returns the results payload
    (no persistence side-effects — deterministic & replayable)."""
    fam_key = config["family"]
    fam = F.get_family(fam_key)
    # family-specific execution: Supply & Demand runs its own zoned engine
    # (zone detection + independent entry models) and returns its full payload
    if fam_key == "supply_demand":
        return SD_v.execute(config, records, timeframe_sec, dataset_desc)
    # family-specific execution: portfolio_multi merges the member strategies'
    # signals and runs them as one portfolio (portfolio.py)
    if fam_key == "portfolio_multi":
        from app.quant.lab import portfolio as PORT  # local import to avoid cycles
        return PORT.execute(config, records, timeframe_sec, dataset_desc)
    built = F.effective_variants(config, timeframe_sec)
    df, dupes = SIM.prepare_frame(records, config.get("timezone", "Europe/Berlin"))
    computed, series_warnings = SIM.compute_series(built["usage"], df)

    bars_fp = dataset_fingerprint(dataset_desc["symbol"], timeframe_sec, records)

    bootstrap_cfg = config.get("bootstrap") or {}
    do_boot = bool(bootstrap_cfg.get("enabled"))
    seed = int(bootstrap_cfg.get("seed", 1234))

    variant_rows = []
    horizon_block = {}
    # PERMANENT USD accounting: every variant's trades are converted through
    # the verified instrument spec — same trades, same cost scenario as the R
    # statistics. A failure here is recorded but never blocks the R results.
    usd_spec = resolve_instrument(dataset_desc["symbol"])
    for row in built["rows"]:
        sim_params = dict(config)
        # per-variant direction wins over the family default (audit C1):
        # a family configured "both" expands to one long and one short row,
        # and each must be simulated in its own direction. The exp003/exp004
        # modes are SHORT-ONLY (Exp004 audit): the family-level fallback must
        # never be able to flip them to long, whatever the config says.
        short_only = any(m in ("exp003_short_ab", "exp004_short_b_validation")
                         for m in (config.get("modes") or []))
        fallback_dir = ("short" if short_only
                        else config.get("direction", "long"))
        sim_params["direction"] = row.get("direction") or fallback_dir
        # per-variant simulation overrides (session windows, frequency, stop
        # params — Exp003 filter grid). Deep-copied: variants must never share
        # mutable dicts with each other or with `config`.
        for k, v in (row.get("sim_overrides") or {}).items():
            sim_params[k] = json.loads(json.dumps(v)) if isinstance(v, dict) else v
        res = SIM.simulate_variant(df, computed, row["entry_cond"], sim_params)
        summary = SIM.summarize_trades(res["events"], res["trades"], sim_params,
                                       bootstrap=do_boot, seed=seed)
        usd_block = None
        usd_error = None
        try:
            usd_block = USD.variant_usd_block(res["trades"], df, usd_spec, config)
        except Exception as exc:
            usd_error = f"USD accounting failed: {exc}"
            logger.warning("USD accounting failed for variant %s: %s", row["key"], exc)
        # per-horizon grid is already inside res["trades"] (each trade carries
        # its horizon); summarise per horizon for the full grid view
        horizon_results = {}
        for h in sim_params.get("exit_horizons_min") or []:
            h_trades = [t for t in res["trades"] if t["horizon"] == h]
            h_events = [e for e in res["events"] if any(
                t["date"] == e["date"] and t["horizon"] == h for t in h_trades)]
            sub = SIM.summarize_trades(h_events, h_trades, sim_params,
                                       bootstrap=False, seed=seed)
            horizon_results[str(h)] = sub
        oos = summary["cohorts"].get("snapshot", {}).get("oos", {})
        alt = summary["cohorts"]
        cost_sensitivity = None
        if "optimistic" in alt and "stressed" in alt:
            o, s = alt["optimistic"].get("oos", {}), alt["stressed"].get("oos", {})
            if o.get("expectancy_R") is not None and s.get("expectancy_R") is not None \
                    and (o.get("n", 0) >= 10) and (s.get("n", 0) >= 10):
                cost_sensitivity = round(s["expectancy_R"] - o["expectancy_R"], 4)
        sign = S.sign_consistency({
            "": {c: summary["cohorts"].get("snapshot", {}).get(c, {})
                 for c in ("dev", "val", "oos")}})["insufficient"] == []
        usd_lot1 = (usd_block or {}).get("lot_scenarios", {}).get("1.0", {})
        variant_rows.append({
            "key": row["key"], "label": row["label"], "variant": row["variant"],
            "multiplier": row["multiplier"],
            "events_n": summary["events_n"],
            "trades_n": summary["trades_n"],
            "independent_event_dates": summary["independent_event_dates"],
            "overlapping_trade_pairs": summary["overlapping_trade_pairs"],
            "cohort_summary": summary,
            "horizon_results": horizon_results,
            "usd_accounting": usd_block,
            "usd_error": usd_error,
            "usd_net_per_lot": usd_lot1.get("net_profit_usd"),
            "usd_expectancy_per_lot": usd_lot1.get("expectancy_usd"),
            "usd_max_dd_per_lot": usd_lot1.get("max_drawdown_usd"),
            "oos_expectancy_R": oos.get("expectancy_R"),
            "oos_pf": oos.get("profit_factor"),
            "oos_max_dd_R": oos.get("max_dd_R"),
            "oos_n": oos.get("n", 0),
            "oos_p": oos.get("p_value"),
            "cost_sensitivity_R": cost_sensitivity,
            "evidence_quality": (
                "consistent POSITIVE across cohorts" if sign and (oos.get("expectancy_R") or 0) > 0
                else "consistent NEGATIVE across cohorts" if sign and (oos.get("expectancy_R") or 0) < 0
                else "mixed/insufficient across cohorts"),
        })

    headline = config.get("headline_exit")
    n_hyp = len(variant_rows)
    verdict = F.compute_verdict(variant_rows, n_hyp)

    results = {
        "meta": {
            "engine": "lab", "engine_version": F.LAB_CODE_VERSION,
            "family": fam_key, "family_label": fam["label"],
            "experiment_name": config.get("name") or "unnamed experiment",
            "code_version": code_version(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "seed": seed,
            "random_state_note": "numpy Generator seeded from config.bootstrap.seed; "
                                 "everything else is deterministic",
        },
        "config": config,
        "config_fingerprint": config_fingerprint(fingerprintable_view(config)),
        "dataset": {
            **{k: dataset_desc.get(k) for k in
               ("dataset_id", "name", "symbol", "timeframe", "provider", "price_type",
                "source_filename", "span_days")},
            "fingerprint": bars_fp,
            "unique_bars": len(df),
            "duplicates_removed": dupes,
            "span": [str(df["ts"].min()), str(df["ts"].max())],
        },
        "data_quality": {
            "unique_bars": len(df),
            "duplicates_removed": dupes,
            "sessions": int(df["date"].nunique()) if len(df) else 0,
            "series_warnings": series_warnings,
            "instrument_spec": resolve_instrument(dataset_desc["symbol"]).to_dict(),
        },
        "methodology": {
            "splits": "chronological dev/val/OOS over unique event dates",
            "split_fractions": config.get("split_fractions"),
            "embargo_days": config.get("embargo_days", 1),
            "multiple_testing": {"n_hypotheses": n_hyp,
                                 "method": "bonferroni on OOS p-values"},
            "cost_model": "half-spread + slippage per fill, entry AND exit; "
                          "per-scenario spreads in dataset price units",
            "cost_scenarios": config.get("cost_scenarios"),
            "entry_timing": "signal bar completes → order at NEXT bar's open (same session)",
            "oos_exposure": {
                "status": "inspected_by_runner",
                "note": "OOS results are exploratory: once a run completes its OOS "
                        "cohorts have been viewed and can never be presented as an "
                        "untouched confirmation sample for hypotheses selected after "
                        "viewing them.",
            },
        },
        "variants": variant_rows,
        "comparison_table": [
            {
                "experiment": r["label"],
                "key": r["key"],
                "variant": r["variant"],
                "multiplier": r["multiplier"],
                "independent_events_all": r["independent_event_dates"],
                "independent_events_oos": _oos_unique_dates(r),
                "oos_expectancy_R": r["oos_expectancy_R"],
                "oos_pf": r["oos_pf"],
                "oos_max_dd_R": r["oos_max_dd_R"],
                "oos_n": r["oos_n"],
                "oos_p": r["oos_p"],
                "cost_sensitivity_R": r["cost_sensitivity_R"],
                "evidence_quality": r["evidence_quality"],
                "usd_net_per_lot": r.get("usd_net_per_lot"),
                "usd_expectancy_per_lot": r.get("usd_expectancy_per_lot"),
                "usd_max_dd_per_lot": r.get("usd_max_dd_per_lot"),
            } for r in variant_rows
        ],
        "charts": {
            r["key"]: (r.get("usd_accounting") or {}).get("equity_curves") or {}
            for r in variant_rows
        },
        "answers": answers_block(config, variant_rows, verdict),
        "verdict": verdict,
    }
    return results


def _oos_unique_dates(row: dict) -> int | None:
    counts = (row.get("cohort_summary") or {}).get("independent_event_dates_by_cohort", {})
    return counts.get("oos")


def answers_block(config: dict, rows: list, verdict: dict) -> dict:
    """Headline answers: per-variant OOS table + drive-magnitude sensitivity."""
    headline = config.get("headline_exit")
    per_variant = {}
    for r in rows:
        v = r["variant"]
        cur = per_variant.setdefault(v, {"rows": {}})
        cur["rows"][r["key"]] = {
            "multiplier": r["multiplier"],
            "oos_expectancy_R": r["oos_expectancy_R"], "oos_n": r["oos_n"],
            "oos_pf": r["oos_pf"],
        }
        block = (r["cohort_summary"] or {}).get("cohorts", {})
        if block.get("snapshot", {}).get("oos") is not None and "oos_by_scenario" not in cur:
            cur["oos_by_scenario"] = {
                scen: {c: m for c, m in coh.get("oos", {}).items()}  # shallow copies, no sharing
                for scen, coh in block.items() if coh.get("oos")
            }
    # keep only numeric clean form
    clean = {}
    for v, block in per_variant.items():
        rows_ = block["rows"]
        exps = {k: rr["oos_expectancy_R"] for k, rr in rows_.items()}
        best_key = max(exps, key=lambda k: (exps[k] is not None, exps[k] or 0))
        clean[v] = {
            "by_multiplier": rows_,
            "oos_expectancy_R_best_multiplier": exps[best_key],
            "best_multiplier_key": best_key,
            "oos_n_by_multiplier": {k: rr["oos_n"] for k, rr in rows_.items()},
        }
    return {
        "per_variant_oos": clean,
        "n_hypotheses": len(rows),
        "multiple_testing_note": (
            "every variant × multiplier × horizon row is a separate hypothesis; "
            "Bonferroni correction is applied across the headline rows"),
        "headline_exit": headline,
        "verdict": verdict,
    }


# ── persistence ───────────────────────────────────────────────────────────────

def run_dir(run_id: str) -> Path:
    return RUNS_DIR / run_id


def persist_status(run: dict) -> None:
    d = run_dir(run["run_id"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "status.json").write_text(json.dumps(run, indent=1, default=str), encoding="utf-8")
    # Cloud mirror: run artifacts must be readable from Vercel, whose
    # filesystem is ephemeral and never sees local run files. Never raises.
    try:
        from app.database.research_run_store import mirror_run
        mirror_run(run["run_id"], "lab", d, run,
                   results_file="results.json", charts_file="charts.json",
                   report_file="report.md", events_file="events.jsonl.gz",
                   signals_file="signals.jsonl.gz")
    except Exception as exc:
        logger.warning("Lab run DB mirror failed for %s: %s", run.get("run_id"), exc)


# back-compat alias used by the router
_persist_status = persist_status


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def persist_run_pre(run: dict) -> None:
    d = run_dir(run["run_id"])
    d.mkdir(parents=True, exist_ok=True)
    cfg_path = d / "config.json"
    if cfg_path.exists():
        # immutability check on re-persist attempts
        if _sha256_file(cfg_path) != run.get("config_sha256"):
            run["integrity_warning"] = "config.json changed since run start — snapshot flagged"
        return
    payload = json.dumps(run["config"], sort_keys=True, indent=1, default=str)
    cfg_path.write_text(payload, encoding="utf-8")
    run["config_sha256"] = _sha256_file(cfg_path)


def persist_run_results(run_id: str, results: dict) -> None:
    d = run_dir(run_id)
    d.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(results, sort_keys=True, indent=1, default=str) + "\n")
    (d / "results.json").write_text(payload, encoding="utf-8")
    (d / "report.md").write_text(write_report_md(results), encoding="utf-8")
    charts = {k: v for k, v in (results.get("charts") or {}).items() if v}
    if charts:
        (d / "charts.json").write_text(
            json.dumps(charts, sort_keys=True, indent=1, default=str) + "\n",
            encoding="utf-8")


def verify_run_integrity(run_id: str, status: dict) -> dict:
    d = run_dir(run_id)
    cfg_path = d / "config.json"
    flags = []
    if cfg_path.exists() and status.get("config_sha256"):
        if _sha256_file(cfg_path) != status["config_sha256"]:
            flags.append("config.json hash mismatch — snapshot was modified after run start")
    res_path = d / "results.json"
    if res_path.exists() and status.get("result_sha256"):
        if _sha256_file(res_path) != status["result_sha256"]:
            flags.append("results.json hash mismatch — results were modified after run completion")
    if flags:
        status["integrity_warning"] = "; ".join(flags)
    return status


def result_content_fingerprint(results: dict) -> str:
    clean = json.loads(json.dumps(results, sort_keys=True, default=str))
    meta = clean.get("meta", {})
    for k in ("created_at",):
        meta.pop(k, None)
    return hashlib.sha256(json.dumps(clean, sort_keys=True, indent=1, default=str).encode()).hexdigest()


# ── run listing ───────────────────────────────────────────────────────────────

def load_runs() -> list[dict]:
    out = []
    seen_ids = set()
    if RUNS_DIR.exists():
        for d in sorted(RUNS_DIR.iterdir(), reverse=True):
            sp = d / "status.json"
            if sp.exists():
                try:
                    s = json.loads(sp.read_text(encoding="utf-8"))
                    s = verify_run_integrity(d.name, s)
                    s["family"] = f"lab:{s.get('family', 'unknown')}"
                    s["family_label"] = f"Lab — {s.get('family_label', s.get('family'))}"
                    seen_ids.add(d.name)
                    out.append(s)
                except Exception:
                    continue
    # Cloud mirror: include runs that exist only in the database (e.g. started
    # from another deployment, or run before this clone existed).
    try:
        from app.database.research_run_store import load_status_payloads
        for s in load_status_payloads("lab"):
            if s.get("run_id") in seen_ids:
                continue
            s["family"] = f"lab:{s.get('family', 'unknown')}"
            s["family_label"] = f"Lab — {s.get('family_label', s.get('family'))}"
            out.append(s)
    except Exception as exc:
        logger.warning("Lab run DB read failed: %s", exc)
    # PERMANENT presentation rule: most recent run first, across BOTH sources
    # (local run dirs and DB-only mirrors). Without this, DB-mirrored runs
    # were appended after the local list and the history appeared unordered.
    out.sort(key=lambda s: (s.get("created_at") or "", s.get("run_id") or ""),
             reverse=True)
    return out


def load_run(run_id: str, full: bool = False) -> Optional[dict]:
    d = run_dir(run_id)
    sp = d / "status.json"
    if sp.exists():
        status = json.loads(sp.read_text(encoding="utf-8"))
        status = verify_run_integrity(run_id, status)
        if full:
            res_path = d / "results.json"
            if res_path.exists():
                status["results"] = json.loads(res_path.read_text(encoding="utf-8"))
            cfg_path = d / "config.json"
            if cfg_path.exists():
                status["config_snapshot"] = json.loads(cfg_path.read_text(encoding="utf-8"))
        return status
    # Cloud mirror fallback (files absent in this environment, e.g. Vercel)
    try:
        from app.database.research_run_store import load_snapshot, snapshot_to_status
        row = load_snapshot(run_id)
        if row is not None and row.source == "lab":
            return snapshot_to_status(row, full=full)
    except Exception as exc:
        logger.warning("Lab run DB read failed for %s: %s", run_id, exc)
    return None


def find_duplicate_run(fingerprint: str) -> Optional[dict]:
    for s in load_runs():
        if s.get("config_fingerprint") == fingerprint and s.get("status") == "done":
            return {"run_id": s["run_id"], "config_fingerprint": fingerprint}
    return None


# ── templates ─────────────────────────────────────────────────────────────────

SEED_TEMPLATES: list[dict] = [
    {
        "id": "seed-drive-reversal-ger40",
        "name": "GER40 downward-drive reversal — full prespecified grid",
        "description": "First demonstration of the lab: downward drives ≥ 1.5×/2×/3× the trailing "
                       "20-day baseline, confirmed by a close back inside the drive's range; "
                       "unfiltered + VWAP-reclaim + prior-session-low-sweep + vol-exhaustion cohorts; "
                       "30/60/120-min and EOD exits; five historical spread scenarios. Previously "
                       "inspected OOS results remain labelled exploratory.",
        "config": {**F.DRIVE_REVERSAL_DEFAULT, "family": "drive_reversal",
                   "name": "GER40 downward-drive reversal — full grid"},
        "seed": True,
    },
    {
        "id": "seed-vwap-reclaim",
        "name": "VWAP reclaim after a downward drive",
        "description": "Drive-reversal with only the VWAP-reclaim cohort active.",
        "config": {**F.DRIVE_REVERSAL_DEFAULT, "family": "drive_reversal",
                   "variants": ["vwap_reclaim"],
                   "name": "VWAP reclaim after a downward drive"},
        "seed": True,
    },
    {
        "id": "seed-sweep-reclaim",
        "name": "Liquidity sweep + reclaim of the previous session low",
        "description": "Drive-reversal with only the prior-session-low sweep cohort active.",
        "config": {**F.DRIVE_REVERSAL_DEFAULT, "family": "drive_reversal",
                   "variants": ["prev_session_low_sweep"],
                   "name": "Sweep + reclaim of the previous session low"},
        "seed": True,
    },
    {
        "id": "seed-vol-exhaustion",
        "name": "Volatility exhaustion after a downward drive",
        "description": "Drive-reversal with only the volatility-exhaustion cohort active "
                       "(short-window realized vol below the drive-window's).",
        "config": {**F.DRIVE_REVERSAL_DEFAULT, "family": "drive_reversal",
                   "variants": ["vol_exhaustion"],
                   "name": "Volatility exhaustion after a downward drive"},
        "seed": True,
    },
    {
        "id": "seed-mean-reversion-zscore",
        "name": "Mean reversion: z-score below −2 re-entry",
        "description": "Custom condition template: long when close crosses back above the −2σ "
                       "Bollinger level after a stretch (illustrative preset — edit before running).",
        "config": {
            **F.CUSTOM_DEFAULT,
            "family": "custom_condition",
            "name": "Mean reversion: z-score −2 re-entry",
            "usage": {"bollinger_lower": {"n": 60, "k": 2.0}, "atr": {"n": 14}},
            "entry_cond": {"op": "crosses_above", "a": {"series": "close"},
                           "b": {"series": "bollinger_lower", "params": {"n": 60, "k": 2.0}}},
            "direction": "long",
        },
        "seed": True,
    },
    {
        "id": "seed-orb-approximation",
        "name": "Opening-range breakout (lab approximation)",
        "description": "Custom template approximating ORB with crosses above the 15-min window "
                       "high between 09:15–12:00 Berlin. The canonical ORB study remains the "
                       "legacy S1–S5 artifact — this exploratory template exists to show the "
                       "condition library's reach, not to replace the frozen study.",
        "config": {
            **F.CUSTOM_DEFAULT,
            "family": "custom_condition",
            "name": "ORB approximation (window-high cross)",
            "usage": {"window_high": {"window": 15}, "atr": {"n": 14}},
            "entry_cond": {"op": "crosses_above", "a": {"series": "close"},
                           "b": {"series": "window_high", "params": {"window": 15}}},
            "stop": {"mode": "structure", "structure_series": "window_high",
                     "buffer_mode": "pts", "buffer_pts": 0.02},
            "entry_after_min": 9 * 60 + 15, "entry_until_min": 12 * 60,
            "exit_horizons_min": ["eod"],
        },
        "seed": True,
    },
]


def list_templates() -> list[dict]:
    saved: list[dict] = []
    if TEMPLATES_PATH.exists():
        try:
            saved = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
        except Exception:
            saved = []
    return [*SEED_TEMPLATES, *saved]


def save_template(name: str, description: str, config: dict) -> dict:
    saved: list[dict] = []
    if TEMPLATES_PATH.exists():
        try:
            saved = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
        except Exception:
            saved = []
    template = {
        "id": f"tpl-{uuid.uuid4().hex[:10]}",
        "name": name, "description": description or "",
        "config": config, "seed": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "config_fingerprint": config_fingerprint(fingerprintable_view(config)),
    }
    saved.append(template)
    TEMPLATES_PATH.parent.mkdir(parents=True, exist_ok=True)
    TEMPLATES_PATH.write_text(json.dumps(saved, indent=1, default=str), encoding="utf-8")
    return template


def delete_template(template_id: str) -> bool:
    if not TEMPLATES_PATH.exists():
        return False
    saved = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
    remaining = [t for t in saved if t["id"] != template_id]
    if len(remaining) == len(saved):
        return False
    TEMPLATES_PATH.write_text(json.dumps(remaining, indent=1, default=str), encoding="utf-8")
    return True


# ── report ────────────────────────────────────────────────────────────────────

def write_report_md(results: dict) -> str:
    meta = results.get("meta", {})
    ds = results.get("dataset", {})
    verdict = results.get("verdict", {})
    lines = [
        f"# {meta.get('experiment_name', 'Lab run')} — lab research report",
        "",
        f"*Family*: {meta.get('family_label', meta.get('family'))} · engine {meta.get('engine_version')} "
        f"· generated {meta.get('created_at', '')}",
        "",
        f"*Data*: {ds.get('name')} ({ds.get('symbol')}, {ds.get('provider')}, {ds.get('price_type')} "
        f"prices) — {ds.get('unique_bars', 0):,} unique bars, fingerprint `{(ds.get('fingerprint') or '')[:16]}…`",
        "",
        f"## Verdict",
        f"**{verdict.get('outcome', 'n/a').replace('_', ' ').upper()}** — {verdict.get('rationale', '')}",
        "",
        "## Configuration snapshot",
        "```json",
        json.dumps(results.get("config", {}), indent=1, default=str)[:6000],
        "```",
        "",
        "## SECTION A: Statistical performance in R (OOS exploratory)",
        "",
        "| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in results.get("comparison_table", []):
        lines.append(
            f"| {row['experiment']} | {row['independent_events_all']} | {row['independent_events_oos']} | "
            f"{_fmt(row['oos_expectancy_R'])} | {_fmt(row['oos_pf'], 3)} | {_fmt(row['oos_max_dd_R'])} | "
            f"{_fmt(row['cost_sensitivity_R'])} | {row['evidence_quality']} |")
    lines += _usd_report_sections(results)
    zs = results.get("zones_summary")
    if zs:
        lines += [
            "",
            "## Zones detected",
            "",
            f"Zone timeframe `{zs.get('zone_timeframe')}` · entry timeframe `{zs.get('entry_timeframe')}` · total **{zs.get('total', 0)}** zones"
            f" (lower-TF zone set: {zs.get('lower_timeframe_zone_set', {}).get('total', 'n/a')})",
            "",
            "| Direction | Zones | Fresh | Single-candle base | Multi-candle base | Strong departure | Mitigated | Fully mitigated | Invalidated |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for direction in ("demand", "supply"):
            d = (zs.get("by_direction") or {}).get(direction)
            if not d:
                continue
            lines.append(
                f"| {direction} | {d.get('n_zones', 0)} | {d.get('fresh', 0)} | "
                f"{d.get('single_candle_base', 0)} | {d.get('multi_candle_base', 0)} | "
                f"{d.get('strong_departure', 0)} | {d.get('mitigated', 0)} | "
                f"{d.get('fully_mitigated', 0)} | {d.get('invalidated', 0)} |")
        defs = zs.get("definitions") or {}
        if defs:
            lines += ["", "Definitions: " + " · ".join(f"{k}: {v}" for k, v in defs.items())]
    lines += ["", "## Methodology", ""]
    for k, v in (results.get("methodology") or {}).items():
        lines.append(f"- **{k.replace('_', ' ')}**: `{json.dumps(v, default=str)[:300]}`")
    lines += _usd_assumptions_section(results)
    lines += ["", "*Research only — no orders were placed by this run.*"]
    return "\n".join(lines)


# ── permanent USD report sections (B–F) ───────────────────────────────────────

def _usd_report_sections(results: dict) -> list[str]:
    """Sections B (USD performance), C (by position size), D (monthly/session),
    E (equity & drawdown) — rendered from the SAME trade ledger the R stats
    use. USD values are per 1.0 lot at the snapshot cost scenario unless
    stated; all lot scenarios are in Section C."""
    out: list[str] = []
    variants = [v for v in results.get("variants", []) if v.get("usd_accounting")]
    if not variants:
        return out
    best_key = (results.get("verdict") or {}).get("best")
    headline = next((v for v in variants if v["key"] == best_key), variants[0])

    # SECTION B
    out += ["", "## SECTION B: Financial performance in USD (per 1.0 lot, snapshot costs)", "",
            "MaxDD % = peak-to-trough drawdown of a fixed $10,000 starting account trading 1.0 lot "
            "(equity = 10,000 + cumulative net USD).", "",
            "| Variant | Trades | Net USD | Expectancy USD | Gross profit | Gross loss | MaxDD USD | MaxDD % | Long net | Short net |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for v in variants:
        s = v["usd_accounting"]["lot_scenarios"].get("1.0", {})
        long_net = ((s.get("long_side") or {}).get("net_profit_usd"))
        short_net = ((s.get("short_side") or {}).get("net_profit_usd"))
        out.append(
            f"| {v['label']} | {s.get('n_trades', 0)} | {_fmt(s.get('net_profit_usd'), 2)} | "
            f"{_fmt(s.get('expectancy_usd'), 2)} | {_fmt(s.get('gross_profit_usd'), 2)} | "
            f"{_fmt(s.get('gross_loss_usd'), 2)} | {_fmt(s.get('max_drawdown_usd'), 2)} | "
            f"{_fmt_pct(s.get('max_drawdown_pct'))} | {_fmt(long_net, 2)} | {_fmt(short_net, 2)} |")
    est = variants[0]["usd_accounting"].get("assumptions", {})
    if est.get("is_estimate"):
        out += ["", f"**USD results are ESTIMATES**: " + "; ".join(est.get("estimate_reasons", []))]

    # SECTION C
    out += ["", "## SECTION C: USD performance by position size (reporting scenarios only)", "",
            "Each scenario is a fixed $10,000 starting account trading the stated lot size; "
            "MaxDD % is measured against that account's peak equity, so it grows with lot size "
            "by design. Starting capital: $10,000.", "",
            "| Variant | Lots | Net USD | Expectancy USD/trade | MaxDD USD | MaxDD % |",
            "|---|---|---|---|---|---|"]
    for v in variants:
        for lots_key, s in sorted(v["usd_accounting"]["lot_scenarios"].items(),
                                  key=lambda kv: float(kv[0])):
            out.append(
                f"| {v['key']} | {lots_key} | {_fmt(s.get('net_profit_usd'), 2)} | "
                f"{_fmt(s.get('expectancy_usd'), 2)} | {_fmt(s.get('max_drawdown_usd'), 2)} | "
                f"{_fmt_pct(s.get('max_drawdown_pct'))} |")

    # SECTION D (headline variant)
    ua = headline["usd_accounting"]
    out += ["", f"## SECTION D: Monthly and session-based USD — {headline['label']} (per 1.0 lot)", ""]
    monthly = ua.get("monthly_usd") or []
    if monthly:
        out += ["| Month | Trades | Net USD | Expectancy USD |", "|---|---|---|---|"]
        out += [f"| {m['month']} | {m['n']} | {_fmt(m['net_profit_usd'], 2)} | "
                f"{_fmt(m['expectancy_usd'], 2)} |" for m in monthly]
    out += ["", "| Session (UTC) | Trades | Net USD | Expectancy USD |", "|---|---|---|---|"]
    out += [f"| {s['session']} | {s['n']} | {_fmt(s['net_profit_usd'], 2)} | "
            f"{_fmt(s['expectancy_usd'], 2)} |" for s in (ua.get("session_usd") or [])]
    regimes = ua.get("regimes") or {}
    for dim, rows in regimes.items():
        if not rows:
            continue
        out += ["", f"*Regime — {dim.replace('_', ' ')}* (descriptive, uncorrected):",
                "| Regime | n | Net USD | Expectancy USD | Exp R |", "|---|---|---|---|---|"]
        out += [f"| {r['regime']} | {r.get('n_usd', 0)} | {_fmt(r.get('net_profit_usd'), 2)} | "
                f"{_fmt(r.get('expectancy_usd'), 2)} | {_fmt(r.get('expectancy_R'))} |" for r in rows]

    # SECTION E
    out += ["", "## SECTION E: Equity and drawdown (same ledger as R reporting)", "",
            "| Variant | Trades | Final equity USD | Final equity R | MaxDD USD | MaxDD R |",
            "|---|---|---|---|---|---|"]
    for v in variants:
        eq = (v["usd_accounting"].get("equity_curves") or {}).get("points") or []
        if not eq:
            continue
        last = eq[-1]
        dd_usd = max((p["drawdown_usd"] for p in eq), default=0.0)
        dd_r = max((p["drawdown_R"] for p in eq), default=0.0)
        out.append(f"| {v['key']} | {len(eq)} | {_fmt(last['equity_usd'], 2)} | "
                   f"{_fmt(last['equity_R'], 3)} | {_fmt(dd_usd, 2)} | {_fmt(dd_r, 3)} |")
    out += ["", "*Full cumulative equity/drawdown curves are stored per variant in "
                 "`charts.json` (equity_usd, equity_R, drawdown_usd, drawdown_R) and in "
                 "`results.json` under `variants[].usd_accounting.equity_curves`.*"]
    return out


def _usd_assumptions_section(results: dict) -> list[str]:
    variants = [v for v in results.get("variants", []) if v.get("usd_accounting")]
    out = ["", "## SECTION F: Assumptions and broker specifications", ""]
    spec = ((results.get("data_quality") or {}).get("instrument_spec") or {})
    out += [
        f"- Instrument spec: `{json.dumps(spec, default=str)[:400]}`",
        "- Pip definition: verified in metadata.CURATED_SPECS (XAUUSD: 1 pip = 0.10 USD/oz; "
        "contract 100 oz/lot; 1,000 pips = $100/oz price move).",
        "- Cost scenario: snapshot (see methodology cost_scenarios); round-trip = "
        "(spread/2 + slippage) × 2, entry AND exit.",
        "- Commission and swap are modelled as 0 unless a verified broker fee schedule is "
        "configured; where unverified, USD results are flagged ESTIMATES in Section B.",
        "- Drawdown % uses a 10,000 USD starting-capital reporting assumption scaled by lots.",
        "- Same-bar stop/target ambiguity resolves conservatively (stop first) — no "
        "lower-timeframe data available; documented limitation.",
        "- Regime columns (session/volatility/trend/HTF bias) are descriptive breakdowns "
        "with NO multiple-testing correction — treat as exploratory only.",
    ]
    if variants:
        est = variants[0]["usd_accounting"].get("assumptions", {})
        out.append(f"- USD estimate flags: {json.dumps(est.get('estimate_reasons', []))}")
    return out


def _fmt(x, digits: int = 3) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x):.{digits}f}"
    except Exception:
        return str(x)


def _fmt_pct(x) -> str:
    """Format a drawdown fraction as a percentage, e.g. 0.0388 -> '3.88%'."""
    if x is None:
        return "—"
    try:
        return f"{float(x) * 100:.2f}%"
    except Exception:
        return str(x)
