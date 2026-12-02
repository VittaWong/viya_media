"""本地 ComfyUI 文生图调用封装。"""

from __future__ import annotations

import copy
import json
import random
import re
import shutil
from pathlib import Path
from typing import Any

import requests

from api.config import API_DIR

COMFYUI_BASE_URL = "http://127.0.0.1:8188"
COMFYUI_PROMPT_URL = f"{COMFYUI_BASE_URL}/prompt"
DEFAULT_COMFYUI_DIR = Path(r"F:\comfyUI\ComfyUI")
WORKFLOW_PATH = API_DIR / "workflows" / "文生图(通用-SD3).json"
PROMPT_NODE_ID = "67"
LATENT_NODE_ID = "68"
SAMPLER_NODE_ID = "70"
SAVE_NODE_ID = "72"
REFER_WORKFLOW_PATH = API_DIR / "workflows" / "图生图(IPAdapter-Flux).json"
# AI 视频（文案段落）生成图片工作流，工作流做好后将 JSON 放入 api/workflows 目录
AI_IMAGE_WORKFLOW_PATH = API_DIR / "workflows" / "AI图片.json"
# AI 视频（文案段落）图生视频工作流
AI_VIDEO_WORKFLOW_PATH = API_DIR / "workflows" / "图生视频(wan2.2).json"
# 图生视频工作流节点：97=加载图像（入参图片）、129:93=正向提示词（视频提示词）、190=视频保存路径
AI_VIDEO_IMAGE_NODE_ID = "97"
AI_VIDEO_PROMPT_NODE_ID = "129:93"
AI_VIDEO_SAVE_NODE_ID = "190"
REFER_PROMPT_NODE_ID = "87"
REFER_IMAGE_NODE_ID = "80"
REFER_LATENT_NODE_ID = "77"
REFER_SAMPLER_NODE_ID = "25"
REFER_SAVE_NODE_ID = "89"
FILENAME_PREFIX = "orgin_"
FILENAME_NUMBER_WIDTH = 5
_ORIGIN_NUMBER = re.compile(rf"^{FILENAME_PREFIX}(\d+)")


def run(data: dict[str, Any]) -> dict[str, Any] | None:
    """将完整 ComfyUI 请求数据提交到本地 `/prompt` 接口。"""
    try:
        response = requests.post(
            COMFYUI_PROMPT_URL,
            json=data,
            headers={"Content-Type": "application/json"},
            timeout=30,
        )
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as exc:
        print(f"请求发生错误: {exc}")
        if exc.response is not None:
            print(f"响应内容: {exc.response.text}")
        return None


def load_workflow(path: Path = WORKFLOW_PATH) -> dict[str, Any]:
    """读取项目内保存的 ComfyUI API 工作流。"""
    return json.loads(path.read_text(encoding="utf-8"))


def comfyui_input_dir(comfyui_path: str | Path | None = None) -> Path:
    """ComfyUI 安装目录下的 input，LoadImage 只从这里读参考图。"""
    root = Path(str(comfyui_path or "").strip() or DEFAULT_COMFYUI_DIR)
    if root.name.lower() == "input":
        return root
    return root / "input"


def upload_image(image_path: str | Path, comfyui_path: str | Path | None = None) -> str:
    """把参考图复制到 ComfyUI input 目录，返回 LoadImage 可用的文件名。"""
    path = Path(image_path)
    if not path.is_file():
        raise ValueError(f"参考图不存在：{path}")
    input_dir = comfyui_input_dir(comfyui_path)
    try:
        input_dir.mkdir(parents=True, exist_ok=True)
        target = input_dir / path.name
        shutil.copy2(path, target)
    except OSError as exc:
        raise ValueError(f"参考图复制到 ComfyUI 失败：{exc}") from exc
    print(f"[ComfyUI] 参考图已复制：{path} -> {target}", flush=True)
    return target.name


def next_filename_prefix(output_path: str | Path, *, count: int = 1) -> list[str]:
    """按输出目录已有文件，续出 orgin_ 加 5 位编号的保存前缀。"""
    amount = max(1, count)
    directory = Path(output_path)
    highest = 0
    if directory.is_dir():
        for path in directory.iterdir():
            matched = _ORIGIN_NUMBER.match(path.name)
            if matched:
                highest = max(highest, int(matched.group(1)))
    return [
        f"{FILENAME_PREFIX}{number:0{FILENAME_NUMBER_WIDTH}d}"
        for number in range(highest + 1, highest + 1 + amount)
    ]


def build_prompt_data(
    image_prompt: str,
    cid: str | int,
    output_path: str | Path,
    filename_prefix: str,
    width: int,
    height: int,
    *,
    batch_size: int = 1,
    seed: int | None = None,
    filename_delimiter: str | None = None,
    filename_number_padding: int | None = None,
) -> dict[str, Any]:
    """将生图变量注入工作流，返回可直接提交给 ComfyUI 的数据。"""
    normalized_cid = str(cid).strip()
    if not normalized_cid:
        raise ValueError("cid 不能为空")
    if width <= 0 or height <= 0 or batch_size <= 0:
        raise ValueError("width、height 和 batch_size 必须大于 0")
    normalized_output_path = str(output_path).strip()
    normalized_filename_prefix = str(filename_prefix or "").strip()
    if not normalized_output_path:
        raise ValueError("output_path 不能为空")

    workflow = copy.deepcopy(load_workflow())
    workflow[PROMPT_NODE_ID]["inputs"]["text"] = image_prompt
    workflow[LATENT_NODE_ID]["inputs"].update(
        {"width": width, "height": height, "batch_size": batch_size}
    )
    workflow[SAMPLER_NODE_ID]["inputs"]["seed"] = (
        seed if seed is not None else random.randint(1_000_000_000_000, 90_000_000_000_000)
    )
    workflow[SAVE_NODE_ID]["inputs"].update(
        {
            "output_path": Path(normalized_output_path).as_posix(),
            "filename_prefix": normalized_filename_prefix,
        }
    )
    if filename_delimiter is not None:
        workflow[SAVE_NODE_ID]["inputs"]["filename_delimiter"] = filename_delimiter
    if filename_number_padding is not None:
        workflow[SAVE_NODE_ID]["inputs"]["filename_number_padding"] = filename_number_padding
    return {"prompt": workflow}


def build_refer_prompt_data(
    image_prompt: str,
    reference_image: str,
    cid: str | int,
    output_path: str | Path,
    filename_prefix: str,
    width: int,
    height: int,
    *,
    batch_size: int = 1,
    seed: int | None = None,
) -> dict[str, Any]:
    """把提示词和参考图注入 IPAdapter-Flux 图生图工作流。"""
    normalized_cid = str(cid).strip()
    if not normalized_cid:
        raise ValueError("cid 不能为空")
    if width <= 0 or height <= 0 or batch_size <= 0:
        raise ValueError("width、height 和 batch_size 必须大于 0")
    normalized_output_path = str(output_path).strip()
    normalized_filename_prefix = filename_prefix.strip()
    normalized_reference = reference_image.strip()
    if not normalized_output_path or not normalized_filename_prefix:
        raise ValueError("output_path 和 filename_prefix 不能为空")
    if not normalized_reference:
        raise ValueError("参考图不能为空")

    workflow = copy.deepcopy(load_workflow(REFER_WORKFLOW_PATH))
    workflow[REFER_PROMPT_NODE_ID]["inputs"]["text"] = image_prompt
    workflow[REFER_IMAGE_NODE_ID]["inputs"]["image"] = normalized_reference
    workflow[REFER_LATENT_NODE_ID]["inputs"].update(
        {"width": width, "height": height, "batch_size": batch_size}
    )
    workflow[REFER_SAMPLER_NODE_ID]["inputs"]["noise_seed"] = (
        seed if seed is not None else random.randint(1_000_000_000_000, 90_000_000_000_000)
    )
    workflow[REFER_SAVE_NODE_ID]["inputs"].update(
        {
            "output_path": Path(normalized_output_path).as_posix(),
            "filename_prefix": normalized_filename_prefix,
        }
    )
    return {"prompt": workflow}


def build_ai_video_prompt_data(
    image_name: str,
    video_prompt: str,
    output_path: str | Path,
) -> dict[str, Any]:
    """把入参图片、视频提示词和输出路径注入 wan2.2 图生视频工作流。"""
    normalized_image = str(image_name).strip()
    normalized_prompt = str(video_prompt).strip()
    normalized_output_path = str(output_path).strip()
    if not normalized_image:
        raise ValueError("入参图片不能为空")
    if not normalized_output_path:
        raise ValueError("output_path 不能为空")

    workflow = copy.deepcopy(load_workflow(AI_VIDEO_WORKFLOW_PATH))
    workflow[AI_VIDEO_IMAGE_NODE_ID]["inputs"]["image"] = normalized_image
    if normalized_prompt:
        workflow[AI_VIDEO_PROMPT_NODE_ID]["inputs"]["text"] = normalized_prompt
    workflow[AI_VIDEO_SAVE_NODE_ID]["inputs"]["save_path"] = Path(
        normalized_output_path
    ).as_posix()
    return {"prompt": workflow}


def generate_ai_video(
    image_path: str | Path,
    video_prompt: str,
    comfyui_path: str | Path | None,
    output_path: str | Path,
) -> dict[str, Any] | None:
    """上传入参图片，用 wan2.2 图生视频工作流向本地 ComfyUI 提交任务。"""
    uploaded_name = upload_image(image_path, comfyui_path)
    data = build_ai_video_prompt_data(uploaded_name, video_prompt, output_path)
    print("[ComfyUI] 图生视频最终提交工作流：", flush=True)
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)
    return run(data)


def generate_image(
    image_prompt: str,
    cid: str | int,
    output_path: str | Path,
    filename_prefix: str,
    width: int,
    height: int,
    *,
    batch_size: int = 1,
    seed: int | None = None,
    filename_delimiter: str | None = None,
    filename_number_padding: int | None = None,
    print_workflow: bool = False,
) -> dict[str, Any] | None:
    """根据变量参数构造工作流并向本地 ComfyUI 提交任务。"""
    normalized_prompt = image_prompt.strip()
    if not normalized_prompt:
        raise ValueError("图片提示词不能为空")
    data = build_prompt_data(
        normalized_prompt,
        cid,
        output_path,
        filename_prefix,
        width,
        height,
        batch_size=batch_size,
        seed=seed,
        filename_delimiter=filename_delimiter,
        filename_number_padding=filename_number_padding,
    )
    if print_workflow:
        print("[ComfyUI] 最终提交工作流：", flush=True)
        print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)
    return run(data)


def generate_refer_image(
    image_prompt: str,
    reference_image: str | Path,
    comfyui_path: str | Path,
    cid: str | int,
    output_path: str | Path,
    filename_prefix: str,
    width: int,
    height: int,
    *,
    batch_size: int = 1,
    seed: int | None = None,
) -> dict[str, Any] | None:
    """上传参考图，用 IPAdapter-Flux 工作流向本地 ComfyUI 提交任务。"""
    normalized_prompt = image_prompt.strip()
    if not normalized_prompt:
        raise ValueError("图片提示词不能为空")
    uploaded_name = upload_image(reference_image, comfyui_path)
    data = build_refer_prompt_data(
        normalized_prompt,
        uploaded_name,
        cid,
        output_path,
        filename_prefix,
        width,
        height,
        batch_size=batch_size,
        seed=seed,
    )
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)
    return run(data)
