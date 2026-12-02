"""系统信息与元数据。"""

from __future__ import annotations

from fastapi import APIRouter

from api.config import (
    APP_NAME,
    APP_VERSION,
    IMAGE_MATERIAL_CATEGORIES,
    VIDEO_MATERIAL_CATEGORIES,
    WORKSPACE_IMAGE,
    WORKSPACE_SETTING,
    WORKSPACE_MUSIC,
    WORKSPACE_VIDEO,
    WORKSPACE_VIDEO_DRAFT,
    default_catalog_paths,
)
from api.core.models import EditSetting, ImageEditSetting, ImageTextLayer
from api.core.tts import SPEAKER_PROFILES
from api.app.converters import dataclass_to_dict
from api.app.schemas import ApiResponse

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info", response_model=ApiResponse)
def system_info() -> ApiResponse:
    return ApiResponse(
        data={
            "name": APP_NAME,
            "version": APP_VERSION,
            "workspaces": [
                {"key": WORKSPACE_VIDEO, "label": "视频剪辑"},
                {"key": WORKSPACE_VIDEO_DRAFT, "label": "视频剪辑(剪映草稿)"},
                {"key": WORKSPACE_IMAGE, "label": "批量作图"},
                {"key": WORKSPACE_MUSIC, "label": "歌曲"},
                {"key": WORKSPACE_SETTING, "label": "设置"},
            ],
            "video_material_categories": VIDEO_MATERIAL_CATEGORIES,
            "image_material_categories": IMAGE_MATERIAL_CATEGORIES,
        }
    )


@router.get("/options", response_model=ApiResponse)
def system_options() -> ApiResponse:
    """前端下拉/枚举选项。"""
    return ApiResponse(
        data={
            "video": {
                "modes": ["随机剪辑", "顺序剪辑"],
                "transitions": [
                    "随机转场",
                    "淡入淡出",
                    "溶解",
                    "推拉",
                    "顺时针时钟擦除",
                    "无转场",
                ],
                "intro_effects": [
                    "随机开场",
                    "黑场顺时针时钟擦除",
                    "黑场淡入",
                    "无开场特效",
                    "淡入",
                    "白场淡入",
                ],
                "subtitle_entry_effects": ["无", "淡入", "上移", "缩放"],
                "sub_vertical_positions": [
                    {"label": "顶部", "value": "top"},
                    {"label": "居中", "value": "center"},
                    {"label": "底部", "value": "bottom"},
                ],
                "fonts": [
                    "STKaiti",
                    "SimSun",
                    "SimHei",
                    "Microsoft YaHei",
                    "KaiTi",
                    "FangSong",
                ],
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
                "dedup_list": [
                    {"key": "dedup_composition", "label": "轻微构图变化（Ken Burns）"},
                    {"key": "dedup_bgm_volume", "label": "BGM 音量微差"},
                    {"key": "dedup_bgm_duck", "label": "BGM 人声闪避"},
                    {"key": "dedup_export_video", "label": "导出画面轻滤镜"},
                    {"key": "dedup_export_audio", "label": "导出音频轻处理"},
                    {"key": "dedup_export_encode", "label": "编码与元数据差异化"},
                    {"key": "dedup_bgm_start", "label": "BGM 起点随机"},
                    {"key": "dedup_bgm_rotate", "label": "多首 BGM 轮换"},
                    {"key": "dedup_entry_jitter", "label": "视频切入点抖动"},
                    {"key": "dedup_trans_duration", "label": "转场时长每刀微随机"},
                    {"key": "dedup_color_shift", "label": "色彩微偏"},
                    {"key": "dedup_geo_crop", "label": "几何微裁"},
                    {"key": "dedup_tail_pad", "label": "片尾时长微抖"},
                    {"key": "dedup_micro_rotate", "label": "微旋转"},
                    {"key": "dedup_audio_tempo", "label": "成片音画极轻变速"},
                    {"key": "dedup_subtitle_jitter", "label": "字幕字号/边距微抖"},
                    {"key": "dedup_sharpen_blur", "label": "锐化或轻模糊"},
                ],
            },
            "image": {
                "fit_modes": [
                    {"label": "裁切铺满 (cover)", "value": "cover"},
                    {"label": "完整显示 (contain)", "value": "contain"},
                    {"label": "拉伸 (stretch)", "value": "stretch"},
                ],
                "export_formats": [
                    {"label": "GIF", "value": "gif"},
                    {"label": "PNG", "value": "png"},
                    {"label": "JPG", "value": "jpg"},
                ],
                "generation_rules": [
                    {"label": "全部", "value": "all"},
                    {"label": "固定数量", "value": "fixed"},
                ],
                "text_positions": [
                    {"label": "顶部", "value": "top"},
                    {"label": "居中", "value": "center"},
                    {"label": "底部", "value": "bottom"},
                ],
                "text_aligns": [
                    {"label": "左", "value": "left"},
                    {"label": "中", "value": "center"},
                    {"label": "右", "value": "right"},
                ],
                "effects": [
                    {"label": "无", "value": "none"},
                    {"label": "闪烁", "value": "blink"},
                    {"label": "从右打字", "value": "type_right"},
                    {"label": "随机", "value": "random"},
                ],
                "dedup_sections": [
                    {
                        "title": "文本去重",
                        "list": [
                            {"key": "dedup_font_size", "label": "字号微抖"},
                            {"key": "dedup_margin", "label": "边距微抖"},
                            {"key": "dedup_stroke", "label": "描边粗细微抖"},
                            {"key": "dedup_color", "label": "文字颜色轻微偏移"},
                            {"key": "dedup_stroke_color", "label": "描边颜色轻微偏移"},
                            {"key": "dedup_max_chars", "label": "每行字数微抖"},
                            {"key": "dedup_line_spacing", "label": "行距微抖"},
                            {"key": "dedup_letter_spacing", "label": "字距微抖"},
                            {"key": "dedup_text_shadow", "label": "文字阴影偏移"},
                            {
                                "key": "dedup_text_tilt",
                                "label": "文字层轻倾斜",
                                "disabled": True,
                            },
                        ],
                    },
                    {
                        "title": "底图视觉去重",
                        "list": [
                            {
                                "key": "dedup_force_unique_text",
                                "label": "同批随机文案尽量不重复",
                            },
                            {"key": "dedup_scale", "label": "缩放微抖"},
                            {"key": "dedup_hue", "label": "色相偏移"},
                            {"key": "dedup_saturation", "label": "饱和度微调"},
                            {"key": "dedup_brightness", "label": "明亮度微调"},
                            {"key": "dedup_mirror", "label": "随机水平翻转"},
                            {"key": "dedup_crop", "label": "底图裁切偏移"},
                            {
                                "key": "dedup_bg_color_shift",
                                "label": "底图色调综合微偏",
                            },
                            {"key": "dedup_filter_preset", "label": "滤镜预设轮换"},
                            {"key": "dedup_bg_noise", "label": "底图细噪点"},
                            {
                                "key": "dedup_bg_sharpen_blur",
                                "label": "底图锐化或轻模糊",
                            },
                            {"key": "dedup_micro_rotate", "label": "底图微旋转"},
                            {"key": "dedup_corner_decor", "label": "角落装饰色块"},
                            {"key": "dedup_bottom_gradient", "label": "底部渐变条"},
                            {
                                "key": "dedup_bg_rotate_pick",
                                "label": "多底图优先轮换",
                            },
                        ],
                    },
                    {
                        "title": "文件与导出差异",
                        "list": [
                            {"key": "dedup_md5", "label": "MD5 差异化"},
                            {"key": "dedup_strip_exif", "label": "清除 EXIF"},
                            {
                                "key": "dedup_resolution_jitter",
                                "label": "底图分辨率微差",
                            },
                            {
                                "key": "dedup_double_encode",
                                "label": "二次 JPEG 压缩",
                            },
                            {"key": "dedup_gif_timing", "label": "GIF 帧时长微抖"},
                            {
                                "key": "dedup_export_quality",
                                "label": "导出质量微差",
                            },
                        ],
                    },
                ],
            },
            "speakers": [
                {
                    "label": p.label,
                    "voice": p.edge_voice,
                    "hint": p.style_hint,
                }
                for p in SPEAKER_PROFILES
            ],
            "catalog_keys": list(default_catalog_paths().keys()),
        }
    )


@router.get("/defaults", response_model=ApiResponse)
def system_defaults() -> ApiResponse:
    """默认表单状态，与 dataclass 默认值一致。"""
    default_layer = ImageTextLayer(name="主标题", sample_text="示例文案")
    image_defaults = ImageEditSetting(text_layers=[default_layer])
    return ApiResponse(
        data={
            "video_setting": dataclass_to_dict(EditSetting()),
            "image_setting": dataclass_to_dict(image_defaults),
            "catalog_paths": default_catalog_paths(),
        }
    )
