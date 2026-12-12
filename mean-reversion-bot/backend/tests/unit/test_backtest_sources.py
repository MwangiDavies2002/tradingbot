from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from app.api.routes import backtest, mt5


@pytest.mark.parametrize('values', [
    {'symbols': ['']}, {'symbols': [' EURUSD']},
    {'symbols': ['1HZ75V'], 'timeframe': 'D1'},
])
def test_mt5_rejects_mislabeled_history(values):
    with pytest.raises(ValidationError, match='MT5 history'):
        backtest.BacktestRequest(data_source='mt5', **values)


@pytest.mark.parametrize('source,uploaded', [('mt5', False), ('deriv', False), ('mt5', True)])
@pytest.mark.asyncio
async def test_history_routing_and_persisted_source(monkeypatch, source, uploaded):
    candles = [NS(timestamp=1700000000, open=100, high=101, low=99, close=100, volume=10)]
    runner = NS(history=MagicMock(return_value=[]))
    monkeypatch.setattr(mt5, 'get_runner', lambda request: runner)
    monkeypatch.setattr(backtest, 'rows_to_candles', lambda rows: candles)
    fetch = AsyncMock()
    load = AsyncMock(return_value=candles)
    monkeypatch.setattr(backtest, 'ensure_candles_for_symbols', fetch)
    monkeypatch.setattr(backtest, 'load_candles_for_symbol', load)
    report = NS(trades=[], win_rate=0, profit_factor=0, sharpe_ratio=0,
                max_drawdown_pct=0, total_pnl=0, total_pnl_pct=0, metadata={}, equity_curve=[])
    monkeypatch.setattr(backtest.BacktestEngine, 'run', lambda *args, **kwargs: report)
    db = NS(add=MagicMock(), commit=AsyncMock(), rollback=AsyncMock())
    request = Request({'type': 'http', 'client': ('127.0.0.1', 1234), 'headers': []})
    symbol = 'EURUSD.a' if source == 'mt5' else '1HZ75V'
    req = backtest.BacktestRequest(data_source=source, symbols=[symbol],
                                  csv_data='supplied-file' if uploaded else None)
    result = await backtest.run_backtest(req, request, db)
    effective = 'import' if uploaded else source
    assert result[0]['data_source'] == effective
    assert db.add.call_args.args[0].params_json['input_source'] == effective
    assert runner.history.call_count == (1 if source == 'mt5' and not uploaded else 0)
    if source == 'mt5' and not uploaded:
        runner.history.assert_called_once_with(req.timeframe, req.days, symbol)
    assert fetch.await_count == (1 if source == 'deriv' and not uploaded else 0)
    assert load.await_count == (0 if source == 'mt5' and not uploaded else 1)
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_mt5_history_does_not_fallback(monkeypatch):
    runner = NS(history=MagicMock(side_effect=ValueError('Connect MT5 demo first')))
    monkeypatch.setattr(mt5, 'get_runner', lambda request: runner)
    fetch = AsyncMock()
    monkeypatch.setattr(backtest, 'ensure_candles_for_symbols', fetch)
    db = NS(rollback=AsyncMock())
    request = Request({'type': 'http', 'client': ('127.0.0.1', 1234), 'headers': []})
    with pytest.raises(HTTPException) as error:
        await backtest.run_backtest(backtest.BacktestRequest(data_source='mt5', symbols=['1HZ75V']), request, db)
    assert error.value.status_code == 422
    assert 'Connect MT5' in error.value.detail
    fetch.assert_not_awaited()


# ── parquet upload support ────────────────────────────────────────────────────

def _parquet_data_url(n: int = 3) -> str:
    import base64
    import io
    pd = pytest.importorskip('pandas')
    pytest.importorskip('pyarrow')
    df = pd.DataFrame({
        'timestamp': [f'2024-01-0{d} 09:00:00' for d in range(1, n + 1)],
        'open': [1.0 + 0.1 * i for i in range(n)],
        'high': [1.1 + 0.1 * i for i in range(n)],
        'low': [0.9 + 0.1 * i for i in range(n)],
        'close': [1.05 + 0.1 * i for i in range(n)],
        'volume': [10.0 * (i + 1) for i in range(n)],
    })
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return 'data:application/vnd.apache.parquet;base64,' + \
        base64.b64encode(buf.getvalue()).decode()


def test_parse_uploaded_data_parquet_data_url():
    from datetime import datetime, timezone
    rows = backtest.parse_uploaded_data(_parquet_data_url())
    assert len(rows) == 3
    assert rows[0]['timestamp'] == int(datetime(2024, 1, 1, 9, 0,
                                                tzinfo=timezone.utc).timestamp())
    assert rows[1]['open'] == pytest.approx(1.1)
    assert rows[2]['close'] == pytest.approx(1.25)
    assert rows[2]['volume'] == pytest.approx(30.0)


def test_parse_uploaded_data_parquet_bad_bytes_is_a_clear_error():
    import base64
    payload = 'data:application/vnd.apache.parquet;base64,' + \
        base64.b64encode(b'not-a-parquet-file').decode()
    with pytest.raises(ValueError, match='Could not read Excel/Parquet'):
        backtest.parse_uploaded_data(payload)


def test_naive_timestamps_parse_as_utc_not_local_tz():
    """Naive date-string timestamps follow the candle store's naive-UTC
    convention — never the server's local timezone."""
    from datetime import datetime, timezone
    expected = int(datetime(2024, 1, 1, 9, 0, tzinfo=timezone.utc).timestamp())
    assert backtest._parse_epoch_timestamp('2024-01-01 09:00:00') == expected
    assert backtest._parse_epoch_timestamp('2024-01-01T09:00:00') == expected
    # epoch passthrough and ms normalization unchanged
    assert backtest._parse_epoch_timestamp(1700000000) == 1700000000
    assert backtest._parse_epoch_timestamp('1700000000000') == 1700000000
    # an explicit offset still wins
    aware = int(datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc).timestamp())
    assert backtest._parse_epoch_timestamp('2024-01-01T15:00:00+03:00') == aware


def test_parse_uploaded_data_oversized_csv_field_does_not_raise():
    """A CSV field larger than the historical 128 KB module default must
    parse instead of raising `_csv.Error: field larger than field limit`
    (this is what crashed large Excel/Parquet uploads, whose single
    base64 data-URL line exceeds 128 KB)."""
    huge_column = 'x' * 200_000
    csv_text = (f'{huge_column},timestamp,open,high,low,close,volume\n'
                'junk,1700000000,1,2,0.5,1.5,10\n')
    rows = backtest.parse_uploaded_data(csv_text)
    assert len(rows) == 1
    assert rows[0]['close'] == pytest.approx(1.5)


def test_parse_uploaded_data_csv_error_surfaces_as_value_error(monkeypatch):
    """If the csv module trips over a malformed field, the failure must
    surface as ValueError (HTTP 422), never a raw csv.Error (HTTP 500)."""
    import csv as csv_mod

    real_reader = csv_mod.DictReader

    def exploding_iter(reader):
        raise csv_mod.Error('simulated field limit failure')
        yield  # pragma: no cover — makes this a generator

    class _ExplodingReader:
        def __init__(self, *args, **kwargs):
            self.fieldnames = real_reader(*args, **kwargs).fieldnames

        def __iter__(self):
            return exploding_iter(self)

    monkeypatch.setattr(backtest.csv, 'DictReader', _ExplodingReader)
    with pytest.raises(ValueError, match='CSV parsing failed'):
        backtest.parse_uploaded_data(
            'timestamp,open,high,low,close,volume\n1700000000,1,2,0.5,1.5,10\n')


def test_detect_symbol_from_column_ignores_data_url_and_huge_fields():
    """Symbol detection is best-effort: binary data-URL payloads (even multi-
    MB ones) must return None without raising, so filename detection can run."""
    from app.api.routes.csv_data import detect_symbol_from_column
    huge_payload = 'data:text/csv;base64,' + 'QUFB' * 100_000  # ~300 KB data URL
    assert detect_symbol_from_column(huge_payload) is None
    # real csv symbol column still detected
    assert detect_symbol_from_column(
        'symbol,timestamp,open,high,low,close\n'
        'GER40,1700000000,1,2,0.5,1.5\n'
        'GER40,1700000060,1,2,0.5,1.6\n') == 'GER40'


def test_detect_symbol_from_filename_skips_extension_tokens():
    """C6 regression: file extensions must never be returned as a symbol.
    'PARQUET' once reached the candle store as a real symbol this way."""
    from app.api.routes.csv_data import detect_symbol_from_filename
    assert detect_symbol_from_filename('2021-11.parquet') is None
    assert detect_symbol_from_filename('2021-11.csv') is None
    # an extension token in the stem is never returned as a symbol
    for name in ('csv', 'tsv', 'parquet', 'xlsx', 'xls', 'zip', 'gz',
                 'json', 'txt'):
        assert detect_symbol_from_filename(f'{name}.{name}') is None
    # real names still detected
    assert detect_symbol_from_filename('GER40_M5_20240101-20240301.csv') == 'GER40'
    assert detect_symbol_from_filename('EURUSD_2021-11.parquet') == 'EURUSD'


def _upload_csv_rows() -> str:
    lines = ['timestamp,open,high,low,close,volume']
    for i in range(25):
        base = 1_700_000_000 + i * 60
        lines.append(f'{base},1.0,1.1,0.9,1.05,100')
    return '\n'.join(lines)


@pytest.mark.asyncio
async def test_upload_dataset_rejects_extension_token_symbol():
    """C6 recurrence guard: the upload route must refuse data-file extension
    names as symbols, whether typed by the operator or auto-detected."""
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.routes.csv_data import DatasetUpload, upload_dataset

    request = SimpleNamespace(state=SimpleNamespace(role='admin'))
    body = DatasetUpload(name='bad-batch', symbol='PARQUET',
                         filename='2021-11.parquet',
                         csv_content=_upload_csv_rows())
    with pytest.raises(HTTPException) as exc:
        await upload_dataset(body, request, db=None)  # guard fires before any DB use
    assert exc.value.status_code == 422
    assert 'PARQUET' in exc.value.detail

    body2 = DatasetUpload(name='bad-batch-2', symbol='',
                          filename='2021-11.parquet',
                          csv_content=_upload_csv_rows())
    # no symbol given and a bare date filename → 422 for missing symbol,
    # never a silent fallback to an extension token
    with pytest.raises(HTTPException) as exc2:
        await upload_dataset(body2, request, db=None)
    assert exc2.value.status_code == 422
