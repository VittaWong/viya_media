"""AI 视频文案 CRUD API。

数据表为独立的 content_video_ai，与 content_video_text（短视频文案）结构不同、数据隔离。
content 存储段落 JSON 数组文本，每段形如：
    {"text": 文案, "image_prompt": 图片提示词, "video_prompt": 视频提示词}
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException

from api.app.api.content_video_text import _read_script_file
from api.app.schemas import (
    ApiResponse,
    IdBody,
    ScriptEnabledBody,
    VideoAiGenerateBody,
    VideoAiScriptCreateBody,
    VideoAiScriptUpdateBody,
    api_error,
)
from api.config import tmp_dir_for
from api.services import content_db
from api.services.app_setting import get_comfyui_draft_setting
from api.services.comfyui_service import generate_ai_video, generate_image

router = APIRouter(prefix="/content_video_ai", tags=["content_video_ai"])

SCRIPT_IMPORT_DIR = tmp_dir_for("content_video_ai")

SEGMENT_KEYS = ("text", "image_prompt", "video_prompt")

_FIELD_MARKERS = {
    "title": ("title", "标题"),
    "subtitle1": ("subtitle1", "小标题1"),
    "subtitle2": ("subtitle2", "小标题2"),
    "content": ("content", "内容"),
}

_FIELD_PATTERNS = {
    field: re.compile(
        r"^(?:" + "|".join(re.escape(name) for name in names) + r")\s*[:：]\s?(.*)$",
        re.IGNORECASE,
    )
    for field, names in _FIELD_MARKERS.items()
}


def _ai_script_id(ref: str) -> int:
    return content_db.content_video_ai_id_from_ref(ref)


def _escape_bare_newlines(s: str) -> str:
    """把 JSON 字符串字面量内部的真实换行转义为 \\n，使 TXT 中 text 可直接跨行书写。"""
    out: list[str] = []
    in_str = False
    escaped = False
    for ch in s:
        if not in_str:
            if ch == '"':
                in_str = True
            out.append(ch)
            continue
        if escaped:
            escaped = False
            out.append(ch)
            continue
        if ch == "\\":
            escaped = True
            out.append(ch)
            continue
        if ch == '"':
            in_str = False
            out.append(ch)
            continue
        if ch == "\n":
            out.append("\\n")
            continue
        out.append(ch)
    return "".join(out)


def normalize_segments(raw: str | list) -> list[dict[str, str]]:
    """把 JSON 数组文本（或数组）规范化为段落对象列表，非法结构抛出 ValueError。

    字符串内的真实换行（跨行书写的 text）会自动转义，与 \\n 写法等效。
    """
    if isinstance(raw, str):
        data = json.loads(_escape_bare_newlines(raw))
    else:
        data = raw
    if not isinstance(data, list):
        raise ValueError("内容必须是 JSON 数组")
    segments: list[dict[str, str]] = []
    for item in data:
        if isinstance(item, dict):
            obj = item
        elif isinstance(item, str):
            obj = {"text": item}
        else:
            continue
        segments.append({key: str(obj.get(key) or "").strip() for key in SEGMENT_KEYS})
    return segments


def dump_segments(segments: list[dict[str, str]]) -> str:
    return json.dumps(segments, ensure_ascii=False, indent=2)


def _parse_ai_file(raw_text: str) -> tuple[str, str, str, list[dict[str, str]]]:
    """解析 TXT：title/subtitle1/subtitle2/content（content 为 JSON 数组文本，可跨行）。

    无字段标记时，若整文件本身就是 JSON 数组，也按内容解析（标题取首段文案）。
    """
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

    if not matched_any:
        segments = normalize_segments(text)
        title = (segments[0]["text"] if segments else "")[:20]
        return title, "", "", segments

    title = "\n".join(fields["title"]).strip()
    subtitle1 = "\n".join(fields["subtitle1"]).strip()
    subtitle2 = "\n".join(fields["subtitle2"]).strip()
    content_raw = "\n".join(fields["content"]).strip()
    if not content_raw:
        raise ValueError("缺少 content 内容")
    # content 数组以独占一行的 "]" 截断，忽略其后混入的其他行（如 comment）
    content_lines = content_raw.split("\n")
    for idx in range(len(content_lines) - 1, -1, -1):
        if content_lines[idx].strip() == "]":
            content_raw = "\n".join(content_lines[: idx + 1])
            break
    segments = normalize_segments(content_raw)
    if not title:
        title = (segments[0]["text"] if segments else "")[:20]
    return title, subtitle1, subtitle2, segments


@router.get("/get_list")
def list_ai_scripts() -> ApiResponse:
    items = []
    for title, ref, content_raw, subtitle1, subtitle2, enabled, image_generated, video_generated in content_db.list_content_video_ai():
        try:
            segments = normalize_segments(content_raw)
        except (ValueError, json.JSONDecodeError):
            segments = []
        items.append(
            {
                "id": _ai_script_id(ref),
                "name": title,
                "title": title,
                "subtitle1": subtitle1,
                "subtitle2": subtitle2,
                "content": segments,
                "enabled": enabled,
                "image_generated": image_generated,
                "video_generated": video_generated,
            }
        )
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/import")
def import_ai_scripts() -> ApiResponse:
    SCRIPT_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (path for path in SCRIPT_IMPORT_DIR.iterdir() if path.is_file() and path.suffix.lower() == ".txt"),
        key=lambda path: path.name.lower(),
    )
    if not paths:
        return api_error("tmp/content_video_ai 目录中没有可导入的 TXT 文件")

    existing_contents = {
        content_raw for _, _, content_raw, _, _, _, _, _ in content_db.list_content_video_ai()
    }
    scripts: list[tuple[str, str, str, str]] = []
    skipped: list[str] = []
    duplicates: list[str] = []
    for path in paths:
        try:
            raw_text = _read_script_file(path)
            title, subtitle1, subtitle2, segments = _parse_ai_file(raw_text)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
            skipped.append(path.name)
            continue
        if not segments:
            skipped.append(path.name)
            continue
        content_json = dump_segments(segments)
        if content_json in existing_contents:
            duplicates.append(path.name)
            continue
        existing_contents.add(content_json)
        scripts.append((title or segments[0]["text"][:20], content_json, subtitle1, subtitle2))

    imported = content_db.add_content_video_ais(scripts)
    if not imported:
        if duplicates and not skipped:
            return ApiResponse(
                message=f"没有新增文案，{len(duplicates)} 个文件已经导入过",
                data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
            )
        return api_error(
            "没有可导入的有效文案（content 需为 JSON 数组文本）",
            data={"imported": 0, "skipped": skipped, "duplicates": duplicates, "ids": []},
        )

    message = f"已从 tmp/content_video_ai 导入 {len(imported)} 条文案"
    details: list[str] = []
    if duplicates:
        details.append(f"{len(duplicates)} 个文件已导入过")
    if skipped:
        details.append(f"{len(skipped)} 个文件为空、不是 JSON 数组或无法读取")
    if details:
        message += "，" + "，".join(details)
    return ApiResponse(
        message=message,
        data={
            "imported": len(imported),
            "skipped": skipped,
            "duplicates": duplicates,
            "ids": [_ai_script_id(ref) for ref in imported],
        },
    )


def _body_to_content(body: VideoAiScriptCreateBody) -> str:
    try:
        segments = normalize_segments(body.content)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"内容不是合法的段落 JSON 数组：{exc}") from exc
    if not segments:
        raise HTTPException(status_code=400, detail="内容至少包含一个段落")
    return dump_segments(segments)


@router.post("/add")
def create_ai_script(body: VideoAiScriptCreateBody) -> ApiResponse:
    if not body.title.strip():
        return api_error("标题不能为空")
    content_json = _body_to_content(body)
    ref = content_db.add_content_video_ai(body.title, content_json, body.subtitle1, body.subtitle2)
    return ApiResponse(message="已添加文案", data={"id": _ai_script_id(ref)})


@router.post("/set_enabled")
def set_ai_scripts_enabled(body: ScriptEnabledBody) -> ApiResponse:
    if not body.ids:
        return api_error("请选择要设置的文案")
    try:
        updated = content_db.set_content_video_ai_enabled(body.ids, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    status = "启用" if body.enabled else "不启用"
    return ApiResponse(message=f"已将 {updated} 条文案设为{status}", data={"updated": updated})


@router.post("/set_generated")
def set_ai_scripts_generated(body: ScriptEnabledBody) -> ApiResponse:
    if not body.ids:
        return api_error("请选择要设置的文案")
    try:
        updated = content_db.set_content_video_ai_generated(body.ids, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    status = "已生成" if body.enabled else "未生成"
    return ApiResponse(message=f"已将 {updated} 条文案标记为{status}", data={"updated": updated})


@router.post("/set_video_generated")
def set_ai_scripts_video_generated(body: ScriptEnabledBody) -> ApiResponse:
    if not body.ids:
        return api_error("请选择要设置的文案")
    try:
        updated = content_db.set_content_video_ai_video_generated(body.ids, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    status = "已生成" if body.enabled else "未生成"
    return ApiResponse(message=f"已将 {updated} 条文案标记为{status}视频", data={"updated": updated})


@router.post("/generate_image")
def generate_ai_images(body: dict) -> ApiResponse:
    """批量调用 ComfyUI 为所选 AI 文案的各段生成图片。

    与「草稿图片提示词」的开始做图一致：读取 ComfyUI 草稿设置（前端可覆盖
    width/height/batch_size/comfyui_path），对每条文案的每个段落 image_prompt
    提交一次文生图任务；输出目录固定为 tmp/content_video_ai_output，按文案
    ID 建子目录。提交成功的文案自动标记 image_generated=1。
    """
    ids: list[int] = []
    for raw in body.get("ids", []) if isinstance(body.get("ids"), list) else []:
        try:
            ids.append(_ai_script_id(content_db.coerce_content_video_ai_ref(raw)))
        except (ValueError, TypeError):
            continue
    if not ids:
        return api_error("请选择要生成图片的文案")

    all_items = content_db.list_content_video_ai()
    existing = {str(_ai_script_id(ref)): (title, content_raw) for title, ref, content_raw, *_ in all_items}
    selected = [(sid, *existing[str(sid)]) for sid in dict.fromkeys(ids) if str(sid) in existing]
    if not selected:
        return api_error("所选文案不存在或已被删除")

    saved = get_comfyui_draft_setting()
    merged = {
        **saved,
        **{key: value for key, value in body.items() if key != "ids" and value not in (None, "")},
    }
    try:
        width = int(merged["width"])
        height = int(merged["height"])
        batch_size = int(merged.get("batch_size", 1))
    except (TypeError, ValueError, KeyError):
        return api_error("图片宽度、高度和批量数量必须是整数")
    if width <= 0 or height <= 0 or batch_size <= 0:
        return api_error("图片宽度、高度和批量数量必须大于 0")

    comfyui_path = str(merged.get("comfyui_path") or "").strip()
    if not comfyui_path:
        return api_error("请先在设置中配置 ComfyUI 目录")

    cid = str(merged.get("cid") or datetime.now().strftime("%Y%m%d%H%M%S"))
    # 输出目录固定为项目 tmp/content_video_ai_output/{id}/image（id 为文案 ID），忽略设置中的 output_path
    output_root = tmp_dir_for("content_video_ai_output")

    results = []
    succeeded_ids: list[str] = []
    for script_index, (script_id, _title, content_raw) in enumerate(selected):
        try:
            segments = normalize_segments(content_raw)
        except (ValueError, json.JSONDecodeError):
            segments = []
        prompts = [str(seg.get("image_prompt") or "").strip() for seg in segments]
        prompts = [prompt for prompt in prompts if prompt]
        script_cid = cid if len(selected) == 1 else f"{cid}_{script_index + 1:03d}"
        output_path_str = (output_root / str(script_id) / "image").as_posix()
        if not prompts:
            results.append(
                {
                    "id": script_id,
                    "ok": False,
                    "count": 0,
                    "cid": script_cid,
                    "output_path": output_path_str,
                    "error": "没有可用的图片提示词",
                }
            )
            continue

        segment_results = []
        for prompt in prompts:
            try:
                response = generate_image(
                    prompt,
                    script_cid,
                    output_path_str,
                    "",
                    width,
                    height,
                    batch_size=batch_size,
                    filename_delimiter="",
                    filename_number_padding=1,
                    print_workflow=True,
                )
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                segment_results.append({"ok": False, "prompt_id": None, "error": str(exc)})
            else:
                segment_results.append(
                    {
                        "ok": response is not None,
                        "prompt_id": response.get("prompt_id") if response else None,
                        "error": "" if response else "ComfyUI 请求失败，请确认本地服务已启动",
                    }
                )

        ok_count = sum(1 for seg in segment_results if seg["ok"])
        failed_segments = [seg for seg in segment_results if not seg["ok"]]
        if ok_count == len(segment_results):
            succeeded_ids.append(content_db.content_video_ai_ref(int(script_id)))
        results.append(
            {
                "id": script_id,
                "ok": ok_count == len(segment_results),
                "count": ok_count,
                "total": len(segment_results),
                "cid": script_cid,
                "output_path": output_path_str,
                "error": failed_segments[0]["error"] if failed_segments else "",
            }
        )

    if succeeded_ids:
        content_db.set_content_video_ai_generated(succeeded_ids, True)

    success_count = sum(1 for result in results if result["ok"])
    failed_count = len(results) - success_count
    message = f"已提交 {success_count} 条文案的 ComfyUI 生图任务"
    if failed_count:
        message += f"，{failed_count} 条提交失败"
        # 失败时返回非 200 code，由前端 axios 拦截器弹出红色错误提示
        return api_error(message, data=results)
    return ApiResponse(message=message, data=results)


@router.post("/generate_video")
def generate_ai_videos(body: dict) -> ApiResponse:
    """批量调用 ComfyUI 为所选 AI 文案的各段生成视频。

    使用 wan2.2 图生视频工作流：对每条文案逐段取
    tmp/content_video_ai_output/{id}/image/x.jpg（x 为段落序号）作为入参图片，
    以该段 video_prompt 作为视频提示词，输出到
    tmp/content_video_ai_output/{id}/video/x.mp4。全部段落提交成功后
    自动标记 video_generated=1。
    """
    ids: list[int] = []
    for raw in body.get("ids", []) if isinstance(body.get("ids"), list) else []:
        try:
            ids.append(_ai_script_id(content_db.coerce_content_video_ai_ref(raw)))
        except (ValueError, TypeError):
            continue
    if not ids:
        return api_error("请选择要生成视频的文案")

    all_items = content_db.list_content_video_ai()
    existing = {str(_ai_script_id(ref)): (title, content_raw) for title, ref, content_raw, *_ in all_items}
    selected = [(sid, *existing[str(sid)]) for sid in dict.fromkeys(ids) if str(sid) in existing]
    if not selected:
        return api_error("所选文案不存在或已被删除")

    saved = get_comfyui_draft_setting()
    comfyui_path = str(body.get("comfyui_path") or saved.get("comfyui_path") or "").strip()
    if not comfyui_path:
        return api_error("请先在设置中配置 ComfyUI 目录")

    output_root = tmp_dir_for("content_video_ai_output")
    results = []
    succeeded_ids: list[str] = []
    for script_id, _title, content_raw in selected:
        try:
            segments = normalize_segments(content_raw)
        except (ValueError, json.JSONDecodeError):
            segments = []
        output_path_str = (output_root / str(script_id) / "video").as_posix()
        if not segments:
            results.append(
                {
                    "id": script_id,
                    "ok": False,
                    "count": 0,
                    "output_path": output_path_str,
                    "error": "文案没有可用段落",
                }
            )
            continue

        # 提交前先校验所有段落图片都存在，缺图则整条文案跳过，不提交任何任务
        image_dir = output_root / str(script_id) / "image"
        missing = [
            str(image_dir / f"{index}.jpg")
            for index in range(1, len(segments) + 1)
            if not (image_dir / f"{index}.jpg").is_file()
        ]
        if missing:
            results.append(
                {
                    "id": script_id,
                    "ok": False,
                    "count": 0,
                    "total": len(segments),
                    "output_path": output_path_str,
                    "error": "段落图片不存在：" + "，".join(missing),
                }
            )
            continue

        segment_results = []
        for index, segment in enumerate(segments, start=1):
            image_path = image_dir / f"{index}.jpg"
            try:
                response = generate_ai_video(
                    image_path,
                    str(segment.get("video_prompt") or "").strip(),
                    comfyui_path,
                    Path(output_path_str) / f"{index}.mp4",
                )
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                segment_results.append({"ok": False, "error": str(exc)})
            else:
                segment_results.append(
                    {
                        "ok": response is not None,
                        "prompt_id": response.get("prompt_id") if response else None,
                        "error": "" if response else "ComfyUI 请求失败，请确认本地服务已启动",
                    }
                )

        ok_count = sum(1 for seg in segment_results if seg["ok"])
        failed_segments = [seg for seg in segment_results if not seg["ok"]]
        if ok_count == len(segment_results):
            succeeded_ids.append(content_db.content_video_ai_ref(int(script_id)))
        results.append(
            {
                "id": script_id,
                "ok": ok_count == len(segment_results),
                "count": ok_count,
                "total": len(segment_results),
                "output_path": output_path_str,
                "error": failed_segments[0]["error"] if failed_segments else "",
            }
        )

    if succeeded_ids:
        content_db.set_content_video_ai_video_generated(succeeded_ids, True)

    success_count = sum(1 for result in results if result["ok"])
    failed_count = len(results) - success_count
    message = f"已提交 {success_count} 条文案的 ComfyUI 图生视频任务"
    if failed_count:
        message += f"，{failed_count} 条提交失败"
        return api_error(message, data=results)
    return ApiResponse(message=message, data=results)


@router.post("/edit")
def update_ai_script(body: VideoAiScriptUpdateBody) -> ApiResponse:
    ref = content_db.coerce_content_video_ai_ref(body.id)
    content_json = _body_to_content(body)
    try:
        content_db.update_content_video_ai(
            ref, body.title, content_json, body.subtitle1, body.subtitle2
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已更新文案", data={"id": _ai_script_id(ref)})


@router.post("/del")
def delete_ai_script(body: IdBody) -> ApiResponse:
    ref = content_db.coerce_content_video_ai_ref(body.id)
    try:
        content_db.delete_content_video_ai(ref)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已删除文案")
