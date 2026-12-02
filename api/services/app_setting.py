"""应用配置键值存储（viya_media.db 的 config 表）。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import fields
from datetime import datetime, timezone
from typing import Any, Optional

from api.config import (
    CATALOG_CONFIG_FILE,
    CATALOG_DIR_LABELS,
    KEY_MUSIC_DIR,
    LEGACY_CATALOG_KEY_ALIASES,
    SOURCE_DIR,
    TMP_DIR,
    VIYA_MEDIA_DB_FILE,
    default_catalog_paths,
    ensure_data_dir,
    normalize_catalog_key,
)
from api.core.models import EditSetting, ImageEditSetting
from api.services.schema import apply_schema

KEY_CATALOG_PATHS = "catalog_paths"
KEY_DRAFT_TEMPLATE_INDEX = "draft_template_index"
KEY_DRAFT_TEMPLATE_INDEX_IMAGE = "draft_template_index_image"
KEY_DRAFT_TEMPLATE_INDEX_VIDEO = "draft_template_index_video"
KEY_ARTICLE_TEMPLATE_SETTING = "article_template_setting"
KEY_ZHIPU_API_KEY = "zhipu_api_key"
KEY_AI_SETTING = "ai_setting"
KEY_COMFYUI_SETTING = "comfyui_setting"
KEY_COMFYUI_DRAFT_SETTING = "comfyui_draft_setting"
KEY_ARTICLE_IMAGE_SETTING = "article_image_setting"
KEY_COMFYUI_WIDTH = "comfyui_width"
KEY_COMFYUI_HEIGHT = "comfyui_height"
KEY_COMFYUI_BATCH_SIZE = "comfyui_batch_size"
KEY_COMFYUI_OUTPUT_PATH = "comfyui_output_path"
KEY_DEDUP_VIDEO = "dedup_video"
KEY_DEDUP_IMAGE = "dedup_image"
KEY_IMAGE_RULE = "image_rule"
KEY_VIDEO_AI_RULE = "video_ai_rule"
KEY_XHS_ACCOUNT = "xhs_account"
KEY_BAIDU_PAN_COOKIE = "baidu_pan_cookie"
KEY_BAIDU_PAN_PWD = "baidu_pan_pwd"
KEY_CIMI_TOKEN = "cimi_token"
KEY_CIMI_ACCOUNT = "cimi_account"

COMFYUI_SPLIT_KEYS = (
    (KEY_COMFYUI_WIDTH, "width"),
    (KEY_COMFYUI_HEIGHT, "height"),
    (KEY_COMFYUI_BATCH_SIZE, "batch_size"),
    (KEY_COMFYUI_OUTPUT_PATH, "output_path"),
)

CONFIG_LABELS = {
    **CATALOG_DIR_LABELS,
    KEY_CATALOG_PATHS: "目录配置",
    KEY_DRAFT_TEMPLATE_INDEX: "剪映模板顺序",
    KEY_DRAFT_TEMPLATE_INDEX_IMAGE: "剪映模板顺序（图片）",
    KEY_DRAFT_TEMPLATE_INDEX_VIDEO: "剪映模板顺序（视频）",
    KEY_ARTICLE_TEMPLATE_SETTING: "文章模板设置",
    KEY_ZHIPU_API_KEY: "智谱 API Key",
    KEY_AI_SETTING: "AI 接口设置",
    KEY_COMFYUI_SETTING: "ComfyUI 生图设置",
    KEY_COMFYUI_DRAFT_SETTING: "草稿生图 ComfyUI 设置",
    KEY_ARTICLE_IMAGE_SETTING: "文章生图设置",
    KEY_DEDUP_VIDEO: "视频去重设置",
    KEY_DEDUP_IMAGE: "图片去重设置",
    KEY_IMAGE_RULE: "作图规则",
    KEY_VIDEO_AI_RULE: "AI视频剪辑规则",
    KEY_XHS_ACCOUNT: "小红书帐号",
    KEY_BAIDU_PAN_COOKIE: "百度网盘 Cookie",
    KEY_BAIDU_PAN_PWD: "百度网盘提取码",
    KEY_CIMI_TOKEN: "次幂访问凭证",
    KEY_CIMI_ACCOUNT: "次幂数据账号",
}

_migrated_legacy = False
_migrated_catalog_paths = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _encode_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _parse_value(raw: str) -> Any:
    text = str(raw)
    try:
        return json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return text


def _public_config_value(key: str, value: Any) -> Any:
    if key == KEY_XHS_ACCOUNT:
        return public_xhs_account(value)
    return value


def _config_label(key: str, label: str | None = None) -> str:
    text = str(label or "").strip()
    if text:
        return text
    return CONFIG_LABELS.get(str(key), str(key))


def _connect() -> sqlite3.Connection:
    ensure_data_dir()
    connection = sqlite3.connect(str(VIYA_MEDIA_DB_FILE), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    apply_schema(connection)
    _migrate_chinese_catalog_keys(connection)
    _migrate_config_key_renames(connection)
    _migrate_comfyui_split_keys(connection)
    _migrate_split_dedup_keys(connection)
    _normalize_dedup_blobs(connection)
    _fill_known_config_labels(connection)
    connection.commit()
    return connection


def _migrate_chinese_catalog_keys(connection: sqlite3.Connection) -> None:
    """把 config 表里旧的中文目录 key 改成英文 key。"""
    existing = {
        str(row["key"])
        for row in connection.execute("SELECT key FROM config").fetchall()
    }
    for old_key, new_key in LEGACY_CATALOG_KEY_ALIASES.items():
        if old_key not in existing or old_key == new_key:
            continue
        if new_key not in existing:
            connection.execute(
                "UPDATE config SET key = ?, label = ? WHERE key = ?",
                (new_key, CONFIG_LABELS.get(new_key, new_key), old_key),
            )
            existing.add(new_key)
        connection.execute("DELETE FROM config WHERE key = ?", (old_key,))
        existing.discard(old_key)


def _migrate_config_key_renames(connection: sqlite3.Connection) -> None:
    """把旧的复数配置键改成单数。"""
    existing = {
        str(row["key"])
        for row in connection.execute("SELECT key FROM config").fetchall()
    }
    for old_key, new_key in (
        ("comfyui_settings", "comfyui_setting"),
        ("article_template_settings", "article_template_setting"),
    ):
        if old_key not in existing or old_key == new_key:
            continue
        if new_key not in existing:
            connection.execute(
                "UPDATE config SET key = ? WHERE key = ?",
                (new_key, old_key),
            )
            existing.add(new_key)
        connection.execute("DELETE FROM config WHERE key = ?", (old_key,))
        existing.discard(old_key)


def _migrate_comfyui_split_keys(connection: sqlite3.Connection) -> None:
    """把旧的 comfyui_* 拆分字段合并成 comfyui_setting JSON。"""
    existing = {
        str(row["key"]): _parse_value(str(row["value"]))
        for row in connection.execute("SELECT key, value FROM config").fetchall()
    }
    split = {field: existing[key] for key, field in COMFYUI_SPLIT_KEYS if key in existing}
    current = existing.get(KEY_COMFYUI_SETTING)
    if not split and isinstance(current, dict):
        return
    if not split and current is None:
        return
    merged = current if isinstance(current, dict) else {}
    for field, value in split.items():
        if field not in merged or merged.get(field) in (None, ""):
            merged[field] = value
    payload = normalize_comfyui_setting(merged)
    now = _now()
    connection.execute(
        "INSERT INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET "
        "label = excluded.label, value = excluded.value, updated_at = excluded.updated_at",
        (
            KEY_COMFYUI_SETTING,
            CONFIG_LABELS[KEY_COMFYUI_SETTING],
            _encode_value(payload),
            now,
        ),
    )
    for key, _field in COMFYUI_SPLIT_KEYS:
        connection.execute("DELETE FROM config WHERE key = ?", (key,))


def _migrate_split_dedup_keys(connection: sqlite3.Connection) -> None:
    """把旧的 video_dedup_* / image_dedup_* 合并成 dedup_video / dedup_image。"""
    rows = connection.execute("SELECT key, value FROM config").fetchall()
    video_legacy: dict[str, Any] = {}
    image_legacy: dict[str, Any] = {}
    drop_keys: list[str] = []
    for row in rows:
        key = str(row["key"])
        if key.startswith("video_dedup_"):
            video_legacy[key[len("video_") :]] = _parse_value(str(row["value"]))
            drop_keys.append(key)
        elif key.startswith("image_dedup_"):
            image_legacy[key[len("image_") :]] = _parse_value(str(row["value"]))
            drop_keys.append(key)

    def merge_blob(target_key: str, label: str, incoming: dict[str, Any]) -> None:
        if not incoming:
            return
        current_row = connection.execute(
            "SELECT value FROM config WHERE key = ?",
            (target_key,),
        ).fetchone()
        current = _parse_value(str(current_row["value"])) if current_row is not None else {}
        if not isinstance(current, dict):
            current = {}
        merged = dict(current)
        for name, value in incoming.items():
            short = _dedup_short_name(str(name))
            if short not in merged:
                merged[short] = 1 if _as_bool(value, False) else 0
        now = _now()
        connection.execute(
            "INSERT INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET "
            "label = excluded.label, value = excluded.value, updated_at = excluded.updated_at",
            (target_key, label, _encode_value(merged), now),
        )

    merge_blob(KEY_DEDUP_VIDEO, CONFIG_LABELS[KEY_DEDUP_VIDEO], video_legacy)
    merge_blob(KEY_DEDUP_IMAGE, CONFIG_LABELS[KEY_DEDUP_IMAGE], image_legacy)
    for key in drop_keys:
        connection.execute("DELETE FROM config WHERE key = ?", (key,))


def _normalize_dedup_blobs(connection: sqlite3.Connection) -> None:
    """把已有去重 JSON 收成短字段名 + 1/0。"""
    now = _now()
    for key, model, label in (
        (KEY_DEDUP_VIDEO, EditSetting, CONFIG_LABELS[KEY_DEDUP_VIDEO]),
        (KEY_DEDUP_IMAGE, ImageEditSetting, CONFIG_LABELS[KEY_DEDUP_IMAGE]),
    ):
        row = connection.execute(
            "SELECT value FROM config WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            continue
        stored = _parse_value(str(row["value"]))
        payload = _dedup_json(model, stored)
        if stored == payload:
            continue
        connection.execute(
            "UPDATE config SET label = ?, value = ?, updated_at = ? WHERE key = ?",
            (label, _encode_value(payload), now, key),
        )


def _fill_known_config_labels(connection: sqlite3.Connection) -> None:
    for key, label in CONFIG_LABELS.items():
        connection.execute(
            "UPDATE config SET label = ? WHERE key = ? AND (TRIM(COALESCE(label, '')) = '' OR label = key)",
            (label, key),
        )


def get_setting(key: str, default: Any = None) -> Any:
    migrate_legacy_catalog_config()
    with _connect() as connection:
        row = connection.execute(
            "SELECT value FROM config WHERE key = ?",
            (key,),
        ).fetchone()
    if row is None:
        return default
    return _parse_value(str(row["value"]))


def list_config_rows() -> list[dict[str, Any]]:
    migrate_legacy_catalog_config()
    with _connect() as connection:
        rows = connection.execute(
            "SELECT key, label, value, updated_at FROM config ORDER BY key"
        ).fetchall()
    return [
        {
            "key": str(row["key"]),
            "label": str(row["label"] or ""),
            "value": _public_config_value(str(row["key"]), _parse_value(str(row["value"]))),
            "updated_at": str(row["updated_at"] or ""),
        }
        for row in rows
    ]


def get_setting_map(keys: list[str] | None = None) -> dict[str, Any]:
    migrate_legacy_catalog_config()
    with _connect() as connection:
        if keys:
            if not keys:
                return {}
            placeholders = ",".join("?" * len(keys))
            rows = connection.execute(
                f"SELECT key, value FROM config WHERE key IN ({placeholders})",
                list(keys),
            ).fetchall()
        else:
            rows = connection.execute("SELECT key, value FROM config").fetchall()
    return {str(row["key"]): _parse_value(str(row["value"])) for row in rows}


def set_setting(key: str, value: Any) -> None:
    set_setting_map({key: value})


def set_setting_map(values: dict[str, Any], labels: dict[str, str] | None = None) -> None:
    if not values:
        return
    migrate_legacy_catalog_config()
    now = _now()
    with _connect() as connection:
        for key, value in values.items():
            label = _config_label(str(key), (labels or {}).get(str(key)))
            connection.execute(
                "INSERT INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET "
                "label = excluded.label, value = excluded.value, updated_at = excluded.updated_at",
                (str(key), label, _encode_value(value), now),
            )
        connection.commit()


def delete_setting(key: str) -> None:
    migrate_legacy_catalog_config()
    with _connect() as connection:
        connection.execute("DELETE FROM config WHERE key = ?", (key,))
        connection.commit()


def default_comfyui_setting() -> dict[str, Any]:
    return {
        "width": 1080,
        "height": 1920,
        "batch_size": 1,
        "comfyui_path": r"F:\comfyUI\ComfyUI",
        "output_path": str((SOURCE_DIR / "视频图片").resolve()),
        "create_folder": True,
    }


def default_comfyui_draft_setting() -> dict[str, Any]:
    setting = default_comfyui_setting()
    setting["output_path"] = str((TMP_DIR / "content_ai_draw_output").resolve())
    return setting


def _positive_int(value: Any, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def normalize_comfyui_setting(raw: Any, defaults: dict[str, Any] | None = None) -> dict[str, Any]:
    defaults = defaults or default_comfyui_setting()
    data = raw if isinstance(raw, dict) else {}
    output_path = str(data.get("output_path") or defaults["output_path"]).strip() or defaults["output_path"]
    if "viya_video_cut" in output_path:
        output_path = output_path.replace("viya_video_cut", "viya_media")
    comfyui_path = str(data.get("comfyui_path") or defaults["comfyui_path"]).strip() or defaults["comfyui_path"]
    return {
        "width": _positive_int(data.get("width"), int(defaults["width"])),
        "height": _positive_int(data.get("height"), int(defaults["height"])),
        "batch_size": _positive_int(data.get("batch_size"), int(defaults["batch_size"])),
        "comfyui_path": comfyui_path,
        "output_path": output_path,
        "create_folder": (
            bool(defaults["create_folder"])
            if "create_folder" not in data
            else bool(data.get("create_folder"))
        ),
    }


def get_zhipu_api_key() -> str:
    return str(get_setting(KEY_ZHIPU_API_KEY, "") or "").strip()


def set_zhipu_api_key(key: str) -> str:
    text = str(key or "").strip()
    set_setting_map({KEY_ZHIPU_API_KEY: text})
    return text


ZHIPU_MODELS = ("glm-4.7-flash",)


def default_ai_setting() -> dict[str, Any]:
    return {
        "provider": "zhipu",
        "zhipu": {"model": ZHIPU_MODELS[0], "api_key": ""},
        "openai": {"base_url": "", "model": "", "api_key": ""},
    }


def get_ai_setting() -> dict[str, Any]:
    data = get_setting(KEY_AI_SETTING, {}) or {}
    if not isinstance(data, dict):
        data = {}
    setting = default_ai_setting()
    provider = str(data.get("provider") or "").strip()
    setting["provider"] = provider if provider in ("zhipu", "openai") else "zhipu"
    zhipu = data.get("zhipu") if isinstance(data.get("zhipu"), dict) else {}
    openai = data.get("openai") if isinstance(data.get("openai"), dict) else {}
    if not zhipu and not openai:
        legacy_key = str(data.get("api_key") or "").strip() or get_zhipu_api_key()
        legacy_model = str(data.get("model") or "").strip()
        if setting["provider"] == "openai":
            openai = {
                "base_url": str(data.get("base_url") or "").strip(),
                "model": legacy_model,
                "api_key": legacy_key,
            }
        else:
            zhipu = {"model": legacy_model, "api_key": legacy_key}
    model = str(zhipu.get("model") or "").strip()
    setting["zhipu"] = {
        "model": model if model in ZHIPU_MODELS else ZHIPU_MODELS[0],
        "api_key": str(zhipu.get("api_key") or "").strip() or get_zhipu_api_key(),
    }
    setting["openai"] = {
        "base_url": str(openai.get("base_url") or "").strip(),
        "model": str(openai.get("model") or "").strip(),
        "api_key": str(openai.get("api_key") or "").strip(),
    }
    return setting


def set_ai_setting(data: dict[str, Any]) -> dict[str, Any]:
    current = get_ai_setting()
    incoming = data if isinstance(data, dict) else {}
    provider = str(incoming.get("provider") or current["provider"]).strip()
    current["provider"] = provider if provider in ("zhipu", "openai") else "zhipu"
    zhipu = incoming.get("zhipu") if isinstance(incoming.get("zhipu"), dict) else {}
    openai = incoming.get("openai") if isinstance(incoming.get("openai"), dict) else {}
    model = str(zhipu.get("model") or current["zhipu"]["model"]).strip()
    current["zhipu"] = {
        "model": model if model in ZHIPU_MODELS else ZHIPU_MODELS[0],
        "api_key": str(zhipu.get("api_key") if "api_key" in zhipu else current["zhipu"]["api_key"]).strip(),
    }
    current["openai"] = {
        "base_url": str(openai.get("base_url") if "base_url" in openai else current["openai"]["base_url"]).strip(),
        "model": str(openai.get("model") if "model" in openai else current["openai"]["model"]).strip(),
        "api_key": str(openai.get("api_key") if "api_key" in openai else current["openai"]["api_key"]).strip(),
    }
    set_setting_map({KEY_AI_SETTING: current})
    set_zhipu_api_key(current["zhipu"]["api_key"])
    return current


def get_cimi_account() -> dict[str, str]:
    data = get_setting(KEY_CIMI_ACCOUNT, {}) or {}
    if not isinstance(data, dict):
        data = {}
    return {
        "app_id": str(data.get("app_id") or "").strip(),
        "app_secret": str(data.get("app_secret") or "").strip(),
    }


def set_cimi_account(data: dict[str, Any]) -> dict[str, str]:
    current = get_cimi_account()
    incoming = data if isinstance(data, dict) else {}
    current["app_id"] = str(incoming.get("app_id") if "app_id" in incoming else current["app_id"]).strip()
    current["app_secret"] = str(
        incoming.get("app_secret") if "app_secret" in incoming else current["app_secret"]
    ).strip()
    set_setting_map({KEY_CIMI_ACCOUNT: current})
    return current


def get_cimi_token() -> dict[str, Any]:
    data = get_setting(KEY_CIMI_TOKEN, {}) or {}
    if not isinstance(data, dict):
        return {"access_token": "", "expires_at": 0}
    return {
        "access_token": str(data.get("access_token") or "").strip(),
        "expires_at": int(data.get("expires_at") or 0),
    }


def set_cimi_token(access_token: str, expires_at: int) -> None:
    set_setting_map({
        KEY_CIMI_TOKEN: {
            "access_token": str(access_token or "").strip(),
            "expires_at": int(expires_at or 0),
        }
    })


def get_baidu_pan_cookie() -> str:
    return str(get_setting(KEY_BAIDU_PAN_COOKIE, "") or "").strip()


def set_baidu_pan_cookie(cookie: str) -> str:
    text = str(cookie or "").strip()
    set_setting_map({KEY_BAIDU_PAN_COOKIE: text})
    return text


def get_baidu_pan_pwd() -> str:
    return str(get_setting(KEY_BAIDU_PAN_PWD, "") or "").strip()


def set_baidu_pan_pwd(pwd: str) -> str:
    text = str(pwd or "").strip()
    set_setting_map({KEY_BAIDU_PAN_PWD: text})
    return text


def get_comfyui_setting() -> dict[str, Any]:
    return normalize_comfyui_setting(get_setting(KEY_COMFYUI_SETTING, None))


def set_comfyui_setting(raw: Any) -> dict[str, Any]:
    setting = normalize_comfyui_setting(raw)
    set_setting_map({KEY_COMFYUI_SETTING: setting})
    for key, _field in COMFYUI_SPLIT_KEYS:
        delete_setting(key)
    return setting


def get_comfyui_draft_setting() -> dict[str, Any]:
    return normalize_comfyui_setting(
        get_setting(KEY_COMFYUI_DRAFT_SETTING, None),
        default_comfyui_draft_setting(),
    )


def set_comfyui_draft_setting(raw: Any) -> dict[str, Any]:
    setting = normalize_comfyui_setting(raw, default_comfyui_draft_setting())
    set_setting_map({KEY_COMFYUI_DRAFT_SETTING: setting})
    return setting


def default_article_image_setting() -> dict[str, Any]:
    return {"width": 1080, "height": 1440}


def normalize_article_image_setting(raw: Any) -> dict[str, Any]:
    defaults = default_article_image_setting()
    data = raw if isinstance(raw, dict) else {}
    return {
        "width": _positive_int(data.get("width"), int(defaults["width"])),
        "height": _positive_int(data.get("height"), int(defaults["height"])),
    }


def get_article_image_setting() -> dict[str, Any]:
    return normalize_article_image_setting(get_setting(KEY_ARTICLE_IMAGE_SETTING, None))


def set_article_image_setting(raw: Any) -> dict[str, Any]:
    setting = normalize_article_image_setting(raw)
    set_setting_map({KEY_ARTICLE_IMAGE_SETTING: setting})
    return setting


def default_video_ai_rule() -> dict[str, Any]:
    return {"template": "sequence", "material_type": "image"}


def normalize_video_ai_rule(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    template = str(data.get("template") or "sequence").strip() or "sequence"
    material_type = str(data.get("material_type") or "image").strip().lower()
    if material_type not in {"video", "image"}:
        material_type = "image"
    return {"template": template, "material_type": material_type}


def get_video_ai_rule() -> dict[str, Any]:
    return normalize_video_ai_rule(get_setting(KEY_VIDEO_AI_RULE, None))


def set_video_ai_rule(raw: Any) -> dict[str, Any]:
    setting = normalize_video_ai_rule(raw)
    set_setting_map({KEY_VIDEO_AI_RULE: setting})
    return setting


def _account_slug(value: str) -> str:
    text = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(value or "").strip())
    text = text.strip("-_")
    return text or "account"


def default_xhs_account() -> dict[str, Any]:
    return {
        "current_id": "default",
        "list": [
            {
                "id": "default",
                "name": "默认帐号",
                "remark": "",
            }
        ],
    }


def normalize_xhs_account(raw: Any) -> dict[str, Any]:
    defaults = default_xhs_account()
    data = raw if isinstance(raw, dict) else {}
    items = []
    seen = set()
    for index, item in enumerate(data.get("list") or defaults["list"]):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip() or f"帐号{index + 1}"
        account_id = _account_slug(str(item.get("id") or name))
        if account_id in seen:
            account_id = f"{account_id}-{index + 1}"
        seen.add(account_id)
        storage_state = item.get("storage_state")
        items.append({
            "id": account_id,
            "name": name,
            "remark": str(item.get("remark") or "").strip(),
            "storage_state": storage_state if isinstance(storage_state, dict) else {},
        })
    if not items:
        items = list(defaults["list"])
    current_id = str(data.get("current_id") or "").strip()
    if current_id not in {item["id"] for item in items}:
        current_id = items[0]["id"]
    return {"current_id": current_id, "list": items}


def get_xhs_account() -> dict[str, Any]:
    return normalize_xhs_account(get_setting(KEY_XHS_ACCOUNT, None))


def set_xhs_account(raw: Any) -> dict[str, Any]:
    setting = normalize_xhs_account(raw)
    existing = normalize_xhs_account(get_setting(KEY_XHS_ACCOUNT, None) or {})
    existing_map = {item["id"]: item for item in existing["list"]}
    for item in setting["list"]:
        if item.get("storage_state"):
            continue
        old = existing_map.get(item["id"]) or {}
        if isinstance(old.get("storage_state"), dict):
            item["storage_state"] = old["storage_state"]
    set_setting_map({KEY_XHS_ACCOUNT: setting})
    return setting


def public_xhs_account(raw: Any = None) -> dict[str, Any]:
    """给前端的帐号列表，不带 cookie。"""
    setting = normalize_xhs_account(raw if raw is not None else get_setting(KEY_XHS_ACCOUNT, None))
    return {
        "current_id": setting["current_id"],
        "list": [
            {
                "id": item["id"],
                "name": item["name"],
                "remark": item["remark"],
                "logged_in": bool((item.get("storage_state") or {}).get("cookies")),
            }
            for item in setting["list"]
        ],
    }


def get_xhs_account_storage(account_id: Optional[str] = None) -> dict[str, Any]:
    account = get_current_xhs_account() if not account_id else None
    if account_id:
        setting = get_xhs_account()
        for item in setting["list"]:
            if item["id"] == account_id:
                account = item
                break
    if not account:
        return {}
    storage = account.get("storage_state")
    return storage if isinstance(storage, dict) else {}


def save_xhs_account_storage(account_id: str, storage_state: dict[str, Any]) -> dict[str, Any]:
    setting = get_xhs_account()
    found = False
    for item in setting["list"]:
        if item["id"] != account_id:
            continue
        item["storage_state"] = storage_state if isinstance(storage_state, dict) else {}
        found = True
        break
    if not found:
        raise ValueError("未找到该帐号")
    return set_xhs_account(setting)


def get_current_xhs_account() -> dict[str, Any]:
    setting = get_xhs_account()
    current_id = setting["current_id"]
    for item in setting["list"]:
        if item["id"] == current_id:
            return item
    return setting["list"][0]


def get_app_config() -> dict[str, Any]:
    return {
        "zhipu_api_key": get_zhipu_api_key(),
        "ai_setting": get_ai_setting(),
        "cimi_account": get_cimi_account(),
        "baidu_pan_cookie": get_baidu_pan_cookie(),
        "baidu_pan_pwd": get_baidu_pan_pwd(),
        "comfyui_setting": get_comfyui_setting(),
        "comfyui_saved": comfyui_setting_saved(),
        "comfyui_draft_setting": get_comfyui_draft_setting(),
        "article_image_setting": get_article_image_setting(),
        "dedup_video": get_video_dedup_json(),
        "dedup_image": get_image_dedup_json(),
        "image_rule": get_image_rule(),
        "video_ai_rule": get_video_ai_rule(),
        "xhs_account": public_xhs_account(),
    }


def comfyui_setting_saved() -> bool:
    stored = get_setting_map([KEY_COMFYUI_SETTING])
    return KEY_COMFYUI_SETTING in stored


def _dedup_field_names(model: type) -> list[str]:
    return [item.name for item in fields(model) if item.name.startswith("dedup_")]


def _dedup_short_name(name: str) -> str:
    text = str(name or "")
    return text[6:] if text.startswith("dedup_") else text


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    return default


def _lookup_dedup_value(data: dict[str, Any], name: str, default: bool) -> bool:
    short = _dedup_short_name(name)
    if name in data:
        return _as_bool(data[name], default)
    if short in data:
        return _as_bool(data[short], default)
    return default


def _dedup_json(model: type, stored: Any, updates: dict[str, Any] | None = None) -> dict[str, int]:
    defaults = model()
    data = stored if isinstance(stored, dict) else {}
    incoming = updates if isinstance(updates, dict) else {}
    payload: dict[str, int] = {}
    for name in _dedup_field_names(model):
        short = _dedup_short_name(name)
        default = bool(getattr(defaults, name))
        if name in incoming:
            enabled = _as_bool(incoming[name], default)
        elif short in incoming:
            enabled = _as_bool(incoming[short], default)
        else:
            enabled = _lookup_dedup_value(data, name, default)
        payload[short] = 1 if enabled else 0
    return payload


def _dedup_flags(payload: dict[str, int]) -> dict[str, bool]:
    return {f"dedup_{name}": bool(value) for name, value in payload.items()}


def video_dedup_fields() -> list[str]:
    return _dedup_field_names(EditSetting)


def image_dedup_fields() -> list[str]:
    return _dedup_field_names(ImageEditSetting)


def get_video_dedup_json() -> dict[str, int]:
    return _dedup_json(EditSetting, get_setting(KEY_DEDUP_VIDEO, None))


def get_image_dedup_json() -> dict[str, int]:
    return _dedup_json(ImageEditSetting, get_setting(KEY_DEDUP_IMAGE, None))


def get_video_dedup() -> dict[str, bool]:
    return _dedup_flags(get_video_dedup_json())


def get_image_dedup() -> dict[str, bool]:
    return _dedup_flags(get_image_dedup_json())


def _write_dedup_blob(key: str, model: type, values: dict[str, Any]) -> dict[str, bool]:
    payload = _dedup_json(model, get_setting(key, None), values)
    set_setting_map({key: payload})
    return _dedup_flags(payload)


def set_video_dedup(values: dict[str, Any], labels: dict[str, str] | None = None) -> dict[str, bool]:
    return _write_dedup_blob(KEY_DEDUP_VIDEO, EditSetting, values)


def set_image_dedup(values: dict[str, Any], labels: dict[str, str] | None = None) -> dict[str, bool]:
    return _write_dedup_blob(KEY_DEDUP_IMAGE, ImageEditSetting, values)


IMAGE_RULE_FIT_MODES = {"cover", "contain", "stretch"}
IMAGE_RULE_EXPORT_FORMATS = {"jpg", "png", "gif"}


def default_image_rule() -> dict[str, Any]:
    defaults = ImageEditSetting()
    return {
        "width": int(defaults.width),
        "height": int(defaults.height),
        "fit_mode": str(defaults.fit_mode),
        "export_format": str(defaults.export_format),
        "generation_count": int(defaults.generation_count),
    }


def normalize_image_rule(raw: Any) -> dict[str, Any]:
    defaults = default_image_rule()
    data = raw if isinstance(raw, dict) else {}
    width = _positive_int(data.get("width"), int(defaults["width"]))
    height = _positive_int(data.get("height"), int(defaults["height"]))
    width = min(max(width, 64), 7680)
    height = min(max(height, 64), 7680)
    fit_mode = str(data.get("fit_mode") or defaults["fit_mode"]).strip().lower()
    if fit_mode not in IMAGE_RULE_FIT_MODES:
        fit_mode = str(defaults["fit_mode"])
    export_format = str(data.get("export_format") or defaults["export_format"]).strip().lower()
    if export_format not in IMAGE_RULE_EXPORT_FORMATS:
        export_format = str(defaults["export_format"])
    try:
        generation_count = int(data.get("generation_count", defaults["generation_count"]))
    except (TypeError, ValueError):
        generation_count = int(defaults["generation_count"])
    if generation_count < 0:
        generation_count = 0
    return {
        "width": width,
        "height": height,
        "fit_mode": fit_mode,
        "export_format": export_format,
        "generation_count": generation_count,
    }


def get_image_rule() -> dict[str, Any]:
    return normalize_image_rule(get_setting(KEY_IMAGE_RULE, None))


def set_image_rule(values: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = normalize_image_rule(values)
    set_setting_map({KEY_IMAGE_RULE: payload})
    return payload


def migrate_catalog_paths_blob() -> None:
    """把旧的 catalog_paths JSON 拆成 config 表里的独立 key。"""
    global _migrated_catalog_paths
    if _migrated_catalog_paths:
        return
    _migrated_catalog_paths = True
    blob = get_setting(KEY_CATALOG_PATHS, None)
    defaults = default_catalog_paths()
    if isinstance(blob, dict) and blob:
        existing = get_setting_map(list(defaults.keys()))
        to_write: dict[str, Any] = {}
        for key, value in blob.items():
            new_key = normalize_catalog_key(key)
            if new_key not in defaults or not isinstance(value, str) or not value.strip():
                continue
            current = existing.get(new_key)
            if not isinstance(current, str) or not current.strip():
                to_write[new_key] = value.strip()
        if to_write:
            set_setting_map(to_write)
        delete_setting(KEY_CATALOG_PATHS)


def migrate_legacy_catalog_config() -> None:
    """把旧 catalog_config.json 迁进数据库后删除该文件。"""
    global _migrated_legacy
    if _migrated_legacy:
        return
    _migrated_legacy = True
    if not CATALOG_CONFIG_FILE.exists():
        return
    try:
        data = json.loads(CATALOG_CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return

    defaults = default_catalog_paths()
    paths: dict[str, str] = {}
    for key, value in data.items():
        new_key = normalize_catalog_key(key)
        if new_key in defaults and isinstance(value, str) and value.strip():
            paths[new_key] = value.strip()
    legacy_bgm = data.get("背景音乐目录")
    if (
        isinstance(legacy_bgm, str)
        and legacy_bgm.strip()
        and (not paths.get(KEY_MUSIC_DIR) or paths.get(KEY_MUSIC_DIR) == defaults.get(KEY_MUSIC_DIR))
    ):
        paths[KEY_MUSIC_DIR] = legacy_bgm.strip()

    now = _now()
    with _connect() as connection:
        existing = {
            str(row["key"])
            for row in connection.execute("SELECT key FROM config")
        }

        def _put(key: str, value: Any) -> None:
            if key in existing:
                return
            connection.execute(
                "INSERT INTO config(key, label, value, updated_at) VALUES (?, ?, ?, ?)",
                (key, _config_label(key), _encode_value(value), now),
            )
            existing.add(key)

        if paths:
            for key, value in paths.items():
                _put(key, value)
        if "剪映模板顺序" in data:
            try:
                _put(KEY_DRAFT_TEMPLATE_INDEX, int(data["剪映模板顺序"]))
            except (TypeError, ValueError):
                pass
        saved_article = data.get("文章模板设置")
        if isinstance(saved_article, dict):
            _put(KEY_ARTICLE_TEMPLATE_SETTING, saved_article)
        connection.commit()

    try:
        CATALOG_CONFIG_FILE.unlink()
    except OSError:
        pass
