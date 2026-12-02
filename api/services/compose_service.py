"""合成服务：校验请求并调用核心引擎。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from api.core.composer import BatchComposer
from api.core.models import (
    ComposeRequest,
    ComposeResult,
    EditSetting,
    MaterialSelection,
)


def build_request(
    selection: MaterialSelection,
    setting: EditSetting,
    export_dir: str,
) -> ComposeRequest:
    export = Path(export_dir).expanduser()
    export.mkdir(parents=True, exist_ok=True)
    return ComposeRequest(
        selection=selection,
        setting=setting,
        export_dir=str(export),
    )


def validate_request(req: ComposeRequest) -> Optional[str]:
    """返回错误信息，通过则 None。"""
    sel = req.selection
    if sel.total() == 0:
        return "请先勾选素材后再开始合成。"
    if not sel.videos:
        return "请至少勾选「视频素材」作为画面。"
    if not req.export_dir:
        return "导出目录无效，请在「素材目录」中配置导出路径。"
    try:
        Path(req.export_dir).mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return f"无法创建导出目录：{exc}"
    return None


def run_compose(
    req: ComposeRequest,
    *,
    on_progress: Optional[Callable[[float, str], None]] = None,
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> ComposeResult:
    err = validate_request(req)
    if err:
        return ComposeResult(ok=False, message=err)
    composer = BatchComposer(req, on_progress=on_progress, is_cancelled=is_cancelled)
    return composer.run()
