"""薄荷图床 CDN 上传服务。

负责把本地文件上传到薄荷图床（s1.mintiny.com），
并提供文章配图 CDN 链接映射（cdn.json）的读写。
"""

from __future__ import annotations

import json
from pathlib import Path

import requests

CDN_UPLOAD_URL = "https://s1.mintiny.com/viya/api/upload/"
CDN_API_TOKEN = "3f02f2c87e708f57acdf"
_CDN_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}


def upload_file(file_path: Path, upload_dir: str) -> str:
    """上传单个文件到薄荷图床，成功返回 URL，失败抛 RuntimeError。

    upload_dir 为图床上的目录路径（如 /content_article/3/）。
    """
    file_path = Path(file_path)
    mime = _CDN_MIME_TYPES.get(file_path.suffix.lower(), "application/octet-stream")
    data = {
        "api_token": CDN_API_TOKEN,
        "mode": "2",
        "uploadPath": upload_dir,
        "watermark": "0",
    }
    try:
        with file_path.open("rb") as f:
            files = {"uploadedFile": (file_path.name, f, mime)}
            response = requests.post(CDN_UPLOAD_URL, data=data, files=files, timeout=60)
    except requests.RequestException as exc:
        raise RuntimeError(f"请求异常：{exc}") from exc
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}")
    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError("响应不是有效的 JSON") from exc
    url = result.get("url")
    ok = result.get("status") == "success" or str(result.get("statusCode")) == "200"
    if ok and url:
        return str(url)
    raise RuntimeError(str(result.get("msg") or "上传失败"))


def cdn_map_path(base_dir: Path) -> Path:
    """CDN 映射文件路径：{base_dir}/cdn.json。"""
    return Path(base_dir) / "cdn.json"


def load_cdn_map(base_dir: Path) -> dict[str, str]:
    """读取 {base_dir}/cdn.json，返回 {文件名: CDN URL}，无记录时返回空。"""
    path = cdn_map_path(base_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items() if v}
    except (OSError, ValueError):
        return {}


def save_cdn_map(base_dir: Path, mapping: dict[str, str]) -> None:
    """把 {文件名: CDN URL} 映射写入 {base_dir}/cdn.json。"""
    path = cdn_map_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")
