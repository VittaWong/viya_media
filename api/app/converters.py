"""dict ↔ dataclass 转换，供 API 层组装 core 请求。"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from typing import Any, Type, TypeVar

from api.core.models import (
    EditSetting,
    ImageEditSetting,
    ImageMaterialSelection,
    ImageTextLayer,
    MaterialSelection,
)
from api.services import content_db

T = TypeVar("T")


def _filter_kwargs(cls: Type[T], data: dict[str, Any]) -> dict[str, Any]:
    if not is_dataclass(cls):
        return dict(data)
    allowed = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in allowed}


def dict_to_edit_setting(data: dict[str, Any] | None) -> EditSetting:
    payload = dict(data or {})
    return EditSetting(**_filter_kwargs(EditSetting, payload))


def dict_to_image_edit_setting(data: dict[str, Any] | None) -> ImageEditSetting:
    payload = dict(data or {})
    layers_raw = payload.pop("text_layers", None)
    kwargs = _filter_kwargs(ImageEditSetting, payload)
    setting = ImageEditSetting(**kwargs)
    if isinstance(layers_raw, list):
        layers: list[ImageTextLayer] = []
        for item in layers_raw:
            if isinstance(item, dict):
                layers.append(ImageTextLayer(**_filter_kwargs(ImageTextLayer, item)))
        setting.text_layers = layers
    return setting


def _resolve_selection_paths(table: str, values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return content_db.resolve_content_file_paths(table, values)


def _plain_paths(values: object) -> list[str]:
    """直接使用文件路径的素材（不入库），原样透传非空字符串。"""
    if not isinstance(values, list):
        return []
    paths: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text:
            paths.append(text)
    return paths


def dict_to_material_selection(data: dict[str, Any] | None) -> MaterialSelection:
    payload = dict(data or {})
    payload["videos"] = _resolve_selection_paths("content_video", payload.get("videos"))
    payload["bgms"] = _resolve_selection_paths("content_music", payload.get("bgms"))
    payload["images"] = _resolve_selection_paths("content_image", payload.get("images"))
    payload["draft_images"] = _plain_paths(payload.get("draft_images"))
    return MaterialSelection(**_filter_kwargs(MaterialSelection, payload))


def dict_to_image_selection(data: dict[str, Any] | None) -> ImageMaterialSelection:
    payload = dict(data or {})
    payload["images"] = _resolve_selection_paths("content_image", payload.get("images"))
    return ImageMaterialSelection(**_filter_kwargs(ImageMaterialSelection, payload))


def dataclass_to_dict(obj: Any) -> Any:
    if is_dataclass(obj):
        return {f.name: dataclass_to_dict(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, list):
        return [dataclass_to_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: dataclass_to_dict(v) for k, v in obj.items()}
    return obj
