"""素材目录配置 API。"""

from __future__ import annotations

from fastapi import APIRouter

from api.app.schemas import ApiResponse, CatalogPathsBody, ConfigEditBody, OpenDirBody, api_error
from api.config import APP_NAME, APP_VERSION, default_catalog_paths, ensure_material_dirs
from api.services.app_setting import (
    default_comfyui_setting,
    get_app_config,
    list_config_rows,
    set_baidu_pan_cookie,
    set_baidu_pan_pwd,
    set_comfyui_draft_setting,
    set_article_image_setting,
    set_comfyui_setting,
    set_image_dedup,
    set_image_rule,
    set_video_dedup,
    set_video_ai_rule,
    set_xhs_account,
    set_ai_setting,
    set_cimi_account,
    set_zhipu_api_key,
)
from api.services.catalog import load_catalog_paths, open_in_explorer, path_for_category, save_catalog_paths

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/get_app_info")
def app_info() -> ApiResponse:
    return ApiResponse(
        data={
            "name": APP_NAME,
            "version": APP_VERSION,
        }
    )


@router.get("/get_list")
def get_list() -> ApiResponse:
    ensure_material_dirs()
    load_catalog_paths()
    items = list_config_rows()
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/edit_paths")
def put_paths(body: CatalogPathsBody) -> ApiResponse:
    save_catalog_paths(body.paths)
    items = list_config_rows()
    return ApiResponse(message="目录配置已保存", data={"list": items, "counts": len(items)})


@router.post("/reset_paths")
def reset_paths() -> ApiResponse:
    save_catalog_paths(default_catalog_paths())
    items = list_config_rows()
    return ApiResponse(message="已恢复默认目录配置", data={"list": items, "counts": len(items)})


@router.post("/open")
def open_dir(body: OpenDirBody) -> ApiResponse:
    if body.path:
        open_in_explorer(body.path)
        return ApiResponse(message="已打开目录", data={"path": body.path})
    if body.category:
        folder = path_for_category(body.category)
        open_in_explorer(folder)
        return ApiResponse(message="已打开目录", data={"path": str(folder)})
    return api_error("请提供 path 或 category")


def _app_config_data() -> dict[str, object]:
    return get_app_config()


@router.get("/get")
def get_config() -> ApiResponse:
    return ApiResponse(data=_app_config_data())


@router.post("/edit")
def edit_config(body: ConfigEditBody) -> ApiResponse:
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        return api_error("请提供要保存的配置")
    comfyui_setting = updates.get("comfyui_setting")
    comfyui_draft_setting = updates.get("comfyui_draft_setting")
    article_image_setting = updates.get("article_image_setting")
    video_dedup = updates.get("dedup_video")
    image_dedup = updates.get("dedup_image")
    image_rule = updates.get("image_rule")
    xhs_account = updates.get("xhs_account")
    if "zhipu_api_key" in updates:
        set_zhipu_api_key(str(updates.get("zhipu_api_key") or ""))
    if isinstance(updates.get("ai_setting"), dict):
        set_ai_setting(updates["ai_setting"])
    if isinstance(updates.get("cimi_account"), dict):
        set_cimi_account(updates["cimi_account"])
    if "baidu_pan_cookie" in updates:
        set_baidu_pan_cookie(str(updates.get("baidu_pan_cookie") or ""))
    if "baidu_pan_pwd" in updates:
        set_baidu_pan_pwd(str(updates.get("baidu_pan_pwd") or ""))
    if isinstance(comfyui_setting, dict):
        set_comfyui_setting(comfyui_setting)
    if isinstance(comfyui_draft_setting, dict):
        set_comfyui_draft_setting(comfyui_draft_setting)
    if isinstance(article_image_setting, dict):
        set_article_image_setting(article_image_setting)
    if isinstance(video_dedup, dict):
        set_video_dedup(video_dedup)
    if isinstance(image_dedup, dict):
        set_image_dedup(image_dedup)
    if isinstance(image_rule, dict):
        set_image_rule(image_rule)
    if "video_ai_rule" in updates and updates.get("video_ai_rule") is not None:
        set_video_ai_rule(updates.get("video_ai_rule"))
    if isinstance(xhs_account, dict):
        set_xhs_account(xhs_account)
    return ApiResponse(message="配置已保存", data=_app_config_data())


@router.post("/reset_comfyui")
def reset_comfyui() -> ApiResponse:
    set_comfyui_setting(default_comfyui_setting())
    return ApiResponse(message="已恢复默认 ComfyUI 生图设置", data=_app_config_data())


@router.get("/get_counts")
def get_counts() -> ApiResponse:
    from api.app.api.material import material_counts

    return material_counts()
