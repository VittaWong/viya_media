"""小红书帐号：列表、当前帐号、打开登录页。"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter

from api.app.schemas import ApiResponse, api_error
from api.services.app_setting import (
    get_current_xhs_account,
    get_xhs_account,
    public_xhs_account,
    set_xhs_account,
)
from api.web_auto.browser import (
    current_page,
    goto_url,
    open_browser,
    run_on_browser_thread,
    save_browser_storage,
    wait_page_ready,
)

router = APIRouter(prefix="/xhs_account", tags=["xhs_account"])

LOGIN_URL = "https://creator.xiaohongshu.com/login"


def _account_data() -> dict:
    return public_xhs_account()


@router.get("/get")
def get_accounts() -> ApiResponse:
    return ApiResponse(data=_account_data())


@router.post("/edit")
def edit_accounts(body: dict) -> ApiResponse:
    set_xhs_account(body)
    return ApiResponse(message="帐号设置已保存", data=_account_data())


@router.post("/open_login")
def open_login(body: Optional[dict] = None) -> ApiResponse:
    payload = body or {}
    account_id = str(payload.get("id") or "").strip() or None
    setting = get_xhs_account()
    if account_id:
        ids = {item["id"] for item in setting["list"]}
        if account_id not in ids:
            return api_error("未找到该帐号")
        set_xhs_account({**setting, "current_id": account_id})
    account = get_current_xhs_account()
    try:
        def _open() -> None:
            context = open_browser(account["id"])
            page = current_page(context)
            goto_url(page, LOGIN_URL)
            wait_page_ready(page)

        run_on_browser_thread(_open)
    except (OSError, RuntimeError, ValueError) as exc:
        return api_error(str(exc))
    return ApiResponse(
        message=f"已打开「{account['name']}」登录页，扫码完成后点「保存登录」",
        data=_account_data(),
    )


@router.post("/save_login")
def save_login(body: Optional[dict] = None) -> ApiResponse:
    payload = body or {}
    account_id = str(payload.get("id") or "").strip() or None
    account = get_current_xhs_account() if not account_id else None
    if account_id:
        for item in get_xhs_account()["list"]:
            if item["id"] == account_id:
                account = item
                break
    if not account:
        return api_error("未找到该帐号")
    try:
        storage = run_on_browser_thread(save_browser_storage, account["id"])
    except (OSError, RuntimeError, ValueError) as exc:
        return api_error(str(exc))
    if not storage:
        return api_error("请先打开登录页，扫码完成后再保存")
    return ApiResponse(
        message=f"已保存「{account['name']}」登录信息",
        data=_account_data(),
    )
