"""Persistent local cache for completed XAUUSD M1 bars from MetaTrader 5."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

CACHE_VERSION = 1
MAX_CACHED_BARS = 500_000
REQUIRED_FIELDS = {
    "time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume",
}
CACHE_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "bench"
    / "lab"
    / "datasets"
    / "connected-mt5-xauusd-m1.npz"
)


def _read_archive(path: Path, *, include_rates: bool) -> tuple[dict, np.ndarray | None] | None:
    if not path.is_file():
        return None
    try:
        with np.load(path, allow_pickle=False) as archive:
            metadata = json.loads(str(archive["metadata"].item()))
            rates = archive["rates"] if include_rates else None
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Stored XAUUSD M1 cache is unreadable: {path}: {exc}") from exc

    if (metadata.get("version") != CACHE_VERSION
            or metadata.get("symbol") != "XAUUSD"
            or metadata.get("timeframe_seconds") != 60):
        raise RuntimeError(f"Stored XAUUSD M1 cache has unsupported metadata: {path}")
    if include_rates:
        if rates is None or rates.dtype.names is None or not REQUIRED_FIELDS.issubset(rates.dtype.names):
            raise RuntimeError(f"Stored XAUUSD M1 cache has an invalid candle schema: {path}")
        if len(rates) != metadata.get("row_count"):
            raise RuntimeError(f"Stored XAUUSD M1 cache row count does not match its metadata: {path}")
        times = rates["time"]
        if len(times) and (np.any(np.diff(times) <= 0)
                           or int(times[0]) != metadata.get("first_time")
                           or int(times[-1]) != metadata.get("last_time")):
            raise RuntimeError(f"Stored XAUUSD M1 cache timestamps do not match its metadata: {path}")
        fingerprint = hashlib.sha256(rates.tobytes()).hexdigest()
        if fingerprint != metadata.get("sha256"):
            raise RuntimeError(f"Stored XAUUSD M1 cache failed its SHA-256 check: {path}")
    return metadata, rates


def read_cache_metadata(path: Path = CACHE_PATH) -> dict | None:
    archived = _read_archive(path, include_rates=False)
    return archived[0] if archived else None


def load_cached_rates(path: Path = CACHE_PATH) -> tuple[np.ndarray, dict] | None:
    archived = _read_archive(path, include_rates=True)
    if archived is None:
        return None
    metadata, rates = archived
    return rates, metadata


def store_rates(
    new_rates: np.ndarray,
    point: float,
    path: Path = CACHE_PATH,
) -> tuple[np.ndarray, dict]:
    if new_rates.dtype.names is None or not REQUIRED_FIELDS.issubset(new_rates.dtype.names):
        raise ValueError("MT5 XAUUSD M1 bars are missing required OHLCV/spread fields")
    if not len(new_rates):
        raise ValueError("Cannot store an empty XAUUSD M1 history")

    existing = load_cached_rates(path)
    chunks = [existing[0], new_rates] if existing else [new_rates]
    names = chunks[0].dtype.names
    if any(chunk.dtype.names != names for chunk in chunks):
        raise RuntimeError("MT5 XAUUSD M1 cache schema changed; refusing to merge incompatible bars")

    rates = np.concatenate(chunks)
    rates = rates[np.argsort(rates["time"], kind="stable")]
    _, reverse_indices = np.unique(rates["time"][::-1], return_index=True)
    rates = rates[np.sort(len(rates) - 1 - reverse_indices)]
    if len(rates) > MAX_CACHED_BARS:
        rates = rates[-MAX_CACHED_BARS:]

    metadata = {
        "version": CACHE_VERSION,
        "symbol": "XAUUSD",
        "timeframe_seconds": 60,
        "row_count": len(rates),
        "first_time": int(rates["time"][0]),
        "last_time": int(rates["time"][-1]),
        "point": float(point),
        "stored_at": datetime.now(timezone.utc).isoformat(),
        "sha256": hashlib.sha256(rates.tobytes()).hexdigest(),
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as temp:
            temporary_path = Path(temp.name)
            np.savez_compressed(
                temp,
                rates=rates,
                metadata=np.asarray(json.dumps(metadata, sort_keys=True)),
            )
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return rates, metadata
