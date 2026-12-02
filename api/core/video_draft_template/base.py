"""基于纯 JSON 配置生成并渲染剪映草稿。"""

from __future__ import annotations

import json
import logging
import math
import random
import re
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from lunardate import LunarDate

from api.config import BASE_DIR
from api.core.ffmpeg_util import run_ffmpeg
from api.core.script_util import (
    SOFT_BREAK_RE,
    read_script_text,
    render_inline_subtitle_breaks,
    split_lines,
    split_visual_slices,
)
from api.core.tts import synthesize_speech
from api.core.media_info import probe_duration_seconds

from .resources import (
    BORDER_EFFECTS,
    FONTS,
    GOLD_EFFECTS,
    INTRO_EFFECTS,
    SPEAKERS,
    TEXT_INTRO_EFFECTS,
    TRANSITIONS,
)
from .pip_effects import (
    PIP_INTRO_EFFECTS,
    apply_pip_motion,
    build_switch_segments,
    ensure_pip_page_track,
    get_pip_effect,
    is_custom_pip_intro,
)

logger = logging.getLogger(__name__)

ProgressCb = Optional[Callable[[float, str], None]]
CancelCb = Optional[Callable[[], bool]]
DraftTemplateJson = dict[str, Any]
TEMPLATE_DIR = Path(__file__).resolve().parent / "template"
# 按素材类型分目录：image/ 供"图片"素材使用，video/ 供"视频"素材使用
TEMPLATE_IMAGE_DIR = TEMPLATE_DIR / "image"
TEMPLATE_VIDEO_DIR = TEMPLATE_DIR / "video"


def _template_dirs() -> list[Path]:
    return [TEMPLATE_DIR, TEMPLATE_IMAGE_DIR, TEMPLATE_VIDEO_DIR]


def _template_material_type(path: Path) -> str:
    return "video" if path.parent == TEMPLATE_VIDEO_DIR else "image"


def _template_value(path: Path) -> str:
    """模板唯一标识：video 目录下带 video/ 前缀，允许与 image 目录同名。"""
    return f"video/{path.stem}" if path.parent == TEMPLATE_VIDEO_DIR else path.stem


def _find_template_path(template_id: str) -> Path | None:
    raw = (template_id or "").strip().replace("\\", "/")
    if raw.startswith("video/"):
        candidate = TEMPLATE_VIDEO_DIR / f"{raw[len('video/'):].strip('/')}.json"
        return candidate if candidate.is_file() else None
    if raw.startswith("image/"):
        candidate = TEMPLATE_IMAGE_DIR / f"{raw[len('image/'):].strip('/')}.json"
        return candidate if candidate.is_file() else None
    filename = f"{raw}.json"
    for directory in (TEMPLATE_DIR, TEMPLATE_IMAGE_DIR, TEMPLATE_VIDEO_DIR):
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    return None


PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


class DraftTemplateJsonError(ValueError):
    """模板 JSON 结构不合法。"""


@dataclass
class DraftBuildResult:
    ok: bool
    draft_path: str = ""
    draft_name: str = ""
    draft_paths: list[str] = field(default_factory=list)
    message: str = ""
    cancelled: bool = False


def report(on_progress: ProgressCb, pct: float, msg: str) -> None:
    if on_progress:
        on_progress(pct, msg)


def cancelled(is_cancelled: CancelCb) -> bool:
    return bool(is_cancelled and is_cancelled())


def _to_us(seconds: float) -> int:
    return max(1, round(float(seconds) * 1_000_000))


def _db_to_linear(db: float) -> float:
    """将剪映界面使用的 dB 音量转换为草稿线性倍率。"""
    return 10 ** (float(db) / 20.0)


def _audio_volume(setting: DraftTemplateJson, default_db: float = 0.0) -> float:
    if "volume_db" in setting:
        return _db_to_linear(float(setting["volume_db"]))
    return float(setting.get("volume", _db_to_linear(default_db)))


def _dynamic_date_text(content: DraftTemplateJson, now: datetime | None = None) -> str:
    current = now or datetime.now()
    content_type = str(content.get("type") or "")
    if content_type == "weekday":
        weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
        return weekdays[current.weekday()]
    if content_type in {"date", "solar_date"}:
        default_format = (
            "{year}.{month}.{day}"
            if content_type == "date"
            else "{year}年{month}月{day}日"
        )
        date_format = str(content.get("format") or default_format)
        values = {
            "year": current.year,
            "year2": f"{current.year % 100:02d}",
            "month": current.month,
            "month2": f"{current.month:02d}",
            "day": current.day,
            "day2": f"{current.day:02d}",
        }
        try:
            return date_format.format_map(values)
        except (KeyError, ValueError) as exc:
            raise DraftTemplateJsonError(f"日期格式无效：{date_format}") from exc
    if content_type == "lunar_date":
        lunar = LunarDate.fromSolarDate(current.year, current.month, current.day)
        month_names = ("正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊")
        day_names = (
            "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
            "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
            "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
        )
        leap = "闰" if lunar.isLeapMonth else ""
        return f"农历{leap}{month_names[lunar.month - 1]}月{day_names[lunar.day - 1]}"
    return ""


def _safe_name(stem: str) -> str:
    bad = '<>:"/\\|?*'
    text = "".join("_" if char in bad else char for char in (stem or "draft").strip())
    return text[:48] or "draft"


def _read_copywriting(path: str) -> str:
    try:
        return read_script_text(path).strip()
    except (KeyError, OSError, ValueError):
        return ""


def _read_script_title_content(path: str) -> tuple[str, str]:
    from api.services.content_db import get_content_video_text, is_content_video_text_ref

    if is_content_video_text_ref(path):
        try:
            title, content, voiceover = get_content_video_text(path)
            return title.strip(), (voiceover or content or "").strip()
        except (KeyError, ValueError):
            return "", ""
    content = _read_copywriting(path)
    title = Path(path).stem if path and Path(path).is_file() else ""
    return title, content


def _read_ai_script(script_ref: str) -> tuple[str, str, str, str]:
    """读取 content_video_ai 文案：(标题, 拼接正文, 小标题1, 小标题2)。

    各段落 text 之间用空行连接，使每个段落既是一行配音字幕、又是一个画面切片，
    与传入的主轨视频（tmp/content_video_ai_output/{id}/video/N.mp4）按顺序一一对应。
    """
    from api.services.content_db import get_content_video_ai

    try:
        title, content_raw, subtitle1, subtitle2 = get_content_video_ai(script_ref)
    except (KeyError, ValueError):
        return "", "", "", ""
    try:
        segments = json.loads(content_raw or "[]")
    except (ValueError, TypeError):
        segments = []
    if not isinstance(segments, list):
        segments = []
    texts = [
        str(item.get("text") or "").strip()
        for item in segments
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    return title.strip(), "\n\n".join(texts), str(subtitle1 or "").strip(), str(subtitle2 or "").strip()


def _read_script_subtitles(path: str) -> tuple[str, str]:
    """读取文案的 subtitle1/subtitle2，支持数据库引用与带字段标记的 TXT。"""
    from api.services.content_db import (
        get_content_video_text_subtitles,
        is_content_video_text_ref,
    )

    if is_content_video_text_ref(path):
        try:
            return get_content_video_text_subtitles(path)
        except (KeyError, ValueError):
            return "", ""

    p = Path(path)
    if not path or not p.is_file():
        return "", ""
    raw = p.read_bytes()
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return "", ""

    patterns = {
        "sub1": re.compile(r"^\s*(?:subtitle1|小标题1)\s*[:：]\s*(.+?)\s*$"),
        "sub2": re.compile(r"^\s*(?:subtitle2|小标题2)\s*[:：]\s*(.+?)\s*$"),
    }
    sub1 = sub2 = ""
    for line in text.splitlines():
        if not sub1:
            match = patterns["sub1"].match(line)
            if match:
                sub1 = match.group(1)
        if not sub2:
            match = patterns["sub2"].match(line)
            if match:
                sub2 = match.group(1)
        if sub1 and sub2:
            break
    return sub1, sub2


def _clip_duration(path: str, fallback: float) -> float:
    duration = probe_duration_seconds(path)
    if duration is None or duration <= 0.2:
        return float(fallback)
    return float(duration)


def _enabled_resources(
    resources: list[dict[str, object]], resource_name: str
) -> list[dict[str, object]]:
    enabled = [item for item in resources if bool(item.get("enabled", True))]
    if not enabled:
        raise DraftTemplateJsonError(f"{resource_name}没有启用的资源")
    return enabled


def resolve_template_speaker(speaker: str) -> DraftTemplateJson:
    """将模板音色设置解析为一个确定的音色字典。"""
    requested = (speaker or "").strip()
    pool = _enabled_resources(SPEAKERS, "音色池")
    if requested.lower() == "random":
        return dict(random.choice(pool))
    for item in pool:
        if requested in {str(item["label"]), str(item["voice"])}:
            return dict(item)
    return {
        "label": requested or "01.云健 男声（默认）",
        "voice": requested or "zh-CN-YunjianNeural",
        "enabled": True,
    }


def resolve_random_resource(
    requested: str,
    resources: list[dict[str, object]],
    resource_name: str,
) -> str:
    """把 random 或固定名称解析为确定的剪映资源名称。"""
    value = (requested or "").strip()
    pool = _enabled_resources(resources, resource_name)
    if value.lower() == "random":
        return str(random.choice(pool)["name"])
    return value or str(pool[0]["name"])


def load_template_json(template_id: str) -> DraftTemplateJson:
    """从模板目录加载纯 JSON 配置。"""
    safe_id = (template_id or "").strip()
    # video/ 或 image/ 前缀指定素材类型目录，其余部分限制为安全文件名字符
    prefix = ""
    for known in ("video/", "image/"):
        if safe_id.startswith(known):
            prefix, safe_id = known, safe_id[len(known):]
            break
    if not safe_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in safe_id):
        raise DraftTemplateJsonError(f"模板 ID 无效：{template_id}")
    path = _find_template_path(prefix + safe_id)
    if path is None:
        raise DraftTemplateJsonError(f"模板文件不存在：{safe_id}.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DraftTemplateJsonError(f"无法读取模板 {path.name}：{exc}") from exc
    validate_template_definition(data)
    return data


def _preview_asset_url(source_path: object) -> str:
    """把模板中的本地 web 素材路径转换为浏览器可访问地址。"""
    raw_path = str(source_path or "").strip()
    if not raw_path:
        return ""
    normalized = raw_path.replace("\\", "/")
    marker = "/web/"
    marker_index = normalized.lower().find(marker)
    if marker_index >= 0:
        return "/" + normalized[marker_index + len(marker):].lstrip("/")
    candidate = Path(raw_path).expanduser()
    try:
        relative_path = candidate.resolve().relative_to((BASE_DIR / "web").resolve())
    except (OSError, ValueError):
        return ""
    return "/" + relative_path.as_posix()


def _normalize_color(value: object, default=(1.0, 1.0, 1.0)) -> list[float]:
    """把颜色统一归一化为 0—1 浮点 RGB。

    支持三种写法：
    - hex 字符串（必须带 #）："#ff0000"、"#f00"
    - 0—255 数组：[255, 0, 0]（任一通道大于 1 即按 0—255 量程处理）
    - 0—1 数组：[1.0, 0.0, 0.0]
    无法识别时返回 default。
    """
    if isinstance(value, str):
        raw = value.strip()
        if not raw.startswith("#"):
            return list(default)
        raw = raw[1:]
        if len(raw) == 3:
            raw = "".join(char * 2 for char in raw)
        if len(raw) != 6:
            return list(default)
        try:
            channels = [int(raw[index:index + 2], 16) for index in (0, 2, 4)]
        except ValueError:
            return list(default)
        return [channel / 255.0 for channel in channels]
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            channels = [float(channel) for channel in value[:3]]
        except (TypeError, ValueError):
            return list(default)
        if max(channels) > 1.0:
            channels = [max(0.0, min(255.0, channel)) / 255.0 for channel in channels]
        else:
            channels = [max(0.0, min(1.0, channel)) for channel in channels]
        return channels
    return list(default)


def _preview_color(value: object, default: str = "#ffffff") -> str:
    fallback = _normalize_color(default, default=(1.0, 1.0, 1.0))
    channels = _normalize_color(value, default=fallback)
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in channels)


def template_cover_preview(template_json: DraftTemplateJson) -> DraftTemplateJson:
    """提取模板 JSON 的封面图层，供前端按真实配置绘制预览。"""
    draft_config = template_json.get("draft") or {}
    cover = template_json.get("cover") or {}
    width = max(1, int(cover.get("width") or draft_config.get("width") or 1080))
    height = max(1, int(cover.get("height") or draft_config.get("height") or 1920))
    tracks = {
        str(track.get("name") or ""): track.get("setting") or {}
        for track in template_json.get("tracks") or []
        if isinstance(track, dict)
    }
    preview_layers: list[DraftTemplateJson] = []

    for layer in cover.get("layers") or []:
        if not isinstance(layer, dict) or layer.get("enabled", True) is False:
            continue
        layer_type = str(layer.get("type") or "").strip()
        setting: DraftTemplateJson = dict(layer)
        followed_track = str(layer.get("follow") or "").strip()
        if followed_track and followed_track in tracks:
            setting.update(tracks[followed_track])
        elif layer.get("follow_style"):
            style_track = tracks.get(str(layer.get("follow_style"))) or {}
            setting.update(style_track)

        transform_x = float(setting.get("transform_x", 0.0))
        transform_y = float(setting.get("transform_y", 0.0))
        normalized_x = transform_x / width if abs(transform_x) > 1.0 else transform_x
        normalized_y = transform_y / height if abs(transform_y) > 1.0 else transform_y
        item: DraftTemplateJson = {
            "name": str(layer.get("name") or ""),
            "type": layer_type,
            "x": normalized_x,
            "y": normalized_y,
            "scale_x": float(setting.get("scale_x", 1.0)),
            "scale_y": float(setting.get("scale_y", 1.0)),
            "opacity": float(setting.get("opacity", 1.0)),
        }
        if layer_type == "image":
            source = setting.get("source") or {}
            source_type = str(source.get("type") or "") if isinstance(source, dict) else ""
            item["fit"] = str(setting.get("fit") or "contain")
            item["source_type"] = source_type
            item["source_url"] = (
                _preview_asset_url(source.get("path"))
                if isinstance(source, dict) and source_type == "local_image"
                else ""
            )
        elif layer_type == "text":
            content = layer.get("content") or setting.get("content") or {}
            content_type = str(content.get("type") or "") if isinstance(content, dict) else ""
            text = str(content.get("text") or "") if isinstance(content, dict) else ""
            if content_type == "script_title":
                text = "示例文案标题"
            elif content_type in {"script", "copywriting"}:
                text = "示例文案内容"
            elif content_type == "script_subtitle1":
                text = "示例公历日期"
            elif content_type == "script_subtitle2":
                text = "示例农历日期"
            elif content_type in {"weekday", "date", "lunar_date", "solar_date"}:
                text = _dynamic_date_text(content)
            item.update(
                {
                    "text": text or str(layer.get("name") or "示例文字"),
                    "font": str(setting.get("font") or "Microsoft YaHei"),
                    "size": float(setting.get("size", 40.0)),
                    "color": _preview_color(setting.get("color")),
                    "bold": bool(setting.get("bold", False)),
                    "align": int(setting.get("align", 1)),
                    "auto_wrapping": bool(setting.get("auto_wrapping", True)),
                    "width": float(setting["width"]) if setting.get("width") is not None else None,
                    "max_line_width": float(setting.get("max_line_width", 0.82)),
                    "border_color": _preview_color(
                        (setting.get("border") or {}).get("color"), "#000000"
                    ),
                    "border_width": float((setting.get("border") or {}).get("width", 0.0)),
                }
            )
        preview_layers.append(item)

    return {
        "width": width,
        "height": height,
        "enabled": bool(cover.get("enabled", True)),
        "layers": preview_layers,
    }


def available_template_options() -> list[DraftTemplateJson]:
    """扫描模板目录并返回前端下拉框所需的模板信息。

    加载/校验失败的模板不会被静默丢弃：记录 warning 日志，并作为带
    error 字段的禁用项返回，前端下拉中可直接看到失败原因。
    """
    result: list[DraftTemplateJson] = []
    seen_ids: set[str] = set()
    for directory in _template_dirs():
        for path in sorted(directory.glob("template_*.json")):
            template_value = _template_value(path)
            if template_value in seen_ids:
                continue
            seen_ids.add(template_value)
            material_type = _template_material_type(path)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                validate_template_definition(data)
            except (OSError, json.JSONDecodeError, DraftTemplateJsonError) as exc:
                logger.warning("剪映模板加载失败 %s：%s", path, exc)
                result.append(
                    {
                        "value": template_value,
                        "label": f"{template_value}（加载失败）",
                        "hint": f"模板加载失败：{exc}",
                        "error": str(exc),
                        "disabled": True,
                        "material_type": material_type,
                    }
                )
                continue
            result.append(
                {
                    "value": template_value,
                    "label": str(data.get("label") or template_value),
                    "hint": str(data.get("description") or f"使用{data.get('label') or template_value}生成剪映草稿"),
                    "cover_preview": template_cover_preview(data),
                    "material_type": material_type,
                }
            )
    return sorted(result, key=lambda item: str(item["value"]))


def available_template_ids(material_type: str | None = None) -> list[str]:
    """可实际用于生成的模板 ID，排除加载失败的模板。

    material_type 传 "image"/"video" 时只返回对应目录下的模板。
    """
    options = available_template_options()
    if material_type:
        options = [item for item in options if item.get("material_type") == material_type]
    return [str(item["value"]) for item in options if not item.get("error")]


def validate_template_definition(template_json: DraftTemplateJson) -> None:
    if not isinstance(template_json, dict):
        raise DraftTemplateJsonError("模板必须是 JSON 对象")
    for key in (
        "schema_version",
        "template_id",
        "draft",
        "cover",
        "timeline",
        "tracks",
    ):
        if key not in template_json:
            raise DraftTemplateJsonError(f"模板缺少字段：{key}")
    draft_config = template_json["draft"]
    if not isinstance(draft_config, dict):
        raise DraftTemplateJsonError("draft 必须是对象")
    for key in ("name_prefix", "width", "height", "fps"):
        if key not in draft_config:
            raise DraftTemplateJsonError(f"draft 缺少字段：{key}")
    cover = template_json["cover"]
    if not isinstance(cover, dict):
        raise DraftTemplateJsonError("封面图必须是对象")
    layers = cover.get("layers")
    if not isinstance(layers, list):
        raise DraftTemplateJsonError("封面图.layers 必须是数组")
    layer_names: set[str] = set()
    for layer_index, layer in enumerate(layers, start=1):
        if not isinstance(layer, dict):
            raise DraftTemplateJsonError(
                f"封面图第 {layer_index} 个图层必须是对象"
            )
        layer_name = str(layer.get("name") or "").strip()
        layer_type = str(layer.get("type") or "").strip()
        if not layer_name or layer_name in layer_names:
            raise DraftTemplateJsonError(
                f"封面图第 {layer_index} 个图层名称为空或重复"
            )
        if layer_type not in {"image", "text"}:
            raise DraftTemplateJsonError(
                f"封面图图层 {layer_name} 类型无效：{layer_type}"
            )
        if layer_type == "image":
            follow_name = str(layer.get("follow") or "").strip()
            if not follow_name and not isinstance(layer.get("source"), dict):
                raise DraftTemplateJsonError(
                    f"封面图图片层 {layer_name} 缺少 source 对象或 follow 目标"
                )
            if follow_name:
                followed_track = next(
                    (
                        track
                        for track in template_json["tracks"]
                        if str(track.get("name") or "") == follow_name
                    ),
                    None,
                )
                if followed_track is None:
                    raise DraftTemplateJsonError(
                        f"封面图图片层 {layer_name} 的 follow 目标不存在：{follow_name}"
                    )
                followed_setting = followed_track.get("setting") or {}
                if (
                    followed_track.get("type") != "video"
                    or followed_setting.get("role") != "overlay_image"
                ):
                    raise DraftTemplateJsonError(
                        f"封面图图片层 {layer_name} 只能 follow overlay_image 视频轨道"
                    )
        if layer_type == "text":
            follow_name = str(layer.get("follow") or "").strip()
            follow_style_name = str(layer.get("follow_style") or "").strip()
            if not follow_name and not isinstance(layer.get("content"), dict):
                raise DraftTemplateJsonError(
                    f"封面图文本层 {layer_name} 缺少 content 对象或 follow 目标"
                )
            if follow_name or follow_style_name:
                target_name = follow_name or follow_style_name
                followed_track = next(
                    (
                        track
                        for track in template_json["tracks"]
                        if str(track.get("name") or "") == target_name
                    ),
                    None,
                )
                if followed_track is None:
                    raise DraftTemplateJsonError(
                        f"封面图文本层 {layer_name} 的跟随目标不存在：{target_name}"
                    )
                followed_setting = followed_track.get("setting") or {}
                if followed_track.get("type") != "text":
                    raise DraftTemplateJsonError(
                        f"封面图文本层 {layer_name} 只能跟随文本轨道"
                    )
                if follow_name and followed_setting.get("role") != "overlay_text":
                    raise DraftTemplateJsonError(
                        f"封面图文本层 {layer_name} 的 follow 只能指向 overlay_text 文本轨道"
                    )
        layer_names.add(layer_name)
    tracks = template_json["tracks"]
    if not isinstance(tracks, list) or not tracks:
        raise DraftTemplateJsonError("tracks 必须是非空数组")
    names: set[str] = set()
    for index, track in enumerate(tracks, start=1):
        if not isinstance(track, dict):
            raise DraftTemplateJsonError(f"第 {index} 个轨道必须是对象")
        name = str(track.get("name") or "").strip()
        track_type = str(track.get("type") or "").strip()
        if not name or name in names:
            raise DraftTemplateJsonError(f"第 {index} 个轨道名称为空或重复")
        if track_type not in {"video", "audio", "text", "effect"}:
            raise DraftTemplateJsonError(f"轨道 {name} 类型无效：{track_type}")
        if not isinstance(track.get("setting"), dict):
            raise DraftTemplateJsonError(f"轨道 {name} 缺少 setting 对象")
        names.add(name)
    required = {"main", "voice", "bgm", "copywriting"}
    if not required.issubset(names):
        raise DraftTemplateJsonError("模板必须包含 main、voice、bgm、copywriting 轨道")


def validate_render_json(render_json: DraftTemplateJson) -> None:
    if not isinstance(render_json, dict):
        raise DraftTemplateJsonError("渲染入参必须是 JSON 对象")
    draft_config = render_json.get("draft")
    tracks = render_json.get("tracks")
    if not isinstance(draft_config, dict):
        raise DraftTemplateJsonError("缺少 draft 对象")
    for field_name in ("name", "export_dir", "width", "height", "fps"):
        if field_name not in draft_config:
            raise DraftTemplateJsonError(f"draft 缺少字段：{field_name}")
    if not isinstance(tracks, list) or not tracks:
        raise DraftTemplateJsonError("tracks 必须是非空数组")
    known_names: set[str] = set()
    for track_index, track in enumerate(tracks, start=1):
        if not isinstance(track, dict):
            raise DraftTemplateJsonError(f"第 {track_index} 个轨道必须是对象")
        name = str(track.get("name") or "").strip()
        track_type = str(track.get("type") or "").strip()
        segments = track.get("segments")
        if not name or name in known_names:
            raise DraftTemplateJsonError(f"第 {track_index} 个轨道名称为空或重复")
        if track_type not in {"video", "audio", "text", "effect"}:
            raise DraftTemplateJsonError(f"轨道 {name} 类型无效：{track_type}")
        if not isinstance(segments, list):
            raise DraftTemplateJsonError(f"轨道 {name} 的 segments 必须是数组")
        known_names.add(name)
        for segment_index, segment in enumerate(segments, start=1):
            if not isinstance(segment, dict):
                raise DraftTemplateJsonError(f"轨道 {name} 的第 {segment_index} 个片段必须是对象")
            duration_start = segment.get("duration_start")
            duration_end = segment.get("duration_end")
            if not isinstance(duration_start, int) or duration_start < 0:
                raise DraftTemplateJsonError(
                    f"轨道 {name} 的第 {segment_index} 个片段 duration_start 无效"
                )
            if not isinstance(duration_end, int) or duration_end <= duration_start:
                raise DraftTemplateJsonError(
                    f"轨道 {name} 的第 {segment_index} 个片段 duration_end 无效"
                )


def print_template_json(template_json: DraftTemplateJson) -> None:
    """打印任务最终用于渲染的完整 JSON。"""
    validate_render_json(template_json)
    payload = "[DraftTemplateJSON]\n" + json.dumps(template_json, ensure_ascii=False, indent=2)
    try:
        print(payload, flush=True)
    except UnicodeEncodeError:
        print(payload.encode("unicode_escape").decode("ascii"), flush=True)


def _setting_by_track(template_json: DraftTemplateJson, name: str) -> DraftTemplateJson:
    for track in template_json["tracks"]:
        if track["name"] == name:
            return track["setting"]
    raise DraftTemplateJsonError(f"找不到轨道配置：{name}")


def _runtime_track(template_json: DraftTemplateJson, name: str) -> DraftTemplateJson:
    for track in template_json["tracks"]:
        if track["name"] == name:
            return track
    raise DraftTemplateJsonError(f"找不到运行时轨道：{name}")


def _resolve_cover_tracks(
    resolved: DraftTemplateJson,
    cover: DraftTemplateJson,
    *,
    visual_paths: list[str],
    script_title: str,
    copywriting: str,
    fps: int,
    canvas_width: int,
    canvas_height: int,
) -> None:
    """把封面图层叠加到视频原有第 1 帧，不改变主时间轴时长。"""
    if not bool(cover.get("enabled", False)):
        return
    frame_duration = max(1, round(1_000_000 / max(1, fps)))
    first_line = next(iter(split_lines(copywriting)), "")

    def set_cover_track(track_name: str, track_type: str, segment: DraftTemplateJson) -> None:
        for index, track in enumerate(resolved["tracks"]):
            if track["name"] != track_name:
                continue
            if track["type"] != track_type:
                raise DraftTemplateJsonError(
                    f"封面轨道 {track_name} 类型应为 {track_type}，实际为 {track['type']}"
                )
            track["role"] = "cover"
            track["segments"] = [segment]
            resolved["tracks"].append(resolved["tracks"].pop(index))
            return
        resolved["tracks"].append(
            {
                "name": track_name,
                "type": track_type,
                "role": "cover",
                "segments": [segment],
            }
        )

    for index, layer in enumerate(cover.get("layers") or [], start=1):
        if not bool(layer.get("enabled", True)):
            continue
        layer_type = str(layer.get("type") or "")
        track_name = f"cover_{index:02d}_{layer_type}"
        if layer_type == "image":
            follow_name = str(layer.get("follow") or "").strip()
            followed_segment: DraftTemplateJson = {}
            if follow_name:
                followed_track = next(
                    (
                        track
                        for track in resolved["tracks"]
                        if track.get("name") == follow_name
                        and track.get("type") == "video"
                        and track.get("role") == "overlay_image"
                        and track.get("segments")
                    ),
                    None,
                )
                if followed_track is None:
                    raise DraftTemplateJsonError(
                        f"封面图片层 {layer.get('name')} 无法跟随：找不到主轨装饰图 {follow_name}"
                    )
                followed_segment = dict(followed_track["segments"][0])
            track_setting = next(
                (
                    track.get("setting") or {}
                    for track in resolved["tracks"]
                    if track["name"] == track_name
                ),
                {},
            )
            if followed_segment:
                source_path = str(followed_segment["source"])
                source_start_duration = int(
                    followed_segment.get("source_start_duration", 0)
                )
            else:
                source = track_setting.get("source") or layer.get("source") or {}
                source_type = str(source.get("type") or "")
                source_start_duration = 0
                if source_type == "video_frame":
                    video_index = int(source.get("video_index", 0))
                    if video_index < 0 or video_index >= len(visual_paths):
                        raise DraftTemplateJsonError(
                            f"封面图片层 {layer.get('name')} 的 video_index 越界"
                        )
                    source_path = visual_paths[video_index]
                    source_time = float(source.get("time", 0.0))
                    source_start_duration = _to_us(source_time) if source_time > 0 else 0
                elif source_type == "local_image":
                    raw_path = str(source.get("path") or "").strip()
                    if not raw_path:
                        raise DraftTemplateJsonError(
                            f"封面图片层 {layer.get('name')} 缺少本地图片路径"
                        )
                    image_path = Path(raw_path).expanduser()
                    if not image_path.is_absolute():
                        image_path = BASE_DIR / image_path
                    image_path = image_path.resolve()
                    if not image_path.is_file():
                        raise DraftTemplateJsonError(
                            f"封面图片层 {layer.get('name')} 的图片不存在：{image_path}"
                        )
                    source_path = str(image_path)
                else:
                    raise DraftTemplateJsonError(
                        f"封面图片层 {layer.get('name')} 暂不支持来源：{source_type}"
                    )
            if followed_segment:
                normalized_transform_x = float(followed_segment.get("transform_x", 0.0))
                normalized_transform_y = float(followed_segment.get("transform_y", 0.0))
            else:
                image_transform_x = float(
                    track_setting.get("transform_x", layer.get("transform_x", 0.0))
                )
                image_transform_y = float(
                    track_setting.get("transform_y", layer.get("transform_y", 0.0))
                )
                normalized_transform_x = (
                    image_transform_x / max(1, canvas_width)
                    if abs(image_transform_x) > 1.0
                    else image_transform_x
                )
                normalized_transform_y = (
                    image_transform_y / max(1, canvas_height)
                    if abs(image_transform_y) > 1.0
                    else image_transform_y
                )
            cover_segment: DraftTemplateJson = {
                "source": source_path,
                "duration_start": 0,
                "duration_end": frame_duration,
                "source_start_duration": source_start_duration,
                "volume": 0.0,
                "scale_x": float(
                    followed_segment.get("scale_x", 1.0)
                    if followed_segment
                    else track_setting.get("scale_x", layer.get("scale_x", 1.0))
                ),
                "scale_y": float(
                    followed_segment.get("scale_y", 1.0)
                    if followed_segment
                    else track_setting.get("scale_y", layer.get("scale_y", 1.0))
                ),
                "transform_x": normalized_transform_x,
                "transform_y": normalized_transform_y,
                "opacity": float(
                    followed_segment.get("opacity", 1.0)
                    if followed_segment
                    else track_setting.get("opacity", layer.get("opacity", 1.0))
                ),
            }
            followed_intro = followed_segment.get("intro") if followed_segment else None
            if followed_intro and layer.get("intro", True) is not False:
                cover_segment["intro"] = {
                    "type": str(followed_intro.get("type") or "渐显"),
                    "duration_us": min(
                        frame_duration,
                        int(followed_intro.get("duration_us", frame_duration)),
                    ),
                }
            set_cover_track(track_name, "video", cover_segment)
            continue

        follow_name = str(layer.get("follow") or "").strip()
        follow_style_name = str(layer.get("follow_style") or "").strip()
        followed_text_segment: DraftTemplateJson = {}
        target_name = follow_name or follow_style_name
        if target_name:
            followed_track = next(
                (
                    track
                    for track in resolved["tracks"]
                    if track.get("name") == target_name
                    and track.get("type") == "text"
                    and track.get("segments")
                ),
                None,
            )
            if followed_track is None:
                raise DraftTemplateJsonError(
                    f"封面文本层 {layer.get('name')} 无法跟随：找不到主轨文字 {target_name}"
                )
            followed_text_segment = dict(followed_track["segments"][0])
        if follow_name:
            text = str(followed_text_segment.get("text") or "")
        else:
            content = layer.get("content") or {}
            content_type = str(content.get("type") or "")
            if content_type == "script_title":
                text = script_title
            elif content_type == "script_first_line":
                text = first_line
            elif content_type == "text":
                text = str(content.get("text") or "")
            else:
                raise DraftTemplateJsonError(
                    f"封面文本层 {layer.get('name')} 内容类型无效：{content_type}"
                )
        if not text.strip():
            continue
        if followed_text_segment:
            cover_text_segment = {
                "text": text.strip(),
                "duration_start": 0,
                "duration_end": frame_duration,
                "font": str(followed_text_segment.get("font") or "文轩体"),
                "style": dict(followed_text_segment.get("style") or {}),
            }
            followed_intro = followed_text_segment.get("intro")
            if followed_intro and layer.get("intro", True) is not False:
                cover_text_segment["intro"] = {
                    "type": str(followed_intro.get("type") or "渐显"),
                    "duration_us": min(
                        frame_duration,
                        int(followed_intro.get("duration_us", frame_duration)),
                    ),
                }
        else:
            transform_x = float(layer.get("transform_x", 0.0))
            transform_y = float(layer.get("transform_y", 0.0))
            transform_x_px = (
                transform_x * canvas_width if abs(transform_x) <= 1.0 else transform_x
            )
            transform_y_px = (
                transform_y * canvas_height if abs(transform_y) <= 1.0 else transform_y
            )
            cover_text_segment = {
                "text": text.strip(),
                "duration_start": 0,
                "duration_end": frame_duration,
                "font": str(layer.get("font") or "文轩体"),
                "style": {
                    "size": float(layer.get("size", 7.0)),
                    "color": _normalize_color(layer.get("color")),
                    "border": dict(layer.get("border") or {}),
                    "bold": bool(layer.get("bold", False)),
                    "align": int(layer.get("align", 1)),
                    "transform_x": transform_x_px,
                    "transform_y": transform_y_px,
                    "auto_wrapping": bool(layer.get("auto_wrapping", True)),
                    "max_line_width": float(layer.get("max_line_width", 0.82)),
                    "alpha": float(layer.get("opacity", 1.0)),
                },
            }
        set_cover_track(track_name, "text", cover_text_segment)

    effect_roles = {
        "border_effect": (BORDER_EFFECTS, "封面边框特效池", "动感荧光"),
        "gold_effect": (GOLD_EFFECTS, "封面金粉特效池", "金粉"),
    }
    for effect_index, effect_setting in enumerate(
        cover.get("effects") or [], start=1
    ):
        if not bool(effect_setting.get("enabled", True)):
            continue
        effect_role = str(effect_setting.get("role") or "")
        if effect_role not in effect_roles:
            raise DraftTemplateJsonError(f"封面画面特效角色无效：{effect_role}")
        resource_pool, pool_name, default_effect = effect_roles[effect_role]
        requested_type = str(effect_setting.get("type") or default_effect)
        if requested_type == "follow":
            followed_track = next(
                (
                    track
                    for track in resolved["tracks"]
                    if track.get("role") == effect_role
                    and track.get("type") == "effect"
                    and track.get("segments")
                ),
                None,
            )
            if followed_track is None:
                raise DraftTemplateJsonError(
                    f"封面特效 {effect_setting.get('name')} 无法跟随：找不到主轨 {effect_role}"
                )
            effect_name = str(followed_track["segments"][0].get("effect") or "")
            if not effect_name:
                raise DraftTemplateJsonError(
                    f"封面特效 {effect_setting.get('name')} 无法跟随：主轨特效为空"
                )
        else:
            effect_name = resolve_random_resource(
                requested_type,
                resource_pool,
                pool_name,
            )
        track_name = str(effect_setting.get("name") or f"cover_effect_{effect_index:02d}")
        set_cover_track(
            track_name,
            "effect",
            {
                "effect": effect_name,
                "duration_start": 0,
                "duration_end": frame_duration,
                "params": list(effect_setting.get("params") or []),
            },
        )

    return


def _build_looped_gif(
    source: Path,
    output: Path,
    *,
    duration_us: int,
    source_duration_us: int,
    is_cancelled: CancelCb = None,
) -> Path:
    """将 GIF 循环预合成为目标时长，供草稿作为单片段引用。"""
    output.parent.mkdir(parents=True, exist_ok=True)
    loop_count = max(1, math.ceil(duration_us / max(1, source_duration_us)))
    duration_seconds = duration_us / 1_000_000
    code, log = run_ffmpeg(
        [
            "-stream_loop",
            str(loop_count - 1),
            "-i",
            str(source),
            "-t",
            f"{duration_seconds:.6f}",
            "-filter_complex",
            "[0:v]split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a",
            "-loop",
            "0",
            str(output),
        ],
        is_cancelled=is_cancelled,
    )
    if code == -9:
        raise InterruptedError("已取消")
    if code != 0 or not output.is_file():
        raise RuntimeError(f"循环合成 GIF 失败：{source.name}\n{log[-1200:]}")
    return output.resolve()


def resolve_template_json(
    template_json: DraftTemplateJson,
    *,
    videos: list[str],
    bgms: list[str],
    scripts: list[str],
    export_dir: str,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> DraftTemplateJson:
    """根据纯 JSON 模板和任务素材计算最终图层时间轴 JSON。"""
    validate_template_definition(template_json)
    try:
        import pyJianYingDraft as draft
    except ImportError as exc:
        raise RuntimeError("缺少依赖 pyJianYingDraft，请执行：pip install pyJianYingDraft") from exc

    script_ref = scripts[0] if scripts else ""
    from api.services.content_db import is_content_video_ai_ref

    is_ai_video = is_content_video_ai_ref(script_ref)
    visual_paths = [str(Path(path).resolve()) for path in videos if path and Path(path).is_file()]
    if not visual_paths:
        if is_ai_video:
            raise ValueError(
                "该文案的视频素材尚未生成，请先完成各段视频生成（tmp/content_video_ai_output/{id}/video/N.mp4）。"
            )
        raise ValueError("请至少勾选一个存在的「视频素材」。")
    # AI 视频主轨素材与文案段落一一对应，必须保持顺序；普通模板沿用随机打乱
    if not is_ai_video:
        random.shuffle(visual_paths)
    out_root = Path(export_dir).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    if cancelled(is_cancelled):
        raise InterruptedError("已取消")

    report(on_progress, 8.0, "正在根据 JSON 模板计算时间轴…")
    draft_config = template_json["draft"]
    timeline = template_json["timeline"]
    fallback_durations = list(timeline.get("fallback_segment_durations") or [4.0, 4.0])
    while len(fallback_durations) < 2:
        fallback_durations.append(fallback_durations[-1] if fallback_durations else 4.0)
    src_a = visual_paths[0]
    src_b = visual_paths[1] if len(visual_paths) > 1 else src_a
    dur_a = max(1.0, min(float(fallback_durations[0]), _clip_duration(src_a, fallback_durations[0])))
    dur_b = max(1.0, min(float(fallback_durations[1]), _clip_duration(src_b, fallback_durations[1])))
    prefix = _safe_name(str(draft_config.get("name_prefix") or "Viya草稿"))
    stem = _safe_name(Path(src_a).stem)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    draft_name = f"{prefix}_{stem}_{stamp}"

    resolved: DraftTemplateJson = {
        "schema_version": int(template_json["schema_version"]),
        "template_id": str(template_json["template_id"]),
        "draft": {
            "name": draft_name,
            "export_dir": str(out_root),
            "width": int(draft_config["width"]),
            "height": int(draft_config["height"]),
            "fps": int(draft_config["fps"]),
        },
        "cover": json.loads(json.dumps(template_json["cover"])),
        "tracks": [
            {
                "name": track["name"],
                "type": track["type"],
                "setting": json.loads(json.dumps(track["setting"])),
                "segments": [],
            }
            for track in template_json["tracks"]
        ],
    }
    main_track = _runtime_track(resolved, "main")
    voice_track = _runtime_track(resolved, "voice")
    bgm_track = _runtime_track(resolved, "bgm")
    text_track = _runtime_track(resolved, "copywriting")
    main_setting = dict(_setting_by_track(template_json, "main"))
    intro_setting = dict(main_setting.get("intro") or {})
    transition_setting = dict(main_setting.get("transition") or {})
    requested_intro = str(intro_setting.get("type") or "渐显")
    if is_custom_pip_intro(requested_intro):
        intro_setting["type"] = resolve_random_resource(
            requested_intro,
            PIP_INTRO_EFFECTS,
            "画中画进场特效池",
        )
    else:
        intro_setting["type"] = resolve_random_resource(
            requested_intro,
            INTRO_EFFECTS,
            "入场特效池",
        )
    transition_setting["type"] = str(transition_setting.get("type") or "叠化")
    if transition_setting["type"].lower() not in {"none", "null"}:
        transition_setting["type"] = resolve_random_resource(
            transition_setting["type"],
            TRANSITIONS,
            "转场池",
        )
    main_setting["intro"] = intro_setting
    main_setting["transition"] = transition_setting
    voice_setting = _setting_by_track(template_json, "voice")
    selected_speaker = resolve_template_speaker(
        str(voice_setting.get("speaker") or "01.云健 男声（默认）")
    )
    voice_setting = dict(voice_setting)
    voice_setting["speaker"] = str(selected_speaker["label"])
    voice_setting["speaker_voice"] = str(selected_speaker["voice"])
    voice_track["speaker"] = voice_setting["speaker"]
    voice_track["speaker_voice"] = voice_setting["speaker_voice"]
    bgm_setting = _setting_by_track(template_json, "bgm")
    text_setting = dict(_setting_by_track(template_json, "copywriting"))
    text_setting["font"] = resolve_random_resource(
        str(text_setting.get("font") or "文轩体"),
        FONTS,
        "字体池",
    )
    text_intro_setting = dict(text_setting.get("intro") or {})
    text_setting["intro"] = text_intro_setting

    script_ref = scripts[0] if scripts else ""
    if is_ai_video:
        script_title, copywriting, script_subtitle1, script_subtitle2 = _read_ai_script(script_ref)
    else:
        script_title, copywriting = _read_script_title_content(script_ref)
        script_subtitle1, script_subtitle2 = _read_script_subtitles(script_ref)
        if not copywriting and script_ref:
            copywriting = _read_copywriting(script_ref)
    if script_title:
        draft_name = f"{prefix}_{_safe_name(script_title)}_{stamp}"
        resolved["draft"]["name"] = draft_name
    subtitle_lines = split_lines(copywriting) if timeline.get("subtitle_split") == "lines" else ([copywriting] if copywriting else [])
    visual_slices = split_visual_slices(copywriting) if timeline.get("visual_split") == "blank_lines" else ([copywriting] if copywriting else [])
    subtitle_ranges: list[tuple[str, int, int]] = []
    total_duration_us = _to_us(dur_a + dur_b)

    use_pip_intro = is_custom_pip_intro(str(intro_setting.get("type") or ""))
    pip_effect = get_pip_effect(str(intro_setting.get("type") or "")) if use_pip_intro else None
    pip_track = ensure_pip_page_track(resolved) if use_pip_intro else None
    pip_intro_us = _to_us(intro_setting.get("duration", 1.2)) if use_pip_intro else 0
    previous_picture: Optional[str] = None

    if not subtitle_lines:
        dur_a_us = _to_us(dur_a)
        dur_b_us = _to_us(dur_b)
        intro = main_setting.get("intro") or {}
        transition = main_setting.get("transition") or {}
        if use_pip_intro and pip_effect is not None and pip_track is not None:
            for source_path, start_us, end_us in (
                (src_a, 0, dur_a_us),
                (src_b, dur_a_us, dur_a_us + dur_b_us),
            ):
                hold, pip_segment, settled = build_switch_segments(
                    source_path,
                    start_us,
                    end_us - start_us,
                    previous_picture,
                    main_setting,
                    pip_effect,
                    pip_intro_us,
                    apply_settled_motion=_apply_photo_motion,
                )
                if hold:
                    main_track["segments"].append(hold)
                pip_track["segments"].append(pip_segment)
                if settled:
                    main_track["segments"].append(settled)
                previous_picture = source_path
        else:
            first: DraftTemplateJson = {
                "source": src_a,
                "duration_start": 0,
                "duration_end": dur_a_us,
                "source_start_duration": 0,
                "volume": float(main_setting.get("volume", 0.0)),
                "scale_x": float(main_setting.get("scale_x", 1.0)),
                "scale_y": float(main_setting.get("scale_y", 1.0)),
            }
            if intro:
                first["intro"] = {"type": intro.get("type", "渐显"), "duration_us": _to_us(intro.get("duration", 1.0))}
            if transition:
                first["transition_to_next"] = {"type": transition.get("type", "叠化"), "duration_us": _to_us(transition.get("duration", 1.0))}
            second: DraftTemplateJson = {
                "source": src_b,
                "duration_start": dur_a_us,
                "duration_end": dur_a_us + dur_b_us,
                "source_start_duration": 0,
                "volume": float(main_setting.get("volume", 0.0)),
                "scale_x": float(main_setting.get("scale_x", 1.0)),
                "scale_y": float(main_setting.get("scale_y", 1.0)),
            }
            _apply_photo_motion(first)
            _apply_photo_motion(second)
            main_track["segments"] = [first, second]
    else:
        report(on_progress, 35.0, f"正在分段生成配音（共 {len(subtitle_lines)} 段）…")
        voice_root = BASE_DIR / "tmp" / "draft_voiceovers" / draft_name
        voice_root.mkdir(parents=True, exist_ok=True)
        try:
            voice_cursor_us = 0
            retry_count = max(1, int(voice_setting.get("retry_count", 3)))
            interval = max(0.0, float(voice_setting.get("request_interval", 0.5)))
            for index, subtitle in enumerate(subtitle_lines, start=1):
                if cancelled(is_cancelled):
                    raise InterruptedError("已取消")
                voice_path = voice_root / f"{index:03d}.mp3"
                last_error: Optional[Exception] = None
                duration_us = 0
                for attempt in range(1, retry_count + 1):
                    report(on_progress, 35.0 + 25.0 * index / len(subtitle_lines), f"正在生成第 {index}/{len(subtitle_lines)} 段配音" + (f"（第 {attempt} 次尝试）" if attempt > 1 else "…"))
                    try:
                        voice_path.unlink(missing_ok=True)
                        synthesize_speech(
                            subtitle,
                            voice_path,
                            speaker=str(voice_setting.get("speaker") or "01.云健 男声（默认）"),
                            speech_rate=int(voice_setting.get("speech_rate", 0)),
                            pitch=int(voice_setting.get("pitch", 0)),
                            apply_volume=False,
                        )
                        duration_us = int(draft.AudioMaterial(str(voice_path.resolve())).duration)
                        if duration_us <= 0:
                            raise RuntimeError("生成的音频无有效时长")
                        last_error = None
                        break
                    except Exception as exc:
                        last_error = exc
                        if attempt < retry_count:
                            time.sleep(float(attempt))
                if last_error is not None:
                    preview = subtitle[:40] + ("…" if len(subtitle) > 40 else "")
                    raise RuntimeError(f"第 {index}/{len(subtitle_lines)} 段配音连续重试 {retry_count} 次失败；文本：{preview}；错误：{last_error}")

                voice_track["segments"].append({
                    "source": str(voice_path.resolve()),
                    "duration_start": voice_cursor_us,
                    "duration_end": voice_cursor_us + duration_us,
                    "source_start_duration": 0,
                    "volume": _audio_volume(voice_setting),
                    "volume_db": float(voice_setting.get("volume_db", 0.0)),
                })
                subtitle_ranges.append((subtitle, voice_cursor_us, voice_cursor_us + duration_us))
                text_intro = dict(text_setting.get("intro") or {})
                if text_intro:
                    text_intro["type"] = resolve_random_resource(
                        str(text_intro.get("type") or "渐显"),
                        TEXT_INTRO_EFFECTS,
                        "文字入场特效池",
                    )
                    text_intro["duration_us"] = min(
                        duration_us,
                        _to_us(text_intro.get("duration", 0.5)),
                    )
                text_segment: DraftTemplateJson = {
                    "text": SOFT_BREAK_RE.sub("\n", render_inline_subtitle_breaks(subtitle)),
                    "duration_start": voice_cursor_us,
                    "duration_end": voice_cursor_us + duration_us,
                    "font": str(text_setting.get("font") or "文轩体"),
                    "style": {
                        "size": float(text_setting.get("size", 7.0)),
                        "color": _normalize_color(text_setting.get("color")),
                        "border": dict(text_setting.get("border") or {}),
                        "bold": bool(text_setting.get("bold", True)),
                        "align": int(text_setting.get("align", 1)),
                        "transform_y": float(text_setting.get("transform_y", 0.0)),
                        "auto_wrapping": bool(text_setting.get("auto_wrapping", True)),
                        "max_line_width": float(text_setting.get("max_line_width", 0.82)),
                    },
                }
                if text_intro and int(text_intro.get("duration_us", 0)) > 0:
                    text_segment["intro"] = {
                        "type": text_intro["type"],
                        "duration_us": int(text_intro["duration_us"]),
                    }
                text_track["segments"].append(text_segment)
                voice_cursor_us += duration_us
                if index < len(subtitle_lines) and interval:
                    time.sleep(interval)

            total_duration_us = voice_cursor_us
            report(on_progress, 64.0, f"计算 {len(visual_slices)} 段画面时间轴…")
            line_offset = 0
            visual_cursor_us = 0
            for slice_index, visual_slice in enumerate(visual_slices):
                slice_line_count = len(split_lines(visual_slice))
                if slice_line_count <= 0:
                    continue
                range_end_index = min(len(subtitle_ranges) - 1, line_offset + slice_line_count - 1)
                remaining_us = max(1, subtitle_ranges[range_end_index][2] - visual_cursor_us)
                source_path = visual_paths[slice_index % len(visual_paths)]
                source_duration_us = int(draft.VideoMaterial(source_path).duration)
                if source_duration_us <= 0:
                    raise RuntimeError(f"第 {slice_index + 1} 段画面素材无有效时长：{source_path}")
                first_chunk = True
                while remaining_us > 0:
                    chunk_us = min(remaining_us, source_duration_us)
                    if (
                        use_pip_intro
                        and first_chunk
                        and pip_effect is not None
                        and pip_track is not None
                    ):
                        hold, pip_segment, settled = build_switch_segments(
                            source_path,
                            visual_cursor_us,
                            chunk_us,
                            previous_picture,
                            main_setting,
                            pip_effect,
                            pip_intro_us,
                            apply_settled_motion=_apply_photo_motion,
                        )
                        if hold:
                            main_track["segments"].append(hold)
                        pip_track["segments"].append(pip_segment)
                        if settled:
                            main_track["segments"].append(settled)
                        previous_picture = source_path
                    else:
                        segment: DraftTemplateJson = {
                            "source": source_path,
                            "duration_start": visual_cursor_us,
                            "duration_end": visual_cursor_us + chunk_us,
                            "source_start_duration": 0,
                            "volume": float(main_setting.get("volume", 0.0)),
                            "scale_x": float(main_setting.get("scale_x", 1.0)),
                            "scale_y": float(main_setting.get("scale_y", 1.0)),
                        }
                        intro = main_setting.get("intro") or {}
                        transition = main_setting.get("transition") or {}
                        trans_type = str(transition.get("type") or "")
                        if not use_pip_intro and not main_track["segments"] and intro:
                            segment["intro"] = {"type": intro.get("type", "渐显"), "duration_us": _to_us(intro.get("duration", 1.0))}
                        if (
                            not use_pip_intro
                            and first_chunk
                            and main_track["segments"]
                            and trans_type
                            and trans_type.lower() not in {"none", "null"}
                        ):
                            main_track["segments"][-1]["transition_to_next"] = {"type": trans_type or "叠化", "duration_us": _to_us(transition.get("duration", 1.0))}
                        _apply_photo_motion(segment)
                        main_track["segments"].append(segment)
                    visual_cursor_us += chunk_us
                    remaining_us -= chunk_us
                    first_chunk = False
                line_offset += slice_line_count
        except Exception:
            shutil.rmtree(voice_root, ignore_errors=True)
            raise

    for overlay_text_track in resolved["tracks"]:
        overlay_text_setting = overlay_text_track.get("setting") or {}
        if overlay_text_setting.get("role") != "overlay_text":
            continue
        if overlay_text_track.get("type") != "text":
            raise DraftTemplateJsonError(
                f"叠加文字轨道 {overlay_text_track.get('name')} 必须是 text 类型"
            )
        content = overlay_text_setting.get("content") or {}
        content_type = str(content.get("type") or "")
        if content_type == "text":
            overlay_text = str(content.get("text") or "")
        elif content_type == "script_title":
            overlay_text = script_title
        elif content_type == "script_first_line":
            overlay_text = next(iter(split_lines(copywriting)), "")
        elif content_type == "script_subtitle1":
            overlay_text = script_subtitle1
        elif content_type == "script_subtitle2":
            overlay_text = script_subtitle2
        elif content_type in {"weekday", "date", "lunar_date", "solar_date"}:
            overlay_text = _dynamic_date_text(content)
        else:
            raise DraftTemplateJsonError(
                f"叠加文字轨道 {overlay_text_track.get('name')} 内容类型无效：{content_type}"
            )
        if not overlay_text.strip():
            continue
        overlay_text_track["role"] = "overlay_text"
        overlay_text_track["segments"] = [
            {
                "text": overlay_text.strip(),
                "duration_start": 0,
                "duration_end": total_duration_us,
                "font": str(overlay_text_setting.get("font") or "文轩体"),
                "style": {
                    "size": float(overlay_text_setting.get("size", 36.0)),
                    "color": _normalize_color(overlay_text_setting.get("color")),
                    "border": dict(overlay_text_setting.get("border") or {}),
                    "bold": bool(overlay_text_setting.get("bold", True)),
                    "align": int(overlay_text_setting.get("align", 1)),
                    "transform_x": float(
                        overlay_text_setting.get("transform_x", 0.0)
                    ),
                    "transform_y": float(
                        overlay_text_setting.get("transform_y", 0.0)
                    ),
                    "auto_wrapping": bool(
                        overlay_text_setting.get("auto_wrapping", False)
                    ),
                    "max_line_width": float(
                        overlay_text_setting.get("max_line_width", 0.82)
                    ),
                    "width": float(overlay_text_setting["width"])
                    if overlay_text_setting.get("width") is not None
                    else None,
                    "alpha": float(overlay_text_setting.get("opacity", 1.0)),
                },
            }
        ]

    for overlay_track in resolved["tracks"]:
        overlay_setting = overlay_track.get("setting") or {}
        if overlay_setting.get("role") != "overlay_image":
            continue
        if overlay_track.get("type") != "video":
            raise DraftTemplateJsonError(
                f"叠加图片轨道 {overlay_track.get('name')} 必须是 video 类型"
            )
        source = overlay_setting.get("source") or {}
        if str(source.get("type") or "") != "local_image":
            raise DraftTemplateJsonError(
                f"叠加图片轨道 {overlay_track.get('name')} 仅支持 local_image"
            )
        raw_path = str(source.get("path") or "").strip()
        image_path = Path(raw_path).expanduser()
        if not image_path.is_absolute():
            image_path = BASE_DIR / image_path
        image_path = image_path.resolve()
        if not image_path.is_file():
            raise DraftTemplateJsonError(
                f"叠加图片轨道 {overlay_track.get('name')} 的图片不存在：{image_path}"
            )
        transform_x = float(overlay_setting.get("transform_x", 0.0))
        transform_y = float(overlay_setting.get("transform_y", 0.0))
        normalized_transform_x = (
            transform_x / max(1, int(draft_config["width"]))
            if abs(transform_x) > 1.0
            else transform_x
        )
        normalized_transform_y = (
            transform_y / max(1, int(draft_config["height"]))
            if abs(transform_y) > 1.0
            else transform_y
        )
        material_duration_us = int(draft.VideoMaterial(str(image_path)).duration)
        if material_duration_us <= 0:
            raise DraftTemplateJsonError(
                f"叠加图片轨道 {overlay_track.get('name')} 的素材无有效时长"
            )
        overlay_source = image_path
        if image_path.suffix.lower() == ".gif" and material_duration_us < total_duration_us:
            report(
                on_progress,
                66.0,
                f"正在循环合成装饰 GIF：{overlay_track.get('name')}…",
            )
            overlay_root = BASE_DIR / "tmp" / "draft_overlays" / draft_name
            overlay_source = _build_looped_gif(
                image_path,
                overlay_root / f"{_safe_name(str(overlay_track.get('name')))}.gif",
                duration_us=total_duration_us,
                source_duration_us=material_duration_us,
                is_cancelled=is_cancelled,
            )
        overlay_intro = dict(overlay_setting.get("intro") or {})
        if overlay_intro:
            overlay_intro["type"] = resolve_random_resource(
                str(overlay_intro.get("type") or "渐显"),
                INTRO_EFFECTS,
                "装饰图入场特效池",
            )
            overlay_intro["duration_us"] = min(
                total_duration_us,
                _to_us(overlay_intro.get("duration", 0.8)),
            )
        overlay_segment: DraftTemplateJson = {
            "source": str(overlay_source),
            "duration_start": 0,
            "duration_end": total_duration_us,
            "source_start_duration": 0,
            "volume": 0.0,
            "scale_x": float(overlay_setting.get("scale_x", 1.0)),
            "scale_y": float(overlay_setting.get("scale_y", 1.0)),
            "transform_x": normalized_transform_x,
            "transform_y": normalized_transform_y,
            "opacity": float(overlay_setting.get("opacity", 1.0)),
        }
        if overlay_intro and int(overlay_intro.get("duration_us", 0)) > 0:
            overlay_segment["intro"] = {
                "type": overlay_intro["type"],
                "duration_us": int(overlay_intro["duration_us"]),
            }
        overlay_track["role"] = "overlay_image"
        overlay_track["segments"] = [overlay_segment]

    effect_roles = {
        "border_effect": (BORDER_EFFECTS, "边框特效池", "动感荧光"),
        "gold_effect": (GOLD_EFFECTS, "金粉特效池", "金粉"),
    }
    for effect_track in resolved["tracks"]:
        effect_setting = effect_track.get("setting") or {}
        effect_role = str(effect_setting.get("role") or "")
        if effect_role not in effect_roles:
            continue
        if effect_track.get("type") != "effect":
            raise DraftTemplateJsonError(
                f"画面特效轨道 {effect_track.get('name')} 必须是 effect 类型"
            )
        resource_pool, pool_name, default_effect = effect_roles[effect_role]
        effect_name = resolve_random_resource(
            str(effect_setting.get("type") or default_effect),
            resource_pool,
            pool_name,
        )
        effect_track["role"] = effect_role
        effect_track["segments"] = [
            {
                "effect": effect_name,
                "duration_start": 0,
                "duration_end": total_duration_us,
                "params": list(effect_setting.get("params") or []),
            }
        ]

    bgm_files = [str(Path(path).resolve()) for path in bgms if path and Path(path).is_file()]
    if bgm_files:
        bgm_path = random.choice(bgm_files) if bgm_setting.get("selection") == "random" else bgm_files[0]
        bgm_duration_us = _to_us(probe_duration_seconds(bgm_path) or total_duration_us / 1_000_000)
        bgm_track["segments"].append({
            "source": bgm_path,
            "duration_start": 0,
            "duration_end": min(total_duration_us, bgm_duration_us),
            "source_start_duration": 0,
            "volume": _audio_volume(bgm_setting, -10.5),
            "volume_db": float(bgm_setting.get("volume_db", -10.5)),
        })

    _resolve_cover_tracks(
        resolved,
        resolved["cover"],
        visual_paths=visual_paths,
        script_title=script_title,
        copywriting=copywriting,
        fps=int(draft_config["fps"]),
        canvas_width=int(draft_config["width"]),
        canvas_height=int(draft_config["height"]),
    )
    resolved["duration_us"] = total_duration_us
    validate_render_json(resolved)
    return resolved


def _enum_member(enum_type, name: str):
    requested = (name or "").strip()
    if not requested:
        return None
    member = getattr(enum_type, requested, None)
    if member is not None:
        return member
    normalized = requested.lower().replace(" ", "").replace("_", "")
    for item in enum_type:
        titles = {
            str(getattr(item, "name", "") or ""),
            str(getattr(getattr(item, "value", None), "title", "") or ""),
            str(getattr(getattr(item, "value", None), "name", "") or ""),
        }
        if requested in titles:
            return item
        if any(
            title.lower().replace(" ", "").replace("_", "") == normalized
            for title in titles
            if title
        ):
            return item
    from_name = getattr(enum_type, "from_name", None)
    if callable(from_name):
        try:
            return from_name(requested)
        except (ValueError, AttributeError):
            return None
    return None


def _pick_intro(name: str):
    from pyJianYingDraft import IntroType

    return _enum_member(IntroType, name) or _enum_member(IntroType, "渐显")


def _pick_text_intro(name: str):
    from pyJianYingDraft import TextIntro

    return _enum_member(TextIntro, name) or _enum_member(TextIntro, "渐显")


def _pick_transition(name: str):
    from pyJianYingDraft import TransitionType

    return _enum_member(TransitionType, name) or _enum_member(TransitionType, "叠化")


def _segment_timerange(data: DraftTemplateJson) -> tuple[int, int]:
    start = int(data["duration_start"])
    end = int(data["duration_end"])
    return start, end - start


def _random_photo_motion() -> DraftTemplateJson:
    """生成适合静态图片的低强度、全片段随机运镜关键帧。"""
    zoom = random.uniform(1.06, 1.12)
    drift = random.uniform(0.018, 0.035)
    motions = [
        {"name": "slow_zoom_in", "start": {"scale": 1.0}, "end": {"scale": zoom}},
        {"name": "slow_zoom_out", "start": {"scale": zoom}, "end": {"scale": 1.0}},
        {
            "name": "pan_left_to_right",
            "start": {"scale": zoom, "x": -drift},
            "end": {"scale": zoom, "x": drift},
        },
        {
            "name": "pan_right_to_left",
            "start": {"scale": zoom, "x": drift},
            "end": {"scale": zoom, "x": -drift},
        },
        {
            "name": "pan_down_to_up",
            "start": {"scale": zoom, "y": -drift},
            "end": {"scale": zoom, "y": drift},
        },
        {
            "name": "diagonal_drift",
            "start": {"scale": zoom, "x": -drift, "y": -drift * 0.65},
            "end": {"scale": zoom, "x": drift, "y": drift * 0.65},
        },
    ]
    return random.choice(motions)


def _apply_photo_motion(data: DraftTemplateJson) -> None:
    source = Path(str(data.get("source") or ""))
    if source.suffix.lower() not in PHOTO_EXTENSIONS:
        return
    data["continuous_motion"] = _random_photo_motion()


def _add_video_segment(draft, script, track_name: str, data: DraftTemplateJson) -> None:
    from pyJianYingDraft import ClipSettings

    material = draft.VideoMaterial(str(data["source"]))
    duration_start, duration = _segment_timerange(data)
    segment = draft.VideoSegment(
        material,
        draft.Timerange(duration_start, duration),
        source_timerange=draft.Timerange(
            int(data.get("source_start_duration", 0)), duration
        ),
        volume=float(data.get("volume", 0.0)),
        clip_settings=ClipSettings(
            alpha=float(data.get("opacity", 1.0)),
            scale_x=float(data.get("scale_x", 1.0)),
            scale_y=float(data.get("scale_y", 1.0)),
            transform_x=float(data.get("transform_x", 0.0)),
            transform_y=float(data.get("transform_y", 0.0)),
            rotation=float(data.get("rotation", 0.0)),
        ),
    )
    pip_applied = apply_pip_motion(segment, data, duration)
    if not pip_applied and data.get("intro"):
        intro = _pick_intro(str(data["intro"].get("type") or "渐显"))
        if intro is not None:
            segment.add_animation(intro, duration=f"{data['intro']['duration_us'] / 1_000_000:.3f}s")
    motion = data.get("continuous_motion") or {}
    if motion and not pip_applied:
        from pyJianYingDraft import KeyframeProperty

        start_values = motion.get("start") or {}
        end_values = motion.get("end") or {}
        keyframe_properties = {
            "scale": KeyframeProperty.uniform_scale,
            "x": KeyframeProperty.position_x,
            "y": KeyframeProperty.position_y,
            "rotation": KeyframeProperty.rotation,
        }
        for value_name, keyframe_property in keyframe_properties.items():
            if value_name not in start_values and value_name not in end_values:
                continue
            start_value = float(start_values.get(value_name, end_values.get(value_name, 0.0)))
            end_value = float(end_values.get(value_name, start_value))
            segment.add_keyframe(keyframe_property, 0, start_value)
            segment.add_keyframe(keyframe_property, duration, end_value)
    if data.get("transition_to_next"):
        trans_type = str(data["transition_to_next"].get("type") or "")
        if trans_type.lower() not in {"", "none", "null"}:
            transition = _pick_transition(trans_type or "叠化")
            if transition is not None:
                segment.add_transition(transition, duration=f"{data['transition_to_next']['duration_us'] / 1_000_000:.3f}s")
    script.add_segment(segment, track_name)


def _add_audio_segment(draft, script, track_name: str, data: DraftTemplateJson) -> None:
    material = draft.AudioMaterial(str(data["source"]))
    duration_start, requested_duration = _segment_timerange(data)
    duration = min(requested_duration, int(material.duration))
    segment = draft.AudioSegment(
        material,
        draft.Timerange(duration_start, duration),
        source_timerange=draft.Timerange(int(data.get("source_start_duration", 0)), duration),
        volume=float(data.get("volume", 1.0)),
    )
    if data.get("fade_in_us") or data.get("fade_out_us"):
        segment.add_fade(f"{int(data.get('fade_in_us', 0)) / 1_000_000:.3f}s", f"{int(data.get('fade_out_us', 0)) / 1_000_000:.3f}s")
    script.add_segment(segment, track_name)


def _add_effect_segment(draft, script, track_name: str, data: DraftTemplateJson) -> None:
    effect = _enum_member(
        draft.VideoSceneEffectType,
        str(data.get("effect") or "简约边框"),
    )
    if effect is None:
        raise DraftTemplateJsonError(f"找不到画面特效：{data.get('effect')}")
    duration_start, duration = _segment_timerange(data)
    params = list(data.get("params") or [])
    segment = draft.EffectSegment(
        effect,
        draft.Timerange(duration_start, duration),
        params=params or None,
    )
    script.add_segment(segment, track_name)
    material = script.materials
    if segment.effect_inst not in material.video_effects:
        material.video_effects.append(segment.effect_inst)


def _add_text_segment(
    draft,
    script,
    track_name: str,
    data: DraftTemplateJson,
    canvas_width: int,
    canvas_height: int,
) -> None:
    from pyJianYingDraft import (
        ClipSettings,
        FontType,
        TextBorder,
        TextSegment,
        TextStyle,
    )

    style = data.get("style") or {}
    border_data = style.get("border") or {}
    font = getattr(FontType, str(data.get("font") or "文轩体"), None) or list(FontType)[0]
    duration_start, duration = _segment_timerange(data)
    transform_x_px = float(style.get("transform_x", 0.0))
    transform_y_px = float(style.get("transform_y", 0.0))
    transform_x = transform_x_px / max(1, int(canvas_width))
    transform_y = transform_y_px / max(1, int(canvas_height))
    if style.get("width") is not None:
        line_max_width = max(0.05, min(1.0, float(style["width"]) / max(1, int(canvas_width))))
    else:
        line_max_width = float(style.get("max_line_width", 0.82))
    segment = TextSegment(
        str(data.get("text") or ""),
        draft.Timerange(duration_start, duration),
        font=font,
        clip_settings=ClipSettings(
            alpha=float(style.get("alpha", 1.0)),
            transform_x=transform_x,
            transform_y=transform_y,
        ),
        border=TextBorder(
            color=tuple(_normalize_color(border_data.get("color"), default=(0.0, 0.0, 0.0))),
            alpha=float(border_data.get("alpha", 1.0)),
            width=float(border_data.get("width", 40.0)),
        )
        if border_data
        else None,
        style=TextStyle(
            size=float(style.get("size", 7.0)),
            color=tuple(_normalize_color(style.get("color"))),
            alpha=float(style.get("alpha", 1.0)),
            bold=bool(style.get("bold", True)),
            align=int(style.get("align", 1)),
            auto_wrapping=bool(style.get("auto_wrapping", True)),
            max_line_width=line_max_width,
        ),
    )
    if data.get("intro"):
        intro = _pick_text_intro(str(data["intro"].get("type") or "渐显"))
        intro_duration_us = min(
            duration,
            int(data["intro"].get("duration_us", 500_000)),
        )
        if intro is not None and intro_duration_us > 0:
            segment.add_animation(
                intro,
                duration=f"{intro_duration_us / 1_000_000:.3f}s",
            )
    script.add_segment(segment, track_name)
    material = script.materials
    if segment.speed not in material.speeds:
        material.speeds.append(segment.speed)
    return segment


def _force_apply_text_widths(content_path: Path, material_ids: set[str]) -> int:
    """保存后把显式配置 width 的文本素材强制套用排版盒宽度。

    pyJianYingDraft 硬编码 force_apply_line_max_width=False，真实剪映会忽略
    line_max_width；将其置为 True 后，"占满整行后右对齐" 等排版才能生效。
    """
    if not material_ids or not content_path.is_file():
        return 0
    with open(content_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    texts = (data.get("materials") or {}).get("texts") or []
    changed = 0
    for text_material in texts:
        if text_material.get("id") in material_ids:
            text_material["force_apply_line_max_width"] = True
            changed += 1
    if changed:
        with open(content_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    return changed


def render_template_json(
    render_json: DraftTemplateJson,
    *,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> DraftBuildResult:
    """根据解析完成的时间轴 JSON 渲染剪映草稿。"""
    try:
        import pyJianYingDraft as draft
    except ImportError:
        return DraftBuildResult(ok=False, message="缺少依赖 pyJianYingDraft，请执行：pip install pyJianYingDraft")
    try:
        validate_render_json(render_json)
        config = render_json["draft"]
        out_root = Path(str(config["export_dir"])).expanduser().resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        draft_name = str(config["name"])
        if cancelled(is_cancelled):
            return DraftBuildResult(ok=False, cancelled=True, message="已取消")
        report(on_progress, 70.0, "按模板 JSON 创建草稿…")
        script = draft.DraftFolder(str(out_root)).create_draft(
            draft_name,
            int(config["width"]),
            int(config["height"]),
            fps=int(config["fps"]),
            allow_replace=True,
        )
        type_map = {
            "video": draft.TrackType.video,
            "audio": draft.TrackType.audio,
            "text": draft.TrackType.text,
            "effect": draft.TrackType.effect,
        }
        script.append_tracks([draft.TrackSpec(type_map[track["type"]], track["name"]) for track in render_json["tracks"]])
        total = sum(len(track["segments"]) for track in render_json["tracks"])
        rendered = 0
        forced_width_material_ids: set[str] = set()
        for track in render_json["tracks"]:
            for segment in track["segments"]:
                if cancelled(is_cancelled):
                    shutil.rmtree(out_root / draft_name, ignore_errors=True)
                    return DraftBuildResult(ok=False, cancelled=True, message="已取消")
                if track["type"] == "video":
                    _add_video_segment(draft, script, track["name"], segment)
                elif track["type"] == "audio":
                    _add_audio_segment(draft, script, track["name"], segment)
                elif track["type"] == "effect":
                    _add_effect_segment(draft, script, track["name"], segment)
                else:
                    text_segment = _add_text_segment(
                        draft,
                        script,
                        track["name"],
                        segment,
                        int(config["width"]),
                        int(config["height"]),
                    )
                    if (segment.get("style") or {}).get("width") is not None:
                        forced_width_material_ids.add(text_segment.material_id)
                rendered += 1
                report(on_progress, 70.0 + 20.0 * rendered / max(1, total), f"渲染 JSON 时间轴 {rendered}/{total}…")
        report(on_progress, 92.0, "保存草稿…")
        script.save()
        forced_count = _force_apply_text_widths(
            out_root / draft_name / "draft_content.json",
            forced_width_material_ids,
        )
        if forced_count:
            logging.getLogger(__name__).info(
                "已对 %s 个文本素材强制套用排版盒宽度（%s）",
                forced_count,
                draft_name,
            )
        draft_path = str((out_root / draft_name).resolve())
        report(on_progress, 100.0, f"草稿已生成：{draft_name}")
        return DraftBuildResult(ok=True, draft_path=draft_path, draft_name=draft_name, message=f"剪映草稿已生成：{draft_name}\n路径：{draft_path}\n请在剪映中打开该草稿目录。")
    except Exception as exc:
        return DraftBuildResult(ok=False, message=f"按模板 JSON 渲染失败：{exc}")


def build_from_template(
    template_json: DraftTemplateJson,
    *,
    videos: list[str],
    bgms: list[str],
    scripts: list[str],
    export_dir: str,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> DraftBuildResult:
    """解析纯 JSON 模板、打印最终 JSON，并完成渲染。"""
    try:
        render_json = resolve_template_json(
            template_json,
            videos=videos,
            bgms=bgms,
            scripts=scripts,
            export_dir=export_dir,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )
    except InterruptedError:
        return DraftBuildResult(ok=False, cancelled=True, message="已取消")
    except Exception as exc:
        return DraftBuildResult(ok=False, message=f"解析模板 JSON 失败：{exc}")
    print_template_json(render_json)
    return render_template_json(render_json, on_progress=on_progress, is_cancelled=is_cancelled)
