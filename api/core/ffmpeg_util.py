"""FFmpeg 定位与命令执行。"""

from __future__ import annotations

import math
import random
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

ProgressCallback = Callable[[float, str], None]
CancelCallback = Callable[[], bool]


@dataclass(frozen=True)
class ExportEncodeProfile:
    """成片导出编码参数（每任务独立随机，降低批量文件指纹一致）。"""

    crf: int
    preset: str
    gop: int
    keyint_min: int
    bframes: int
    level: str
    audio_bitrate_k: int
    audio_rate: int
    title: str
    artist: str
    comment: str
    creation_time: str
    # x264 私有参数串（可选）
    x264_params: str


@dataclass(frozen=True)
class VariationProfile:
    """
    观感可控的轻微差异化（构图 / BGM ducking / 导出滤镜 / 音频处理）。
    幅度刻意偏小，避免糊、抖、听不清。
    """

    # 构图：放大后裁切 + 起止平移（轻 Ken Burns），pan 为 0~1 归一化
    zoom: float
    pan_x0: float
    pan_y0: float
    pan_x1: float
    pan_y1: float
    # BGM
    bgm_vol_scale: float
    duck_threshold: float
    duck_ratio: float
    duck_attack_ms: float
    duck_release_ms: float
    # 导出画面
    brightness: float
    contrast: float
    noise_strength: int
    # P0：色彩 / 几何 / 片尾 / BGM 起点
    hue_deg: float
    saturation: float
    gamma: float
    geo_crop_px: int
    tail_pad_sec: float
    bgm_start_sec: float
    # P1：微旋转 / tempo / 字幕 / 锐化模糊
    rotate_deg: float
    audio_tempo: float
    sub_font_delta: int
    sub_margin_delta: int
    # 0=无 1=unsharp 2=gblur
    sharp_mode: int
    # 导出音频
    eq_bass_db: float
    eq_treble_db: float
    compress_threshold_db: float
    compress_ratio: float


def _job_rng(job_index: int = 1) -> random.Random:
    return random.Random(
        secrets.randbits(64) ^ (int(time.time() * 1000) + int(job_index) * 9973)
    )


def make_export_encode_profile(*, job_index: int = 1) -> ExportEncodeProfile:
    """为单次导出生成略有差异的编码与元数据配置。"""
    rng = _job_rng(job_index)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    # 创建时间在近 2 小时内微抖，避免批量完全同一秒
    jitter_sec = rng.randint(0, 7200)
    create_ts = time.strftime(
        "%Y-%m-%dT%H:%M:%S",
        time.localtime(time.time() - jitter_sec),
    )
    uid = secrets.token_hex(4)
    presets = ("veryfast", "faster", "fast")
    artists = (
        "Viya Studio",
        "Viya Cut",
        "Clip Forge",
        "Frame Lab",
        "Edit Desk",
    )
    comments = (
        f"export-{uid}",
        f"render-{job_index:02d}-{uid}",
        f"batch-job-{uid}",
        f"compose-{stamp[:10]}-{uid}",
    )
    # GOP 约 1.5～3 秒 @30fps
    gop = rng.randint(45, 90)
    keyint_min = max(12, gop // 2 + rng.randint(-6, 6))
    bf = rng.choice((2, 3))
    scenecut = rng.randint(35, 45)
    ref = rng.choice((3, 4))
    x264 = f"keyint={gop}:min-keyint={keyint_min}:scenecut={scenecut}:ref={ref}:bframes={bf}"
    return ExportEncodeProfile(
        crf=rng.randint(21, 25),
        preset=rng.choice(presets),
        gop=gop,
        keyint_min=keyint_min,
        bframes=bf,
        level=rng.choice(("4.0", "4.1")),
        audio_bitrate_k=rng.choice((160, 176, 192)),
        audio_rate=rng.choice((44100, 48000)),
        title=f"Viya-{time.strftime('%Y%m%d')}-{uid}",
        artist=rng.choice(artists),
        comment=rng.choice(comments),
        creation_time=create_ts,
        x264_params=x264,
    )


def make_variation_profile(*, job_index: int = 1) -> VariationProfile:
    """生成观感可控的轻微差异化参数（每任务/每段可再独立抽）。"""
    rng = _job_rng(job_index + 17)
    # 轻微放大 4%～10%，再裁回目标分辨率
    zoom = round(rng.uniform(1.04, 1.10), 4)
    # 起止平移点（0=左/上，1=右/下），差值不宜过大以免晃
    px0, py0 = rng.random(), rng.random()
    px1 = min(1.0, max(0.0, px0 + rng.uniform(-0.35, 0.35)))
    py1 = min(1.0, max(0.0, py0 + rng.uniform(-0.35, 0.35)))
    return VariationProfile(
        zoom=zoom,
        pan_x0=round(px0, 4),
        pan_y0=round(py0, 4),
        pan_x1=round(px1, 4),
        pan_y1=round(py1, 4),
        bgm_vol_scale=round(rng.uniform(0.88, 1.12), 3),
        duck_threshold=round(rng.uniform(0.012, 0.035), 4),
        duck_ratio=round(rng.uniform(2.5, 5.0), 2),
        duck_attack_ms=round(rng.uniform(80.0, 220.0), 1),
        duck_release_ms=round(rng.uniform(400.0, 1200.0), 1),
        brightness=round(rng.uniform(-0.025, 0.025), 4),
        contrast=round(rng.uniform(0.98, 1.03), 4),
        noise_strength=rng.randint(1, 4),
        hue_deg=round(rng.uniform(-4.0, 4.0), 2),
        saturation=round(rng.uniform(0.96, 1.05), 3),
        gamma=round(rng.uniform(0.97, 1.04), 3),
        geo_crop_px=rng.randint(0, 2),
        # 正数 pad 黑尾；负数表示片尾微裁（导出时处理）
        tail_pad_sec=round(rng.uniform(-0.04, 0.08), 3),
        bgm_start_sec=round(rng.uniform(0.0, 18.0), 3),
        # 微旋转约 ±0.3°～0.8°
        rotate_deg=round(rng.choice((-1, 1)) * rng.uniform(0.30, 0.80), 3),
        # 极轻 tempo，与 setpts 同步，避免音画不同步
        audio_tempo=round(rng.uniform(0.985, 1.015), 4),
        sub_font_delta=rng.randint(-1, 2),
        sub_margin_delta=rng.randint(-10, 14),
        sharp_mode=rng.choice((1, 2)),
        eq_bass_db=round(rng.uniform(-1.2, 1.2), 2),
        eq_treble_db=round(rng.uniform(-1.5, 1.0), 2),
        compress_threshold_db=round(rng.uniform(-22.0, -16.0), 1),
        compress_ratio=round(rng.uniform(1.6, 2.4), 2),
    )


def make_clip_variation(*, job_index: int = 1, clip_index: int = 0) -> VariationProfile:
    """每段素材独立构图种子（BGM/导出参数仍可共用任务级 profile）。"""
    base = make_variation_profile(job_index=job_index * 10007 + clip_index + 3)
    return base


def composition_vf(
    width: int,
    height: int,
    *,
    duration: float,
    var: Optional[VariationProfile] = None,
    cover: bool = True,
) -> str:
    """
    轻微构图：cover 铺满后放大再裁切，裁切点在时长内缓慢平移（轻 Ken Burns）。
    cover=False 或无 var：完整入画后 pad（旧行为）。
    """
    w, h = max(16, int(width)), max(16, int(height))
    if not cover or var is None:
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1"
        )
    dur = max(0.2, float(duration or 1.0))
    z = max(1.02, min(1.12, float(var.zoom)))
    x0, y0 = float(var.pan_x0), float(var.pan_y0)
    x1, y1 = float(var.pan_x1), float(var.pan_y1)
    # 表达式内逗号需 \, ；裁切坐标钳在 [0, iw-ow]
    t_norm = f"min(1\\,t/{dur:.4f})"
    x_expr = f"max(0\\,min(iw-ow\\,(iw-ow)*({x0:.4f}+({x1:.4f}-{x0:.4f})*{t_norm})))"
    y_expr = f"max(0\\,min(ih-oh\\,(ih-oh)*({y0:.4f}+({y1:.4f}-{y0:.4f})*{t_norm})))"
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"scale=iw*{z:.4f}:ih*{z:.4f},"
        f"crop={w}:{h}:'{x_expr}':'{y_expr}',"
        f"setsar=1"
    )


def export_video_filter(
    var: Optional[VariationProfile],
    *,
    use_base: bool = True,
    use_color: bool = False,
    use_geo: bool = False,
    use_rotate: bool = False,
    use_sharp: bool = False,
    use_tempo: bool = False,
) -> str:
    """
    导出阶段画面滤镜。
    use_base：亮度/对比 + 细噪点
    use_color：色相/饱和/伽马微偏
    use_geo：边缘 0～2px 裁切再 pad 回（几何微差）
    use_rotate：微旋转 + 放大裁掉黑边
    use_sharp：锐化或轻模糊二选一
    use_tempo：setpts 与音频 atempo 同步
    """
    if var is None:
        return "null"
    parts: list[str] = []
    if use_rotate:
        deg = max(-1.2, min(1.2, float(var.rotate_deg)))
        if abs(deg) >= 0.12:
            rad = deg * math.pi / 180.0
            # 略放大再中心裁回，去掉旋转黑角
            z = 1.0 + abs(deg) * 0.02
            z = max(1.006, min(1.03, z))
            # 放大后中心裁回，去掉旋转黑角；尺寸取偶
            parts.append(
                f"rotate={rad:.6f}:c=black,"
                f"scale=iw*{z:.4f}:ih*{z:.4f},"
                f"crop=trunc(iw/{z:.4f}/2)*2:trunc(ih/{z:.4f}/2)*2"
            )
    if use_base:
        parts.append(f"eq=brightness={var.brightness:.4f}:contrast={var.contrast:.4f}")
        ns = max(0, min(8, int(var.noise_strength)))
        if ns > 0:
            parts.append(f"noise=alls={ns}:allf=t+u")
    if use_color:
        hue = max(-6.0, min(6.0, float(var.hue_deg)))
        sat = max(0.9, min(1.12, float(var.saturation)))
        gam = max(0.92, min(1.08, float(var.gamma)))
        # 在已有 eq 上叠加时合并参数；无 base 则单独 eq
        eq_idx = next((i for i, p in enumerate(parts) if p.startswith("eq=")), None)
        if eq_idx is not None:
            parts[eq_idx] = (
                f"eq=brightness={var.brightness:.4f}:contrast={var.contrast:.4f}:"
                f"saturation={sat:.3f}:gamma={gam:.3f}"
            )
        else:
            parts.append(f"eq=saturation={sat:.3f}:gamma={gam:.3f}")
        if abs(hue) >= 0.15:
            parts.append(f"hue=h={hue:.2f}")
    if use_sharp:
        mode = int(var.sharp_mode)
        if mode == 1:
            # 极轻锐化
            parts.append("unsharp=5:5:0.35:5:5:0.0")
        elif mode == 2:
            # 极轻高斯模糊
            parts.append("gblur=sigma=0.40")
    if use_geo:
        px = max(0, min(2, int(var.geo_crop_px)))
        if px > 0:
            # 裁掉边缘 px 像素后再 pad 回原尺寸
            parts.append(
                f"crop=iw-{2 * px}:ih-{2 * px}:{px}:{px},"
                f"pad=iw+{2 * px}:ih+{2 * px}:{px}:{px}:black"
            )
    if use_tempo:
        tempo = max(0.97, min(1.03, float(var.audio_tempo)))
        if abs(tempo - 1.0) >= 0.002:
            # 与 atempo 同倍率，保持音画同步
            parts.append(f"setpts=PTS/{tempo:.4f}")
    return ",".join(parts) if parts else "null"


def tail_pad_video_filter(var: Optional[VariationProfile]) -> str:
    """片尾时长微抖：正数黑场 pad，负数 trim 片尾。"""
    if var is None:
        return ""
    sec = float(var.tail_pad_sec)
    if sec > 0.01:
        return f"tpad=stop_mode=add:stop_duration={sec:.3f}:color=black"
    if sec < -0.01:
        # 用 trim 去掉片尾；需与 setpts 配合，在导出链末尾用 -t 更稳，此处返回空
        return ""
    return ""


def export_audio_filter(
    var: Optional[VariationProfile],
    *,
    use_eq: bool = True,
    use_tempo: bool = False,
) -> str:
    """导出阶段极轻 EQ + 压缩；可选 atempo 与画面 setpts 同步。"""
    if var is None:
        return "anull"
    parts: list[str] = []
    if use_eq:
        bass = max(-2.0, min(2.0, float(var.eq_bass_db)))
        treble = max(-2.0, min(2.0, float(var.eq_treble_db)))
        thr = max(-30.0, min(-12.0, float(var.compress_threshold_db)))
        ratio = max(1.2, min(4.0, float(var.compress_ratio)))
        parts.append(
            f"equalizer=f=180:t=q:w=1.0:g={bass:.2f},"
            f"equalizer=f=4500:t=q:w=1.0:g={treble:.2f},"
            f"acompressor=threshold={thr:.1f}dB:ratio={ratio:.2f}:"
            f"attack=15:release=180:makeup=1"
        )
    if use_tempo:
        tempo = max(0.97, min(1.03, float(var.audio_tempo)))
        if abs(tempo - 1.0) >= 0.002:
            parts.append(f"atempo={tempo:.4f}")
    return ",".join(parts) if parts else "anull"


def export_encode_args(
    profile: Optional[ExportEncodeProfile] = None,
    *,
    with_audio: bool = True,
    vary: bool = True,
) -> list[str]:
    """
    成片导出用的 ffmpeg 编码 + 元数据参数（不含 -i / 输出路径）。

    vary=True：差异化元数据 + 微随机 CRF/preset/GOP/音频码率。
    vary=False：固定 fast 编码，不写差异化元数据。
    """
    if vary and profile is not None:
        args: list[str] = [
            "-map_metadata",
            "-1",
            "-metadata",
            f"title={profile.title}",
            "-metadata",
            f"artist={profile.artist}",
            "-metadata",
            f"comment={profile.comment}",
            "-metadata",
            f"description={profile.comment}",
            "-metadata",
            f"creation_time={profile.creation_time}",
            "-metadata",
            "encoder=ViyaVideoCut",
            "-c:v",
            "libx264",
            "-preset",
            profile.preset,
            "-crf",
            str(profile.crf),
            "-profile:v",
            "high",
            "-level",
            profile.level,
            "-pix_fmt",
            "yuv420p",
            "-g",
            str(profile.gop),
            "-keyint_min",
            str(profile.keyint_min),
            "-bf",
            str(profile.bframes),
            "-x264-params",
            profile.x264_params,
            "-movflags",
            "+faststart",
        ]
        if with_audio:
            args += [
                "-c:a",
                "aac",
                "-b:a",
                f"{profile.audio_bitrate_k}k",
                "-ar",
                str(profile.audio_rate),
                "-ac",
                "2",
            ]
        else:
            args.append("-an")
        return args

    # 固定参数（关闭「编码与元数据差异化」时）
    args = [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
    ]
    if with_audio:
        args += ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"]
    else:
        args.append("-an")
    return args


def get_ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    for name in ("ffmpeg", "ffmpeg.exe"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError(
        "未找到 ffmpeg。请安装 imageio-ffmpeg：pip install imageio-ffmpeg"
    )


def _creation_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0


def run_ffmpeg(
    args: list[str],
    *,
    timeout: Optional[int] = None,
    on_stderr_line: Optional[Callable[[str], None]] = None,
    is_cancelled: Optional[CancelCallback] = None,
) -> tuple[int, str]:
    """运行 ffmpeg，返回 (returncode, 合并输出)。"""
    cmd = [get_ffmpeg(), "-y", "-hide_banner", *args]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_creation_flags(),
    )
    lines: list[str] = []
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            if is_cancelled and is_cancelled():
                proc.kill()
                proc.wait(timeout=5)
                return -9, "cancelled"
            line = line.rstrip("\n")
            lines.append(line)
            if on_stderr_line:
                on_stderr_line(line)
        code = proc.wait(timeout=timeout)
    except Exception:
        proc.kill()
        raise
    return code, "\n".join(lines)


_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def parse_ffmpeg_time(line: str) -> Optional[float]:
    m = _TIME_RE.search(line)
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def escape_subtitles_path(path: str | Path) -> str:
    """subtitles= 滤镜路径。"""
    p = Path(path).resolve().as_posix()
    p = p.replace("\\", "/")
    p = p.replace(":", "\\:")
    p = p.replace("'", r"\'")
    return p


def ass_color(hex_color: str, *, alpha: str = "00") -> str:
    """#RRGGBB -> &HAABBGGRR（ASS）。"""
    c = (hex_color or "#FFFFFF").lstrip("#")
    if len(c) != 6:
        c = "FFFFFF"
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()
