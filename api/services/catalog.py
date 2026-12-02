"""素材目录配置读写与目录扫描。"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from api.config import (
    CATEGORY_EXTENSIONS,
    CATEGORY_TO_DIR_KEY,
    CATALOG_DIR_LABELS,
    KEY_MUSIC_DIR,
    KEY_MUSIC_EXPORT_DIR,
    KEY_VIDEO_IMAGE_DIR,
    SOURCE_DIR,
    default_catalog_paths,
    ensure_material_dirs,
    normalize_catalog_key,
)
from api.services.app_setting import (
    delete_setting,
    get_setting_map,
    KEY_CATALOG_PATHS,
    migrate_catalog_paths_blob,
    set_setting_map,
)


def load_catalog_paths() -> dict[str, str]:
    """加载素材目录配置；未保存过则使用项目下默认文件夹。"""
    ensure_material_dirs()
    migrate_catalog_paths_blob()
    defaults = default_catalog_paths()
    stored = get_setting_map(list(defaults.keys()))
    merged = defaults.copy()
    for key, value in stored.items():
        if key in merged and isinstance(value, str) and value.strip():
            merged[key] = str(Path(value).expanduser())
    merged = _split_legacy_song_music_dir(merged)
    merged = _migrate_legacy_video_image_dir(merged)
    video_image_migrated = (
        stored.get(KEY_VIDEO_IMAGE_DIR)
        and merged.get(KEY_VIDEO_IMAGE_DIR) != stored.get(KEY_VIDEO_IMAGE_DIR)
    )
    if any(key not in stored for key in defaults) or video_image_migrated:
        set_setting_map(merged, labels=CATALOG_DIR_LABELS)
    return merged


def _resolved_path(value: str) -> Path | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve()
    except OSError:
        return None


def _migrate_legacy_video_image_dir(paths: dict[str, str]) -> dict[str, str]:
    """视频图片素材旧默认目录 source/视频图片 改为 source/video_draft_image。"""
    legacy = _resolved_path(paths.get(KEY_VIDEO_IMAGE_DIR, ""))
    old_default = _resolved_path(str(SOURCE_DIR / "视频图片"))
    if legacy is None or old_default is None:
        return paths
    if legacy == old_default:
        paths = dict(paths)
        paths[KEY_VIDEO_IMAGE_DIR] = str((SOURCE_DIR / "video_draft_image").resolve())
    return paths


def _split_legacy_song_music_dir(paths: dict[str, str]) -> dict[str, str]:
    """旧默认共用 source/音乐 时，把歌曲导出目录改到 source/歌曲。"""
    music_dir = _resolved_path(paths.get(KEY_MUSIC_DIR, ""))
    export_dir = _resolved_path(paths.get(KEY_MUSIC_EXPORT_DIR, ""))
    legacy_shared = _resolved_path(str(SOURCE_DIR / "音乐"))
    if music_dir is None or export_dir is None or legacy_shared is None:
        return paths
    if music_dir == export_dir == legacy_shared:
        paths = dict(paths)
        paths[KEY_MUSIC_EXPORT_DIR] = str((SOURCE_DIR / "歌曲").resolve())
    return paths


def save_catalog_paths(paths: dict[str, str]) -> None:
    """按 key => value 写入目录；未传入的 key 保留已有配置。"""
    ensure_material_dirs()
    defaults = default_catalog_paths()
    current = load_catalog_paths()
    incoming: dict[str, str] = {}
    for key, value in (paths or {}).items():
        incoming[normalize_catalog_key(key)] = value
    payload: dict[str, str] = {}
    for key, default_value in defaults.items():
        if key in incoming:
            value = incoming[key]
        else:
            value = current.get(key, default_value)
        if isinstance(value, str) and value.strip():
            payload[key] = str(Path(value.strip()).expanduser())
        else:
            payload[key] = default_value
    set_setting_map(payload, labels=CATALOG_DIR_LABELS)
    delete_setting(KEY_CATALOG_PATHS)


def path_for_category(category: str, paths: dict[str, str] | None = None) -> Path:
    """根据素材类型取对应配置目录。"""
    paths = paths or load_catalog_paths()
    key = CATEGORY_TO_DIR_KEY.get(category)
    if not key:
        raise KeyError(f"未知素材类型: {category}")
    return Path(paths.get(key, default_catalog_paths()[key])).expanduser()


def list_category_files(
    category: str,
    paths: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    """
    仅枚举目录内匹配文件，不探测时长（毫秒级，适合启动/切换时先出列表）。

    返回 [(名称, 完整路径), ...]。
    """
    folder = path_for_category(category, paths)
    exts = CATEGORY_EXTENSIONS.get(category, set())
    if not folder.exists() or not folder.is_dir():
        return []

    items: list[tuple[str, str]] = []
    try:
        files = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for fp in files:
        if not fp.is_file():
            continue
        if fp.suffix.lower() not in exts:
            continue
        items.append((fp.name, str(fp.resolve())))
    return items


def scan_category(
    category: str,
    paths: dict[str, str] | None = None,
) -> list[tuple[str, str, str]]:
    """扫描某类素材目录，返回 [(名称, 完整路径, 时长), ...]（同步，可能较慢）。"""
    from api.core.media_info import get_duration_text

    return [
        (name, full, get_duration_text(full, category=category))
        for name, full in list_category_files(category, paths)
    ]


def open_in_explorer(path: str | Path) -> None:
    """在系统文件管理器中打开目录。"""
    import os
    import subprocess
    import sys

    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    target = str(p.resolve())
    if sys.platform.startswith("win"):
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def iter_material_categories() -> Iterable[str]:
    return CATEGORY_TO_DIR_KEY.keys()
