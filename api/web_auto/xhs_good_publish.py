"""用本机谷歌浏览器打开小红书千帆商品创建页并上传商品图。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from api.config import KEY_PUBLISH_DIR
from api.services.catalog import load_catalog_paths
from api.web_auto.browser import (
    CancelCb,
    ProgressCb,
    current_page,
    goto_url,
    open_browser,
    save_browser_storage,
    tip,
    wait_page_ready,
)

# 千帆「创建商品」页面。
PUBLISH_URL = "https://ark.xiaohongshu.com/app-item/good/create"

# 上传入口选择器，按精确度从高到低尝试。
UPLOAD_SELECTORS = (
    "div.upload-trigger_container.upload-anchor.upload-error",
    "div.upload-trigger_container.upload-anchor",
    "div.upload-trigger_container",
)

CLICK_TIMEOUT_MS = 30_000
UPLOAD_TIMEOUT_MS = 120_000

LOCAL_IMAGE_BUTTON_SELECTORS = (
    "button.d-button:has-text('上传本地图片')",
    "button.d-button-default.d-button-with-content:has-text('上传本地图片')",
)

UPLOAD_DRAGGER_SELECTORS = (
    "div.d-upload__dragger",
    "div.d-upload__dragger:has-text('点击上传')",
)

CONFIRM_BUTTON_SELECTORS = (
    "button.d-button.--color-bg-primary:has-text('确认')",
    "button.d-button-default.d-button-with-content:has-text('确认')",
    "button.d-button:has-text('确认')",
)

TITLE_INPUT_SELECTORS = (
    "input.d-text[placeholder*='请勿重复填写品牌名称']",
    "input.d-text[placeholder*='商品标题']",
    "input.d-text[type='text'][placeholder*='品牌名称']",
)


def _item_progress(index: int, total: int, step: int) -> float:
    """步骤 1 占 5%；其余 95% 按素材条数和步骤 2-9 均分。"""
    if total <= 0:
        return 0.0
    item_span = 95.0 / total
    return 5.0 + item_span * (index + (step - 1) / 8.0)


def _click_upload_trigger(page) -> None:
    """点击上传入口。选择器从精确到兜底依次尝试。"""
    last_error: Exception | None = None
    for selector in UPLOAD_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            locator.click(timeout=CLICK_TIMEOUT_MS)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError(
        "页面已打开，但未找到上传入口。请确认已登录千帆，且创建页已加载完成。"
    ) from last_error


def _click_upload_local_image(page) -> None:
    """点击「上传本地图片」按钮。"""
    last_error: Exception | None = None
    for selector in LOCAL_IMAGE_BUTTON_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            locator.click(timeout=CLICK_TIMEOUT_MS)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError(
        "已点开上传入口，但未找到「上传本地图片」按钮。"
    ) from last_error


def _resolve_image_paths(item: dict[str, Any], image_path: str | None) -> list[Path]:
    """解析本条要上传的本地图片：固定 orgin_{id}_01.jpg ～ orgin_{id}_04.jpg。"""
    for raw in (image_path, item.get("image_path")):
        text = str(raw or "").strip()
        if not text:
            continue
        path = Path(text).expanduser()
        if path.is_file():
            return [path]

    text = str(item.get("id") or "").strip()
    if text.isdigit():
        item_id = f"{int(text):05d}"
    else:
        item_id = text.zfill(5) if text else ""
    if not item_id:
        raise ValueError("请传入要上传的图片路径 image_path，或素材 id")

    publish_dir = str(load_catalog_paths().get(KEY_PUBLISH_DIR) or "").strip()
    if not publish_dir:
        raise ValueError("请先在「发布设置」中填写发布目录")

    folder = Path(publish_dir).expanduser() / item_id
    paths = [folder / f"orgin_{item_id}_{index:02d}.jpg" for index in range(1, 5)]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError("找不到要上传的图片：" + "；".join(missing))
    return paths


def _choose_upload_file(page, image_paths: Path | list[Path]) -> None:
    """点击拖拽上传区，并把入参图片填进文件选择器。"""
    files = [image_paths] if isinstance(image_paths, Path) else list(image_paths)
    file_args = [str(path) for path in files]
    last_error: Exception | None = None
    for selector in UPLOAD_DRAGGER_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            with page.expect_file_chooser(timeout=CLICK_TIMEOUT_MS) as chooser_info:
                locator.click(timeout=CLICK_TIMEOUT_MS)
            chooser_info.value.set_files(file_args)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError(
        "已点开「上传本地图片」，但未能选择本地文件。"
    ) from last_error


def _wait_upload_complete(page) -> None:
    """等待图片上传完成：可见的「确认」出现且可点。"""
    try:
        page.wait_for_function(
            """() => {
                const visible = (el) => {
                    if (!el) return false;
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                    const box = el.getBoundingClientRect();
                    return box.width > 0 && box.height > 0;
                };
                const uploading = document.querySelector(
                    '.d-upload-list__item-uploading, .d-progress, .d-loading, [class*="uploading"]'
                );
                if (uploading && visible(uploading)) return false;
                const buttons = Array.from(document.querySelectorAll('button'));
                return buttons.some((button) => {
                    const text = (button.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (text !== '确认') return false;
                    if (!visible(button)) return false;
                    if (button.disabled) return false;
                    if (button.getAttribute('aria-disabled') === 'true') return false;
                    const className = button.className || '';
                    if (className.includes('disabled') || className.includes('is-loading')) return false;
                    return true;
                });
            }""",
            timeout=UPLOAD_TIMEOUT_MS,
        )
    except Exception as exc:
        raise RuntimeError("已选择本地图片，但上传未完成，无法点击确认。") from exc


def _click_confirm(page) -> None:
    """点击弹层里可见、文案正好是「确认」的主按钮。"""
    last_error: Exception | None = None
    locators = [
        page.get_by_role("button", name="确认", exact=True),
        page.locator("button.d-button.--color-bg-primary").filter(has_text="确认"),
        page.locator("button.d-button-default.d-button-with-content").filter(has_text="确认"),
    ]
    for locator in locators:
        try:
            button = locator.last
            button.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            try:
                button.click(timeout=CLICK_TIMEOUT_MS)
            except Exception:
                button.click(timeout=CLICK_TIMEOUT_MS, force=True)
            return
        except Exception as exc:
            last_error = exc
    try:
        clicked = page.evaluate(
            """() => {
                const visible = (el) => {
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden') return false;
                    const box = el.getBoundingClientRect();
                    return box.width > 0 && box.height > 0;
                };
                const textOf = (el) => (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                const buttons = Array.from(document.querySelectorAll('button.d-button, button'));
                const confirm = [...buttons].reverse().find((button) => {
                    return textOf(button) === '确认' && visible(button) && !button.disabled;
                });
                if (!confirm) return false;
                confirm.click();
                return true;
            }"""
        )
        if clicked:
            return
    except Exception as exc:
        last_error = exc
    raise RuntimeError("图片已上传，但未找到「确认」按钮。") from last_error


def _resolve_product_title(item: dict[str, Any], title: str | None) -> str:
    """解析本条商品标题。优先用条目 title，其次用本次入参。"""
    text = str(item.get("title") or title or "").strip()
    if not text:
        raise ValueError("请传入商品标题 title")
    return text


def _fill_product_title(page, title: str) -> None:
    """在商品标题输入框填入入参标题。"""
    last_error: Exception | None = None
    for selector in TITLE_INPUT_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            locator.click(timeout=CLICK_TIMEOUT_MS)
            locator.fill(title, timeout=CLICK_TIMEOUT_MS)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError("未找到商品标题输入框。") from last_error


def publish_selected_items(
    items: list[dict[str, Any]],
    image_path: str | None = None,
    title: str | None = None,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> list[dict[str, Any]]:
    """按勾选顺序发布千帆商品。步骤从打开浏览器开始，在本函数里依次调用。"""
    if not items:
        raise ValueError("请选择要发布的素材")

    total = len(items)

    def cancelled() -> bool:
        return bool(is_cancelled and is_cancelled())

    page = None

    # 步骤 1：打开浏览器
    tip(on_progress, 2, f"步骤 1：正在打开浏览器（共 {total} 条）")
    context = open_browser()
    page = current_page(context)
    tip(on_progress, 5, "步骤 1：浏览器已打开", page)

    results: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if cancelled():
            tip(on_progress, _item_progress(index, total, 1), "发布已取消", page, error=True)
            break

        item_id = str(item.get("id") or "")
        item_label = f"第 {index + 1}/{total} 条"
        try:
            # 步骤 2：打开千帆创建页
            tip(on_progress, _item_progress(index, total, 2), f"{item_label} 步骤 2：正在打开千帆创建页", page)
            goto_url(page, PUBLISH_URL)

            # 步骤 3：等待页面加载完成
            tip(on_progress, _item_progress(index, total, 3), f"{item_label} 步骤 3：等待页面加载完成", page)
            wait_page_ready(page)
            tip(on_progress, _item_progress(index, total, 3), f"{item_label} 步骤 3：页面已加载", page)

            # 步骤 4：点击上传入口
            tip(on_progress, _item_progress(index, total, 4), f"{item_label} 步骤 4：点击上传入口", page)
            _click_upload_trigger(page)

            # 步骤 5：点击「上传本地图片」
            tip(on_progress, _item_progress(index, total, 5), f"{item_label} 步骤 5：点击「上传本地图片」", page)
            _click_upload_local_image(page)

            # 步骤 6：点击拖拽上传区，选择 orgin_01～04
            local_images = _resolve_image_paths(item, image_path)
            tip(
                on_progress,
                _item_progress(index, total, 6),
                f"{item_label} 步骤 6：选择图片 {', '.join(path.name for path in local_images)}",
                page,
            )
            _choose_upload_file(page, local_images)

            # 步骤 7：等待上传完成
            tip(on_progress, _item_progress(index, total, 7), f"{item_label} 步骤 7：等待图片上传完成", page)
            _wait_upload_complete(page)
            tip(on_progress, _item_progress(index, total, 7), f"{item_label} 步骤 7：图片已上传", page)

            # 步骤 8：点击「确认」
            tip(on_progress, _item_progress(index, total, 8), f"{item_label} 步骤 8：点击「确认」", page)
            _click_confirm(page)

            # 步骤 9：输入商品标题
            product_title = _resolve_product_title(item, title)
            tip(
                on_progress,
                _item_progress(index, total, 9),
                f"{item_label} 步骤 9：输入商品标题「{product_title}」",
                page,
            )
            _fill_product_title(page, product_title)
            tip(on_progress, _item_progress(index + 1, total, 1), f"{item_label} 已完成", page)

            results.append({
                "id": item_id,
                "ok": True,
                "image_path": str(local_images[0]),
                "image_paths": [str(path) for path in local_images],
                "title": product_title,
                "error": "",
            })
        except Exception as exc:
            tip(
                on_progress,
                _item_progress(index + 1, total, 1),
                f"{item_label} 失败：{exc}",
                page,
                error=True,
            )
            results.append({"id": item_id, "ok": False, "error": str(exc)})
    try:
        save_browser_storage()
    except Exception:
        pass
    return results
