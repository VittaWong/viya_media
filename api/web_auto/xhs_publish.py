"""用本机谷歌浏览器打开小红书创作者图文发布页并上传图片。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from api.config import KEY_PUBLISH_DIR
from api.services.catalog import load_catalog_paths
from api.web_auto.browser import (
    CancelCb,
    ProgressCb,
    goto_url,
    open_browser,
    open_new_tab,
    save_browser_storage,
    tip,
    wait_page_ready,
)

# 创作者平台图文发布页。
PUBLISH_URL = (
    "https://creator.xiaohongshu.com/publish/publish"
    "?source=official&from=tab_switch&target=image"
)

CLICK_TIMEOUT_MS = 30_000

# 每步操作后的停顿，避免页面还没渲染完就点下一步。
STEP_PAUSE_MS = 1_200
TAG_PAUSE_MS = 800
TYPE_DELAY_MS = 80


def _pause(page, ms: int = STEP_PAUSE_MS) -> None:
    """停一会儿，等页面动画和接口完成。"""
    if page is None:
        return
    page.wait_for_timeout(ms)

# 「上传图片」按钮：先按 class，再按文案兜底。
UPLOAD_BUTTON_SELECTORS = (
    "button.upload-button:has-text('上传图片')",
    "button.custom-button.bg-red.upload-button",
    "button.d-button:has-text('上传图片')",
    "span.circle-button-content:has-text('上传图片')",
)

# 标题输入框。
TITLE_INPUT_SELECTORS = (
    "input.d-text[placeholder*='填写标题会有更多赞哦']",
    "input.d-text[placeholder*='填写标题']",
    "input.d-text[type='text'][placeholder*='标题']",
)

# 正文是 TipTap / ProseMirror 可编辑区域，不是 input。
CONTENT_EDITOR_SELECTORS = (
    "div.tiptap.ProseMirror[contenteditable='true']",
    "div.editor-content div.tiptap.ProseMirror",
    "div.tiptap-container [contenteditable='true']",
    "div.ProseMirror[contenteditable='true']",
)


def _click_upload_image(page, image_paths: Path | list[Path]) -> None:
    """点击「上传图片」，并把入参文件填进系统文件选择器。"""
    files = [image_paths] if isinstance(image_paths, Path) else list(image_paths)
    file_args = [str(path) for path in files]
    last_error: Exception | None = None
    for selector in UPLOAD_BUTTON_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            with page.expect_file_chooser(timeout=CLICK_TIMEOUT_MS) as chooser_info:
                locator.click(timeout=CLICK_TIMEOUT_MS)
            chooser_info.value.set_files(file_args)
            _pause(page)
            return
        except Exception as exc:
            last_error = exc
    try:
        file_input = page.locator('input[type="file"]').first
        file_input.wait_for(state="attached", timeout=CLICK_TIMEOUT_MS)
        file_input.set_input_files(file_args)
        _pause(page)
        return
    except Exception as exc:
        last_error = exc
    raise RuntimeError(
        "页面已打开，但未能点击「上传图片」并选择文件。"
    ) from last_error


def _content_editor(page):
    """定位正文 TipTap 编辑器。"""
    last_error: Exception | None = None
    for selector in CONTENT_EDITOR_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            return locator
        except Exception as exc:
            last_error = exc
    raise RuntimeError("未找到正文编辑器。") from last_error


def _split_tags(raw: str) -> list[str]:
    """按空格拆分标签。"""
    return [part for part in str(raw or "").split() if part]


def _append_tags(page, tags: list[str]) -> None:
    """正文末尾先打一个空格，再逐个输入标签并回车。"""
    if not tags:
        return
    locator = _content_editor(page)
    locator.click(timeout=CLICK_TIMEOUT_MS)
    _pause(page, TAG_PAUSE_MS)
    locator.press("Control+End")
    locator.type(" ", delay=TYPE_DELAY_MS, timeout=CLICK_TIMEOUT_MS)
    _pause(page, TAG_PAUSE_MS)
    for tag in tags:
        locator.type(tag, delay=TYPE_DELAY_MS, timeout=CLICK_TIMEOUT_MS)
        _pause(page, TAG_PAUSE_MS)
        locator.press("Enter")
        _pause(page, TAG_PAUSE_MS)


def _fill_title(page, title: str) -> None:
    """在标题输入框填入入参标题。"""
    last_error: Exception | None = None
    for selector in TITLE_INPUT_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            locator.click(timeout=CLICK_TIMEOUT_MS)
            locator.fill(title, timeout=CLICK_TIMEOUT_MS)
            _pause(page)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError("未找到标题输入框。") from last_error


def _fill_content(page, content: str) -> None:
    """在 TipTap 正文编辑器填入入参正文。"""
    last_error: Exception | None = None
    try:
        locator = _content_editor(page)
        locator.click(timeout=CLICK_TIMEOUT_MS)
        _pause(page)
        try:
            locator.fill(content, timeout=CLICK_TIMEOUT_MS)
            _pause(page)
            return
        except Exception:
            locator.press("Control+A")
            locator.press("Backspace")
            locator.type(content, delay=TYPE_DELAY_MS, timeout=CLICK_TIMEOUT_MS)
            _pause(page)
            return
    except Exception as exc:
        last_error = exc
    try:
        filled = page.evaluate(
            """(text) => {
                const editor = document.querySelector(
                    "div.tiptap.ProseMirror[contenteditable='true'], div.ProseMirror[contenteditable='true']"
                );
                if (!editor) return false;
                editor.focus();
                const escaped = text
                    .replace(/&/g, "&amp;")
                    .replace(/</g, "&lt;")
                    .replace(/>/g, "&gt;")
                    .split(/\\n/)
                    .map((line) => `<p>${line || "<br>"}</p>`)
                    .join("");
                editor.innerHTML = escaped || "<p><br></p>";
                editor.dispatchEvent(new InputEvent("input", { bubbles: true }));
                return true;
            }""",
            content,
        )
        if filled:
            _pause(page)
            return
    except Exception as exc:
        last_error = exc
    raise RuntimeError("未找到正文编辑器。") from last_error


_ORIGINAL_SWITCH_JS = """() => {
  const visible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  const findRoot = () => {
    const candidates = Array.from(document.querySelectorAll("div")).filter((el) => {
      const text = (el.innerText || "").replace(/\\s+/g, " ").trim();
      return text.includes("原创声明") && el.querySelector(".d-switch, .custom-switch-switch, .d-switch-simulator");
    });
    candidates.sort((a, b) => (a.innerText || "").length - (b.innerText || "").length);
    return candidates[0] || document.querySelector(".custom-switch-switch");
  };
  const isOn = (root) => {
    if (!root) return false;
    const sim = root.querySelector(".d-switch-simulator");
    if (sim && !sim.classList.contains("unchecked")) return true;
    const input = root.querySelector("input[type='checkbox']");
    return Boolean(input && input.checked);
  };
  const clickEl = (el) => {
    if (!el) return;
    el.scrollIntoView({ block: "center", inline: "center" });
    const box = el.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, {
        bubbles: true,
        cancelable: true,
        view: window,
        clientX: x,
        clientY: y,
      }));
    }
  };
  const root = findRoot();
  if (!root) return "missing";
  if (isOn(root)) return "already";
  const targets = [
    root.querySelector(".d-switch-simulator"),
    root.querySelector(".d-switch-indicator"),
    root.querySelector(".d-switch-box"),
    root.querySelector(".d-switch.d-clickable"),
    root.querySelector(".d-switch"),
    root.querySelector(".custom-switch-switch"),
    root.querySelector("input[type='checkbox']"),
  ].filter((el) => el && visible(el) || el);
  for (const target of targets) {
    clickEl(target);
    if (isOn(root)) return "clicked";
  }
  const input = root.querySelector("input[type='checkbox']");
  if (input) {
    input.click();
    if (!input.checked) {
      input.checked = true;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }
  return isOn(root) ? "clicked" : "failed";
}"""


def _original_switch_on(page) -> bool:
    """判断「原创声明」是否已打开。"""
    try:
        return bool(
            page.evaluate(
                """() => {
                  const candidates = Array.from(document.querySelectorAll("div")).filter((el) => {
                    const text = (el.innerText || "").replace(/\\s+/g, " ").trim();
                    return text.includes("原创声明") && el.querySelector(".d-switch-simulator, .d-switch");
                  });
                  candidates.sort((a, b) => (el => el)(a.innerText || "").length - (b.innerText || "").length);
                  const root = candidates[0] || document.querySelector(".custom-switch-switch");
                  if (!root) return false;
                  const sim = root.querySelector(".d-switch-simulator");
                  if (sim && !sim.classList.contains("unchecked")) return true;
                  const input = root.querySelector("input[type='checkbox']");
                  return Boolean(input && input.checked);
                }"""
            )
        )
    except Exception:
        return False


def _click_original_switch(page) -> None:
    """打开「原创声明」开关。已开启则跳过，点完要确认状态已打开。"""
    last_error: Exception | None = None
    locators = [
        page.get_by_text("原创声明", exact=True).locator(
            "xpath=ancestor::div[.//div[contains(@class,'d-switch')]][1]//span[contains(@class,'d-switch-simulator')]"
        ),
        page.get_by_text("原创声明", exact=True).locator(
            "xpath=following::span[contains(@class,'d-switch-simulator')][1]"
        ),
        page.get_by_text("原创声明", exact=True).locator(
            "xpath=preceding::span[contains(@class,'d-switch-simulator')][1]"
        ),
        page.locator("div").filter(has_text="原创声明").locator("span.d-switch-simulator").last,
        page.locator("span.d-switch-simulator.unchecked").last,
    ]
    for locator in locators:
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            locator.scroll_into_view_if_needed(timeout=CLICK_TIMEOUT_MS)
            class_name = locator.get_attribute("class") or ""
            if "unchecked" not in class_name and _original_switch_on(page):
                return
            try:
                locator.click(timeout=CLICK_TIMEOUT_MS)
            except Exception:
                locator.click(timeout=CLICK_TIMEOUT_MS, force=True)
            _pause(page)
            if _original_switch_on(page) or _original_dialog_visible(page):
                return
        except Exception as exc:
            last_error = exc
    try:
        result = page.evaluate(_ORIGINAL_SWITCH_JS)
        _pause(page)
        if result in ("already", "clicked") or _original_switch_on(page) or _original_dialog_visible(page):
            return
        last_error = RuntimeError(f"原创声明开关状态未变化：{result}")
    except Exception as exc:
        last_error = exc
    raise RuntimeError("未能打开「原创声明」开关。") from last_error


def _original_dialog_visible(page) -> bool:
    """判断原创确认弹窗是否已出现。"""
    try:
        button = page.locator("button.d-button:has-text('声明原创')").first
        return button.is_visible()
    except Exception:
        return False


def _check_original_checkbox(page) -> None:
    """勾选弹窗里的原创确认复选框。已勾选则跳过。"""
    last_error: Exception | None = None
    locators = [
        page.locator("span.d-checkbox-simulator.unchecked").last,
        page.locator("span.d-checkbox-simulator").last,
        page.get_by_role("checkbox").last,
        page.locator("input[type='checkbox']").last,
    ]
    for locator in locators:
        try:
            locator.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            class_name = locator.get_attribute("class") or ""
            if "unchecked" not in class_name:
                try:
                    if locator.is_checked():
                        return
                except Exception:
                    pass
            try:
                locator.click(timeout=CLICK_TIMEOUT_MS)
            except Exception:
                locator.click(timeout=CLICK_TIMEOUT_MS, force=True)
            _pause(page)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError("未找到原创确认勾选框。") from last_error


def _click_declare_original(page) -> None:
    """点击弹窗里的「声明原创」按钮。"""
    last_error: Exception | None = None
    locators = [
        page.get_by_role("button", name="声明原创", exact=True),
        page.locator("button.d-button.bg-red").filter(has_text="声明原创"),
        page.locator("button.custom-button.bg-red").filter(has_text="声明原创"),
        page.locator("span.circle-button-content:has-text('声明原创')"),
        page.locator("button.d-button:has-text('声明原创')"),
    ]
    for locator in locators:
        try:
            button = locator.last
            button.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
            try:
                button.click(timeout=CLICK_TIMEOUT_MS)
            except Exception:
                button.click(timeout=CLICK_TIMEOUT_MS, force=True)
            _pause(page)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError("未找到「声明原创」按钮。") from last_error


def _confirm_original_dialog(page) -> None:
    """确认原创弹窗：勾选协议，再点「声明原创」。"""
    _pause(page)
    if not _original_dialog_visible(page):
        try:
            page.locator("button.d-button:has-text('声明原创')").first.wait_for(
                state="visible", timeout=CLICK_TIMEOUT_MS
            )
        except Exception as exc:
            if _original_switch_on(page):
                return
            raise RuntimeError("已点击原创声明，但未出现确认弹窗。") from exc
    _check_original_checkbox(page)
    _pause(page)
    _click_declare_original(page)
    _pause(page)


# 打开发布页前注入：把 closed shadow 强制改成 open，才能点到组件内按钮。
_FORCE_OPEN_SHADOW_SCRIPT = """
(() => {
  if (window.__viyaForceOpenShadow) return;
  window.__viyaForceOpenShadow = true;
  const raw = Element.prototype.attachShadow;
  Element.prototype.attachShadow = function (init) {
    const next = Object.assign({}, init || {}, { mode: 'open' });
    return raw.call(this, next);
  };
})();
"""


def _prepare_publish_page(page) -> None:
    """发布页加载前强制 open shadow，避免 xhs-publish-btn 点不到。"""
    try:
        page.add_init_script(_FORCE_OPEN_SHADOW_SCRIPT)
    except Exception:
        pass


def _click_publish(page) -> None:
    """点击 xhs-publish-btn 内的「发布」按钮（依赖页面加载前强制 open shadow）。"""
    _pause(page)
    button = page.locator("xhs-publish-btn").locator("button", has_text="发布").last
    button.wait_for(state="visible", timeout=CLICK_TIMEOUT_MS)
    button.scroll_into_view_if_needed(timeout=CLICK_TIMEOUT_MS)
    button.click(timeout=CLICK_TIMEOUT_MS)
    _pause(page)


def publish_selected_items(
    items: list[dict[str, Any]] | None = None,
    image_path: str | None = None,
    title: str | None = None,
    content: str | None = None,
    tag: str | None = None,
    on_progress: ProgressCb = None,
    is_cancelled: CancelCb = None,
) -> list[dict[str, Any]]:
    """打开创作者图文发布页：上传图片、填标题、填正文。"""
    selected = list(items or [{}])
    total = len(selected)

    def cancelled() -> bool:
        return bool(is_cancelled and is_cancelled())

    # 步骤 1：打开浏览器
    tip(on_progress, 2, f"步骤 1：正在打开浏览器（共 {total} 条）")
    context = open_browser()
    tip(on_progress, 5, "步骤 1：浏览器已打开")

    results: list[dict[str, Any]] = []
    page = None
    for index, item in enumerate(selected):
        if cancelled():
            tip(on_progress, 100.0 * index / max(total, 1), "发布已取消", page, error=True)
            break

        item_id = str(item.get("id") or index + 1)
        item_label = f"第 {index + 1}/{total} 条"
        try:
            # 每条素材新开一个页签
            page = open_new_tab(context)
            page.bring_to_front()
            _prepare_publish_page(page)

            # 步骤 2：打开创作者图文发布页
            tip(on_progress, 20 + 60.0 * index / max(total, 1), f"{item_label} 步骤 2：正在打开图文发布页", page)
            goto_url(page, PUBLISH_URL)
            _pause(page)

            # 步骤 3：等待页面加载完成
            tip(on_progress, 40 + 40.0 * index / max(total, 1), f"{item_label} 步骤 3：等待页面加载完成", page)
            wait_page_ready(page)
            _pause(page)
            tip(on_progress, 50 + 30.0 * index / max(total, 1), f"{item_label} 步骤 3：页面已加载", page)

            # 步骤 4：点击「上传图片」并选择
            local_images: list[Path] = []
            for raw in (image_path, item.get("image_path")):
                text = str(raw or "").strip()
                if not text:
                    continue
                path = Path(text).expanduser()
                if path.is_file():
                    local_images = [path]
                    break
            if not local_images:
                text = str(item.get("id") or "").strip()
                if text.isdigit():
                    share_id = f"{int(text):05d}"
                else:
                    share_id = text.zfill(5) if text else ""
                if not share_id:
                    raise ValueError("请传入要上传的图片路径 image_path，或素材 id")
                publish_dir = str(load_catalog_paths().get(KEY_PUBLISH_DIR) or "").strip()
                if not publish_dir:
                    raise ValueError("请先在「发布设置」中填写发布目录")
                folder = Path(publish_dir).expanduser() / share_id
                local_images = [
                    folder / f"orgin_{share_id}_{n:02d}.jpg" for n in range(1, 5)
                ]
                missing = [str(path) for path in local_images if not path.is_file()]
                if missing:
                    raise FileNotFoundError("找不到要上传的图片：" + "；".join(missing))
            tip(
                on_progress,
                70 + 20.0 * index / max(total, 1),
                f"{item_label} 步骤 4：点击「上传图片」并选择 {', '.join(p.name for p in local_images)}",
                page,
            )
            _click_upload_image(page, local_images)
            _pause(page)
            tip(on_progress, 75 + 10.0 * index / max(total, 1), f"{item_label} 已选择图片", page)

            # 步骤 5：输入标题
            note_title = str(item.get("title") or title or "").strip()
            if not note_title:
                raise ValueError("请传入标题 title")
            tip(
                on_progress,
                82 + 8.0 * index / max(total, 1),
                f"{item_label} 步骤 5：输入标题「{note_title}」",
                page,
            )
            _fill_title(page, note_title)
            _pause(page)

            # 步骤 6：输入正文（TipTap 可编辑区），开头拼【5位数id】
            note_content = str(item.get("content") or content or "").strip()
            if not note_content:
                raise ValueError("请传入正文 content")
            id_text = str(item.get("id") or "").strip()
            if id_text.isdigit():
                note_id = f"{int(id_text):05d}"
            else:
                note_id = id_text.zfill(5) if id_text else ""
            if note_id:
                note_content = f"【{note_id}】{note_content}"
            tip(
                on_progress,
                90 + 5.0 * index / max(total, 1),
                f"{item_label} 步骤 6：输入正文",
                page,
            )
            _fill_content(page, note_content)
            _pause(page)

            # 步骤 7：正文后拼空格，再按空格拆分标签，逐个输入并回车
            note_tags = _split_tags(str(item.get("tag") or tag or ""))
            if note_tags:
                tip(
                    on_progress,
                    91 + 2.0 * index / max(total, 1),
                    f"{item_label} 步骤 7：输入标签 {' '.join(note_tags)}",
                    page,
                )
                _append_tags(page, note_tags)
                _pause(page)

            # 步骤 8：打开「原创声明」
            tip(on_progress, 92 + 3.0 * index / max(total, 1), f"{item_label} 步骤 8：点击「原创声明」", page)
            _click_original_switch(page)
            _pause(page)
            tip(on_progress, 93 + 2.0 * index / max(total, 1), f"{item_label} 步骤 8：勾选并声明原创", page)
            _confirm_original_dialog(page)
            _pause(page) 

            # 步骤 9：点击「发布」
            tip(on_progress, 96 + 2.0 * index / max(total, 1), f"{item_label} 步骤 9：点击「发布」", page)
            _click_publish(page)
            tip(on_progress, 98 + 2.0 * (index + 1) / max(total, 1), f"{item_label} 已发布", page)

            results.append({
                "id": item_id,
                "ok": True,
                "image_path": str(local_images[0]),
                "image_paths": [str(path) for path in local_images],
                "title": note_title,
                "content": note_content,
                "tag": " ".join(note_tags),
                "error": "",
            })
        except Exception as exc:
            tip(
                on_progress,
                80 + 20.0 * (index + 1) / max(total, 1),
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
