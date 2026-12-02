"""通用 AI 生成 API。"""

from __future__ import annotations

import json
import os

import requests
from fastapi import APIRouter

from api.app.schemas import ApiResponse, AiGenerateBody, api_error
from api.services.app_setting import get_ai_setting, get_zhipu_api_key

router = APIRouter(prefix="/ai", tags=["ai"])

ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
ZHIPU_MODELS = ("glm-4.7-flash",)
OPENAI_CHAT_PATH = "/chat/completions"


def resolve_ai_setting(api_key: str = "") -> dict[str, str]:
    stored = get_ai_setting()
    provider = stored["provider"]
    current = dict(stored[provider])
    current["provider"] = provider
    override = (api_key or "").strip()
    if override:
        current["api_key"] = override
    if provider == "zhipu" and not current["api_key"]:
        current["api_key"] = os.getenv("ZHIPUAI_API_KEY", "").strip() or get_zhipu_api_key()
    return current


def generate_text(prompt: str) -> str:
    """按设置页当前服务商生成文本。"""
    text = (prompt or "").strip()
    if not text:
        raise ValueError("提示词不能为空")
    setting = resolve_ai_setting()
    api_key = setting["api_key"]
    if not api_key:
        raise ValueError("未配置 API Key")
    if setting["provider"] == "openai":
        if not setting["base_url"]:
            raise ValueError("未配置接口地址")
        if not setting["model"]:
            raise ValueError("未配置模型")
        return generate_openai(text, api_key, setting["base_url"], setting["model"])
    model = setting["model"] if setting["model"] in ZHIPU_MODELS else ZHIPU_MODELS[0]
    return generate_zhipu(text, api_key, model)


def generate_text_stream(prompt: str):
    """按设置页当前服务商流式生成文本，逐段 yield。"""
    text = (prompt or "").strip()
    if not text:
        raise ValueError("提示词不能为空")
    setting = resolve_ai_setting()
    api_key = setting["api_key"]
    if not api_key:
        raise ValueError("未配置 API Key")
    if setting["provider"] == "openai":
        if not setting["base_url"]:
            raise ValueError("未配置接口地址")
        if not setting["model"]:
            raise ValueError("未配置模型")
        return generate_openai_stream(text, api_key, setting["base_url"], setting["model"])
    model = setting["model"] if setting["model"] in ZHIPU_MODELS else ZHIPU_MODELS[0]
    return generate_zhipu_stream(text, api_key, model)


def _repair_latin1_mojibake(data: bytes) -> tuple[str, bytes]:
    """把 latin-1 误解码产生的乱码字节流按 UTF-8 修复，返回 (可解码文本, 未消费尾部字节)。"""
    text = data.decode("utf-8", errors="ignore")
    consumed = len(text.encode("utf-8"))
    return text, data[consumed:]


def _chunk_to_bytes(content: str) -> bytes | None:
    """SDK 流式 chunk 可能为 latin-1/cp1252 误解码字符串；转回原始字节，无法转换时返回 None。"""
    for codec in ("latin-1", "cp1252", "cp437"):
        try:
            return content.encode(codec)
        except UnicodeEncodeError:
            continue
    return None


def generate_zhipu_stream(prompt: str, api_key: str, model: str):
    """智谱流式生成，逐段 yield 增量文本（自动修复 latin-1 乱码）。"""
    from zai import ZhipuAiClient

    client = ZhipuAiClient(api_key=api_key, disable_token_cache=False)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": "收到"},
        ],
        thinking={"type": "enabled"},
        stream=True,
        max_tokens=65536,
        temperature=0.7,
    )
    buf = b""
    for chunk in response:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        content = getattr(delta, "content", None) if delta else None
        if not content:
            continue
        raw = _chunk_to_bytes(str(content))
        if raw is None:
            # 内容本身是正常 Unicode，直接输出并冲刷历史缓冲
            if buf:
                text, buf = _repair_latin1_mojibake(buf)
                if text:
                    yield text
            yield str(content)
            continue
        buf += raw
        text, buf = _repair_latin1_mojibake(buf)
        if text:
            yield text
    if buf:
        yield buf.decode("utf-8", errors="ignore")


def generate_openai_stream(prompt: str, api_key: str, base_url: str, model: str):
    """OpenAI 兼容接口流式生成，逐段 yield 增量文本（按 UTF-8 手动解码避免 latin-1 乱码）。"""
    url = base_url.rstrip("/")
    if not url.endswith(OPENAI_CHAT_PATH):
        url += OPENAI_CHAT_PATH
    response = requests.post(
        url,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "stream": True,
        },
        timeout=300,
        stream=True,
    )
    if response.status_code >= 400:
        raise RuntimeError(response.text or ("请求失败：" + str(response.status_code)))

    def handle_sse_line(line: str):
        payload = line[5:].strip() if line.startswith("data:") else ""
        if not payload:
            return
        if payload == "[DONE]":
            return
        try:
            data = json.loads(payload)
        except ValueError:
            return
        choices = data.get("choices") or []
        if not choices:
            return
        content = (choices[0].get("delta") or {}).get("content")
        if content:
            yield str(content)

    buf = b""
    for raw in response.iter_content(chunk_size=None):
        if not raw:
            continue
        buf += raw
        while b"\n" in buf:
            line_bytes, buf = buf.split(b"\n", 1)
            line = line_bytes.decode("utf-8", errors="ignore").rstrip("\r")
            for text in handle_sse_line(line):
                yield text
    if buf:
        line = buf.decode("utf-8", errors="ignore").rstrip("\r")
        for text in handle_sse_line(line):
            yield text


def generate_zhipu(prompt: str, api_key: str, model: str) -> str:
    from zai import ZhipuAiClient

    client = ZhipuAiClient(api_key=api_key, disable_token_cache=False)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": "收到"},
        ],
        thinking={"type": "enabled"},
        stream=True,
        max_tokens=65536,
        temperature=0.7,
    )
    buf = b""
    for chunk in response:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        content = getattr(delta, "content", None) if delta else None
        if not content:
            continue
        raw = _chunk_to_bytes(str(content))
        if raw is None:
            buf = b""
            result_text = str(content)
            return result_text
        buf += raw
    text, tail = _repair_latin1_mojibake(buf)
    text += tail.decode("utf-8", errors="ignore")
    return text


def generate_openai(prompt: str, api_key: str, base_url: str, model: str) -> str:
    url = base_url.rstrip("/")
    if not url.endswith(OPENAI_CHAT_PATH):
        url += OPENAI_CHAT_PATH
    response = requests.post(
        url,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "stream": False,
        },
        timeout=180,
    )
    if response.status_code >= 400:
        raise RuntimeError(response.text or ("请求失败：" + str(response.status_code)))
    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return str(message.get("content") or "")


@router.get("/get_api_key")
def get_api_key_hint() -> ApiResponse:
    setting = resolve_ai_setting()
    key = setting["api_key"]
    return ApiResponse(
        data={
            "configured": bool(key),
            "provider": setting["provider"],
            "hint": (key[:4] + "****" + key[-4:]) if len(key) > 8 else ("****" if key else ""),
            "value": key,
        }
    )


@router.post("/generate")
def generate(body: AiGenerateBody) -> ApiResponse:
    prompt = (body.prompt or "").strip()
    if not prompt:
        return api_error("提示词不能为空")
    setting = resolve_ai_setting(body.api_key)
    api_key = setting["api_key"]
    if not api_key:
        return api_error("未配置 API Key")
    try:
        if setting["provider"] == "openai":
            if not setting["base_url"]:
                return api_error("未配置接口地址")
            if not setting["model"]:
                return api_error("未配置模型")
            result = generate_openai(prompt, api_key, setting["base_url"], setting["model"])
        else:
            model = setting["model"] if setting["model"] in ZHIPU_MODELS else ZHIPU_MODELS[0]
            result = generate_zhipu(prompt, api_key, model)
        if not result.strip():
            return api_error("AI 未返回有效内容")
        return ApiResponse(data={"text": result})
    except Exception as exc:  # noqa: BLE001
        return api_error(str(exc))
