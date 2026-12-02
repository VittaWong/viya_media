"""媒体时长探测（视频 / 音频）。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

# 与「视频 / 音乐素材」对应的扩展名
_DURATION_EXTS = {
    ".mp4",
    ".avi",
    ".mov",
    ".mkv",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".ts",
    ".mp3",
    ".wav",
    ".aac",
    ".m4a",
    ".flac",
    ".ogg",
    ".wma",
}

_DURATION_RE = re.compile(
    r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


def format_duration(seconds: float) -> str:
    """秒 -> HH:MM:SS（纯 ASCII，避免特殊符号在部分字体下显示异常）。"""
    if seconds is None or seconds < 0 or seconds != seconds:  # NaN
        return "--:--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _ffmpeg_exe() -> Optional[str]:
    """优先 imageio-ffmpeg 自带二进制，其次系统 PATH。"""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    return shutil.which("ffmpeg") or shutil.which("ffprobe")


def _run_capture(cmd: list[str], timeout: int = 12) -> tuple[int, str]:
    """运行子进程，兼容 Windows 下 ffmpeg 的非 UTF-8 输出。"""
    flags = (
        subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    )
    result = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        creationflags=flags,
    )
    raw = (result.stderr or b"") + (result.stdout or b"")
    text = raw.decode("utf-8", errors="replace")
    if "Duration:" not in text and not text.strip().startswith("{"):
        text = raw.decode("gbk", errors="replace")
    return result.returncode, text


def _probe_with_ffprobe(path: Path, ffprobe: str) -> Optional[float]:
    try:
        code, text = _run_capture(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(path),
            ],
            timeout=8,
        )
        if code != 0 and not text.strip():
            return None
        data = json.loads(text or "{}")
        dur = data.get("format", {}).get("duration")
        if dur is None:
            return None
        return float(dur)
    except Exception:
        return None


def _probe_with_ffmpeg(path: Path, ffmpeg: str) -> Optional[float]:
    """解析 ffmpeg -i 输出中的 Duration 行。"""
    try:
        _, text = _run_capture([ffmpeg, "-i", str(path)])
        match = _DURATION_RE.search(text)
        if not match:
            return None
        h, m, s = match.groups()
        return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        return None


@lru_cache(maxsize=512)
def probe_duration_seconds(path: str) -> Optional[float]:
    """探测媒体时长（秒）。失败返回 None。结果按路径缓存。"""
    p = Path(path)
    if not p.is_file():
        return None
    if p.suffix.lower() not in _DURATION_EXTS:
        return None

    exe = _ffmpeg_exe()
    if not exe:
        return None

    name = Path(exe).name.lower()
    if "ffprobe" in name:
        return _probe_with_ffprobe(p, exe)

    # imageio-ffmpeg / 系统 ffmpeg：先尝试同目录 ffprobe，再解析 -i
    probe_candidate = str(
        Path(exe).with_name(
            "ffprobe.exe" if exe.lower().endswith(".exe") else "ffprobe"
        )
    )
    if Path(probe_candidate).is_file():
        dur = _probe_with_ffprobe(p, probe_candidate)
        if dur is not None:
            return dur

    system_probe = shutil.which("ffprobe")
    if system_probe:
        dur = _probe_with_ffprobe(p, system_probe)
        if dur is not None:
            return dur

    return _probe_with_ffmpeg(p, exe)


def get_duration_text(path: str | Path, category: str = "") -> str:
    """供素材列表显示的时长文本。"""
    # 文案 / 图片不读时长
    if category in ("文案素材", "图片素材", "歌词素材"):
        return "--:--:--"

    ext = Path(path).suffix.lower()
    if category == "视频素材" or ext in {
        ".mp4",
        ".avi",
        ".mov",
        ".mkv",
        ".wmv",
        ".flv",
        ".webm",
        ".m4v",
        ".ts",
    }:
        seconds = probe_duration_seconds(str(Path(path).resolve()))
        return format_duration(seconds) if seconds is not None else "--:--:--"

    if category == "音乐素材" or ext in _DURATION_EXTS:
        seconds = probe_duration_seconds(str(Path(path).resolve()))
        return format_duration(seconds) if seconds is not None else "--:--:--"

    return "--:--:--"


def clear_duration_cache() -> None:
    probe_duration_seconds.cache_clear()
