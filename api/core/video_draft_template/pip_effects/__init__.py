"""自研画中画特效包：每个特效一个模块，由引擎自动发现。"""

from __future__ import annotations

from .engine import (
    PIP_PAGE_TRACK,
    apply_pip_motion,
    build_switch_segments,
    discover_effects,
    ensure_pip_page_track,
    get_pip_effect,
    is_custom_pip_intro,
    list_pip_intro_effects,
    register_effect,
)

discover_effects()
PIP_INTRO_EFFECTS = list_pip_intro_effects()

__all__ = [
    "PIP_INTRO_EFFECTS",
    "PIP_PAGE_TRACK",
    "apply_pip_motion",
    "build_switch_segments",
    "discover_effects",
    "ensure_pip_page_track",
    "get_pip_effect",
    "is_custom_pip_intro",
    "list_pip_intro_effects",
    "register_effect",
]
