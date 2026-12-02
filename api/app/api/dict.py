"""前端所需的静态选项 / 默认设置。"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter

from api.app.converters import dataclass_to_dict
from api.app.schemas import ApiResponse, DraftTemplateSequenceBody, api_error
from api.core.article_template import template_options
from api.core.video_draft_template import TEMPLATE_DIR, available_template_options
from api.core.models import EditSetting, ImageEditSetting, ImageTextLayer
from api.core.tts import SPEAKER_PROFILES
from api.services import draft_service
from api.services.app_setting import get_image_dedup, get_image_rule, get_video_dedup
from api.services.catalog import open_in_explorer

router = APIRouter(prefix="/dict", tags=["dict"])


VIDEO_DEDUP_OPTIONS = [
    {"key": "dedup_composition", "label": "轻微构图变化（随机裁切 / 微缩放平移 · Ken Burns）", "default": True},
    {"key": "dedup_bgm_volume", "label": "BGM 音量微差", "default": True},
    {"key": "dedup_bgm_duck", "label": "BGM 人声闪避（ducking 曲线变化）", "default": True},
    {"key": "dedup_export_video", "label": "导出画面轻滤镜（亮度 / 对比 / 细噪点）", "default": True},
    {"key": "dedup_export_audio", "label": "导出音频轻处理（EQ / 压缩）", "default": True},
    {"key": "dedup_export_encode", "label": "编码与元数据差异化（CRF / preset / 标签等）", "default": True},
    {"key": "dedup_bgm_start", "label": "BGM 起点随机（同曲不同入点）", "default": True},
    {"key": "dedup_bgm_rotate", "label": "多首 BGM 轮换（按任务切换）", "default": True},
    {"key": "dedup_entry_jitter", "label": "视频切入点抖动（每段随机 -ss 0.05～0.4s）", "default": True},
    {"key": "dedup_trans_duration", "label": "转场时长每刀微随机（相对设置值抖动）", "default": True},
    {"key": "dedup_color_shift", "label": "色彩微偏（色相 / 饱和 / 伽马）", "default": True},
    {"key": "dedup_geo_crop", "label": "几何微裁（边缘 0～2px 裁切再 pad）", "default": True},
    {"key": "dedup_tail_pad", "label": "片尾时长微抖（极短黑场或微裁）", "default": True},
    {"key": "dedup_micro_rotate", "label": "微旋转（约 ±0.3°～0.8° + 放大裁边）", "default": True},
    {"key": "dedup_audio_tempo", "label": "成片音画极轻变速（tempo 同步，约 ±1.5%）", "default": True},
    {"key": "dedup_subtitle_jitter", "label": "字幕字号 / 边距微抖", "default": True},
    {"key": "dedup_sharpen_blur", "label": "锐化或轻模糊（每任务二选一）", "default": True},
]


IMAGE_DEDUP_OPTIONS = [
    {"section": "文本去重（可能轻微改变文字排版）", "list": [
        {"key": "dedup_font_size", "label": "字号微抖（±2～4pt）", "default": False},
        {"key": "dedup_margin", "label": "边距微抖（左右 / 距顶 / 距底轻微偏移）", "default": False},
        {"key": "dedup_stroke", "label": "描边粗细微抖（±1px）", "default": False},
        {"key": "dedup_color", "label": "文字颜色轻微偏移（RGB 微差）", "default": False},
        {"key": "dedup_stroke_color", "label": "描边颜色轻微偏移", "default": False},
        {"key": "dedup_max_chars", "label": "每行字数微抖（±1）", "default": False},
        {"key": "dedup_line_spacing", "label": "行距微抖（约 ±5%）", "default": False},
        {"key": "dedup_letter_spacing", "label": "字距微抖（字符间距轻微变化）", "default": False},
        {"key": "dedup_text_shadow", "label": "文字阴影偏移（位置 / 透明度微差）", "default": False},
        {"key": "dedup_text_tilt", "label": "文字层轻倾斜（已禁用）", "default": False, "disabled": True},
    ]},
    {"section": "底图视觉去重（不改变文字清晰度）", "list": [
        {"key": "dedup_force_unique_text", "label": "同批随机文案尽量不重复", "default": True},
        {"key": "dedup_scale", "label": "缩放微抖（约 0.96～1.06 后中心裁回）", "default": True},
        {"key": "dedup_hue", "label": "色相偏移（HSV，约 ±12°）", "default": True},
        {"key": "dedup_saturation", "label": "饱和度微调（约 ±14%）", "default": True},
        {"key": "dedup_brightness", "label": "明亮度微调（约 ±10%）", "default": True},
        {"key": "dedup_mirror", "label": "随机水平翻转（约 50%，仅底图）", "default": True},
        {"key": "dedup_crop", "label": "底图裁切偏移（cover 时焦点微移）", "default": True},
        {"key": "dedup_bg_color_shift", "label": "底图色调综合微偏（兼容项）", "default": True},
        {"key": "dedup_filter_preset", "label": "滤镜预设轮换（暖色 / 冷色 / 褪色等）", "default": True},
        {"key": "dedup_bg_noise", "label": "底图细噪点", "default": True},
        {"key": "dedup_bg_sharpen_blur", "label": "底图锐化或轻模糊（每张二选一）", "default": True},
        {"key": "dedup_micro_rotate", "label": "底图微旋转（约 ±0.4°～1.0° + 放大裁边）", "default": True},
        {"key": "dedup_corner_decor", "label": "角落装饰色块（画在文字下方）", "default": True},
        {"key": "dedup_bottom_gradient", "label": "底部渐变条（画在文字下方）", "default": True},
        {"key": "dedup_bg_rotate_pick", "label": "多底图优先轮换（避免同底连发）", "default": True},
    ]},
    {"section": "文件与导出差异（不改变文字像素）", "list": [
        {"key": "dedup_md5", "label": "MD5 差异化（底图四角 + 文件 comment）", "default": True},
        {"key": "dedup_strip_exif", "label": "清除 EXIF 并写入差异化元数据", "default": True},
        {"key": "dedup_resolution_jitter", "label": "底图分辨率微差（±1～3px）", "default": True},
        {"key": "dedup_double_encode", "label": "二次 JPEG 压缩 / 子采样差异", "default": True},
        {"key": "dedup_gif_timing", "label": "GIF 帧时长微抖", "default": True},
        {"key": "dedup_export_quality", "label": "导出质量微差（JPG 质量 / PNG 压缩）", "default": True},
    ]},
]


def video_dedup_labels() -> dict[str, str]:
    return {str(item["key"]): str(item["label"]) for item in VIDEO_DEDUP_OPTIONS}


def image_dedup_labels() -> dict[str, str]:
    labels: dict[str, str] = {}
    for section in IMAGE_DEDUP_OPTIONS:
        for item in section["list"]:
            labels[str(item["key"])] = str(item["label"])
    return labels


@router.get("/get_draft_template_sequence")
def get_draft_template_sequence(material_type: str = "") -> ApiResponse:
    mt = material_type if material_type in {"image", "video"} else None
    return ApiResponse(data=draft_service.current_template_sequence(mt))


@router.post("/edit_draft_template_sequence")
def set_draft_template_sequence(body: DraftTemplateSequenceBody) -> ApiResponse:
    try:
        sequence = draft_service.set_template_sequence(body.template, body.material_type)
    except ValueError as exc:
        return api_error(str(exc))
    return ApiResponse(data=sequence, message="当前模板顺序已更新")


@router.post("/open_draft_template_dir")
def open_draft_template_dir() -> ApiResponse:
    open_in_explorer(TEMPLATE_DIR)
    return ApiResponse(message="已打开模板目录", data={"path": str(TEMPLATE_DIR)})


@router.get("/get_options")
def get_options() -> ApiResponse:
    return ApiResponse(
        data={
            "workspaces": [
                {"key": "video", "label": "视频剪辑"},
                {"key": "videoDraft", "label": "视频剪辑(剪映草稿)"},
                {"key": "image", "label": "批量作图"},
                {"key": "music", "label": "歌曲"},
                {"key": "setting", "label": "设置"},
            ],
            "materialCategories": {
                "video": ["文案素材", "视频素材", "音乐素材"],
                "videoDraft": ["文案素材", "视频素材", "音乐素材", "视频图片素材"],
                "videoAI": ["文案素材", "音乐素材"],
                "article": ["文章素材", "仿文管理", "爆文列表", "人设管理", "类目管理", "关键词管理", "模板设置"],
                "image": ["图片提示词", "作图设置"],
                "imageMaterial": [],
                "music": ["歌词素材", "歌曲素材"],
            },
            "articleTemplates": template_options(),
            "draftTemplates": [
                {"value": "random", "label": "随机", "hint": "每次从全部可用模板中随机选择"},
                {"value": "sequence", "label": "按模板顺序", "hint": "每成功生成一个草稿后切换到下一个模板，末尾循环"},
                *available_template_options(),
            ],
            "clipModes": ["随机剪辑", "顺序剪辑"],
            "transitions": ["随机转场", "淡入淡出", "溶解", "推拉", "顺时针时钟擦除", "无转场"],
            "introEffects": [
                "随机开场",
                "黑场顺时针时钟擦除",
                "黑场淡入",
                "无开场特效",
                "淡入",
                "白场淡入",
            ],
            "subtitlePositions": [
                {"label": "顶部", "value": "top"},
                {"label": "居中", "value": "center"},
                {"label": "底部", "value": "bottom"},
            ],
            "subtitleEntryEffects": ["无", "淡入", "上滑", "下滑"],
            "fonts": ["STKaiti", "SimSun", "SimHei", "Microsoft YaHei", "KaiTi"],
            "colors": [
                "#FFFF00",
                "#FFFFFF",
                "#000000",
                "#FF0000",
                "#00FF00",
                "#00FFFF",
                "#FF00FF",
                "#FFA500",
            ],
            "imageFitModes": [
                {"label": "裁切铺满 (cover)", "value": "cover"},
                {"label": "完整显示 (contain)", "value": "contain"},
                {"label": "拉伸 (stretch)", "value": "stretch"},
            ],
            "imageFormats": [
                {"label": "GIF", "value": "gif"},
                {"label": "PNG", "value": "png"},
                {"label": "JPG", "value": "jpg"},
            ],
            "imageEffects": [
                {"label": "无", "value": "none"},
                {"label": "闪烁", "value": "blink"},
                {"label": "从右打字", "value": "type_right"},
                {"label": "随机", "value": "random"},
            ],
            "speakers": [
                {"label": p.label, "edge_voice": p.edge_voice, "hint": p.style_hint}
                for p in SPEAKER_PROFILES
            ],
            "videoDedup": VIDEO_DEDUP_OPTIONS,
            "imageDedup": IMAGE_DEDUP_OPTIONS,
        }
    )


@router.get("/get_default_video_setting")
def default_video_setting() -> ApiResponse:
    data = dataclass_to_dict(EditSetting())
    data.update(get_video_dedup())
    return ApiResponse(data=data)


@router.get("/get_default_image_setting")
def default_image_setting() -> ApiResponse:
    setting = ImageEditSetting(
        text_layers=[
            ImageTextLayer(name="主标题", sample_text="示例文案", font_color="#FFFF00"),
            ImageTextLayer(
                name="副标题",
                sample_text="副标题",
                font_size=36,
                font_color="#FFFFFF",
                text_position="top",
            ),
        ]
    )
    data = dataclass_to_dict(setting)
    data.update(get_image_dedup())
    data.update(get_image_rule())
    return ApiResponse(data=data)
