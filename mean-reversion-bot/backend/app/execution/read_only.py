"""Broker-neutral, read-only data adapter contract.

The contract deliberately contains no connection, configuration, order, or
position-management methods. Concrete adapters may keep credentials and
network clients private; callers receive data only. Candle timestamps are
Unix epoch seconds, timeframes are seconds, and all returned mappings must be
JSON-serializable and must not contain credentials.
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


JsonObject = dict[str, Any]


@runtime_checkable
class ReadOnlyBrokerAdapter(Protocol):
    """Data-only interface implemented by broker and import adapters."""

    async def test_connection(self) -> JsonObject:
        """Return connection status and non-sensitive account metadata."""
        ...

    async def list_symbols(self) -> list[JsonObject]:
        """Return the symbols visible to the connected account."""
        ...

    async def get_symbol_spec(self, symbol: str) -> JsonObject:
        """Return broker-reported contract and trading specifications."""
        ...

    async def get_candles(
        self,
        symbol: str,
        timeframe: int,
        count: int = 500,
        end: int | None = None,
    ) -> list[JsonObject]:
        """Return historical OHLCV candles without subscribing or trading."""
        ...
