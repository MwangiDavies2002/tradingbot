"""metadata.py
────────────────────────────────────────────────────────────────────────────────
Dataset metadata and instrument specifications for the research lab.

Datasets
    The lab never assumes "the most recent upload". Every dataset is
    described from its inventory row (CsvDataset) plus provider / price-type
    inference from the export filename, and warnings are made explicit.
    Datasets from different providers or instruments are never merged.

Instruments
    Instrument specifications live in a small, explicitly curated table.
    Anything not in the table stays explicitly UNKNOWN — the lab never
    silently assumes zero costs and never invents tick sizes or sessions.
    Unknown fields are surfaced as warnings so the user can add a curated
    entry instead of trusting a guess.
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

DUKASCOPY_RE = re.compile(
    r"^(?P<symbol>[a-z0-9]{4,16})-m(?P<tfa>\d+|[hdw])(?:-(?P<ptype>bid|ask|mid|last))?"
    r"-(?P<from>\d{4}-\d{2}-\d{2})", re.IGNORECASE)


# ── instrument specification ──────────────────────────────────────────────────

@dataclass(frozen=True)
class InstrumentSpec:
    """Broker/instrument metadata. `None` means explicitly unknown."""
    symbol: str
    asset_class: Optional[str] = None
    price_currency: Optional[str] = None          # quote currency of the price feed
    tick_size: Optional[float] = None             # minimum price increment
    point_value: Optional[float] = None           # value of 1.0 price move per 1 unit volume
    contract_size: Optional[float] = None
    price_precision: Optional[int] = None         # digits
    volume_min: Optional[float] = None
    volume_max: Optional[float] = None
    volume_step: Optional[float] = None
    session_tz: Optional[str] = None              # tz name the instrument trades in
    eod_close_min: Optional[int] = None           # minutes-of-day of the session close (session tz)
    pip_size: Optional[float] = None              # 1 pip expressed in price units (verified convention)
    pip_source: Optional[str] = None              # where the pip definition comes from
    commission_model: Optional[dict] = None       # None = unverified / unknown
    spread_reference_pts: Optional[list] = None   # historical spread scenarios (index pts), if curated
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def unknown_fields(self) -> list:
        skip = {"symbol", "notes"}
        out = []
        for k, v in asdict(self).items():
            if k in skip:
                continue
            if v is None or (isinstance(v, dict) and not v):
                out.append(k)
        return out


# Curated specifications. Every value here traces to a documented convention
# in this repository (e.g. the ORB / intraday momentum studies use point =
# tick = 0.01 index points for Germany 40). Anything missing is *None*: the
# lab treats "unknown" as unknown rather than assuming zero.
CURATED_SPECS: dict[str, InstrumentSpec] = {
    "germany 40": InstrumentSpec(
        symbol="Germany 40", asset_class="index", price_currency="EUR",
        tick_size=0.01, point_value=1.0, contract_size=1.0, price_precision=2,
        session_tz="Europe/Berlin", eod_close_min=17 * 60 + 30,
        spread_reference_pts=[0.0, 2.5, 8.8, 12.0, 15.0],
        notes=["point = tick = 0.01 index points (repo convention shared by the "
               "ORB / momentum studies)"]),
    "deuidxeur": InstrumentSpec(
        symbol="Germany 40", asset_class="index", price_currency="EUR",
        tick_size=0.01, point_value=1.0, contract_size=1.0, price_precision=2,
        session_tz="Europe/Berlin", eod_close_min=17 * 60 + 30,
        spread_reference_pts=[0.0, 2.5, 8.8, 12.0, 15.0],
        notes=["Dukascopy feed alias for Germany 40 (DEUIDXEUR); point = tick "
               "= 0.01 index points (repo convention)"]),
    "eurusd": InstrumentSpec(
        symbol="EURUSD", asset_class="forex", price_currency="USD",
        tick_size=0.00001, point_value=1.0, price_precision=5,
        session_tz="UTC", eod_close_min=23 * 60 + 59,
        notes=["tick size assumes 5-digit quotes; point value is per 1 unit "
               "of base currency and ignores lot conventions — treat R in "
               "price units, not currency P&L"]),
    "gbpusd": InstrumentSpec(
        symbol="GBPUSD", asset_class="forex", price_currency="USD",
        tick_size=0.00001, point_value=1.0, price_precision=5,
        session_tz="UTC", eod_close_min=23 * 60 + 59,
        notes=["see EURUSD notes"]),
    "xauusd": InstrumentSpec(
        symbol="XAUUSD", asset_class="metal", price_currency="USD",
        tick_size=0.01, point_value=1.0, contract_size=100.0, price_precision=2,
        session_tz="UTC", eod_close_min=23 * 60 + 59,
        pip_size=0.10,
        pip_source="1 pip = 10 points = 0.10 USD/oz — the repository's established "
                   "gold convention (gold_liquidity_trading_v3 pip_size_usd=0.10, "
                   "point_usd=0.01); consistent with 2-digit XAUUSD quotes "
                   "(dataset precision verified); contract 100 oz/lot matches the "
                   "broker multiplier convention (DERIV_MULTIPLIER=100)",
        notes=["price units are USD per troy oz; contract size 100 oz per 1.0 lot "
               "follows the standard MT5/Deriv XAUUSD convention — treated as a "
               "documented convention, not an exchange rule; tick value $1 per "
               "0.01 move per 1.0 lot",
               "commission and swap are NOT modelled (unverified) — USD results "
               "are marked estimates until the broker's fee schedule is supplied"]),
}

_ASSET_HINTS = [
    ("40", "index"), ("dex", "index"), ("ndx", "index"), ("spx", "index"),
    ("usd", "forex"), ("eur", "forex"), ("gbp", "forex"), ("jpy", "forex"),
    ("xau", "metal"), ("xag", "metal"),
]


def resolve_instrument(symbol: str) -> InstrumentSpec:
    """Curated spec when known; otherwise an explicitly-unknown spec.

    Asset class is guessed from the symbol string ONLY as a hint flagged in
    `notes` — for research display it is still recorded as a hint, never as
    broker truth."""
    key = (symbol or "").strip().lower().replace(" ", "")
    spec = CURATED_SPECS.get(key)
    if spec:
        return spec
    alias = None
    for known in CURATED_SPECS.values():
        if known.symbol.lower().replace(" ", "") == key:
            alias = known
            break
    if alias:
        return alias
    # unknown instrument: every field stays explicit-None
    guessed = next((cls for token, cls in _ASSET_HINTS if token in (symbol or "").lower()), None)
    notes = ["no curated specification — tick size, sessions and costs unknown; "
             "runs will use the dataset's own price units and the lab records "
             "this as a warning"]
    if guessed:
        notes.append(f"asset class *hint* from symbol string: '{guessed}' (not broker truth)")
    return InstrumentSpec(symbol=symbol or "unknown", asset_class=guessed, notes=notes)


# ── dataset metadata ──────────────────────────────────────────────────────────

def infer_provider(source_filename: str) -> dict:
    """Provider + price-type inference from the dataset's export filename."""
    fname = (source_filename or "").lower()
    m = DUKASCOPY_RE.match(fname)
    if m:
        return {"provider": "Dukascopy", "feed_symbol": m.group("symbol").upper(),
                "price_type": (m.group("ptype") or "bid").lower(),
                "inference": "filename pattern (feed symbol - timeframe - price type - window)"}
    if "deriv" in fname:
        return {"provider": "Deriv (inferred from filename)", "feed_symbol": None,
                "price_type": "unknown",
                "inference": "filename contains 'deriv' — treat as broker data only with confirmation"}
    return {"provider": "unknown (unlabelled CSV)", "feed_symbol": None,
            "price_type": "unknown", "inference": None}


def data_quality_meta(row_count: int, unique_bars: int, duplicates_removed: int,
                      span: list, missing_days_n: int = 0) -> dict:
    span_days = None
    if span and len(span) == 2 and span[0] and span[1]:
        try:
            from datetime import datetime
            a = datetime.fromisoformat(str(span[0]).replace("Z", ""))
            b = datetime.fromisoformat(str(span[1]).replace("Z", ""))
            span_days = max(0.0, (b - a).total_seconds() / 86400.0)
        except Exception:
            span_days = None
    return {
        "rows_declared": row_count,
        "unique_bars": unique_bars,
        "duplicates_removed": duplicates_removed,
        "span_utc": span,
        "span_days": round(span_days, 1) if span_days is not None else None,
        "irregular_gaps_flagged": missing_days_n > 0,
        "missing_day_like_gaps": missing_days_n,
    }


def dataset_json(ds, extra: Optional[dict] = None) -> dict:
    """Serialise a CsvDataset row into the lab's dataset descriptor."""
    prov = infer_provider(ds.source_filename)
    d = {
        "dataset_id": ds.id,
        "name": ds.name,
        "symbol": ds.symbol,
        "timeframe": ds.timeframe,                     # seconds
        "timeframe_label": _tf_label(ds.timeframe),
        "row_count": int(ds.row_count or 0),
        "first_ts": str(ds.first_ts),
        "last_ts": str(ds.last_ts),
        "source_filename": ds.source_filename or "",
        "notes": ds.notes or "",
        "created_at": str(ds.created_at),
        "provider": prov["provider"],
        "feed_symbol": prov["feed_symbol"],
        "price_type": prov["price_type"],
        "provenance_inference": prov["inference"],
        "currency": None,          # unknown unless instrument spec is curated
        "asset_class": None,
        "fingerprint": None,
        "warnings": [],
    }
    inst = resolve_instrument(ds.symbol)
    if inst.price_currency or inst.asset_class:
        d["currency"] = inst.price_currency
        if inst.asset_class and any("hint" in n for n in inst.notes):
            d["asset_class"] = None        # only a hint — keep null
        else:
            d["asset_class"] = inst.asset_class
    if prov["provider"].startswith("Dukascopy"):
        d["warnings"].append(
            "third-party vendor candles (Dukascopy) — not broker/MT5 history; the "
            "volume field is vendor feed volume of unlabelled units")
        if d["price_type"] == "bid":
            d["warnings"].append(
                "bid-only data: historical spreads cannot be reconstructed from this file; "
                "cost scenarios are modelled assumptions from the instrument spec")
    else:
        d["warnings"].append("data provider unlabelled — provenance must be confirmed before any confirmatory claim")
    if ds.symbol and not ds.symbol.strip():
        d["warnings"].append("dataset symbol is empty")
    if extra:
        d.update(extra)
    return d


def dataset_fingerprint(symbol: str, timeframe: int, bars: list) -> str:
    """Stable SHA-256 fingerprint of the exact candle set used by a run:
    epoch seconds + OHLCV, deduped, sorted. Mirrors the studies' candle sha.
    `bars` is a list of (epoch_s, o, h, l, c, v) tuples."""
    import numpy as np
    arr = np.ascontiguousarray(
        np.array(sorted(bars, key=lambda r: r[0]), dtype=np.float64))
    return hashlib.sha256(arr.tobytes()).hexdigest()


def config_fingerprint(config: dict) -> str:
    """Deterministic fingerprint of an experiment configuration (the run
    identity used for duplicate-detection and reproducibility checks)."""
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":"),
                         allow_nan=False, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _tf_label(seconds: int) -> str:
    if seconds % 86400 == 0:
        return f"{seconds // 86400}D"
    if seconds % 3600 == 0:
        return f"H{seconds // 3600}"
    return f"M{seconds // 60}"
