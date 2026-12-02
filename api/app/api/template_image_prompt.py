"""批量作图图片提示词管理 API。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter

from api.app.schemas import ApiResponse, api_error
from api.config import tmp_dir_for
from api.services import content_db
from api.services.app_setting import get_comfyui_setting
from api.services.comfyui_service import generate_image, next_filename_prefix

_PROMPT_FIELD = re.compile(r"^(?:prompt|图片提示词)\s*[:：]\s*(.*)$", re.IGNORECASE)
_RECORD_FIELD = re.compile(
    r"^(?:keyword|tag|title|content|product_name|disk_url|xiaohongshu|product|id)\s*[:：]",
    re.IGNORECASE,
)


def _natural_name_key(path: Path) -> list[object]:
    """文件名按数字段自然排序"""
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(part) if part.isdigit() else part for part in parts]


def _extract_prompt_from_text(raw: str) -> str:
    """纯提示词文件整段导入；ai_draw 记录则只取 prompt 字段。"""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    lines = text.split("\n")
    collected: list[str] = []
    collecting = False
    for line in lines:
        stripped = line.strip()
        if collecting:
            if _RECORD_FIELD.match(stripped) or _PROMPT_FIELD.match(stripped):
                break
            collected.append(line)
            continue
        match = _PROMPT_FIELD.match(stripped)
        if match:
            collecting = True
            remainder = match.group(1)
            if remainder:
                collected.append(remainder)
    if collecting:
        return "\n".join(collected).strip()
    if any(_RECORD_FIELD.match(line.strip()) for line in lines):
        return ""
    return text


def create_image_prompt_router(
    *,
    prefix: str,
    tags: list[str],
    prompt_dir: Path,
    list_items,
    save_items,
    extra_prompt_dirs: list[Path] | None = None,
    generate_returns_results: bool = False,
    comfyui_setting_getter=get_comfyui_setting,
    print_generate_workflow: bool = False,
) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=tags)
    import_dirs = [prompt_dir, *(extra_prompt_dirs or [])]

    def _read_items() -> list[dict]:
        return list_items()

    def _save_items(items: list[dict]) -> None:
        save_items(items)

    def _import_items() -> tuple[list[dict], int]:
        items = list(_read_items())
        existing_prompts = {
            str(item.get("prompt") or "").strip()
            for item in items
            if str(item.get("prompt") or "").strip()
        }
        added_count = 0
        for directory in import_dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.txt"), key=_natural_name_key):
                try:
                    prompt = _extract_prompt_from_text(path.read_text(encoding="utf-8-sig"))
                except OSError:
                    continue
                if not prompt or prompt in existing_prompts:
                    continue
                items.append({"prompt": prompt, "generated": False})
                existing_prompts.add(prompt)
                added_count += 1
        if added_count:
            _save_items(items)
            return _read_items(), added_count
        return items, 0

    def _id_set(values: object) -> set[int]:
        ids: set[int] = set()
        for value in values if isinstance(values, list) else []:
            try:
                item_id = int(value)
            except (TypeError, ValueError):
                continue
            if item_id > 0:
                ids.add(item_id)
        return ids

    def _item_id(item: dict) -> int | None:
        try:
            item_id = int(item.get("id"))
        except (TypeError, ValueError):
            return None
        return item_id if item_id > 0 else None

    @router.get("/get_list")
    def list_prompts() -> ApiResponse:
        items = _read_items()
        return ApiResponse(data={"list": items, "counts": len(items)})

    @router.post("/import")
    def import_prompts() -> ApiResponse:
        items, added_count = _import_items()
        if added_count:
            message = f"已导入 {added_count} 条图片提示词，当前共 {len(items)} 条"
        else:
            message = f"没有新的图片提示词需要导入，当前共 {len(items)} 条"
        return ApiResponse(message=message, data={"list": items})

    @router.post("/add")
    def add_prompt(body: dict) -> ApiResponse:
        raw_prompts = body.get("prompts")
        if isinstance(raw_prompts, list):
            prompts = [str(item).strip() for item in raw_prompts if str(item).strip()]
        else:
            prompts = [str(body.get("prompt") or "").strip()]
        prompts = [prompt for prompt in prompts if prompt]
        if not prompts:
            return api_error("图片提示词不能为空")
        items = _read_items()
        items.extend({"prompt": prompt, "generated": False} for prompt in prompts)
        _save_items(items)
        message = f"已添加 {len(prompts)} 条图片提示词" if len(prompts) > 1 else "已添加图片提示词"
        return ApiResponse(message=message, data={"list": _read_items()})

    @router.post("/edit")
    def edit_prompt(body: dict) -> ApiResponse:
        item_id = _item_id({"id": body.get("id")})
        prompt = str(body.get("prompt") or "").strip()
        if item_id is None:
            return api_error("请选择要编辑的图片提示词")
        if not prompt:
            return api_error("图片提示词不能为空")
        items = _read_items()
        found = False
        for item in items:
            if _item_id(item) == item_id:
                item["prompt"] = prompt
                found = True
                break
        if not found:
            return api_error("未找到选中的图片提示词")
        _save_items(items)
        return ApiResponse(message="已更新图片提示词", data={"list": _read_items()})

    @router.post("/del")
    def delete_prompts(body: dict) -> ApiResponse:
        ids = _id_set(body.get("ids", []))
        if not ids:
            return api_error("请选择要删除的图片提示词")
        items = _read_items()
        remaining = [item for item in items if _item_id(item) not in ids]
        deleted_count = len(items) - len(remaining)
        _save_items(remaining)
        return ApiResponse(
            message=f"已删除 {deleted_count} 条图片提示词",
            data={"list": _read_items()},
        )

    @router.post("/set_generated")
    def set_generated(body: dict) -> ApiResponse:
        ids = _id_set(body.get("ids", []))
        generated = bool(body.get("generated", False))
        items = _read_items()
        for item in items:
            if _item_id(item) in ids:
                item["generated"] = generated
        _save_items(items)
        return ApiResponse(message="状态已更新", data={"list": _read_items()})

    @router.post("/generate")
    def generate_images(body: dict) -> ApiResponse:
        ids = _id_set(body.get("ids", []))
        if not ids:
            return api_error("请选择要生成图片的提示词")

        items = _read_items()
        selected = [item for item in items if _item_id(item) in ids]
        if not selected:
            return api_error("未找到选中的图片提示词")

        saved = comfyui_setting_getter()
        merged = {**saved, **{key: value for key, value in body.items() if value not in (None, "")}}
        try:
            width = int(merged["width"])
            height = int(merged["height"])
            batch_size = int(merged.get("batch_size", 1))
        except (TypeError, ValueError, KeyError):
            return api_error("图片宽度、高度和批量数量必须是整数")
        if width <= 0 or height <= 0 or batch_size <= 0:
            return api_error("图片宽度、高度和批量数量必须大于 0")

        cid = str(merged.get("cid") or datetime.now().strftime("%Y%m%d%H%M%S"))
        output_path_template = str(merged.get("output_path") or "").strip()
        if not output_path_template:
            return api_error("请先在设置中配置 ComfyUI 输出目录")
        create_folder = bool(merged.get("create_folder", True))

        results = []
        for loop_index, item in enumerate(selected):
            image_prompt = str(item.get("prompt", "")).strip()
            item_cid = cid if len(selected) == 1 else f"{cid}_{loop_index + 1:03d}"
            output_path = output_path_template.replace("{cid}", item_cid)
            if create_folder:
                output_path = str(Path(output_path) / f"{int(item['id']):05d}")
            filename_prefix = next_filename_prefix(output_path)[0]
            try:
                response = generate_image(
                    image_prompt,
                    item_cid,
                    output_path,
                    filename_prefix,
                    width,
                    height,
                    batch_size=batch_size,
                    print_workflow=print_generate_workflow,
                )
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                response = None
                error = str(exc)
            else:
                error = "" if response else "ComfyUI 请求失败，请确认本地服务已启动"

            success = response is not None
            if success:
                item["generated"] = True
            results.append(
                {
                    "id": _item_id(item),
                    "ok": success,
                    "prompt_id": response.get("prompt_id") if response else None,
                    "cid": item_cid,
                    "output_path": output_path,
                    "filename_prefix": filename_prefix,
                    "error": error,
                }
            )

        _save_items(items)
        success_count = sum(1 for result in results if result["ok"])
        failed_count = len(results) - success_count
        message = f"已提交 {success_count} 个 ComfyUI 生图任务"
        if failed_count:
            message += f"，{failed_count} 个提交失败"
        if generate_returns_results:
            data = results
        else:
            data = {"list": _read_items(), "results": results}
        return ApiResponse(
            ok=failed_count == 0,
            message=message,
            data=data,
        )

    return router


router = create_image_prompt_router(
    prefix="/template_image_prompt",
    tags=["template_image_prompt"],
    prompt_dir=tmp_dir_for("template_image_prompt"),
    list_items=content_db.list_template_image_prompt,
    save_items=content_db.save_template_image_prompt,
)
