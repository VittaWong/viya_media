"""文案读取与字幕拆分生成。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional


# 单条字幕建议字数（中文为主）
DEFAULT_MAX_CHARS = 16
# 单条最少字数（过短则尝试与下句合并，由调用方处理）
DEFAULT_MIN_CHARS = 4


def read_script_text(path: str | Path) -> str:
    """读取文案文件或本地数据库引用。"""
    if isinstance(path, str):
        from api.services.content_db import get_content_video_text, is_content_video_text_ref

        if is_content_video_text_ref(path):
            try:
                _title, content, voiceover = get_content_video_text(path)
                text = (voiceover or content or "").strip()
            except (KeyError, ValueError):
                return ""
            return text

    p = Path(path)
    if not p.is_file():
        return ""
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")

    suffix = p.suffix.lower()
    if suffix == ".srt":
        lines = []
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.isdigit():
                continue
            if re.match(r"\d{2}:\d{2}:\d{2}", s):
                continue
            lines.append(s)
        return "\n".join(lines).strip()
    if suffix == ".json":
        try:
            import json

            data = json.loads(text)
            if isinstance(data, str):
                return data
            if isinstance(data, dict):
                for key in ("voiceover", "text", "content", "script", "文案"):
                    if key in data and isinstance(data[key], str):
                        return data[key]
            if isinstance(data, list):
                return "\n".join(str(x) for x in data)
        except Exception:
            pass
    return text.strip()


# 软换行：仅拆字幕，语音连读（半角 | 与全角 ｜）
SOFT_BREAK_RE = re.compile(r"[|｜]+")
# 字幕内换行：字面量 \\n，仅改变同一条字幕的排版
INLINE_SUBTITLE_BREAK_RE = re.compile(r"\\n")


def render_inline_subtitle_breaks(text: str) -> str:
    """将字面量 \\n 转为同一条字幕内部的真实换行。"""
    if not text:
        return ""
    return INLINE_SUBTITLE_BREAK_RE.sub("\n", text)


def strip_soft_breaks(text: str) -> str:
    """去掉软换行和字幕内换行标记，供配音连续朗读。"""
    if not text:
        return ""
    without_inline_breaks = INLINE_SUBTITLE_BREAK_RE.sub("", text)
    return SOFT_BREAK_RE.sub("", without_inline_breaks)


def split_hard_pause_segments(text: str) -> list[str]:
    """
    硬停顿分段：真实换行。
    段内的 | 软换行会去掉，整段连读。
    """
    if not text:
        return []
    segs: list[str] = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        speak = re.sub(r"[ \t]+", " ", strip_soft_breaks(ln)).strip()
        if speak:
            segs.append(speak)
    return segs


def split_lines(text: str) -> list[str]:
    """按真实换行拆成非空行（硬停顿边界，不含去掉 |）。"""
    if not text:
        return []
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def split_visual_slices(text: str) -> list[str]:
    """
    画面切片：连续空行（≥1 个空行）分隔成多段。

    - 单行换行：仍属同一切片（语音硬停顿，不换画面）
    - 空一行（两个换行）：换下一个视频切片
    - 段内 | 软换行不影响切片
    """
    if not text or not str(text).strip():
        return []
    # 统一换行，按「至少一个纯空行」切开
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    parts = re.split(r"\n[ \t]*\n+", normalized)
    return [p.strip() for p in parts if p.strip()]


def visual_slice_durations(
    text: str,
    *,
    timeline: Optional[list] = None,
    total_duration: Optional[float] = None,
) -> list[float]:
    """
    计算每个画面切片应占的秒数（与配音时间轴对齐）。

    优先用 TTS 实测 timeline：把 speech 行按「空行切片」分组，
    头/尾静音归首/末段，行间静音归前一段（含跨切片的换行停顿）。
    无 timeline 时按各切片朗读字数比例分 total_duration。
    """
    slices = split_visual_slices(text)
    if not slices:
        if total_duration and float(total_duration) > 0:
            return [max(0.3, float(total_duration))]
        return []

    n = len(slices)
    line_counts = [max(1, len(split_lines(s))) for s in slices]
    total_lines = sum(line_counts)

    if timeline:
        speech_durs: list[float] = []
        gaps_between: list[float] = []  # speech[i] 与 speech[i+1] 之间的静音
        head_sil = 0.0
        pending_sil = 0.0
        for item in timeline:
            kind = (item.get("kind") or "").lower()
            dur = max(0.0, float(item.get("duration") or 0))
            if dur <= 0:
                continue
            if kind == "silence":
                if not speech_durs:
                    head_sil += dur
                else:
                    pending_sil += dur
            else:
                if speech_durs:
                    gaps_between.append(pending_sil)
                    pending_sil = 0.0
                speech_durs.append(dur)
        tail_sil = pending_sil

        # timeline 行数与文案不一致时，回退字数比例
        if speech_durs and abs(len(speech_durs) - total_lines) <= 1:
            # 对齐：多/少 1 行时按较短一侧截断
            use_n = min(len(speech_durs), total_lines)
            durs = [0.0] * n
            si = 0  # speech index
            for slice_i, count in enumerate(line_counts):
                take = count
                # 若总数略多/略少，把差额摊在最后一段
                if slice_i == n - 1:
                    take = max(0, use_n - si)
                for j in range(take):
                    if si >= use_n:
                        break
                    durs[slice_i] += speech_durs[si]
                    # 本段内行间静音 + 跨到下一切片前的静音：都归当前切片
                    if si < len(gaps_between):
                        if j < take - 1 or slice_i < n - 1:
                            durs[slice_i] += gaps_between[si]
                    si += 1
            durs[0] += head_sil
            durs[-1] += tail_sil
            # 若还有未分配 speech，并入末段
            while si < len(speech_durs):
                durs[-1] += speech_durs[si]
                if si < len(gaps_between):
                    durs[-1] += gaps_between[si]
                si += 1
            if any(d > 0.05 for d in durs):
                # 缩放到 total_duration（若给定）
                if total_duration and float(total_duration) > 0.5:
                    ssum = sum(durs)
                    if ssum > 0.05:
                        scale = float(total_duration) / ssum
                        durs = [max(0.3, d * scale) for d in durs]
                else:
                    durs = [max(0.3, d) for d in durs]
                return durs

    # 字数比例回退
    weights = [max(1, _display_len(strip_soft_breaks(s))) for s in slices]
    total_w = float(sum(weights))
    budget = max(0.5, float(total_duration or 0))
    if budget < 0.5:
        budget = float(total_w) * 0.25  # 粗估
    durs = [max(0.3, budget * (w / total_w)) for w in weights]
    # 修正舍入使总和贴近 budget
    drift = budget - sum(durs)
    if abs(drift) > 0.01:
        durs[-1] = max(0.3, durs[-1] + drift)
    return durs


def split_subtitle_units(text: str) -> list[str]:
    """
    字幕一级切分：
    - 真实换行 → 断
    - 软换行 | / ｜ → 断
    """
    if not text:
        return []
    # 软换行统一成换行，再按行切
    normalized = SOFT_BREAK_RE.sub("\n", text)
    units: list[str] = []
    for ln in normalized.splitlines():
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        if ln:
            units.append(ln)
    return units


def split_sentences(text: str) -> list[str]:
    """
    分句（字幕用）：
    1. 真实换行、软换行 | 均断开
    2. 单元内再按句读拆分
    """
    units = split_subtitle_units(text)
    if not units and text.strip():
        units = [strip_soft_breaks(text.strip())]

    result: list[str] = []
    for unit in units:
        unit = re.sub(r"[ \t]+", " ", unit).strip()
        if not unit:
            continue
        if re.search(r"[。！？!?；;]", unit):
            parts = re.split(r"(?<=[。！？!?；;])\s*", unit)
            for p in parts:
                p = p.strip()
                if p:
                    result.append(p)
        else:
            result.append(unit)
    return result


def split_subtitle_cues(
    text: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[str]:
    """
    将文案拆成适合烧录的字幕条目：
    1. 真实换行、软换行 | 均作为字幕断点
    2. 单元内再按句号/问号/感叹号拆
    3. 长句再按逗号、顿号切开
    4. 仍超长则按字数硬切

    注意：配音硬停顿仅认真实换行；| 只影响字幕，不影响语音停顿。
    """
    max_chars = max(6, int(max_chars))
    sentences = split_sentences(text)
    if not sentences and text.strip():
        sentences = [strip_soft_breaks(text.strip())]

    cues: list[str] = []
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if _display_len(sent) <= max_chars:
            cues.append(sent)
            continue
        # 按逗号级再切
        clauses = re.split(r"(?<=[，,、])\s*", sent)
        buf = ""
        for clause in clauses:
            clause = clause.strip()
            if not clause:
                continue
            if not buf:
                buf = clause
            elif _display_len(buf) + _display_len(clause) <= max_chars:
                buf = buf + clause
            else:
                cues.extend(_hard_wrap(buf, max_chars))
                buf = clause
        if buf:
            cues.extend(_hard_wrap(buf, max_chars))

    return _merge_short(cues, max_chars=max_chars)


def _display_len(s: str) -> int:
    """显示长度：中文等宽计 1，ASCII 约 0.5 向上取整简化为 len。"""
    return len(s.replace(" ", ""))


def _hard_wrap(text: str, max_chars: int) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if _display_len(text) <= max_chars:
        return [text]
    out: list[str] = []
    i = 0
    chars = list(text)
    while i < len(chars):
        chunk = "".join(chars[i : i + max_chars])
        # 尽量在标点后断
        if i + max_chars < len(chars):
            for j in range(len(chunk) - 1, max(0, len(chunk) // 2) - 1, -1):
                if chunk[j] in "，,、。！？!?；; ":
                    chunk = chunk[: j + 1]
                    break
        chunk = chunk.strip()
        if chunk:
            out.append(chunk)
        i += len(chunk) if chunk else max_chars
    return out


def _merge_short(cues: list[str], *, max_chars: int) -> list[str]:
    if not cues:
        return []
    merged: list[str] = []
    buf = cues[0]
    for nxt in cues[1:]:
        if (
            _display_len(buf) < DEFAULT_MIN_CHARS
            and _display_len(buf) + _display_len(nxt) <= max_chars
        ):
            buf = buf + nxt
        else:
            merged.append(buf)
            buf = nxt
    merged.append(buf)
    return merged


def _subtitle_entry_tag(effect: str, *, start: float, end: float) -> str:
    """生成 libass 字幕进场标签，避免改变字幕的实际时间轴。"""
    effect = (effect or "无").strip()
    if effect == "无":
        return ""
    duration_ms = max(80, min(450, int(max(0.1, end - start) * 1000 * 0.35)))
    if effect == "淡入":
        return f"{{\\fad({duration_ms},0)}}"
    positions = {
        "向右擦入": (780, 540, 960, 540),
        "向左擦入": (300, 540, 120, 540),
        "向上擦入": (540, 1680, 540, 1880),
        "向下擦入": (540, 1880, 540, 1680),
    }
    move = positions.get(effect)
    if move is None:
        return ""
    x1, y1, x2, y2 = move
    return f"{{\\move({x1},{y1},{x2},{y2},0,{duration_ms})}}"


def write_srt(
    path: str | Path,
    text: str,
    *,
    duration: float,
    pause_period: float = 0.0,
    max_chars: int = DEFAULT_MAX_CHARS,
    cue_timings: Optional[list[tuple[float, float]]] = None,
    setting=None,
    timeline: Optional[list] = None,
) -> Path:
    """
    写出拆分后的 SRT。

    - timeline：TTS 实测时间轴（最准）
    - setting：按 TTS 结构估算（头/尾/换行静音）
    - cue_timings：外部给定
    - 否则：整段字数均分
    """
    out = Path(path)
    duration = max(0.5, float(duration))
    lines: list[str] = []

    if cue_timings:
        cues = split_subtitle_cues(text, max_chars=max_chars)
        if not cues:
            cues = [" "]
        if len(cue_timings) == len(cues):
            pairs = list(zip(cues, cue_timings))
        else:
            pairs = list(zip(cues, _weight_timings(cues, duration, pause_period)))
    elif timeline or setting is not None:
        pairs = build_voice_aligned_cues(
            text,
            duration=duration,
            setting=setting,
            max_chars=max_chars,
            timeline=timeline,
        )
    else:
        cues = split_subtitle_cues(text, max_chars=max_chars)
        if not cues:
            cues = [" "]
        pairs = list(zip(cues, _weight_timings(cues, duration, pause_period)))

    if not pairs:
        pairs = [(" ", (0.0, duration))]

    for i, (cue, (start, end)) in enumerate(pairs, start=1):
        if end <= start:
            end = start + 0.2
        end = min(end, duration + 0.05)
        display = _two_line(cue, max_chars)
        effect = str(getattr(setting, "subtitle_entry_effect", "无") or "无")
        display = _subtitle_entry_tag(effect, start=start, end=end) + display
        lines.append(str(i))
        lines.append(f"{_ts(start)} --> {_ts(end)}")
        lines.append(display)
        lines.append("")

    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def build_cues_from_timeline(
    timeline: list,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    total_duration: Optional[float] = None,
) -> list[tuple[str, tuple[float, float]]]:
    """
    使用 TTS 实测时间轴生成字幕：
    timeline 项: {"kind": "silence"|"speech", "duration": float, "text": str}
    speech 段内再按 | / 字数拆条并按字数比例分配该段实测时长。
    """
    max_chars = max(6, int(max_chars))
    pairs: list[tuple[str, tuple[float, float]]] = []
    t = 0.0

    for item in timeline or []:
        kind = (item.get("kind") or "").lower()
        dur = max(0.0, float(item.get("duration") or 0))
        if dur <= 0:
            continue
        if kind == "silence":
            t += dur
            continue
        # speech
        raw = (item.get("text") or "").strip() or " "
        seg_start = t
        seg_end = t + dur
        cues = split_subtitle_cues(raw, max_chars=max_chars)
        if not cues:
            cues = [strip_soft_breaks(raw) or " "]
        weights = [max(1, _display_len(c)) for c in cues]
        sum_w = float(sum(weights))
        ct = seg_start
        for j, cue in enumerate(cues):
            if j == len(cues) - 1:
                c_end = seg_end
            else:
                c_end = min(seg_end, ct + dur * (weights[j] / sum_w))
            if c_end <= ct:
                c_end = min(seg_end, ct + 0.05)
            pairs.append((cue, (ct, c_end)))
            ct = c_end
        if pairs:
            lc, (la, _) = pairs[-1]
            pairs[-1] = (lc, (la, seg_end))
        t = seg_end

    if total_duration and total_duration > 0 and pairs:
        # 钳制到总时长
        fixed: list[tuple[str, tuple[float, float]]] = []
        for cue, (a, b) in pairs:
            a = max(0.0, min(a, total_duration))
            b = max(a + 0.05, min(b, total_duration))
            fixed.append((cue, (a, b)))
        pairs = fixed
    return pairs


def build_voice_aligned_cues(
    text: str,
    *,
    duration: float,
    setting,
    max_chars: int = DEFAULT_MAX_CHARS,
    timeline: Optional[list] = None,
) -> list[tuple[str, tuple[float, float]]]:
    """
    生成与语音对齐的字幕。

    优先使用 TTS 实测 timeline；否则按设置估算头/尾/换行静音 + 段内字数比例。
    """
    duration = max(0.5, float(duration))
    max_chars = max(6, int(max_chars))

    if timeline:
        pairs = build_cues_from_timeline(
            timeline, max_chars=max_chars, total_duration=duration
        )
        if pairs:
            return pairs

    raw_lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not raw_lines:
        plain = strip_soft_breaks(text or "").strip() or " "
        return [(plain, (0.0, duration))]

    head = max(0.0, float(getattr(setting, "pause_head", 0) or 0))
    tail = max(0.0, float(getattr(setting, "pause_tail", 0) or 0))
    para = max(0.0, float(getattr(setting, "pause_para", 0.0) or 0))
    n = len(raw_lines)
    line_gap = 0.0
    if n > 1 and para > 0:
        line_gap = max(0.15, para)

    struct = head + tail + line_gap * max(0, n - 1)
    if struct >= duration * 0.85:
        scale = (duration * 0.15) / max(struct, 1e-6)
        head *= scale
        tail *= scale
        line_gap *= scale
        struct = head + tail + line_gap * max(0, n - 1)

    speech_budget = max(0.3, duration - struct)
    seg_speak = [
        re.sub(r"[ \t]+", " ", strip_soft_breaks(ln)).strip() or " " for ln in raw_lines
    ]
    seg_weights = [max(1, _display_len(s)) for s in seg_speak]
    total_sw = float(sum(seg_weights))

    # 合成虚拟 timeline 再复用同一套拆条逻辑
    virtual: list[dict] = []
    if head > 0.01:
        virtual.append({"kind": "silence", "duration": head, "text": ""})
    for i, raw in enumerate(raw_lines):
        virtual.append(
            {
                "kind": "speech",
                "duration": speech_budget * (seg_weights[i] / total_sw),
                "text": raw,
            }
        )
        if i < n - 1 and line_gap > 0.01:
            virtual.append({"kind": "silence", "duration": line_gap, "text": ""})
    if tail > 0.01:
        virtual.append({"kind": "silence", "duration": tail, "text": ""})

    return build_cues_from_timeline(
        virtual, max_chars=max_chars, total_duration=duration
    )


def _weight_timings(
    cues: list[str],
    duration: float,
    gap: float = 0.0,
) -> list[tuple[float, float]]:
    """按字数权重分配时间（无结构静音时的回退）。"""
    gap = max(0.0, float(gap))
    n = len(cues)
    if n == 0:
        return []
    weights = [max(1, _display_len(c)) for c in cues]
    total_w = float(sum(weights))
    usable = max(0.5, duration - gap * max(0, n - 1))
    timings: list[tuple[float, float]] = []
    t = 0.0
    for i, w in enumerate(weights):
        if i == n - 1:
            end = duration
            start = t
            if end <= start:
                end = min(duration, start + 0.2)
            timings.append((start, end))
            break
        span = usable * (w / total_w)
        start = t
        end = start + span
        timings.append((start, end))
        t = end + gap
        if t >= duration:
            # 剩余条目挤在末尾
            remain = n - i - 1
            left = max(0.1, duration - end)
            each = left / max(1, remain)
            for j in range(i + 1, n):
                s2 = min(duration - 0.05, end)
                e2 = duration if j == n - 1 else min(duration, s2 + each)
                timings.append((s2, e2))
                end = e2
            break
    return timings


def _two_line(text: str, max_chars: int) -> str:
    """超过 max_chars 时拆成两行（字幕内换行）。"""
    if _display_len(text) <= max_chars:
        return text
    mid = len(text) // 2
    # 找中点附近标点
    best = mid
    for j in range(mid, max(0, mid - 8), -1):
        if text[j] in "，,、 ":
            best = j + 1
            break
    a, b = text[:best].strip(), text[best:].strip()
    if a and b:
        return f"{a}\n{b}"
    return text


def _ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    if ms >= 1000:
        s += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
