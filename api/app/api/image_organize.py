"""整理目录：新增图片按已有序号追加，或复制到网盘目录。"""

from __future__ import annotations

import shutil
from threading import Lock
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel

from api.app.schemas import ApiResponse, api_error
from api.config import TMP_DIR

router = APIRouter(prefix="/image", tags=["image"])

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
ORIGIN_PREFIX = "orgin_"
BAIDU_PAN_DIR = TMP_DIR / "content_ai_draw_output_baidu_pan"
DRAW_INPUT_DIR = TMP_DIR / "content_ai_draw_input"
_ORGANIZE_LOCK = Lock()


class OrganizeBody(BaseModel):
    dir: str


def _rename_for_baidu_pan(name: str) -> str:
    if name.lower().startswith(ORIGIN_PREFIX):
        return name[len(ORIGIN_PREFIX) :]
    return name


def organize_baidu_pan_dir(source: Path, dest: Path) -> int:
    folders = sorted((p for p in source.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    if not folders:
        raise ValueError("目录里没有可整理的子文件夹")

    copied = 0
    for folder in folders:
        images = sorted(
            (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
            key=lambda p: p.name.lower(),
        )
        if not images:
            continue
        target_dir = dest / folder.name / folder.name
        target_dir.mkdir(parents=True, exist_ok=True)
        for path in images:
            new_name = _rename_for_baidu_pan(path.name).strip()
            if not new_name:
                continue
            shutil.copy2(path, target_dir / new_name)
            copied += 1
    if not copied:
        raise ValueError("目录里没有可整理的图片")
    return copied


def current_image_number(folder: Path) -> int:
    """返回目录内数字图片文件名的最大序号，空目录为 0。"""
    if not folder.exists():
        return 0
    return max(
        (
            int(p.stem)
            for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS and p.stem.isdecimal()
        ),
        default=0,
    )


@router.get("/organize_status")
def organize_status() -> ApiResponse:
    try:
        with _ORGANIZE_LOCK:
            number = current_image_number(DRAW_INPUT_DIR)
    except OSError as exc:
        return api_error(f"读取当前序号失败：{exc}")
    return ApiResponse(data={"current_number": number, "dir": str(DRAW_INPUT_DIR)})


def append_images(source: Path, dest: Path) -> tuple[int, int, int]:
    """按文件名排序移入目标目录，接着最大数字文件名编号且不覆盖文件。"""
    if source.resolve() == dest.resolve():
        raise ValueError("新增目录不能与目标目录相同，请选择 content_ai_draw_input_add")

    with _ORGANIZE_LOCK:
        images = sorted(
            (p for p in source.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
            key=lambda p: p.name.lower(),
        )
        if not images:
            raise ValueError("目录里没有图片")

        dest.mkdir(parents=True, exist_ok=True)
        start = current_image_number(dest) + 1
        copied = 0
        for number, path in enumerate(images, start=start):
            target = dest / f"{number}{path.suffix.lower()}"
            try:
                # 独占创建：即使其他进程同时写入，也绝不覆盖已有文件。
                with target.open("xb") as output:
                    try:
                        with path.open("rb") as input_file:
                            shutil.copyfileobj(input_file, output)
                    except Exception:
                        output.close()
                        target.unlink()
                        raise
                try:
                    shutil.copystat(path, target)
                    path.unlink()
                except Exception:
                    target.unlink()
                    raise
            except OSError as exc:
                raise OSError(f"已追加 {copied} 张，处理 {path.name} 失败：{exc}") from exc
            copied += 1
        return copied, start, start + copied - 1


@router.post("/organize")
def organize_images(body: OrganizeBody) -> ApiResponse:
    raw = (body.dir or "").strip()
    if not raw:
        return api_error("请填写整理目录")

    folder = Path(raw)
    if not folder.is_dir():
        return api_error(f"目录不存在：{folder}")

    try:
        count, start, end = append_images(folder, DRAW_INPUT_DIR)
    except ValueError as exc:
        return api_error(str(exc))
    except OSError as exc:
        return api_error(f"整理失败：{exc}")

    return ApiResponse(
        message=f"已追加 {count} 张图片到 {DRAW_INPUT_DIR}，序号 {start}–{end}",
        data={"count": count, "dir": str(DRAW_INPUT_DIR), "start": start, "end": end},
    )


@router.post("/organize_baidu_pan")
def organize_baidu_pan(body: OrganizeBody) -> ApiResponse:
    raw = (body.dir or "").strip()
    if not raw:
        return api_error("请填写整理目录2")

    folder = Path(raw)
    if not folder.is_dir():
        return api_error(f"目录不存在：{folder}")

    try:
        count = organize_baidu_pan_dir(folder, BAIDU_PAN_DIR)
    except ValueError as exc:
        return api_error(str(exc))
    except OSError as exc:
        return api_error(f"整理失败：{exc}")

    return ApiResponse(
        message=f"已整理 {count} 张图片到网盘目录",
        data={"count": count, "dir": str(BAIDU_PAN_DIR)},
    )
