"""文章人设与类目 CRUD API。"""

from __future__ import annotations

import html as html_module
import json
import re
from pathlib import Path
from typing import List, Optional, Union

from fastapi import APIRouter

from api.app.schemas import (
    ApiResponse,
    ArticlePersonCreateBody,
    ArticlePersonThingCreateBody,
    ArticlePersonThingUpdateBody,
    ArticlePersonUpdateBody,
    ArticleThingImportBody,
    ArticleThingImportDeleteBody,
    ArticlePersonaGenerateBody,
    ArticleKeywordCreateBody,
    ArticleKeywordUpdateBody,
    ArticleKeywordImportBody,
    ArticleHotFetchBody,
    ArticleReferAddBody,
    ArticleReferUpdateBody,
    ArticleTypeCreateBody,
    ArticleTypeUpdateBody,
    IdBody,
    MaterialIdsBody,
    ReferOutlineImportBody,
    ReferWriteArticleBody,
    api_error,
)
from api.app.api.skill import read_skill_prompt
from api.config import tmp_dir_for
from api.services import content_db

person_router = APIRouter(prefix="/content_article_person", tags=["content_article_person"])
type_router = APIRouter(prefix="/content_article_type", tags=["content_article_type"])
thing_router = APIRouter(prefix="/content_article_person_thing", tags=["content_article_person_thing"])
keyword_router = APIRouter(prefix="/content_keyword", tags=["content_keyword"])
refer_router = APIRouter(prefix="/content_article_refer", tags=["content_article_refer"])
hot_router = APIRouter(prefix="/content_article_hot", tags=["content_article_hot"])

THING_IMPORT_DIR = tmp_dir_for("content_article_person_thing")
PERSON_IMPORT_DIR = tmp_dir_for("content_article_person")

_PERSON_LIST_FIELDS = {
    "family": ("relation", "name", "gender", "birth_date", "age", "education", "work_unit", "position", "hobby", "health_status", "pathology", "income_level", "social_circle", "speech_traits", "daily_routine", "remark"),
    "education_experience": ("start_date", "end_date", "school", "major", "degree", "remark"),
    "work_experience": ("start_date", "end_date", "company", "position", "description", "tenure", "leave_reason"),
    "languages": ("language", "level"),
}
_PERSON_NUMBER_FIELDS = {
    "family": frozenset({"age"}),
    "work_experience": frozenset({"tenure"}),
}


def _clean_scalar(value: object, *, number: bool) -> object:
    """文本字段去空白；数字字段存整数，空值存空字符串。"""
    if not number:
        return str(value or "").strip()
    if value is None or value == "":
        return ""
    try:
        return int(value)
    except (TypeError, ValueError):
        text = str(value).strip()
        return int(text) if text.isdigit() else ""


def _clean_person_list(value: object, keys: tuple[str, ...], number_keys: frozenset[str] = frozenset()) -> str:
    """把 JSON 数组清洗成入库用的 JSON 字符串，丢掉空记录。"""
    if not isinstance(value, list):
        return ""
    cleaned: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        record = {key: _clean_scalar(item.get(key), number=key in number_keys) for key in keys}
        if any(str(item_value).strip() for item_value in record.values()):
            cleaned.append(record)
    return json.dumps(cleaned, ensure_ascii=False)


def _parse_person_json(text: str) -> dict:
    """解析人设 JSON：一个人设一个对象，家庭/教育/工作/语言为对象数组。"""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("人设文件必须是 JSON 对象")
    record = {
        "type_name": str(data.get("type_name") or "").strip(),
        "name": str(data.get("name") or "").strip(),
        "nickname": str(data.get("nickname") or "").strip(),
        "gender": str(data.get("gender") or "").strip(),
        "birth_date": str(data.get("birth_date") or "").strip(),
        "age": str(data.get("age") or "").strip(),
        "marital_status": str(data.get("marital_status") or "").strip(),
        "height": str(data.get("height") or "").strip(),
        "weight": str(data.get("weight") or "").strip(),
        "residence": str(data.get("residence") or "").strip(),
        "native_place": str(data.get("native_place") or "").strip(),
        "occupation": str(data.get("occupation") or "").strip(),
        "hobby": str(data.get("hobby") or "").strip(),
        "health_status": str(data.get("health_status") or "").strip(),
        "pathology": str(data.get("pathology") or "").strip(),
        "personality": str(data.get("personality") or "").strip(),
        "values": str(data.get("values") or "").strip(),
        "expertise": str(data.get("expertise") or "").strip(),
        "life_stage": str(data.get("life_stage") or "").strip(),
        "taboo": str(data.get("taboo") or "").strip(),
        "income_level": str(data.get("income_level") or "").strip(),
        "social_circle": str(data.get("social_circle") or "").strip(),
        # speech_traits 替换旧 catchphrase；旧文件仍兼容读取
        "speech_traits": str(data.get("speech_traits") or data.get("catchphrase") or "").strip(),
        "daily_routine": str(data.get("daily_routine") or "").strip(),
        "writing_style": str(data.get("writing_style") or "").strip(),
        "writing_example": str(data.get("writing_example") or "").strip(),
    }
    for field, keys in _PERSON_LIST_FIELDS.items():
        record[field] = _clean_person_list(data.get(field), keys, _PERSON_NUMBER_FIELDS.get(field, frozenset()))
    return record

_THING_FIELD_RE = re.compile(r"^\s*(time|thing|insight)\s*[：:]\s*(.*)$", re.IGNORECASE)


def _parse_thing_text(text: str) -> list[dict]:
    """解析人物经历 TXT：每文件一条记录，字段 time/thing/insight（不含 name）。"""
    record = {"time": "", "thing": "", "insight": ""}
    last_key: Optional[str] = None
    for line in text.splitlines():
        match = _THING_FIELD_RE.match(line)
        if match:
            last_key = match.group(1).lower()
            record[last_key] = match.group(2).strip()
        elif last_key and line.strip():
            record[last_key] = (record[last_key] + "\n" + line.strip()).strip()
    if record["thing"].strip():
        return [record]
    return []


# ---------------- 类目 ----------------


@type_router.get("/get_list")
def list_types() -> ApiResponse:
    return ApiResponse(data={"list": content_db.list_article_types()})


@type_router.post("/add")
def add_type(body: ArticleTypeCreateBody) -> ApiResponse:
    if not body.name.strip():
        return api_error("类目名称不能为空")
    type_id = content_db.add_article_type(body.name)
    return ApiResponse(message="已添加类目", data={"id": type_id})


@type_router.post("/edit")
def edit_type(body: ArticleTypeUpdateBody) -> ApiResponse:
    if not body.name.strip():
        return api_error("类目名称不能为空")
    try:
        content_db.update_article_type(int(body.id), body.name)
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新类目", data={"id": int(body.id)})


@type_router.post("/del")
def del_type(body: IdBody) -> ApiResponse:
    try:
        content_db.delete_article_type(int(body.id))
    except (KeyError, ValueError) as exc:
        return api_error(str(exc))
    return ApiResponse(message="已删除类目")


# ---------------- 人设 ----------------


@person_router.get("/get_list")
def list_persons() -> ApiResponse:
    items = content_db.list_article_persons()
    return ApiResponse(data={"list": items, "counts": len(items)})


@person_router.post("/add")
def add_person(body: ArticlePersonCreateBody) -> ApiResponse:
    if not body.name.strip():
        return api_error("姓名不能为空")
    person_id = content_db.add_article_person(body.model_dump(), type_id=body.type_id)
    return ApiResponse(message="已添加人设", data={"id": person_id})


@person_router.post("/edit")
def edit_person(body: ArticlePersonUpdateBody) -> ApiResponse:
    if not body.name.strip():
        return api_error("姓名不能为空")
    try:
        content_db.update_article_person(
            int(body.id), body.model_dump(exclude_unset=True), type_id=body.type_id
        )
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新人设", data={"id": int(body.id)})


@person_router.post("/import")
def import_persons() -> ApiResponse:
    """导入 tmp/content_article_person 目录下的 JSON，一个人设一个文件。"""
    PERSON_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        (path for path in PERSON_IMPORT_DIR.glob("*.json") if path.is_file()),
        key=lambda path: path.name.lower(),
    )
    if not paths:
        return api_error("tmp/content_article_person 目录中没有可导入的 JSON 文件")

    type_ids = {str(item["name"]): int(item["id"]) for item in content_db.list_article_types()}
    imported: list[int] = []
    skipped: list[str] = []
    for path in paths:
        try:
            record = _parse_person_json(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            skipped.append(path.name + "（无法读取）")
            continue
        except (json.JSONDecodeError, ValueError):
            skipped.append(path.name + "（不是合法的人设 JSON）")
            continue
        if not record["name"].strip():
            skipped.append(path.name + "（缺少姓名）")
            continue
        type_name = record.pop("type_name").strip()
        type_id = type_ids.get(type_name) if type_name else None
        if type_name and type_id is None:
            skipped.append(path.name + f"（类目「{type_name}」不存在）")
            continue
        imported.append(content_db.add_article_person(record, type_id=type_id))
    if not imported:
        return api_error("没有导入任何人设：" + "；".join(skipped))
    message = f"已从 tmp/content_article_person 导入 {len(imported)} 个人设"
    if skipped:
        message += "，跳过：" + "、".join(skipped)
    return ApiResponse(message=message, data={"imported": len(imported), "ids": imported, "skipped": skipped})


@person_router.post("/del")
def del_person(body: IdBody) -> ApiResponse:
    try:
        content_db.delete_article_person(int(body.id))
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已删除人设")


# ---------------- 经历 ----------------


@thing_router.get("/get_list")
def list_things(person_id: Optional[int] = None) -> ApiResponse:
    items = content_db.list_article_person_things(person_id)
    return ApiResponse(data={"list": items, "counts": len(items)})


@thing_router.post("/add")
def add_thing(body: ArticlePersonThingCreateBody) -> ApiResponse:
    if not body.thing.strip():
        return api_error("经历不能为空")
    try:
        thing_id = content_db.add_article_person_thing(
            int(body.person_id), body.thing, body.insight, body.time
        )
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已添加人设经历", data={"id": thing_id})


@thing_router.post("/edit")
def edit_thing(body: ArticlePersonThingUpdateBody) -> ApiResponse:
    if not body.thing.strip():
        return api_error("经历不能为空")
    try:
        content_db.update_article_person_thing(int(body.id), body.thing, body.insight, body.time)
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新人设经历", data={"id": int(body.id)})


@thing_router.post("/del")
def del_thing(body: IdBody) -> ApiResponse:
    try:
        content_db.delete_article_person_thing(int(body.id))
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已删除人设经历")


@thing_router.get("/import_list")
def thing_import_list() -> ApiResponse:
    """拉取 tmp/content_article_person_thing 目录下 TXT 的经历记录（每文件一条）。"""
    THING_IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    for path in sorted(THING_IMPORT_DIR.glob("*.txt"), key=lambda p: p.name.lower()):
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for record in _parse_thing_text(text):
            records.append({
                "file": path.name,
                "time": record["time"].strip(),
                "thing": record["thing"].strip(),
                "insight": record["insight"].strip()
            })
    return ApiResponse(data={"list": records, "dir": THING_IMPORT_DIR})


@thing_router.post("/import_del")
def thing_import_del(body: ArticleThingImportDeleteBody) -> ApiResponse:
    """删除 tmp/content_article_person_thing 目录下指定的 TXT 文件。"""
    deleted: list[str] = []
    for filename in body.files:
        name = (filename or "").strip()
        if not name or "/" in name or "\\" in name or ".." in name:
            continue
        path = THING_IMPORT_DIR / name
        if path.suffix.lower() != ".txt" or not path.is_file():
            continue
        path.unlink()
        deleted.append(name)
    return ApiResponse(message=f"已删除 {len(deleted)} 个文件", data={"deleted": deleted})


@thing_router.post("/import_confirm")
def thing_import_confirm(body: ArticleThingImportBody) -> ApiResponse:
    """真正导入：导入到弹窗当前人设（person_id）。"""
    if not body.person_id:
        return api_error("缺少人设（person_id），请从人物经历弹窗发起导入")
    try:
        person = content_db.get_article_person(int(body.person_id))
    except (KeyError, ValueError):
        return api_error("人设不存在")
    added = 0
    for record in body.records:
        content_db.add_article_person_thing(
            int(body.person_id), record.thing.strip(), record.insight.strip(), record.time.strip()
        )
        added += 1
    if not added:
        return api_error("没有导入任何经历")
    return ApiResponse(message=f"已导入 {added} 条经历到「{person.get('name')}」", data={"added": added})


PERSONA_SKILL_BASE = Path(r"H:\viya_media\skill\【content_article_person】人设\人设")
PERSONA_TEMPLATE = Path(r"H:\viya_media\skill\【content_article_person】人设\知识库\人设模板.md")


def _format_family(raw: object) -> str:
    """把家庭情况 JSON 数组渲染成编号多行文本；旧版纯文本原样返回。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        members = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(members, list):
        return text
    lines: list[str] = []
    for index, member in enumerate(members, start=1):
        if not isinstance(member, dict):
            continue
        relation = str(member.get("relation") or "").strip()
        name = str(member.get("name") or "").strip()
        gender = str(member.get("gender") or "").strip()
        birth = str(member.get("birth_date") or "").strip()
        age = str(member.get("age") or "").strip()
        education = str(member.get("education") or "").strip()
        work_unit = str(member.get("work_unit") or "").strip()
        position = str(member.get("position") or "").strip()
        hobby = str(member.get("hobby") or "").strip()
        health_status = str(member.get("health_status") or "").strip()
        pathology = str(member.get("pathology") or "").strip()
        income_level = str(member.get("income_level") or "").strip()
        social_circle = str(member.get("social_circle") or "").strip()
        speech = str(member.get("speech_traits") or "").strip()
        routine = str(member.get("daily_routine") or "").strip()
        remark = str(member.get("remark") or "").strip()
        head = f"{relation}{name}"
        org = "/".join(part for part in (work_unit, position) if part)
        age_text = f"{age}岁" if age else ""
        hobby_text = f"爱好{hobby}" if hobby else ""
        income_text = f"收入{income_level}" if income_level else ""
        circle_text = f"常打交道：{social_circle}" if social_circle else ""
        speech_text = f"语言习惯：{speech}" if speech else ""
        routine_text = f"典型一天：{routine}" if routine else ""
        health_text = f"{health_status}（{pathology}）" if health_status and pathology else health_status
        detail = "，".join(part for part in (gender, birth, age_text, education, org, health_text, hobby_text, income_text, circle_text, speech_text, routine_text, remark) if part)
        if head and detail:
            lines.append(f"{index}.{head}（{detail}）")
        else:
            lines.append(f"{index}.{head or detail}")
    return "\n".join(lines)


def _format_work_experience(raw: object) -> str:
    """把工作经历 JSON 数组渲染成编号多行文本；非 JSON 旧内容原样返回。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        items = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(items, list):
        return text
    lines: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        company = str(item.get("company") or "").strip()
        position = str(item.get("position") or "").strip()
        start_date = str(item.get("start_date") or "").strip()
        end_date = str(item.get("end_date") or "").strip() or "至今"
        tenure = str(item.get("tenure") or "").strip()
        description = str(item.get("description") or "").strip()
        leave_reason = str(item.get("leave_reason") or "").strip()
        head = "/".join(part for part in (company, position) if part)
        period_parts = [f"{start_date}—{end_date}"] if start_date else []
        if tenure:
            period_parts.append(f"任职{tenure}年" if tenure.isdigit() else tenure)
        tail: list[str] = []
        if description:
            tail.append(f"工作描述：{description}")
        if leave_reason:
            tail.append(f"离职原因：{leave_reason}")
        line = f"{index}.{head}"
        if period_parts:
            line += f"（{'，'.join(period_parts)}）"
        if tail:
            line += "：" + "；".join(tail)
        lines.append(line)
    return "\n".join(lines)


def _format_education_experience(raw: object) -> str:
    """把教育经历 JSON 数组渲染成编号多行文本；非 JSON 旧内容原样返回。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        items = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(items, list):
        return text
    lines: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        school = str(item.get("school") or "").strip()
        major = str(item.get("major") or "").strip()
        degree = str(item.get("degree") or "").strip()
        start_date = str(item.get("start_date") or "").strip()
        end_date = str(item.get("end_date") or "").strip() or "至今"
        remark = str(item.get("remark") or "").strip()
        head_parts = [part for part in (school, major, degree) if part]
        head = "/".join(head_parts)
        period = f"{start_date}—{end_date}" if start_date else ""
        line = f"{index}.{head}"
        if period:
            line += f"（{period}）"
        if remark:
            line += f"：{remark}"
        lines.append(line)
    return "\n".join(lines)


def _format_languages(raw: object) -> str:
    """把语言 JSON 数组渲染成编号多行文本。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        items = json.loads(text)
    except (ValueError, TypeError):
        return text
    if not isinstance(items, list):
        return text
    lines: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        language = str(item.get("language") or "").strip()
        level = str(item.get("level") or "").strip()
        line = f"{index}.{language}"
        if level:
            line += f"（{level}）"
        if language or level:
            lines.append(line)
    return "\n".join(lines)


def _format_things(things: list[dict]) -> str:
    blocks: list[str] = []
    for thing in things:
        block = f"**{thing.get('time', '')}**：{thing.get('thing', '')}"
        insight = str(thing.get("insight") or "").strip()
        if insight:
            block += f"\n\n感悟：{insight}"
        blocks.append(block)
    return "\n\n".join(blocks)


def _format_writing_examples(raw: str) -> str:
    """writing_example 存 JSON 数组（每项一篇 Markdown 文章），渲染为分节文本；旧纯文本原样返回。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        try:
            items = json.loads(text)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            blocks = [str(item or "").strip() for item in items]
            blocks = [b for b in blocks if b]
            if len(blocks) == 1:
                return blocks[0]
            return "\n\n".join(f"#### 例子 {i}\n\n{b}" for i, b in enumerate(blocks, 1))
    return text


def _build_persona_markdown(person: dict, things: list[dict]) -> str:
    """按 skill/【content_article_person】人设/知识库/人设模板.md 替换变量生成。"""
    template = PERSONA_TEMPLATE.read_text(encoding="utf-8")
    height = str(person.get("height") or "").strip()
    weight = str(person.get("weight") or "").strip()
    measure = "，".join(
        part
        for part in (
            f"身高{height}cm" if height else "",
            f"体重{weight}kg" if weight else "",
        )
        if part
    )
    age = str(person.get("age") or "").strip()
    health_status = str(person.get("health_status") or "").strip()
    pathology = str(person.get("pathology") or "").strip()
    health_text = f"{health_status}（病理：{pathology}）" if health_status and pathology else health_status
    values = {
        "name": str(person.get("name") or ""),
        "nickname": str(person.get("nickname") or ""),
        "gender": str(person.get("gender") or ""),
        "birth_date": str(person.get("birth_date") or ""),
        "age": f"{age}岁" if age else "",
        "marital_status": str(person.get("marital_status") or ""),
        "measure": measure,
        "residence": str(person.get("residence") or ""),
        "native_place": str(person.get("native_place") or ""),
        "occupation": str(person.get("occupation") or ""),
        "hobby": str(person.get("hobby") or ""),
        "personality": str(person.get("personality") or ""),
        "values": str(person.get("values") or ""),
        "expertise": str(person.get("expertise") or ""),
        "life_stage": str(person.get("life_stage") or ""),
        "taboo": str(person.get("taboo") or ""),
        "income_level": str(person.get("income_level") or ""),
        "social_circle": str(person.get("social_circle") or ""),
        "speech_traits": str(person.get("speech_traits") or ""),
        "daily_routine": str(person.get("daily_routine") or ""),
        "health_status": health_text,
        "writing_style": str(person.get("writing_style") or ""),
        "writing_example": _format_writing_examples(person.get("writing_example", "")),
        "family": _format_family(person.get("family", "")),
        "education_experience": _format_education_experience(person.get("education_experience", "")),
        "work_experience": _format_work_experience(person.get("work_experience", "")),
        "languages": _format_languages(person.get("languages", "")),
        "things": _format_things(things),
    }
    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        return values.get(key, match.group(0))

    return re.sub(r"\{\{\s*(\w+)\s*\}\}", replace, template).rstrip() + "\n"


@person_router.post("/generate_persona")
def generate_persona(body: ArticlePersonaGenerateBody) -> ApiResponse:
    """生成人设 md：写入 skill/【content_article_person】人设/人设/{type_id:02d}.{type_name}/{person_id:02d}.{name}.md

    类目 id 与人设 id 均补齐两位、前置 0（如 1 → 01）。
    """
    generated: list[str] = []
    skipped: list[str] = []
    for person_id in body.person_ids:
        try:
            person = content_db.get_article_person(int(person_id))
        except (KeyError, ValueError):
            skipped.append(f"#{person_id}（不存在）")
            continue
        type_id = person.get("type_id")
        type_name = str(person.get("type_name") or "").strip()
        if not type_id or not type_name:
            skipped.append(str(person.get("name") or f"#{person_id}") + "（未设置类目）")
            continue
        things = content_db.list_article_person_things(int(person_id))
        target_dir = PERSONA_SKILL_BASE / f"{int(type_id):02d}.{type_name}"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{int(person['id']):02d}.{person.get('name', '')}.md"
        target.write_text(_build_persona_markdown(person, things), encoding="utf-8")
        generated.append(str(target))
    if not generated:
        return api_error("没有生成任何人设文件：" + ("；".join(skipped) if skipped else "未选择人设"))
    message = f"已生成 {len(generated)} 个人设文件"
    if skipped:
        message += f"，跳过：{'、'.join(skipped)}"
    return ApiResponse(message=message, data={"generated": generated, "skipped": skipped})


# ---------------- 关键词 ----------------


@keyword_router.get("/get_list")
def list_keywords(
    type_id: Optional[Union[int, str]] = None, search: str = "", risk_level: str = ""
) -> ApiResponse:
    normalized_type_id = (
        int(type_id) if type_id not in (None, "") else None
    )
    items = content_db.list_article_keywords(
        normalized_type_id, search=search, risk_level=risk_level
    )
    return ApiResponse(data={"list": items, "counts": len(items)})


@keyword_router.post("/add")
def add_keyword(body: ArticleKeywordCreateBody) -> ApiResponse:
    try:
        keyword_id = content_db.add_article_keyword(body.model_dump())
    except ValueError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已添加关键词", data={"id": keyword_id})


@keyword_router.post("/edit")
def edit_keyword(body: ArticleKeywordUpdateBody) -> ApiResponse:
    try:
        content_db.update_article_keyword(int(body.id), body.model_dump(exclude_unset=True) or body.model_dump())
    except (KeyError, ValueError) as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新关键词", data={"id": int(body.id)})


@keyword_router.post("/del")
def del_keyword(body: IdBody) -> ApiResponse:
    try:
        content_db.delete_article_keyword(int(body.id))
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已删除关键词")


@keyword_router.post("/del_batch")
def del_keywords(body: ArticlePersonaGenerateBody) -> ApiResponse:
    ids = [int(pid) for pid in body.person_ids]
    with_count = 0
    for keyword_id in ids:
        try:
            content_db.delete_article_keyword(keyword_id)
            with_count += 1
        except KeyError:
            continue
    return ApiResponse(message=f"已删除 {with_count} 条关键词")


@keyword_router.post("/import")
def import_keywords(body: ArticleKeywordImportBody) -> ApiResponse:
    if not body.records:
        return api_error("没有可导入的关键词记录")
    counts = content_db.import_article_keywords(body.type_id, body.records, source=body.source)
    return ApiResponse(
        message=f"导入完成：新增 {counts['inserted']} 条，重复跳过 {counts['duplicated']} 条",
        data=counts,
    )


CIMI_API_BASE = "https://api.cimidata.com"
CIMI_TOKEN_URL = CIMI_API_BASE + "/api/v2/token"
CIMI_HOT_URL = CIMI_API_BASE + "/api/v2/hot/articles"
CIMI_TOKEN_TTL_SECONDS = 7 * 24 * 60 * 60


def _cimi_access_token() -> str:
    import os
    import time

    import requests

    from api.services.app_setting import get_cimi_account, get_cimi_token, set_cimi_token

    cached = get_cimi_token()
    if cached["access_token"] and cached["expires_at"] > int(time.time()) + 3600:
        return cached["access_token"]
    account = get_cimi_account()
    app_id = account["app_id"] or os.getenv("CIMI_APP_ID", "").strip()
    app_secret = account["app_secret"] or os.getenv("CIMI_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise ValueError("未配置次幂密钥，请到设置页填写 AppID 和 Secret")
    response = requests.post(
        CIMI_TOKEN_URL,
        json={"app_id": app_id, "app_secret": app_secret},
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    data = response.json()
    if response.status_code >= 400 or int(data.get("code") or 0) not in (0, 200):
        raise ValueError(str(data.get("msg") or data.get("message") or "获取次幂 token 失败"))
    token = str(((data.get("data") or {}).get("access_token")) or "").strip()
    if not token:
        raise ValueError("次幂未返回 access_token")
    set_cimi_token(token, int(time.time()) + CIMI_TOKEN_TTL_SECONDS)
    return token


@hot_router.get("/get_categories")
def list_hot_categories() -> ApiResponse:
    return ApiResponse(
        data={"list": [{"value": code, "label": name} for code, name in content_db.HOT_CATEGORIES]}
    )


@hot_router.get("/get_list")
def list_hots(category: str = "") -> ApiResponse:
    items = content_db.list_article_hots(category=category)
    return ApiResponse(data={"list": items, "counts": len(items)})


@hot_router.post("/fetch")
def fetch_hots(body: ArticleHotFetchBody) -> ApiResponse:
    import requests

    try:
        token = _cimi_access_token()
    except ValueError as exc:
        return api_error(str(exc))
    category = str(body.category or "").strip()
    if category and category not in content_db._HOT_CATEGORY_NAMES:
        return api_error("分类不存在")
    payload: dict[str, object] = {}
    if category:
        payload["category"] = category
    if int(body.read_num or 0) > 0:
        payload["read_num"] = int(body.read_num)
    published_at = str(body.published_at or "").strip()
    if published_at:
        payload["published_at"] = published_at if "T" in published_at else published_at + "T00:00:00"
    try:
        response = requests.post(
            CIMI_HOT_URL,
            params={"access_token": token},
            json=payload,
            timeout=60,
        )
        data = response.json()
    except Exception as exc:  # noqa: BLE001
        return api_error(f"请求次幂失败：{exc}")
    if response.status_code >= 400 or int(data.get("code") or 0) not in (0, 200):
        return api_error(str(data.get("msg") or data.get("message") or "次幂接口返回失败"))
    items = ((data.get("data") or {}).get("items")) or []
    if not isinstance(items, list):
        return api_error("次幂返回数据格式不正确")
    counts = content_db.upsert_article_hots(category, items)
    balance = data.get("balance")
    message = f"获取完成：新增 {counts['inserted']} 条，更新 {counts['updated']} 条"
    if balance is not None:
        message += f"，剩余额度 {balance}"
    return ApiResponse(message=message, data={**counts, "balance": balance})


@refer_router.get("/get_list")
def list_refers(search: str = "") -> ApiResponse:
    items = content_db.list_article_refers(search=search)
    return ApiResponse(data={"list": items, "counts": len(items)})


@refer_router.post("/add")
def add_refers(body: ArticleReferAddBody) -> ApiResponse:
    links = [str(link or "").strip() for link in body.links if str(link or "").strip()]
    if not links:
        return api_error("请输入至少一条链接")
    counts = content_db.add_article_refers(links)
    return ApiResponse(
        message=f"添加完成：新增 {counts['inserted']} 条，重复跳过 {counts['duplicated']} 条",
        data=counts,
    )


@refer_router.post("/edit")
def edit_refer(body: ArticleReferUpdateBody) -> ApiResponse:
    try:
        content_db.update_article_refer(int(body.id), body.model_dump(exclude={"id"}))
    except (KeyError, ValueError) as exc:
        return api_error(str(exc))
    return ApiResponse(message="已更新仿文", data={"id": int(body.id)})


@refer_router.post("/del")
def del_refer(body: IdBody) -> ApiResponse:
    try:
        content_db.delete_article_refer(int(body.id))
    except KeyError as exc:
        return api_error(str(exc))
    return ApiResponse(message="已删除仿文")


@refer_router.post("/del_batch")
def del_refers(body: MaterialIdsBody) -> ApiResponse:
    ids = [int(pid) for pid in body.ids]
    deleted = 0
    for refer_id in ids:
        try:
            content_db.delete_article_refer(refer_id)
            deleted += 1
        except KeyError:
            continue
    return ApiResponse(message=f"已删除 {deleted} 条仿文")


_WECHAT_TITLE_RE = re.compile(
    r'<h1[^>]*(?:id=["\']activity-name["\']|class=["\'][^"\']*rich_media_title)[^>]*>(.*?)</h1>',
    re.S | re.I,
)
_WECHAT_CONTENT_RE = re.compile(
    r'<div[^>]*id=["\']js_content["\'][^>]*>(.*?)<script',
    re.S | re.I,
)
_GENERIC_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
_BLOCK_TAG_RE = re.compile(r"</(?:p|section|div|h[1-6]|li|tr|blockquote)>|<br\s*/?>", re.I)
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    text = _BLOCK_TAG_RE.sub("\n", raw)
    text = _ANY_TAG_RE.sub("", text)
    text = html_module.unescape(text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _extract_wechat_article(html_text: str) -> tuple[str, str]:
    title_match = _WECHAT_TITLE_RE.search(html_text)
    title = _strip_html(title_match.group(1)) if title_match else ""
    if not title:
        generic = _GENERIC_TITLE_RE.search(html_text)
        title = html_module.unescape(generic.group(1)).strip() if generic else ""
    content_match = _WECHAT_CONTENT_RE.search(html_text)
    content = _strip_html(content_match.group(1)) if content_match else ""
    return title, content


def _fetch_url_text(url: str) -> str:
    """先 requests 直抓；公众号反爬/解析不到内容时回退 Playwright 真浏览器渲染。"""
    from api.web_auto import browser as web_browser

    try:
        import requests as requests_module

        response = requests_module.get(
            url,
            timeout=15,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            },
        )
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"
        html_text = response.text
        _, content_text = _extract_wechat_article(html_text)
        if content_text:
            return html_text
    except Exception:
        html_text = ""

    def _render() -> str:
        sync_playwright = web_browser.import_playwright()
        playwright = sync_playwright().start()
        browser = None
        try:
            browser = playwright.chromium.launch(
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(viewport=None)
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=web_browser.PAGE_TIMEOUT_MS)
            try:
                page.wait_for_selector("#js_content, .rich_media_title", timeout=15_000)
            except Exception:
                pass
            page.wait_for_load_state("load", timeout=web_browser.PAGE_TIMEOUT_MS)
            return page.content()
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            try:
                playwright.stop()
            except Exception:
                pass

    return web_browser.run_on_browser_thread(_render) or html_text


@refer_router.post("/export")
def export_refers(body: MaterialIdsBody) -> ApiResponse:
    export_dir = tmp_dir_for("content_article_refer")
    export_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    errors: list[str] = []
    for refer_id in [int(pid) for pid in body.ids]:
        refer = content_db.get_article_refer(refer_id)
        if refer is None:
            errors.append(f"ID {refer_id}：记录不存在")
            continue
        payload = {
            "title": refer.get("title") or "",
            "content": refer.get("content") or "",
        }
        (export_dir / f"{refer_id}.txt").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        exported += 1
    message = f"已导出 {exported} 条到 tmp/content_article_refer"
    if errors:
        message += "；" + "；".join(errors)
    return ApiResponse(message=message, data={"exported": exported, "errors": errors})


_OUTLINE_PROMPT = """请根据下面的文章，总结一条可供仿写借鉴的提纲。

要求：
- 100到200字，写成一段话，不要编号、不要分点、不要标题。
- 写清结构骨架和写法：开头用什么切入；正文分几部分、每部分讲什么、用了什么手法；结尾怎么收。
- 有特色、可复用的表达技巧简单点出；涉及具体数量时保留关键数字。
- 客观描述写法，不评价好坏，不照抄原文长句。
- 只输出提纲正文，不要加引号、前缀或解释。
"""

_REFER_OUTLINE_SKILL_RELPATH = "【content_article_refer】仿文_提取提纲/skill.md"
_REFER_WRITE_SKILL_RELPATH = "【content_article_refer】仿文/skill.md"


def _load_writing_skill_prompt() -> str:
    """读取仿文写作 skill.md 作为提示词；读取失败返回空串（由调用方报错）。"""
    try:
        return read_skill_prompt(_REFER_WRITE_SKILL_RELPATH).strip()
    except (OSError, ValueError):
        return ""


def _load_persona_markdown(person: dict) -> str:
    person_id = int(person.get("id") or 0)
    type_id = int(person.get("type_id") or 0)
    type_name = str(person.get("type_name") or "").strip()
    name = str(person.get("name") or "").strip()
    path = PERSONA_SKILL_BASE / f"{type_id:02d}.{type_name}" / f"{person_id:02d}.{name}.md"
    if not path.is_file():
        raise ValueError(f"人设文件不存在：{path}")
    return path.read_text(encoding="utf-8")


def _compose_article_prompt(skill_prompt: str, persona_md: str, refer: dict) -> str:
    outline = str(refer.get("outline") or "").strip() or "（无提纲，请先按提纲要求自行提炼结构再写作）"
    return (
        f"{skill_prompt}\n\n"
        "# 人设文件\n\n"
        f"{persona_md}\n\n"
        "# 参考仿文\n\n"
        f"标题：{str(refer.get('title') or '')}\n\n"
        f"提纲：{outline}\n\n"
        "正文：\n"
        f"{str(refer.get('content') or '')}\n\n"
        "# 输出格式\n\n"
        "第一行输出「标题：xxx」（15—25 字，不标题党），空一行后输出纯 Markdown 正文"
        "（文首不要一级标题，图片标记按【图N:图片提示词】格式），除此之外不要输出任何其他内容。"
    )


def _parse_article_output(text: str) -> tuple[str, str]:
    raw = re.sub(r"^```[\w]*\n?|```$", "", (text or "").strip()).strip()
    match = re.match(r"^标题\s*[：:]\s*(.+)\s*\n", raw)
    if not match:
        raise ValueError("模型输出缺少标题行")
    title = match.group(1).strip()
    body = raw[match.end():].strip()
    if not body:
        raise ValueError("模型未返回正文")
    return title, body


@refer_router.post("/write_article")
def write_article_by_refer(body: ReferWriteArticleBody) -> ApiResponse:
    """按人设 + 选定仿文逐篇仿写文章，写入 content_article 表。"""
    from api.app.api.ai import generate_text

    skill_prompt = (body.skill_prompt or "").strip() or _load_writing_skill_prompt()
    if not skill_prompt:
        return api_error(f"仿文写作提示词读取失败：skill/{_REFER_WRITE_SKILL_RELPATH}")
    # 人设提示词以前端传入为准（读自 skill/【content_article_person】人设 下的 md 文件）
    persona_md = (body.person_prompt or "").strip()
    if not persona_md:
        return api_error("人设提示词为空，请先选择人设")

    imported = failed = 0
    titles: list[str] = []
    errors: list[str] = []
    for refer_id in [int(pid) for pid in body.ids]:
        refer = content_db.get_article_refer(refer_id)
        if refer is None:
            failed += 1
            errors.append(f"仿文 {refer_id}：记录不存在")
            continue
        content_text = str(refer.get("content") or "").strip()
        if len(content_text) < 50:
            failed += 1
            errors.append(f"仿文 {refer_id}：正文为空或过短，请先抓取内容")
            continue
        try:
            prompt = _compose_article_prompt(skill_prompt, persona_md, refer)
            title, article_md = _parse_article_output(generate_text(prompt))
        except Exception as exc:  # noqa: BLE001 - 单条失败不中断批次
            failed += 1
            errors.append(f"仿文 {refer_id}：{exc}")
            continue
        refs = content_db.add_content_article_list([(title, article_md, True)])
        imported += len(refs)
        titles.append(title)
    message = f"已生成 {imported} 篇文章"
    if failed:
        message += f"，失败 {failed} 篇"
    if errors:
        message += "；" + "；".join(errors[:5])
    return ApiResponse(message=message, data={"imported": imported, "titles": titles, "errors": errors})


@refer_router.post("/write_article_stream")
def write_article_by_refer_stream(body: ReferWriteArticleBody):
    """按人设 + 选定仿文逐篇流式仿写文章（NDJSON 行事件），写入 content_article 表。"""
    from fastapi.responses import StreamingResponse

    from api.app.api.ai import generate_text_stream

    skill_prompt = (body.skill_prompt or "").strip() or _load_writing_skill_prompt()
    persona_md = (body.person_prompt or "").strip()

    def event(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False) + "\n"

    def stream():
        if not skill_prompt:
            yield event({"type": "fatal", "message": f"仿文写作提示词读取失败：skill/{_REFER_WRITE_SKILL_RELPATH}"})
            return
        if not persona_md:
            yield event({"type": "fatal", "message": "人设提示词为空，请先选择人设"})
            return
        imported = failed = 0
        for refer_id in [int(pid) for pid in body.ids]:
            refer = content_db.get_article_refer(refer_id)
            if refer is None:
                failed += 1
                yield event({"type": "error", "refer_id": refer_id, "message": "记录不存在"})
                continue
            content_text = str(refer.get("content") or "").strip()
            if len(content_text) < 50:
                failed += 1
                yield event({"type": "error", "refer_id": refer_id, "message": "正文为空或过短，请先抓取内容"})
                continue
            yield event({"type": "start", "refer_id": refer_id, "refer_title": str(refer.get("title") or "")})
            try:
                prompt = _compose_article_prompt(skill_prompt, persona_md, refer)
                raw = ""
                for chunk in generate_text_stream(prompt):
                    raw += chunk
                    yield event({"type": "chunk", "refer_id": refer_id, "text": chunk})
                title, article_md = _parse_article_output(raw)
            except Exception as exc:  # noqa: BLE001 - 单条失败不中断批次
                failed += 1
                yield event({"type": "error", "refer_id": refer_id, "message": str(exc)})
                continue
            refs = content_db.add_content_article_list([(title, article_md, True)])
            imported += 1
            article_id = refs[0]["id"] if refs and isinstance(refs[0], dict) and refs[0].get("id") else None
            yield event({"type": "saved", "refer_id": refer_id, "article_id": article_id, "article_title": title})
        yield event({"type": "done", "imported": imported, "failed": failed})

    return StreamingResponse(stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})


def _load_outline_skill_prompt() -> str:
    """读取提取提纲 skill.md 作为提示词；读取失败时回退内置提示词。"""
    try:
        text = read_skill_prompt(_REFER_OUTLINE_SKILL_RELPATH).strip()
    except (OSError, ValueError):
        return _OUTLINE_PROMPT
    return text or _OUTLINE_PROMPT


def _summarize_outline(title: str, content: str, skill_prompt: str = "") -> str:
    from api.app.api.ai import generate_text

    skill_text = (skill_prompt or "").strip() or _load_outline_skill_prompt()
    prompt = (
        f"{skill_text}\n\n以下是待处理的仿文 JSON，请按上述技能规则输出提纲正文：\n\n"
        f"标题：{title or '（无标题）'}\n\n正文：\n{content}"
    )
    outline = generate_text(prompt).strip()
    outline = re.sub(r"^```[\w]*\n?|```$", "", outline).strip()
    if not outline:
        raise ValueError("模型未返回提纲")
    return outline


@refer_router.post("/import_outline")
def import_refer_outlines(body: ReferOutlineImportBody) -> ApiResponse:
    imported = failed = 0
    errors: list[str] = []
    for refer_id in [int(pid) for pid in body.ids]:
        refer = content_db.get_article_refer(refer_id)
        if refer is None:
            failed += 1
            errors.append(f"ID {refer_id}：记录不存在")
            continue
        content_text = str(refer.get("content") or "").strip()
        if len(content_text) < 50:
            failed += 1
            errors.append(f"ID {refer_id}：正文为空或过短，请先抓取内容")
            continue
        try:
            outline = _summarize_outline(str(refer.get("title") or ""), content_text, body.skill_prompt)
        except Exception as exc:  # noqa: BLE001 - 单条失败不中断批次
            failed += 1
            errors.append(f"ID {refer_id}：{exc}")
            continue
        content_db.update_article_refer(
            refer_id,
            {
                "title": refer.get("title") or "",
                "content": refer.get("content") or "",
                "url": refer.get("url") or "",
                "outline": outline,
            },
        )
        imported += 1
    message = f"已生成并保存 {imported} 条提纲"
    if failed:
        message += f"，失败 {failed} 条"
    if errors:
        message += "；" + "；".join(errors[:5])
    return ApiResponse(message=message, data={"imported": imported, "errors": errors})


@refer_router.post("/fetch_content")
def fetch_refers(body: MaterialIdsBody) -> ApiResponse:
    ok = failed = 0
    errors: list[str] = []
    for refer_id in [int(pid) for pid in body.ids]:
        refer = content_db.get_article_refer(refer_id)
        if refer is None:
            failed += 1
            errors.append(f"ID {refer_id}：记录不存在")
            continue
        url = str(refer.get("url") or "").strip()
        if not url:
            failed += 1
            errors.append(f"ID {refer_id}：链接为空")
            continue
        try:
            html_text = _fetch_url_text(url)
            title, content_text = _extract_wechat_article(html_text)
            if not title and not content_text:
                failed += 1
                errors.append(f"ID {refer_id}：未解析到标题和正文")
                continue
            content_db.update_article_refer(
                refer_id,
                {
                    "title": title or refer.get("title") or "",
                    "content": content_text or refer.get("content") or "",
                    "url": url,
                    "outline": refer.get("outline") or "",
                },
            )
            ok += 1
        except Exception as exc:  # noqa: BLE001 - 抓取失败逐条记录，不中断批次
            failed += 1
            errors.append(f"ID {refer_id}：{exc}")
    message = f"抓取完成：成功 {ok} 条，失败 {failed} 条"
    if errors:
        message += "；" + "；".join(errors[:5])
    return ApiResponse(message=message, data={"ok": ok, "failed": failed, "errors": errors})
