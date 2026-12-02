"""通用 Skill 文件读取 API：供各业务把 skill.md 作为 AI 提示词入参获取。"""

from __future__ import annotations

from fastapi import APIRouter

from api.app.schemas import ApiResponse, SkillPromptBody, api_error
from api.config import BASE_DIR

router = APIRouter(prefix="/skill", tags=["skill"])

SKILL_BASE_DIR = BASE_DIR / "skill"


def read_skill_prompt(rel_path: str) -> str:
    """读取 skill 目录下的 md 文件，去掉 YAML frontmatter 后返回正文。"""
    rel = (rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not rel.lower().endswith(".md"):
        raise ValueError("仅支持读取 .md 文件")
    target = (SKILL_BASE_DIR / rel).resolve()
    if not target.is_relative_to(SKILL_BASE_DIR.resolve()):
        raise ValueError("路径越界，仅允许读取 skill 目录内的文件")
    if not target.is_file():
        raise ValueError(f"文件不存在：{rel}")
    text = target.read_text(encoding="utf-8").strip()
    # 去掉 YAML frontmatter，仅保留提示词正文
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            text = parts[2].strip()
    return text


@router.post("/prompt")
def get_skill_prompt(body: SkillPromptBody) -> ApiResponse:
    """按 skill 目录相对路径读取 md 文件内容（如 「【content_article_refer】仿文_提取提纲/skill.md」）。"""
    try:
        return ApiResponse(data={"skill_prompt": read_skill_prompt(body.path)})
    except ValueError as exc:
        return api_error(str(exc))
