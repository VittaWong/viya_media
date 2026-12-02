"""配音相关 API。"""

from __future__ import annotations

import base64
import tempfile
from pathlib import Path

from fastapi import APIRouter

from api.app.schemas import ApiResponse, VoicePreviewBody, api_error
from api.core.tts import synthesize_speech

router = APIRouter(prefix="/llm_voice", tags=["llm_voice"])


@router.post("/preview")
def preview_voice(body: VoicePreviewBody) -> ApiResponse:
    text = (body.text or "").strip()
    if not text:
        return api_error("试听文本不能为空")
    with tempfile.TemporaryDirectory(prefix="viya_voice_") as tmp:
        out = Path(tmp) / "preview.mp3"
        try:
            synthesize_speech(
                text,
                str(out),
                speaker=body.speaker,
                speech_rate=body.speech_rate,
                pitch=body.pitch,
            )
        except Exception as exc:  # noqa: BLE001
            return api_error(f"配音失败：{exc}")
        if not out.is_file():
            return api_error("配音未生成音频文件")
        audio_b64 = base64.b64encode(out.read_bytes()).decode("ascii")
    return ApiResponse(
        data={
            "mime": "audio/mpeg",
            "base64": audio_b64,
        }
    )
