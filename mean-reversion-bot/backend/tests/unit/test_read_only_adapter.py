import asyncio

from app.execution.read_only import ReadOnlyBrokerAdapter


class _FakeAdapter:
    def __init__(self):
        self.calls = []

    async def test_connection(self):
        self.calls.append(("test_connection",))
        return {"ok": True, "broker": "fake", "account": "demo"}

    async def list_symbols(self):
        self.calls.append(("list_symbols",))
        return [{"name": "XAUUSD", "digits": 3}]

    async def get_symbol_spec(self, symbol):
        self.calls.append(("get_symbol_spec", symbol))
        return {"name": symbol, "contract_size": 100, "point": 0.001}

    async def get_candles(self, symbol, timeframe, count=500, end=None):
        self.calls.append(("get_candles", symbol, timeframe, count, end))
        return [{"timestamp": 1700000000, "open": 1.0, "high": 2.0,
                 "low": 0.5, "close": 1.5, "volume": 10.0}]


def test_fake_adapter_satisfies_read_only_contract():
    adapter = _FakeAdapter()
    assert isinstance(adapter, ReadOnlyBrokerAdapter)

    async def exercise():
        connection = await adapter.test_connection()
        symbols = await adapter.list_symbols()
        spec = await adapter.get_symbol_spec("XAUUSD")
        candles = await adapter.get_candles("XAUUSD", 60, count=10, end=1700000100)
        return connection, symbols, spec, candles

    connection, symbols, spec, candles = asyncio.run(exercise())
    assert connection["ok"] is True
    assert symbols[0]["name"] == "XAUUSD"
    assert spec["contract_size"] == 100
    assert candles[0]["timestamp"] == 1700000000
    assert adapter.calls[-1] == ("get_candles", "XAUUSD", 60, 10, 1700000100)


def test_contract_contains_no_execution_methods():
    execution_methods = {
        "place_order", "order_send", "buy", "sell", "close_position",
        "modify_position", "start", "configure",
    }
    assert execution_methods.isdisjoint(set(dir(ReadOnlyBrokerAdapter)))


def test_incomplete_adapter_does_not_satisfy_contract():
    class Incomplete:
        async def test_connection(self):
            return {"ok": True}

    assert not isinstance(Incomplete(), ReadOnlyBrokerAdapter)
