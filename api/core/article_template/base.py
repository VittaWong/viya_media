"""文章富文本模板扫描、校验和渲染。"""

from __future__ import annotations

import html
import json
import logging
import random
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ArticleTemplate = dict[str, Any]
TEMPLATE_DIR = Path(__file__).resolve().parent / "template"
logger = logging.getLogger(__name__)
_TEMPLATE_ID_RE = re.compile(r"^article_template_[A-Za-z0-9_-]+$")
_IMAGE_PLACEHOLDER_RE = re.compile(
    r"^【图片占位符\s+(?P<number>\d{2})｜画面说明：(?P<description>\S(?:[\s\S]*?\S)?)】$"
)
_ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "h1", "h2", "h3",
    "ul", "ol", "li", "blockquote", "table", "thead", "tbody", "tr", "th", "td",
    "img", "a", "span", "section", "div", "hr", "pre", "code",
}
_VOID_TAGS = {"br", "img", "hr"}
_ALLOWED_STYLES = {
    "color", "background", "background-color", "font-size", "font-weight", "font-style",
    "line-height", "letter-spacing", "text-align", "text-decoration", "text-underline-offset",
    "margin", "margin-top", "margin-right", "margin-bottom", "margin-left", "padding",
    "padding-top", "padding-right", "padding-bottom", "padding-left", "border", "border-left",
    "border-right", "border-top", "border-bottom", "border-radius", "width", "max-width",
    "height", "display", "box-sizing", "overflow", "vertical-align", "border-collapse",
    "list-style-position", "box-shadow",
}


class ArticleTemplateError(ValueError):
    """文章模板不可用。"""


def _safe_url(value: str, *, image: bool = False) -> str:
    value = value.strip()
    if not value:
        return ""
    parsed = urlparse(value)
    allowed = {"http", "https"}
    if image:
        allowed.add("data")
    if parsed.scheme and parsed.scheme.lower() not in allowed:
        return ""
    return value


def _safe_style(value: str) -> str:
    declarations: list[str] = []
    for declaration in value.split(";"):
        if ":" not in declaration:
            continue
        name, raw_value = declaration.split(":", 1)
        name = name.strip().lower()
        raw_value = raw_value.strip()
        lowered = raw_value.lower().replace(" ", "")
        if name not in _ALLOWED_STYLES or "expression(" in lowered or "javascript:" in lowered:
            continue
        declarations.append(f"{name}:{raw_value}")
    return ";".join(declarations)


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.stack: list[str] = []
        self.blocked_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed", "form"}:
            self.blocked_depth += 1
            return
        if self.blocked_depth or tag not in _ALLOWED_TAGS:
            return
        clean: list[str] = []
        for name, value in attrs:
            name = name.lower()
            value = value or ""
            if name == "style":
                safe = _safe_style(value)
                if safe:
                    clean.append(f' style="{html.escape(safe, quote=True)}"')
            elif tag == "img" and name in {"src", "alt", "title"}:
                safe = _safe_url(value, image=True) if name == "src" else value
                if safe:
                    clean.append(f' {name}="{html.escape(safe, quote=True)}"')
            elif tag == "a" and name in {"href", "title"}:
                safe = _safe_url(value) if name == "href" else value
                if safe:
                    clean.append(f' {name}="{html.escape(safe, quote=True)}"')
            elif name == "data-article-template" and tag == "section":
                if _TEMPLATE_ID_RE.fullmatch(value):
                    clean.append(f' {name}="{html.escape(value, quote=True)}"')
            elif name in {"colspan", "rowspan"} and value.isdigit():
                clean.append(f' {name}="{value}"')
        self.parts.append(f"<{tag}{''.join(clean)}>")
        if tag not in _VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "iframe", "object", "embed", "form"}:
            self.blocked_depth = max(0, self.blocked_depth - 1)
            return
        if self.blocked_depth or tag not in _ALLOWED_TAGS or tag in _VOID_TAGS:
            return
        if tag in self.stack:
            while self.stack:
                current = self.stack.pop()
                self.parts.append(f"</{current}>")
                if current == tag:
                    break

    def handle_data(self, data: str) -> None:
        if not self.blocked_depth:
            self.parts.append(html.escape(data))

    def result(self) -> str:
        while self.stack:
            self.parts.append(f"</{self.stack.pop()}>")
        return "".join(self.parts)


def sanitize_html(value: str) -> str:
    sanitizer = _Sanitizer()
    sanitizer.feed(str(value or ""))
    sanitizer.close()
    return sanitizer.result()


def markdown_to_html(markdown: str) -> str:
    """将原始 Markdown 转成安全 HTML，供后续模板渲染。"""
    from markdown import markdown as convert_markdown

    # python-markdown 的 extra/sane_lists 不含删除线语法，~~…~~ 需预处理为 <s>…</s>（s 在白名单内）
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", str(markdown or ""))
    rendered = convert_markdown(
        text,
        extensions=["extra", "sane_lists"],
        output_format="html",
    )
    return sanitize_html(rendered)


def _plain_text_blocks(content: str) -> list[str]:
    normalized = str(content or "").replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
    return [f"<p>{html.escape(part).replace(chr(10), '<br>')}</p>" for part in paragraphs]


def content_blocks(content: str) -> list[str]:
    if not re.search(r"<[A-Za-z][^>]*>", str(content or "")):
        return _plain_text_blocks(content)
    cleaned = sanitize_html(content)
    pattern = re.compile(
        r"<(img|hr)\b[^>]*>|<(p|h1|h2|h3|ul|ol|blockquote|table|pre)\b[^>]*>[\s\S]*?</\2>",
        re.IGNORECASE,
    )
    blocks: list[str] = []
    cursor = 0
    for match in pattern.finditer(cleaned):
        plain = re.sub(r"<[^>]+>", "", cleaned[cursor:match.start()]).strip()
        if plain:
            blocks.extend(_plain_text_blocks(html.unescape(plain)))
        blocks.append(match.group(0))
        cursor = match.end()
    plain = re.sub(r"<[^>]+>", "", cleaned[cursor:]).strip()
    if plain:
        blocks.extend(_plain_text_blocks(html.unescape(plain)))
    return blocks or ([f"<p>{cleaned}</p>"] if cleaned.strip() else [])


def _placeholder_image_url(template: ArticleTemplate) -> str:
    config = template.get("placeholder_image")
    if not isinstance(config, dict):
        return ""
    value = str(config.get("src") or "").strip()
    parsed = urlparse(value)
    if parsed.scheme.lower() not in {"http", "https", "data"}:
        return ""
    if parsed.scheme.lower() == "data" and not value.lower().startswith("data:image/"):
        return ""
    return _safe_url(value, image=True)


def _render_placeholder_image(
    block: str,
    template: ArticleTemplate,
    frame_style: str,
    image_style: str,
) -> str | None:
    paragraph = re.fullmatch(r"\s*<p(?:\s[^>]*)?>([\s\S]*?)</p>\s*", block, re.IGNORECASE)
    if not paragraph:
        return None
    inner = paragraph.group(1).strip()
    if re.search(r"<[^>]+>", inner):
        return None
    marker = _IMAGE_PLACEHOLDER_RE.fullmatch(html.unescape(inner))
    if not marker:
        return None
    source = _placeholder_image_url(template)
    if not source:
        return None
    number = marker.group("number")
    description = marker.group("description").strip()
    escaped_description = html.escape(description, quote=True)
    caption = f"图片占位符 {number}｜画面说明：{description}"
    return (
        f'<section style="{html.escape(frame_style, quote=True)}">'
        f'<img src="{html.escape(source, quote=True)}" '
        f'alt="{escaped_description}" '
        f'style="{html.escape(image_style, quote=True)}">'
        f'</section>'
        f'<p>{html.escape(caption)}</p>'
    )


def _template_html_value(template: ArticleTemplate) -> str:
    value = template.get("html")
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(isinstance(line, str) for line in value):
        return "\n".join(value)
    return ""


def _style_text(value: object, name: str) -> str:
    if not isinstance(value, dict):
        raise ArticleTemplateError(f"style.{name} 必须是样式对象")
    declarations = ";".join(f"{key}:{item}" for key, item in value.items())
    safe = _safe_style(declarations)
    if not safe:
        raise ArticleTemplateError(f"style.{name} 没有有效样式")
    return safe


def _merge_tag_style(block: str, tag: str, style_text: str) -> str:
    pattern = re.compile(rf"^<{tag}(?:\s[^>]*)?>", re.IGNORECASE)
    match = pattern.match(block)
    if not match:
        return block
    opening = match.group(0)
    style_match = re.search(r'\sstyle=("|\')([\s\S]*?)\1', opening, re.IGNORECASE)
    merged = style_text
    if style_match:
        existing = _safe_style(html.unescape(style_match.group(2)))
        merged = ";".join(part for part in (existing, style_text) if part)
        opening = opening[:style_match.start()] + opening[style_match.end():]
    opening = opening[:-1] + f' style="{html.escape(merged, quote=True)}">'
    return opening + block[match.end():]


def _style_all_tags(block: str, tag: str, style_text: str) -> str:
    pattern = re.compile(rf"<{tag}(?:\s[^>]*)?>", re.IGNORECASE)
    return pattern.sub(lambda match: _merge_tag_style(match.group(0), tag, style_text), block)


def validate_template(template: ArticleTemplate) -> None:
    if not isinstance(template, dict):
        raise ArticleTemplateError("模板根节点必须是对象")
    template_id = str(template.get("template_id") or "")
    if not _TEMPLATE_ID_RE.fullmatch(template_id):
        raise ArticleTemplateError("template_id 必须以 article_template_ 开头")
    if not str(template.get("label") or "").strip():
        raise ArticleTemplateError("模板缺少 label")
    style = template.get("style")
    template_html = _template_html_value(template)
    if not isinstance(style, dict) or not template_html.strip():
        raise ArticleTemplateError("模板缺少 style 或 html 配置")
    required_placeholders = {"{{template_id}}", "{{body}}"}
    if not required_placeholders.issubset(set(re.findall(r"\{\{[a-z_]+\}\}", template_html))):
        raise ArticleTemplateError("模板 html 缺少 template_id 或 body 占位符")
    required_styles = {
        "frame", "body", "p", "strong", "em", "h2", "h3", "blockquote",
        "hr", "ul", "ol", "li", "img", "table", "th", "td",
    }
    if not required_styles.issubset(style):
        missing = ", ".join(sorted(required_styles.difference(style)))
        raise ArticleTemplateError(f"模板 style 缺少：{missing}")
    for style_name in required_styles.difference({"frame"}):
        _style_text(style[style_name], style_name)
    if not isinstance(style["frame"], dict):
        raise ArticleTemplateError("style.frame 必须是样式对象")
    color = str(style["frame"].get("accent_color") or "")
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise ArticleTemplateError("style.frame.accent_color 必须是六位十六进制颜色")
    image_pool = template.get("image_pool") or []
    if not isinstance(image_pool, list) or any(not _safe_url(str(item), image=True) for item in image_pool):
        raise ArticleTemplateError("图片池包含无效地址")
    placeholder_style = style.get("image_placeholder")
    if placeholder_style is not None:
        _style_text(placeholder_style, "image_placeholder")
    placeholder_frame_style = style.get("image_placeholder_frame")
    if placeholder_frame_style is not None:
        _style_text(placeholder_frame_style, "image_placeholder_frame")
    placeholder_image = template.get("placeholder_image")
    if placeholder_image is not None:
        if not isinstance(placeholder_image, dict):
            raise ArticleTemplateError("placeholder_image 必须是对象")
        if not _placeholder_image_url(template):
            raise ArticleTemplateError("placeholder_image.src 必须是有效图片地址")


def load_template(template_id: str) -> ArticleTemplate:
    if not _TEMPLATE_ID_RE.fullmatch(str(template_id or "")):
        raise ArticleTemplateError(f"文章模板 ID 无效：{template_id}")
    for template in available_template():
        if str(template.get("template_id")) == template_id:
            return template
    raise ArticleTemplateError(f"文章模板不存在：{template_id}")


def available_template() -> list[ArticleTemplate]:
    templates: list[ArticleTemplate] = []
    for path in sorted(TEMPLATE_DIR.glob("template_*.json")):
        try:
            template = json.loads(path.read_text(encoding="utf-8"))
            validate_template(template)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            logger.warning("跳过无效文章模板 %s：%s", path, exc)
            continue
        templates.append(template)
    return templates


def resolve_template(template_id: str) -> ArticleTemplate:
    if template_id == "random":
        templates = available_template()
        if not templates:
            raise ArticleTemplateError("没有可用的文章模板")
        return random.choice(templates)
    return load_template(template_id)


def default_setting(template: ArticleTemplate | None = None) -> dict[str, Any]:
    return {"template": "random"}


def _render_template_html(template_html: str, values: dict[str, str]) -> str:
    placeholders = set(re.findall(r"\{\{([a-z_]+)\}\}", template_html))
    unknown = placeholders.difference(values)
    if unknown:
        raise ArticleTemplateError(f"模板 html 包含未知占位符：{', '.join(sorted(unknown))}")
    result = template_html
    for name, value in values.items():
        result = result.replace("{{" + name + "}}", value)
    return result


def render_article(template: ArticleTemplate, title: str, content: str, setting: dict[str, Any] | None = None) -> str:
    validate_template(template)
    style = template["style"]
    accent = str(style["frame"]["accent_color"])
    body_font_size = str(style["body"].get("font-size") or "16px").removesuffix("px")
    title_font_size = str(style.get("h2", {}).get("font-size") or "18px").removesuffix("px")
    body_style = _style_text(style["body"], "body")
    text_color = str(style["body"].get("color") or "#595959")
    line_height = str(style["body"].get("line-height") or "2em").removesuffix("em")
    letter_spacing = str(style["body"].get("letter-spacing") or "2px").removesuffix("px")
    element_styles = {
        name: _style_text(style[name], name)
        for name in (
            "p", "strong", "em", "h2", "h3", "blockquote", "hr", "ul",
            "ol", "li", "img", "table", "th", "td",
        )
    }
    placeholder_frame_style = _style_text(
        style.get("image_placeholder_frame", {
            "margin": "24px 0",
            "padding": "0",
            "box-sizing": "border-box",
        }),
        "image_placeholder_frame",
    )
    placeholder_style = _style_text(
        style.get("image_placeholder", style["img"]),
        "image_placeholder",
    )
    blocks = content_blocks(content)
    rendered_blocks: list[str] = []
    for block in blocks:
        placeholder_image = _render_placeholder_image(
            block,
            template,
            placeholder_frame_style,
            placeholder_style,
        )
        if placeholder_image is not None:
            rendered_blocks.append(placeholder_image)
            continue
        lowered = block.lstrip().lower()
        if lowered.startswith("<p"):
            block = _merge_tag_style(
                block,
                "p",
                ";".join((body_style, element_styles["p"])),
            )
        elif lowered.startswith("<h2"):
            block = _merge_tag_style(block, "h2", element_styles["h2"])
        elif lowered.startswith("<h3"):
            block = _merge_tag_style(block, "h3", element_styles["h3"])
        elif lowered.startswith("<h1"):
            block = _merge_tag_style(block, "h1", element_styles["h2"])
        elif lowered.startswith("<hr"):
            block = _merge_tag_style(block, "hr", element_styles["hr"])
        elif lowered.startswith("<ul"):
            block = _merge_tag_style(block, "ul", element_styles["ul"])
            block = _style_all_tags(block, "li", element_styles["li"])
        elif lowered.startswith("<ol"):
            block = _merge_tag_style(block, "ol", element_styles["ol"])
            block = _style_all_tags(block, "li", element_styles["li"])
        elif lowered.startswith("<blockquote"):
            block = _merge_tag_style(block, "blockquote", element_styles["blockquote"])
            block = _style_all_tags(block, "p", "margin:0")
        elif lowered.startswith("<img"):
            block = _merge_tag_style(block, "img", element_styles["img"])
        elif lowered.startswith("<table"):
            block = _merge_tag_style(block, "table", element_styles["table"])
            block = _style_all_tags(block, "th", element_styles["th"])
            block = _style_all_tags(block, "td", element_styles["td"])
        block = _style_all_tags(block, "strong", element_styles["strong"])
        block = _style_all_tags(block, "b", element_styles["strong"])
        block = _style_all_tags(block, "em", element_styles["em"])
        block = _style_all_tags(block, "i", element_styles["em"])
        if not lowered.startswith("<img"):
            block = _style_all_tags(block, "img", element_styles["img"])
        rendered_blocks.append(block)

    body_html = "".join(rendered_blocks)
    result = _render_template_html(
        _template_html_value(template),
        {
            "template_id": html.escape(str(template["template_id"]), quote=True),
            "title": html.escape(title.strip()),
            "body": body_html,
            "font_size": body_font_size,
            "title_font_size": title_font_size,
            "accent_color": accent,
            "text_color": text_color,
            "line_height": str(line_height),
            "letter_spacing": str(letter_spacing),
            "body_style": body_style,
        },
    )
    return sanitize_html(result)


def template_options() -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = [
        {"value": "random", "label": "随机模板", "html": ""}
    ]
    for template in available_template():
        preview = render_article(
            template,
            "示例文章标题",
            "这是文章模板的示例正文。\n\n<h2>示例小标题</h2>\n\n模板会保留安全的富文本结构。",
            {},
        )
        label = re.sub(r"^\d+\s+", "", str(template["label"] or "").strip()) or str(template["label"])
        options.append({
            "value": template["template_id"],
            "label": label,
            "html": preview,
        })
    return options
