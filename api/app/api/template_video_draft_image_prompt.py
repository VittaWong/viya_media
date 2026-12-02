"""剪映草稿图片提示词管理 API。"""

from __future__ import annotations

from api.app.api.template_image_prompt import create_image_prompt_router
from api.config import tmp_dir_for
from api.services import content_db
from api.services.app_setting import get_comfyui_draft_setting

router = create_image_prompt_router(
    prefix="/template_video_draft_image_prompt",
    tags=["template_video_draft_image_prompt"],
    prompt_dir=tmp_dir_for("template_video_draft_image_prompt"),
    list_items=content_db.list_template_video_draft_image_prompt,
    save_items=content_db.save_template_video_draft_image_prompt,
    generate_returns_results=True,
    comfyui_setting_getter=get_comfyui_draft_setting,
    print_generate_workflow=True,
)
