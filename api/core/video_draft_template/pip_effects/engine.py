"""自研画中画特效的公共引擎：注册、切段、关键帧写入。"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import Any, Callable, Optional

DraftTemplateJson = dict[str, Any]
SettledMotionCb = Optional[Callable[[DraftTemplateJson], None]]

PIP_PAGE_TRACK = "pip_page"
_EFFECTS: dict[str, DraftTemplateJson] = {}


def register_effect(module: Any) -> None:
    name = str(getattr(module, "NAME", "") or "").strip()
    if not name:
        return
    _EFFECTS[name] = {
        "name": name,
        "enabled": bool(getattr(module, "ENABLED", True)),
        "default_duration": float(getattr(module, "DEFAULT_DURATION", 1.2)),
        "keyframes": [dict(point) for point in (getattr(module, "KEYFRAMES", None) or [])],
    }


def discover_effects() -> None:
    if _EFFECTS:
        return
    package_dir = Path(__file__).resolve().parent
    package_name = __package__ or "api.core.video_draft_template.pip_effects"
    for module_info in pkgutil.iter_modules([str(package_dir)]):
        if module_info.name.startswith("_") or module_info.name == "engine":
            continue
        module = importlib.import_module(f"{package_name}.{module_info.name}")
        register_effect(module)


def list_pip_intro_effects() -> list[DraftTemplateJson]:
    discover_effects()
    return [dict(item) for item in _EFFECTS.values()]


def get_pip_effect(name: str) -> DraftTemplateJson | None:
    discover_effects()
    requested = (name or "").strip()
    effect = _EFFECTS.get(requested)
    if effect is None or not bool(effect.get("enabled", True)):
        return None
    return dict(effect)


def is_custom_pip_intro(name: str) -> bool:
    return get_pip_effect(name) is not None


def ensure_pip_page_track(resolved: DraftTemplateJson) -> DraftTemplateJson:
    for track in resolved.get("tracks") or []:
        if track.get("name") == PIP_PAGE_TRACK:
            return track
    track: DraftTemplateJson = {
        "name": PIP_PAGE_TRACK,
        "type": "video",
        "setting": {},
        "segments": [],
        "role": "pip_page",
    }
    tracks = resolved.setdefault("tracks", [])
    main_index = next(
        index for index, item in enumerate(tracks) if item.get("name") == "main"
    )
    tracks.insert(main_index + 1, track)
    return track


def clamp_pip_duration_us(requested_us: int, chunk_us: int) -> int:
    if chunk_us <= 160_000:
        return max(1, chunk_us // 2)
    return max(80_000, min(int(requested_us), chunk_us - 80_000, int(chunk_us * 0.55)))


def build_switch_segments(
    source_path: str,
    start_us: int,
    chunk_us: int,
    previous_source: Optional[str],
    main_setting: DraftTemplateJson,
    pip_effect: DraftTemplateJson,
    intro_duration_us: int,
    apply_settled_motion: SettledMotionCb = None,
) -> tuple[Optional[DraftTemplateJson], DraftTemplateJson, Optional[DraftTemplateJson]]:
    duration = clamp_pip_duration_us(intro_duration_us, chunk_us)
    target_scale_x = float(main_setting.get("scale_x", 1.0))
    target_scale_y = float(main_setting.get("scale_y", 1.0))
    points: list[DraftTemplateJson] = []
    for raw in pip_effect.get("keyframes") or []:
        points.append(
            {
                "at": float(raw.get("at", 0.0)),
                "scale_x": float(raw.get("scale_x", 1.0)) * target_scale_x,
                "scale_y": float(raw.get("scale_y", 1.0)) * target_scale_y,
                "x": float(raw.get("x", 0.0)),
                "y": float(raw.get("y", 0.0)),
                "rotation": float(raw.get("rotation", 0.0)),
            }
        )
    first = points[0] if points else {
        "at": 0.0,
        "scale_x": target_scale_x,
        "scale_y": target_scale_y,
        "x": 0.0,
        "y": 0.0,
        "rotation": 0.0,
    }
    hold: Optional[DraftTemplateJson] = None
    if previous_source:
        hold = {
            "source": previous_source,
            "duration_start": start_us,
            "duration_end": start_us + duration,
            "source_start_duration": 0,
            "volume": 0.0,
            "scale_x": target_scale_x,
            "scale_y": target_scale_y,
        }
    pip_segment: DraftTemplateJson = {
        "source": source_path,
        "duration_start": start_us,
        "duration_end": start_us + duration,
        "source_start_duration": 0,
        "volume": float(main_setting.get("volume", 0.0)),
        "scale_x": float(first["scale_x"]),
        "scale_y": float(first["scale_y"]),
        "transform_x": float(first.get("x", 0.0)),
        "transform_y": float(first.get("y", 0.0)),
        "rotation": float(first.get("rotation", 0.0)),
        "pip_motion": {"points": points},
    }
    settled: Optional[DraftTemplateJson] = None
    if start_us + duration < start_us + chunk_us:
        settled = {
            "source": source_path,
            "duration_start": start_us + duration,
            "duration_end": start_us + chunk_us,
            "source_start_duration": duration,
            "volume": float(main_setting.get("volume", 0.0)),
            "scale_x": target_scale_x,
            "scale_y": target_scale_y,
        }
        if apply_settled_motion:
            apply_settled_motion(settled)
    return hold, pip_segment, settled


def apply_pip_motion(segment: Any, data: DraftTemplateJson, duration: int) -> bool:
    """把自定义画中画关键帧写到剪映 VideoSegment。命中则返回 True。"""
    pip_motion = data.get("pip_motion") or {}
    points = list(pip_motion.get("points") or [])
    if not points:
        return False
    from pyJianYingDraft import KeyframeProperty

    property_map = {
        "scale_x": KeyframeProperty.scale_x,
        "scale_y": KeyframeProperty.scale_y,
        "x": KeyframeProperty.position_x,
        "y": KeyframeProperty.position_y,
        "rotation": KeyframeProperty.rotation,
    }
    for value_name, keyframe_property in property_map.items():
        if not any(value_name in point for point in points):
            continue
        for point in points:
            if value_name not in point:
                continue
            offset = int(round(float(point.get("at", 0.0)) * duration))
            offset = min(max(0, offset), duration)
            segment.add_keyframe(keyframe_property, offset, float(point[value_name]))
    return True
