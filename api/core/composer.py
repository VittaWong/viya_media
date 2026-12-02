"""批量合成引擎（基于 ffmpeg）。"""

from __future__ import annotations

import random
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

from api.config import FONTS_DIR

from api.core.ffmpeg_util import (
    CancelCallback,
    ExportEncodeProfile,
    ProgressCallback,
    VariationProfile,
    ass_color,
    composition_vf,
    escape_subtitles_path,
    export_audio_filter,
    export_encode_args,
    export_video_filter,
    make_clip_variation,
    make_export_encode_profile,
    make_variation_profile,
    parse_ffmpeg_time,
    run_ffmpeg,
    tail_pad_video_filter,
)
from api.core.models import (
    ComposeRequest,
    ComposeResult,
    EditSetting,
    MaterialSelection,
)
from api.core.script_util import (
    _two_line,
    build_voice_aligned_cues,
    read_script_text,
    split_visual_slices,
    visual_slice_durations,
    write_srt,
)
from api.core.tts import synthesize_speech
from api.core.media_info import probe_duration_seconds


class ComposeCancelled(Exception):
    pass


class BatchComposer:
    """
    根据勾选素材与设置生成成片。

    - 视频：文案按空行切成多段，每段对应一个画面切片（时长对齐该段配音）
    - 配音：文案 TTS（Edge-TTS）
    - 字幕：按标点/字数拆分后烧录，时长对齐配音
    """

    # 转场可用性缓存：避免每次都重复测试
    _xfade_available_cache: Optional[dict[str, bool]] = None

    def __init__(
        self,
        request: ComposeRequest,
        *,
        on_progress: Optional[ProgressCallback] = None,
        is_cancelled: Optional[CancelCallback] = None,
    ):
        self.req = request
        self.setting = request.setting
        self.selection = request.selection
        self.on_progress = on_progress or (lambda p, m: None)
        self.is_cancelled = is_cancelled or (lambda: False)
        self._work = Path(tempfile.mkdtemp(prefix="viya_compose_"))
        self._work.mkdir(parents=True, exist_ok=True)
        # 最近一次 TTS 实测时间轴（字幕对齐用）
        self._voice_timeline: list = []
        # 当前任务成片导出编码/元数据 + 观感轻微差异（每任务独立）
        self._export_profile: Optional[ExportEncodeProfile] = None
        self._variation: Optional[VariationProfile] = None
        self._clip_seq: int = 0
        self._job_index: int = 1

    def run(self) -> ComposeResult:
        try:
            self._check_cancel()
            self._validate()
            export_dir = self.req.export_path()
            export_dir.mkdir(parents=True, exist_ok=True)

            jobs = self._plan_jobs()
            outputs: list[str] = []
            total = max(1, len(jobs))

            for idx, job in enumerate(jobs):
                self._check_cancel()
                self.on_progress(
                    5 + int(90 * idx / total),
                    f"正在合成第 {idx + 1}/{total} 个…",
                )
                out = self._compose_one(job, export_dir, idx + 1, total)
                outputs.append(str(out))
                self.on_progress(
                    5 + int(90 * (idx + 1) / total),
                    f"已完成 {idx + 1}/{total}: {out.name}",
                )

            self.on_progress(100, f"全部完成，共 {len(outputs)} 个文件")
            return ComposeResult(
                ok=True,
                outputs=outputs,
                message=f"合成成功，输出 {len(outputs)} 个文件到：\n{export_dir}",
            )
        except ComposeCancelled:
            return ComposeResult(ok=False, cancelled=True, message="用户已停止合成")
        except Exception as exc:
            return ComposeResult(ok=False, message=f"合成失败：{exc}")
        finally:
            try:
                from api.config import KEEP_TEMP_AUDIO_FILES
            except ImportError:
                KEEP_TEMP_AUDIO_FILES = False
            if not KEEP_TEMP_AUDIO_FILES:
                try:
                    shutil.rmtree(self._work, ignore_errors=True)
                except Exception:
                    pass

    def _check_cancel(self) -> None:
        if self.is_cancelled():
            raise ComposeCancelled()

    def _validate(self) -> None:
        sel = self.selection
        if sel.total() == 0:
            raise ValueError("请先勾选至少一种素材（视频/文案/音乐）")
        if not sel.has_visual():
            raise ValueError("请至少勾选「视频素材」或「图片素材」")

    def _plan_jobs(self) -> list[dict]:
        scripts = list(self.selection.scripts)
        if not scripts:
            return [{"script": None, "index": 1}]
        return [{"script": s, "index": i + 1} for i, s in enumerate(scripts)]

    def _ordered_videos(self) -> list[str]:
        vids = list(self.selection.videos)
        mode = self.setting.mode or ""
        if "随机" in mode:
            random.shuffle(vids)
        return vids

    def _ordered_visuals(self) -> list[str]:
        """合并视频与图片/GIF，图片/GIF由 ffmpeg 转为动态画面。"""
        visuals = list(self.selection.videos) + list(self.selection.images)
        if "随机" in (self.setting.mode or ""):
            random.shuffle(visuals)
        return visuals

    def _script_text_for_job(self, job: dict) -> str:
        script_path = job.get("script")
        if script_path:
            return read_script_text(script_path)
        return (self.setting.preview_text or "").strip()

    @staticmethod
    def _resolve_script_title_content(job: dict) -> tuple[str, str]:
        """从 job 的脚本引用中解析标题和文案内容。"""
        script_ref = str(job.get("script") or "")
        from api.services.content_db import get_content_video_text, is_content_video_text_ref

        if is_content_video_text_ref(script_ref):
            try:
                title, content, _ = get_content_video_text(script_ref)
                return title, content
            except (KeyError, ValueError):
                pass
        return "", ""

    def _resolve_voice_track(
        self,
        script_text: str,
        index: int,
        total: int,
    ) -> Optional[Path]:
        """生成配音轨（Edge-TTS）。"""
        s = self.setting
        if not s.auto_voice:
            return None
        if not script_text.strip():
            return None

        self._check_cancel()
        self.on_progress(
            8 + int(70 * (index - 1) / max(1, total)),
            "正在生成配音（Edge-TTS）…",
        )
        out = self._work / f"tts_{index}.mp3"
        timeline: list = []
        try:
            synthesize_speech(
                script_text,
                out,
                speaker=s.speaker,
                speech_rate=int(s.speech_rate),
                pitch=int(s.pitch),
                setting=s,
                timeline=timeline,
                apply_volume=False,
            )
            self._voice_timeline = list(timeline)
            voice_path_message = f"临时配音文件：{out.resolve()}"
            print(f"[TTS] {voice_path_message}", flush=True)
            self.on_progress(0, voice_path_message)
        except Exception as exc:
            self._voice_timeline = []
            raise RuntimeError(
                f"配音生成失败：{exc}\n"
                '请执行：pip install -U "edge-tts>=7.2.7"\n'
                "并确认网络可访问微软语音服务。"
            ) from exc
        return out

    def _compose_one(
        self,
        job: dict,
        export_dir: Path,
        index: int,
        total: int,
    ) -> Path:
        self._check_cancel()
        setting = self.setting
        # 调试日志：打印封面和模板配置
        import sys
        print(f"[DEBUG] cover_enabled={getattr(setting, 'cover_enabled', False)}", flush=True)
        print(f"[DEBUG] cover_layers count={len(getattr(setting, 'cover_layers', []))}", flush=True)
        print(f"[DEBUG] template_enabled={getattr(setting, 'template_enabled', False)}", flush=True)
        print(f"[DEBUG] template_layers count={len(getattr(setting, 'template_layers', []))}", flush=True)
        if getattr(setting, 'cover_layers', []):
            layer0 = getattr(setting, 'cover_layers', [{}])[0]
            print(f"[DEBUG] cover_layers[0]: text='{str(layer0.get('text', ''))[:50]}', preview_type='{layer0.get('preview_type')}'", flush=True)
        if getattr(setting, 'template_layers', []):
            layer0 = getattr(setting, 'template_layers', [{}])[0]
            print(f"[DEBUG] template_layers[0]: text='{str(layer0.get('text', ''))[:50]}', preview_type='{layer0.get('preview_type')}'", flush=True)
        script_ref = str(job.get("script") or "")
        from api.services.content_db import is_content_video_text_ref

        if is_content_video_text_ref(script_ref):
            script_id = script_ref.rsplit("/", 1)[-1].zfill(5)
        else:
            script_id = f"{index:05d}"
        out_path = export_dir / f"{script_id}.mp4"
        # 去重开关打开时才生成差异化参数
        s = setting
        need_var = any(
            (
                getattr(s, "dedup_composition", True),
                getattr(s, "dedup_bgm_volume", True),
                getattr(s, "dedup_bgm_duck", True),
                getattr(s, "dedup_export_video", True),
                getattr(s, "dedup_export_audio", True),
                getattr(s, "dedup_bgm_start", True),
                getattr(s, "dedup_color_shift", True),
                getattr(s, "dedup_geo_crop", True),
                getattr(s, "dedup_tail_pad", True),
                getattr(s, "dedup_entry_jitter", True),
                getattr(s, "dedup_trans_duration", True),
                getattr(s, "dedup_micro_rotate", True),
                getattr(s, "dedup_audio_tempo", True),
                getattr(s, "dedup_subtitle_jitter", True),
                getattr(s, "dedup_sharpen_blur", True),
            )
        )
        self._export_profile = (
            make_export_encode_profile(job_index=index)
            if getattr(s, "dedup_export_encode", True)
            else None
        )
        self._variation = make_variation_profile(job_index=index) if need_var else None
        self._clip_seq = 0
        self._job_index = index

        script_text = self._script_text_for_job(job)
        self._voice_timeline = []

        # 1) 配音（先于画面，以便按语音时长铺画面）
        voice_path = self._resolve_voice_track(script_text, index, total)
        voice_dur = 0.0
        if voice_path and voice_path.is_file():
            voice_dur = probe_duration_seconds(str(voice_path.resolve())) or 0.0

        # 2) 准备画面
        # - 有空行（≥2 切片）：每段文案对应一个素材，时长对齐该段配音
        # - 无空行（仅 1 切片）或无文案：从素材池多段拼接凑满配音，不单片循环
        self.on_progress(
            12 + int(70 * (index - 1) / max(1, total)),
            "准备画面片段…",
        )
        slice_durs: list[float] = []
        if script_text.strip() and voice_dur > 0.5:
            slice_durs = visual_slice_durations(
                script_text,
                timeline=self._voice_timeline or None,
                total_duration=voice_dur,
            )
        n_slices = len(split_visual_slices(script_text)) if script_text.strip() else 0
        if slice_durs and n_slices >= 2:
            self.on_progress(
                13 + int(70 * (index - 1) / max(1, total)),
                f"文案空行切片 {n_slices} 段，按段取画面…",
            )
            clip_files = self._prepare_clips_for_slices(
                job_index=index, slice_durations=slice_durs
            )
        else:
            target_visual = voice_dur if voice_dur > 0.5 else None
            if n_slices == 1:
                self.on_progress(
                    13 + int(70 * (index - 1) / max(1, total)),
                    "文案无空行：多段素材拼接铺满配音…",
                )
            clip_files = self._prepare_visual_clips(
                job_index=index, target_duration=target_visual
            )
        if not clip_files:
            raise RuntimeError("没有可用的视频片段")
        # 保存第一个原始素材的路径（无特效），用于封面底图
        first_clip_source = clip_files[0] if clip_files else None
        n_pool = len(self.selection.videos) + len(self.selection.images)
        self.on_progress(
            14 + int(70 * (index - 1) / max(1, total)),
            f"画面已选 {len(clip_files)} 段"
            + (f"（素材池 {n_pool}）" if n_pool > len(clip_files) else "")
            + "，拼接中…",
        )
        concat_path = self._work / f"concat_{index}.mp4"
        self._concat_clips(clip_files, concat_path)

        # 对齐配音总时长：偏短则循环补足，偏长则裁切
        if voice_dur > 0.5:
            vdur = probe_duration_seconds(str(concat_path.resolve())) or 0.0
            if vdur > 0 and vdur + 0.15 < voice_dur:
                looped = self._work / f"loop_{index}.mp4"
                self._loop_video_to_duration(concat_path, looped, voice_dur)
                concat_path = looped
            elif vdur > voice_dur + 0.2:
                trimmed = self._work / f"trim_{index}.mp4"
                self._trim_or_pad_video(concat_path, trimmed, voice_dur)
                concat_path = trimmed

        # 3) 混音
        self._check_cancel()
        self.on_progress(
            20 + int(70 * (index - 1) / max(1, total)),
            "混合音轨…",
        )
        with_audio = self._work / f"audio_{index}.mp4"
        self._mix_audio(concat_path, with_audio, voice_path)

        # 4) 开场特效
        final_src = with_audio
        intro_path = self._work / f"intro_{index}.mp4"
        self._apply_intro_effect(
            with_audio,
            intro_path,
            setting.intro_effect,
            setting.intro_duration,
        )
        if intro_path.is_file():
            final_src = intro_path

        # 5) 字幕（拆分 + 对齐配音时长）
        # 有文案且启用字幕时，一律从文案拆分并烧录
        if setting.subtitle_enabled and script_text.strip():
            self.on_progress(
                40 + int(50 * index / max(1, total)),
                "拆分并烧录字幕…",
            )
            subtitled = self._work / f"sub_{index}.mp4"
            sub_dur = (
                probe_duration_seconds(str(final_src.resolve())) or voice_dur or 10.0
            )
            # 有配音时字幕总长对齐配音
            if voice_dur > 0.5:
                sub_dur = min(sub_dur, voice_dur) if sub_dur > 0 else voice_dur
            self._burn_subtitles(final_src, subtitled, script_text, sub_dur)
            final_src = subtitled

        # 解析脚本标题和内容，供自动取值预览类型使用
        resolved_title, resolved_content = self._resolve_script_title_content(job)

        # 5) 封面图：在所有正文画面处理完成后作为成片开头插入
        if getattr(setting, "cover_enabled", False):
            self.on_progress(0, f"封面图已启用，开始处理...")
            cover_paths = [
                Path(str(item)).expanduser()
                for item in getattr(setting, "cover_media_paths", [])
                if str(item).strip()
            ]
            cover_paths = [path for path in cover_paths if path.is_file()]
            cover_layers = [
                layer for layer in getattr(setting, "cover_layers", [])
                if isinstance(layer, dict)
            ]
            self.on_progress(0, f"封面配置: {len(cover_paths)}张底图, {len(cover_layers)}个图层")
            # 有封面层时都处理封面
            if cover_layers:
                covered = self._work / f"cover_{index}.mp4"
                cover_source = None

                # 优先使用上传的封面底图
                if cover_paths:
                    cover_source = cover_paths[0]
                    self.on_progress(0, "使用上传的封面底图")
                else:
                    # 从第一个原始素材（无特效）中提取第一帧作为封面底图
                    width = max(1, int(getattr(setting, "width", 1080) or 1080))
                    height = max(1, int(getattr(setting, "height", 1920) or 1920))
                    cover_source = self._work / f"cover_frame_{index}.png"
                    # 使用第一个原始素材而非 final_src（避免特效影响）
                    frame_input = str(first_clip_source) if first_clip_source else str(final_src)
                    frame_args = [
                        "-i", frame_input,
                        "-frames:v", "1",
                        "-s", f"{width}x{height}",
                        "-y",
                        str(cover_source),
                    ]
                    code, log = run_ffmpeg(frame_args, is_cancelled=self.is_cancelled)
                    if code != 0 or not cover_source.is_file():
                        self.on_progress(0, f"提取原始素材首帧失败：{log[-200:]}")
                        cover_source = None
                    else:
                        self.on_progress(0, "使用原始素材首帧作为封面底图")

                if cover_source is not None:
                    self._prepend_cover(final_src, covered, cover_source, setting,
                                        script_title=resolved_title,
                                        script_content=resolved_content)
                    if covered.is_file():
                        self.on_progress(0, f"封面图合成成功: {covered.name}")
                        final_src = covered
                    else:
                        self.on_progress(0, "封面图合成失败，跳过")
            else:
                self.on_progress(0, "封面图无图层，跳过")

        # 6) 模板叠加：必须放在封面图之后、字幕之后，确保模板内容位于视频最顶层
        if getattr(setting, "template_enabled", False):
            self.on_progress(0, "模板已启用，开始叠加...")
            templated = self._work / f"template_{index}.mp4"
            self._apply_template_overlay(final_src, templated, setting,
                                          script_title=resolved_title,
                                          script_content=resolved_content)
            if templated.is_file():
                self.on_progress(0, f"模板叠加成功: {templated.name}")
                final_src = templated
            else:
                self.on_progress(0, "模板叠加未生成文件，跳过")

        # 6) 最终导出（按去重开关：滤镜 / 编码元数据 / 或直接拷贝）
        self._check_cancel()
        self.on_progress(
            88 + int(10 * index / max(1, total)),
            "导出成片…",
        )
        self._export_final(final_src, out_path)
        if not out_path.is_file() or out_path.stat().st_size < 1024:
            raise RuntimeError(f"输出文件异常：{out_path}")
        return out_path

    def _dedup_on(self, name: str) -> bool:
        """读取 EditSetting 中的去重开关（缺省 True）。"""
        return bool(getattr(self.setting, name, True))

    def _export_final(self, src: Path, dst: Path) -> None:
        """将工作区成片写出；按去重勾选应用轻滤镜 / 编码与元数据差异化。"""
        use_v = self._dedup_on("dedup_export_video")
        use_a = self._dedup_on("dedup_export_audio")
        use_enc = self._dedup_on("dedup_export_encode")
        use_color = self._dedup_on("dedup_color_shift")
        use_geo = self._dedup_on("dedup_geo_crop")
        use_tail = self._dedup_on("dedup_tail_pad")
        use_rotate = self._dedup_on("dedup_micro_rotate")
        use_sharp = self._dedup_on("dedup_sharpen_blur")
        use_tempo = self._dedup_on("dedup_audio_tempo")
        var = self._variation
        need_var = (
            use_v
            or use_a
            or use_color
            or use_geo
            or use_tail
            or use_rotate
            or use_sharp
            or use_tempo
        )
        if need_var and var is None:
            var = make_variation_profile()

        vf = ""
        if var is not None and (
            use_v or use_color or use_geo or use_rotate or use_sharp or use_tempo
        ):
            vf = export_video_filter(
                var,
                use_base=use_v,
                use_color=use_color,
                use_geo=use_geo,
                use_rotate=use_rotate,
                use_sharp=use_sharp,
                use_tempo=use_tempo,
            )
            if vf == "null":
                vf = ""
        tail_vf = tail_pad_video_filter(var) if use_tail and var is not None else ""
        if tail_vf:
            vf = f"{vf},{tail_vf}" if vf else tail_vf

        af = ""
        if var is not None and (use_a or use_tempo):
            af = export_audio_filter(var, use_eq=use_a, use_tempo=use_tempo)
            if af == "anull":
                af = ""

        # 片尾微裁：用 -t 限制总时长（比 filter trim 更稳）
        # tempo 会改变时长，片尾 -t 按 tempo 后的时长估算
        trim_to: Optional[float] = None
        if use_tail and var is not None and float(var.tail_pad_sec) < -0.01:
            src_dur = probe_duration_seconds(str(src.resolve())) or 0.0
            if src_dur > 0.5:
                tempo = (
                    float(var.audio_tempo)
                    if use_tempo and abs(float(var.audio_tempo) - 1.0) >= 0.002
                    else 1.0
                )
                # setpts=PTS/tempo → 时长变短/变长约 /tempo
                adj = src_dur / max(0.97, min(1.03, tempo))
                trim_to = max(0.3, adj + float(var.tail_pad_sec))

        need_reencode = bool(
            use_v
            or use_a
            or use_enc
            or use_color
            or use_geo
            or use_tail
            or use_rotate
            or use_sharp
            or use_tempo
        )

        if not need_reencode:
            shutil.copy2(src, dst)
            self.on_progress(0, "导出：直接写出（未启用导出类去重）")
            return

        profile = self._export_profile
        if use_enc and profile is None:
            profile = make_export_encode_profile()

        def _run(*, with_audio: bool, use_filters: bool) -> tuple[int, str]:
            args: list[str] = ["-i", str(src), "-map", "0:v:0"]
            if with_audio:
                args += ["-map", "0:a:0"]
            if use_filters:
                if vf:
                    args += ["-vf", vf]
                if with_audio and af:
                    args += ["-af", af]
            if trim_to is not None:
                args += ["-t", f"{trim_to:.3f}"]
            args += export_encode_args(profile, with_audio=with_audio, vary=use_enc)
            args.append(str(dst))
            return run_ffmpeg(args, is_cancelled=self.is_cancelled)

        want_filters = bool(vf or af)
        code, log = _run(with_audio=True, use_filters=want_filters)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file() or dst.stat().st_size < 1024:
            code, log = _run(with_audio=True, use_filters=False)
            if code == -9:
                raise ComposeCancelled()
        if code != 0 or not dst.is_file() or dst.stat().st_size < 1024:
            code, log = _run(with_audio=False, use_filters=want_filters)
            if code == -9:
                raise ComposeCancelled()
        if code != 0 or not dst.is_file() or dst.stat().st_size < 1024:
            code, log = _run(with_audio=False, use_filters=False)
            if code == -9:
                raise ComposeCancelled()
        if code != 0 or not dst.is_file() or dst.stat().st_size < 1024:
            if use_enc and profile is not None:
                fallback = [
                    "-i",
                    str(src),
                    "-map_metadata",
                    "-1",
                    "-metadata",
                    f"title={profile.title}",
                    "-metadata",
                    f"artist={profile.artist}",
                    "-metadata",
                    f"comment={profile.comment}",
                    "-metadata",
                    f"creation_time={profile.creation_time}",
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(dst),
                ]
                code, log = run_ffmpeg(fallback, is_cancelled=self.is_cancelled)
                if code == -9:
                    raise ComposeCancelled()
            if code != 0 or not dst.is_file():
                shutil.copy2(src, dst)
                if not dst.is_file():
                    raise RuntimeError(f"成片导出失败\n{(log or '')[-800:]}")
        parts = []
        if use_enc and profile is not None:
            parts.append(f"crf={profile.crf}/{profile.preset}")
        if use_v:
            parts.append("画面滤镜")
        if use_a:
            parts.append("音频滤镜")
        self.on_progress(0, "导出：" + (" · ".join(parts) if parts else "完成"))

    def _estimate_clip_usable(
        self,
        src: Path,
        *,
        fixed_duration: Optional[float],
    ) -> float:
        """估算源视频规范化后可用时长（与 _normalize_video 规则一致，用于按需截取）。"""
        dur = probe_duration_seconds(str(src.resolve())) or 0.0
        usable = dur if dur > 0 else 3.0
        if fixed_duration is not None:
            usable = min(usable, fixed_duration)
        return max(0.1, float(usable))

    def _prepare_visual_clips(
        self,
        job_index: int,
        target_duration: Optional[float] = None,
    ) -> list[Path]:
        """准备画面片段。

        有配音目标时长时：按当前顺序（随机模式已 shuffle）依次处理，
        累计时长够用即停，避免 20 个素材全转码；不够时后续仍由循环补足。
        """
        setting = self.setting
        clips: list[Path] = []
        videos = self._ordered_visuals()

        fixed_each = 5.0 if "固定" in (setting.mode or "") else None
        max_clips = 30

        # 目标时长：配音秒数 + 余量；有转场时预留重叠损耗
        need: Optional[float] = None
        xfade_overlap = 0.0
        if target_duration is not None and float(target_duration) > 0.5:
            td = max(0.0, float(getattr(setting, "transition_duration", 0) or 0))
            trans = getattr(setting, "transition", "") or ""
            if "无" not in trans and td > 0.05:
                xfade_overlap = td
            # 约 1 秒余量，避免边界刚好不够
            need = float(target_duration) + 1.0

        acc = 0.0
        for i, vp in enumerate(videos):
            if len(clips) >= max_clips:
                break
            # 已够用则不再处理后续素材
            if need is not None and clips and acc >= need:
                break

            self._check_cancel()
            src = Path(vp)
            # 有目标时长时，本段最多取「还差多少 + 转场余量」，避免长素材整段转码
            take_limit = fixed_each
            if need is not None:
                remain = need - acc
                if xfade_overlap > 0 and clips:
                    remain += xfade_overlap
                remain = max(0.5, remain)
                if take_limit is not None:
                    take_limit = min(take_limit, remain)
                else:
                    take_limit = remain

            usable = self._estimate_clip_usable(src, fixed_duration=take_limit)

            out = self._work / f"vclip_{job_index}_{i:03d}.mp4"
            self._normalize_video(src, out, fixed_duration=take_limit)
            clips.append(out)

            # xfade：第 2 段起净增时长 ≈ usable - overlap
            if xfade_overlap > 0 and len(clips) > 1:
                acc += max(0.1, usable - xfade_overlap)
            else:
                acc += usable

            if need is not None and acc >= need:
                break

        return clips

    def _prepare_clips_for_slices(
        self,
        job_index: int,
        slice_durations: list[float],
    ) -> list[Path]:
        """
        按文案空行切片取画面：第 i 个切片对应第 i 个素材（可循环复用），
        时长对齐该段配音；素材偏短则循环补足到目标秒数。
        """
        if not slice_durations:
            return []

        videos = self._ordered_visuals()
        if not videos:
            return []
        sources = [Path(v) for v in videos]

        fixed_each = 5.0 if "固定" in (self.setting.mode or "") else None
        clips: list[Path] = []
        n_src = len(sources)

        for i, raw_dur in enumerate(slice_durations):
            self._check_cancel()
            target = max(0.3, float(raw_dur))
            src = sources[i % n_src]
            out = self._work / f"sclip_{job_index}_{i:03d}.mp4"

            # 先取不超过目标的可用长度，再必要时循环补足
            take_limit = target
            if fixed_each is not None:
                take_limit = min(fixed_each, target)
            usable = self._estimate_clip_usable(src, fixed_duration=take_limit)
            norm = self._work / f"sclip_norm_{job_index}_{i:03d}.mp4"
            self._normalize_video(src, norm, fixed_duration=take_limit)

            got = probe_duration_seconds(str(norm.resolve())) or usable
            if got + 0.12 < target:
                self._loop_video_to_duration(norm, out, target)
            elif got > target + 0.12:
                self._trim_or_pad_video(norm, out, target)
            else:
                shutil.copy2(norm, out)
            clips.append(out)

        return clips

    def _loop_video_to_duration(self, src: Path, dst: Path, duration: float) -> None:
        """循环无声视频直到达到 duration。

        开启转场时：多次拷贝源片并用 xfade 衔接（避免 stream_loop 硬切把转场感抹掉）。
        无转场时：仍用 stream_loop 硬切循环。
        """
        target = max(0.5, float(duration))
        src_dur = probe_duration_seconds(str(src.resolve())) or 0.0
        if src_dur <= 0.2:
            # 时长探测异常时不要直接终止，交给 FFmpeg 尝试按帧循环补足。
            src_dur = 0.3

        trans_label = getattr(self.setting, "transition", "") or ""
        trans_dur = self._transition_duration_sec()
        want_xfade = (
            trans_dur > 0.01 and self._resolve_xfade_name(trans_label) is not None
        )

        if want_xfade and src_dur >= 0.6:
            try:
                self._loop_video_with_xfade(src, dst, target, base_duration=trans_dur)
                return
            except ComposeCancelled:
                raise
            except Exception as exc:
                self.on_progress(0, f"转场循环补长失败，改用硬切循环：{exc}")

        args = [
            "-stream_loop",
            "-1",
            "-i",
            str(src),
            "-t",
            f"{target:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            raise RuntimeError(f"循环补足画面失败\n{log[-800:]}")

    def _loop_video_with_xfade(
        self,
        src: Path,
        dst: Path,
        target: float,
        *,
        base_duration: float,
    ) -> None:
        """用带转场的多次拼接把画面补到 target 秒。"""
        src_dur = probe_duration_seconds(str(src.resolve())) or 0.0
        if src_dur <= 0.2:
            # xfade 需要可靠的源时长；短素材由外层硬切循环处理。
            return self._loop_video_to_duration(src, dst, target)

        # 估算需要几段（xfade 会重叠，略多拷贝几份）
        n = max(2, int(target / max(0.3, src_dur - base_duration * 0.5)) + 2)
        n = min(n, 40)
        copies = [src] * n
        tmp = self._work / f"loop_xfade_{dst.stem}.mp4"
        self._concat_clips_xfade(copies, tmp, base_duration=base_duration)
        got = probe_duration_seconds(str(tmp.resolve())) or 0.0
        if got + 0.05 < target:
            # 仍不够：硬切 stream_loop 再补（少见）
            self._trim_or_pad_video(tmp, dst, target)
        elif got > target + 0.05:
            self._trim_or_pad_video(tmp, dst, target)
        else:
            shutil.copy2(tmp, dst)

    def _trim_or_pad_video(self, src: Path, dst: Path, duration: float) -> None:
        """裁到指定时长；若偏短则 stream_loop 补齐。"""
        target = max(0.5, float(duration))
        got = probe_duration_seconds(str(src.resolve())) or 0.0
        if got >= target - 0.05:
            args = [
                "-i",
                str(src),
                "-t",
                f"{target:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dst),
            ]
        else:
            args = [
                "-stream_loop",
                "-1",
                "-i",
                str(src),
                "-t",
                f"{target:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dst),
            ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            raise RuntimeError(f"裁剪/补足画面失败\n{log[-800:]}")

    def _output_size(self) -> tuple[int, int]:
        s = self.setting
        if not s.use_resolution:
            return 0, 0
        return max(16, int(s.width)), max(16, int(s.height))

    def _next_clip_var(self) -> VariationProfile:
        """每段素材独立构图参数。"""
        self._clip_seq += 1
        return make_clip_variation(job_index=self._clip_seq, clip_index=self._clip_seq)

    def _vf_scale(
        self,
        *,
        duration: float = 3.0,
        var: Optional[VariationProfile] = None,
    ) -> str:
        """目标分辨率缩放；开启「轻微构图」时做 Ken Burns。"""
        s = self.setting
        if not s.use_resolution:
            return "scale=trunc(iw/2)*2:trunc(ih/2)*2"
        w, h = self._output_size()
        if not self._dedup_on("dedup_composition"):
            return composition_vf(w, h, duration=duration, var=None, cover=False)
        use_var = var if var is not None else self._variation
        return composition_vf(w, h, duration=duration, var=use_var, cover=True)

    def _entry_ss_sec(self, src_dur: float, take: float) -> float:
        """切入点抖动：在源片内随机起点，保证仍能取到 take 秒。"""
        if not self._dedup_on("dedup_entry_jitter"):
            return 0.0
        if src_dur <= 0.6 or take <= 0:
            return 0.0
        # 最多抖 0.05～0.4s，且不越过「源长 - 需要时长」
        room = max(0.0, src_dur - float(take) - 0.05)
        if room < 0.05:
            return 0.0
        lo = min(0.05, room)
        hi = min(0.40, room)
        if hi < lo:
            return 0.0
        return round(random.uniform(lo, hi), 3)

    def _normalize_video(
        self,
        src: Path,
        dst: Path,
        *,
        fixed_duration: Optional[float],
    ) -> None:
        dur = probe_duration_seconds(str(src.resolve())) or 0.0
        usable = dur if dur > 0 else 3.0

        take = usable
        if fixed_duration is not None:
            take = min(usable, fixed_duration)
        ss = self._entry_ss_sec(dur, take if take > 0 else usable)
        # 跳过片头后可用时长缩短
        if ss > 0 and dur > 0:
            # 片头抖动不能把短素材截成几帧，否则后续循环无法可靠取时长。
            ss = min(ss, max(0.0, dur - 0.35))
            usable = max(0.35, dur - ss)
            if fixed_duration is not None:
                take = min(usable, fixed_duration)
            else:
                take = usable

        args: list[str] = []
        if ss > 0.001:
            args += ["-ss", f"{ss:.3f}"]
        args += ["-i", str(src)]

        if take and take > 0:
            args += ["-t", f"{take:.3f}"]

        clip_var = (
            self._next_clip_var() if self._dedup_on("dedup_composition") else None
        )
        vf = self._vf_scale(duration=max(0.5, float(take or usable)), var=clip_var)
        args += [
            "-vf",
            vf,
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            # 构图滤镜失败时回退居中 pad（仍保留切入抖动）
            args_fb: list[str] = []
            if ss > 0.001:
                args_fb += ["-ss", f"{ss:.3f}"]
            args_fb += ["-i", str(src)]
            if take and take > 0:
                args_fb += ["-t", f"{take:.3f}"]
            w, h = self._output_size()
            if w > 0 and h > 0:
                plain = (
                    f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                    f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
                )
            else:
                plain = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
            args_fb += [
                "-vf",
                plain,
                "-r",
                "30",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dst),
            ]
            code, log = run_ffmpeg(args_fb, is_cancelled=self.is_cancelled)
            if code == -9:
                raise ComposeCancelled()
            if code != 0 or not dst.is_file():
                raise RuntimeError(f"处理视频失败：{src.name}\n{log[-800:]}")

    # UI 转场名 → ffmpeg xfade transition
    _XFADE_MAP: dict[str, str] = {
        "淡入淡出": "fade",
        "溶解": "dissolve",
        "推拉": "slideleft",
        "顺时针时钟擦除": "clock",
        "无转场": "",
    }
    _XFADE_RANDOM_POOL: tuple[str, ...] = (
        "fade",
        "dissolve",
        "slideleft",
        "slideright",
        "slideup",
        "slidedown",
        "wipeleft",
        "wiperight",
        "circlecrop",
        "pixelize",
        "hblur",
        "fadeblack",
        "fadewhite",
        "distance",
        "rectcrop",
        "radial",
        "clock",
    )
    _INTRO_RANDOM_POOL: tuple[str, ...] = (
        "clock",
        "fade",
        "black",
        "white",
    )

    def _resolve_xfade_name(self, label: str) -> Optional[str]:
        """返回 xfade 的 transition 名；None 表示硬切无转场。"""
        name = (label or "").strip()
        if not name or "无" in name:
            return None
        if "随机" in name:
            # 从随机池中选择一个转场，并确保其可用
            pool = list(self._XFADE_RANDOM_POOL)
            random.shuffle(pool)
            for candidate in pool:
                if self._test_xfade_transition(candidate):
                    return candidate
            # 如果所有随机池中的转场都不可用，回退到 fade
            return "fade"
        mapped = self._XFADE_MAP.get(name)
        if mapped == "":
            return None
        if mapped:
            # 检查映射的转场是否可用
            if not self._test_xfade_transition(mapped):
                print(f"[DEBUG] transition '{name}' (mapped: '{mapped}') not supported, fallback to 'fade'", flush=True)
                return "fade"
            return mapped
        # 未识别时默认淡入淡出
        return "fade"

    def _transition_duration_sec(self) -> float:
        s = self.setting
        # 兼容旧界面可能把「秒」写成较大整数
        raw = float(getattr(s, "transition_duration", 0) or 0)
        if raw <= 0:
            return 0.0
        # 上限 5 秒，避免过长转场把短片段吃光；每刀微随机在 xfade 循环内做
        return min(5.0, max(0.05, raw))

    @staticmethod
    def _test_xfade_transition(effect: str) -> bool:
        """快速测试 xfade 转场效果是否可用（带缓存）。"""
        cache = BatchComposer._xfade_available_cache
        if cache is None:
            cache = {}
            BatchComposer._xfade_available_cache = cache
        if effect in cache:
            return cache[effect]

        # 用极小分辨率的 color 源做快速测试，避免耗时过长
        test_w, test_h = 64, 64
        fc = (
            f"color=c=black:s={test_w}x{test_h}:r=10,format=yuv420p[v0];"
            f"color=c=white:s={test_w}x{test_h}:r=10,format=yuv420p[v1];"
            f"[v0][v1]xfade=transition={effect}:duration=0.1:offset=0.0[v]"
        )
        args = [
            "-f", "lavfi", "-i", fc,
            "-frames:v", "1",
            "-f", "null",
            "-",
        ]
        try:
            from api.core.ffmpeg_util import run_ffmpeg as _run
            code, _log = _run(args, timeout=5)
            cache[effect] = (code == 0)
            if code != 0:
                print(f"[DEBUG] xfade test '{effect}' failed (code={code}): {_log[-300:]}", flush=True)
        except Exception as exc:
            cache[effect] = False
            print(f"[DEBUG] xfade test '{effect}' exception: {exc}", flush=True)

        available = cache[effect]
        if not available:
            print(f"[DEBUG] xfade transition '{effect}' not supported, will skip", flush=True)
        return available

    def _concat_clips(self, clips: list[Path], dst: Path) -> None:
        if len(clips) == 1:
            shutil.copy2(clips[0], dst)
            return

        trans_label = getattr(self.setting, "transition", "") or ""
        trans_dur = self._transition_duration_sec()
        # 仅判断是否启用转场，不在此处抽取随机效果（避免多抽一次）
        use_xfade = (
            trans_dur > 0.01
            and bool(trans_label.strip())
            and "无" not in (trans_label or "")
        )

        if use_xfade:
            # 预测试转场可用性：快速检测 xfade 转场是否被当前 FFmpeg 支持
            effect = self._resolve_xfade_name(trans_label)
            if effect and not self._test_xfade_transition(effect):
                # 转场不可用，跳过 xfade 直接硬切
                use_xfade = False
                self.on_progress(0, f"转场 '{trans_label}' 当前 FFmpeg 不支持，改用硬切拼接")

        if use_xfade:
            try:
                self._concat_clips_xfade(clips, dst, base_duration=trans_dur)
                if dst.is_file() and dst.stat().st_size > 1024:
                    self.on_progress(
                        0,
                        f"已应用转场：{trans_label}（{trans_dur:.1f}s，"
                        f"{len(clips)} 段，末段硬切无转场）",
                    )
                    return
            except ComposeCancelled:
                raise
            except Exception as exc:
                # 转场失败时回退硬切，并在状态里标红提示
                self.on_progress(0, f"转场失败，改用硬切拼接：{exc}")

        self._concat_clips_hard(clips, dst)

    def _concat_clips_hard(self, clips: list[Path], dst: Path) -> None:
        list_file = self._work / f"concat_list_{dst.stem}.txt"
        lines = []
        for c in clips:
            p = c.resolve().as_posix().replace("'", r"'\''")
            lines.append(f"file '{p}'")
        list_file.write_text("\n".join(lines), encoding="utf-8")

        args = [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            args = [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-an",
                str(dst),
            ]
            code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
            if code == -9:
                raise ComposeCancelled()
            if code != 0 or not dst.is_file():
                raise RuntimeError(f"拼接失败\n{log[-800:]}")

    def _xfade_pair(
        self,
        a: Path,
        b: Path,
        out: Path,
        *,
        effect: str,
        duration: float,
        offset: float,
    ) -> None:
        """两段视频 xfade 叠化（统一 fps/时间基，避免转场失效）。"""
        # 先统一时间基与帧率，否则部分素材 xfade 会失败并被静默回退硬切
        prep = "fps=30,settb=AVTB,format=yuv420p,scale=trunc(iw/2)*2:trunc(ih/2)*2"
        fc = (
            f"[0:v]{prep}[v0];[1:v]{prep}[v1];"
            f"[v0][v1]xfade=transition={effect}:duration={duration:.3f}:offset={offset:.3f}[v]"
        )
        args = [
            "-i",
            str(a),
            "-i",
            str(b),
            "-filter_complex",
            fc,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-r",
            "30",
            str(out),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not out.is_file() or out.stat().st_size < 500:
            raise RuntimeError(
                f"转场拼接失败（{effect}，{duration:.2f}s）\n{log[-800:]}"
            )

    def _concat_clips_xfade(
        self,
        clips: list[Path],
        dst: Path,
        *,
        base_duration: float,
    ) -> None:
        """
        用 ffmpeg xfade 逐段叠化拼接。
        每两段之间的转场类型：固定名或「随机转场」时每次随机抽一种。
        接入最后一段时不做转场，硬切拼接（避免片尾再叠化）。
        """
        if not clips:
            raise RuntimeError("无片段可转场拼接")
        if len(clips) == 1:
            shutil.copy2(clips[0], dst)
            return

        current = clips[0]
        tmp_prev: Optional[Path] = None
        applied = 0
        last_i = len(clips) - 1
        fallback_to_hardcut = False

        for i in range(1, len(clips)):
            self._check_cancel()
            nxt = clips[i]

            # 最后一段：硬切接入，不再 xfade
            if i == last_i or fallback_to_hardcut:
                hard = self._work / f"xfade_hard_{i}_{dst.stem}.mp4"
                self._concat_clips_hard([current, nxt], hard)
                if tmp_prev and tmp_prev.is_file() and tmp_prev != current:
                    try:
                        tmp_prev.unlink(missing_ok=True)
                    except Exception:
                        pass
                current = hard
                tmp_prev = hard
                continue

            d1 = probe_duration_seconds(str(current.resolve())) or 0.0
            d2 = probe_duration_seconds(str(nxt.resolve())) or 0.0
            if d1 < 0.25 or d2 < 0.25:
                hard = self._work / f"xfade_hard_{i}_{dst.stem}.mp4"
                self._concat_clips_hard([current, nxt], hard)
                if tmp_prev and tmp_prev.is_file() and tmp_prev != current:
                    try:
                        tmp_prev.unlink(missing_ok=True)
                    except Exception:
                        pass
                current = hard
                tmp_prev = hard
                continue

            # 转场时长：不超过较短段的 45%，且两端各留 ≥0.15s 非转场画面
            max_td = min(d1, d2) * 0.45
            max_td = min(max_td, max(0.05, d1 - 0.15), max(0.05, d2 - 0.15))
            td_base = float(base_duration)
            if self._dedup_on("dedup_trans_duration"):
                td_base = min(5.0, max(0.08, td_base * random.uniform(0.7, 1.2)))
            td = min(td_base, max_td)
            if td < 0.05:
                hard = self._work / f"xfade_hard_{i}_{dst.stem}.mp4"
                self._concat_clips_hard([current, nxt], hard)
                if tmp_prev and tmp_prev.is_file() and tmp_prev != clips[0]:
                    try:
                        tmp_prev.unlink(missing_ok=True)
                    except Exception:
                        pass
                current = hard
                tmp_prev = hard
                continue

            effect = self._resolve_xfade_name(self.setting.transition or "")
            if not effect:
                effect = "fade"

            # 快速预测试：如果当前转场效果不被支持，立即回退硬切
            if not self._test_xfade_transition(effect):
                fallback_to_hardcut = True
                self.on_progress(0, f"转场 '{effect}' 不支持，后续片段改用硬切拼接")
                # 当前对也使用硬切
                hard = self._work / f"xfade_hard_{i}_{dst.stem}.mp4"
                self._concat_clips_hard([current, nxt], hard)
                if tmp_prev and tmp_prev.is_file() and tmp_prev != clips[0]:
                    try:
                        tmp_prev.unlink(missing_ok=True)
                    except Exception:
                        pass
                current = hard
                tmp_prev = hard
                continue

            offset = max(0.0, d1 - td)
            out = self._work / f"xfade_{i}_{dst.stem}.mp4"
            try:
                self._xfade_pair(
                    current, nxt, out, effect=effect, duration=td, offset=offset
                )
                applied += 1
            except ComposeCancelled:
                raise
            except Exception:
                # xfade 执行失败：立即回退硬切模式处理剩余片段
                fallback_to_hardcut = True
                self.on_progress(0, f"转场拼接失败，后续片段改用硬切拼接")
                hard = self._work / f"xfade_hard_{i}_{dst.stem}.mp4"
                self._concat_clips_hard([current, nxt], hard)
                if tmp_prev and tmp_prev.is_file() and tmp_prev != clips[0]:
                    try:
                        tmp_prev.unlink(missing_ok=True)
                    except Exception:
                        pass
                current = hard
                tmp_prev = hard
                continue

            if tmp_prev and tmp_prev.is_file() and tmp_prev != clips[0]:
                try:
                    tmp_prev.unlink(missing_ok=True)
                except Exception:
                    pass
            current = out
            tmp_prev = out

        if current.resolve() != dst.resolve():
            shutil.copy2(current, dst)
        if not dst.is_file():
            raise RuntimeError("转场拼接未生成输出文件")
        # 仅 2 段时最后一段硬切 → 无 xfade 属正常；≥3 段仍要求中间至少一次转场
        if applied == 0 and len(clips) > 2 and not fallback_to_hardcut:
            raise RuntimeError("所有片段过短，未能应用转场（请加长素材或缩短转场时长）")

    def _pick_bgm(self) -> Optional[Path]:
        """从勾选的音乐中选择一首，过滤无效路径并避免重复输入。"""
        seen: set[str] = set()
        bgms: list[Path] = []
        for raw_path in self.selection.bgms or []:
            path = Path(str(raw_path)).expanduser()
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            if not path.is_file():
                self.on_progress(0, f"跳过无效音乐素材：{path}")
                continue
            bgms.append(path)
        if not bgms:
            return None
        if len(bgms) == 1 or not self._dedup_on("dedup_bgm_rotate"):
            return bgms[0]
        job = int(getattr(self, "_job_index", 1) or 1)
        return bgms[(job - 1) % len(bgms)]

    @staticmethod
    def _test_sidechaincompress() -> bool:
        """快速测试 sidechaincompress 滤镜是否可用（带缓存）。"""
        cache = BatchComposer._xfade_available_cache
        if cache is None:
            cache = {}
            BatchComposer._xfade_available_cache = cache
        cache_key = "sidechaincompress"
        if cache_key in cache:
            return cache[cache_key]

        # 用极简 sine 源测试 sidechaincompress 是否挂起
        fc = (
            "sine=frequency=440:duration=0.3,asetnsamples=n=44100[va];"
            "sine=frequency=220:duration=0.3,asetnsamples=n=44100[ba];"
            "[ba][va]sidechaincompress=threshold=0.1:ratio=2:attack=5:release=50:makeup=1[aout]"
        )
        args = [
            "-f", "lavfi", "-i", fc,
            "-map", "[aout]",
            "-frames:a", "1",
            "-f", "null",
            "-",
        ]
        try:
            from api.core.ffmpeg_util import run_ffmpeg as _run
            code, _log = _run(args, timeout=5)
            cache[cache_key] = (code == 0)
            if code != 0:
                print(f"[DEBUG] sidechaincompress test failed (code={code}): {_log[-300:]}", flush=True)
        except Exception as exc:
            cache[cache_key] = False
            print(f"[DEBUG] sidechaincompress test exception: {exc}", flush=True)

        available = cache[cache_key]
        if not available:
            print("[DEBUG] sidechaincompress not available, will skip ducking", flush=True)
        return available

    def _mix_audio(
        self,
        video: Path,
        dst: Path,
        voice: Optional[Path],
    ) -> None:
        s = self.setting
        bgm = self._pick_bgm()
        v_vol = max(0.0, min(10.0, float(getattr(s, "tts_volume", 1.0))))
        voice_filter = f"volume={v_vol:.3f}"
        if v_vol > 2.0:
            # 高增益时先压缩动态范围，再限制峰值，提升感知响度而不是产生削波。
            voice_filter += ",acompressor=threshold=-14dB:ratio=6:attack=5:release=80:makeup=6,alimiter=limit=0.98"
        b_vol = max(0.0, float(s.bgm_volume))
        var = self._variation
        if var is None and (
            self._dedup_on("dedup_bgm_volume")
            or self._dedup_on("dedup_bgm_duck")
            or self._dedup_on("dedup_bgm_start")
        ):
            var = make_variation_profile()
        # BGM 音量微差（勾选时）
        if var is not None and self._dedup_on("dedup_bgm_volume"):
            b_vol = max(0.0, b_vol * float(var.bgm_vol_scale))
        use_duck = (
            var is not None
            and self._dedup_on("dedup_bgm_duck")
            and voice is not None
            and bgm is not None
        )
        # BGM 起点随机：在曲目内 -ss，循环铺满
        bgm_ss = 0.0
        if bgm is not None and self._dedup_on("dedup_bgm_start"):
            bdur = probe_duration_seconds(str(bgm.resolve())) or 0.0
            if var is not None and bdur > 1.0:
                # 起点限制在曲长 70% 内，避免总落在尾部静音
                span = min(float(var.bgm_start_sec), max(0.0, bdur * 0.7))
                bgm_ss = max(0.0, span)
            elif bdur > 1.0:
                bgm_ss = round(random.uniform(0.0, min(18.0, bdur * 0.7)), 3)

        self.on_progress(
            0, f"混合音轨：配音音量 {v_vol:.2f} 倍，背景音量 {b_vol:.2f} 倍"
        )
        print(f"[DEBUG] _mix_audio: use_duck={use_duck}, voice={voice is not None}, bgm={bgm is not None}", flush=True)

        if not voice and not bgm:
            args = [
                "-i",
                str(video),
                "-f",
                "lavfi",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-shortest",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                str(dst),
            ]
            code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
            if code == -9:
                raise ComposeCancelled()
            if code != 0 or not dst.is_file():
                shutil.copy2(video, dst)
            return

        inputs: list[str] = ["-i", str(video)]
        filter_parts: list[str] = []
        duration_flag: list[str] = []
        voice_dur = 0.0
        voice_idx: Optional[int] = None
        bgm_idx: Optional[int] = None
        idx = 1

        if voice:
            print(f"[DEBUG] _mix_audio: probing voice duration...", flush=True)
            voice_dur = probe_duration_seconds(str(Path(voice).resolve())) or 0.0
            print(f"[DEBUG] _mix_audio: voice_dur={voice_dur:.3f}", flush=True)
            inputs += ["-i", str(voice)]
            voice_idx = idx
            idx += 1
            if voice_dur > 0:
                duration_flag = ["-t", f"{voice_dur:.3f}"]

        if bgm:
            # 多首音乐素材按任务轮换，每个成片只使用当前轮到的一首。
            if bgm_ss > 0.001:
                inputs += ["-stream_loop", "-1", "-ss", f"{bgm_ss:.3f}", "-i", str(bgm)]
            else:
                inputs += ["-stream_loop", "-1", "-i", str(bgm)]
            bgm_idx = idx
            idx += 1

        # 配音 + BGM：可选 sidechaincompress ducking
        duck_available = False
        if (
            voice_idx is not None
            and bgm_idx is not None
            and use_duck
            and var is not None
        ):
            duck_available = self._test_sidechaincompress()
            if not duck_available:
                print("[DEBUG] sidechaincompress not available, fallback to simple amix", flush=True)

        if duck_available:
            thr = float(var.duck_threshold)
            ratio = float(var.duck_ratio)
            atk = float(var.duck_attack_ms)
            rel = float(var.duck_release_ms)
            filter_parts.append(
                f"[{voice_idx}:a]{voice_filter},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[va]"
            )
            filter_parts.append(
                f"[{bgm_idx}:a]volume={b_vol},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[ba0]"
            )
            filter_parts.append(
                f"[ba0][va]sidechaincompress=threshold={thr:.4f}:ratio={ratio:.2f}:"
                f"attack={atk:.1f}:release={rel:.1f}:makeup=1[ba]"
            )
            filter_parts.append(
                "[va][ba]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
        elif voice_idx is not None and bgm_idx is not None:
            print("[DEBUG] _mix_audio: using simple amix (voice + bgm)", flush=True)
            filter_parts.append(
                f"[{voice_idx}:a]{voice_filter},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[va]"
            )
            filter_parts.append(
                f"[{bgm_idx}:a]volume={b_vol},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[ba]"
            )
            filter_parts.append(
                "[va][ba]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
        elif voice_idx is not None:
            print("[DEBUG] _mix_audio: voice only", flush=True)
            filter_parts.append(
                f"[{voice_idx}:a]{voice_filter},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[aout]"
            )
        else:
            filter_parts.append(
                f"[{bgm_idx}:a]volume={b_vol},"
                f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[aout]"
            )

        args = [
            *inputs,
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            *duration_flag,
            str(dst),
        ]
        if not duration_flag:
            args.insert(-1, "-shortest")

        filter_str = ";".join(filter_parts)
        print(f"[DEBUG] _mix_audio: filter_complex={filter_str}", flush=True)
        print(f"[DEBUG] _mix_audio: args={args}", flush=True)
        self.on_progress(0, "混合音轨：正在执行 ffmpeg...")
        # 计算超时：按视频时长 * 2 + 60秒余量
        audio_timeout = 60 + int(voice_dur * 2) if voice_dur > 0 else 300
        audio_timeout = max(audio_timeout, 120)
        print(f"[DEBUG] _mix_audio: audio_timeout={audio_timeout}s", flush=True)

        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled, timeout=audio_timeout)
        log_tail = log[-200:] if log else "(empty)"
        print(f"[DEBUG] _mix_audio: ffmpeg returned code={code}, log_tail={log_tail}", flush=True)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            self.on_progress(0, "ducking/混合失败，回退为简单混音...")
            # ducking 失败：回退为简单 amix
            if voice_idx is not None and bgm_idx is not None:
                simple = [
                    f"[{voice_idx}:a]{voice_filter},"
                    f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[va]",
                    f"[{bgm_idx}:a]volume={b_vol},"
                    f"aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[ba]",
                    "[va][ba]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                ]
                args = [
                    *inputs,
                    "-filter_complex",
                    ";".join(simple),
                    "-map",
                    "0:v:0",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    *duration_flag,
                    str(dst),
                ]
                if not duration_flag:
                    args.insert(-1, "-shortest")
                code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled, timeout=audio_timeout)
                if code == -9:
                    raise ComposeCancelled()
            if code != 0 or not dst.is_file():
                if voice:
                    args = [
                        "-i",
                        str(video),
                        "-i",
                        str(voice),
                        "-filter_complex",
                        f"[1:a]volume={v_vol}[a]",
                        "-map",
                        "0:v:0",
                        "-map",
                        "[a]",
                        "-c:v",
                        "copy",
                        "-c:a",
                        "aac",
                        "-shortest",
                        str(dst),
                    ]
                    code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
                    if code == -9:
                        raise ComposeCancelled()
                if code != 0 or not dst.is_file():
                    shutil.copy2(video, dst)

    def _apply_intro_effect(
        self,
        src: Path,
        dst: Path,
        effect: str,
        duration: float,
    ) -> None:
        """对成片开头施加可选的视频淡入效果，并保留原音轨。"""
        name = (effect or "").strip()
        if not name or "无" in name:
            shutil.copy2(src, dst)
            return
        if "随机" in name:
            intro_effect = random.choice(self._INTRO_RANDOM_POOL)
        elif "时钟" in name:
            intro_effect = "clock"
        elif "白" in name:
            intro_effect = "white"
        elif "黑场" in name:
            intro_effect = "black"
        else:
            intro_effect = "fade"
        fade_duration = max(0.1, min(5.0, float(duration or 1.0)))
        if intro_effect == "clock":
            progress = f"min(max(T/{fade_duration:.3f},0),1)"
            sweep = f"2*PI*{progress}"
            angle = "atan2(Y-H/2,X-W/2)+PI"
            visible = f"gte({progress},1)+lt({angle},{sweep})"
            vf = (
                "geq="
                f"lum='if({visible},lum(X,Y),0)':"
                f"cb='if({visible},cb(X,Y),128)':"
                f"cr='if({visible},cr(X,Y),128)'"
            )
        else:
            color = "white" if intro_effect == "white" else "black"
            vf = f"fade=t=in:st=0:d={fade_duration:.3f}:color={color}"
        args = [
            "-i",
            str(src),
            "-vf",
            vf,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            self.on_progress(0, f"开场特效应用失败，改用原视频：{log[-300:]}")
            shutil.copy2(src, dst)

    def _prepend_cover(
        self,
        video: Path,
        dst: Path,
        cover: Path,
        setting: EditSetting,
        *,
        script_title: str = "",
        script_content: str = "",
    ) -> None:
        """将完整模板内容合成到成片第一帧。"""
        width = max(1, int(getattr(setting, "width", 1080) or 1080))
        height = max(1, int(getattr(setting, "height", 1920) or 1920))
        layers = [
            layer
            for layer in getattr(setting, "cover_layers", [])
            if isinstance(layer, dict)
        ]

        # 如果没有图层，直接复制原视频
        if not layers:
            shutil.copy2(video, dst)
            return

        cover_filters = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,format=rgba"
        )
        current = "[cv0]"
        filter_parts = [f"{cover_filters}{current}"]
        mask_enabled = getattr(setting, "cover_mask_enabled", False)
        mask_opacity = max(0, min(100, int(getattr(setting, "cover_mask_opacity", 50))))
        if mask_enabled and mask_opacity > 0:
            mask_alpha = mask_opacity / 100.0
            mask_label = "[cvmask]"
            filter_parts.append(
                f"color=black:size={width}x{height},format=rgba,"
                f"colorchannelmixer=aa={mask_alpha:.2f}[mask]"
            )
            filter_parts.append(f"{current}[mask]overlay=0:0{mask_label}")
            current = mask_label
        inputs = ["-loop", "1", "-i", str(cover), "-i", str(video)]
        next_input = 2
        has_valid_filter = False

        for layer_index, layer in enumerate(layers):
            preview_type = str(layer.get("preview_type", "纯文本"))
            if preview_type == "图片":
                media_paths = layer.get("media_paths", [])
                if not isinstance(media_paths, list):
                    continue
                for media_path in media_paths:
                    media = Path(str(media_path)).expanduser()
                    if not media.is_file():
                        continue
                    has_valid_filter = True
                    inputs.extend(["-stream_loop", "-1", "-i", str(media)])
                    image_label = f"[cvimg{layer_index}_{next_input}]"
                    filter_parts.append(
                        f"[{next_input}:v]scale={width * max(0.1, int(layer.get('image_scale', 100) or 100) / 100):.0f}:"
                        f"{height * max(0.1, int(layer.get('image_scale', 100) or 100) / 100):.0f}:"
                        f"force_original_aspect_ratio=decrease,format=rgba{image_label}"
                    )
                    position = {"顶部": "top", "居中": "center", "底部": "bottom"}.get(
                        str(layer.get("position", "bottom")),
                        str(layer.get("position", "bottom")),
                    )
                    if position == "top":
                        y_expr = str(max(0, int(layer.get("margin_y", 40) or 40)))
                    elif position == "center":
                        offset_center = int(layer.get("offset_center", 0) or 0)
                        y_expr = f"(main_h-overlay_h)/2+{offset_center}"
                    else:
                        y_expr = f"main_h-overlay_h-{max(0, int(layer.get('offset_bottom', 60) or 60))}"
                    align = str(layer.get("text_align", "center"))
                    margin_x = max(0, int(layer.get("margin_x", 24) or 24))
                    if align == "left":
                        x_expr = str(margin_x)
                    elif align == "right":
                        x_expr = f"main_w-overlay_w-{margin_x}"
                    else:
                        x_expr = "(main_w-overlay_w)/2"
                    output = f"[cvimgout{layer_index}_{next_input}]"
                    filter_parts.append(
                        f"{current}{image_label}overlay={x_expr}:{y_expr}:enable='eq(n,0)'{output}"
                    )
                    current = output
                    next_input += 1
                continue

            # 根据预览类型解析文本内容
            text = str(layer.get("text", "")).strip()
            if preview_type == "随机文本":
                candidates = [line.strip() for line in text.splitlines() if line.strip()]
                text = random.choice(candidates) if candidates else ""
            elif preview_type == '自动取"标题"列':
                text = script_title.strip()
            elif preview_type == '自动取"文案"列':
                text = script_content.strip()
            if not text:
                continue
            max_chars = max(1, int(layer.get("max_chars_per_line", 12) or 12))
            # 与预览保持一致：保留原有换行，只对超长行按字符数换行
            wrapped_lines: list[str] = []
            for raw_line in text.splitlines() or [""]:
                if not raw_line:
                    wrapped_lines.append("")
                    continue
                wrapped_lines.extend(
                    raw_line[pos : pos + max_chars]
                    for pos in range(0, len(raw_line), max_chars)
                )
            text = "\n".join(wrapped_lines)
            text_file = self._work / f"cover_text_{layer_index}.txt"
            text_file.write_text(text, encoding="utf-8")
            has_valid_filter = True
            # 解析字体为 ffmpeg 可用的路径
            font_name = str(layer.get("font", "Microsoft YaHei"))
            bold = bool(layer.get("bold", False))
            italic = bool(layer.get("italic", False))
            font = self._resolve_font(font_name, bold=bold, italic=italic)
            size = max(8, int(layer.get("size", 60) or 60))
            position = {"顶部": "top", "居中": "center", "底部": "bottom"}.get(
                str(layer.get("position", "bottom")),
                str(layer.get("position", "bottom")),
            )
            if position == "top":
                y_expr = str(max(0, int(layer.get("margin_y", 40) or 40)))
            elif position == "bottom":
                y_expr = f"h-text_h-{max(0, int(layer.get('offset_bottom', 60) or 60))}"
            else:
                offset_center = int(layer.get("offset_center", 0) or 0)
                y_expr = f"(h-text_h)/2+{offset_center}"
            align = str(layer.get("text_align", "center"))
            margin_x = max(0, int(layer.get("margin_x", 24) or 24))
            if align == "left":
                x_expr = str(margin_x)
                text_align = "left"
            elif align == "right":
                x_expr = str(max(0, width - margin_x))
                text_align = "right"
            else:
                x_expr = "(w-text_w)/2"
                text_align = "center"
            output = f"[cvtxt{layer_index}]"
            escaped_font = self._escape_filter_path(font)
            escaped_text = self._escape_filter_path(str(text_file))
            line_spacing = -max(0, int(size * 0.7))
            filter_parts.append(
                f"{current}drawtext=textfile='{escaped_text}':"
                f"fontfile='{escaped_font}':fontsize={size}:"
                f"fontcolor={layer.get('color', '#FFFFFF')}:"
                f"borderw={max(0, int(layer.get('stroke', 0) or 0))}:"
                f"bordercolor={layer.get('stroke_color', '#000000')}:"
                f"line_spacing={line_spacing}:"
                f"text_align={text_align}:"
                f"x={x_expr}:y={y_expr}{output}"
            )
            current = output

        # 如果没有有效滤镜（所有图层都被跳过），直接复制原视频
        if not has_valid_filter:
            self.on_progress(0, "封面图层无有效内容，跳过封面合成")
            shutil.copy2(video, dst)
            return

        filter_parts.append(
            f"[1:v]{current}overlay=0:0:enable='eq(n,0)':eof_action=pass[outv]"
        )
        filter_str = ";".join(filter_parts)
        print(f"[DEBUG] cover filter_complex: {filter_str[:500]}", flush=True)
        args = [
            *inputs,
            "-filter_complex",
            filter_str,
            "-map",
            "[outv]",
            "-map",
            "1:a?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            print(f"[DEBUG] 封面图添加失败（code={code}）：{log[-500:]}", flush=True)
            self.on_progress(0, f"封面图添加失败，改用原视频：{log[-300:]}")
            shutil.copy2(video, dst)

    @classmethod
    def _get_fonts_dir(cls) -> Path:
        """获取项目本地 fonts/ 目录的路径。"""
        return FONTS_DIR

    # 字体名到本地字体文件的映射
    _FONT_MAP: dict[str, str] = {}

    # 粗体字体变体映射：基础名 → 粗体字体文件
    _BOLD_FONT_MAP: dict[str, str] = {}

    # 斜体字体变体映射
    _ITALIC_FONT_MAP: dict[str, str] = {}

    @staticmethod
    def _escape_filter_path(path: str) -> str:
        """转义 ffmpeg filter_complex 中的路径（正斜杠 + 转义冒号和单引号）。"""
        p = path.replace("\\", "/")
        p = p.replace(":", "\\:")
        p = p.replace("'", r"\'")
        return p

    @classmethod
    def _resolve_font(cls, font_name: str, *, bold: bool = False, italic: bool = False) -> str:
        """将字体名解析为 ffmpeg 可用的字体路径（支持粗体/斜体变体）。"""
        name = (font_name or "Microsoft YaHei").replace("'", "")
        fonts_dir = cls._get_fonts_dir()

        # 字体名到本地字体文件的完整映射（运行时生成，使用绝对路径）
        font_map = {
            "STKaiti": fonts_dir / "STKAITI.TTF",
            "Microsoft YaHei": fonts_dir / "msyh.ttc",
            "微软雅黑": fonts_dir / "msyh.ttc",
            "SimHei": fonts_dir / "simhei.ttf",
            "黑体": fonts_dir / "simhei.ttf",
            "SimSun": fonts_dir / "simsun.ttc",
            "宋体": fonts_dir / "simsun.ttc",
            "KaiTi": fonts_dir / "simkai.ttf",
            "楷体": fonts_dir / "simkai.ttf",
        }

        # 粗体字体变体映射
        bold_map = {
            "STKaiti": fonts_dir / "STKAITI.TTF",
            "Microsoft YaHei": fonts_dir / "msyhbd.ttc",
            "微软雅黑": fonts_dir / "msyhbd.ttc",
            "SimHei": fonts_dir / "simhei.ttf",
            "黑体": fonts_dir / "simhei.ttf",
            "SimSun": fonts_dir / "simsun.ttc",
            "宋体": fonts_dir / "simsun.ttc",
            "KaiTi": fonts_dir / "STXINGKA.TTF",
            "楷体": fonts_dir / "STXINGKA.TTF",
        }

        # 根据粗体/斜体选择变体
        if bold and not italic:
            mapped = bold_map.get(name)
            if mapped and mapped.is_file():
                return str(mapped).replace("\\", "/")
        elif italic and not bold:
            pass
        elif bold and italic:
            pass

        # 尝试基础映射
        mapped = font_map.get(name)
        if mapped and mapped.is_file():
            return str(mapped).replace("\\", "/")

        # 尝试在本地 fonts/ 目录按文件名查找
        if fonts_dir.is_dir():
            for ext in (".ttf", ".ttc"):
                for candidate in (name, name.replace(" ", "")):
                    p = fonts_dir / f"{candidate}{ext}"
                    if p.is_file():
                        return str(p).replace("\\", "/")

        # 兜底：返回字体名（让 ffmpeg 自己查找）
        return name

    def _apply_template_overlay(
        self,
        video: Path,
        dst: Path,
        setting: EditSetting,
        *,
        script_title: str = "",
        script_content: str = "",
    ) -> None:
        """将模板媒体和文字层作为最后一个视频滤镜叠加。

        模板从第二帧开始显示（enable='gte(n,1)'），第一帧留给封面图。
        """
        # 从所有模板层中提取媒体路径和对应层配置
        template_layers_raw = [
            layer for layer in getattr(setting, "template_layers", [])
            if isinstance(layer, dict)
        ]
        # 构建媒体路径到层配置的映射
        media_with_layers: list[tuple[Path, dict]] = []
        for layer in template_layers_raw:
            preview_type = str(layer.get("preview_type", "纯文本"))
            if preview_type == "图片":
                media_paths = layer.get("media_paths", [])
                if isinstance(media_paths, list):
                    for media_path in media_paths:
                        media = Path(str(media_path)).expanduser()
                        if media.is_file():
                            media_with_layers.append((media, layer))

        # 文本层：过滤出有 text 且不是图片类型的层，或自动取类型的层
        text_layers = []
        for layer in template_layers_raw:
            preview_type = str(layer.get("preview_type", "纯文本"))
            if preview_type == "图片":
                continue
            has_text = bool(str(layer.get("text", "")).strip())
            is_auto = preview_type in ('自动取"标题"列', '自动取"文案"列')
            if has_text or is_auto:
                text_layers.append(layer)

        if not media_with_layers and not text_layers:
            self.on_progress(0, "模板叠加已启用，但没有可用的模板内容")
            shutil.copy2(video, dst)
            return

        duration = probe_duration_seconds(str(video.resolve())) or 0.0
        if duration <= 0:
            shutil.copy2(video, dst)
            return

        inputs: list[str] = ["-i", str(video)]
        filter_parts: list[str] = []
        current = "[0:v]"
        width = max(1, int(getattr(setting, "width", 1080) or 1080))
        height = max(1, int(getattr(setting, "height", 1920) or 1920))

        # 处理媒体文件（图片）叠加 - 从第二帧开始显示
        for idx, (media, layer) in enumerate(media_with_layers, start=1):
            inputs += ["-stream_loop", "-1", "-i", str(media)]
            label = f"[tpl{idx}]"
            # 获取图片缩放
            image_scale = max(
                0.1, int(layer.get("image_scale", 100) or 100)
            ) / 100.0
            media_scale = (
                f"[{idx}:v]scale={width * image_scale:.0f}:{height * image_scale:.0f}:"
                f"force_original_aspect_ratio=decrease,format=rgba{label}"
            )
            # 获取位置信息
            position = str(layer.get("position", "bottom"))
            position = {"顶部": "top", "居中": "center", "底部": "bottom"}.get(
                position, position
            )
            if position == "top":
                y_expr = str(max(0, int(layer.get("margin_y", 40) or 40)))
            elif position == "center":
                offset_center = int(layer.get("offset_center", 0) or 0)
                y_expr = f"(main_h-overlay_h)/2+{offset_center}"
            else:
                y_expr = f"main_h-overlay_h-{max(0, int(layer.get('offset_bottom', 60) or 60))}"
            align = str(layer.get("text_align", "center"))
            margin_x = max(0, int(layer.get("margin_x", 24) or 24))
            if align == "left":
                x_expr = str(margin_x)
            elif align == "right":
                x_expr = f"main_w-overlay_w-{margin_x}"
            else:
                x_expr = "(main_w-overlay_w)/2"
            filter_parts.append(media_scale)
            output = f"[ov{idx}]"
            # 添加 enable='gte(n,1)' 使图片只从第二帧开始显示
            filter_parts.append(
                f"{current}{label}overlay={x_expr}:{y_expr}:enable='gte(n,1)'{output}"
            )
            current = output

        # 处理文本层叠加 - 从第二帧开始显示
        for t_idx, layer in enumerate(text_layers):
            text = str(layer.get("text", "")).strip()
            preview_type = str(layer.get("preview_type", "纯文本"))
            if preview_type == "随机文本":
                candidates = [
                    line.strip() for line in text.splitlines() if line.strip()
                ]
                text = random.choice(candidates) if candidates else ""
            elif preview_type == '自动取"标题"列':
                text = script_title.strip()
            elif preview_type == '自动取"文案"列':
                text = script_content.strip()
            if not text:
                continue
            max_chars = max(1, int(layer.get("max_chars_per_line", 12) or 12))
            # 与预览保持一致：保留原有换行，只对超长行按字符数换行
            wrapped_lines: list[str] = []
            for raw_line in text.splitlines() or [""]:
                if not raw_line:
                    wrapped_lines.append("")
                    continue
                wrapped_lines.extend(
                    raw_line[pos : pos + max_chars]
                    for pos in range(0, len(raw_line), max_chars)
                )
            text = "\n".join(wrapped_lines)
            text_file = self._work / f"template_text_{t_idx}.txt"
            text_file.write_text(text, encoding="utf-8")
            # 解析字体为 ffmpeg 可用的路径
            font_name = str(layer.get("font", "Microsoft YaHei"))
            bold = bool(layer.get("bold", False))
            italic = bool(layer.get("italic", False))
            font = self._resolve_font(font_name, bold=bold, italic=italic)
            size = max(8, int(layer.get("size", 60) or 60))
            color = str(layer.get("color", "#FFFFFF")) or "#FFFFFF"
            stroke_w = max(0, int(layer.get("stroke", 0) or 0))
            stroke_color = str(layer.get("stroke_color", "#000000")) or "#000000"
            position = str(layer.get("position", "bottom"))
            position_aliases = {"顶部": "top", "居中": "center", "底部": "bottom"}
            position = position_aliases.get(position, position)
            if position == "top":
                y_expr = str(max(0, int(layer.get("margin_y", 40) or 40)))
            elif position == "center":
                offset_center = int(layer.get("offset_center", 0) or 0)
                y_expr = f"(h-text_h)/2+{offset_center}"
            else:
                y_expr = f"h-text_h-{max(0, int(layer.get('offset_bottom', 60) or 60))}"
            align = str(layer.get("text_align", "center"))
            margin_x = max(0, int(layer.get("margin_x", 24) or 24))
            if align == "left":
                x_expr = str(margin_x)
                text_align = "left"
            elif align == "right":
                x_expr = str(max(0, width - margin_x))
                text_align = "right"
            else:
                x_expr = "(w-text_w)/2"
                text_align = "center"
            output = f"[txt{t_idx}]"
            # 添加 enable='gte(n,1)' 使文字只从第二帧开始显示
            escaped_font = self._escape_filter_path(font)
            escaped_text = self._escape_filter_path(str(text_file))
            line_spacing = -max(0, int(size * 0.7))
            filter_parts.append(
                f"{current}drawtext=textfile='{escaped_text}':fontfile='{escaped_font}':"
                f"fontsize={size}:fontcolor={color}:borderw={stroke_w}:"
                f"bordercolor={stroke_color}:line_spacing={line_spacing}:"
                f"text_align={text_align}:"
                f"x={x_expr}:y={y_expr}:"
                f"enable='gte(n,1)'{output}"
            )
            current = output

        filter_str = ";".join(filter_parts)
        print(f"[DEBUG] template filter_complex: {filter_str[:500]}", flush=True)
        print(f"[DEBUG] template inputs count: {len(inputs)}", flush=True)
        args = [
            *inputs,
            "-filter_complex",
            filter_str,
            "-map",
            current,
            "-map",
            "0:a?",
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(dst),
        ]
        code, log = run_ffmpeg(args, is_cancelled=self.is_cancelled)
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            print(f"[DEBUG] 模板叠加失败（code={code}）：{log[-500:]}", flush=True)
            self.on_progress(0, f"模板叠加失败（code={code}）：{log[-300:]}")
            shutil.copy2(video, dst)
        else:
            print(f"[DEBUG] 模板叠加成功: {dst}", flush=True)
            self.on_progress(0, "模板叠加成功")

    def _burn_subtitles(
        self,
        video: Path,
        dst: Path,
        text: str,
        duration: float,
    ) -> None:
        s = self.setting
        width = max(1, int(getattr(s, "width", 1080) or 1080))
        height = max(1, int(getattr(s, "height", 1920) or 1920))

        # 解析字体（粗体/斜体通过字体文件映射，与封面/模板一致）
        font_name = str(s.font_family or "STKaiti").replace("'", "")
        bold = bool(s.bold)
        italic = bool(s.italic)
        font = self._resolve_font(font_name, bold=bold, italic=italic)
        escaped_font = self._escape_filter_path(font)

        font_size = max(8, int(s.font_size))
        color = str(s.font_color or "#FFFF00")
        stroke_w = max(0, int(s.stroke_size))
        stroke_color = str(s.stroke_color or "#000000")
        shadow_dist = max(0, int(getattr(s, "shadow_distance", 0) or 0))
        shadow_color = str(getattr(s, "shadow_color", "#000000") or "#000000")
        margin = max(0, int(s.subtitle_margin))
        sub_pos = getattr(s, "sub_vertical_position", "bottom") or "bottom"

        # P1：字幕字号/边距微抖（改版式指纹，不改文案）—— drawtext 使用像素单位，与封面一致不设硬上限
        if self._dedup_on("dedup_subtitle_jitter"):
            var = self._variation
            if var is None:
                var = make_variation_profile()
                self._variation = var
            font_size = max(8, font_size + int(var.sub_font_delta))
            margin = max(0, margin + int(var.sub_margin_delta))

        # 根据字号和视频宽度动态计算每行最大字数（中文字符宽度约等于字号）
        available_w = max(100, width - 48)
        max_chars = max(6, int(available_w / font_size * 0.88))

        # 获取时间对齐的字幕条目
        cues = build_voice_aligned_cues(
            text,
            duration=max(0.5, float(duration)),
            setting=s,
            max_chars=max_chars,
            timeline=getattr(self, "_voice_timeline", None) or None,
        )
        if not cues:
            shutil.copy2(video, dst)
            return

        # 位置 y 表达式（与封面/模板 drawtext 一致）
        if sub_pos == "top":
            y_expr = str(margin)
        elif sub_pos == "center":
            y_expr = f"(h-text_h)/2+{margin}"
        else:
            y_expr = f"h-text_h-{margin}"

        line_spacing = -max(0, int(font_size * 0.7))

        # 逐条生成 drawtext 滤镜，通过 enable=between(t,start,end) 控制显示时段
        vf_parts: list[str] = []
        for i, (cue_text, (start, end)) in enumerate(cues):
            display = _two_line(cue_text, max_chars)
            if not display.strip():
                display = " "
            text_file = self._work / f"sub_cue_{i}.txt"
            text_file.write_text(display, encoding="utf-8")
            escaped_text = self._escape_filter_path(str(text_file))

            # enable 表达式中的逗号需转义为 \,
            enable = f"between(t\\,{start:.3f}\\,{end:.3f})"

            dt = (
                f"drawtext=textfile='{escaped_text}':fontfile='{escaped_font}':"
                f"fontsize={font_size}:fontcolor={color}:"
                f"borderw={stroke_w}:bordercolor={stroke_color}:"
            )
            if shadow_dist > 0:
                dt += (
                    f"shadowx={shadow_dist}:shadowy={shadow_dist}:"
                    f"shadowcolor={shadow_color}:"
                )
            dt += (
                f"line_spacing={line_spacing}:text_align=center:"
                f"x=(w-text_w)/2:y={y_expr}:"
                f"enable='{enable}'"
            )
            vf_parts.append(dt)

        vf = ",".join(vf_parts)
        args = [
            "-i",
            str(video),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            str(dst),
        ]

        def _prog(line: str) -> None:
            t = parse_ffmpeg_time(line)
            if t is not None and duration > 0:
                pct = min(99.0, 70 + 25 * (t / duration))
                self.on_progress(pct, f"字幕渲染 {t:.1f}/{duration:.1f}s")

        code, log = run_ffmpeg(
            args, on_stderr_line=_prog, is_cancelled=self.is_cancelled
        )
        if code == -9:
            raise ComposeCancelled()
        if code != 0 or not dst.is_file():
            print(f"[DEBUG] 字幕烧录失败（code={code}）：{log[-500:]}", flush=True)
            self.on_progress(0, f"字幕烧录失败，跳过：{log[-300:]}")
            shutil.copy2(video, dst)
