"""素材目录快照与媒体时长的持久化缓存。"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Callable, Optional

from api.config import VIYA_MEDIA_DB_FILE, ensure_data_dir
from api.services.schema import apply_schema

_lock = threading.RLock()
_LEGACY_TABLE_RENAMES = (
    ("material_snapshots", "cache_material_snapshots"),
    ("media_durations", "cache_media_durations"),
)


def _rename_legacy_tables(connection: sqlite3.Connection) -> None:
    existing = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    for old, new in _LEGACY_TABLE_RENAMES:
        if old in existing and new not in existing:
            connection.execute(f'ALTER TABLE "{old}" RENAME TO "{new}"')


def _connect() -> sqlite3.Connection:
    ensure_data_dir()
    connection = sqlite3.connect(str(VIYA_MEDIA_DB_FILE), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    _rename_legacy_tables(connection)
    apply_schema(connection)
    return connection


def directory_mtime_ns(folder: str | Path) -> int:
    try:
        path = Path(folder)
        if not path.is_dir():
            return 0
        return int(path.stat().st_mtime_ns)
    except OSError:
        return 0


def get_snapshot(
    category: str,
    folder: str | Path,
    with_duration: bool,
) -> Optional[list[dict[str, object]]]:
    folder_text = str(Path(folder).resolve())
    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT items_json, directory_mtime_ns FROM cache_material_snapshots "
            "WHERE category = ? AND folder = ? AND with_duration = ?",
            (category, folder_text, int(with_duration)),
        ).fetchone()
    if row is None:
        return None
    if int(row["directory_mtime_ns"] or 0) != directory_mtime_ns(folder_text):
        return None
    try:
        items = json.loads(str(row["items_json"]))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return items if isinstance(items, list) else None


def save_snapshot(
    category: str,
    folder: str | Path,
    with_duration: bool,
    items: list[dict[str, object]],
) -> None:
    folder_text = str(Path(folder).resolve())
    payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    with _lock, _connect() as connection:
        connection.execute(
            "INSERT INTO cache_material_snapshots "
            "(category, folder, with_duration, directory_mtime_ns, items_json, item_count) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(category, folder, with_duration) DO UPDATE SET "
            "directory_mtime_ns = excluded.directory_mtime_ns, "
            "items_json = excluded.items_json, item_count = excluded.item_count, "
            "updated_at = CURRENT_TIMESTAMP",
            (
                category,
                folder_text,
                int(with_duration),
                directory_mtime_ns(folder_text),
                payload,
                len(items),
            ),
        )
        connection.commit()


def get_snapshot_count(category: str, folder: str | Path) -> Optional[int]:
    folder_text = str(Path(folder).resolve())
    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT item_count, directory_mtime_ns FROM cache_material_snapshots "
            "WHERE category = ? AND folder = ? "
            "ORDER BY with_duration DESC LIMIT 1",
            (category, folder_text),
        ).fetchone()
    if row is None:
        return None
    if int(row["directory_mtime_ns"] or 0) != directory_mtime_ns(folder_text):
        return None
    return int(row["item_count"])


def get_or_probe_duration(
    path: str | Path,
    probe: Callable[[str], str],
) -> str:
    resolved = str(Path(path).resolve())
    try:
        stat = Path(resolved).stat()
    except OSError:
        return ""
    size = int(stat.st_size)
    mtime_ns = int(stat.st_mtime_ns)
    with _lock, _connect() as connection:
        row = connection.execute(
            "SELECT file_size, file_mtime_ns, duration_text FROM cache_media_durations WHERE path = ?",
            (resolved,),
        ).fetchone()
    if (
        row is not None
        and int(row["file_size"]) == size
        and int(row["file_mtime_ns"]) == mtime_ns
    ):
        return str(row["duration_text"])

    duration = str(probe(resolved) or "")
    with _lock, _connect() as connection:
        connection.execute(
            "INSERT INTO cache_media_durations(path, file_size, file_mtime_ns, duration_text) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
            "file_size = excluded.file_size, file_mtime_ns = excluded.file_mtime_ns, "
            "duration_text = excluded.duration_text, updated_at = CURRENT_TIMESTAMP",
            (resolved, size, mtime_ns, duration),
        )
        connection.commit()
    return duration
