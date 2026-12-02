"""各类模板 CRUD API。"""

from __future__ import annotations

from fastapi import APIRouter

from api.app.schemas import ApiResponse, MusicPromptEditBody, TemplateReplaceBody
from api.services import content_db

router = APIRouter(tags=["template"])


@router.get("/template_video_text/get_list")
def get_copywriting_template() -> ApiResponse:
    stored = content_db.list_template_copywriting()
    if not stored:
        stored = {
            "商品卖点": "请围绕{关键词}生成一段适合短视频配图的文案。",
            "知识分享": "请用通俗语言介绍{主题}，突出{重点}。",
        }
        content_db.replace_template_copywriting(stored)
    return ApiResponse(data={"template": stored})


@router.post("/template_video_text/edit")
def put_copywriting_template(body: TemplateReplaceBody) -> ApiResponse:
    templates = {
        str(k): str(v)
        for k, v in (body.template or {}).items()
        if str(k).strip()
    }
    content_db.replace_template_copywriting(templates)
    return ApiResponse(message="文案模板已保存", data={"template": templates})


@router.get("/template_music_prompt/get_list")
def get_music_template() -> ApiResponse:
    items = content_db.list_template_music_prompt()
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/template_music_prompt/edit")
def put_music_template(body: MusicPromptEditBody) -> ApiResponse:
    content_db.save_template_music_prompt(body.list or [])
    items = content_db.list_template_music_prompt()
    return ApiResponse(
        message="音乐模板已保存",
        data={"list": items, "counts": len(items)},
    )


@router.get("/template_video_draft/get_list")
def get_video_draft_template() -> ApiResponse:
    return ApiResponse(data={"template": content_db.list_template_video_draft()})


@router.post("/template_video_draft/edit")
def put_video_draft_template(body: TemplateReplaceBody) -> ApiResponse:
    templates = {
        str(k): v
        for k, v in (body.template or {}).items()
        if isinstance(v, dict)
    }
    content_db.replace_template_video_draft(templates)
    return ApiResponse(message="视频草稿模板已保存", data={"template": templates})
