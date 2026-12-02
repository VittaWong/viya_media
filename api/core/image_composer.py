"""批量作图引擎：选中图片 + 模板文本层导出 PNG/JPG/GIF。"""

from __future__ import annotations

import io
import random
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from api.core.models import (
    ImageComposeRequest,
    ImageComposeResult,
    ImageEditSetting,
    ImageTextLayer,
)

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageEnhance = None  # type: ignore
    ImageFilter = None  # type: ignore
    ImageFont = None  # type: ignore
    ImageOps = None  # type: ignore


ProgressCb = Optional[Callable[[float, str], None]]
CancelCb = Optional[Callable[[], bool]]

# GIF 动画参数
_GIF_FPS = 10
_BLINK_HALF_FRAMES = 5  # 约 0.5s 显/隐
_TYPE_HOLD_FRAMES = 8
_TYPE_CHAR_FRAMES = 2
_GIF_MAX_FRAMES = 60
_GIF_DURATION_MS = 100  # 每帧时长

# 滤镜预设：名称 -> 处理
_FILTER_PRESETS = ("warm", "cool", "fade", "contrast", "soft")


def _require_pillow() -> None:
    if Image is None:
        raise RuntimeError("未安装 Pillow，请执行：pip install Pillow")


def _normalize_text_position(value: str | None) -> str:
    raw = str(value or "bottom").strip().lower()
    aliases = {
        "顶部": "top",
        "上": "top",
        "top": "top",
        "居中": "center",
        "中": "center",
        "center": "center",
        "底部": "bottom",
        "下": "bottom",
        "bottom": "bottom",
    }
    return aliases.get(raw, "bottom")


def _hex_to_rgb(
    color: str, default: tuple[int, int, int] = (255, 255, 255)
) -> tuple[int, int, int]:
    s = (color or "").strip()
    if s.startswith("#") and len(s) == 7:
        try:
            return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
        except ValueError:
            return default
    return default


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(c))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _dedup_on(setting: ImageEditSetting, name: str) -> bool:
    return bool(getattr(setting, name, True))


def _jitter_color(color: str, rng: random.Random, amp: int = 12) -> str:
    r, g, b = _hex_to_rgb(color, (255, 255, 255))
    return _rgb_to_hex(
        (
            r + rng.randint(-amp, amp),
            g + rng.randint(-amp, amp),
            b + rng.randint(-amp, amp),
        )
    )


def _apply_layer_dedup(
    layer: ImageTextLayer,
    setting: ImageEditSetting,
    rng: random.Random,
) -> ImageTextLayer:
    """按去重开关对单层文本参数做小幅抖动（返回新层，不改原对象）。"""
    font_size = int(layer.font_size or 36)
    stroke_size = int(layer.stroke_size or 0)
    margin_x = int(layer.margin_x or 0)
    margin_y = int(layer.margin_y or 0)
    offset_bottom = int(getattr(layer, "offset_bottom", 50) or 0)
    offset_center = int(getattr(layer, "offset_center", 0) or 0)
    max_chars = int(layer.max_chars_per_line or 12)
    font_color = layer.font_color or "#FFFFFF"
    stroke_color = layer.stroke_color or "#000000"
    font_family = layer.font_family or "STKaiti"
    letter_spacing = float(getattr(layer, "letter_spacing", 0) or 0)
    shadow_dx = int(getattr(layer, "shadow_dx", 0) or 0)
    shadow_dy = int(getattr(layer, "shadow_dy", 0) or 0)
    shadow_alpha = int(getattr(layer, "shadow_alpha", 0) or 0)

    if _dedup_on(setting, "dedup_font_size"):
        font_size = max(8, font_size + rng.randint(-4, 4))
    if _dedup_on(setting, "dedup_stroke"):
        stroke_size = max(0, stroke_size + rng.randint(-1, 1))
    if _dedup_on(setting, "dedup_margin"):
        margin_x = max(0, margin_x + rng.randint(-8, 8))
        margin_y = max(0, margin_y + rng.randint(-10, 10))
        offset_bottom = max(0, offset_bottom + rng.randint(-10, 10))
        offset_center += rng.randint(-10, 10)
    if _dedup_on(setting, "dedup_max_chars"):
        max_chars = max(1, max_chars + rng.randint(-1, 1))
    if _dedup_on(setting, "dedup_color"):
        font_color = _jitter_color(font_color, rng, amp=14)
    if _dedup_on(setting, "dedup_stroke_color"):
        stroke_color = _jitter_color(stroke_color, rng, amp=10)
    if _dedup_on(setting, "dedup_letter_spacing"):
        letter_spacing = rng.uniform(-0.8, 2.2)
    if _dedup_on(setting, "dedup_text_shadow"):
        shadow_dx = rng.randint(-3, 4)
        shadow_dy = rng.randint(1, 5)
        shadow_alpha = rng.randint(60, 140)
    return ImageTextLayer(
        name=layer.name,
        sample_mode=layer.sample_mode,
        sample_text=layer.sample_text,
        font_family=font_family,
        font_size=font_size,
        font_color=font_color,
        stroke_size=stroke_size,
        stroke_color=stroke_color,
        text_position=_normalize_text_position(layer.text_position),
        text_align=layer.text_align,
        margin_x=margin_x,
        margin_y=margin_y,
        offset_bottom=offset_bottom,
        offset_center=offset_center,
        max_chars_per_line=max_chars,
        bold=layer.bold,
        italic=layer.italic,
        effect=layer.effect,
        letter_spacing=letter_spacing,
        shadow_dx=shadow_dx,
        shadow_dy=shadow_dy,
        shadow_alpha=shadow_alpha,
        text_tilt=0.0,
    )


def _dedup_line_spacing(setting: ImageEditSetting, rng: random.Random) -> float:
    base = max(1.0, float(setting.line_spacing or 1.35))
    if not _dedup_on(setting, "dedup_line_spacing"):
        return base
    return max(1.0, min(2.0, base * (1.0 + rng.uniform(-0.05, 0.05))))


def _wrap_text(text: str, max_chars: int) -> list[str]:
    """按字数与换行拆成多行。"""
    max_chars = max(1, int(max_chars or 14))
    lines: list[str] = []
    for para in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        s = para.strip()
        if not s:
            continue
        while len(s) > max_chars:
            lines.append(s[:max_chars])
            s = s[max_chars:]
        if s:
            lines.append(s)
    return lines or [""]


def resolve_layer_text(
    layer: ImageTextLayer,
    *,
    rng: random.Random | None = None,
    used: set[str] | None = None,
    force_unique: bool = False,
) -> str:
    """按 plain/random 解析本层文案；可选同批尽量不重复。"""
    fallback = (layer.name or "").strip() or "文本"
    mode = (layer.sample_mode or "plain").lower()
    raw = layer.sample_text or ""
    if mode == "random":
        items = [
            ln.strip()
            for ln in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if ln.strip()
        ]
        if not items:
            return fallback
        if force_unique and used is not None and rng is not None:
            unused = [it for it in items if it not in used]
            pool = unused or items
            text = rng.choice(pool)
            used.add(text)
            return text
        if rng is not None:
            text = rng.choice(items)
            if used is not None:
                used.add(text)
            return text
        return random.choice(items)
    return raw.strip() or fallback


def _load_font(family: str, size: int, *, bold: bool = False, italic: bool = False):
    """尽量按字体名加载；失败则回退系统常见中文字体。"""
    _require_pillow()
    size = max(8, int(size))
    candidates: list[str] = []
    name = (family or "").strip()
    if name:
        candidates.append(name)
        for stem in (name, name.replace(" ", "")):
            candidates.append(stem + ".ttf")
            candidates.append(stem + ".ttc")
            if bold:
                candidates.append(stem + "bd.ttf")
                candidates.append(stem + "bd.ttc")

    windir = Path(r"C:\Windows\Fonts")
    fallbacks = [
        "msyhbd.ttc" if bold else "msyh.ttc",
        "msyh.ttc",
        "simhei.ttf",
        "simsun.ttc",
        "simkai.ttf",
        "STKAITI.TTF",
        "arial.ttf",
    ]
    for fb in fallbacks:
        candidates.append(str(windir / fb))

    font = None
    for item in candidates:
        p = Path(item)
        if not p.is_file() and windir.is_dir():
            guess = windir / item
            if guess.is_file():
                p = guess
        try:
            if p.is_file():
                font = ImageFont.truetype(str(p), size=size)
                break
        except OSError:
            continue
        try:
            font = ImageFont.truetype(item, size=size)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    return font


def _fit_background(
    src: Image.Image,
    width: int,
    height: int,
    fit_mode: str,
    bg_color: str,
    *,
    crop_jitter: tuple[float, float] | None = None,
) -> Image.Image:
    """将底图适配到目标画布。crop_jitter 为 cover 时焦点偏移比例 (-1~1)。"""
    canvas = Image.new("RGB", (width, height), _hex_to_rgb(bg_color, (0, 0, 0)))
    img = api.convert("RGB")
    mode = (fit_mode or "cover").lower()

    if mode == "stretch":
        canvas.paste(img.resize((width, height), Image.Resampling.LANCZOS), (0, 0))
        return canvas

    sw, sh = img.size
    if sw <= 0 or sh <= 0:
        return canvas

    if mode == "contain":
        scale = min(width / sw, height / sh)
        nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        x = (width - nw) // 2
        y = (height - nh) // 2
        if crop_jitter is not None:
            jx, jy = crop_jitter
            x += int((width - nw) * 0.15 * jx)
            y += int((height - nh) * 0.15 * jy)
        canvas.paste(resized, (x, y))
        return canvas

    # cover：裁切铺满
    scale = max(width / sw, height / sh)
    nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    max_x = max(0, nw - width)
    max_y = max(0, nh - height)
    x = max_x // 2
    y = max_y // 2
    if crop_jitter is not None and (max_x > 0 or max_y > 0):
        jx, jy = crop_jitter
        x = max(0, min(max_x, int(max_x * (0.5 + 0.35 * jx))))
        y = max(0, min(max_y, int(max_y * (0.5 + 0.35 * jy))))
    cropped = resized.crop((x, y, x + width, y + height))
    return cropped


def _apply_filter_preset(
    img: Image.Image, preset: str, rng: random.Random
) -> Image.Image:
    """应用命名滤镜预设，拉开 HSV / 色调分布。"""
    if ImageEnhance is None:
        return img
    p = (preset or "").lower()
    out = img.convert("RGB")
    if p == "warm":
        r, g, b = out.split()
        r = r.point(lambda v: max(0, min(255, int(v * 1.06 + 6))))
        b = b.point(lambda v: max(0, min(255, int(v * 0.94))))
        out = Image.merge("RGB", (r, g, b))
        out = ImageEnhance.Color(out).enhance(1.05 + rng.uniform(-0.02, 0.03))
    elif p == "cool":
        r, g, b = out.split()
        r = r.point(lambda v: max(0, min(255, int(v * 0.95))))
        b = b.point(lambda v: max(0, min(255, int(v * 1.06 + 4))))
        out = Image.merge("RGB", (r, g, b))
        out = ImageEnhance.Color(out).enhance(1.02 + rng.uniform(-0.02, 0.03))
    elif p == "fade":
        out = ImageEnhance.Contrast(out).enhance(0.88 + rng.uniform(-0.03, 0.03))
        out = ImageEnhance.Brightness(out).enhance(1.04 + rng.uniform(-0.02, 0.02))
        out = ImageEnhance.Color(out).enhance(0.85 + rng.uniform(-0.04, 0.04))
    elif p == "contrast":
        out = ImageEnhance.Contrast(out).enhance(1.12 + rng.uniform(-0.03, 0.04))
        out = ImageEnhance.Sharpness(out).enhance(1.08 + rng.uniform(-0.04, 0.04))
    elif p == "soft":
        if ImageFilter is not None:
            out = out.filter(ImageFilter.GaussianBlur(radius=0.55))
        out = ImageEnhance.Brightness(out).enhance(1.03 + rng.uniform(-0.02, 0.02))
        out = ImageEnhance.Color(out).enhance(0.95 + rng.uniform(-0.03, 0.03))
    return out


def _shift_hue(img: Image.Image, degrees: float) -> Image.Image:
    """HSV 色相旋转（degrees，约 ±180 内）。"""
    if abs(degrees) < 0.01:
        return img
    hsv = img.convert("HSV")
    h, s, v = hsv.split()
    # Pillow HSV：H 为 0～255 对应 0～360°
    delta = int(round(degrees / 360.0 * 255.0)) % 256
    if delta == 0:
        return img
    h = h.point(lambda p, d=delta: (p + d) % 256)
    return Image.merge("HSV", (h, s, v)).convert("RGB")


def _apply_scale_dedup(img: Image.Image, rng: random.Random) -> Image.Image:
    """缩放微抖：略放大/缩小后中心裁回原尺寸。"""
    w, h = img.size
    # 0.96～1.06，避免过大变形
    factor = rng.uniform(0.96, 1.06)
    if abs(factor - 1.0) < 0.008:
        factor = 1.0 + rng.choice((-1, 1)) * rng.uniform(0.015, 0.04)
    nw = max(1, int(round(w * factor)))
    nh = max(1, int(round(h * factor)))
    scaled = img.resize((nw, nh), Image.Resampling.LANCZOS)
    if nw >= w and nh >= h:
        left = max(0, (nw - w) // 2 + rng.randint(-2, 2))
        top = max(0, (nh - h) // 2 + rng.randint(-2, 2))
        left = min(left, max(0, nw - w))
        top = min(top, max(0, nh - h))
        return scaled.crop((left, top, left + w, top + h))
    # 缩小：居中贴回
    canvas = Image.new("RGB", (w, h), (0, 0, 0))
    ox = (w - nw) // 2
    oy = (h - nh) // 2
    canvas.paste(scaled, (ox, oy))
    # 边缘用邻接像素轻微填充，减少黑边
    if ox > 0 or oy > 0:
        # 简单：再 cover 一次到原尺寸
        return scaled.resize((w, h), Image.Resampling.LANCZOS)
    return canvas


def _apply_bg_dedup(
    canvas: Image.Image,
    setting: ImageEditSetting,
    rng: random.Random,
) -> Image.Image:
    """底图类去重：缩放 / 明亮度 / 色相 / 饱和度 / 噪点 / 滤镜等。"""
    img = canvas.convert("RGB")

    if _dedup_on(setting, "dedup_scale"):
        img = _apply_scale_dedup(img, rng)

    # 明亮度（可与对比微抖一起，但以明亮度为主）
    if _dedup_on(setting, "dedup_brightness") and ImageEnhance is not None:
        img = ImageEnhance.Brightness(img).enhance(1.0 + rng.uniform(-0.10, 0.10))
        # 轻微对比，避免发灰
        if rng.random() < 0.6:
            img = ImageEnhance.Contrast(img).enhance(1.0 + rng.uniform(-0.05, 0.05))

    # 色相（HSV H）
    if _dedup_on(setting, "dedup_hue"):
        img = _shift_hue(img, rng.uniform(-12.0, 12.0))

    # 饱和度
    if _dedup_on(setting, "dedup_saturation") and ImageEnhance is not None:
        img = ImageEnhance.Color(img).enhance(1.0 + rng.uniform(-0.14, 0.14))

    # 兼容旧「色相/饱和综合」开关（在独立项之外再轻量扰动）
    if _dedup_on(setting, "dedup_bg_color_shift") and ImageEnhance is not None:
        if not _dedup_on(setting, "dedup_saturation"):
            img = ImageEnhance.Color(img).enhance(1.0 + rng.uniform(-0.08, 0.08))
        if not _dedup_on(setting, "dedup_hue"):
            r, g, b = img.split()
            shift = rng.randint(-6, 6)
            if shift != 0:
                r = r.point(lambda v, s=shift: max(0, min(255, v + s)))
                b = b.point(lambda v, s=shift: max(0, min(255, v - s // 2)))
                img = Image.merge("RGB", (r, g, b))

    if _dedup_on(setting, "dedup_filter_preset"):
        img = _apply_filter_preset(img, rng.choice(_FILTER_PRESETS), rng)

    if _dedup_on(setting, "dedup_bg_noise"):
        # 细噪点：每 N 像素轻微扰动
        pixels = img.load()
        w, h = img.size
        density = max(1, (w * h) // 8000)
        for _ in range(density * 40):
            x = rng.randint(0, w - 1)
            y = rng.randint(0, h - 1)
            pr, pg, pb = pixels[x, y]
            d = rng.randint(-8, 8)
            pixels[x, y] = (
                max(0, min(255, pr + d)),
                max(0, min(255, pg + d)),
                max(0, min(255, pb + d)),
            )

    if _dedup_on(setting, "dedup_bg_sharpen_blur") and ImageFilter is not None:
        if rng.random() < 0.5:
            img = img.filter(
                ImageFilter.UnsharpMask(radius=1.0, percent=80, threshold=2)
            )
        else:
            img = img.filter(ImageFilter.GaussianBlur(radius=0.45))

    return img


def _apply_decor_dedup(
    canvas: Image.Image,
    setting: ImageEditSetting,
    rng: random.Random,
) -> Image.Image:
    """装饰层：角落色块 / 底部渐变条（弱改高频与边缘结构）。"""
    img = canvas.convert("RGBA")
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    if _dedup_on(setting, "dedup_corner_decor") and rng.random() < 0.85:
        # 随机角落小色块 / 细条
        corner = rng.choice(("tl", "tr", "bl", "br"))
        bw = rng.randint(max(12, w // 28), max(18, w // 14))
        bh = rng.randint(max(10, h // 36), max(16, h // 18))
        alpha = rng.randint(55, 120)
        color = (
            rng.randint(0, 255),
            rng.randint(0, 255),
            rng.randint(0, 255),
            alpha,
        )
        pad = rng.randint(6, 22)
        if corner == "tl":
            box = (pad, pad, pad + bw, pad + bh)
        elif corner == "tr":
            box = (w - pad - bw, pad, w - pad, pad + bh)
        elif corner == "bl":
            box = (pad, h - pad - bh, pad + bw, h - pad)
        else:
            box = (w - pad - bw, h - pad - bh, w - pad, h - pad)
        if rng.random() < 0.5:
            draw.rectangle(box, fill=color)
        else:
            draw.ellipse(box, fill=color)

    if _dedup_on(setting, "dedup_bottom_gradient") and rng.random() < 0.8:
        gh = rng.randint(max(24, h // 12), max(40, h // 7))
        base_alpha = rng.randint(40, 110)
        # 自下而上渐隐的暗色条
        for y in range(gh):
            t = 1.0 - (y / max(1, gh - 1))
            a = int(base_alpha * t * t)
            if a <= 0:
                continue
            yy = h - 1 - y
            draw.line([(0, yy), (w, yy)], fill=(0, 0, 0, a))

    if overlay.getbbox() is None:
        return canvas.convert("RGB")
    out = Image.alpha_composite(img, overlay)
    return out.convert("RGB")


def _apply_geo_dedup(
    canvas: Image.Image,
    setting: ImageEditSetting,
    rng: random.Random,
) -> Image.Image:
    """底图几何去重：随机水平翻转、微旋转（仅底图，不作用于文字）。"""
    img = canvas.convert("RGB")
    w, h = img.size

    # 随机水平翻转：约 50% 概率（文字稍后单独绘制，不会被翻转）
    if (
        _dedup_on(setting, "dedup_mirror")
        and ImageOps is not None
        and rng.random() < 0.5
    ):
        img = ImageOps.mirror(img)

    if _dedup_on(setting, "dedup_micro_rotate"):
        angle = rng.uniform(-1.0, 1.0)
        if abs(angle) >= 0.15:
            # 略放大再旋转裁回，避免黑边
            scale = 1.04
            nw, nh = max(w + 2, int(w * scale)), max(h + 2, int(h * scale))
            enlarged = img.resize((nw, nh), Image.Resampling.LANCZOS)
            rotated = enlarged.rotate(
                angle, resample=Image.Resampling.BICUBIC, expand=False
            )
            left = (nw - w) // 2
            top = (nh - h) // 2
            img = rotated.crop((left, top, left + w, top + h))

    return img


def _apply_resolution_jitter(
    canvas: Image.Image,
    setting: ImageEditSetting,
    rng: random.Random,
) -> Image.Image:
    """底图分辨率微差：在画文字前改画布尺寸，文字按最终尺寸清晰绘制。"""
    if not _dedup_on(setting, "dedup_resolution_jitter"):
        return canvas
    img = canvas.convert("RGB")
    w, h = img.size
    dx = rng.randint(-3, 3)
    dy = rng.randint(-3, 3)
    if dx == 0 and dy == 0:
        dx = rng.choice((-2, -1, 1, 2))
    tw, th = max(64, w + dx), max(64, h + dy)
    # 放大后中心裁 / 缩小后居中 pad
    if tw >= w and th >= h:
        scaled = img.resize(
            (max(w, int(w * 1.01) + abs(dx)), max(h, int(h * 1.01) + abs(dy))),
            Image.Resampling.LANCZOS,
        )
        sw, sh = scaled.size
        left = max(0, (sw - tw) // 2 + rng.randint(-1, 1))
        top = max(0, (sh - th) // 2 + rng.randint(-1, 1))
        left = min(left, max(0, sw - tw))
        top = min(top, max(0, sh - th))
        return scaled.crop((left, top, left + tw, top + th))
    # 缩小：中心裁再 pad 到目标
    cw, ch = min(w, tw), min(h, th)
    left = max(0, (w - cw) // 2)
    top = max(0, (h - ch) // 2)
    cropped = img.crop((left, top, left + cw, top + ch))
    canvas_out = Image.new("RGB", (tw, th), _hex_to_rgb(setting.bg_color, (0, 0, 0)))
    ox = (tw - cw) // 2
    oy = (th - ch) // 2
    canvas_out.paste(cropped, (ox, oy))
    return canvas_out


def _apply_md5_bg_salt(img: Image.Image, rng: random.Random) -> Image.Image:
    """仅在底图四角做 ±1 像素盐，避免动到文字区域。"""
    out = img.convert("RGB").copy()
    pixels = out.load()
    w, h = out.size
    # 仅四角，不随机中心点，防止踩到标题
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    for x, y in corners:
        r, g, b = pixels[x, y]
        pixels[x, y] = (
            max(0, min(255, r + rng.choice((-1, 1)))),
            max(0, min(255, g + rng.choice((-1, 0, 1)))),
            max(0, min(255, b + rng.choice((-1, 1)))),
        )
    return out


_ANIMATED_EFFECTS = ("blink", "type_right")


def resolve_layer_effect(
    effect: str,
    *,
    rng: random.Random | None = None,
) -> str:
    """将 random 解析为具体特效；其它原样返回。"""
    effect = (effect or "none").lower()
    if effect != "random":
        return effect
    if rng is not None:
        return rng.choice(_ANIMATED_EFFECTS)
    return random.choice(_ANIMATED_EFFECTS)


def _visible_text_for_effect(full_text: str, effect: str, frame: int) -> str | None:
    """返回当前帧应显示的文字；None 表示隐藏（闪烁灭）。"""
    effect = resolve_layer_effect(effect)
    if effect == "blink":
        period = _BLINK_HALF_FRAMES * 2
        on = (frame % period) < _BLINK_HALF_FRAMES
        return full_text if on else None
    if effect == "type_right":
        chars = list(full_text)
        n = len(chars)
        if n <= 0:
            return full_text
        # 从 0 字（完全空白）开始逐字键入，再停顿
        type_frames = n * _TYPE_CHAR_FRAMES
        cycle = type_frames + _TYPE_HOLD_FRAMES
        t = frame % cycle
        if t >= type_frames:
            shown = n
        else:
            shown = min(n, t // _TYPE_CHAR_FRAMES)
        return "".join(chars[:shown])
    return full_text


def _type_right_line_plan(
    layout_lines: list[str], visible: str
) -> list[tuple[str, str]]:
    remaining = len(visible or "")
    plan: list[tuple[str, str]] = []
    for full_line in layout_lines:
        if remaining <= 0:
            plan.append((full_line, ""))
            continue
        take = min(len(full_line), remaining)
        plan.append((full_line, full_line[:take]))
        remaining -= take
    return plan


def _measure_text_width(
    draw,
    text: str,
    font,
    stroke_w: int,
    letter_spacing: float,
) -> int:
    if not text:
        return 0
    if abs(letter_spacing) < 0.05:
        tb = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_w)
        return max(0, tb[2] - tb[0])
    total = 0
    chars = list(text)
    for i, ch in enumerate(chars):
        tb = draw.textbbox((0, 0), ch, font=font, stroke_width=stroke_w)
        total += max(0, tb[2] - tb[0])
        if i < len(chars) - 1:
            total += letter_spacing
    return max(0, int(round(total)))


def _draw_text_with_spacing(
    draw,
    xy: tuple[float, float],
    text: str,
    *,
    font,
    fill,
    stroke_w: int,
    stroke,
    letter_spacing: float,
) -> None:
    x, y = xy
    if abs(letter_spacing) < 0.05:
        draw.text(
            (x, y),
            text,
            font=font,
            fill=fill,
            stroke_width=stroke_w,
            stroke_fill=stroke,
        )
        return
    cx = float(x)
    for i, ch in enumerate(text):
        draw.text(
            (cx, y),
            ch,
            font=font,
            fill=fill,
            stroke_width=stroke_w,
            stroke_fill=stroke,
        )
        tb = draw.textbbox((0, 0), ch, font=font, stroke_width=stroke_w)
        cx += max(0, tb[2] - tb[0])
        if i < len(text) - 1:
            cx += letter_spacing


def _draw_layer(
    canvas: Image.Image,
    layer: ImageTextLayer,
    text: str,
    *,
    frame: int = 0,
    apply_effect: bool = False,
    line_spacing: float = 1.35,
    resolved_effect: str | None = None,
) -> None:
    """在画布上绘制单层文本（支持字距 / 阴影）。"""
    if apply_effect:
        effect = (
            resolved_effect or resolve_layer_effect(layer.effect or "none")
        ).lower()
    else:
        effect = "none"
    visible = _visible_text_for_effect(text, effect, frame)
    if visible is None:
        return

    letter_spacing = float(getattr(layer, "letter_spacing", 0) or 0)
    shadow_dx = int(getattr(layer, "shadow_dx", 0) or 0)
    shadow_dy = int(getattr(layer, "shadow_dy", 0) or 0)
    shadow_alpha = int(getattr(layer, "shadow_alpha", 0) or 0)
    use_overlay = shadow_alpha > 0

    # 阴影画到透明层再合成，避免破坏底图像素模式
    if use_overlay:
        layer_img = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer_img)
    else:
        layer_img = None
        draw = ImageDraw.Draw(canvas)

    font = _load_font(
        layer.font_family,
        layer.font_size,
        bold=bool(layer.bold),
        italic=bool(layer.italic),
    )
    fill = _hex_to_rgb(layer.font_color, (255, 255, 255))
    stroke = _hex_to_rgb(layer.stroke_color, (0, 0, 0))
    stroke_w = max(0, int(layer.stroke_size or 0))
    margin_x = max(0, int(layer.margin_x or 0))
    margin_y = max(0, int(layer.margin_y or 0))
    offset_bottom = max(0, int(getattr(layer, "offset_bottom", 50) or 0))
    offset_center = int(getattr(layer, "offset_center", 0) or 0)
    max_chars = max(1, int(layer.max_chars_per_line or 12))
    spacing = max(1.0, float(line_spacing or 1.35))

    layout_lines = _wrap_text(text, max_chars)
    if effect == "type_right":
        draw_plan = _type_right_line_plan(layout_lines, visible)
    else:
        draw_lines = _wrap_text(visible, max_chars)
        draw_plan = [(line, line) for line in draw_lines]
        layout_lines = draw_lines or layout_lines

    sample = "字Hg"
    bbox = draw.textbbox((0, 0), sample, font=font, stroke_width=stroke_w)
    line_h = max(1, bbox[3] - bbox[1])
    step = int(line_h * spacing)
    total_h = step * max(0, len(layout_lines) - 1) + line_h if layout_lines else line_h

    w, h = canvas.size
    pos = _normalize_text_position(layer.text_position)
    if pos == "top":
        y0 = margin_y
    elif pos == "center":
        y0 = max(0, (h - total_h) // 2 + offset_center)
    else:
        y0 = max(0, h - offset_bottom - total_h)

    align = (layer.text_align or "center").lower()
    fill_draw = (*fill, 255) if use_overlay else fill
    stroke_draw = (*stroke, 255) if use_overlay else stroke
    shadow_fill = (0, 0, 0, max(0, min(255, shadow_alpha)))

    y = y0
    for full_line, draw_line in draw_plan:
        if not draw_line:
            y += step
            continue
        measure = full_line if effect == "type_right" else draw_line
        tw = _measure_text_width(draw, measure, font, stroke_w, letter_spacing)
        if align == "left":
            x = margin_x
        elif align == "right":
            x = max(margin_x, w - margin_x - tw)
        else:
            x = max(0, (w - tw) // 2)

        if shadow_alpha > 0 and (shadow_dx or shadow_dy):
            _draw_text_with_spacing(
                draw,
                (x + shadow_dx, y + shadow_dy),
                draw_line,
                font=font,
                fill=shadow_fill if use_overlay else (20, 20, 20),
                stroke_w=0,
                stroke=stroke_draw,
                letter_spacing=letter_spacing,
            )
        _draw_text_with_spacing(
            draw,
            (x, y),
            draw_line,
            font=font,
            fill=fill_draw,
            stroke_w=stroke_w,
            stroke=stroke_draw,
            letter_spacing=letter_spacing,
        )
        y += step

    if use_overlay and layer_img is not None:
        base = canvas if canvas.mode == "RGBA" else canvas.convert("RGBA")
        composed = Image.alpha_composite(base, layer_img)
        if canvas.mode == "RGBA":
            canvas.paste(composed)
        else:
            canvas.paste(composed.convert("RGB"))


def _prepare_base(
    bg_path: Optional[str],
    setting: ImageEditSetting,
    *,
    rng: random.Random | None = None,
) -> Image.Image:
    width = max(64, int(setting.width or 500))
    height = max(64, int(setting.height or 500))
    crop_jitter = None
    if rng is not None and _dedup_on(setting, "dedup_crop"):
        crop_jitter = (rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0))

    if bg_path and Path(bg_path).is_file():
        with Image.open(bg_path) as src:
            canvas = _fit_background(
                src,
                width,
                height,
                setting.fit_mode,
                setting.bg_color,
                crop_jitter=crop_jitter,
            )
    else:
        canvas = Image.new(
            "RGB",
            (width, height),
            _hex_to_rgb(setting.bg_color, (0, 0, 0)),
        )

    if rng is not None:
        canvas = _apply_bg_dedup(canvas, setting, rng)
    return canvas


def _gif_frame_count(
    layers: list[ImageTextLayer],
    texts: list[str],
    resolved_effects: list[str] | None = None,
) -> int:
    """根据各层特效估算 GIF 总帧数。"""
    max_frames = 1
    for i, (layer, text) in enumerate(zip(layers, texts)):
        if resolved_effects and i < len(resolved_effects):
            effect = resolved_effects[i]
        else:
            effect = resolve_layer_effect(layer.effect or "none")
        if effect == "blink":
            max_frames = max(max_frames, _BLINK_HALF_FRAMES * 2)
        elif effect == "type_right":
            n = max(1, len(text))
            max_frames = max(max_frames, n * _TYPE_CHAR_FRAMES + _TYPE_HOLD_FRAMES)
        elif effect == "random":
            # 按两种特效的较大周期预留帧数
            n = max(1, len(text))
            max_frames = max(
                max_frames,
                _BLINK_HALF_FRAMES * 2,
                n * _TYPE_CHAR_FRAMES + _TYPE_HOLD_FRAMES,
            )
    return min(_GIF_MAX_FRAMES, max(1, max_frames))


def _has_gif_effect(layers: list[ImageTextLayer]) -> bool:
    for layer in layers:
        if (layer.effect or "none").lower() in ("blink", "type_right", "random"):
            return True
    return False


def _build_export_exif(rng: random.Random) -> bytes | None:
    """构造差异化 EXIF（软件标记 + 时间戳微差）；失败则返回 None。"""
    try:
        import piexif  # type: ignore
    except Exception:
        piexif = None  # type: ignore

    if piexif is not None:
        try:
            now = datetime.now()
            # 秒级微差，避免同批完全同一时间戳
            ts = (now.replace(microsecond=0)).strftime("%Y:%m:%d %H:%M:%S")
            software = (
                rng.choice(
                    (
                        "ViyaImageLab",
                        "PosterForge",
                        "BatchCanvas",
                        "PixelCraft",
                        "ImageStudio",
                    )
                )
                + f" {rng.randint(1, 9)}.{rng.randint(0, 9)}"
            )
            exif_dict = {
                "0th": {
                    piexif.ImageIFD.Software: software.encode("utf-8"),
                    piexif.ImageIFD.DateTime: ts.encode("utf-8"),
                    piexif.ImageIFD.XResolution: (rng.randint(70, 96), 1),
                    piexif.ImageIFD.YResolution: (rng.randint(70, 96), 1),
                },
                "Exif": {
                    piexif.ExifIFD.DateTimeOriginal: ts.encode("utf-8"),
                },
            }
            return piexif.dump(exif_dict)
        except Exception:
            return None

    # 无 piexif 时：用 Pillow 简易 Exif（部分阅读器可读 Software）
    try:
        exif = Image.Exif()
        # 305 = Software, 306 = DateTime
        exif[305] = rng.choice(("ViyaImageLab", "PosterForge", "BatchCanvas"))
        exif[306] = datetime.now().strftime("%Y:%m:%d %H:%M:%S")
        return exif.tobytes()
    except Exception:
        return None


def _md5_salt_token(rng: random.Random) -> str:
    """每张图唯一盐，写入元数据 / 注释，确保文件 MD5 不同。"""
    return (
        f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        f"-{rng.randint(0, 0xFFFFFFFF):08x}"
        f"-{rng.getrandbits(32):08x}"
    )


def _save_image(
    canvas: Image.Image,
    out_path: Path,
    setting: ImageEditSetting,
    rng: random.Random,
    *,
    fmt: str,
) -> None:
    """保存静态图：质量 / 二次压缩 / 元数据 / MD5 盐。"""
    # 不再对成图像素做盐扰动（文字已画上）；MD5 仅靠元数据 / comment
    img = canvas.convert("RGB")
    strip = _dedup_on(setting, "dedup_strip_exif")
    quality_on = _dedup_on(setting, "dedup_export_quality")
    double_on = _dedup_on(setting, "dedup_double_encode")
    md5_on = _dedup_on(setting, "dedup_md5")
    salt = _md5_salt_token(rng) if md5_on else ""

    exif_bytes = None
    if strip or md5_on:
        # 清除原图 EXIF 后写入差异化标记（无则空 EXIF）
        exif_bytes = _build_export_exif(rng)

    if fmt in ("jpg", "jpeg"):
        quality = 92
        if quality_on:
            quality = max(80, min(96, 92 + rng.randint(-8, 3)))
        subsampling = 0
        if double_on:
            subsampling = rng.choice((0, 1, 2))
        save_kw: dict = {
            "format": "JPEG",
            "quality": quality,
            "optimize": True,
            "subsampling": subsampling,
        }
        if exif_bytes:
            save_kw["exif"] = exif_bytes
        if md5_on and salt:
            # JPEG comment 段，直接改变文件字节
            save_kw["comment"] = salt.encode("utf-8", errors="ignore")

        if double_on:
            # 二次编码：先压到内存再读回，拉开压缩噪声指纹（不再改像素，避免糊字）
            buf = io.BytesIO()
            q1 = max(78, quality - rng.randint(2, 8))
            img.save(
                buf, format="JPEG", quality=q1, optimize=True, subsampling=subsampling
            )
            buf.seek(0)
            with Image.open(buf) as mid:
                mid.convert("RGB").save(out_path, **save_kw)
        else:
            img.save(out_path, **save_kw)
        return

    if fmt == "gif":
        # GIF：像素盐已在 img 上；comment 再拉开文件 MD5
        gif_kw: dict = {"format": "GIF"}
        if md5_on and salt:
            gif_kw["comment"] = salt.encode("utf-8", errors="ignore")
        img.save(out_path, **gif_kw)
        return

    # PNG
    optimize = quality_on or double_on
    compress_level = 6
    if quality_on:
        compress_level = rng.randint(3, 9)
    png_kw: dict = {
        "format": "PNG",
        "optimize": optimize,
        "compress_level": compress_level,
    }
    if strip or md5_on:
        try:
            from PIL.PngImagePlugin import PngInfo

            pnginfo = PngInfo()
            pnginfo.add_text(
                "Software",
                rng.choice(("ViyaImageLab", "PosterForge", "BatchCanvas"))
                + f"/{rng.randint(10, 99)}",
            )
            if md5_on and salt:
                pnginfo.add_text("Comment", salt)
                pnginfo.add_text("UniqueId", salt)
            png_kw["pnginfo"] = pnginfo
        except Exception:
            pass
    img.save(out_path, **png_kw)


def render_poster(
    bg_path: Optional[str],
    setting: ImageEditSetting,
    out_path: Path,
    *,
    rng: random.Random | None = None,
    used_texts: set[str] | None = None,
) -> Path:
    """渲染单张海报并保存（多层文本 + 去重；GIF 支持闪烁/向右键入/随机）。"""
    _require_pillow()
    rng = rng or random.Random()

    raw_layers = setting.effective_layers()
    # 文本层去重：每层独立抖动
    layers = [_apply_layer_dedup(layer, setting, rng) for layer in raw_layers]
    force_unique = _dedup_on(setting, "dedup_force_unique_text")
    texts = [
        resolve_layer_text(
            layer,
            rng=rng,
            used=used_texts,
            force_unique=force_unique,
        )
        for layer in layers
    ]
    line_spacing = _dedup_line_spacing(setting, rng)

    # 每张图对 random 特效只抽一次，整段 GIF 帧内保持一致
    resolved_effects = [
        resolve_layer_effect(layer.effect or "none", rng=rng) for layer in layers
    ]
    # —— 底图阶段去重（不碰文字）——
    # 色调/缩放/噪点等在 _prepare_base → _apply_bg_dedup
    # 几何 / 分辨率 / 装饰 / 角点 MD5 也只在文字之前完成，保证标题清晰、不翻转不倾斜
    base = _prepare_base(bg_path, setting, rng=rng)
    base = _apply_geo_dedup(base, setting, rng)
    base = _apply_resolution_jitter(base, setting, rng)
    base = _apply_decor_dedup(base, setting, rng)
    if _dedup_on(setting, "dedup_md5"):
        base = _apply_md5_bg_salt(base, rng)

    fmt = (setting.export_format or "png").lower()
    apply_effect = fmt == "gif" and _has_gif_effect(layers)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if apply_effect:
        frame_n = _gif_frame_count(layers, texts, resolved_effects)
        frames: list[Image.Image] = []
        for fi in range(frame_n):
            frame = base.copy()
            for layer, text, fx in zip(layers, texts, resolved_effects):
                _draw_layer(
                    frame,
                    layer,
                    text,
                    frame=fi,
                    apply_effect=True,
                    line_spacing=line_spacing,
                    resolved_effect=fx,
                )
            frames.append(frame.convert("P", palette=Image.Palette.ADAPTIVE))

        if _dedup_on(setting, "dedup_gif_timing"):
            durations = [
                max(60, min(160, _GIF_DURATION_MS + rng.randint(-18, 18)))
                for _ in frames
            ]
        else:
            durations = _GIF_DURATION_MS

        gif_save_kw: dict = {
            "format": "GIF",
            "save_all": True,
            "append_images": frames[1:],
            "duration": durations,
            "loop": 0,
            "disposal": 2,
        }
        if _dedup_on(setting, "dedup_md5"):
            gif_save_kw["comment"] = _md5_salt_token(rng).encode(
                "utf-8", errors="ignore"
            )
        frames[0].save(out_path, **gif_save_kw)
        return out_path

    canvas = base.copy()
    for layer, text in zip(layers, texts):
        _draw_layer(
            canvas,
            layer,
            text,
            frame=0,
            apply_effect=False,
            line_spacing=line_spacing,
        )
    # 导出阶段仅做文件级差异（质量 / comment / EXIF），不再对整图做几何或重采样
    _save_image(canvas, out_path, setting, rng, fmt=fmt)
    return out_path


class BatchImageComposer:
    """根据勾选图片与模板设置批量出图。"""

    def __init__(
        self,
        request: ImageComposeRequest,
        *,
        on_progress: ProgressCb = None,
        is_cancelled: CancelCb = None,
    ):
        self.request = request
        self.setting = request.setting
        self.selection = request.selection
        self._on_progress = on_progress
        self._is_cancelled = is_cancelled

    def _progress(self, pct: float, msg: str) -> None:
        if self._on_progress:
            self._on_progress(max(0.0, min(100.0, float(pct))), str(msg))

    def _cancelled(self) -> bool:
        return bool(self._is_cancelled and self._is_cancelled())

    def _image_jobs(self) -> list[str]:
        images = [p for p in (self.selection.images or []) if p and Path(p).is_file()]
        if not images:
            return []
        pick = (self.setting.image_pick or "cycle").lower()
        target = int(getattr(self.setting, "generation_count", 0) or 0)
        if target <= 0:
            target = len(images)
        if pick == "random":
            return [random.choice(images) for _ in range(target)]
        if pick == "first":
            return [images[0]] * target
        return [images[index % len(images)] for index in range(target)]

    def _order_backgrounds(self, images: list[str]) -> list[str]:
        """多底图优先轮换：打散相邻相同路径，降低同底连发。"""
        if not images:
            return []
        if not _dedup_on(self.setting, "dedup_bg_rotate_pick"):
            return list(images)
        # 按路径分组轮转取出，使相邻尽量不同
        from collections import defaultdict, deque

        buckets: dict[str, deque[str]] = defaultdict(deque)
        order_keys: list[str] = []
        for p in images:
            if p not in buckets:
                order_keys.append(p)
            buckets[p].append(p)
        if len(order_keys) <= 1:
            return list(images)

        result: list[str] = []
        last = ""
        remaining = len(images)
        while remaining > 0:
            # 优先选与上一张不同且队列非空的 key
            candidates = [k for k in order_keys if buckets[k] and k != last]
            if not candidates:
                candidates = [k for k in order_keys if buckets[k]]
            if not candidates:
                break
            # 队列更长的优先，避免某一张堆积到末尾
            candidates.sort(key=lambda k: (-len(buckets[k]), k))
            key = candidates[0]
            result.append(buckets[key].popleft())
            last = key
            remaining -= 1
        return result

    def run(self) -> ImageComposeResult:
        try:
            _require_pillow()
        except RuntimeError as exc:
            return ImageComposeResult(ok=False, message=str(exc))

        images = self._image_jobs()
        if not images:
            return ImageComposeResult(
                ok=False,
                message="请至少勾选一张「图片素材」作为底图。",
            )
        images = self._order_backgrounds(images)

        layers = self.setting.effective_layers()
        if not layers:
            return ImageComposeResult(
                ok=False,
                message="模板设置中至少需要一层文本。",
            )

        export_dir = self.request.export_path()
        try:
            export_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return ImageComposeResult(ok=False, message=f"无法创建导出目录：{exc}")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        fmt = (self.setting.export_format or "png").lower()
        if fmt in ("jpg", "jpeg"):
            ext = "jpg"
        elif fmt == "gif":
            ext = "gif"
        else:
            ext = "png"

        outputs: list[str] = []
        total = len(images)
        used_texts: set[str] = set()
        self._progress(1, f"准备作图 {total} 张…")

        for i, bg in enumerate(images):
            if self._cancelled():
                return ImageComposeResult(
                    ok=False,
                    outputs=outputs,
                    message="作图已停止",
                    cancelled=True,
                )

            out = export_dir / f"img_{stamp}_{i + 1:04d}.{ext}"
            pct = 5 + (i / max(1, total)) * 90
            self._progress(pct, f"[{i + 1}/{total}] 渲染 {Path(bg).name}…")

            try:
                # 每张底图独立随机，保证随机文本层各图可不同
                rng = random.Random()
                render_poster(
                    bg,
                    self.setting,
                    out,
                    rng=rng,
                    used_texts=used_texts,
                )
            except Exception as exc:
                return ImageComposeResult(
                    ok=False,
                    outputs=outputs,
                    message=f"渲染失败（{Path(bg).name}）：{exc}",
                )
            outputs.append(str(out.resolve()))

        self._progress(100, f"作图完成 · {len(outputs)} 张")
        return ImageComposeResult(
            ok=True,
            outputs=outputs,
            message=f"已导出 {len(outputs)} 张图片到：{export_dir}",
        )
