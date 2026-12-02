"""文章排版模板 API。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.app.schemas import ApiResponse, IdBody
from api.core.article_template.base import TEMPLATE_DIR
from api.services import content_db
from api.services.catalog import open_in_explorer

router = APIRouter(prefix="/template_article", tags=["template_article"])


def _list_payload() -> dict:
    items = content_db.list_template_article()
    selected_id = content_db.get_template_article_selection()
    return {"list": items, "counts": len(items), "id": selected_id}


@router.get("/get_list")
def get_list() -> ApiResponse:
    content_db.ensure_template_article()
    return ApiResponse(data=_list_payload())


@router.post("/edit")
def edit_selected(body: IdBody) -> ApiResponse:
    content_db.ensure_template_article()
    try:
        selected_id = content_db.select_template_article(body.id)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = _list_payload()
    payload["id"] = selected_id
    return ApiResponse(message="文章模板已保存", data=payload)


@router.post("/sync")
def sync_templates() -> ApiResponse:
    items = content_db.sync_template_article()
    selected_id = content_db.get_template_article_selection()
    return ApiResponse(
        message=f"已同步 {len(items)} 个文章模板",
        data={"list": items, "counts": len(items), "id": selected_id},
    )


@router.post("/open")
def open_template_dir() -> ApiResponse:
    open_in_explorer(TEMPLATE_DIR)
    return ApiResponse(message="已打开模板目录", data={"path": str(TEMPLATE_DIR)})
