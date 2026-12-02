"""剪映草稿纯 JSON 模板加载与调度。"""

from __future__ import annotations

import random

from .base import (
    TEMPLATE_DIR,
    CancelCb,
    DraftBuildResult,
    DraftTemplateJson,
    ProgressCb,
    available_template_ids,
    available_template_options,
    build_from_template,
    load_template_json,
    template_cover_preview,
)


def resolve_template_id(template: str, material_type: str | None = None) -> str:
    key = (template or "template_01").strip() or "template_01"
    if key == "random":
        available = available_template_ids(material_type)
        if not available:
            return "template_01"
        return random.choice(available)
    return key


def build_draft(
    *,
    template: str,
    videos: list[str],
    bgms: list[str],
    scripts: list[str],
    export_dir: str,
    material_type: str | None = None,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> DraftBuildResult:
    template_id = resolve_template_id(template, material_type)
    try:
        template_json = load_template_json(template_id)
    except Exception as exc:
        return DraftBuildResult(ok=False, message=f"加载模板 JSON 失败：{exc}")
    return build_from_template(
        template_json,
        videos=videos,
        bgms=bgms,
        scripts=scripts,
        export_dir=export_dir,
        on_progress=on_progress,
        is_cancelled=is_cancelled,
    )


__all__ = [
    "TEMPLATE_DIR",
    "DraftBuildResult",
    "DraftTemplateJson",
    "available_template_ids",
    "available_template_options",
    "build_draft",
    "load_template_json",
    "template_cover_preview",
    "resolve_template_id",
]
