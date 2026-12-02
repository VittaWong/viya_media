"""素材列表 API。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter

from api.app.schemas import ApiResponse, MusicTextCreateBody, MusicTextUpdateBody, MaterialIdsBody, api_error
from api.config import CATEGORY_EXTENSIONS, tmp_dir_for
from api.core.media_info import get_duration_text
from api.services.catalog import list_category_files, load_catalog_paths, path_for_category
from api.services import material_cache, content_db

MUSIC_TEXT_IMPORT_DIR = tmp_dir_for("content_music_text")

router = APIRouter(prefix="/content_image", tags=["content_image"])
music_router = APIRouter(prefix="/content_music", tags=["content_music"])
video_image_router = APIRouter(prefix="/content_video_image", tags=["content_video_image"])
video_router = APIRouter(prefix="/content_video", tags=["content_video"])
music_text_router = APIRouter(prefix="/content_music_text", tags=["content_music_text"])

FILE_CATEGORIES = ("视频素材", "音乐素材", "歌曲素材", "图片素材", "视频图片素材")
DURATION_CATEGORIES = ("视频素材", "音乐素材", "歌曲素材")
CATEGORY_TABLES = {
    "图片素材": "content_image",
    "音乐素材": "content_music",
    "歌曲素材": "content_music",
    "视频素材": "content_video",
}


def _list_data(items: list[dict]) -> dict:
    return {
        "list": items,
        "counts": len(items),
    }


def _with_media_ids(category: str, items: list[dict], folder: str) -> list[dict]:
    files = [
        (
            str(item.get("name") or Path(str(item.get("path") or "")).name),
            str(item.get("path") or ""),
        )
        for item in items
        if str(item.get("path") or "").strip()
    ]
    ids = content_db.sync_content_files(CATEGORY_TABLES[category], files, folder)
    for item in items:
        media_id = ids.get(str(item.get("path") or ""))
        if media_id is not None:
            item["id"] = media_id
    return items


def _public_file_items(items: list[dict]) -> list[dict]:
    public: list[dict] = []
    for item in items:
        media_id = item.get("id")
        if media_id is None:
            continue
        try:
            public.append(
                {
                    "id": int(media_id),
                    "name": str(item.get("name") or ""),
                }
            )
        except (TypeError, ValueError):
            continue
    return public


def _list_file_materials(cat: str) -> ApiResponse:
    paths = load_catalog_paths()
    folder = str(path_for_category(cat, paths))
    use_duration = cat in DURATION_CATEGORIES
    items = material_cache.get_snapshot(cat, folder, use_duration)
    if items is not None and any(
        not Path(str(item.get("path") or "")).is_file() for item in items
    ):
        items = None
    if items is None:
        items = []
        for name, full in list_category_files(cat, paths):
            duration = ""
            if use_duration:
                try:
                    duration = material_cache.get_or_probe_duration(
                        full,
                        lambda media_path, material_category=cat: get_duration_text(
                            media_path, category=material_category
                        ),
                    )
                except Exception:  # noqa: BLE001
                    duration = ""
            items.append(
                {
                    "name": name,
                    "path": full,
                    "duration": duration,
                }
            )
        material_cache.save_snapshot(cat, folder, use_duration, items)
    return ApiResponse(data=_list_data(_public_file_items(_with_media_ids(cat, items, folder))))


@video_router.get("/get_list")
def list_videos() -> ApiResponse:
    return _list_file_materials("视频素材")


@music_router.get("/get_list")
def list_music() -> ApiResponse:
    return _list_file_materials("音乐素材")


@music_router.get("/get_list_audio")
def list_music_audio() -> ApiResponse:
    return _list_file_materials("歌曲素材")


def _is_within_folder(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except (OSError, ValueError):
        return False
    return True


def _delete_registered_media(
    table: str,
    raw_ids: list[str],
    allowed_roots: list[Path],
) -> tuple[list[int], list[str], list[str]]:
    """按登记 id 删除素材文件，返回 (已删id, 不存在, 被拒)。"""
    id_paths = content_db.get_content_file_path_map(table, raw_ids)
    deleted: list[int] = []
    missing: list[str] = []
    rejected: list[str] = []
    prune_ids: list[int] = []
    for raw in raw_ids:
        if not raw.isdigit():
            rejected.append(raw)
            continue
        item_id = int(raw)
        path_text = id_paths.get(item_id)
        if not path_text:
            missing.append(raw)
            continue
        target = Path(path_text)
        if not any(_is_within_folder(target, root) for root in allowed_roots):
            rejected.append(raw)
            continue
        resolved = target.resolve()
        if not resolved.is_file():
            missing.append(raw)
            prune_ids.append(item_id)
            continue
        try:
            resolved.unlink()
        except OSError:
            rejected.append(raw)
            continue
        deleted.append(item_id)
        prune_ids.append(item_id)
    if prune_ids:
        content_db.delete_content_files(table, prune_ids)
    return deleted, missing, rejected


def _delete_paths_within_roots(
    raw_paths: list[str],
    allowed_roots: list[Path],
) -> tuple[list[str], list[str], list[str]]:
    """直接按路径删除未入库的素材文件，返回 (已删路径, 不存在, 被拒)。"""
    deleted: list[str] = []
    missing: list[str] = []
    rejected: list[str] = []
    for raw in raw_paths:
        target = Path(raw)
        if not any(_is_within_folder(target, root) for root in allowed_roots):
            rejected.append(raw)
            continue
        resolved = target.resolve()
        if not resolved.is_file():
            missing.append(raw)
            continue
        try:
            resolved.unlink()
        except OSError:
            rejected.append(raw)
            continue
        deleted.append(raw)
    return deleted, missing, rejected


def _media_delete_result(
    noun: str,
    deleted: list,
    missing: list[str],
    rejected: list[str],
) -> ApiResponse:
    if not deleted:
        return api_error(
            f"没有删除任何{noun}",
            data={"deleted": 0, "missing": missing, "rejected": rejected, "ids": []},
        )
    message = f"已删除 {len(deleted)} 个{noun}"
    if missing:
        message += f"，{len(missing)} 个不存在"
    if rejected:
        message += f"，{len(rejected)} 个无法删除"
    return ApiResponse(
        message=message,
        data={
            "deleted": len(deleted),
            "missing": missing,
            "rejected": rejected,
            "ids": deleted,
        },
    )


@music_router.post("/del")
def delete_music_files(body: MaterialIdsBody) -> ApiResponse:
    """删除音乐/歌曲素材：删除磁盘文件并清理登记记录。"""
    ids = [str(item).strip() for item in body.ids if str(item).strip()]
    if not ids:
        return api_error("请选择要删除的音乐")
    paths = load_catalog_paths()
    deleted, missing, rejected = _delete_registered_media(
        "content_music",
        ids,
        [
            Path(path_for_category("音乐素材", paths)),
            Path(path_for_category("歌曲素材", paths)),
        ],
    )
    return _media_delete_result("音乐文件", deleted, missing, rejected)


@video_router.post("/del")
def delete_video_files(body: MaterialIdsBody) -> ApiResponse:
    """删除视频素材：删除磁盘文件并清理登记记录。"""
    ids = [str(item).strip() for item in body.ids if str(item).strip()]
    if not ids:
        return api_error("请选择要删除的视频")
    paths = load_catalog_paths()
    deleted, missing, rejected = _delete_registered_media(
        "content_video",
        ids,
        [Path(path_for_category("视频素材", paths))],
    )
    return _media_delete_result("视频文件", deleted, missing, rejected)


@router.post("/del")
def delete_image_files(body: MaterialIdsBody) -> ApiResponse:
    """删除图片素材：删除磁盘文件并清理登记记录。"""
    ids = [str(item).strip() for item in body.ids if str(item).strip()]
    if not ids:
        return api_error("请选择要删除的图片")
    paths = load_catalog_paths()
    deleted, missing, rejected = _delete_registered_media(
        "content_image",
        ids,
        [Path(path_for_category("图片素材", paths))],
    )
    return _media_delete_result("图片文件", deleted, missing, rejected)


@video_image_router.post("/del")
def delete_draft_image_files(body: MaterialIdsBody) -> ApiResponse:
    """删除剪映草稿图片：该分类不入库，直接按路径删除素材目录内的文件。"""
    file_paths = [str(item).strip() for item in body.ids if str(item).strip()]
    if not file_paths:
        return api_error("请选择要删除的图片")
    paths = load_catalog_paths()
    deleted, missing, rejected = _delete_paths_within_roots(
        file_paths,
        [Path(path_for_category("视频图片素材", paths))],
    )
    return _media_delete_result("图片文件", deleted, missing, rejected)


@router.get("/get_list")
def list_images() -> ApiResponse:
    return _list_file_materials("图片素材")


@video_image_router.get("/get_list")
def list_draft_images() -> ApiResponse:
    """剪映草稿图片：直接扫描素材目录返回文件，不登记数据库表。"""
    paths = load_catalog_paths()
    items = [
        {"name": name, "path": full}
        for name, full in list_category_files("视频图片素材", paths)
    ]
    return ApiResponse(data=_list_data(items))


def _music_text_id(ref: str) -> int:
    return content_db.content_music_text_id_from_ref(ref)


@music_text_router.get("/get_list")
def list_music_texts() -> ApiResponse:
    items = [
        {
            "id": _music_text_id(ref),
            "name": name,
            "content": content,
        }
        for name, ref, content in content_db.list_content_music_text()
    ]
    return ApiResponse(data=_list_data(items))


def _read_music_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").strip()


def _music_text_name(name: str) -> str:
    text = Path(str(name or "").strip()).name
    if not text:
        return ""
    suffix = Path(text).suffix.lower()
    if suffix in {".txt", ".md", ".lrc", ".srt", ".json"}:
        text = Path(text).stem
    text = text.strip().rstrip(".")
    invalid = set('\\/:*?"<>|\r\n\t')
    if not text or text in {".", ".."} or any(ch in invalid for ch in text):
        return ""
    return text[:180]


def load_music_text_files(ids: list[str]) -> tuple[list[dict[str, str]], list[str], list[str]]:
    """按数据库引用读取歌词，返回 (items, missing, rejected)。"""
    items: list[dict[str, str]] = []
    missing: list[str] = []
    rejected: list[str] = []
    for raw in ids:
        text = str(raw).strip()
        if not text:
            continue
        try:
            ref = content_db.coerce_content_music_text_ref(text)
            name, content = content_db.get_content_music_text(ref)
        except (KeyError, ValueError, TypeError):
            missing.append(text)
            continue
        items.append(
            {
                "id": _music_text_id(ref),
                "name": name,
                "stem": name,
                "content": content,
            }
        )
    return items, missing, rejected


@music_text_router.post("/import")
def import_music_texts() -> ApiResponse:
    """把 tmp/content_music_text 中的文件写入歌词数据库。"""
    MUSIC_TEXT_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    extensions = CATEGORY_EXTENSIONS.get("歌词素材", {".txt", ".md", ".lrc", ".srt", ".json"})
    sources = sorted(
        (
            path
            for path in MUSIC_TEXT_IMPORT_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in extensions
        ),
        key=lambda path: path.name.lower(),
    )
    if not sources:
        return api_error("tmp/content_music_text 目录中没有可导入的歌词文件")

    existing_contents = {content for _, _, content in content_db.list_content_music_text() if content}
    items: list[tuple[str, str]] = []
    skipped: list[str] = []
    duplicates: list[str] = []
    for source in sources:
        try:
            content = _read_music_text(source)
        except (OSError, UnicodeError):
            skipped.append(source.name)
            continue
        if not content:
            skipped.append(source.name)
            continue
        if content in existing_contents:
            duplicates.append(source.name)
            continue
        name = _music_text_name(source.stem) or "未命名歌词"
        existing_contents.add(content)
        items.append((name, content.replace("\r\n", "\n").replace("\r", "\n")))

    imported = content_db.add_content_music_texts(items)
    if not imported:
        if duplicates and not skipped:
            return ApiResponse(
                message=f"没有新增歌词，{len(duplicates)} 个文件已经导入过",
                data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
            )
        return api_error(
            "没有可导入的有效歌词",
            data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
        )

    message = f"已从 tmp/content_music_text 导入 {len(imported)} 首歌词"
    details: list[str] = []
    if duplicates:
        details.append(f"{len(duplicates)} 个文件已导入过")
    if skipped:
        details.append(f"{len(skipped)} 个文件为空或无法读取")
    if details:
        message += "，" + "，".join(details)
    return ApiResponse(
        message=message,
        data={
            "imported": len(imported),
            "skipped": skipped,
            "duplicates": duplicates,
            "ids": [_music_text_id(ref) for ref in imported],
        },
    )


@music_text_router.post("/get_content")
def read_music_texts_content(body: MaterialIdsBody) -> ApiResponse:
    """读取选中歌词的正文。"""
    ids = [str(item).strip() for item in body.ids if str(item).strip()]
    if not ids:
        return api_error("请选择歌词")

    items, missing, rejected = load_music_text_files(ids)
    if not items:
        return api_error(
            "没有可读的歌词",
            data={"list": [], "missing": missing, "rejected": rejected},
        )
    return ApiResponse(
        data={
            "list": items,
            "missing": missing,
            "rejected": rejected,
        }
    )


@music_text_router.post("/add")
def create_music_text(body: MusicTextCreateBody) -> ApiResponse:
    """新增一条歌词到数据库。"""
    name = _music_text_name(body.name)
    if not name:
        return api_error("名称不能为空，也不能包含 \\ / : * ? \" < > |")
    text = str(body.content or "").replace("\r\n", "\n").replace("\r", "\n")
    ref = content_db.add_content_music_text(name, text)
    return ApiResponse(
        message="歌词已新增",
        data={"id": _music_text_id(ref), "name": name, "content": text},
    )


@music_text_router.post("/edit")
def update_music_text(body: MusicTextUpdateBody) -> ApiResponse:
    """更新歌词名称和内容。"""
    name = _music_text_name(body.name)
    if not name:
        return api_error("名称不能为空，也不能包含 \\ / : * ? \" < > |")
    try:
        ref = content_db.coerce_content_music_text_ref(body.id)
        content_db.get_content_music_text(ref)
    except (KeyError, ValueError, TypeError):
        return api_error("歌词不存在")
    text = str(body.content or "").replace("\r\n", "\n").replace("\r", "\n")
    content_db.update_content_music_text(ref, name, text)
    return ApiResponse(
        message="歌词已保存",
        data={"id": _music_text_id(ref), "name": name, "content": text},
    )


@music_text_router.post("/del")
def delete_music_texts(body: MaterialIdsBody) -> ApiResponse:
    """删除数据库中的选中歌词。"""
    ids = [str(item).strip() for item in body.ids if str(item).strip()]
    if not ids:
        return api_error("请选择要删除的歌词")

    deleted: list[int] = []
    missing: list[str] = []
    rejected: list[str] = []
    for raw in ids:
        try:
            ref = content_db.coerce_content_music_text_ref(raw)
            content_db.delete_content_music_text(ref)
        except (KeyError, ValueError, TypeError):
            missing.append(raw)
            continue
        deleted.append(_music_text_id(ref))

    if not deleted:
        return api_error(
            "没有删除任何歌词",
            data={"deleted": 0, "missing": missing, "rejected": rejected, "ids": []},
        )

    message = f"已删除 {len(deleted)} 首歌词"
    if missing:
        message += f"，{len(missing)} 条不存在"
    return ApiResponse(
        message=message,
        data={
            "deleted": len(deleted),
            "missing": missing,
            "rejected": rejected,
            "ids": deleted,
        },
    )


def material_counts() -> ApiResponse:
    return ApiResponse(data=_counts(load_catalog_paths()))


def _counts(paths: dict[str, str]) -> dict[str, int]:
    counts = {
        "文案素材": len(content_db.list_content_video_text()),
        "文章素材": len(content_db.list_content_article()),
        "歌词素材": len(content_db.list_content_music_text()),
    }
    for category in FILE_CATEGORIES:
        folder = path_for_category(category, paths)
        cached_count = material_cache.get_snapshot_count(category, folder)
        counts[category] = (
            cached_count
            if cached_count is not None
            else len(list_category_files(category, paths))
        )
    return counts
