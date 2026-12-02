"""自动化 Chrome：用 config 里的 cookie 登录，不写本地用户目录。"""

from __future__ import annotations

import queue
import threading
from concurrent.futures import Future
from typing import Any, Callable, Optional, TypeVar

from api.services.app_setting import (
    get_current_xhs_account,
    get_xhs_account_storage,
    save_xhs_account_storage,
)

PAGE_TIMEOUT_MS = 60_000

_playwright = None
_browser = None
_browser_context = None
_browser_profile_id = None

_T = TypeVar("_T")
_browser_thread: Optional[threading.Thread] = None
_browser_jobs: queue.Queue = queue.Queue()
_browser_thread_lock = threading.Lock()

ProgressCb = Optional[Callable[[float, str], None]]
CancelCb = Optional[Callable[[], bool]]

_OVERLAY_ID = "viya-xhs-publish-panel"
_ENSURE_OVERLAY_JS = f"""
() => {{
  const id = "{_OVERLAY_ID}";
  if (window.__viyaXhsPanelClosed) return false;
  let panel = document.getElementById(id);
  if (!panel) {{
    panel = document.createElement("div");
    panel.id = id;
    panel.innerHTML = [
      '<div class="viya-head">',
      '<div class="viya-title">Viya 发布进度</div>',
      '<button type="button" class="viya-close" aria-label="关闭">×</button>',
      '</div>',
      '<div class="viya-current"></div>',
      '<div class="viya-logs"></div>'
    ].join("");
    panel.style.cssText = [
      "position:fixed",
      "top:16px",
      "right:16px",
      "z-index:2147483647",
      "width:360px",
      "max-width:42vw",
      "padding:12px 14px",
      "border-radius:10px",
      "background:rgba(17,24,39,0.94)",
      "color:#fff",
      "font:13px/1.5 sans-serif",
      "box-shadow:0 10px 28px rgba(0,0,0,.32)",
      "pointer-events:none"
    ].join(";");
    const head = panel.querySelector(".viya-head");
    head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;";
    const title = panel.querySelector(".viya-title");
    title.style.cssText = "font-size:12px;opacity:.75;";
    const closeBtn = panel.querySelector(".viya-close");
    closeBtn.style.cssText = [
      "pointer-events:auto",
      "cursor:pointer",
      "border:0",
      "background:transparent",
      "color:#fff",
      "font-size:20px",
      "line-height:1",
      "width:24px",
      "height:24px",
      "padding:0",
      "opacity:.85"
    ].join(";");
    closeBtn.addEventListener("click", (event) => {{
      event.preventDefault();
      event.stopPropagation();
      window.__viyaXhsPanelClosed = true;
      panel.remove();
    }});
    const current = panel.querySelector(".viya-current");
    current.style.cssText = "font-size:14px;font-weight:600;margin-bottom:8px;";
    const logs = panel.querySelector(".viya-logs");
    logs.style.cssText = "max-height:180px;overflow:hidden;opacity:.9;font-size:12px;";
    (document.body || document.documentElement).appendChild(panel);
  }}
  return true;
}}
"""
_UPDATE_OVERLAY_JS = f"""
([text, error]) => {{
  const panel = document.getElementById("{_OVERLAY_ID}");
  if (!panel) return;
  panel.style.background = error ? "rgba(185,28,28,0.94)" : "rgba(17,24,39,0.94)";
  const current = panel.querySelector(".viya-current");
  const logs = panel.querySelector(".viya-logs");
  if (current) current.textContent = text;
  if (logs) {{
    const line = document.createElement("div");
    line.textContent = text;
    line.style.marginTop = "4px";
    logs.appendChild(line);
    while (logs.children.length > 12) logs.removeChild(logs.firstChild);
  }}
}}
"""


def _force_clear_browser_globals() -> None:
    """线程已退出时无法再调用 Playwright stop，只能丢弃引用。"""
    global _playwright, _browser, _browser_context, _browser_profile_id
    _playwright = None
    _browser = None
    _browser_context = None
    _browser_profile_id = None


def _browser_worker_loop() -> None:
    while True:
        job = _browser_jobs.get()
        if job is None:
            break
        fn, args, kwargs, future = job
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:
            future.set_exception(exc)


def _ensure_browser_thread() -> None:
    global _browser_thread
    with _browser_thread_lock:
        if _browser_thread is not None and _browser_thread.is_alive():
            return
        _force_clear_browser_globals()
        _browser_thread = threading.Thread(
            target=_browser_worker_loop,
            name="ViyaPlaywright",
            daemon=True,
        )
        _browser_thread.start()


def run_on_browser_thread(fn: Callable[..., _T], /, *args: Any, **kwargs: Any) -> _T:
    """Playwright sync API 只能在创建它的同一线程使用；所有浏览器操作走这个专用线程。"""
    if _browser_thread is not None and threading.current_thread() is _browser_thread:
        return fn(*args, **kwargs)
    _ensure_browser_thread()
    future: Future = Future()
    _browser_jobs.put((fn, args, kwargs, future))
    return future.result()


def show_browser_tip(page, text: str, *, error: bool = False) -> None:
    """在当前自动化 Chrome 标签页显示步骤浮层。"""
    if page is None:
        return
    try:
        page.evaluate(_ENSURE_OVERLAY_JS)
        page.evaluate(_UPDATE_OVERLAY_JS, [text, error])
    except Exception:
        return


def tip(
    on_progress: ProgressCb,
    progress: float,
    text: str,
    page=None,
    *,
    error: bool = False,
) -> None:
    """同步提示：自动化 Chrome 浮层。"""
    show_browser_tip(page, text, error=error)
    if on_progress:
        on_progress(max(0.0, min(100.0, progress)), text)


def import_playwright():
    """导入 Playwright。未安装时给出安装命令。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "未安装 Playwright。请先执行 pip install playwright，再执行 playwright install chrome"
        ) from exc
    return sync_playwright


def browser_alive(context) -> bool:
    """判断上次启动的 Chrome 是否还开着。"""
    if context is None:
        return False
    try:
        context.pages
        return True
    except Exception:
        return False


def close_browser() -> None:
    """关掉当前自动化 Chrome，切帐号前先保存 cookie。"""
    global _playwright, _browser, _browser_context, _browser_profile_id
    if _browser_context is not None and _browser_profile_id:
        try:
            save_browser_storage(_browser_profile_id)
        except Exception:
            pass
        try:
            _browser_context.close()
        except Exception:
            pass
    if _browser is not None:
        try:
            _browser.close()
        except Exception:
            pass
    if _playwright is not None:
        try:
            _playwright.stop()
        except Exception:
            pass
    _playwright = None
    _browser = None
    _browser_context = None
    _browser_profile_id = None


def save_browser_storage(account_id: Optional[str] = None) -> dict:
    """把当前 Chrome 的 cookie / localStorage 写入 config。"""
    if not browser_alive(_browser_context):
        return {}
    profile_id = account_id or _browser_profile_id
    if not profile_id:
        account = get_current_xhs_account()
        profile_id = str(account.get("id") or "default")
    storage = _browser_context.storage_state()
    save_xhs_account_storage(profile_id, storage)
    return storage


def open_browser(account_id: Optional[str] = None):
    """打开本机谷歌浏览器，注入 config 里的 cookie；换帐号会先关掉旧窗口。"""
    global _playwright, _browser, _browser_context, _browser_profile_id

    account = get_current_xhs_account() if not account_id else {"id": account_id}
    profile_id = str(account.get("id") or "default").strip() or "default"
    storage = get_xhs_account_storage(profile_id)

    if browser_alive(_browser_context) and _browser_profile_id == profile_id:
        return _browser_context
    if browser_alive(_browser_context):
        close_browser()

    sync_playwright = import_playwright()
    _playwright = sync_playwright().start()
    try:
        _browser = _playwright.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context_kwargs = {"viewport": None}
        if storage:
            context_kwargs["storage_state"] = storage
        _browser_context = _browser.new_context(**context_kwargs)
        _browser_profile_id = profile_id
    except Exception as exc:
        try:
            if _browser is not None:
                _browser.close()
            _playwright.stop()
        except Exception:
            pass
        _playwright = None
        _browser = None
        _browser_context = None
        _browser_profile_id = None
        raise RuntimeError(
            f"无法启动谷歌浏览器，请确认已安装 Chrome。{exc}"
        ) from exc
    return _browser_context


def open_new_tab(context):
    """新开一个标签页。"""
    return context.new_page()


def current_page(context):
    """取当前标签页；没有则新开一个。"""
    return context.pages[0] if context.pages else open_new_tab(context)


def goto_url(page, url: str) -> None:
    """打开指定页面，等到主文档加载完成。"""
    page.goto(url, wait_until="load", timeout=PAGE_TIMEOUT_MS)


def wait_page_ready(page) -> None:
    """再等 DOM 就绪。"""
    page.wait_for_load_state("domcontentloaded", timeout=PAGE_TIMEOUT_MS)
