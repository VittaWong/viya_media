"""请求 / 响应 Pydantic 模型（与 core.models 字段对齐）。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ApiResponse(BaseModel):
    code: int = 200
    message: str = ""
    data: Any = None


def api_payload(code: int, message: str = "", data: Any = None) -> dict[str, Any]:
    return {"code": int(code), "message": str(message or ""), "data": data}


def api_error(message: str, data: Any = None, status_code: int = 400) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=api_payload(status_code, message or "请求失败", data),
    )


class CatalogPathsBody(BaseModel):
    paths: dict[str, str]


class ConfigEditBody(BaseModel):
    model_config = {"extra": "allow"}
    zhipu_api_key: Optional[str] = None
    ai_setting: Optional[dict[str, Any]] = None
    cimi_account: Optional[dict[str, Any]] = None
    baidu_pan_cookie: Optional[str] = None
    baidu_pan_pwd: Optional[str] = None
    comfyui_setting: Optional[dict[str, Any]] = None
    comfyui_draft_setting: Optional[dict[str, Any]] = None
    article_image_setting: Optional[dict[str, Any]] = None
    dedup_video: Optional[dict[str, Any]] = None
    dedup_image: Optional[dict[str, Any]] = None
    image_rule: Optional[dict[str, Any]] = None
    video_ai_rule: Optional[dict[str, Any]] = None
    xhs_account: Optional[dict[str, Any]] = None


class ScriptCreateBody(BaseModel):
    title: str
    content: str
    voiceover: str = ""
    comment: str = ""
    subtitle1: str = ""
    subtitle2: str = ""


class ScriptUpdateBody(ScriptCreateBody):
    id: Union[int, str]


class ScriptEnabledBody(BaseModel):
    ids: list[Union[int, str]] = Field(default_factory=list)
    enabled: bool


class VideoAiScriptCreateBody(BaseModel):
    """AI 视频文案：content 为段落 JSON 数组文本，段落键 text/image_prompt/video_prompt。"""
    title: str
    subtitle1: str = ""
    subtitle2: str = ""
    content: str = "[]"


class VideoAiScriptUpdateBody(VideoAiScriptCreateBody):
    id: Union[int, str]


class VideoAiGenerateBody(BaseModel):
    """AI 视频批量生成：只需要所选文案 ID 列表。"""
    ids: list[Union[int, str]] = Field(default_factory=list)


class IdBody(BaseModel):
    id: Union[int, str]


class ArticleCreateBody(BaseModel):
    title: str
    markdown: str
    enabled: bool = True


class ArticleUpdateBody(ArticleCreateBody):
    id: Union[int, str]


class ArticleTypeCreateBody(BaseModel):
    name: str


class ArticleTypeUpdateBody(ArticleTypeCreateBody):
    id: Union[int, str]


class ArticleKeywordCreateBody(BaseModel):
    type_id: Optional[Union[int, str]] = None
    keyword: str
    source: str = ""
    traffic_index: Optional[Union[int, float, str]] = None
    mobile_index: Optional[Union[int, float, str]] = None
    long_tail_count: Optional[Union[int, float, str]] = None
    age_group: str = ""
    male_ratio: Optional[Union[int, float, str]] = None
    female_ratio: Optional[Union[int, float, str]] = None
    daily_search_mobile: Optional[Union[int, float, str]] = None
    competition: str = ""
    risk_level: str = "低"
    enabled: bool = True
    used: bool = False
    remark: str = ""


class ArticleKeywordUpdateBody(ArticleKeywordCreateBody):
    id: Union[int, str]


class ArticleKeywordImportBody(BaseModel):
    type_id: Optional[Union[int, str]] = None
    source: str = "导入"
    records: list[dict] = []


class ArticleHotFetchBody(BaseModel):
    category: str = ""
    read_num: int = 0
    published_at: str = ""


class ArticleReferAddBody(BaseModel):
    links: List[str] = []


class ArticleReferUpdateBody(BaseModel):
    id: int
    title: str = ""
    content: str = ""
    url: str = ""
    outline: str = ""


class ArticlePersonCreateBody(BaseModel):
    name: str
    nickname: str = ""
    gender: str = ""
    birth_date: str = ""
    age: Union[int, float, str] = ""
    marital_status: str = ""
    height: Union[int, float, str] = ""
    weight: Union[int, float, str] = ""
    residence: str = ""
    native_place: str = ""
    occupation: str = ""
    hobby: str = ""
    health_status: str = ""
    pathology: str = ""
    personality: str = ""
    values: str = ""
    expertise: str = ""
    life_stage: str = ""
    taboo: str = ""
    income_level: str = ""
    social_circle: str = ""
    speech_traits: str = ""
    daily_routine: str = ""
    writing_style: str = ""
    writing_example: str = ""
    family: str = ""
    work_experience: str = ""
    education_experience: str = ""
    languages: str = ""
    type_id: Optional[Union[int, str]] = None


class ArticlePersonUpdateBody(ArticlePersonCreateBody):
    id: Union[int, str]


class ArticlePersonThingCreateBody(BaseModel):
    person_id: Union[int, str]
    thing: str
    insight: str = ""
    time: str = ""


class ArticlePersonThingUpdateBody(BaseModel):
    id: Union[int, str]
    thing: str
    insight: str = ""
    time: str = ""


class ArticleThingImportRecord(BaseModel):
    """一条待导入的人物经历记录（不含姓名，归属由 person_id 决定）。"""
    time: str = ""
    thing: str
    insight: str = ""


class ArticleThingImportBody(BaseModel):
    """人物经历导入：导入区勾选的记录列表，导入到指定人设。"""
    person_id: Optional[int] = None
    records: list[ArticleThingImportRecord] = Field(default_factory=list)


class ArticleThingImportDeleteBody(BaseModel):
    """删除 tmp 目录下的经历 TXT 文件。"""
    files: List[str] = Field(default_factory=list)


class ArticlePersonaGenerateBody(BaseModel):
    """生成人设 md 的人设 ID 列表。"""
    person_ids: List[Union[int, str]] = Field(default_factory=list)


class MusicTextCreateBody(BaseModel):
    name: str
    content: str = ""


class MusicTextUpdateBody(BaseModel):
    id: Union[int, str]
    name: str
    content: str = ""


class MaterialIdsBody(BaseModel):
    ids: list[Union[int, str]] = Field(default_factory=list)


class ReferOutlineImportBody(MaterialIdsBody):
    """仿文提取提纲：ids + 可选的 skill.md 提示词入参。"""

    skill_prompt: str = ""


class SkillPromptBody(BaseModel):
    """读取 skill 目录下 md 文件作为提示词。"""

    path: str


class ReferWriteArticleBody(BaseModel):
    """仿文写作：按人设提示词 + 选定仿文生成文章并入库。"""

    ids: list[Union[int, str]] = Field(default_factory=list)
    skill_prompt: str = ""
    person_prompt: str = ""


class ArticleImagePromptsItem(BaseModel):
    """文章生图项：文章 ID 及其图片提示词列表（与【图N:提示词】序号一致）。"""

    id: Union[int, str]
    image_prompts: list[str] = Field(default_factory=list)


class ArticleGenerateImageBody(BaseModel):
    items: list[ArticleImagePromptsItem] = Field(default_factory=list)


class MaterialSelectionBody(BaseModel):
    scripts: list[Union[int, str]] = Field(default_factory=list)
    videos: list[Union[int, str]] = Field(default_factory=list)
    images: list[Union[int, str]] = Field(default_factory=list)
    draft_images: list[Union[int, str]] = Field(default_factory=list)
    bgms: list[Union[int, str]] = Field(default_factory=list)


class ImageMaterialSelectionBody(BaseModel):
    images: list[Union[int, str]] = Field(default_factory=list)
    scripts: list[Union[int, str]] = Field(default_factory=list)


class VideoComposeBody(BaseModel):
    selection: MaterialSelectionBody
    setting: dict[str, Any] = Field(default_factory=dict)
    export_dir: Optional[str] = None


class DraftComposeBody(BaseModel):
    """剪映草稿生成请求。"""

    selection: MaterialSelectionBody
    setting: dict[str, Any] = Field(default_factory=dict)
    export_dir: Optional[str] = None


class DraftTemplateSequenceBody(BaseModel):
    template: str
    material_type: str = ""


class ImageComposeBody(BaseModel):
    selection: ImageMaterialSelectionBody
    setting: dict[str, Any] = Field(default_factory=dict)
    export_dir: Optional[str] = None


class MusicGenerateBody(BaseModel):
    prompt: str = ""
    lyrics: str = ""
    music_text_paths: list[Union[int, str]] = Field(default_factory=list)
    gender: str = "female"
    inference_steps: int = 70
    guidance_scale: float = 4.0
    bpm: int = 80
    key_scale: str = "G Major"
    time_signature: Union[int, str] = 4
    seed: int = -1
    filename: str = "song"
    duration: float = 20.0
    count: int = 1
    output_dir: Optional[str] = None


class TemplateReplaceBody(BaseModel):
    template: dict[str, Any]


class MusicPromptEditBody(BaseModel):
    list: List[Dict[str, Any]] = Field(default_factory=list)


class AiGenerateBody(BaseModel):
    prompt: str
    api_key: str = ""


class VoicePreviewBody(BaseModel):
    text: str
    speaker: str = "01.云健 男声（默认）"
    speech_rate: int = 0
    pitch: int = 0
    volume: float = 1.0


class OpenDirBody(BaseModel):
    path: Optional[str] = None
    category: Optional[str] = None
