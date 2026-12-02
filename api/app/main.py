"""FastAPI 应用：由 python -m api --api 启动。"""

from __future__ import annotations

import mimetypes
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Windows 默认不认识 woff/ttf，FileResponse 会变成 text/plain，浏览器拒绝当字体用
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("font/otf", ".otf")
_FONT_MEDIA_TYPES = {
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}

# 保证以 `python -m api.app.main` 或 uvicorn 启动时能导入项目根模块
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.app.api import (  # noqa: E402
    ai,
    catalog,
    content_ai_draw,
    content_article,
    content_article_person,
    content_video_ai,
    content_video_text,
    dict as dict_api,
    action,
    image_organize,
    batch_rename,
    material,
    template,
    template_article,
    template_image_prompt,
    template_video_draft_image_prompt,
    llm_voice,
    xhs_account,
    skill,
)
from api.config import APP_NAME, APP_VERSION, WEB_DIR, ensure_material_dirs  # noqa: E402
from api.app.web_assets import read_index_html  # noqa: E402
from api.app.schemas import ApiResponse, api_payload  # noqa: E402

ensure_material_dirs()

app = FastAPI(
    title=f"{APP_NAME} API",
    version=APP_VERSION,
    description="Viya 批量创作前后端分离接口",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api"
app.include_router(catalog.router, prefix=API_PREFIX)
app.include_router(material.router, prefix=API_PREFIX)
app.include_router(material.music_router, prefix=API_PREFIX)
app.include_router(material.video_image_router, prefix=API_PREFIX)
app.include_router(material.video_router, prefix=API_PREFIX)
app.include_router(material.music_text_router, prefix=API_PREFIX)
app.include_router(content_article.router, prefix=API_PREFIX)
app.include_router(content_article_person.person_router, prefix=API_PREFIX)
app.include_router(content_article_person.type_router, prefix=API_PREFIX)
app.include_router(content_article_person.thing_router, prefix=API_PREFIX)
app.include_router(content_article_person.keyword_router, prefix=API_PREFIX)
app.include_router(content_article_person.refer_router, prefix=API_PREFIX)
app.include_router(content_article_person.hot_router, prefix=API_PREFIX)
app.include_router(content_ai_draw.router, prefix=API_PREFIX)
app.include_router(content_video_text.router, prefix=API_PREFIX)
app.include_router(content_video_ai.router, prefix=API_PREFIX)
app.include_router(template.router, prefix=API_PREFIX)
app.include_router(template_article.router, prefix=API_PREFIX)
app.include_router(template_image_prompt.router, prefix=API_PREFIX)
app.include_router(template_video_draft_image_prompt.router, prefix=API_PREFIX)
app.include_router(action.router, prefix=API_PREFIX)
app.include_router(image_organize.router, prefix=API_PREFIX)
app.include_router(batch_rename.router, prefix=API_PREFIX)
app.include_router(llm_voice.router, prefix=API_PREFIX)
app.include_router(ai.router, prefix=API_PREFIX)
app.include_router(dict_api.router, prefix=API_PREFIX)
app.include_router(xhs_account.router, prefix=API_PREFIX)
app.include_router(skill.router, prefix=API_PREFIX)


@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, str):
        message, data = detail, None
    else:
        message, data = "请求失败", detail
    return JSONResponse(
        status_code=exc.status_code,
        content=api_payload(exc.status_code, message, data),
    )


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content=api_payload(422, "参数错误", exc.errors()),
    )


@app.get("/api/health")
def health():
    return ApiResponse(data={"name": APP_NAME, "version": APP_VERSION})


@app.post("/api/system/restart")
def restart_server():
    from api.services.local_api_server import schedule_restart

    schedule_restart()
    return ApiResponse(message="正在重启服务")


# 托管静态前端 web/（无脚手架，直接引用 Vue/Element UMD）
if WEB_DIR.is_dir():
    css_dir = WEB_DIR / "css"
    js_dir = WEB_DIR / "js"
    pages_dir = WEB_DIR / "pages"
    fonts_dir = WEB_DIR / "fonts"
    if css_dir.is_dir():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="web-css")
    if js_dir.is_dir():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="web-js")
    if pages_dir.is_dir():
        app.mount("/pages", StaticFiles(directory=str(pages_dir)), name="web-pages")
    if fonts_dir.is_dir():
        app.mount("/fonts", StaticFiles(directory=str(fonts_dir)), name="web-fonts")

    @app.get("/")
    def index_page():
        # 注入自动资源版本，避免手改 ?v= 缓存参数
        return HTMLResponse(read_index_html())

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        # 非 API 路径回退到静态前端
        if full_path.startswith("api"):
            return JSONResponse(status_code=404, content=api_payload(404, "Not Found"))
        candidate = WEB_DIR / full_path
        if candidate.is_file():
            media_type = _FONT_MEDIA_TYPES.get(candidate.suffix.lower())
            return FileResponse(str(candidate), media_type=media_type)
        return HTMLResponse(read_index_html())


def run(host: str = "127.0.0.1", port: int = 8787) -> None:
    import uvicorn

    uvicorn.run("api.app.main:app", host=host, port=port, reload=False)
