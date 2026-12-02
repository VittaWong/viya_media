"""本地文案与提示词模板数据库的读写。"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from api.config import VIYA_AI_DRAW_DB_FILE, VIYA_MEDIA_DB_FILE, ensure_data_dir
from api.services.schema import apply_schema


_LEGACY_TABLE_RENAMES = (
    ("scripts", "content_video_text"),
    ("articles", "content_article"),
    ("content_articles", "content_article"),
    ("templates_articles", "template_article"),
    ("templates_article", "template_article"),
    ("copywriting_templates", "templates_copywriting"),
    ("prompt_templates", "template_video_text"),
    ("templates_prompt", "template_video_text"),
    ("templates_video_text", "template_video_text"),
    ("music_prompt_templates", "template_music_prompt"),
    ("templates_music_prompt", "template_music_prompt"),
    ("image_prompts", "template_image_prompt"),
    ("templates_image_prompts", "template_image_prompt"),
    ("templates_image_prompt", "template_image_prompt"),
    ("video_edit_templates", "template_video_draft"),
    ("templates_video_edit", "template_video_draft"),
    ("templates_video_draft", "template_video_draft"),
    ("content_lyrics", "content_music_text"),
)

_COPYWRITING_CATEGORY = "文案模板"
_MUSIC_CATEGORY = "音乐提示词模板"


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _rename_legacy_tables(connection: sqlite3.Connection) -> None:
    """把旧表名改成新表名，避免 CREATE 先建出空表。"""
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


def _migrate_legacy_templates(connection: sqlite3.Connection) -> None:
    """把旧 templates_copywriting 并入 template_video_text，音乐行拆到独立表。"""
    now = _now()
    copied = False
    for table_name in ("templates_copywriting", "copywriting_templates"):
        if table_name not in _existing_tables(connection):
            continue
        try:
            rows = connection.execute(
                f'SELECT name, prompt FROM "{table_name}" ORDER BY id'
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        if rows and not copied:
            connection.execute(
                "DELETE FROM template_video_text WHERE category = ?",
                (_COPYWRITING_CATEGORY,),
            )
            connection.executemany(
                "INSERT INTO template_video_text"
                "(category, name, prompt, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                [
                    (_COPYWRITING_CATEGORY, str(row["name"]), str(row["prompt"]), now, now)
                    for row in rows
                ],
            )
            copied = True
        connection.execute(f'DROP TABLE "{table_name}"')

    try:
        music_rows = connection.execute(
            "SELECT name, prompt FROM template_video_text WHERE category = ? ORDER BY id",
            (_MUSIC_CATEGORY,),
        ).fetchall()
    except sqlite3.OperationalError:
        music_rows = []
    if music_rows:
        music_count = connection.execute(
            "SELECT COUNT(*) FROM template_music_prompt"
        ).fetchone()[0]
        if not music_count:
            for row in music_rows:
                name = str(row["name"])
                raw_prompt = str(row["prompt"])
                try:
                    data = json.loads(raw_prompt)
                except (TypeError, ValueError, json.JSONDecodeError):
                    data = {"prompt": raw_prompt}
                if not isinstance(data, dict):
                    data = {"prompt": raw_prompt}
                connection.execute(
                    "INSERT OR IGNORE INTO template_music_prompt "
                    "(name, prompt, filename, duration, count, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        name,
                        str(data.get("prompt", raw_prompt)),
                        str(data.get("filename", name)),
                        float(data.get("duration", 20.0) or 20.0),
                        int(data.get("count", 1) or 1),
                        now,
                        now,
                    ),
                )
        connection.execute(
            "DELETE FROM template_video_text WHERE category = ?",
            (_MUSIC_CATEGORY,),
        )
    connection.commit()


def _connect() -> sqlite3.Connection:
    ensure_data_dir()
    connection = sqlite3.connect(str(VIYA_MEDIA_DB_FILE), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    _rename_legacy_tables(connection)
    _rebuild_legacy_content_video_ai(connection)
    apply_schema(connection)
    _migrate_legacy_templates(connection)
    _ensure_article_person_columns(connection)
    _ensure_voiceover_column(connection)
    _ensure_comment_column(connection)
    _ensure_enabled_column(connection)
    _ensure_subtitle_columns(connection)
    _ensure_content_video_ai_generated_column(connection)
    _ensure_content_video_ai_video_generated_column(connection)
    _ensure_article_image_generated_column(connection)
    _ensure_article_cdn_uploaded_column(connection)
    _rename_music_template_columns(connection)
    _ensure_music_template_columns(connection)
    _migrate_articles_to_markdown(connection)
    _migrate_template_image_prompt(connection)
    _migrate_content_ai_draw(connection)
    _seed_content_ai_draw_generated(connection)
    _migrate_split_content_media(connection)
    _migrate_template_article_drop_selected(connection)
    _migrate_template_article_rename_fields(connection)
    from api.services.app_setting import migrate_legacy_catalog_config

    migrate_legacy_catalog_config()
    _migrate_lyrics_from_catalog_dir(connection)
    connection.commit()
    return connection


def _rebuild_legacy_content_video_ai(connection: sqlite3.Connection) -> None:
    """content_video_ai 改为段落 JSON 结构前的旧表直接重建（该表为新功能、无历史数据）。"""
    if "content_video_ai" not in _existing_tables(connection):
        return
    col_names = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(content_video_ai)").fetchall()
    }
    if "voiceover" in col_names or "comment" in col_names:
        connection.execute("DROP TABLE content_video_ai")


def _ensure_content_video_ai_generated_column(connection: sqlite3.Connection) -> None:
    """确保 content_video_ai 表存在 image_generated（是否已生成图片）列。"""
    if "content_video_ai" not in _existing_tables(connection):
        return
    cols = connection.execute("PRAGMA table_info(content_video_ai)").fetchall()
    col_names = [str(row["name"]) for row in cols]
    if "image_generated" in col_names:
        return
    if "video_generated" in col_names:
        connection.execute(
            "ALTER TABLE content_video_ai RENAME COLUMN video_generated TO image_generated"
        )
    else:
        connection.execute(
            "ALTER TABLE content_video_ai ADD COLUMN image_generated INTEGER NOT NULL DEFAULT 0"
        )
    connection.commit()


def _ensure_content_video_ai_video_generated_column(connection: sqlite3.Connection) -> None:
    """确保 content_video_ai 表存在 video_generated（是否已生成视频）列。"""
    if "content_video_ai" not in _existing_tables(connection):
        return
    cols = connection.execute("PRAGMA table_info(content_video_ai)").fetchall()
    col_names = [str(row["name"]) for row in cols]
    if "video_generated" in col_names:
        return
    connection.execute(
        "ALTER TABLE content_video_ai ADD COLUMN video_generated INTEGER NOT NULL DEFAULT 0"
    )
    connection.commit()


def _ensure_voiceover_column(connection: sqlite3.Connection) -> None:
    """确保 scripts 表存在 voiceover 列。"""
    try:
        cols = connection.execute("PRAGMA table_info(content_video_text)").fetchall()
        col_names = [str(row["name"]) for row in cols]
        if "voiceover" not in col_names:
            connection.execute(
                "ALTER TABLE content_video_text ADD COLUMN voiceover TEXT NOT NULL DEFAULT ''"
            )
    except sqlite3.OperationalError:
        pass


def _ensure_comment_column(connection: sqlite3.Connection) -> None:
    """确保 scripts 表存在 comment 列，并迁移旧 comment_prompt 数据。"""
    try:
        cols = connection.execute("PRAGMA table_info(content_video_text)").fetchall()
        col_names = [str(row["name"]) for row in cols]
        if "comment" not in col_names:
            connection.execute(
                "ALTER TABLE content_video_text ADD COLUMN comment TEXT NOT NULL DEFAULT ''"
            )
        if "comment_prompt" in col_names:
            connection.execute(
                "UPDATE content_video_text SET comment = comment_prompt "
                "WHERE TRIM(COALESCE(comment, '')) = ''"
            )
    except sqlite3.OperationalError:
        pass


def _ensure_enabled_column(connection: sqlite3.Connection) -> None:
    """确保 scripts 表存在默认关闭的 enabled 列。"""
    try:
        cols = connection.execute("PRAGMA table_info(content_video_text)").fetchall()
        col_names = [str(row["name"]) for row in cols]
        if "enabled" not in col_names:
            connection.execute(
                "ALTER TABLE content_video_text ADD COLUMN enabled INTEGER NOT NULL DEFAULT 0"
            )
    except sqlite3.OperationalError:
        pass


def _ensure_subtitle_columns(connection: sqlite3.Connection) -> None:
    """确保 content_video_text 表存在 subtitle1/subtitle2 列。"""
    try:
        col_names = [
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(content_video_text)").fetchall()
        ]
        for column in ("subtitle1", "subtitle2"):
            if column not in col_names:
                connection.execute(
                    f"ALTER TABLE content_video_text ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                )
    except sqlite3.OperationalError:
        pass


def _music_template_payload(name: str, data: dict[str, object] | None) -> dict[str, object]:
    """把模板整理成可落库、可回显的完整表单。"""
    raw = data if isinstance(data, dict) else {}
    seed_value = raw.get("seed", -1)
    try:
        seed = int(seed_value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        seed = -1
    guidance = raw.get("cfg", 4)
    try:
        cfg = float(guidance)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        cfg = 4.0
    return {
        "music_text": str(raw.get("music_text") or ""),
        "prompt": str(raw.get("prompt") or ""),
        "gender": str(raw.get("gender") or "female"),
        "steps": int(raw.get("steps") or 70),
        "cfg": cfg,
        "bpm": int(raw.get("bpm") or 80),
        "music_key": str(raw.get("music_key") or "G Major"),
        "paihao": int(raw.get("paihao") or 4),
        "seed": seed,
        "duration": float(raw.get("duration") or 20.0),
        "filename": str(raw.get("filename") or name or "song"),
        "count": int(raw.get("count") or 1),
    }


def _decode_music_template_data(raw: object) -> dict[str, object]:
    text = str(raw or "").strip()
    if not text or text == "{}":
        return {}
    try:
        decoded = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _rename_music_template_columns(connection: sqlite3.Connection) -> None:
    """把音乐模板旧列名改成新列名。"""
    try:
        cols = connection.execute("PRAGMA table_info(template_music_prompt)").fetchall()
    except sqlite3.OperationalError:
        return
    names = {str(row["name"]) for row in cols}
    if not names:
        return
    for old, new in (
        ("lyrics", "music_text"),
        ("inference_steps", "steps"),
        ("guidance_scale", "cfg"),
        ("time_signature", "paihao"),
        ("key_scale", "music_key"),
    ):
        if old in names and new not in names:
            connection.execute(
                f'ALTER TABLE template_music_prompt RENAME COLUMN "{old}" TO "{new}"'
            )
            names.discard(old)
            names.add(new)


def _ensure_music_template_columns(connection: sqlite3.Connection) -> None:
    """为旧库补齐音乐模板字段，并把 JSON data 展开到列。"""
    try:
        cols = connection.execute("PRAGMA table_info(template_music_prompt)").fetchall()
    except sqlite3.OperationalError:
        return
    col_names = [str(row["name"]) for row in cols]
    if not col_names:
        return
    added_any = False
    extra_columns = (
        ("music_text", "TEXT NOT NULL DEFAULT ''"),
        ("gender", "TEXT NOT NULL DEFAULT 'female'"),
        ("steps", "INTEGER NOT NULL DEFAULT 70"),
        ("cfg", "REAL NOT NULL DEFAULT 4"),
        ("bpm", "INTEGER NOT NULL DEFAULT 80"),
        ("music_key", "TEXT NOT NULL DEFAULT 'G Major'"),
        ("paihao", "INTEGER NOT NULL DEFAULT 4"),
        ("seed", "INTEGER NOT NULL DEFAULT -1"),
        ("data", "TEXT NOT NULL DEFAULT '{}'"),
    )
    for name, definition in extra_columns:
        if name not in col_names:
            connection.execute(
                f"ALTER TABLE template_music_prompt ADD COLUMN {name} {definition}"
            )
            added_any = True
    if not added_any:
        return
    rows = connection.execute("SELECT * FROM template_music_prompt").fetchall()
    for row in rows:
        merged = {key: row[key] for key in row.keys() if key not in {"id", "created_at", "updated_at"}}
        merged.update(_decode_music_template_data(merged.get("data")))
        payload = _music_template_payload(str(row["name"]), merged)
        connection.execute(
            """
            UPDATE template_music_prompt
            SET music_text = ?, prompt = ?, gender = ?, steps = ?,
                cfg = ?, bpm = ?, music_key = ?, paihao = ?,
                seed = ?, filename = ?, duration = ?, count = ?, data = ?
            WHERE id = ?
            """,
            (
                payload["music_text"],
                payload["prompt"],
                payload["gender"],
                payload["steps"],
                payload["cfg"],
                payload["bpm"],
                payload["music_key"],
                payload["paihao"],
                payload["seed"],
                payload["filename"],
                payload["duration"],
                payload["count"],
                json.dumps(payload, ensure_ascii=False),
                row["id"],
            ),
        )


def _ensure_article_image_generated_column(connection: sqlite3.Connection) -> None:
    """确保 content_article 表存在 image_generated 列（生成图片标记）。"""
    try:
        col_names = [
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(content_article)").fetchall()
        ]
        if col_names and "image_generated" not in col_names:
            connection.execute(
                "ALTER TABLE content_article ADD COLUMN image_generated INTEGER NOT NULL DEFAULT 0"
            )
    except sqlite3.OperationalError:
        pass


def _ensure_article_cdn_uploaded_column(connection: sqlite3.Connection) -> None:
    """确保 content_article 表存在 cdn_uploaded 列（配图已上传CDN标记）。"""
    try:
        col_names = [
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(content_article)").fetchall()
        ]
        if col_names and "cdn_uploaded" not in col_names:
            connection.execute(
                "ALTER TABLE content_article ADD COLUMN cdn_uploaded INTEGER NOT NULL DEFAULT 0"
            )
    except sqlite3.OperationalError:
        pass


def _migrate_articles_to_markdown(connection: sqlite3.Connection) -> None:
    """将旧文章表重建为以 Markdown 为唯一正文源的结构。"""
    try:
        columns = connection.execute("PRAGMA table_info(content_article)").fetchall()
    except sqlite3.OperationalError:
        return
    names = {str(row["name"]) for row in columns}
    target = {"id", "title", "markdown", "enabled", "image_generated", "cdn_uploaded", "created_at", "updated_at"}
    if names == target:
        return

    markdown_expression = "markdown" if "markdown" in names else "''"
    enabled_expression = "enabled" if "enabled" in names else "1"
    image_generated_expression = "image_generated" if "image_generated" in names else "0"
    cdn_uploaded_expression = "cdn_uploaded" if "cdn_uploaded" in names else "0"
    created_expression = "created_at" if "created_at" in names else "CURRENT_TIMESTAMP"
    updated_expression = "updated_at" if "updated_at" in names else created_expression
    connection.execute("DROP TABLE IF EXISTS articles_markdown_new")
    connection.execute(
        "CREATE TABLE articles_markdown_new ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "title TEXT NOT NULL, "
        "markdown TEXT NOT NULL, "
        "enabled INTEGER NOT NULL DEFAULT 1, "
        "image_generated INTEGER NOT NULL DEFAULT 0, "
        "cdn_uploaded INTEGER NOT NULL DEFAULT 0, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO articles_markdown_new(id, title, markdown, enabled, image_generated, cdn_uploaded, created_at, updated_at) "
        f"SELECT id, title, {markdown_expression}, {enabled_expression}, {image_generated_expression}, {cdn_uploaded_expression}, "
        f"{created_expression}, {updated_expression} FROM content_article "
        f"WHERE TRIM(COALESCE({markdown_expression}, '')) <> ''"
    )
    connection.execute("DROP TABLE content_article")
    connection.execute("ALTER TABLE articles_markdown_new RENAME TO content_article")


def _migrate_template_image_prompt(connection: sqlite3.Connection) -> None:
    """补齐图片提示词整数主键，并去掉已废弃的 source 路径列。"""
    try:
        columns = connection.execute("PRAGMA table_info(template_image_prompt)").fetchall()
    except sqlite3.OperationalError:
        return
    names = {str(row["name"]) for row in columns}
    target = {"id", "prompt", "generated", "created_at", "updated_at"}
    if not names or names == target:
        return
    id_expression = "id" if "id" in names else "NULL"
    prompt_expression = "prompt" if "prompt" in names else "''"
    generated_expression = "generated" if "generated" in names else "0"
    created_expression = "created_at" if "created_at" in names else "''"
    updated_expression = "updated_at" if "updated_at" in names else created_expression
    connection.execute("DROP TABLE IF EXISTS template_image_prompt_new")
    connection.execute(
        "CREATE TABLE template_image_prompt_new ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "prompt TEXT NOT NULL, "
        "generated INTEGER NOT NULL DEFAULT 0, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO template_image_prompt_new(id, prompt, generated, created_at, updated_at) "
        f"SELECT {id_expression}, {prompt_expression}, {generated_expression}, "
        f"{created_expression}, {updated_expression} FROM template_image_prompt "
        f"WHERE TRIM(COALESCE({prompt_expression}, '')) <> ''"
    )
    connection.execute("DROP TABLE template_image_prompt")
    connection.execute("ALTER TABLE template_image_prompt_new RENAME TO template_image_prompt")


_AI_DRAW_FIELDS = (
    "title",
    "product_name",
    "keyword",
    "tag",
    "content",
    "prompt",
    "source_path",
)
_AI_DRAW_ID_RE = re.compile(r"^\d{5}$")


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {
            str(row["name"] if isinstance(row, sqlite3.Row) else row[1])
            for row in connection.execute(f'PRAGMA table_info("{table}")')
        }
    except sqlite3.OperationalError:
        return set()


def _ensure_content_ai_draw_columns(connection: sqlite3.Connection) -> None:
    columns = _table_columns(connection, "content_ai_draw")
    if not columns:
        return
    extras = (
        ("source_path", "TEXT NOT NULL DEFAULT ''"),
        ("disk_url", "TEXT NOT NULL DEFAULT ''"),
        ("xiaohongshu", "INTEGER NOT NULL DEFAULT 0"),
        ("product", "INTEGER NOT NULL DEFAULT 0"),
        ("generated", "INTEGER NOT NULL DEFAULT 0"),
        ("created_at", "TEXT NOT NULL DEFAULT ''"),
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
    )
    for name, definition in extras:
        if name not in columns:
            connection.execute(
                f"ALTER TABLE content_ai_draw ADD COLUMN {name} {definition}"
            )


def _copy_ai_draw_rows(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    source_table: str,
) -> int:
    source_columns = _table_columns(source, source_table)
    if not source_columns:
        return 0
    now = _now()
    select_cols = ["id"] + list(_AI_DRAW_FIELDS) + [
        "disk_url",
        "xiaohongshu",
        "product",
        "generated",
        "created_at",
        "updated_at",
    ]
    expressions = [
        col if col in source_columns else ("0" if col in {"xiaohongshu", "product", "generated"} else "''")
        for col in select_cols
    ]
    rows = source.execute(
        f"SELECT {', '.join(expressions)} FROM {source_table} ORDER BY id"
    ).fetchall()
    columns = select_cols
    inserted = 0
    for row in rows:
        record = {name: row[index] for index, name in enumerate(columns)}
        item_id = str(record["id"] or "").strip()
        if not item_id:
            continue
        exists = target.execute(
            "SELECT id FROM content_ai_draw WHERE id = ?",
            (item_id,),
        ).fetchone()
        if exists:
            continue
        created_at = str(record["created_at"] or "").strip() or now
        updated_at = str(record["updated_at"] or "").strip() or created_at
        target.execute(
            "INSERT INTO content_ai_draw "
            "(id, title, product_name, keyword, tag, content, prompt, source_path, "
            "disk_url, xiaohongshu, product, generated, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                *(str(record[name] or "").strip() for name in _AI_DRAW_FIELDS),
                str(record["disk_url"] or "").strip(),
                1 if record["xiaohongshu"] else 0,
                1 if record["product"] else 0,
                1,
                created_at,
                updated_at,
            ),
        )
        inserted += 1
    return inserted


def _migrate_content_ai_draw(connection: sqlite3.Connection) -> None:
    """补列，并把独立 viya_ai_draw.db / 旧表迁进 content_ai_draw。"""
    _ensure_content_ai_draw_columns(connection)
    existing = _existing_tables(connection)
    for old_name in ("ai_draw", "content_ai_draws"):
        if old_name in existing and old_name != "content_ai_draw":
            _copy_ai_draw_rows(connection, connection, old_name)
            connection.execute(f'DROP TABLE "{old_name}"')
            existing = _existing_tables(connection)
    if not VIYA_AI_DRAW_DB_FILE.exists():
        return
    source = sqlite3.connect(str(VIYA_AI_DRAW_DB_FILE), timeout=10)
    source.row_factory = sqlite3.Row
    try:
        source_tables = {
            str(row[0])
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "ai_draw" not in source_tables:
            return
        copied = _copy_ai_draw_rows(source, connection, "ai_draw")
        if copied or connection.execute(
            "SELECT COUNT(*) FROM content_ai_draw"
        ).fetchone()[0]:
            try:
                source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass
            source.close()
            source = None
            _archive_legacy_ai_draw_db()
    finally:
        if source is not None:
            source.close()


def _archive_legacy_ai_draw_db() -> None:
    if not VIYA_AI_DRAW_DB_FILE.exists():
        return
    bak = VIYA_AI_DRAW_DB_FILE.with_name("viya_ai_draw.db.bak")
    try:
        if bak.exists():
            bak.unlink()
        VIYA_AI_DRAW_DB_FILE.rename(bak)
    except OSError:
        return
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(VIYA_AI_DRAW_DB_FILE) + suffix)
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass


def _seed_content_ai_draw_generated(connection: sqlite3.Connection) -> None:
    """一次性把迁入的旧 AI 绘图素材标为已生成。"""
    if "content_ai_draw" not in _existing_tables(connection):
        return
    if "config" not in _existing_tables(connection):
        return
    seeded = connection.execute(
        "SELECT value FROM config WHERE key = ?",
        ("content_ai_draw_generated_seeded",),
    ).fetchone()
    if seeded:
        return
    connection.execute("UPDATE content_ai_draw SET generated = 1")
    connection.execute(
        "INSERT OR REPLACE INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?)",
        ("content_ai_draw_generated_seeded", "content_ai_draw 旧数据已标为已生成", "1", _now()),
    )


def normalize_content_ai_draw_id(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if _AI_DRAW_ID_RE.match(text):
        return text
    if text.isdigit():
        return f"{int(text):05d}"
    return None


_AI_DRAW_SELECT = (
    "id, title, product_name, keyword, tag, content, prompt, source_path, disk_url, "
    "xiaohongshu, product, generated"
)


def _content_ai_draw_item(row: sqlite3.Row, index: int) -> dict[str, object]:
    return {
        "id": str(row["id"]),
        "index": index,
        "title": str(row["title"] or ""),
        "product_name": str(row["product_name"] or ""),
        "keyword": str(row["keyword"] or ""),
        "tag": str(row["tag"] or ""),
        "content": str(row["content"] or ""),
        "prompt": str(row["prompt"] or ""),
        "source_path": str(row["source_path"] or ""),
        "disk_url": str(row["disk_url"] or ""),
        "xiaohongshu": bool(row["xiaohongshu"]),
        "product": bool(row["product"]),
        "generated": bool(row["generated"]),
    }


def list_content_ai_draw(
    generated: Optional[bool] = None,
    xiaohongshu: Optional[bool] = None,
    product: Optional[bool] = None,
) -> list[dict[str, object]]:
    sql = (
        f"SELECT {_AI_DRAW_SELECT} "
        "FROM content_ai_draw"
    )
    params: list[object] = []
    wheres: list[str] = []
    if generated is not None:
        wheres.append("generated = ?")
        params.append(1 if generated else 0)
    if xiaohongshu is not None:
        wheres.append("xiaohongshu = ?")
        params.append(1 if xiaohongshu else 0)
    if product is not None:
        wheres.append("product = ?")
        params.append(1 if product else 0)
    if wheres:
        sql += " WHERE " + " AND ".join(wheres)
    sql += " ORDER BY CAST(id AS INTEGER) DESC, id DESC"
    with _connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [_content_ai_draw_item(row, index) for index, row in enumerate(rows, start=1)]


def add_content_ai_draw(payload: dict) -> dict[str, object]:
    now = _now()
    fields = {name: str(payload.get(name) or "").strip() for name in _AI_DRAW_FIELDS}
    if not fields["prompt"]:
        raise ValueError("图片提示词不能为空")
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO content_ai_draw "
            "(title, product_name, keyword, tag, content, prompt, source_path, generated, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (
                fields["title"],
                fields["product_name"],
                fields["keyword"],
                fields["tag"],
                fields["content"],
                fields["prompt"],
                fields["source_path"],
                now,
                now,
            ),
        )
        row = connection.execute(
            f"SELECT {_AI_DRAW_SELECT} "
            "FROM content_ai_draw WHERE rowid = ?",
            (cursor.lastrowid,),
        ).fetchone()
        connection.commit()
    return _content_ai_draw_item(row, 0)


def update_content_ai_draw(payload: dict) -> dict[str, object]:
    item_id = normalize_content_ai_draw_id(payload.get("id"))
    if item_id is None:
        raise KeyError("请选择要编辑的图片提示词")
    fields = {name: str(payload.get(name) or "").strip() for name in _AI_DRAW_FIELDS}
    if not fields["prompt"]:
        raise ValueError("图片提示词不能为空")
    now = _now()
    with _connect() as connection:
        exists = connection.execute(
            "SELECT id FROM content_ai_draw WHERE id = ?",
            (item_id,),
        ).fetchone()
        if not exists:
            raise KeyError("未找到选中的图片提示词")
        connection.execute(
            "UPDATE content_ai_draw SET title = ?, product_name = ?, keyword = ?, "
            "tag = ?, content = ?, prompt = ?, source_path = ?, updated_at = ? WHERE id = ?",
            (
                fields["title"],
                fields["product_name"],
                fields["keyword"],
                fields["tag"],
                fields["content"],
                fields["prompt"],
                fields["source_path"],
                now,
                item_id,
            ),
        )
        row = connection.execute(
            f"SELECT {_AI_DRAW_SELECT} "
            "FROM content_ai_draw WHERE id = ?",
            (item_id,),
        ).fetchone()
        connection.commit()
    return _content_ai_draw_item(row, 0)


def delete_content_ai_draw(ids: list[object]) -> int:
    keep = [normalize_content_ai_draw_id(value) for value in ids]
    keep = [item_id for item_id in keep if item_id]
    if not keep:
        return 0
    placeholders = ",".join("?" * len(keep))
    with _connect() as connection:
        cursor = connection.execute(
            f"DELETE FROM content_ai_draw WHERE id IN ({placeholders})",
            keep,
        )
        connection.commit()
        return int(cursor.rowcount)


def set_content_ai_draw_disk_urls(urls: dict[str, str]) -> None:
    now = _now()
    with _connect() as connection:
        for item_id, url in urls.items():
            normalized = normalize_content_ai_draw_id(item_id)
            link = str(url or "").strip()
            if not normalized or not link:
                continue
            connection.execute(
                "UPDATE content_ai_draw SET disk_url = ?, updated_at = ? WHERE id = ?",
                (link, now, normalized),
            )
        connection.commit()


def set_content_ai_draw_flag(ids: list[object], field: str, value: bool) -> None:
    column = str(field or "").strip()
    if column not in {"generated", "xiaohongshu", "product"}:
        raise ValueError("不支持的状态字段")
    keep = [normalize_content_ai_draw_id(item) for item in ids]
    keep = [item_id for item_id in keep if item_id]
    if not keep:
        return
    now = _now()
    placeholders = ",".join("?" * len(keep))
    with _connect() as connection:
        connection.execute(
            f"UPDATE content_ai_draw SET {column} = ?, updated_at = ? "
            f"WHERE id IN ({placeholders})",
            [1 if value else 0, now, *keep],
        )
        connection.commit()


def set_content_ai_draw_generated(ids: list[object], generated: bool) -> None:
    set_content_ai_draw_flag(ids, "generated", generated)


def add_content_ai_draw_list(items: list[dict]) -> list[dict[str, object]]:
    added: list[dict[str, object]] = []
    now = _now()
    with _connect() as connection:
        existing = {
            str(row["prompt"] or "").strip()
            for row in connection.execute("SELECT prompt FROM content_ai_draw")
        }
        for item in items:
            fields = {name: str(item.get(name) or "").strip() for name in _AI_DRAW_FIELDS}
            prompt = fields["prompt"]
            if not prompt or prompt in existing:
                continue
            cursor = connection.execute(
                "INSERT INTO content_ai_draw "
                "(title, product_name, keyword, tag, content, prompt, source_path, generated, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    fields["title"],
                    fields["product_name"],
                    fields["keyword"],
                    fields["tag"],
                    fields["content"],
                    prompt,
                    fields["source_path"],
                    now,
                    now,
                ),
            )
            row = connection.execute(
                f"SELECT {_AI_DRAW_SELECT} "
                "FROM content_ai_draw WHERE rowid = ?",
                (cursor.lastrowid,),
            ).fetchone()
            existing.add(prompt)
            added.append(_content_ai_draw_item(row, 0))
        connection.commit()
    return added


_CONTENT_MEDIA_SPLIT = (
    ("图片素材", "content_image"),
    ("音乐素材", "content_music"),
    ("歌曲素材", "content_music"),
    ("视频素材", "content_video"),
)
_CONTENT_FILE_TABLES = frozenset(table for _, table in _CONTENT_MEDIA_SPLIT)


def _migrate_split_content_media(connection: sqlite3.Connection) -> None:
    """把旧 content_media 按类别拆到独立表后删除原表。"""
    existing = _existing_tables(connection)
    if "content_media" not in existing:
        return
    for category, table in _CONTENT_MEDIA_SPLIT:
        if table not in existing:
            continue
        connection.execute(
            f'INSERT OR IGNORE INTO "{table}"(name, path, created_at, updated_at) '
            "SELECT name, path, created_at, updated_at FROM content_media WHERE category = ?",
            (category,),
        )
    connection.execute("DROP TABLE content_media")


def _migrate_template_article_drop_selected(connection: sqlite3.Connection) -> None:
    """去掉 template_article.selected，当前选择改存 config。"""
    if "template_article" not in _existing_tables(connection):
        return
    try:
        columns = connection.execute("PRAGMA table_info(template_article)").fetchall()
    except sqlite3.OperationalError:
        return
    names = {str(col[1]) for col in columns}
    if "selected" not in names:
        return
    from api.services.app_setting import KEY_ARTICLE_TEMPLATE_SETTING

    selected_id: object = "random"
    try:
        row = connection.execute(
            "SELECT id, name FROM template_article "
            "WHERE selected = 1 AND name != 'random' ORDER BY id LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    if row:
        selected_id = int(row["id"])
    existing = connection.execute(
        "SELECT value FROM config WHERE key = ?",
        (KEY_ARTICLE_TEMPLATE_SETTING,),
    ).fetchone()
    should_write = True
    if existing is not None:
        try:
            saved = json.loads(str(existing["value"]))
        except (TypeError, ValueError, json.JSONDecodeError):
            saved = None
        if isinstance(saved, dict) and "id" in saved:
            should_write = False
    if should_write:
        now = _now()
        connection.execute(
            "INSERT INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET "
            "label = excluded.label, value = excluded.value, updated_at = excluded.updated_at",
            (
                KEY_ARTICLE_TEMPLATE_SETTING,
                "文章模板设置",
                json.dumps({"id": selected_id}, ensure_ascii=False),
                now,
            ),
        )
    created_expression = "created_at" if "created_at" in names else "''"
    updated_expression = "updated_at" if "updated_at" in names else "''"
    connection.execute("DROP TABLE IF EXISTS template_article_new")
    connection.execute(
        "CREATE TABLE template_article_new ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT NOT NULL UNIQUE, "
        "label TEXT NOT NULL, "
        "html TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO template_article_new(id, name, label, html, created_at, updated_at) "
        f"SELECT id, name, label, html, {created_expression}, {updated_expression} "
        "FROM template_article WHERE name != 'random'"
    )
    connection.execute("DROP TABLE template_article")
    connection.execute("ALTER TABLE template_article_new RENAME TO template_article")


def _migrate_template_article_rename_fields(connection: sqlite3.Connection) -> None:
    """template_article：name => key，label => name。"""
    if "template_article" not in _existing_tables(connection):
        return
    try:
        columns = connection.execute("PRAGMA table_info(template_article)").fetchall()
    except sqlite3.OperationalError:
        return
    names = {str(col[1]) for col in columns}
    if "label" not in names or "key" in names:
        return
    connection.execute('ALTER TABLE template_article RENAME COLUMN name TO "key"')
    connection.execute("ALTER TABLE template_article RENAME COLUMN label TO name")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


VIDEO_TEXT_REF_PREFIX = "db://content_video_text/"
VIDEO_TEXT_REF_PREFIXES = (VIDEO_TEXT_REF_PREFIX, "db://scripts/")
ARTICLE_REF_PREFIX = "db://content_article/"
ARTICLE_REF_PREFIXES = (ARTICLE_REF_PREFIX, "db://content_articles/", "db://articles/")


def is_content_video_text_ref(value: str) -> bool:
    text = str(value or "").strip()
    if text.startswith(VIDEO_TEXT_REF_PREFIXES):
        return True
    return text.isdigit()


def content_video_text_ref(video_text_id: int) -> str:
    return f"{VIDEO_TEXT_REF_PREFIX}{int(video_text_id)}"


def content_video_text_id_from_ref(ref: str) -> int:
    text = str(ref or "").strip()
    for prefix in VIDEO_TEXT_REF_PREFIXES:
        if text.startswith(prefix):
            return int(text[len(prefix) :])
    if text.isdigit():
        return int(text)
    raise ValueError(f"不是有效的文案数据库引用：{ref}")


def coerce_content_video_text_ref(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("db://"):
        return text
    return content_video_text_ref(int(text))


def is_content_article_ref(value: str) -> bool:
    text = str(value or "").strip()
    if text.startswith(ARTICLE_REF_PREFIXES):
        return True
    return text.isdigit()


def content_article_ref(article_id: int) -> str:
    return f"{ARTICLE_REF_PREFIX}{int(article_id)}"


def content_article_id_from_ref(ref: str) -> int:
    text = str(ref or "").strip()
    for prefix in ARTICLE_REF_PREFIXES:
        if text.startswith(prefix):
            return int(text[len(prefix) :])
    if text.isdigit():
        return int(text)
    raise ValueError(f"不是有效的文章数据库引用：{ref}")


def coerce_content_article_ref(value: object) -> str:
    text = str(value or "").strip()
    if text.startswith("db://"):
        return text
    return content_article_ref(int(text))


def list_content_video_text() -> list[tuple[str, str, str, str, str, str, str, bool]]:
    """返回 [(标题, 数据库引用, 内容, 配音, 评论区引导语, 小标题1, 小标题2, 是否启用)]，按 ID 倒序。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, title, content, voiceover, comment, subtitle1, subtitle2, enabled "
            "FROM content_video_text ORDER BY id DESC"
        ).fetchall()
    return [
        (
            str(row["title"]),
            content_video_text_ref(int(row["id"])),
            str(row["content"]),
            str(row["voiceover"] or ""),
            str(row["comment"] or ""),
            str(row["subtitle1"] or ""),
            str(row["subtitle2"] or ""),
            bool(row["enabled"]),
        )
        for row in rows
    ]


def get_content_video_text(script_ref_value: str) -> tuple[str, str, str]:
    script_id = content_video_text_id_from_ref(script_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT title, content, voiceover FROM content_video_text WHERE id = ?", (script_id,)
        ).fetchone()
    if row is None:
        raise KeyError(f"文案不存在：{script_ref_value}")
    return str(row["title"]), str(row["content"]), str(row["voiceover"] or "")


def get_content_video_text_subtitles(script_ref_value: str) -> tuple[str, str]:
    script_id = content_video_text_id_from_ref(script_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT subtitle1, subtitle2 FROM content_video_text WHERE id = ?", (script_id,)
        ).fetchone()
    if row is None:
        raise KeyError(f"文案不存在：{script_ref_value}")
    return str(row["subtitle1"] or ""), str(row["subtitle2"] or "")


def get_content_video_text_comment(script_ref_value: str) -> str:
    script_id = content_video_text_id_from_ref(script_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT comment FROM content_video_text WHERE id = ?", (script_id,)
        ).fetchone()
    if row is None:
        raise KeyError(f"文案不存在：{script_ref_value}")
    return str(row["comment"] or "")


def add_content_video_texts(scripts: list[tuple[str, str, str, str, str, str]]) -> list[str]:
    """在单个事务中批量添加文案，返回数据库引用。"""
    if not scripts:
        return []
    now = _now()
    refs: list[str] = []
    with _connect() as connection:
        for title, content, voiceover, comment, subtitle1, subtitle2 in scripts:
            cursor = connection.execute(
                "INSERT INTO content_video_text"
                "(title, content, voiceover, comment, subtitle1, subtitle2, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (title.strip(), content, voiceover, comment, subtitle1, subtitle2, now, now),
            )
            refs.append(content_video_text_ref(int(cursor.lastrowid)))
        connection.commit()
    return refs


def add_content_video_text(
    title: str,
    content: str,
    voiceover: str = "",
    comment: str = "",
    subtitle1: str = "",
    subtitle2: str = "",
) -> str:
    return add_content_video_texts(
        [(title, content, voiceover, comment, subtitle1, subtitle2)]
    )[0]


def update_content_video_text(
    script_ref_value: str,
    title: str,
    content: str,
    voiceover: str = "",
    comment: str = "",
    subtitle1: str = "",
    subtitle2: str = "",
) -> str:
    script_id = content_video_text_id_from_ref(script_ref_value)
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_video_text SET title = ?, content = ?, voiceover = ?, comment = ?, "
            "subtitle1 = ?, subtitle2 = ?, updated_at = ? WHERE id = ?",
            (title.strip(), content, voiceover, comment, subtitle1, subtitle2, _now(), script_id),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"文案不存在：{script_ref_value}")
    return script_ref_value


def set_content_video_text_enabled(script_refs: list[str], enabled: bool) -> int:
    """批量更新文案启用状态，返回实际更新数量。"""
    script_ids = [content_video_text_id_from_ref(ref) for ref in script_refs]
    if not script_ids:
        return 0
    placeholders = ", ".join("?" for _ in script_ids)
    params = [1 if enabled else 0, _now(), *script_ids]
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_video_text SET enabled = ?, updated_at = ? WHERE id IN ({placeholders})",
            params,
        )
        connection.commit()
    return int(cursor.rowcount)


def delete_content_video_text(script_ref_value: str) -> None:
    script_id = content_video_text_id_from_ref(script_ref_value)
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM content_video_text WHERE id = ?", (script_id,))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"文案不存在：{script_ref_value}")


VIDEO_AI_REF_PREFIX = "db://content_video_ai/"


def content_video_ai_ref(video_ai_id: int) -> str:
    return f"{VIDEO_AI_REF_PREFIX}{int(video_ai_id)}"


def content_video_ai_id_from_ref(ref: str) -> int:
    text = str(ref or "").strip()
    if text.startswith(VIDEO_AI_REF_PREFIX):
        return int(text[len(VIDEO_AI_REF_PREFIX):])
    if text.isdigit():
        return int(text)
    raise ValueError(f"不是有效的 AI 视频文案数据库引用：{ref}")


def coerce_content_video_ai_ref(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("db://"):
        return text
    return content_video_ai_ref(int(text))


def is_content_video_ai_ref(value: str) -> bool:
    """是否为 content_video_ai 数据库引用（裸数字视为 content_video_text，不算 AI 引用）。"""
    return str(value or "").strip().startswith(VIDEO_AI_REF_PREFIX)


def get_content_video_ai(script_ref_value: str) -> tuple[str, str, str, str]:
    """返回单条 AI 视频文案：(标题, 段落 JSON 文本, 小标题1, 小标题2)。"""
    script_id = content_video_ai_id_from_ref(script_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT title, content, subtitle1, subtitle2 FROM content_video_ai WHERE id = ?",
            (script_id,),
        ).fetchone()
    if row is None:
        raise KeyError(f"AI 视频文案不存在：{script_ref_value}")
    return (
        str(row["title"]),
        str(row["content"] or "[]"),
        str(row["subtitle1"] or ""),
        str(row["subtitle2"] or ""),
    )


def list_content_video_ai() -> list[tuple[str, str, str, str, str, bool, bool, bool]]:
    """返回 [(标题, 数据库引用, 内容JSON文本, 小标题1, 小标题2, 是否启用, 是否已生成图片, 是否已生成视频)]，按 ID 倒序。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, title, content, subtitle1, subtitle2, enabled, image_generated, video_generated "
            "FROM content_video_ai ORDER BY id DESC"
        ).fetchall()
    return [
        (
            str(row["title"]),
            content_video_ai_ref(int(row["id"])),
            str(row["content"] or "[]"),
            str(row["subtitle1"] or ""),
            str(row["subtitle2"] or ""),
            bool(row["enabled"]),
            bool(row["image_generated"]),
            bool(row["video_generated"]),
        )
        for row in rows
    ]


def add_content_video_ais(scripts: list[tuple[str, str, str, str]]) -> list[str]:
    """在单个事务中批量添加 AI 视频文案。

    每条为 (标题, 内容JSON文本, 小标题1, 小标题2)，返回数据库引用。
    """
    if not scripts:
        return []
    now = _now()
    refs: list[str] = []
    with _connect() as connection:
        for title, content, subtitle1, subtitle2 in scripts:
            cursor = connection.execute(
                "INSERT INTO content_video_ai"
                "(title, content, subtitle1, subtitle2, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title.strip(), content, subtitle1, subtitle2, now, now),
            )
            refs.append(content_video_ai_ref(int(cursor.lastrowid)))
        connection.commit()
    return refs


def add_content_video_ai(
    title: str,
    content: str,
    subtitle1: str = "",
    subtitle2: str = "",
) -> str:
    return add_content_video_ais([(title, content, subtitle1, subtitle2)])[0]


def update_content_video_ai(
    script_ref_value: str,
    title: str,
    content: str,
    subtitle1: str = "",
    subtitle2: str = "",
) -> str:
    script_id = content_video_ai_id_from_ref(script_ref_value)
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_video_ai SET title = ?, content = ?, subtitle1 = ?, subtitle2 = ?, "
            "updated_at = ? WHERE id = ?",
            (title.strip(), content, subtitle1, subtitle2, _now(), script_id),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"AI 视频文案不存在：{script_ref_value}")
    return script_ref_value


def set_content_video_ai_enabled(script_refs: list[str], enabled: bool) -> int:
    """批量更新 AI 视频文案启用状态，返回实际更新数量。"""
    script_ids = [content_video_ai_id_from_ref(ref) for ref in script_refs]
    if not script_ids:
        return 0
    placeholders = ", ".join("?" for _ in script_ids)
    params = [1 if enabled else 0, _now(), *script_ids]
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_video_ai SET enabled = ?, updated_at = ? WHERE id IN ({placeholders})",
            params,
        )
        connection.commit()
    return int(cursor.rowcount)


def set_content_video_ai_generated(script_refs: list[str], generated: bool) -> int:
    """批量更新 AI 视频文案“是否已生成图片”状态，返回实际更新数量。"""
    script_ids = [content_video_ai_id_from_ref(ref) for ref in script_refs]
    if not script_ids:
        return 0
    placeholders = ", ".join("?" for _ in script_ids)
    params = [1 if generated else 0, _now(), *script_ids]
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_video_ai SET image_generated = ?, updated_at = ? WHERE id IN ({placeholders})",
            params,
        )
        connection.commit()
    return int(cursor.rowcount)


def set_content_video_ai_video_generated(script_refs: list[str], generated: bool) -> int:
    """批量更新 AI 视频文案“是否已生成视频”状态，返回实际更新数量。"""
    script_ids = [content_video_ai_id_from_ref(ref) for ref in script_refs]
    if not script_ids:
        return 0
    placeholders = ", ".join("?" for _ in script_ids)
    params = [1 if generated else 0, _now(), *script_ids]
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_video_ai SET video_generated = ?, updated_at = ? WHERE id IN ({placeholders})",
            params,
        )
        connection.commit()
    return int(cursor.rowcount)


def delete_content_video_ai(script_ref_value: str) -> None:
    script_id = content_video_ai_id_from_ref(script_ref_value)
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM content_video_ai WHERE id = ?", (script_id,))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"AI 视频文案不存在：{script_ref_value}")


def list_content_article() -> list[tuple[str, str, str, bool, bool, bool]]:
    """返回 [(标题, 数据库引用, Markdown, 是否启用, 是否已生成图片, 是否已上传CDN)]，按 ID 倒序。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, title, markdown, enabled, image_generated, cdn_uploaded FROM content_article ORDER BY id DESC"
        ).fetchall()
    return [
        (
            str(row["title"]),
            content_article_ref(int(row["id"])),
            str(row["markdown"]),
            bool(row["enabled"]),
            bool(row["image_generated"]),
            bool(row["cdn_uploaded"]),
        )
        for row in rows
    ]


def get_content_article(article_ref_value: str) -> tuple[str, str, bool, bool, bool]:
    article_id = content_article_id_from_ref(article_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT title, markdown, enabled, image_generated, cdn_uploaded FROM content_article WHERE id = ?",
            (article_id,),
        ).fetchone()
    if row is None:
        raise KeyError(f"文章不存在：{article_ref_value}")
    return (
        str(row["title"]),
        str(row["markdown"]),
        bool(row["enabled"]),
        bool(row["image_generated"]),
        bool(row["cdn_uploaded"]),
    )


def add_content_article_list(articles: list[tuple[str, str, bool]]) -> list[str]:
    if not articles:
        return []
    now = _now()
    refs: list[str] = []
    with _connect() as connection:
        for title, markdown, enabled in articles:
            cursor = connection.execute(
                "INSERT INTO content_article(title, markdown, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (title.strip(), markdown, 1 if enabled else 0, now, now),
            )
            refs.append(content_article_ref(int(cursor.lastrowid)))
        connection.commit()
    return refs


def add_content_article(title: str, markdown: str, enabled: bool = True) -> str:
    return add_content_article_list([(title, markdown, enabled)])[0]


def update_content_article(
    article_ref_value: str,
    title: str,
    markdown: str,
    enabled: bool = True,
) -> str:
    article_id = content_article_id_from_ref(article_ref_value)
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_article SET title = ?, markdown = ?, enabled = ?, updated_at = ? WHERE id = ?",
            (title.strip(), markdown, 1 if enabled else 0, _now(), article_id),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"文章不存在：{article_ref_value}")
    return article_ref_value


def set_content_article_cdn_uploaded(article_ids: list[int], enabled: bool) -> int:
    """把指定文章标记为已/未上传CDN，返回更新条数。"""
    ids = [int(article_id) for article_id in dict.fromkeys(article_ids)]
    if not ids:
        return 0
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_article SET cdn_uploaded = ?, updated_at = ? "
            f"WHERE id IN ({', '.join('?' for _ in ids)})",
            (1 if enabled else 0, _now(), *ids),
        )
        connection.commit()
    return cursor.rowcount


def delete_content_article(article_ref_value: str) -> None:
    article_id = content_article_id_from_ref(article_ref_value)
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM content_article WHERE id = ?", (article_id,))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"文章不存在：{article_ref_value}")


def set_content_article_image_generated(article_ids: list[int], enabled: bool) -> int:
    """把指定文章标记为已/未生成图片，返回更新条数。"""
    ids = [int(article_id) for article_id in dict.fromkeys(article_ids)]
    if not ids:
        return 0
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_article SET image_generated = ?, updated_at = ? "
            f"WHERE id IN ({', '.join('?' for _ in ids)})",
            (1 if enabled else 0, _now(), *ids),
        )
        connection.commit()
    return cursor.rowcount


_ARTICLE_PERSON_ADDED_COLUMNS = (
    ("birth_date", "TEXT NOT NULL DEFAULT ''"),
    ("marital_status", "TEXT NOT NULL DEFAULT ''"),
    ("height", "TEXT NOT NULL DEFAULT ''"),
    ("weight", "TEXT NOT NULL DEFAULT ''"),
    ("work_experience", "TEXT NOT NULL DEFAULT ''"),
    ("education_experience", "TEXT NOT NULL DEFAULT ''"),
    ("languages", "TEXT NOT NULL DEFAULT ''"),
    ("hobby", "TEXT NOT NULL DEFAULT ''"),
    ("health_status", "TEXT NOT NULL DEFAULT ''"),
    ("pathology", "TEXT NOT NULL DEFAULT ''"),
    ("writing_style", "TEXT NOT NULL DEFAULT ''"),
    ("writing_example", "TEXT NOT NULL DEFAULT ''"),
    ("personality", "TEXT NOT NULL DEFAULT ''"),
    ("values_text", "TEXT NOT NULL DEFAULT ''"),
    ("expertise", "TEXT NOT NULL DEFAULT ''"),
    ("life_stage", "TEXT NOT NULL DEFAULT ''"),
    ("taboo", "TEXT NOT NULL DEFAULT ''"),
    ("income_level", "TEXT NOT NULL DEFAULT ''"),
    ("social_circle", "TEXT NOT NULL DEFAULT ''"),
    ("speech_traits", "TEXT NOT NULL DEFAULT ''"),
    ("daily_routine", "TEXT NOT NULL DEFAULT ''"),
)


def _ensure_article_person_columns(connection: sqlite3.Connection) -> None:
    """人设表结构升级：hukou 改名 native_place（籍贯），补齐新增基本信息列。"""
    if "content_article_person" not in _existing_tables(connection):
        return
    col_names = [
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(content_article_person)").fetchall()
    ]
    # 旧库：户口 hukou -> 籍贯 native_place
    if "hukou" in col_names and "native_place" not in col_names:
        connection.execute(
            "ALTER TABLE content_article_person RENAME COLUMN hukou TO native_place"
        )
        col_names = [
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(content_article_person)").fetchall()
        ]
    for column, definition in _ARTICLE_PERSON_ADDED_COLUMNS:
        if column not in col_names:
            connection.execute(
                f"ALTER TABLE content_article_person ADD COLUMN {column} {definition}"
            )


# ---------------------------------------------------------------------------
# 文章人设（content_article_person / content_article_type）
# ---------------------------------------------------------------------------

_PERSON_FIELDS = (
    "name",
    "nickname",
    "gender",
    "birth_date",
    "age",
    "marital_status",
    "height",
    "weight",
    "residence",
    "native_place",
    "occupation",
    "hobby",
    "health_status",
    "pathology",
    "personality",
    "values",
    "expertise",
    "life_stage",
    "taboo",
    "income_level",
    "social_circle",
    "speech_traits",
    "daily_routine",
    "writing_style",
    "writing_example",
    "family",
    "work_experience",
    "education_experience",
    "languages",
)

# 逻辑字段 -> 物理列名（values 是 SQL 保留字，落库列名为 values_text）
_PERSON_COLUMNS = {field: ("values_text" if field == "values" else field) for field in _PERSON_FIELDS}


def list_article_types() -> list[dict[str, object]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, name FROM content_article_type ORDER BY id ASC"
        ).fetchall()
    return [{"id": int(row["id"]), "name": str(row["name"])} for row in rows]


def add_article_type(name: str) -> int:
    now = _now()
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO content_article_type(name, created_at, updated_at) VALUES (?, ?, ?)",
            (str(name or "").strip(), now, now),
        )
        connection.commit()
    return int(cursor.lastrowid)


def update_article_type(type_id: int, name: str) -> None:
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_article_type SET name = ?, updated_at = ? WHERE id = ?",
            (str(name or "").strip(), _now(), int(type_id)),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"类目不存在：{type_id}")


def delete_article_type(type_id: int) -> None:
    with _connect() as connection:
        used = connection.execute(
            "SELECT COUNT(*) FROM content_article_person WHERE type_id = ?", (int(type_id),)
        ).fetchone()[0]
        if used:
            raise ValueError(f"该类目已被 {used} 条人设引用，无法删除")
        cursor = connection.execute("DELETE FROM content_article_type WHERE id = ?", (int(type_id),))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"类目不存在：{type_id}")


def list_article_persons() -> list[dict[str, object]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT p.*, t.name AS type_name FROM content_article_person p "
            "LEFT JOIN content_article_type t ON t.id = p.type_id "
            "ORDER BY p.id DESC"
        ).fetchall()
    items: list[dict[str, object]] = []
    for row in rows:
        item: dict[str, object] = {
            "id": int(row["id"]),
            "type_id": int(row["type_id"]) if row["type_id"] is not None else None,
            "type_name": str(row["type_name"] or "") if row["type_name"] is not None else "",
        }
        for field in _PERSON_FIELDS:
            item[field] = str(row[_PERSON_COLUMNS[field]] or "")
        items.append(item)
    return items


def get_article_person(person_id: int) -> dict[str, object]:
    """按 ID 获取单个人设，不存在时抛 KeyError。"""
    with _connect() as connection:
        row = connection.execute(
            "SELECT p.*, t.name AS type_name FROM content_article_person p "
            "LEFT JOIN content_article_type t ON t.id = p.type_id WHERE p.id = ?",
            (int(person_id),)
        ).fetchone()
    if row is None:
        raise KeyError(f"人设不存在: {person_id}")
    item: dict[str, object] = {
        "id": int(row["id"]),
        "type_id": int(row["type_id"]) if row["type_id"] is not None else None,
        "type_name": str(row["type_name"] or "") if row["type_name"] is not None else "",
    }
    for field in _PERSON_FIELDS:
        item[field] = str(row[_PERSON_COLUMNS[field]] or "")
    return item


def _person_field_values(fields: dict[str, object]) -> tuple[object, ...]:
    return tuple(str(fields.get(field) or "").strip() for field in _PERSON_FIELDS)


def add_article_person(fields: dict[str, object], type_id: object = None) -> int:
    now = _now()
    type_value = int(type_id) if type_id not in (None, "", 0) else None
    placeholders = ", ".join(_PERSON_COLUMNS[field] for field in _PERSON_FIELDS)
    marks = ", ".join("?" for _ in _PERSON_FIELDS)
    with _connect() as connection:
        cursor = connection.execute(
            f"INSERT INTO content_article_person({placeholders}, type_id, created_at, updated_at) "
            f"VALUES ({marks}, ?, ?, ?)",
            (*_person_field_values(fields), type_value, now, now),
        )
        connection.commit()
    return int(cursor.lastrowid)


def update_article_person(person_id: int, fields: dict[str, object], type_id: object = None) -> None:
    """只更新请求中出现的字段，未提交的列保持原值。"""
    type_value = int(type_id) if type_id not in (None, "", 0) else None
    present = [field for field in _PERSON_FIELDS if field in fields]
    assignments = ", ".join(f"{_PERSON_COLUMNS[field]} = ?" for field in present)
    values = tuple(str(fields.get(field) or "").strip() for field in present)
    set_clause = f"{assignments}, " if assignments else ""
    with _connect() as connection:
        cursor = connection.execute(
            f"UPDATE content_article_person SET {set_clause}type_id = ?, updated_at = ? WHERE id = ?",
            (*values, type_value, _now(), int(person_id)),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"人设不存在：{person_id}")


def delete_article_person(person_id: int) -> None:
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM content_article_person WHERE id = ?", (int(person_id),))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"人设不存在：{person_id}")


# ---------------------------------------------------------------------------
# 文章人设经历（content_article_person_thing）
# ---------------------------------------------------------------------------

def list_article_person_things(person_id: object = None) -> list[dict[str, object]]:
    sql = (
        "SELECT t.id, t.person_id, p.name AS person_name, t.thing, t.insight, t.time "
        "FROM content_article_person_thing t "
        "LEFT JOIN content_article_person p ON p.id = t.person_id"
    )
    params: tuple[object, ...] = ()
    if person_id not in (None, ""):
        sql += " WHERE t.person_id = ?"
        params = (int(person_id),)
    sql += " ORDER BY t.id DESC"
    with _connect() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [
        {
            "id": int(row["id"]),
            "person_id": int(row["person_id"]),
            "person_name": str(row["person_name"] or "") if row["person_name"] is not None else "",
            "thing": str(row["thing"] or ""),
            "insight": str(row["insight"] or ""),
            "time": str(row["time"] or ""),
        }
        for row in rows
    ]


def add_article_person_thing(
    person_id: int, thing: str, insight: str = "", time: str = ""
) -> int:
    now = _now()
    with _connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM content_article_person WHERE id = ?", (int(person_id),)
        ).fetchone()
        if exists is None:
            raise KeyError(f"人设不存在：{person_id}")
        cursor = connection.execute(
            "INSERT INTO content_article_person_thing(person_id, thing, insight, time, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(person_id), str(thing or "").strip(), str(insight or "").strip(), str(time or "").strip(), now, now),
        )
        connection.commit()
    return int(cursor.lastrowid)


def update_article_person_thing(
    thing_id: int, thing: str, insight: str = "", time: str = ""
) -> None:
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_article_person_thing SET thing = ?, insight = ?, time = ?, updated_at = ? WHERE id = ?",
            (str(thing or "").strip(), str(insight or "").strip(), str(time or "").strip(), _now(), int(thing_id)),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"人设经历不存在：{thing_id}")


def delete_article_person_thing(thing_id: int) -> None:
    with _connect() as connection:
        cursor = connection.execute(
            "DELETE FROM content_article_person_thing WHERE id = ?", (int(thing_id),)
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"人设经历不存在：{thing_id}")


# ---------------------------------------------------------------------------
# 文章关键词（content_keyword）
# ---------------------------------------------------------------------------

_KEYWORD_FIELDS = (
    "type_id",
    "keyword",
    "source",
    "traffic_index",
    "mobile_index",
    "long_tail_count",
    "age_group",
    "male_ratio",
    "female_ratio",
    "daily_search_mobile",
    "competition",
    "risk_level",
    "enabled",
    "used",
    "remark",
)


def _keyword_row_to_dict(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": int(row["id"]),
        "type_id": int(row["type_id"]) if row["type_id"] is not None else None,
        "type_name": str(row["type_name"] or "") if "type_name" in row.keys() else "",
        "keyword": str(row["keyword"] or ""),
        "source": str(row["source"] or ""),
        "traffic_index": row["traffic_index"],
        "mobile_index": row["mobile_index"],
        "long_tail_count": row["long_tail_count"],
        "age_group": str(row["age_group"] or ""),
        "male_ratio": row["male_ratio"],
        "female_ratio": row["female_ratio"],
        "daily_search_mobile": row["daily_search_mobile"],
        "competition": str(row["competition"] or ""),
        "risk_level": str(row["risk_level"] or "低"),
        "enabled": bool(row["enabled"]),
        "used": bool(row["used"]),
        "remark": str(row["remark"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def list_article_keywords(
    type_id: object = None, search: str = "", risk_level: str = ""
) -> list[dict[str, object]]:
    sql = (
        "SELECT k.*, t.name AS type_name FROM content_keyword k "
        "LEFT JOIN content_article_type t ON t.id = k.type_id WHERE 1=1"
    )
    params: list[object] = []
    if type_id not in (None, ""):
        sql += " AND k.type_id = ?"
        params.append(int(type_id))
    if risk_level:
        sql += " AND k.risk_level = ?"
        params.append(str(risk_level))
    search = str(search or "").strip()
    if search:
        sql += " AND k.keyword LIKE ?"
        params.append(f"%{search}%")
    sql += " ORDER BY k.traffic_index DESC, k.id DESC"
    with _connect() as connection:
        rows = connection.execute(sql, tuple(params)).fetchall()
    return [_keyword_row_to_dict(row) for row in rows]


def add_article_keyword(data: dict[str, object]) -> int:
    values = _keyword_values(data)
    now = _now()
    with _connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM content_keyword WHERE type_id IS ? AND keyword = ?",
            (values["type_id"], values["keyword"]),
        ).fetchone()
        if exists is not None:
            raise ValueError(f"关键词已存在：{values['keyword']}")
        cursor = connection.execute(
            "INSERT INTO content_keyword("
            "type_id, keyword, source, traffic_index, mobile_index, long_tail_count, "
            "age_group, male_ratio, female_ratio, daily_search_mobile, competition, "
            "risk_level, enabled, used, remark, created_at, updated_at) "
            "VALUES (:type_id, :keyword, :source, :traffic_index, :mobile_index, :long_tail_count, "
            ":age_group, :male_ratio, :female_ratio, :daily_search_mobile, :competition, "
            ":risk_level, :enabled, :used, :remark, :created_at, :updated_at)",
            {**values, "created_at": now, "updated_at": now},
        )
        connection.commit()
    return int(cursor.lastrowid)


def update_article_keyword(keyword_id: int, data: dict[str, object]) -> None:
    values = _keyword_values(data)
    with _connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM content_keyword WHERE type_id IS ? AND keyword = ? AND id != ?",
            (values["type_id"], values["keyword"], int(keyword_id)),
        ).fetchone()
        if exists is not None:
            raise ValueError(f"关键词已存在：{values['keyword']}")
        cursor = connection.execute(
            "UPDATE content_keyword SET "
            "type_id = :type_id, keyword = :keyword, source = :source, "
            "traffic_index = :traffic_index, mobile_index = :mobile_index, "
            "long_tail_count = :long_tail_count, age_group = :age_group, "
            "male_ratio = :male_ratio, female_ratio = :female_ratio, "
            "daily_search_mobile = :daily_search_mobile, competition = :competition, "
            "risk_level = :risk_level, enabled = :enabled, used = :used, remark = :remark, "
            "updated_at = :updated_at WHERE id = :id",
            {**values, "updated_at": _now(), "id": int(keyword_id)},
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"关键词不存在：{keyword_id}")


def _keyword_values(data: dict[str, object]) -> dict[str, object]:
    keyword = str(data.get("keyword") or "").strip()
    if not keyword:
        raise ValueError("关键词不能为空")
    type_id = data.get("type_id")
    traffic = data.get("traffic_index")
    mobile = data.get("mobile_index")
    long_tail = data.get("long_tail_count")
    male = data.get("male_ratio")
    female = data.get("female_ratio")
    daily = data.get("daily_search_mobile")
    risk_level = str(data.get("risk_level") or "低").strip() or "低"
    if risk_level not in ("低", "中", "高"):
        risk_level = "低"

    def _int_or_none(value: object) -> int | None:
        if value in (None, "", "-"):
            return None
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None

    def _float_or_none(value: object) -> float | None:
        if value in (None, "", "-"):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    return {
        "type_id": int(type_id) if type_id not in (None, "") else None,
        "keyword": keyword,
        "source": str(data.get("source") or "").strip(),
        "traffic_index": _int_or_none(traffic),
        "mobile_index": _int_or_none(mobile),
        "long_tail_count": _int_or_none(long_tail),
        "age_group": str(data.get("age_group") or "").strip(),
        "male_ratio": _float_or_none(male),
        "female_ratio": _float_or_none(female),
        "daily_search_mobile": _int_or_none(daily),
        "competition": str(data.get("competition") or "").strip(),
        "risk_level": risk_level,
        "enabled": 1 if data.get("enabled", True) not in (False, 0, "0", "false") else 0,
        "used": 1 if data.get("used", False) not in (False, 0, "0", "false") else 0,
        "remark": str(data.get("remark") or "").strip(),
    }


def delete_article_keyword(keyword_id: int) -> None:
    with _connect() as connection:
        cursor = connection.execute(
            "DELETE FROM content_keyword WHERE id = ?", (int(keyword_id),)
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"关键词不存在：{keyword_id}")


def import_article_keywords(
    type_id: object, records: list[dict[str, object]], source: str = "导入"
) -> dict[str, int]:
    """批量导入关键词，(type_id, keyword) 唯一，重复跳过。"""
    target_type_id = int(type_id) if type_id not in (None, "") else None
    inserted = duplicated = 0
    now = _now()
    with _connect() as connection:
        for record in records:
            values = _keyword_values({**record, "type_id": target_type_id})
            values["source"] = str(record.get("source") or source) or source
            if not values["keyword"]:
                continue
            exists = connection.execute(
                "SELECT 1 FROM content_keyword WHERE type_id IS ? AND keyword = ?",
                (values["type_id"], values["keyword"]),
            ).fetchone()
            if exists is not None:
                duplicated += 1
                continue
            connection.execute(
                "INSERT INTO content_keyword("
                "type_id, keyword, source, traffic_index, mobile_index, long_tail_count, "
                "age_group, male_ratio, female_ratio, daily_search_mobile, competition, "
                "risk_level, enabled, used, remark, created_at, updated_at) "
                "VALUES (:type_id, :keyword, :source, :traffic_index, :mobile_index, :long_tail_count, "
                ":age_group, :male_ratio, :female_ratio, :daily_search_mobile, :competition, "
                ":risk_level, :enabled, :used, :remark, :created_at, :updated_at)",
                {**values, "created_at": now, "updated_at": now},
            )
            inserted += 1
        connection.commit()
    return {"inserted": inserted, "duplicated": duplicated}


# ---------------------------------------------------------------------------
# 仿文管理（content_article_refer）
# ---------------------------------------------------------------------------

_REFER_FIELDS = ("title", "content", "url", "outline")


def _refer_row_to_dict(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": int(row["id"]),
        "title": str(row["title"] or ""),
        "content": str(row["content"] or ""),
        "url": str(row["url"] or ""),
        "outline": str(row["outline"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _refer_values(data: dict[str, object]) -> dict[str, object]:
    url = str(data.get("url") or "").strip()
    if not url:
        raise ValueError("链接不能为空")
    return {field: str(data.get(field) or "").strip() for field in _REFER_FIELDS}


def list_article_refers(search: str = "") -> list[dict[str, object]]:
    sql = "SELECT * FROM content_article_refer WHERE 1=1"
    params: list[object] = []
    search = str(search or "").strip()
    if search:
        sql += " AND (title LIKE ? OR url LIKE ? OR outline LIKE ?)"
        like = f"%{search}%"
        params.extend([like, like, like])
    sql += " ORDER BY id DESC"
    with _connect() as connection:
        rows = connection.execute(sql, tuple(params)).fetchall()
    return [_refer_row_to_dict(row) for row in rows]


def add_article_refers(links: list[str]) -> dict[str, int]:
    """按链接批量添加仿文记录，一行一条，重复链接跳过。"""
    inserted = duplicated = 0
    now = _now()
    with _connect() as connection:
        for raw in links:
            url = str(raw or "").strip()
            if not url:
                continue
            exists = connection.execute(
                "SELECT 1 FROM content_article_refer WHERE url = ?", (url,)
            ).fetchone()
            if exists is not None:
                duplicated += 1
                continue
            connection.execute(
                "INSERT INTO content_article_refer(title, content, url, outline, created_at, updated_at) "
                "VALUES ('', '', ?, '', ?, ?)",
                (url, now, now),
            )
            inserted += 1
        connection.commit()
    return {"inserted": inserted, "duplicated": duplicated}


def update_article_refer(refer_id: int, data: dict[str, object]) -> None:
    values = _refer_values(data)
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_article_refer SET title = :title, content = :content, "
            "url = :url, outline = :outline, updated_at = :updated_at WHERE id = :id",
            {**values, "updated_at": _now(), "id": int(refer_id)},
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"仿文不存在：{refer_id}")


def get_article_refer(refer_id: int) -> dict[str, object] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT * FROM content_article_refer WHERE id = ?", (int(refer_id),)
        ).fetchone()
    return _refer_row_to_dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# 爆文列表（content_article_hot）
# ---------------------------------------------------------------------------

HOT_CATEGORIES = (
    ("xiaolvshu", "贴图"),
    ("yuer", "育儿"),
    ("keji", "科技"),
    ("tiyu", "体育健身"),
    ("caijing", "财经"),
    ("meishi", "美食"),
    ("yiliao", "医疗"),
    ("yule", "娱乐"),
    ("qinggan", "情感"),
    ("lishi", "历史"),
    ("junshi", "军事国际"),
    ("shishang", "美妆时尚"),
    ("wenhua", "文化"),
    ("qiche", "汽车"),
    ("youxi", "游戏"),
    ("lvyou", "旅游"),
    ("fangchan", "房产"),
    ("jiangkang", "健康养生"),
    ("zhichang", "职场"),
    ("sheying", "摄影"),
    ("zixun", "资讯热点"),
    ("jiaoyu", "教育"),
    ("biancheng", "开发者"),
    ("dianying", "影视"),
    ("meizhuang", "美妆"),
    ("shenghuo", "生活"),
    ("shuma", "数码"),
    ("meiti", "媒体"),
    ("mengchong", "宠物"),
    ("sannong", "三农"),
    ("xingzuo", "星座命理"),
    ("gaoxiao", "搞笑"),
    ("dongman", "动漫"),
    ("jiaju", "家居"),
    ("kexue", "科学"),
    ("yingxiao", "商业营销"),
    ("chuangye", "个人成长"),
    ("bizhi", "壁纸头像"),
    ("falv", "法律"),
    ("minsheng", "民生"),
    ("wenan", "文案"),
    ("tizhi", "体制"),
    ("wenzhai", "文摘"),
    ("ai", "AI"),
    ("other", "其它"),
)
_HOT_CATEGORY_NAMES = dict(HOT_CATEGORIES)


def _hot_row_to_dict(row: sqlite3.Row) -> dict[str, object]:
    category = str(row["category"] or "")
    return {
        "id": int(row["id"]),
        "source_id": int(row["source_id"] or 0),
        "category": category,
        "category_name": _HOT_CATEGORY_NAMES.get(category, category),
        "title": str(row["title"] or ""),
        "nickname": str(row["nickname"] or ""),
        "content_url": str(row["content_url"] or ""),
        "cover": str(row["cover"] or ""),
        "read_num": int(row["read_num"] or 0),
        "like_num": int(row["like_num"] or 0),
        "old_like_num": int(row["old_like_num"] or 0),
        "share_num": int(row["share_num"] or 0),
        "hotness": int(row["hotness"] or 0),
        "is_first": int(row["is_first"] or 0),
        "copyright_stat": int(row["copyright_stat"] or 0),
        "except_value": int(row["except_value"] or 0),
        "published_at": str(row["published_at"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def list_article_hots(category: str = "") -> list[dict[str, object]]:
    sql = "SELECT * FROM content_article_hot WHERE 1=1"
    params: list[object] = []
    category = str(category or "").strip()
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY published_at DESC, id DESC"
    with _connect() as connection:
        rows = connection.execute(sql, tuple(params)).fetchall()
    return [_hot_row_to_dict(row) for row in rows]


def upsert_article_hots(category: str, items: list[dict[str, object]]) -> dict[str, int]:
    inserted = updated = 0
    now = _now()
    category = str(category or "").strip()
    with _connect() as connection:
        for item in items:
            source_id = int(item.get("id") or 0)
            if not source_id:
                continue
            values = (
                category,
                str(item.get("title") or ""),
                str(item.get("nickname") or ""),
                str(item.get("content_url") or ""),
                str(item.get("cover") or ""),
                int(item.get("read_num") or 0),
                int(item.get("like_num") or 0),
                int(item.get("old_like_num") or 0),
                int(item.get("share_num") or 0),
                int(item.get("hotness") or 0),
                int(item.get("is_first") or 0),
                int(item.get("copyright_stat") or 0),
                int(item.get("except_value") or 0),
                str(item.get("published_at") or ""),
                now,
                source_id,
            )
            exists = connection.execute(
                "SELECT 1 FROM content_article_hot WHERE source_id = ?", (source_id,)
            ).fetchone()
            if exists is None:
                connection.execute(
                    "INSERT INTO content_article_hot("
                    "category, title, nickname, content_url, cover, read_num, like_num, old_like_num, "
                    "share_num, hotness, is_first, copyright_stat, except_value, published_at, "
                    "created_at, updated_at, source_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*values[:14], now, now, source_id),
                )
                inserted += 1
            else:
                connection.execute(
                    "UPDATE content_article_hot SET category = ?, title = ?, nickname = ?, content_url = ?, "
                    "cover = ?, read_num = ?, like_num = ?, old_like_num = ?, share_num = ?, hotness = ?, "
                    "is_first = ?, copyright_stat = ?, except_value = ?, published_at = ?, updated_at = ? "
                    "WHERE source_id = ?",
                    values,
                )
                updated += 1
        connection.commit()
    return {"inserted": inserted, "updated": updated}


def delete_article_refer(refer_id: int) -> None:
    with _connect() as connection:
        cursor = connection.execute(
            "DELETE FROM content_article_refer WHERE id = ?", (int(refer_id),)
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"仿文不存在：{refer_id}")


MUSIC_TEXT_REF_PREFIX = "db://content_music_text/"
MUSIC_TEXT_REF_PREFIXES = (MUSIC_TEXT_REF_PREFIX, "db://content_lyrics/")


def is_content_music_text_ref(value: str) -> bool:
    text = str(value or "").strip()
    if text.startswith(MUSIC_TEXT_REF_PREFIXES):
        return True
    return text.isdigit()


def content_music_text_ref(music_text_id: int) -> str:
    return f"{MUSIC_TEXT_REF_PREFIX}{int(music_text_id)}"


def content_music_text_id_from_ref(ref: str) -> int:
    text = str(ref or "").strip()
    for prefix in MUSIC_TEXT_REF_PREFIXES:
        if text.startswith(prefix):
            return int(text[len(prefix) :])
    if text.isdigit():
        return int(text)
    raise ValueError(f"不是有效的歌词数据库引用：{ref}")


def coerce_content_music_text_ref(value: object) -> str:
    text = str(value or "").strip()
    if text.startswith("db://"):
        return text
    return content_music_text_ref(int(text))


def list_content_music_text() -> list[tuple[str, str, str]]:
    """返回 [(名称, 数据库引用, 内容)]，按 ID 倒序。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT id, name, content FROM content_music_text ORDER BY id DESC"
        ).fetchall()
    return [
        (str(row["name"]), content_music_text_ref(int(row["id"])), str(row["content"] or ""))
        for row in rows
    ]


def get_content_music_text(music_text_ref_value: str) -> tuple[str, str]:
    music_text_id = content_music_text_id_from_ref(music_text_ref_value)
    with _connect() as connection:
        row = connection.execute(
            "SELECT name, content FROM content_music_text WHERE id = ?", (music_text_id,)
        ).fetchone()
    if row is None:
        raise KeyError(f"歌词不存在：{music_text_ref_value}")
    return str(row["name"]), str(row["content"] or "")


def add_content_music_texts(lyrics: list[tuple[str, str]]) -> list[str]:
    if not lyrics:
        return []
    now = _now()
    refs: list[str] = []
    with _connect() as connection:
        for name, content in lyrics:
            cursor = connection.execute(
                "INSERT INTO content_music_text(name, content, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (str(name or "").strip() or "未命名歌词", str(content or ""), now, now),
            )
            refs.append(content_music_text_ref(int(cursor.lastrowid)))
        connection.commit()
    return refs


def add_content_music_text(name: str, content: str) -> str:
    return add_content_music_texts([(name, content)])[0]


def update_content_music_text(music_text_ref_value: str, name: str, content: str) -> str:
    music_text_id = content_music_text_id_from_ref(music_text_ref_value)
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE content_music_text SET name = ?, content = ?, updated_at = ? WHERE id = ?",
            (str(name or "").strip() or "未命名歌词", str(content or ""), _now(), music_text_id),
        )
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"歌词不存在：{music_text_ref_value}")
    return music_text_ref_value


def delete_content_music_text(music_text_ref_value: str) -> None:
    music_text_id = content_music_text_id_from_ref(music_text_ref_value)
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM content_music_text WHERE id = ?", (music_text_id,))
        connection.commit()
    if cursor.rowcount == 0:
        raise KeyError(f"歌词不存在：{music_text_ref_value}")


def _migrate_lyrics_from_catalog_dir(connection: sqlite3.Connection) -> None:
    """旧版歌词在素材目录里，第一次建表后把已有文件迁进数据库。"""
    try:
        count = connection.execute("SELECT COUNT(*) FROM content_music_text").fetchone()[0]
    except sqlite3.OperationalError:
        return
    if count:
        return
    try:
        from api.services.catalog import list_category_files
    except Exception:
        return
    try:
        files = list_category_files("歌词素材")
    except Exception:
        return
    now = _now()
    for name, full in files:
        try:
            content = Path(full).read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            continue
        if not content:
            continue
        stem = Path(name).stem.strip() or "未命名歌词"
        connection.execute(
            "INSERT INTO content_music_text(name, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (stem, content, now, now),
        )


def list_template_copywriting() -> dict[str, str]:
    """返回文案提示词模板。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT name, prompt FROM template_video_text WHERE category = ? ORDER BY id",
            (_COPYWRITING_CATEGORY,),
        ).fetchall()
    return {str(row["name"]): str(row["prompt"]) for row in rows}


def replace_template_copywriting(templates: dict[str, str]) -> None:
    """完整保存文案提示词模板。"""
    now = _now()
    with _connect() as connection:
        connection.execute(
            "DELETE FROM template_video_text WHERE category = ?",
            (_COPYWRITING_CATEGORY,),
        )
        connection.executemany(
            "INSERT INTO template_video_text"
            "(category, name, prompt, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            [
                (_COPYWRITING_CATEGORY, str(name), str(prompt), now, now)
                for name, prompt in templates.items()
            ],
        )
        connection.commit()


def list_template_music_prompt() -> list[dict[str, object]]:
    """返回音乐提示词模板及生成参数。"""
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, name, music_text, prompt, gender, steps, cfg,
                   bpm, music_key, paihao, seed, filename, duration, count, data
            FROM template_music_prompt
            ORDER BY id
            """
        ).fetchall()
    result: list[dict[str, object]] = []
    for row in rows:
        name = str(row["name"])
        merged = {key: row[key] for key in row.keys() if key not in {"data", "id"}}
        merged.update(_decode_music_template_data(row["data"]))
        payload = _music_template_payload(name, merged)
        payload["id"] = int(row["id"])
        payload["name"] = name
        result.append(payload)
    return result


def save_template_music_prompt(items: list[dict]) -> None:
    """按数组完整保存音乐提示词模板，保留已有 id。"""
    now = _now()
    with_id: list[tuple] = []
    without_id: list[tuple] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        payload = _music_template_payload(name, item)
        values = (
            name,
            payload["music_text"],
            payload["prompt"],
            payload["gender"],
            payload["steps"],
            payload["cfg"],
            payload["bpm"],
            payload["music_key"],
            payload["paihao"],
            payload["seed"],
            payload["filename"],
            payload["duration"],
            payload["count"],
            json.dumps(payload, ensure_ascii=False),
            now,
            now,
        )
        item_id = _image_prompt_row_id(item.get("id"))
        if item_id is not None:
            with_id.append((item_id,) + values)
        else:
            without_id.append(values)
    with _connect() as connection:
        connection.execute("DELETE FROM template_music_prompt")
        if with_id:
            connection.executemany(
                """
                INSERT INTO template_music_prompt(
                    id, name, music_text, prompt, gender, steps, cfg,
                    bpm, music_key, paihao, seed, filename, duration, count,
                    data, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                with_id,
            )
        if without_id:
            connection.executemany(
                """
                INSERT INTO template_music_prompt(
                    name, music_text, prompt, gender, steps, cfg,
                    bpm, music_key, paihao, seed, filename, duration, count,
                    data, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                without_id,
            )
        connection.commit()


def replace_template_music_prompt(templates: dict[str, dict[str, object]]) -> None:
    """兼容按名称字典写入的旧调用。"""
    items: list[dict] = []
    for name, data in templates.items():
        item = dict(data) if isinstance(data, dict) else {"prompt": str(data)}
        item["name"] = str(name)
        items.append(item)
    save_template_music_prompt(items)


def list_template_video_draft() -> dict[str, dict]:
    """返回视频草稿模板。"""
    with _connect() as connection:
        rows = connection.execute(
            "SELECT name, data FROM template_video_draft ORDER BY id"
        ).fetchall()
    result: dict[str, dict] = {}
    for row in rows:
        try:
            value = json.loads(str(row["data"]))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(value, dict):
            result[str(row["name"])] = value
    return result


def replace_template_video_draft(templates: dict[str, dict]) -> None:
    """完整保存视频草稿模板。"""
    now = _now()
    with _connect() as connection:
        connection.execute("DELETE FROM template_video_draft")
        connection.executemany(
            "INSERT INTO template_video_draft(name, data, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [
                (str(name), json.dumps(data, ensure_ascii=False), now, now)
                for name, data in templates.items()
                if isinstance(data, dict)
            ],
        )
        connection.commit()


def list_template_video_text() -> dict[str, dict[str, str]]:
    """按分类返回 template_video_text；音乐模板仍来自独立表。"""
    grouped: dict[str, dict[str, str]] = {}
    with _connect() as connection:
        rows = connection.execute(
            "SELECT category, name, prompt FROM template_video_text ORDER BY id"
        ).fetchall()
    for row in rows:
        grouped.setdefault(str(row["category"]), {})[str(row["name"])] = str(row["prompt"])
    grouped.setdefault(_COPYWRITING_CATEGORY, {})
    grouped[_MUSIC_CATEGORY] = {
        str(item["name"]): json.dumps(
            {key: value for key, value in item.items() if key not in {"id", "name"}},
            ensure_ascii=False,
        )
        for item in list_template_music_prompt()
        if item.get("name")
    }
    return grouped


def replace_template_video_text(templates: dict[str, dict[str, str]]) -> None:
    """写入文案分类到 template_video_text，音乐分类仍写入独立表。"""
    copywriting = templates.get(_COPYWRITING_CATEGORY, {})
    music_raw = templates.get(_MUSIC_CATEGORY, {})
    music: dict[str, dict[str, object]] = {}
    for name, value in music_raw.items():
        try:
            decoded = json.loads(str(value))
        except (TypeError, ValueError, json.JSONDecodeError):
            decoded = {"prompt": str(value)}
        music[str(name)] = (
            decoded if isinstance(decoded, dict) else {"prompt": str(value)}
        )
    replace_template_copywriting(copywriting)
    replace_template_music_prompt(music)


_IMAGE_PROMPT_TABLES = frozenset(
    ("template_image_prompt", "template_video_draft_image_prompt")
)


def _image_prompt_row_id(value: object) -> int | None:
    try:
        item_id = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return item_id if item_id > 0 else None


def _list_image_prompt_table(table: str) -> list[dict[str, object]]:
    if table not in _IMAGE_PROMPT_TABLES:
        raise ValueError(f"未知图片提示词表: {table}")
    with _connect() as connection:
        rows = connection.execute(
            f"SELECT id, prompt, generated FROM {table} ORDER BY id DESC"
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "prompt": str(row["prompt"]),
            "generated": bool(row["generated"]),
            "index": index,
        }
        for index, row in enumerate(rows, start=1)
    ]


def _save_image_prompt_table(table: str, items: list[dict]) -> None:
    if table not in _IMAGE_PROMPT_TABLES:
        raise ValueError(f"未知图片提示词表: {table}")
    now = _now()
    with _connect() as connection:
        keep_ids: list[int] = []
        for item in items:
            prompt = str(item.get("prompt") or "").strip()
            if not prompt:
                continue
            generated = 1 if item.get("generated") else 0
            item_id = _image_prompt_row_id(item.get("id"))
            if item_id is not None:
                exists = connection.execute(
                    f"SELECT id FROM {table} WHERE id = ?",
                    (item_id,),
                ).fetchone()
                if exists:
                    connection.execute(
                        f"UPDATE {table} "
                        "SET prompt = ?, generated = ?, updated_at = ? "
                        "WHERE id = ?",
                        (prompt, generated, now, item_id),
                    )
                    keep_ids.append(item_id)
                    continue
            cursor = connection.execute(
                f"INSERT INTO {table}"
                "(prompt, generated, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (prompt, generated, now, now),
            )
            keep_ids.append(int(cursor.lastrowid))
        if keep_ids:
            placeholders = ",".join("?" * len(keep_ids))
            connection.execute(
                f"DELETE FROM {table} WHERE id NOT IN ({placeholders})",
                keep_ids,
            )
        else:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()


def list_template_image_prompt() -> list[dict[str, object]]:
    """读取批量作图图片提示词，按 id 排序。"""
    return _list_image_prompt_table("template_image_prompt")


def save_template_image_prompt(items: list[dict]) -> None:
    """完整保存批量作图图片提示词及生成状态。"""
    _save_image_prompt_table("template_image_prompt", items)


def list_template_video_draft_image_prompt() -> list[dict[str, object]]:
    """读取剪映草稿图片提示词，按 id 排序。"""
    return _list_image_prompt_table("template_video_draft_image_prompt")


def save_template_video_draft_image_prompt(items: list[dict]) -> None:
    """完整保存剪映草稿图片提示词及生成状态。"""
    _save_image_prompt_table("template_video_draft_image_prompt", items)


def _article_template_label(label: str) -> str:
    text = str(label or "").strip()
    stripped = re.sub(r"^\d+\s+", "", text)
    return stripped or text or "未命名模板"


def list_template_article() -> list[dict[str, object]]:
    with _connect() as connection:
        rows = connection.execute(
            'SELECT id, "key", name, html FROM template_article '
            "WHERE \"key\" != 'random' ORDER BY id"
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "key": str(row["key"]),
            "name": str(row["name"]),
            "html": str(row["html"] or ""),
        }
        for row in rows
    ]


def _normalize_template_article_id(value: object) -> object:
    text = str(value if value is not None else "").strip()
    if text.lower() in {"", "0", "random"}:
        return "random"
    try:
        item_id = int(text)
    except (TypeError, ValueError):
        return "random"
    return item_id if item_id > 0 else "random"


def get_template_article_selection() -> object:
    from api.services.app_setting import KEY_ARTICLE_TEMPLATE_SETTING, get_setting

    saved = get_setting(KEY_ARTICLE_TEMPLATE_SETTING, {})
    if not isinstance(saved, dict):
        return "random"
    if "id" in saved:
        selected = _normalize_template_article_id(saved.get("id"))
        if selected == "random":
            return "random"
        with _connect() as connection:
            row = connection.execute(
                "SELECT id FROM template_article WHERE id = ?",
                (int(selected),),
            ).fetchone()
        return int(row["id"]) if row else "random"
    template = str(saved.get("template") or "random").strip()
    if template in {"", "random"}:
        return "random"
    with _connect() as connection:
        row = connection.execute(
            'SELECT id FROM template_article WHERE "key" = ?',
            (template,),
        ).fetchone()
    return int(row["id"]) if row else "random"


def get_selected_template_article_name() -> str:
    selected = get_template_article_selection()
    if selected == "random":
        return "random"
    with _connect() as connection:
        row = connection.execute(
            'SELECT "key" FROM template_article WHERE id = ?',
            (int(selected),),
        ).fetchone()
    key = str(row["key"] or "").strip() if row else ""
    return key if key and key != "random" else "random"


def select_template_article(article_id: object) -> object:
    from api.services.app_setting import KEY_ARTICLE_TEMPLATE_SETTING, set_setting

    selected = _normalize_template_article_id(article_id)
    if selected != "random":
        with _connect() as connection:
            exists = connection.execute(
                "SELECT id FROM template_article WHERE id = ?",
                (int(selected),),
            ).fetchone()
        if not exists:
            raise KeyError(f"文章模板不存在：{selected}")
    set_setting(KEY_ARTICLE_TEMPLATE_SETTING, {"id": selected})
    return selected


def save_template_article(items: list[dict]) -> None:
    now = _now()
    with _connect() as connection:
        connection.execute("DELETE FROM template_article")
        for item in items:
            key = str(item.get("key") or "").strip()
            name = _article_template_label(str(item.get("name") or ""))
            if not key or key == "random" or not name:
                continue
            connection.execute(
                "INSERT INTO template_article"
                '("key", name, html, created_at, updated_at) '
                "VALUES (?, ?, ?, ?, ?)",
                (
                    key,
                    name,
                    str(item.get("html") or ""),
                    now,
                    now,
                ),
            )
        connection.commit()


def _collect_article_template_rows() -> list[dict]:
    from api.core.article_template import available_template, render_article

    sample_body = (
        "这是文章模板的示例正文。\n\n<h2>示例小标题</h2>\n\n模板会保留安全的富文本结构。"
    )
    rows: list[dict] = []
    for template in available_template():
        key = str(template.get("template_id") or "").strip()
        if not key or key == "random":
            continue
        rows.append(
            {
                "key": key,
                "name": _article_template_label(str(template.get("label") or key)),
                "html": render_article(template, "示例文章标题", sample_body, {}),
            }
        )
    return rows


def sync_template_article() -> list[dict[str, object]]:
    now = _now()
    rows = _collect_article_template_rows()
    keys = [str(row["key"]) for row in rows]
    with _connect() as connection:
        existing = {
            str(row["key"]): int(row["id"])
            for row in connection.execute('SELECT id, "key" FROM template_article').fetchall()
        }
        for row in rows:
            if row["key"] in existing:
                connection.execute(
                    'UPDATE template_article SET name = ?, html = ?, updated_at = ? WHERE "key" = ?',
                    (row["name"], row["html"], now, row["key"]),
                )
            else:
                connection.execute(
                    'INSERT INTO template_article("key", name, html, created_at, updated_at) '
                    "VALUES (?, ?, ?, ?, ?)",
                    (row["key"], row["name"], row["html"], now, now),
                )
        if keys:
            placeholders = ",".join("?" * len(keys))
            connection.execute(
                f'DELETE FROM template_article WHERE "key" NOT IN ({placeholders})',
                keys,
            )
        else:
            connection.execute("DELETE FROM template_article")
        connection.commit()
    return list_template_article()


def ensure_template_article() -> list[dict[str, object]]:
    """模板以 template 目录下的 json 文件为唯一来源，读取时直接按文件同步。"""
    with _connect() as connection:
        connection.execute("DELETE FROM template_article WHERE \"key\" = 'random'")
        connection.commit()
    sync_template_article()
    return list_template_article()


def _path_in_folder(path: str, folder: str) -> bool:
    folder_text = str(folder or "").strip()
    if not folder_text:
        return False
    try:
        Path(path).resolve().relative_to(Path(folder_text).resolve())
    except (OSError, ValueError):
        return False
    return True


def sync_content_files(
    table: str,
    files: list[tuple[str, str]],
    folder: str = "",
) -> dict[str, int]:
    """按目录扫描结果登记本地媒体文件，返回 path -> id。"""
    if table not in _CONTENT_FILE_TABLES:
        raise ValueError(f"unknown media table: {table}")
    now = _now()
    unique: dict[str, str] = {}
    for name, path in files:
        full = str(path or "").strip()
        if not full:
            continue
        unique[full] = str(name or Path(full).name)
    folder_text = str(folder or "").strip()
    with _connect() as connection:
        if unique:
            connection.executemany(
                f'INSERT INTO "{table}"(name, path, created_at, updated_at) '
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET "
                "name = excluded.name, updated_at = excluded.updated_at",
                [
                    (name, path, now, now)
                    for path, name in unique.items()
                ],
            )
        existing = connection.execute(f'SELECT id, path FROM "{table}"').fetchall()
        stale_ids = [
            int(row["id"])
            for row in existing
            if str(row["path"]) not in unique
            and (not folder_text or _path_in_folder(str(row["path"]), folder_text))
        ]
        if stale_ids:
            placeholders = ",".join("?" * len(stale_ids))
            connection.execute(
                f'DELETE FROM "{table}" WHERE id IN ({placeholders})',
                stale_ids,
            )
        if unique:
            placeholders = ",".join("?" * len(unique))
            rows = connection.execute(
                f'SELECT id, path FROM "{table}" WHERE path IN ({placeholders})',
                tuple(unique),
            ).fetchall()
        else:
            rows = []
        connection.commit()
    return {str(row["path"]): int(row["id"]) for row in rows}


def resolve_content_file_paths(table: str, values: list[object]) -> list[str]:
    """把素材 id（或旧路径）解析成本地文件路径，保持原顺序。"""
    if table not in _CONTENT_FILE_TABLES:
        raise ValueError(f"unknown media table: {table}")
    ids: list[int] = []
    ordered: list[tuple[str, int | None, str]] = []
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        if text.isdigit():
            item_id = int(text)
            ids.append(item_id)
            ordered.append(("id", item_id, ""))
        else:
            ordered.append(("path", None, text))
    by_id: dict[int, str] = {}
    if ids:
        with _connect() as connection:
            placeholders = ",".join("?" * len(ids))
            rows = connection.execute(
                f'SELECT id, path FROM "{table}" WHERE id IN ({placeholders})',
                ids,
            ).fetchall()
        by_id = {int(row["id"]): str(row["path"]) for row in rows if row["path"]}
    paths: list[str] = []
    for kind, item_id, path in ordered:
        if kind == "id" and item_id is not None:
            resolved = by_id.get(item_id, "")
            if resolved:
                paths.append(resolved)
        elif path:
            paths.append(path)
    return paths


def get_content_file_path_map(table: str, ids: list[object]) -> dict[int, str]:
    """按 id 批量取素材文件路径，返回 id -> path。"""
    if table not in _CONTENT_FILE_TABLES:
        raise ValueError(f"unknown media table: {table}")
    int_ids: list[int] = []
    for value in ids:
        text = str(value or "").strip()
        if text.isdigit():
            item_id = int(text)
            if item_id not in int_ids:
                int_ids.append(item_id)
    if not int_ids:
        return {}
    with _connect() as connection:
        placeholders = ",".join("?" * len(int_ids))
        rows = connection.execute(
            f'SELECT id, path FROM "{table}" WHERE id IN ({placeholders})',
            int_ids,
        ).fetchall()
    return {int(row["id"]): str(row["path"]) for row in rows if row["path"]}


def delete_content_files(table: str, ids: list[object]) -> list[int]:
    """按 id 删除素材登记记录，返回实际删除的 id。"""
    if table not in _CONTENT_FILE_TABLES:
        raise ValueError(f"unknown media table: {table}")
    int_ids = list(get_content_file_path_map(table, ids))
    if not int_ids:
        return []
    with _connect() as connection:
        placeholders = ",".join("?" * len(int_ids))
        connection.execute(
            f'DELETE FROM "{table}" WHERE id IN ({placeholders})',
            int_ids,
        )
        connection.commit()
    return int_ids


def sync_content_media(category: str, files: list[tuple[str, str]]) -> dict[str, int]:
    """兼容旧调用：按素材类别写入拆分后的表。"""
    table = next((name for cat, name in _CONTENT_MEDIA_SPLIT if cat == category), "")
    if not table:
        return {}
    folder = str(Path(files[0][1]).parent) if files else ""
    return sync_content_files(table, files, folder)
