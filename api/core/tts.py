"""文案转语音：仅 Edge-TTS（微软在线神经语音，需联网）。"""

from __future__ import annotations

import asyncio
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# 默认：云健（热情活力男声）
DEFAULT_VOICE = "zh-CN-YunjianNeural"


@dataclass(frozen=True)
class SpeakerProfile:
    """配音员档案：Edge 神经音色。"""

    label: str
    edge_voice: str
    style_hint: str = ""


def _spk(label: str, voice: str, *, hint: str = "") -> SpeakerProfile:
    return SpeakerProfile(label, voice, hint)


# UI 配音员列表（仅保留当前微软 Edge 仍可用的神经语音）
SPEAKER_PROFILES: list[SpeakerProfile] = [
    # —— 中文简体（大陆）——
    _spk("01.云健 男声（默认）", "zh-CN-YunjianNeural", hint="热情活力"),
    _spk("02.晓晓 女声", "zh-CN-XiaoxiaoNeural", hint="温暖柔和"),
    _spk("03.晓伊 女声", "zh-CN-XiaoyiNeural", hint="活泼甜美"),
    _spk("04.云希 男声", "zh-CN-YunxiNeural", hint="阳光开朗"),
    _spk("05.云扬 男声（新闻）", "zh-CN-YunyangNeural", hint="专业播报"),
    _spk("06.云夏 男声", "zh-CN-YunxiaNeural", hint="少年感"),
    _spk("07.晓北 女声（东北）", "zh-CN-liaoning-XiaobeiNeural", hint="东北方言"),
    _spk("08.晓妮 女声（陕西）", "zh-CN-shaanxi-XiaoniNeural", hint="陕西方言"),
    # —— 中文繁体 / 台湾 ——
    _spk("09.晓臻 女声（台湾）", "zh-TW-HsiaoChenNeural", hint="台湾国语"),
    _spk("10.晓雨 女声（台湾）", "zh-TW-HsiaoYuNeural", hint="台湾国语"),
    _spk("11.云哲 男声（台湾）", "zh-TW-YunJheNeural", hint="台湾国语"),
    # —— 中文繁体 / 香港 ——
    _spk("12.晓曼 女声（粤语）", "zh-HK-HiuMaanNeural", hint="香港粤语"),
    _spk("13.晓佳 女声（粤语）", "zh-HK-HiuGaaiNeural", hint="香港粤语"),
    _spk("14.云龙 男声（粤语）", "zh-HK-WanLungNeural", hint="香港粤语"),
    # —— 英文 ——
    _spk("15.Aria 女声（美式）", "en-US-AriaNeural", hint="US English"),
    _spk("16.Jenny 女声（美式）", "en-US-JennyNeural", hint="US English"),
    _spk("17.Guy 男声（美式）", "en-US-GuyNeural", hint="US English"),
    _spk("18.Sonia 女声（英式）", "en-GB-SoniaNeural", hint="UK English"),
    _spk("19.Ryan 男声（英式）", "en-GB-RyanNeural", hint="UK English"),
    # —— 日语 / 韩语 ——
    _spk("20.Nanami 女声（日语）", "ja-JP-NanamiNeural", hint="日本語"),
    _spk("21.Keita 男声（日语）", "ja-JP-KeitaNeural", hint="日本語"),
    _spk("22.SunHi 女声（韩语）", "ko-KR-SunHiNeural", hint="한국어"),
    _spk("23.InJoon 男声（韩语）", "ko-KR-InJoonNeural", hint="한국어"),
]

SPEAKER_MAP: dict[str, str] = {p.label: p.edge_voice for p in SPEAKER_PROFILES}

# 兼容旧 UI / 旧文案 → 新标签
_LEGACY_SPEAKER_ALIASES: dict[str, str] = {
    "01.晓伊 活泼甜美女声 ★": "03.晓伊 女声",
    "02.云健 热情活力男声 ★": "01.云健 男声（默认）",
    "03.云希 阳光开朗男声 ★": "04.云希 男声",
    "04.云夏 可爱少年男声 ★": "06.云夏 男声",
    "05.晓晓 温暖柔情女声 ★": "02.晓晓 女声",
    "06.晓北 东北幽默女声": "07.晓北 女声（东北）",
    "07.晓妮 陕西明快女声": "08.晓妮 女声（陕西）",
    "08.云扬 专业新闻男声": "05.云扬 男声（新闻）",
    "01.晓晓 女声（默认）": "02.晓晓 女声",
    "01.晓晓 温柔女声": "02.晓晓 女声",
    "02.晓伊 女声": "03.晓伊 女声",
    "02.云希 沉稳男声": "04.云希 男声",
    "02.云希 男声": "04.云希 男声",
    "03.晓伊 女声": "03.晓伊 女声",
    "03.晓伊 甜美女声": "03.晓伊 女声",
    "03.云希 男声": "04.云希 男声",
    "03.云健 男声": "01.云健 男声（默认）",
    "04.云健 男声": "01.云健 男声（默认）",
    "04.晓伊 女声": "03.晓伊 女声",
    "04.云扬 新闻男声": "05.云扬 男声（新闻）",
    "05.晓涵 客服女声": "02.晓晓 女声",
    "05.小美 客服女声": "02.晓晓 女声",
    "06.晓晨 女声": "02.晓晓 女声",
    "06.晓梦 资讯女声": "02.晓晓 女声",
    "06.艾情 资讯女声": "03.晓伊 女声",
    "07.晓涵 女声": "02.晓晓 女声",
    "07.云健 活力男声": "01.云健 男声（默认）",
    "08.晓梦 女声": "02.晓晓 女声",
    "08.晓萱 知性女声": "02.晓晓 女声",
    "09.晓墨 男声": "04.云希 男声",
    "10.晓秋 女声": "02.晓晓 女声",
    "11.晓睿 女声": "02.晓晓 女声",
    "12.晓双 女声（儿童）": "03.晓伊 女声",
    "13.晓萱 女声": "02.晓晓 女声",
    "14.晓颜 女声": "02.晓晓 女声",
    "15.晓悠 女声（儿童）": "03.晓伊 女声",
    "16.晓甄 女声": "02.晓晓 女声",
    "17.云夏 男声": "06.云夏 男声",
    "18.晓北 女声（东北）": "07.晓北 女声（东北）",
    "19.晓妮 女声（陕西）": "08.晓妮 女声（陕西）",
    "20.晓臻 女声（台湾）": "09.晓臻 女声（台湾）",
    "21.晓雨 女声（台湾）": "10.晓雨 女声（台湾）",
    "22.云哲 男声（台湾）": "11.云哲 男声（台湾）",
    "23.晓曼 女声（粤语）": "12.晓曼 女声（粤语）",
    "24.晓佳 女声（粤语）": "13.晓佳 女声（粤语）",
    "25.云龙 男声（粤语）": "14.云龙 男声（粤语）",
    "26.Aria 女声（美式）": "15.Aria 女声（美式）",
    "27.Jenny 女声（美式）": "16.Jenny 女声（美式）",
    "28.Guy 男声（美式）": "17.Guy 男声（美式）",
    "29.Sonia 女声（英式）": "18.Sonia 女声（英式）",
    "30.Ryan 男声（英式）": "19.Ryan 男声（英式）",
    "31.Nanami 女声（日语）": "20.Nanami 女声（日语）",
    "32.Keita 男声（日语）": "21.Keita 男声（日语）",
    "33.SunHi 女声（韩语）": "22.SunHi 女声（韩语）",
    "34.InJoon 男声（韩语）": "23.InJoon 男声（韩语）",
    "01.活力女声（推荐）": "03.晓伊 女声",
    "02.温柔女声": "02.晓晓 女声",
    "03.沉稳男声": "04.云希 男声",
    "04.阳光男声": "01.云健 男声（默认）",
    "05.播音女声": "02.晓晓 女声",
}


def speaker_labels() -> list[str]:
    return [p.label for p in SPEAKER_PROFILES]


def resolve_profile(speaker: str) -> SpeakerProfile:
    """根据 UI 配音员名称解析档案。"""
    name = (speaker or "").strip()
    if not name:
        return SPEAKER_PROFILES[0]

    for p in SPEAKER_PROFILES:
        if p.label == name:
            return p

    mapped = _LEGACY_SPEAKER_ALIASES.get(name)
    if mapped:
        for p in SPEAKER_PROFILES:
            if p.label == mapped:
                return p

    if re.match(r"^[a-z]{2}-[A-Za-z]{2,}-", name) or name in SPEAKER_MAP.values():
        for p in SPEAKER_PROFILES:
            if p.edge_voice.lower() == name.lower():
                return p
        return SpeakerProfile(name, name)

    for p in SPEAKER_PROFILES:
        core = re.sub(r"^\d+\.", "", p.label).strip()
        short = core.split()[0] if core else ""
        if short and len(short) >= 2 and short in name:
            return p
        if p.edge_voice.lower() in name.lower():
            return p

    return SPEAKER_PROFILES[0]


def resolve_voice(speaker: str) -> str:
    return resolve_profile(speaker).edge_voice


def _rate_to_edge(speech_rate: int) -> str:
    pct = int(max(-50, min(50, speech_rate / 10)))
    if pct == 0:
        return "+0%"
    return f"{pct:+d}%"


def _pitch_to_edge(pitch: int) -> str:
    hz = int(max(-50, min(50, pitch / 10)))
    if hz == 0:
        return "+0Hz"
    return f"{hz:+d}Hz"


def _pause_sec(setting, name: str, default: float = 0.0) -> float:
    if setting is None:
        return float(default)
    return max(0.0, float(getattr(setting, name, default) or 0))


def _line_gap_sec(setting) -> float:
    """换行停顿秒数；多行时至少 0.15s 以免听不出。"""
    sec = _pause_sec(setting, "pause_para", 0.0)
    if sec <= 0:
        return 0.0
    return max(0.15, sec)


def _write_silence(path: Path, seconds: float) -> None:
    """生成指定时长静音（mp3）。"""
    from api.core.ffmpeg_util import run_ffmpeg

    sec = max(0.05, float(seconds))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink(missing_ok=True)  # type: ignore[arg-type]
    args = [
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=mono:sample_rate=24000",
        "-t",
        f"{sec:.3f}",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "9",
        str(path),
    ]
    code, log = run_ffmpeg(args)
    if code != 0 or not path.is_file() or path.stat().st_size < 32:
        raise RuntimeError(f"生成静音失败\n{log[-400:]}")


def _concat_audio_parts(parts: list[Path], out: Path) -> None:
    """按顺序拼接多段音频。"""
    from api.core.ffmpeg_util import run_ffmpeg

    if not parts:
        raise RuntimeError("无音频片段可拼接")
    if len(parts) == 1:
        out.write_bytes(parts[0].read_bytes())
        return

    args: list[str] = []
    for p in parts:
        args += ["-i", str(p)]
    n = len(parts)
    labels = "".join(f"[{i}:a]" for i in range(n))
    fc = f"{labels}concat=n={n}:v=0:a=1[aout]"
    args += [
        "-filter_complex",
        fc,
        "-map",
        "[aout]",
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(out),
    ]
    if out.exists():
        out.unlink(missing_ok=True)  # type: ignore[arg-type]
    code, log = run_ffmpeg(args)
    if code != 0 or not out.is_file() or out.stat().st_size < 100:
        raise RuntimeError(f"拼接配音失败\n{log[-600:]}")


async def _edge_async(
    text: str, out_path: Path, voice: str, rate: str, pitch: str
) -> None:
    import edge_tts

    # edge-tts 会对文本 HTML escape 后再包 SSML，只能传纯文本
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await communicate.save(str(out_path))


def _run_async(coro) -> None:
    try:
        asyncio.run(coro)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(coro)
        finally:
            loop.close()


_LAST_ENGINE_NOTE: str = ""


def get_last_engine_note() -> str:
    return _LAST_ENGINE_NOTE


def _set_engine_note(note: str) -> None:
    global _LAST_ENGINE_NOTE
    _LAST_ENGINE_NOTE = note or ""


def _try_edge_tts(
    text: str,
    out: Path,
    *,
    speaker: str,
    speech_rate: int,
    pitch: int,
) -> Optional[str]:
    """成功返回 None，失败返回错误信息。"""
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        return '未安装 edge-tts（请执行：pip install -U "edge-tts>=7.2.7"）'

    profile = resolve_profile(speaker)
    voice = profile.edge_voice
    rate = _rate_to_edge(speech_rate)
    pitch_s = _pitch_to_edge(pitch)
    from api.core.script_util import strip_soft_breaks

    body = re.sub(r"[\r\n]+", "，", strip_soft_breaks(text or "").strip())
    if not body:
        return "文案为空"

    try:
        if out.exists():
            out.unlink(missing_ok=True)  # type: ignore[arg-type]
        _run_async(_edge_async(body, out, voice, rate, pitch_s))
        if out.is_file() and out.stat().st_size >= 100:
            _set_engine_note(f"Edge · {profile.label}（{voice}）")
            return None
        return "输出文件无效"
    except Exception as exc:
        return str(exc)


def _trim_edge_silence(path: Path) -> None:
    """切除 TTS 两端静音；裁剪结果无效时保留原音频。"""
    from api.core.ffmpeg_util import run_ffmpeg

    source = Path(path)
    temp_wav = source.with_name(f"{source.stem}.trimmed.wav")
    temp_mp3 = source.with_name(f"{source.stem}.trimmed.mp3")
    for temp in (temp_wav, temp_mp3):
        temp.unlink(missing_ok=True)  # type: ignore[arg-type]

    silence_filter = (
        "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-150dB"
    )
    filter_chain = f"{silence_filter},areverse,{silence_filter},areverse"
    args = [
        "-y",
        "-i",
        str(source),
        "-af",
        filter_chain,
        "-ac",
        "1",
        "-ar",
        "24000",
        "-c:a",
        "pcm_s16le",
        str(temp_wav),
    ]
    code, log = run_ffmpeg(args)
    if code == 0 and temp_wav.is_file():
        code, log = run_ffmpeg(
            [
                "-y",
                "-i",
                str(temp_wav),
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(temp_mp3),
            ]
        )

    trimmed_duration = _probe_audio_dur(temp_mp3) if temp_mp3.is_file() else 0.0
    if code != 0 or trimmed_duration <= 0.05 or temp_mp3.stat().st_size < 256:
        print(
            f"[TTS] 段首尾裁剪结果无效，保留原音频：{source}；"
            f"ffmpeg_code={code}，duration={trimmed_duration:.3f}s",
            flush=True,
        )
        if log:
            print(log[-1200:], flush=True)
        temp_wav.unlink(missing_ok=True)  # type: ignore[arg-type]
        temp_mp3.unlink(missing_ok=True)  # type: ignore[arg-type]
        return
    temp_wav.unlink(missing_ok=True)  # type: ignore[arg-type]
    temp_mp3.replace(source)


def _synth_one_chunk(
    text: str,
    out: Path,
    *,
    speaker: str,
    speech_rate: int,
    pitch: int = 0,
    errors: list[str],
) -> bool:
    """合成单段纯文本（Edge-TTS only）。"""
    err = _try_edge_tts(
        text,
        out,
        speaker=speaker,
        speech_rate=speech_rate,
        pitch=pitch,
    )
    if err is None:
        _trim_edge_silence(out)
        if not out.is_file() or _probe_audio_dur(out) <= 0.05:
            errors.append(f"TTS 输出音频无效：{out}")
            return False
        return True
    profile = resolve_profile(speaker)
    errors.append(f"Edge: {err}（音色 {profile.label} / {profile.edge_voice}）")
    return False


def _probe_audio_dur(path: Path) -> float:
    try:
        from api.core.media_info import probe_duration_seconds

        return float(probe_duration_seconds(str(path.resolve())) or 0.0)
    except Exception:
        return 0.0


def _apply_audio_volume(path: Path, volume: float) -> None:
    """按配音设置调整最终 TTS 音量，1.0 表示原始音量。"""
    from api.core.ffmpeg_util import run_ffmpeg

    gain = max(0.0, min(10.0, float(volume or 1.0)))
    if abs(gain - 1.0) < 0.001:
        return
    temp = path.with_name(f"{path.stem}.volume.mp3")
    temp.unlink(missing_ok=True)  # type: ignore[arg-type]
    code, log = run_ffmpeg(
        [
            "-y",
            "-i",
            str(path),
            "-af",
            f"volume={gain:.3f}",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "2",
            str(temp),
        ]
    )
    if code != 0 or not temp.is_file() or temp.stat().st_size < 100:
        temp.unlink(missing_ok=True)  # type: ignore[arg-type]
        raise RuntimeError(f"调整配音音量失败：{log[-500:]}")
    temp.replace(path)
    print(f"[TTS] 音量处理后文件：{path.resolve()}", flush=True)


def synthesize_speech(
    text: str,
    out_path: str | Path,
    *,
    speaker: str = "",
    speech_rate: int = 0,
    pitch: int = 0,
    setting=None,
    timeline: Optional[list] = None,
    apply_volume: bool = True,
) -> Path:
    """
    将文案合成为音频文件（仅 Edge-TTS）。

    文案标记：
    - 真实换行 = 硬停顿（分段 TTS + 静音）
    - 空行（连续两个换行）= 换画面切片（合成时一段素材）
    - | / ｜ = 软换行（仅字幕拆分，语音去掉标记后连读）

    timeline: 若传入 list，填入与音频一致的结构时间轴。
    """
    from api.core.script_util import split_hard_pause_segments, strip_soft_breaks

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not text or not text.strip():
        raise ValueError("配音文案为空")

    if timeline is not None:
        timeline.clear()

    errors: list[str] = []
    lines = split_hard_pause_segments(text)
    if not lines:
        one = strip_soft_breaks(text).strip()
        lines = [one] if one else []
    if not lines:
        raise ValueError("配音文案为空")

    raw_lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if len(raw_lines) != len(lines):
        raw_lines = list(lines)

    head = _pause_sec(setting, "pause_head", 0)
    tail = _pause_sec(setting, "pause_tail", 0)
    line_gap = _line_gap_sec(setting) if len(lines) > 1 else 0.0
    need_structure = len(lines) > 1 or head > 0.01 or tail > 0.01

    def _push(kind: str, dur: float, seg_text: str = "") -> None:
        if timeline is None or dur <= 0:
            return
        timeline.append({"kind": kind, "duration": float(dur), "text": seg_text})

    fail_hint = (
        "配音生成失败：\n"
        "{errors}\n\n建议：\n"
        '1) 升级 Edge-TTS（403 多为版本过旧）：pip install -U "edge-tts>=7.2.7"\n'
        "2) 检查网络（需访问 speech.platform.bing.com；部分网络需代理）"
    )

    if not need_structure:
        ok = _synth_one_chunk(
            lines[0],
            out,
            speaker=speaker,
            speech_rate=speech_rate,
            pitch=pitch,
            errors=errors,
        )
        if ok:
            if apply_volume:
                _apply_audio_volume(out, getattr(setting, "tts_volume", 1.0))
            print(f"[TTS] 临时配音文件：{out.resolve()}", flush=True)
            dur = _probe_audio_dur(out)
            _push("speech", dur if dur > 0 else 0.5, raw_lines[0])
            return out
        raise RuntimeError(fail_hint.format(errors="\n".join(errors)))

    work = Path(tempfile.mkdtemp(prefix="viya_tts_"))
    parts: list[Path] = []
    try:
        if head > 0.01:
            silence = work / "head.mp3"
            _write_silence(silence, head)
            parts.append(silence)
            _push("silence", head)

        for i, line in enumerate(lines):
            chunk = work / f"line_{i:03d}.mp3"
            ok = _synth_one_chunk(
                line,
                chunk,
                speaker=speaker,
                speech_rate=speech_rate,
                pitch=pitch,
                errors=errors,
            )
            if not ok:
                raise RuntimeError(fail_hint.format(errors="\n".join(errors[-8:])))
            parts.append(chunk)
            seg_dur = _probe_audio_dur(chunk)
            if seg_dur <= 0:
                seg_dur = max(0.3, 0.18 * max(1, len(line)))
            _push("speech", seg_dur, raw_lines[i] if i < len(raw_lines) else line)
            if line_gap > 0.01 and i < len(lines) - 1:
                gap = work / f"gap_{i:03d}.mp3"
                _write_silence(gap, line_gap)
                parts.append(gap)
                _push("silence", line_gap)

        if tail > 0.01:
            silence = work / "tail.mp3"
            _write_silence(silence, tail)
            parts.append(silence)
            _push("silence", tail)

        _concat_audio_parts(parts, out)
        if apply_volume:
            _apply_audio_volume(out, getattr(setting, "tts_volume", 1.0))
        print(f"[TTS] 临时配音文件：{out.resolve()}", flush=True)
        return out
    finally:
        try:
            from api.config import KEEP_TEMP_AUDIO_FILES
        except ImportError:
            KEEP_TEMP_AUDIO_FILES = False
        if not KEEP_TEMP_AUDIO_FILES:
            try:
                import shutil

                shutil.rmtree(work, ignore_errors=True)
            except Exception:
                pass
