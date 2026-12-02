"""加载并执行 data/viya_media.sql。"""

from __future__ import annotations

import sqlite3

from api.config import SCHEMA_SQL_FILE

_cached_sql: str | None = None
_LEGACY_TABLE_RENAMES = (
    ("app_settings", "config"),
)


def schema_sql() -> str:
    global _cached_sql
    if _cached_sql is None:
        _cached_sql = SCHEMA_SQL_FILE.read_text(encoding="utf-8")
    return _cached_sql


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _rename_legacy_tables(connection: sqlite3.Connection) -> None:
    existing = _existing_tables(connection)
    for old, new in _LEGACY_TABLE_RENAMES:
        if old not in existing:
            continue
        if new not in existing:
            connection.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')
            existing.discard(old)
            existing.add(new)
            continue
        old_count = connection.execute(f'SELECT COUNT(*) FROM "{old}"').fetchone()[0]
        new_count = connection.execute(f'SELECT COUNT(*) FROM "{new}"').fetchone()[0]
        if new_count == 0 and old_count > 0:
            connection.execute(f'DROP TABLE "{new}"')
            connection.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')
        elif old_count == 0:
            connection.execute(f'DROP TABLE "{old}"')
        existing = _existing_tables(connection)


def apply_schema(connection: sqlite3.Connection) -> None:
    _rename_legacy_tables(connection)
    connection.executescript(schema_sql())
    _ensure_config_label_column(connection)


def _ensure_config_label_column(connection: sqlite3.Connection) -> None:
    if "config" not in _existing_tables(connection):
        return
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(config)").fetchall()
    }
    if "label" not in columns:
        connection.execute("ALTER TABLE config ADD COLUMN label TEXT NOT NULL DEFAULT ''")
    connection.execute("UPDATE config SET label = key WHERE TRIM(COALESCE(label, '')) = ''")
