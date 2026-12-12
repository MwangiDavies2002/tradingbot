"""Stage 1 regressions: trade visibility (C9) and JSON-safe stats (C12).

Bot-generated trades are journalled with user_id NULL by the execution
worker; they must be visible to admin-role consumers plus each user's own
trades, and hidden from everyone else. Stats must never emit Infinity.
"""
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.models import Base, Trade


def _request(role: str):
    return SimpleNamespace(state=SimpleNamespace(role=role))


def _user(uid: int):
    from app.database.models import User
    return User(id=uid, email=f"u{uid}@test", hashed_password="", is_active=True)


def _trade(trade_id: str, user_id, pnl=None, status="open"):
    return Trade(
        trade_id=trade_id, user_id=user_id, symbol="R_75", timeframe="300",
        direction="buy", contract_type="MULTUP", entry_price=100.0,
        stop_loss=95.0, take_profit=110.0, stake=10.0, pnl=pnl,
        status=status,
    )


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        session.add_all([
            _trade("own-1", 1),
            _trade("bot-1", None),
            _trade("other-1", 2),
        ])
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_admin_sees_own_and_bot_trades(db_session):
    from app.api.routes.trades import list_trades
    result = await list_trades(symbol=None, direction=None, status=None,
                               date_from=None, date_to=None, min_score=None,
                               page=1, page_size=50, db=db_session,
                               current_user=_user(1), request=_request("admin"))
    ids = {t["trade_id"] for t in result["trades"]}
    assert ids == {"own-1", "bot-1"}  # own + platform-level bot trades


@pytest.mark.asyncio
async def test_non_admin_sees_only_own_trades(db_session):
    from app.api.routes.trades import list_trades
    result = await list_trades(symbol=None, direction=None, status=None,
                               date_from=None, date_to=None, min_score=None,
                               page=1, page_size=50, db=db_session,
                               current_user=_user(2), request=_request("operator"))
    ids = {t["trade_id"] for t in result["trades"]}
    assert ids == {"other-1"}  # bot trades and other users' trades hidden


@pytest.mark.asyncio
async def test_non_admin_cannot_fetch_bot_trade(db_session):
    from fastapi import HTTPException
    from app.api.routes.trades import get_trade
    with pytest.raises(HTTPException) as exc:
        await get_trade(trade_id="bot-1", db=db_session,
                        current_user=_user(2), request=_request("operator"))
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_admin_can_fetch_bot_trade(db_session):
    from app.api.routes.trades import get_trade
    payload = await get_trade(trade_id="bot-1", db=db_session,
                              current_user=_user(1), request=_request("admin"))
    assert payload["trade_id"] == "bot-1"


async def _seed_closed(session, pnls):
    for i, pnl in enumerate(pnls):
        session.add(_trade(f"closed-{i}", 1, pnl=pnl, status="closed"))
    await session.commit()


@pytest.mark.asyncio
async def test_stats_profit_factor_null_when_no_losses(db_session):
    """C12: no losses → mathematically infinite PF → explicit null, never
    Infinity (invalid JSON)."""
    import json
    from app.api.routes.trades import trade_stats
    await _seed_closed(db_session, [50.0, 30.0, 20.0])
    payload = await trade_stats(symbol=None, date_from=None, date_to=None,
                                db=db_session, current_user=_user(1),
                                request=_request("admin"))
    assert payload["stats"]["profit_factor"] is None
    json.dumps(payload, allow_nan=False)  # must be strictly valid JSON


@pytest.mark.asyncio
async def test_stats_profit_factor_computed_with_losses(db_session):
    import json
    from app.api.routes.trades import trade_stats
    await _seed_closed(db_session, [100.0, -50.0, 50.0])
    payload = await trade_stats(symbol=None, date_from=None, date_to=None,
                                db=db_session, current_user=_user(1),
                                request=_request("admin"))
    assert payload["stats"]["profit_factor"] == 3.0
    json.dumps(payload, allow_nan=False)
