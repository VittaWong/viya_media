"""剪映草稿生成服务。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from api.config import tmp_dir_for
from api.core.video_draft_template import (
    DraftBuildResult,
    available_template_ids,
    available_template_options,
    build_draft,
)
from api.core.models import MaterialSelection
from api.services import content_db
from api.services.app_setting import (
    KEY_DRAFT_TEMPLATE_INDEX,
    KEY_DRAFT_TEMPLATE_INDEX_IMAGE,
    KEY_DRAFT_TEMPLATE_INDEX_VIDEO,
    get_setting,
    set_setting,
)


_sequence_lock = threading.Lock()


def _sequence_index_key(material_type: Optional[str]) -> str:
    return KEY_DRAFT_TEMPLATE_INDEX_VIDEO if material_type == "video" else KEY_DRAFT_TEMPLATE_INDEX_IMAGE


def _load_sequence_index(template_count: int, material_type: Optional[str] = None) -> int:
    if template_count <= 0:
        return 0
    key = _sequence_index_key(material_type)
    try:
        index = int(get_setting(key, 0) or 0)
    except (ValueError, TypeError):
        index = 0
    if material_type != "video" and get_setting(key, None) is None:
        # 兼容旧版全局序号：图片类型未单独保存过时沿用
        try:
            index = int(get_setting(KEY_DRAFT_TEMPLATE_INDEX, 0) or 0)
        except (ValueError, TypeError):
            index = 0
    return index % template_count


def _save_sequence_index(index: int, material_type: Optional[str] = None) -> None:
    set_setting(_sequence_index_key(material_type), max(0, int(index)))


def current_template_sequence(material_type: Optional[str] = None) -> dict[str, Any]:
    templates = available_template_ids(material_type)
    with _sequence_lock:
        index = _load_sequence_index(len(templates), material_type)
    return {
        "index": index,
        "position": index + 1 if templates else 0,
        "total": len(templates),
        "template": templates[index] if templates else "",
        "material_type": material_type or "image",
    }


def set_template_sequence(template_id: str, material_type: Optional[str] = None) -> dict[str, Any]:
    options = {str(item["value"]): item for item in available_template_options()}
    key = str(template_id or "").strip()
    option = options.get(key)
    if option is None:
        raise ValueError(f"未知模板：{template_id}")
    resolved_type = material_type if material_type in {"image", "video"} else str(option.get("material_type") or "image")
    templates = available_template_ids(resolved_type)
    if key not in templates:
        raise ValueError(f"未知模板：{template_id}")
    with _sequence_lock:
        _save_sequence_index(templates.index(key), resolved_type)
    return current_template_sequence(resolved_type)


def _current_sequential_template(material_type: Optional[str] = None) -> str:
    templates = available_template_ids(material_type)
    if not templates:
        fallback = available_template_ids()
        if not fallback:
            return "template_01"
        templates = fallback
    with _sequence_lock:
        index = _load_sequence_index(len(templates), material_type)
        return templates[index]


def _advance_template_sequence(used_template: str, material_type: Optional[str] = None) -> None:
    templates = available_template_ids(material_type) or available_template_ids()
    if not templates:
        return
    with _sequence_lock:
        index = _load_sequence_index(len(templates), material_type)
        if templates[index] == used_template:
            _save_sequence_index((index + 1) % len(templates), material_type)


def _selected_visual_paths(selection: MaterialSelection, material_type: str) -> list[str]:
    raw = selection.videos if material_type == "video" else selection.draft_images
    return [str(path).strip() for path in (raw or []) if str(path).strip()]


def _existing_visual_paths(paths: list[str]) -> tuple[list[str], list[str]]:
    existing: list[str] = []
    missing: list[str] = []
    for path in paths:
        if Path(path).expanduser().is_file():
            existing.append(path)
        else:
            missing.append(path)
    return existing, missing


def _script_refs_from_selection(selection: MaterialSelection) -> list[str]:
    return list(
        dict.fromkeys(
            str(script_ref).strip()
            for script_ref in (selection.scripts or [])
            if str(script_ref).strip()
        )
    )


def _ai_item_videos(script_ref: str) -> tuple[int, str, list[str], list[str]]:
    """解析单条 AI 文案主轨视频。

    视频目录固定为 tmp/content_video_ai_output/{id}/video，按 content 中含文案的
    段落顺序映射 1.mp4、2.mp4 ……。返回 (文案ID, 标题, 已存在视频, 缺失视频)。
    """
    script_id = content_db.content_video_ai_id_from_ref(script_ref)
    title, content_raw, _subtitle1, _subtitle2 = content_db.get_content_video_ai(script_ref)
    try:
        segments = json.loads(content_raw or "[]")
    except (ValueError, TypeError):
        segments = []
    if not isinstance(segments, list):
        segments = []
    segment_count = sum(
        1
        for item in segments
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    )
    video_dir = tmp_dir_for("content_video_ai_output") / str(script_id) / "video"
    existing: list[str] = []
    missing: list[str] = []
    for index in range(1, segment_count + 1):
        path = video_dir / f"{index}.mp4"
        if path.is_file():
            existing.append(str(path))
        else:
            missing.append(str(path))
    return script_id, str(title), existing, missing


def validate_draft_request(
    selection: MaterialSelection,
    export_dir: str,
    template: str,
    material_type: str = "image",
) -> Optional[str]:
    script_refs = _script_refs_from_selection(selection)
    ai_refs = [ref for ref in script_refs if content_db.is_content_video_ai_ref(ref)]
    if ai_refs:
        if len(ai_refs) != len(script_refs):
            return "AI 视频文案不能与普通文案混合生成剪映草稿。"
        # AI 文案主轨固定取 tmp/content_video_ai_output/{id}/video/N.mp4，
        # 文件存在性在逐项生成时校验
    else:
        if material_type not in {"video", "image"}:
            return "素材类型只能选择视频或图片。"
        selected_paths = _selected_visual_paths(selection, material_type)
        if not selected_paths:
            return (
                "请至少勾选「视频素材」后再生成剪映草稿。"
                if material_type == "video"
                else "请至少勾选「视频图片素材」后再生成剪映草稿。"
            )
        existing, missing = _existing_visual_paths(selected_paths)
        if not existing:
            label = "视频素材" if material_type == "video" else "视频图片素材"
            names = "、".join(Path(path).name for path in missing[:5])
            suffix = f"：{names}" if names else ""
            return f"有 {len(missing)} 个{label}文件不存在{suffix}，请刷新列表后重试。"
    if not (export_dir or "").strip():
        return "剪映草稿目录无效，请在「设置」中配置「剪映草稿目录」。"
    try:
        Path(export_dir).expanduser().mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return f"无法创建草稿目录：{exc}"
    key = (template or "sequence").strip()
    valid_templates = set(
        available_template_ids(material_type if material_type in {"video", "image"} else None)
    ) | set(available_template_ids())
    if key not in {"random", "sequence", *valid_templates}:
        return f"未知模板：{template}"
    return None


def run_draft_compose(
    *,
    selection: MaterialSelection,
    template: str,
    export_dir: str,
    material_type: str = "image",
    on_progress: Optional[Callable[[float, str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> DraftBuildResult:
    err = validate_draft_request(selection, export_dir, template, material_type)
    if err:
        return DraftBuildResult(ok=False, message=err)
    visual_paths, _missing = _existing_visual_paths(
        _selected_visual_paths(selection, material_type)
    )
    script_refs = _script_refs_from_selection(selection)
    if not script_refs:
        script_refs = [""]
    total = len(script_refs)
    completed_paths: list[str] = []
    completed_names: list[str] = []

    for index, script_ref in enumerate(script_refs, start=1):
        if is_cancelled and is_cancelled():
            return DraftBuildResult(
                ok=False,
                cancelled=True,
                draft_paths=completed_paths,
                message=f"已取消；已生成 {len(completed_paths)}/{total} 个剪映草稿。",
            )

        def item_progress(pct: float, message: str) -> None:
            overall = ((index - 1) + max(0.0, min(100.0, pct)) / 100.0) / total * 100.0
            if on_progress:
                on_progress(overall, f"第 {index}/{total} 个草稿：{message}")

        selected_template = (
            _current_sequential_template(material_type) if template == "sequence" else template
        )
        item_visual_paths = list(visual_paths)
        if content_db.is_content_video_ai_ref(script_ref):
            try:
                ai_id, ai_title, ai_videos, ai_missing = _ai_item_videos(script_ref)
            except (KeyError, ValueError) as exc:
                return DraftBuildResult(
                    ok=False,
                    draft_paths=completed_paths,
                    message=f"第 {index}/{total} 个文案读取失败：{exc}",
                )
            if not ai_videos and not ai_missing:
                return DraftBuildResult(
                    ok=False,
                    draft_paths=completed_paths,
                    message=(
                        f"第 {index}/{total} 个文案（ID:{ai_id} {ai_title}）没有可用段落，"
                        "无法匹配视频素材。"
                    ),
                )
            if ai_missing:
                return DraftBuildResult(
                    ok=False,
                    draft_paths=completed_paths,
                    message=(
                        f"第 {index}/{total} 个文案（ID:{ai_id} {ai_title}）有 "
                        f"{len(ai_missing)} 个视频未生成：{ai_missing[0]}"
                        f"{' 等' if len(ai_missing) > 1 else ''}，请先生成视频后再生成剪映草稿。"
                    ),
                )
            item_visual_paths = ai_videos
        result = build_draft(
            template=selected_template,
            videos=item_visual_paths,
            bgms=list(selection.bgms or []),
            scripts=[script_ref] if script_ref else [],
            export_dir=export_dir,
            material_type=material_type,
            on_progress=item_progress,
            is_cancelled=is_cancelled,
        )
        if result.draft_path:
            completed_paths.append(result.draft_path)
        if result.draft_name:
            completed_names.append(result.draft_name)
        if result.ok and template == "sequence":
            _advance_template_sequence(selected_template, material_type)
        if not result.ok:
            return DraftBuildResult(
                ok=False,
                cancelled=result.cancelled,
                draft_path=completed_paths[0] if completed_paths else "",
                draft_name=completed_names[0] if completed_names else "",
                draft_paths=completed_paths,
                message=(
                    f"第 {index}/{total} 个文案生成失败：{result.message}\n"
                    f"此前已成功生成 {len(completed_paths)} 个草稿。"
                ),
            )

    return DraftBuildResult(
        ok=True,
        draft_path=completed_paths[0] if completed_paths else "",
        draft_name=completed_names[0] if completed_names else "",
        draft_paths=completed_paths,
        message=(
            f"剪映草稿批量生成完成，共 {len(completed_paths)} 个。\n"
            + "\n".join(completed_paths)
        ),
    )


def default_draft_setting() -> dict[str, Any]:
    return {"template": "sequence", "sequence": current_template_sequence()}
