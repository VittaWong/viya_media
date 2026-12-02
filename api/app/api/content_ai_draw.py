"""批量作图 AI 绘图素材 API。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter

from api.app.schemas import ApiResponse, api_error
from api.config import tmp_dir_for
from api.services import content_db
from api.services.app_setting import get_baidu_pan_cookie, get_baidu_pan_pwd, get_comfyui_setting
from api.services.comfyui_service import FILENAME_PREFIX, generate_refer_image
from api.web_auto.baidu_share import share_selected
from api.web_auto.browser import run_on_browser_thread
from api.web_auto.xhs_publish import publish_selected_items

router = APIRouter(prefix="/content_ai_draw", tags=["content_ai_draw"])
IMPORT_DIR = tmp_dir_for("content_ai_draw")

_FIELD_NAMES = (
    "title",
    "product_name",
    "keyword",
    "tag",
    "content",
    "prompt",
    "source_path",
)
_FIELD_ALIASES = {
    "title": "title",
    "标题": "title",
    "product_name": "product_name",
    "商品名": "product_name",
    "素材名": "product_name",
    "keyword": "keyword",
    "关键词": "keyword",
    "tag": "tag",
    "标签": "tag",
    "content": "content",
    "正文": "content",
    "笔记": "content",
    "prompt": "prompt",
    "图片提示词": "prompt",
    "source_path": "source_path",
    "源文件路径": "source_path",
    "源文件": "source_path",
}
_FIELD_LINE = re.compile(
    r"^(title|product_name|keyword|tag|content|prompt|source_path|标题|商品名|素材名|关键词|标签|正文|笔记|图片提示词|源文件路径|源文件)\s*[:：]\s*(.*)$",
    re.IGNORECASE,
)


def _natural_name_key(path: Path) -> list[object]:
    """文件名按数字段自然排序，避免 100 排在 71 之前。"""
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(part) if part.isdigit() else part for part in parts]


def _parse_record(raw: str) -> dict[str, str]:
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    fields = {name: "" for name in _FIELD_NAMES}
    if not text:
        return fields
    current = None
    collected: list[str] = []
    for line in text.split("\n"):
        match = _FIELD_LINE.match(line.strip())
        if match:
            if current:
                fields[current] = "\n".join(collected).strip()
            current = _FIELD_ALIASES[match.group(1).lower()]
            remainder = match.group(2)
            collected = [remainder] if remainder else []
            continue
        if current:
            collected.append(line)
    if current:
        fields[current] = "\n".join(collected).strip()
    if not fields["prompt"] and not any(fields[name] for name in _FIELD_NAMES if name != "prompt"):
        fields["prompt"] = text
    return fields


def _id_list(values: object) -> list[str]:
    ids: list[str] = []
    for value in values if isinstance(values, list) else []:
        item_id = content_db.normalize_content_ai_draw_id(value)
        if item_id:
            ids.append(item_id)
    return ids


def _bool_query_filter(value: Optional[str]) -> Optional[bool]:
    if value in (None, "", "all"):
        return None
    return value in ("1", "true", "True")


@router.get("/get_list")
def list_items(
    generated: Optional[str] = None,
    xiaohongshu: Optional[str] = None,
    product: Optional[str] = None,
) -> ApiResponse:
    items = content_db.list_content_ai_draw(
        generated=_bool_query_filter(generated),
        xiaohongshu=_bool_query_filter(xiaohongshu),
        product=_bool_query_filter(product),
    )
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/import")
def import_items() -> ApiResponse:
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (
            path
            for path in IMPORT_DIR.iterdir()
            if path.is_file() and path.suffix.lower() == ".txt"
        ),
        key=_natural_name_key,
    )
    if not paths:
        return api_error("tmp/content_ai_draw 目录中没有可导入的 TXT 文件")

    records: list[dict] = []
    skipped: list[str] = []
    for path in paths:
        try:
            record = _parse_record(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            skipped.append(path.name)
            continue
        if not record["prompt"]:
            skipped.append(path.name)
            continue
        records.append(record)

    imported = content_db.add_content_ai_draw_list(records)
    items = content_db.list_content_ai_draw()
    if not imported:
        message = "没有新增 AI 绘图素材"
        if skipped:
            message += f"，{len(skipped)} 个文件为空或无法读取"
        return ApiResponse(message=message, data={"list": items, "imported": 0, "skipped": skipped})
    message = f"已从 tmp/content_ai_draw 导入 {len(imported)} 条"
    if skipped:
        message += f"，{len(skipped)} 个文件已跳过"
    return ApiResponse(message=message, data={"list": items, "imported": len(imported), "skipped": skipped})


@router.post("/add")
def add_item(body: dict) -> ApiResponse:
    try:
        content_db.add_content_ai_draw(body)
    except ValueError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已添加图片提示词", data={"list": content_db.list_content_ai_draw()})


@router.post("/edit")
def edit_item(body: dict) -> ApiResponse:
    try:
        content_db.update_content_ai_draw(body)
    except ValueError as exc:
        return api_error(str(exc))
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新图片提示词", data={"list": content_db.list_content_ai_draw()})


@router.post("/del")
def delete_items(body: dict) -> ApiResponse:
    ids = _id_list(body.get("ids", []))
    if not ids:
        return api_error("请选择要删除的图片提示词")
    deleted_count = content_db.delete_content_ai_draw(ids)
    return ApiResponse(message=f"已删除 {deleted_count} 条图片提示词")


@router.post("/set_generated")
def set_generated(body: dict) -> ApiResponse:
    ids = _id_list(body.get("ids", []))
    generated = bool(body.get("generated", False))
    content_db.set_content_ai_draw_generated(ids, generated)
    return ApiResponse(message="状态已更新")


@router.post("/set_flag")
def set_flag(body: dict) -> ApiResponse:
    ids = _id_list(body.get("ids", []))
    if not ids:
        return api_error("请选择要更新的图片提示词")
    field = str(body.get("field") or "").strip()
    value = bool(body.get("value", False))
    try:
        content_db.set_content_ai_draw_flag(ids, field, value)
    except ValueError as exc:
        return api_error(str(exc))
    return ApiResponse(message="状态已更新")


@router.post("/generate")
def generate_images(body: dict) -> ApiResponse:
    ids = set(_id_list(body.get("ids", [])))
    if not ids:
        return api_error("请选择要生成图片的提示词")

    items = content_db.list_content_ai_draw()
    selected = [item for item in items if str(item.get("id")) in ids]
    selected.sort(key=lambda item: int(str(item.get("id") or "0")))
    if not selected:
        return api_error("未找到选中的图片提示词")

    saved = get_comfyui_setting()
    merged = {**saved, **{key: value for key, value in body.items() if value not in (None, "")}}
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
    output_path_template = str(merged.get("output_path") or "").strip()
    if not output_path_template:
        return api_error("请先在设置中配置 ComfyUI 输出目录")
    create_folder = bool(merged.get("create_folder", True))

    results = []
    for loop_index, item in enumerate(selected):
        image_prompt = str(item.get("prompt", "")).strip()
        reference_image = str(item.get("source_path") or "").strip()
        item_cid = cid if len(selected) == 1 else f"{cid}_{loop_index + 1:03d}"
        output_path = output_path_template.replace("{cid}", item_cid)
        if create_folder:
            output_path = str(Path(output_path) / str(item["id"]))
        filename_prefix = f"{FILENAME_PREFIX}{item['id']}"
        if not reference_image or not Path(reference_image).is_file():
            results.append(
                {
                    "id": item.get("id"),
                    "ok": False,
                    "prompt_id": None,
                    "cid": item_cid,
                    "output_path": output_path,
                    "filename_prefix": filename_prefix,
                    "error": "源文件路径不存在",
                }
            )
            continue
        try:
            response = generate_refer_image(
                image_prompt,
                reference_image,
                comfyui_path,
                item_cid,
                output_path,
                filename_prefix,
                width,
                height,
                batch_size=batch_size,
            )
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            response = None
            error = str(exc)
        else:
            error = "" if response else "ComfyUI 请求失败，请确认本地服务已启动"

        success = response is not None
        results.append(
            {
                "id": item.get("id"),
                "ok": success,
                "prompt_id": response.get("prompt_id") if response else None,
                "cid": item_cid,
                "output_path": output_path,
                "filename_prefix": filename_prefix,
                "error": error,
            }
        )

    success_count = sum(1 for result in results if result["ok"])
    failed_count = len(results) - success_count
    message = f"已提交 {success_count} 个 ComfyUI 生图任务"
    if failed_count:
        message += f"，{failed_count} 个提交失败"
    return ApiResponse(
        message=message,
        data={"list": content_db.list_content_ai_draw(), "results": results},
    )


@router.post("/publish")
def publish_items(body: dict) -> ApiResponse:
    ids = _id_list(body.get("ids", []))
    if not ids:
        return api_error("请选择要发布的素材")

    selected_ids = set(ids)
    items_by_id = {
        str(item.get("id")): item
        for item in content_db.list_content_ai_draw()
        if str(item.get("id")) in selected_ids
    }
    selected = [items_by_id[item_id] for item_id in ids if item_id in items_by_id]
    if not selected:
        return api_error("未找到选中的素材")

    image_path = str(body.get("image_path") or "").strip() or None
    title = str(body.get("title") or "").strip() or None
    content = str(body.get("content") or "").strip() or None
    tag = str(body.get("tag") or "").strip() or None
    try:
        results = run_on_browser_thread(
            publish_selected_items,
            selected,
            image_path=image_path,
            title=title,
            content=content,
            tag=tag,
        )
    except Exception as exc:
        return api_error(str(exc))

    success_count = sum(1 for result in results if result.get("ok"))
    failed_count = len(results) - success_count
    if failed_count and not success_count:
        return api_error(
            results[0].get("error") or f"发布失败，共 {failed_count} 条",
            data={"results": results},
        )
    message = f"已发布 {success_count} 条图文笔记"
    if failed_count:
        message += f"，{failed_count} 个失败"
    return ApiResponse(
        message=message,
        data={"results": results},
    )


@router.post("/upload_pan")
def upload_pan(body: dict) -> ApiResponse:
    ids = _id_list(body.get("ids", []))
    if not ids:
        return api_error("请选择要获取网盘链接的素材")

    cookie = str(body.get("cookie") or "").strip() or get_baidu_pan_cookie()
    if not cookie:
        return api_error("请先在「网盘设置」中填写并保存百度网盘 Cookie")
    pwd = str(body.get("pwd") or "").strip() or get_baidu_pan_pwd()
    try:
        links = share_selected(ids, cookie, pwd=pwd)
    except (OSError, RuntimeError, ValueError, FileNotFoundError) as exc:
        return api_error(str(exc))

    if links:
        content_db.set_content_ai_draw_disk_urls(links)

    results = []
    for item_id in ids:
        url = links.get(item_id, "")
        results.append({"id": item_id, "ok": bool(url), "disk_url": url})
    success_count = sum(1 for result in results if result["ok"])
    failed_count = len(results) - success_count
    if not success_count:
        return api_error(
            "未读取到分享链接，请确认网盘目录已存在且 Cookie 有效",
            data={"results": results},
        )
    message = f"已获取网盘链接 {success_count} 条"
    if failed_count:
        message += f"，{failed_count} 条未拿到链接"
    return ApiResponse(message=message, data={"results": results})
