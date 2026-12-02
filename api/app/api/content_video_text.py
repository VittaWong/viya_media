"""文案 CRUD API。"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException

from api.app.schemas import (
    ApiResponse,
    IdBody,
    ScriptCreateBody,
    ScriptEnabledBody,
    ScriptUpdateBody,
    api_error,
)
from api.config import tmp_dir_for
from api.services import content_db

router = APIRouter(prefix="/content_video_text", tags=["content_video_text"])

SCRIPT_IMPORT_DIR = tmp_dir_for("content_video_text")


def _read_script_file(path: Path) -> str:
    """读取 UTF-8 文案文件，并兼容带 BOM 的文本。"""
    return path.read_text(encoding="utf-8-sig").strip()


_FIELD_MARKERS = {
    "title": ("title", "标题"),
    "content": ("content", "文案"),
    "voiceover": ("voiceover", "配音"),
    "subtitle1": ("subtitle1", "小标题1"),
    "subtitle2": ("subtitle2", "小标题2"),
    "comment": ("comment", "评论", "评论引导"),
}


def _field_pattern(names: tuple[str, ...]) -> re.Pattern[str]:
    escaped = "|".join(re.escape(name) for name in names)
    return re.compile(rf"^(?:{escaped})\s*[:：]\s*(.*)$", re.IGNORECASE)


_FIELD_PATTERNS = {
    field: _field_pattern(names) for field, names in _FIELD_MARKERS.items()
}


def _parse_script_file(raw_text: str) -> tuple[str, str, str, str, str, str]:
    """拆分 title/content/voiceover/subtitle1/subtitle2/comment 文案文件，兼容半角/全角冒号和旧格式。"""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if text.endswith("\n---"):
        text = text[:-4].rstrip()

    fields: dict[str, list[str]] = {field: [] for field in _FIELD_PATTERNS}
    current: str | None = None
    matched_any = False
    for line in text.split("\n"):
        stripped = line.strip()
        matched_field = None
        remainder = ""
        for field, pattern in _FIELD_PATTERNS.items():
            match = pattern.match(stripped)
            if match:
                matched_field = field
                remainder = match.group(1)
                break
        if matched_field:
            matched_any = True
            current = matched_field
            if remainder:
                fields[matched_field].append(remainder)
            continue
        if current:
            fields[current].append(line)

    title = "\n".join(fields["title"]).strip()
    content = "\n".join(fields["content"]).strip()
    voiceover = "\n".join(fields["voiceover"]).strip()
    subtitle1 = "\n".join(fields["subtitle1"]).strip()
    subtitle2 = "\n".join(fields["subtitle2"]).strip()
    comment = "\n".join(fields["comment"]).strip()

    if matched_any:
        return title, content, voiceover or content, subtitle1, subtitle2, comment

    lines = [line for line in text.split("\n") if line.strip()]
    if lines:
        last_comment = _FIELD_PATTERNS["comment"].match(lines[-1].strip())
        if last_comment:
            comment = last_comment.group(1).strip()
            content = "\n".join(text.split("\n")[:-1]).strip()
            return title, content, content, "", "", comment
    return title, text, text, "", "", comment


def _script_title(content: str) -> str:
    """将正文空白压缩后取前 20 个字作为标题。"""
    return "".join(content.split())[:20]


def _script_id(ref: str) -> int:
    return content_db.content_video_text_id_from_ref(ref)


@router.get("/get_list")
def list_scripts() -> ApiResponse:
    items = [
        {
            "id": _script_id(ref),
            "name": title,
            "title": title,
            "content": content,
            "voiceover": voiceover,
            "comment": comment,
            "subtitle1": subtitle1,
            "subtitle2": subtitle2,
            "enabled": enabled,
        }
        for title, ref, content, voiceover, comment, subtitle1, subtitle2, enabled in content_db.list_content_video_text()
    ]
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/get")
def get_script(body: IdBody) -> ApiResponse:
    ref = content_db.coerce_content_video_text_ref(body.id)
    try:
        title, content, voiceover = content_db.get_content_video_text(ref)
        comment = content_db.get_content_video_text_comment(ref)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(
        data={
            "id": _script_id(ref),
            "title": title,
            "content": content,
            "voiceover": voiceover,
            "comment": comment,
        }
    )


@router.post("/import")
def import_scripts() -> ApiResponse:
    SCRIPT_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (path for path in SCRIPT_IMPORT_DIR.iterdir() if path.is_file() and path.suffix.lower() == ".txt"),
        key=lambda path: path.name.lower(),
    )
    if not paths:
        return api_error("tmp/content_video_text 目录中没有可导入的 TXT 文件")

    existing_contents = {content for _, _, content, _, _, _, _, _ in content_db.list_content_video_text()}
    scripts: list[tuple[str, str, str, str, str, str]] = []
    skipped: list[str] = []
    duplicates: list[str] = []
    for path in paths:
        try:
            raw_text = _read_script_file(path)
            title, content, voiceover, subtitle1, subtitle2, comment = _parse_script_file(raw_text)
        except (OSError, UnicodeError):
            skipped.append(path.name)
            continue
        if not content:
            skipped.append(path.name)
            continue
        if content in existing_contents:
            duplicates.append(path.name)
            continue
        existing_contents.add(content)
        scripts.append(
            (title or _script_title(content), content, voiceover, comment, subtitle1, subtitle2)
        )

    imported = content_db.add_content_video_texts(scripts)
    if not imported:
        if duplicates and not skipped:
            return ApiResponse(
                message=f"没有新增文案，{len(duplicates)} 个文件已经导入过",
                data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
            )
        return api_error(
            "没有可导入的有效文案",
            data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
        )

    message = f"已从 tmp/content_video_text 导入 {len(imported)} 条文案"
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
            "ids": [_script_id(ref) for ref in imported],
        },
    )


@router.post("/add")
def create_script(body: ScriptCreateBody) -> ApiResponse:
    if not body.title.strip():
        return api_error("标题不能为空")
    if not body.content.strip():
        return api_error("文案内容不能为空")
    ref = content_db.add_content_video_text(
        body.title,
        body.content,
        body.voiceover,
        body.comment,
        body.subtitle1,
        body.subtitle2,
    )
    return ApiResponse(message="已添加文案", data={"id": _script_id(ref)})


@router.post("/set_enabled")
def set_scripts_enabled(body: ScriptEnabledBody) -> ApiResponse:
    if not body.ids:
        return api_error("请选择要设置的文案")
    try:
        updated = content_db.set_content_video_text_enabled(body.ids, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    status = "启用" if body.enabled else "不启用"
    return ApiResponse(message=f"已将 {updated} 条文案设为{status}", data={"updated": updated})


@router.post("/edit")
def update_script(body: ScriptUpdateBody) -> ApiResponse:
    ref = content_db.coerce_content_video_text_ref(body.id)
    try:
        content_db.update_content_video_text(
            ref,
            body.title,
            body.content,
            body.voiceover,
            body.comment,
            body.subtitle1,
            body.subtitle2,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已更新文案", data={"id": _script_id(ref)})


@router.post("/del")
def delete_script(body: IdBody) -> ApiResponse:
    ref = content_db.coerce_content_video_text_ref(body.id)
    try:
        content_db.delete_content_video_text(ref)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已删除文案")
