"""Stage 1 regression: production startup must verify the migration head (P1).

Previously the check was pinned to revision 0003 while the chain head was
0006, so a stale database passed validation. The check must now resolve the
head dynamically from the migrations directory and fail loudly when the
database is missing, stale, or unreadable.
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.database import session as db_session


def test_alembic_head_resolved_dynamically():
    head = db_session._alembic_head_revision()
    assert head == "0006_model_schema_alignment"


async def _production_create_tables(monkeypatch):
    monkeypatch.setattr(db_session, "settings",
                        SimpleNamespace(is_production=True))
    await db_session.create_tables()


@pytest.mark.asyncio
async def test_production_startup_rejects_database_without_alembic_version(monkeypatch):
    """In-memory test DB has no alembic_version table: production startup must
    refuse to start with an actionable message."""
    with pytest.raises(RuntimeError) as exc:
        await _production_create_tables(monkeypatch)
    assert "alembic upgrade head" in str(exc.value)


@pytest.mark.asyncio
async def test_production_startup_accepts_head_revision(monkeypatch):
    async with db_session.engine.begin() as conn:
        await conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        await conn.execute(text("INSERT INTO alembic_version VALUES ('0006_model_schema_alignment')"))
    try:
        await _production_create_tables(monkeypatch)  # must not raise
    finally:
        async with db_session.engine.begin() as conn:
            await conn.execute(text("DROP TABLE alembic_version"))


@pytest.mark.asyncio
async def test_production_startup_rejects_stale_revision(monkeypatch):
    """The original defect: a DB pinned at 0003 must be reported with both
    revisions instead of silently passing."""
    async with db_session.engine.begin() as conn:
        await conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        await conn.execute(text("INSERT INTO alembic_version VALUES ('0003_instrument_catalog')"))
    try:
        with pytest.raises(RuntimeError) as exc:
            await _production_create_tables(monkeypatch)
        message = str(exc.value)
        assert "0003_instrument_catalog" in message
        assert "0006_model_schema_alignment" in message
    finally:
        async with db_session.engine.begin() as conn:
            await conn.execute(text("DROP TABLE alembic_version"))
