"""前端静态资源缓存版本（按文件修改时间自动生成，无需手改）。"""

from __future__ import annotations

from api.config import WEB_DIR

# 只跟踪业务资源；第三方大库（vue/ckeditor 等）几乎不变，避免扫全树拖慢启动
_ASSET_GLOBS = (
    "index.html",
    "css/app.css",
    "css/element-icons.css",
    "js/api/*.js",
    "js/store/*.js",
    "js/start.js",
    "js/router.js",
    "pages/**/*.html",
)


def web_asset_version() -> str:
    """按业务文件最新 mtime 生成版本号；文件未改则保持不变（不会无故整页刷新）。"""
    latest = 0
    for pattern in _ASSET_GLOBS:
        for path in WEB_DIR.glob(pattern):
            if not path.is_file():
                continue
            try:
                mtime = int(path.stat().st_mtime)
            except OSError:
                continue
            if mtime > latest:
                latest = mtime
    return str(latest or 0)


def inject_asset_version(html: str) -> str:
    """把 index.html 中的 __ASSET_VERSION__ 替换为当前版本。"""
    return html.replace("__ASSET_VERSION__", web_asset_version())


def read_index_html() -> str:
    path = WEB_DIR / "index.html"
    text = path.read_text(encoding="utf-8")
    return inject_asset_version(text)
