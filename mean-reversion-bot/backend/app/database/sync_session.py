"""Sync database session for modules that use synchronous SQLAlchemy ORM
(e.g. the cross-asset macro research routes and ResearchRunner).

The main app runs on async SQLAlchemy (aiosqlite/asyncpg), but the macro
research stack is written against the sync Session API. This module derives
a sync URL from settings.DATABASE_URL the same way the experiment scripts do.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings


def _sync_url(url: str) -> str:
    if url.startswith("sqlite+aiosqlite"):
        return url.replace("sqlite+aiosqlite", "sqlite", 1)
    if url.startswith("postgresql+asyncpg"):
        return url.replace("postgresql+asyncpg", "postgresql", 1)
    return url


sync_engine = create_engine(_sync_url(settings.DATABASE_URL), pool_pre_ping=True)
SyncSessionLocal = sessionmaker(bind=sync_engine, expire_on_commit=False)


def get_sync_db():
    """FastAPI dependency yielding a sync Session (commit-on-success)."""
    db: Session = SyncSessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
