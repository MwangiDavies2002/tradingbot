"""Stage 1 regression: /api/analysis/parse contract (C8).

The frontend Analyze page posts {csv_data} (CSV text or a base64 data URL)
and consumes {bars}. The endpoint must reuse the backtest upload parser so
the previewed bars equal the bars sent in Asset.bars, reject unparseable
input with 422, and emit strictly valid JSON (no Infinity/NaN tokens).
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.analysis import router

CSV = (
    "timestamp,open,high,low,close,volume\n"
    + "\n".join(f"{1_700_000_000 + i * 60},1.0,1.1,0.9,1.05,{100 + i}"
                for i in range(25))
)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/analysis")
    return TestClient(app)


def test_parse_returns_bar_shaped_rows(client):
    response = client.post("/api/analysis/parse", json={"csv_data": CSV})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 25
    bar = payload["bars"][0]
    assert set(bar) == {"timestamp", "open", "high", "low", "close", "volume"}
    assert bar["timestamp"] == 1_700_000_000
    assert bar["open"] == 1.0 and bar["close"] == 1.05
    # strictly valid JSON: no Infinity/NaN tokens anywhere
    assert "Infinity" not in response.text and "NaN" not in response.text
    json.loads(response.text, parse_constant=lambda c: pytest.fail(
        f"non-finite JSON constant {c}"))


def test_parse_rejects_garbage_with_422(client):
    response = client.post("/api/analysis/parse",
                           json={"csv_data": "not,a,candle,file\n1,2,3"})
    assert response.status_code == 422


def test_parse_rejects_empty_with_422(client):
    response = client.post("/api/analysis/parse", json={"csv_data": ""})
    assert response.status_code == 422


def test_parse_matches_backtest_upload_parser(client):
    from app.api.routes.backtest import parse_uploaded_data
    response = client.post("/api/analysis/parse", json={"csv_data": CSV})
    rows = parse_uploaded_data(CSV)
    assert response.json()["bars"][0]["timestamp"] == int(rows[0]["timestamp"])
    assert len(response.json()["bars"]) == len(rows)
