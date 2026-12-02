"""批量作图服务：校验请求并调用作图引擎。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from api.core.image_composer import BatchImageComposer
from api.core.models import (
    ImageComposeRequest,
    ImageComposeResult,
    ImageEditSetting,
    ImageMaterialSelection,
)


def build_image_request(
    selection: ImageMaterialSelection,
    setting: ImageEditSetting,
    export_dir: str,
) -> ImageComposeRequest:
    export = Path(export_dir).expanduser()
    export.mkdir(parents=True, exist_ok=True)
    return ImageComposeRequest(
        selection=selection,
        setting=setting,
        export_dir=str(export),
    )


def validate_image_request(req: ImageComposeRequest) -> Optional[str]:
    """返回错误信息，通过则 None。"""
    sel = req.selection
    if not sel.images:
        return "请至少勾选一张「图片素材」作为底图。"
    missing = [p for p in sel.images if not Path(p).is_file()]
    if missing:
        return f"有 {len(missing)} 张图片不存在或无法读取，请重新勾选。"
    layers = req.setting.effective_layers()
    if not layers:
        return "模板设置中至少需要一层文本。"
    if not req.export_dir:
        return "图片导出目录无效，请在「素材目录」中配置「图片导出目录」。"
    try:
        Path(req.export_dir).mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return f"无法创建图片导出目录：{exc}"
    return None


def run_image_compose(
    req: ImageComposeRequest,
    *,
    on_progress: Optional[Callable[[float, str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> ImageComposeResult:
    err = validate_image_request(req)
    if err:
        return ImageComposeResult(ok=False, message=err)
    composer = BatchImageComposer(
        req, on_progress=on_progress, is_cancelled=is_cancelled
    )
    return composer.run()
