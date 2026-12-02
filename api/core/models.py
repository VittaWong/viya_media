"""合成任务数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class EditSetting:
    """右侧设置面板收集的全部参数。"""

    # 剪辑规则
    mode: str = "随机剪辑"
    transition: str = "随机转场"
    transition_duration: float = 1.0
    intro_effect: str = "黑场顺时针时钟擦除"
    intro_duration: float = 1.0
    voice_volume: float = 2.0
    tts_volume: float = 1.0
    bgm_volume: float = 0.5
    template_enabled: bool = False
    template_preview_type: str = "纯文本"
    template_image_scale: int = 100
    template_media_paths: list[str] = field(default_factory=list)
    template_layers: list[dict[str, object]] = field(default_factory=list)
    cover_enabled: bool = False
    cover_preview_type: str = "图片"
    cover_media_paths: list[str] = field(default_factory=list)
    cover_layers: list[dict[str, object]] = field(default_factory=list)
    cover_mask_enabled: bool = True
    cover_mask_opacity: int = 10
    ai_bgm_enabled: bool = False
    ai_bgm_prompt: str = ""
    ai_bgm_output_dir: str = ""
    use_resolution: bool = True
    width: int = 1080
    height: int = 1920

    # 配音（仅 Edge-TTS）
    speaker: str = "01.云健 男声（默认）"
    speech_rate: int = 0
    pitch: int = 0
    auto_voice: bool = True
    preview_text: str = ""
    pause_head: float = 0.3
    pause_tail: float = 0.0
    pause_para: float = 0.0  # 换行硬停顿

    # 字幕（有文案时一律从文案生成，无单独开关）—— 字号/边距均为视频分辨率下的像素值（与封面 drawtext 一致）
    subtitle_enabled: bool = True
    font_family: str = "STKaiti"
    font_size: int = 110
    font_color: str = "#FFFF00"
    bold: bool = True
    italic: bool = False
    stroke_size: int = 2
    stroke_color: str = "#000000"
    shadow_distance: int = 0
    shadow_color: str = "#FFFF00"
    subtitle_margin: int = 600
    subtitle_bg: bool = False
    subtitle_entry_effect: str = "无"
    sub_vertical_position: str = "bottom"

    # 去重设置（勾选才应用；默认全开）
    dedup_composition: bool = True  # 轻微构图 / Ken Burns
    dedup_bgm_volume: bool = True  # BGM 音量微差
    dedup_bgm_duck: bool = True  # BGM 人声闪避曲线
    dedup_export_video: bool = True  # 导出画面轻滤镜（亮度/对比/噪点）
    dedup_export_audio: bool = True  # 导出音频轻 EQ/压缩
    dedup_export_encode: bool = True  # 编码参数与元数据差异化
    # P0
    dedup_bgm_start: bool = True  # BGM 起点随机
    dedup_bgm_rotate: bool = True  # 多首 BGM 按任务轮换
    dedup_entry_jitter: bool = True  # 视频切入点抖动
    dedup_trans_duration: bool = True  # 每刀转场时长微随机
    dedup_color_shift: bool = True  # 色相/饱和/伽马微偏
    dedup_geo_crop: bool = True  # 输出几何微裁再 pad
    dedup_tail_pad: bool = True  # 片尾时长微抖
    # P1（不含镜像）
    dedup_micro_rotate: bool = True  # 微旋转 ±0.5° 级 + 放大裁边
    dedup_audio_tempo: bool = True  # 成片音画极轻 tempo（同步）
    dedup_subtitle_jitter: bool = True  # 字幕字号/边距微抖
    dedup_sharpen_blur: bool = True  # 锐化或轻模糊二选一


@dataclass
class MaterialSelection:
    """用户勾选的素材路径。"""

    scripts: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    draft_images: list[str] = field(default_factory=list)
    bgms: list[str] = field(default_factory=list)

    def total(self) -> int:
        return len(self.scripts) + len(self.videos) + len(self.images) + len(self.draft_images) + len(self.bgms)

    def has_visual(self) -> bool:
        return bool(self.videos or self.images or self.draft_images)


@dataclass
class ComposeRequest:
    """一次合成请求。"""

    selection: MaterialSelection
    setting: EditSetting
    export_dir: str

    def export_path(self) -> Path:
        return Path(self.export_dir).expanduser()


@dataclass
class ComposeResult:
    """合成结果。"""

    ok: bool
    outputs: list[str] = field(default_factory=list)
    message: str = ""
    cancelled: bool = False


# ---------------------------------------------------------------------------
# 批量作图
# ---------------------------------------------------------------------------


@dataclass
class ImageTextLayer:
    """批量作图单层文本（由模板设置收集）。"""

    name: str = "文本层"
    sample_mode: str = "plain"  # plain | random
    sample_text: str = "示例文案"
    font_family: str = "STKaiti"
    font_size: int = 60
    font_color: str = "#FFFFFF"
    stroke_size: int = 2
    stroke_color: str = "#000000"
    text_position: str = "bottom"  # top / center / bottom
    text_align: str = "center"  # left / center / right
    margin_x: int = 24
    margin_y: int = 50  # 距顶部（垂直位置为顶部时）
    offset_bottom: int = 50  # 距底部
    offset_center: int = 0  # 居中偏移（垂直位置为居中时）
    max_chars_per_line: int = 12
    bold: bool = False
    italic: bool = False
    effect: str = "none"  # none | blink | type_right | random（仅 GIF）
    # 运行时去重注入（界面不暴露，导出时写入）
    letter_spacing: float = 0.0  # 字距 px
    shadow_dx: int = 0
    shadow_dy: int = 0
    shadow_alpha: int = 0
    text_tilt: float = 0.0  # 文字层倾斜角度


@dataclass
class ImageEditSetting:
    """批量作图设置。"""

    width: int = 500
    height: int = 500
    # 底图适配：cover 裁切铺满 / contain 完整显示留边 / stretch 拉伸
    fit_mode: str = "cover"
    bg_color: str = "#000000"  # contain 留边时内部使用，界面不再暴露

    # 多层文本模板（优先）；旧字段保留兼容
    text_layers: list[ImageTextLayer] = field(default_factory=list)

    # 文案排版（兼容旧单层逻辑）
    font_family: str = "STKaiti"
    font_size: int = 60
    font_color: str = "#FFFF00"  # 主标题默认黄字
    stroke_size: int = 3
    stroke_color: str = "#000000"  # 黑色描边
    # 垂直位置：top / center / bottom
    text_position: str = "bottom"
    text_align: str = "center"
    margin_x: int = 24
    margin_y: int = 60  # 底部定位时表示距底部像素
    line_spacing: float = 1.35
    max_chars_per_line: int = 12  # 最小可设 1

    # 多底图策略：cycle 循环 / random 随机 / first 固定第一张（界面不暴露，默认 cycle）
    image_pick: str = "cycle"
    generation_count: int = 0  # 0=全部生成，否则按指定数量生成
    export_format: str = "jpg"  # png | jpg | gif
    preview_text: str = ""

    # 去重设置（勾选才应用）
    # 底图 / 文件类默认开；会明显改文字观感的文本类默认关
    dedup_font_size: bool = False  # 字号微抖（改文字观感，默认关）
    dedup_margin: bool = False  # 边距 / 距底微抖（默认关）
    dedup_stroke: bool = False  # 描边粗细微抖（默认关）
    dedup_color: bool = False  # 文字颜色偏移（默认关）
    dedup_crop: bool = True  # 底图裁切偏移（cover）
    dedup_brightness: bool = True  # 明亮度微调（仅底图）
    dedup_max_chars: bool = False  # 每行字数微抖（默认关）
    dedup_line_spacing: bool = False  # 行距微抖（默认关）
    dedup_stroke_color: bool = False  # 描边颜色微偏（默认关）
    dedup_bg_color_shift: bool = True  # 底图色调综合微偏（兼容旧项）
    dedup_bg_noise: bool = True  # 底图细噪点
    dedup_bg_sharpen_blur: bool = True  # 底图锐化或轻模糊
    dedup_micro_rotate: bool = True  # 底图微旋转 + 放大裁边（文字不受影响）
    dedup_mirror: bool = True  # 底图随机水平翻转（文字不受影响）
    dedup_gif_timing: bool = True  # GIF 帧时长微抖
    dedup_export_quality: bool = True  # JPG 质量 / 编码参数微差
    # —— 扩展去重（元数据 / OCR 排版 / 滤镜 / 装饰 / 批次策略）——
    dedup_strip_exif: bool = True  # 清除 EXIF / 写入差异化元数据
    dedup_resolution_jitter: bool = True  # 底图分辨率微差（文字按最终尺寸清晰绘制）
    dedup_letter_spacing: bool = False  # 字距微抖（默认关）
    dedup_text_shadow: bool = False  # 文字阴影偏移（默认关）
    dedup_text_tilt: bool = False  # 文字层轻微倾斜（默认关）
    dedup_filter_preset: bool = True  # 滤镜预设轮换（仅底图）
    dedup_corner_decor: bool = True  # 角落装饰色块（仅底图）
    dedup_bottom_gradient: bool = True  # 底部渐变条（仅底图，画在文字下）
    dedup_double_encode: bool = True  # 二次 JPEG 压缩 / 子采样差异
    dedup_force_unique_text: bool = True  # 同批随机文案尽量不重复
    dedup_bg_rotate_pick: bool = True  # 多底图优先轮换（避免同底连发）
    # —— 核心视觉 / 文件哈希（均不破坏文字清晰度）——
    dedup_scale: bool = True  # 底图缩放微抖
    dedup_hue: bool = True  # 底图色相偏移
    dedup_saturation: bool = True  # 底图饱和度微调
    dedup_md5: bool = True  # MD5 差异化（底图四角 + 文件 comment）

    def effective_layers(self) -> list[ImageTextLayer]:
        """返回待绘制文本层；无多层时回退到旧单层字段。"""
        if self.text_layers:
            return list(self.text_layers)
        return [
            ImageTextLayer(
                name="主标题",
                sample_mode="plain",
                sample_text=(self.preview_text or "").strip() or "示例文案",
                font_family=self.font_family or "STKaiti",
                font_size=int(self.font_size or 40),
                font_color=self.font_color or "#FFFF00",
                stroke_size=int(self.stroke_size or 0),
                stroke_color=self.stroke_color or "#000000",
                text_position=self.text_position or "bottom",
                text_align=self.text_align or "center",
                margin_x=int(self.margin_x or 0),
                margin_y=int(self.margin_y or 0),
                offset_bottom=int(self.margin_y or 0),
                max_chars_per_line=int(self.max_chars_per_line or 12),
            )
        ]


@dataclass
class ImageMaterialSelection:
    """作图勾选素材（仅图片底图）。"""

    images: list[str] = field(default_factory=list)
    # 兼容旧字段，不再使用
    scripts: list[str] = field(default_factory=list)

    def total(self) -> int:
        return len(self.images)


@dataclass
class ImageComposeRequest:
    """一次批量作图请求。"""

    selection: ImageMaterialSelection
    setting: ImageEditSetting
    export_dir: str

    def export_path(self) -> Path:
        return Path(self.export_dir).expanduser()


@dataclass
class ImageComposeResult:
    """作图结果。"""

    ok: bool
    outputs: list[str] = field(default_factory=list)
    message: str = ""
    cancelled: bool = False
