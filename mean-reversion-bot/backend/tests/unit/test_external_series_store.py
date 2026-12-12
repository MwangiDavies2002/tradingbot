"""Tests for the external series store (DB-persisted fetched data)."""
from __future__ import annotations

import pandas as pd
import pytest

from app.quant import external_series_store as store


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "local.db")
    return store


def _series(dates, values):
    return pd.Series(values, index=pd.to_datetime(dates, utc=True), dtype=float)


def test_upsert_and_read_roundtrip(tmp_db):
    s = _series(["2026-01-04", "2026-01-05", "2026-01-06"], [1.0, 2.0, 3.0])
    assert tmp_db.upsert_series("yahoo", "TEST", s) == 3
    out = tmp_db.read_series("yahoo", "TEST")
    assert len(out) == 3
    assert out.index.tz is not None
    assert out.iloc[-1] == 3.0


def test_upsert_is_idempotent_no_duplicates(tmp_db):
    s = _series(["2026-01-04", "2026-01-05"], [1.0, 2.0])
    tmp_db.upsert_series("yahoo", "TEST", s)
    tmp_db.upsert_series("yahoo", "TEST", s)  # same data again
    out = tmp_db.read_series("yahoo", "TEST")
    assert len(out) == 2
    assert list(out.values) == [1.0, 2.0]


def test_upsert_updates_changed_values(tmp_db):
    tmp_db.upsert_series("yahoo", "TEST", _series(["2026-01-04"], [1.0]))
    tmp_db.upsert_series("yahoo", "TEST", _series(["2026-01-04"], [9.0]))
    assert tmp_db.read_series("yahoo", "TEST").iloc[0] == 9.0


def test_series_are_isolated_by_source_and_name(tmp_db):
    tmp_db.upsert_series("yahoo", "A", _series(["2026-01-04"], [1.0]))
    tmp_db.upsert_series("treasury", "A", _series(["2026-01-05"], [2.0]))
    assert len(tmp_db.read_series("yahoo", "A")) == 1
    assert len(tmp_db.read_series("treasury", "A")) == 1
    assert tmp_db.read_series("yahoo", "B").empty


def test_date_range_filter(tmp_db):
    tmp_db.upsert_series("yahoo", "TEST",
                         _series(["2026-01-01", "2026-02-01", "2026-03-01"],
                                 [1.0, 2.0, 3.0]))
    out = tmp_db.read_series("yahoo", "TEST", start="2026-02-01", end="2026-02-28")
    assert len(out) == 1 and out.iloc[0] == 2.0


def test_coverage_and_list(tmp_db):
    tmp_db.upsert_series("yahoo", "TEST", _series(["2026-01-01", "2026-01-02"], [1, 2]))
    cov = tmp_db.coverage("yahoo", "TEST")
    assert cov["rows"] == 2 and cov["first"] == "2026-01-01" and cov["last"] == "2026-01-02"
    entries = tmp_db.list_series()
    assert any(e["series"] == "TEST" and e["rows"] == 2 for e in entries)


def test_na_values_stored_as_null_and_read_back_as_nan(tmp_db):
    s = _series(["2026-01-04", "2026-01-05"], [1.0, float("nan")])
    tmp_db.upsert_series("yahoo", "TEST", s)
    out = tmp_db.read_series("yahoo", "TEST")
    assert len(out) == 2
    assert pd.isna(out.iloc[1])
