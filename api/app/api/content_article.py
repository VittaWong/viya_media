"""文章素材 CRUD API。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from api.app.schemas import (
    ApiResponse,
    ArticleCreateBody,
    ArticleUpdateBody,
    IdBody,
    ArticleGenerateImageBody,
    MaterialIdsBody,
    ScriptEnabledBody,
    api_error,
)
from api.config import tmp_dir_for
from api.core.article_template import (
    ArticleTemplateError,
    markdown_to_html,
    render_article,
    resolve_template,
)
from api.services import content_db
from api.services.app_setting import get_comfyui_draft_setting, get_article_image_setting
from api.services.cdn_service import load_cdn_map, save_cdn_map, upload_file
from api.services.comfyui_service import generate_image

router = APIRouter(prefix="/content_article", tags=["content_article"])
ARTICLE_IMPORT_DIR = tmp_dir_for("content_article")

IMAGE_MARK_RE = re.compile(r"【图(\d+)\s*[:：]([^】]*)】")
_ARTICLE_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_ARTICLE_IMAGE_NUMBER_RE = re.compile(r"(\d+)")


def _article_image_dir(article_id: int) -> Path:
    """文章配图目录：tmp/content_article/{文章ID}/image。"""
    return ARTICLE_IMPORT_DIR / str(article_id) / "image"


def _article_image_files(article_id: int) -> list[Path]:
    """按生成序号返回文章配图文件列表（tmp/content_article/{id}/image）。"""
    directory = _article_image_dir(article_id)
    if not directory.is_dir():
        return []
    files = [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in _ARTICLE_IMAGE_SUFFIXES
    ]
    return sorted(
        files,
        key=lambda path: [int(part) if part.isdigit() else part for part in _ARTICLE_IMAGE_NUMBER_RE.split(path.name.lower())],
    )


@router.get("/{article_id}/image/{filename}")
def article_image(article_id: int, filename: str) -> FileResponse:
    """提供文章配图文件，URL 与磁盘目录一致：/content_article/{文章ID}/image/{文件名}。"""
    directory = _article_image_dir(article_id).resolve()
    candidate = (directory / filename).resolve()
    try:
        candidate.relative_to(directory)
    except ValueError:
        raise HTTPException(status_code=404, detail="非法路径")
    if not candidate.is_file() or candidate.suffix.lower() not in _ARTICLE_IMAGE_SUFFIXES:
        raise HTTPException(status_code=404, detail=f"文章 {article_id} 没有配图文件：{filename}")
    return FileResponse(candidate)


def _article_image_name_map(article_id: int) -> dict[int, str]:
    """把配图文件名按其中数字编号映射：1.jpg -> 1，orgin_00002.jpg -> 2。"""
    mapping: dict[int, str] = {}
    for path in _article_image_files(article_id):
        numbers = [part for part in _ARTICLE_IMAGE_NUMBER_RE.split(path.name) if part.isdigit()]
        if numbers:
            mapping.setdefault(int(numbers[-1]), path.name)
    return mapping


def _article_ref(article_id: object) -> str:
    return content_db.coerce_content_article_ref(article_id)


def _article_id(ref: str) -> int:
    return content_db.content_article_id_from_ref(ref)


def _extract_image_prompts(markdown: str) -> list[str]:
    """按【图N:提示词】序号提取提示词列表，跳过空提示词。"""
    marks = [
        (int(number), prompt.strip())
        for number, prompt in IMAGE_MARK_RE.findall(str(markdown or ""))
        if prompt.strip()
    ]
    marks.sort(key=lambda item: item[0])
    return [prompt for _number, prompt in marks]


@router.get("/get_list")
def list_article() -> ApiResponse:
    records = content_db.list_content_article()
    items = [
        {
            "id": _article_id(ref),
            "name": title,
            "title": title,
            "markdown": markdown,
            "enabled": enabled,
            "image_generated": image_generated,
            "cdn_uploaded": cdn_uploaded,
            "image_prompts": _extract_image_prompts(markdown),
        }
        for title, ref, markdown, enabled, image_generated, cdn_uploaded in records
    ]
    return ApiResponse(data={"list": items, "counts": len(items)})


@router.post("/import")
def import_article() -> ApiResponse:
    ARTICLE_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (
            path
            for path in ARTICLE_IMPORT_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in {".txt", ".md"}
        ),
        key=lambda path: path.name.lower(),
    )
    if not paths:
        return api_error("tmp/content_article 目录中没有可导入的 TXT 或 Markdown 文件")

    existing_markdown = {markdown for _, _, markdown, _, _, _ in content_db.list_content_article()}
    articles: list[tuple[str, str, bool]] = []
    skipped: list[str] = []
    duplicates: list[str] = []
    for path in paths:
        try:
            content = path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            skipped.append(path.name)
            continue
        if not content:
            skipped.append(path.name)
            continue
        if content in existing_markdown:
            duplicates.append(path.name)
            continue
        markdown = content
        title = path.stem.strip() or "未命名文章"
        existing_markdown.add(markdown)
        articles.append((title, markdown, True))

    imported = content_db.add_content_article_list(articles)
    if not imported:
        message = "没有新增文章"
        if duplicates:
            message += f"，{len(duplicates)} 个文件已经导入过"
        if skipped:
            message += f"，{len(skipped)} 个文件为空或无法读取"
        payload = {"imported": 0, "duplicates": duplicates, "skipped": skipped, "ids": []}
        if duplicates and not skipped:
            return ApiResponse(message=message, data=payload)
        return api_error(message, data=payload)

    message = f"已从 tmp/content_article 导入 {len(imported)} 篇文章"
    details: list[str] = []
    if duplicates:
        details.append(f"{len(duplicates)} 个文件已导入过")
    if skipped:
        details.append(f"{len(skipped)} 个文件为空或无法读取")
    if details:
        message += "，" + "，".join(details)
    return ApiResponse(
        message=message,
        data={
            "imported": len(imported),
            "duplicates": duplicates,
            "skipped": skipped,
            "ids": [_article_id(ref) for ref in imported],
        },
    )


def _article_cdn_map(article_id: int) -> dict[str, str]:
    """读取文章配图 CDN 链接映射：{文件名: CDN URL}，无记录时返回空。"""
    return load_cdn_map(ARTICLE_IMPORT_DIR / str(article_id))


@router.post("/cdn_uploaded/set")
def set_article_cdn_uploaded(body: ScriptEnabledBody) -> ApiResponse:
    ids: list[int] = []
    for raw in body.ids:
        try:
            ids.append(_article_id(_article_ref(raw)))
        except (KeyError, ValueError, TypeError):
            continue
    if not ids:
        return api_error("请选择要设置的文章")
    updated = content_db.set_content_article_cdn_uploaded(ids, body.enabled)
    status = "已上传" if body.enabled else "未上传"
    return ApiResponse(message=f"已将 {updated} 篇文章标记为{status}CDN", data={"updated": updated})


@router.post("/upload_cdn")
def upload_article_cdn(body: MaterialIdsBody) -> ApiResponse:
    """把所选文章的配图上传到薄荷图床，并把 CDN 链接写入 cdn.json。

    图床目录固定为 /tmp/{文章ID}/（保留原文件名，如 1.jpg），
    上传成功后，文章渲染时【图N】标记优先使用 CDN 链接；失败文件保留本地引用。
    """
    ids: list[int] = []
    for raw in body.ids:
        try:
            ids.append(_article_id(_article_ref(raw)))
        except (KeyError, ValueError, TypeError):
            continue
    if not ids:
        return api_error("请选择要上传的文章")

    uploaded = 0
    skipped: list[int] = []
    failed: list[dict] = []
    succeeded_ids: list[int] = []
    for article_id in ids:
        files = _article_image_files(article_id)
        if not files:
            skipped.append(article_id)
            continue
        mapping = _article_cdn_map(article_id)
        upload_dir = f"/tmp/{article_id}/"
        ok_count = 0
        for path in files:
            try:
                mapping[path.name] = upload_file(path, upload_dir)
                uploaded += 1
                ok_count += 1
            except RuntimeError as exc:
                failed.append({"id": article_id, "file": path.name, "error": str(exc)})
        save_cdn_map(ARTICLE_IMPORT_DIR / str(article_id), mapping)
        if ok_count == len(files):
            succeeded_ids.append(article_id)
    if succeeded_ids:
        content_db.set_content_article_cdn_uploaded(succeeded_ids, True)

    parts = [f"已上传 {uploaded} 张配图"]
    if skipped:
        parts.append(f"{len(skipped)} 篇文章没有配图（ID：{'、'.join(map(str, skipped))}）")
    if failed:
        parts.append(f"{len(failed)} 张失败")
    return ApiResponse(message="；".join(parts) + "。", data={"uploaded": uploaded, "skipped": skipped, "failed": failed})


def _render_markdown_with_template(title: str, markdown: str, article_id: int) -> tuple[str, str]:
    content_db.ensure_template_article()
    configured = content_db.get_selected_template_article_name()
    template = resolve_template(configured)
    rendered_markdown = str(markdown or "")
    # 已有生成图片文件时，图片标记转成 img 引用（文件按【图N】编号对应实际文件名）；
    # cdn.json 中已有 CDN 链接的文件优先使用 CDN URL，否则用本地接口地址
    if _article_image_files(article_id):
        name_map = _article_image_name_map(article_id)
        files = _article_image_files(article_id)
        cdn_map = _article_cdn_map(article_id)

        def _replace_mark(match: re.Match) -> str:
            number = int(match.group(1))
            filename = name_map.get(number)
            if not filename and 1 <= number <= len(files):
                filename = files[number - 1].name
            if not filename:
                return match.group(0)
            url = cdn_map.get(filename)
            if not url:
                url = f"/api/content_article/{article_id}/image/{filename}"
            return f"![【图{number}】]({url})"

        rendered_markdown = IMAGE_MARK_RE.sub(_replace_mark, rendered_markdown)
    body_html = markdown_to_html(rendered_markdown)
    return render_article(template, title, body_html, {}), str(template["template_id"])


@router.post("/get")
def get_article(body: IdBody) -> ApiResponse:
    ref = _article_ref(body.id)
    try:
        title, markdown, enabled, image_generated, cdn_uploaded = content_db.get_content_article(ref)
        rendered_html, actual_template_id = _render_markdown_with_template(title, markdown, _article_id(ref))
    except (KeyError, ValueError, ArticleTemplateError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(
        data={
            "id": _article_id(ref),
            "title": title,
            "markdown": markdown,
            "enabled": enabled,
            "image_generated": image_generated,
            "cdn_uploaded": cdn_uploaded,
            "rendered_html": rendered_html,
            "template_id": actual_template_id,
        }
    )


@router.post("/add")
def create_article(body: ArticleCreateBody) -> ApiResponse:
    if not body.title.strip():
        return api_error("标题不能为空")
    markdown = body.markdown.strip()
    if not markdown:
        return api_error("Markdown 不能为空")
    ref = content_db.add_content_article(body.title, markdown, enabled=body.enabled)
    return ApiResponse(message="已添加文章", data={"id": _article_id(ref)})


@router.post("/edit")
def update_article(body: ArticleUpdateBody) -> ApiResponse:
    if not body.title.strip():
        return api_error("标题不能为空")
    markdown = body.markdown.strip()
    if not markdown:
        return api_error("Markdown 不能为空")
    ref = _article_ref(body.id)
    try:
        content_db.update_content_article(ref, body.title, markdown, enabled=body.enabled)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已更新文章", data={"id": _article_id(ref)})


@router.post("/del")
def delete_article(body: IdBody) -> ApiResponse:
    ref = _article_ref(body.id)
    try:
        content_db.delete_content_article(ref)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(message="已删除文章")


@router.post("/image_generated/set")
def set_article_image_generated(body: ScriptEnabledBody) -> ApiResponse:
    ids: list[int] = []
    for raw in body.ids:
        try:
            ids.append(_article_id(_article_ref(raw)))
        except (KeyError, ValueError, TypeError):
            continue
    if not ids:
        return api_error("请选择要设置的文章")
    updated = content_db.set_content_article_image_generated(ids, body.enabled)
    status = "已生成" if body.enabled else "未生成"
    return ApiResponse(message=f"已将 {updated} 篇文章标记为{status}图片", data={"updated": updated})


@router.post("/generate_image")
def generate_article_images(body: ArticleGenerateImageBody) -> ApiResponse:
    """批量调用 ComfyUI 为所选文章生成配图。

    请求体 items：[{"id": 文章ID, "image_prompts": ["提示词1", ...]}]，
    提示词列表与文章【图N:提示词】标记序号一致（第 i 个提示词对应【图i】）。
    图片输出到 tmp/content_article/{文章ID}，全部成功的文章自动标记
    image_generated=1。
    """
    selected: list[tuple[int, list[str]]] = []
    for item in body.items:
        try:
            article_id = _article_id(_article_ref(item.id))
        except (KeyError, ValueError, TypeError):
            continue
        prompts = [str(prompt).strip() for prompt in item.image_prompts if str(prompt).strip()]
        if prompts:
            selected.append((article_id, prompts))
    if not selected:
        return api_error("请选择要生成图片的文章，且至少包含一个图片提示词")

    all_records = content_db.list_content_article()
    existing_ids = {_article_id(ref) for _title, ref, _markdown, _, _, _ in all_records}
    selected = [(article_id, prompts) for article_id, prompts in selected if article_id in existing_ids]
    if not selected:
        return api_error("所选文章不存在或已被删除")

    saved = get_comfyui_draft_setting()
    try:
        batch_size = int(saved.get("batch_size", 1))
    except (TypeError, ValueError):
        return api_error("批量数量必须是整数，请先在设置中配置")
    if batch_size <= 0:
        return api_error("批量数量必须大于 0，请先在设置中配置")
    image_size = get_article_image_setting()
    width = int(image_size["width"])
    height = int(image_size["height"])

    comfyui_path = str(saved.get("comfyui_path") or "").strip()
    if not comfyui_path:
        return api_error("请先在设置中配置 ComfyUI 目录")

    cid = datetime.now().strftime("%Y%m%d%H%M%S")
    results = []
    succeeded_ids: list[int] = []
    for index, (article_id, prompts) in enumerate(selected):
        article_cid = cid if len(selected) == 1 else f"{cid}_{index + 1:03d}"
        output_path_str = _article_image_dir(article_id).as_posix()

        mark_results = []
        for prompt in prompts:
            try:
                response = generate_image(
                    prompt,
                    article_cid,
                    output_path_str,
                    "",
                    width,
                    height,
                    batch_size=batch_size,
                    filename_delimiter="",
                    filename_number_padding=1,
                    print_workflow=True,
                )
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                mark_results.append({"ok": False, "error": str(exc)})
            else:
                mark_results.append(
                    {
                        "ok": response is not None,
                        "error": "" if response else "ComfyUI 请求失败，请确认本地服务已启动",
                    }
                )

        ok_count = sum(1 for item in mark_results if item["ok"])
        failed = [item for item in mark_results if not item["ok"]]
        if ok_count == len(mark_results):
            succeeded_ids.append(article_id)
        results.append(
            {
                "id": article_id,
                "ok": ok_count == len(mark_results),
                "count": ok_count,
                "total": len(mark_results),
                "cid": article_cid,
                "output_path": output_path_str,
                "error": failed[0]["error"] if failed else "",
            }
        )

    if succeeded_ids:
        content_db.set_content_article_image_generated(succeeded_ids, True)

    success_count = sum(1 for result in results if result["ok"])
    failed_count = len(results) - success_count
    message = f"已提交 {success_count} 篇文章的 ComfyUI 生图任务"
    if failed_count:
        message += f"，{failed_count} 篇提交失败"
        return api_error(message, data=results)
    return ApiResponse(message=message, data=results)
