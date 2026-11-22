"""Sync data/local.db (or any SQLite DB) columns with the ORM models.

SQLAlchemy's Base.metadata.create_all() creates missing TABLES but never adds
missing COLUMNS to existing tables, so an older database file crashes any
endpoint whose model grew new columns (e.g. the user_id added to PaperTrade).

This script compares every ORM table against the SQLite schema and issues
ALTER TABLE ... ADD COLUMN for columns that are missing. Only nullable /
default-carrying columns are expected to drift here; SQLite cannot add
NOT NULL columns without a default, and such a change would need a real
migration instead. Idempotent: running it on an up-to-date DB is a no-op.

Usage: ./.venv-mt5/Scripts/python.exe scripts/sync_sqlite_schema.py [db_path]
"""
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["SECRET_KEY"] = os.environ.get("SECRET_KEY", "test")
os.environ["ENVIRONMENT"] = os.environ.get("ENVIRONMENT", "development")
# The interactive shell may export DEBUG=release, which pydantic rejects.
os.environ["DEBUG"] = "false"

import sqlite3  # noqa: E402

from sqlalchemy.types import (  # noqa: E402
    BigInteger,
    Boolean,
    Float,
    Integer,
    Text,
)

from app.database.models import Base  # noqa: E402

DEFAULT_DB = BACKEND_ROOT / "data" / "local.db"

# SQLite type names for the column types used by the ORM models.
SQLITE_TYPE = {
    Integer: "INTEGER",
    BigInteger: "INTEGER",
    Boolean: "INTEGER",
    Float: "REAL",
    Text: "TEXT",
    str: "TEXT",
    float: "REAL",
    bool: "INTEGER",
    int: "INTEGER",
}


def column_ddl(column) -> str:
    py_type = column.type.python_type
    sql_type = SQLITE_TYPE.get(column.type.__class__, None) or SQLITE_TYPE.get(
        py_type, "TEXT"
    )
    parts = [column.name, sql_type]
    if column.server_default is not None and column.server_default.arg is not None:
        parts.append(f"DEFAULT {column.server_default.arg}")
    return " ".join(parts)


def main() -> int:
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    if not db_path.exists():
        print(f"{db_path} does not exist yet; create_all() will build it on startup")
        return 0

    conn = sqlite3.connect(db_path)
    changed = 0
    for table, model in Base.metadata.tables.items():
        db_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for column in model.columns:
            if column.name in db_cols:
                continue
            if column.nullable is False and column.server_default is None:
                print(
                    f"SKIP {table}.{column.name}: NOT NULL without default "
                    "cannot be added by SQLite ALTER TABLE — needs a migration"
                )
                continue
            ddl = f"ALTER TABLE {table} ADD COLUMN {column_ddl(column)}"
            print(ddl)
            conn.execute(ddl)
            changed += 1
    conn.commit()
    conn.close()
    print(f"done: {changed} column(s) added to {db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
