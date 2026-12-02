"""ACE-Step 本地 REST API 客户端：生成歌曲或纯音乐。"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from api.config import (
    ACESTEP_API_URL,
    ACESTEP_CHECKPOINTS_DIR,
    ACESTEP_DIT_MODEL,
    ACESTEP_LM_MODEL,
    ACESTEP_RUNTIME_DIR,
    ACESTEP_START_COMMAND,
)


ANCIENT_BGM_PROMPT = (
    "Instrumental Chinese ancient-style background music, traditional Chinese music, "
    "guqin, xiao flute, pipa, yangqin and light erhu, elegant, calm and atmospheric, "
    "oriental historical drama style, minimal arrangement, medium tempo, "
    "voice-over friendly, no vocals, no singing, no lyrics, clean intro, clean ending"
)

_ACE_STEP_PROCESS: subprocess.Popen[bytes] | None = None


def _api_is_ready() -> bool:
    """ACE-Step 在 lifespan 里先加载模型，HTTP 端口要等加载完才真正可访问。"""
    base = ACESTEP_API_URL.rstrip("/")
    for path in ("/health", "/docs"):
        try:
            with urllib.request.urlopen(f"{base}{path}", timeout=1.5):
                return True
        except (OSError, urllib.error.URLError):
            continue
    return False


def _portable_api_command(runtime: Path) -> list[str] | None:
    python_exe = runtime / "python_embedded" / "python.exe"
    api_script = runtime / "acestep" / "api_server.py"
    if not python_exe.is_file() or not api_script.is_file():
        return None
    return [
        str(python_exe),
        str(api_script),
        "--host",
        "127.0.0.1",
        "--port",
        "8001",
        "--init_service",
        "true",
        "--config_path",
        ACESTEP_DIT_MODEL,
        "--lm_model_path",
        ACESTEP_LM_MODEL,
    ]


def _resolve_start_command() -> tuple[list[str] | str, bool]:
    """解析 ACE-Step 启动方式；便携版优先走内嵌 Python，以便指定 XL-SFT。"""
    configured = os.environ.get("ACESTEP_START_COMMAND", ACESTEP_START_COMMAND).strip()
    runtime = Path(os.environ.get("ACESTEP_WORKDIR", str(ACESTEP_RUNTIME_DIR)))
    portable = _portable_api_command(runtime)
    if portable:
        return portable, False

    launcher = runtime / "start_api_server.bat"
    if launcher.is_file():
        return str(launcher), True

    parts = shlex.split(configured, posix=False)
    if not parts:
        return [], False
    if shutil.which(parts[0]):
        return parts, False
    return parts, False


def _emit_progress(progress: Callable[[str], None] | None, message: str) -> None:
    print(f"[ACE-Step] {message}", flush=True)
    if progress:
        progress(message)


def start_acestep_service(progress: Callable[[str], None] | None = None) -> bool:
    """启动项目自带的 ACE-Step，并强制使用项目内模型目录。"""
    global _ACE_STEP_PROCESS
    if _api_is_ready():
        _emit_progress(
            progress,
            f"检测到本地 ACE-Step 服务已运行，直接复用 8001。"
            f"若尚未加载 {ACESTEP_DIT_MODEL}，请先关闭该服务窗口再生成。",
        )
        return True

    command_value, is_bat = _resolve_start_command()
    if is_bat:
        command_parts = ["cmd", "/k", str(command_value)]
    else:
        command_parts = command_value
    if not command_parts:
        _emit_progress(progress, "未找到 ACE-Step 启动命令或 Windows 便携版启动器。")
        return False
    if (
        not is_bat
        and not shutil.which(str(command_parts[0]) if command_parts else "")
        and not Path(str(command_parts[0])).is_file()
    ):
        _emit_progress(
            progress,
            "未找到 ACE-Step 运行程序。请下载 Windows 便携版并解压到 models/Ace-Step1.5。",
        )
        return False

    cwd_value = os.environ.get("ACESTEP_WORKDIR", str(ACESTEP_RUNTIME_DIR)).strip()
    cwd = Path(cwd_value) if cwd_value else Path.cwd()
    checkpoint_dir = Path(
        os.environ.get("ACESTEP_CHECKPOINTS_DIR", str(ACESTEP_CHECKPOINTS_DIR))
    )
    if not cwd.is_dir():
        _emit_progress(progress, f"ACE-Step 工作目录不存在：{cwd}")
        return False
    if not checkpoint_dir.is_dir():
        _emit_progress(progress, f"未找到项目内 ACE-Step 模型目录：{checkpoint_dir}")
        return False

    for name in (ACESTEP_DIT_MODEL, ACESTEP_LM_MODEL):
        model_path = checkpoint_dir / name
        if not model_path.is_dir():
            _emit_progress(progress, f"项目模型目录缺少 {name}：{model_path}")
            return False

    env = os.environ.copy()
    env["ACESTEP_CHECKPOINTS_DIR"] = str(checkpoint_dir.resolve())
    env["ACESTEP_CONFIG_PATH"] = ACESTEP_DIT_MODEL
    env["SERVICE_MODE_DIT_MODEL"] = ACESTEP_DIT_MODEL
    env["ACESTEP_LM_MODEL_PATH"] = ACESTEP_LM_MODEL
    env["SERVICE_MODE_LM_MODEL"] = ACESTEP_LM_MODEL
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    _emit_progress(
        progress,
        f"正在启动 ACE-Step {ACESTEP_DIT_MODEL} + {ACESTEP_LM_MODEL}，"
        f"本地模型目录：{checkpoint_dir}",
    )
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    if os.name == "nt":
        creationflags |= getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    _ACE_STEP_PROCESS = subprocess.Popen(
        command_parts,
        cwd=str(cwd),
        env=env,
        stdin=None,
        stdout=None,
        stderr=None,
        creationflags=creationflags,
    )
    # XL-SFT + 1.7B LM 首次加载常要 2～5 分钟，期间 HTTP 尚未对外服务。
    wait_seconds = 600
    started_at = time.monotonic()
    deadline = started_at + wait_seconds
    last_notify = 0.0
    while time.monotonic() < deadline:
        if _ACE_STEP_PROCESS.poll() is not None:
            _emit_progress(
                progress,
                f"ACE-Step 服务进程提前退出，返回码：{_ACE_STEP_PROCESS.returncode}",
            )
            return False
        if _api_is_ready():
            elapsed = int(time.monotonic() - started_at)
            _emit_progress(progress, f"ACE-Step 本地服务已就绪（模型加载约 {elapsed} 秒）。")
            return True
        elapsed = time.monotonic() - started_at
        if elapsed - last_notify >= 15:
            _emit_progress(
                progress,
                f"ACE-Step 正在加载 DiT / LLM 模型，已等待 {int(elapsed)} 秒"
                f"（上限 {wait_seconds} 秒）。请看 ACE-Step 控制台，"
                f"出现 All models initialized successfully 后才会开始生成。",
            )
            last_notify = elapsed
        time.sleep(1)
    _emit_progress(
        progress,
        "等待 ACE-Step 本地服务启动超时。模型仍在加载时请不要关控制台窗口，稍后可再点一次生成。",
    )
    return False


def _acestep_port() -> int:
    return urllib.parse.urlparse(ACESTEP_API_URL).port or 8001


def _pids_listening_on_port(port: int) -> list[int]:
    """查找占用 ACE-Step 端口的进程，避免生成结束后窗口残留。"""
    if os.name != "nt":
        return []
    result = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"],
        capture_output=True,
        text=True,
        check=False,
    )
    pids: list[int] = []
    needle = f":{port}"
    for line in result.stdout.splitlines():
        if "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 5 or needle not in parts[1]:
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid > 0:
            pids.append(pid)
    return list(dict.fromkeys(pids))


def _kill_pid_tree(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    if os.name == "nt":
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


def stop_acestep_service() -> None:
    """关闭本次项目启动的 ACE-Step 服务及其控制台窗口。"""
    global _ACE_STEP_PROCESS
    process = _ACE_STEP_PROCESS
    _ACE_STEP_PROCESS = None
    pids = []
    if process is not None and process.poll() is None:
        pids.append(process.pid)
    pids.extend(_pids_listening_on_port(_acestep_port()))

    unique_pids = []
    for pid in pids:
        if pid not in unique_pids:
            unique_pids.append(pid)
    if not unique_pids:
        return

    print("[ACE-Step] 音频生成完成，正在关闭本地服务窗口…", flush=True)
    closed = False
    for pid in unique_pids:
        closed = _kill_pid_tree(pid) or closed

    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        closed = True

    if closed:
        print("[ACE-Step] 本地服务窗口已关闭。", flush=True)


def _request_json(method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"无法连接 ACE-Step 本地服务：{url}\n"
            "请确认项目内 ACE-Step 模型和本地服务依赖已安装。"
        ) from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"ACE-Step 返回了无效 JSON：{raw[:300]!r}") from exc


def _first_value(value: Any, names: tuple[str, ...]) -> Any:
    if isinstance(value, dict):
        for name in names:
            if name in value and value[name] not in (None, ""):
                return value[name]
        for nested in value.values():
            found = _first_value(nested, names)
            if found not in (None, ""):
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _first_value(nested, names)
            if found not in (None, ""):
                return found
    return None


def _result_status(payload: Any) -> tuple[int | None, str]:
    raw_status = _first_value(payload, ("status", "status_code", "code", "state"))
    if isinstance(raw_status, str):
        normalized = raw_status.strip().lower()
        status_aliases = {
            "success": 1,
            "succeeded": 1,
            "completed": 1,
            "complete": 1,
            "done": 1,
            "failed": 2,
            "failure": 2,
            "error": 2,
            "cancelled": 3,
            "canceled": 3,
        }
        if normalized in status_aliases:
            return status_aliases[normalized], str(
                _first_value(payload, ("message", "msg", "error")) or ""
            )
    try:
        status = int(raw_status) if raw_status is not None else None
    except (TypeError, ValueError):
        status = None
    message = str(_first_value(payload, ("message", "msg", "error")) or "")
    return status, message


def _extract_audio_path(payload: Any) -> str | None:
    """兼容 ACE-Step 不同版本返回的单路径、路径列表和嵌套结果。"""
    names = (
        "audio_path",
        "audio_paths",
        "file_path",
        "file_paths",
        "audio_url",
        "audio_urls",
        "path",
        "paths",
        "url",
        "urls",
        "output",
        "outputs",
        "files",
    )

    def walk(value: Any) -> str | None:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (list, tuple)):
            for item in value:
                found = walk(item)
                if found:
                    return found
        if isinstance(value, dict):
            for key in names:
                if key in value:
                    found = walk(value[key])
                    if found:
                        return found
            for nested in value.values():
                found = walk(nested)
                if found:
                    return found
        return None

    return walk(payload)


def _resolve_local_audio(audio_path: str, *, not_before: float = 0.0) -> Path | None:
    """将 ACE-Step 返回的 UUID 或路径解析为本地缓存音频文件。"""
    raw = str(audio_path or "").strip()
    if not raw:
        return None

    direct = Path(raw).expanduser()
    if direct.is_file():
        return direct

    cache_dir = ACESTEP_RUNTIME_DIR / ".cache" / "acestep" / "tmp" / "api_audio"
    if not cache_dir.is_dir():
        return None

    name = Path(raw).name
    candidates = [cache_dir / name]
    if Path(name).suffix.lower() not in {".mp3", ".wav", ".flac", ".ogg", ".m4a"}:
        candidates.extend(
            cache_dir / f"{name}{suffix}"
            for suffix in (".mp3", ".wav", ".flac", ".ogg", ".m4a")
        )
    for candidate in candidates:
        if (
            candidate.is_file()
            and candidate.stat().st_size >= 1024
            and candidate.stat().st_mtime >= not_before
        ):
            return candidate

    # 某些 ACE-Step 版本返回任务 UUID，但实际缓存文件使用另一套 UUID。
    # 这时选本次任务开始后写入的最新音频，避免请求会返回 403 的 /v1/audio。
    try:
        recent = [
            path
            for path in cache_dir.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".mp3", ".wav", ".flac", ".ogg", ".m4a"}
            and path.stat().st_size >= 1024
            and path.stat().st_mtime >= not_before
        ]
    except OSError:
        return None
    return max(recent, key=lambda path: path.stat().st_mtime) if recent else None


def _looks_like_mp3(path: Path) -> bool:
    try:
        header = path.read_bytes()[:12]
    except OSError:
        return False
    if header.startswith(b"ID3"):
        return True
    if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
        return True
    return False


def _write_mp3(source: Path, output: Path) -> None:
    """把 ACE-Step 结果写成真正的 mp3；源已是 mp3 则直接复制。"""
    output.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != output.resolve() and _looks_like_mp3(source):
        shutil.copyfile(source, output)
        if output.is_file() and output.stat().st_size >= 1024:
            return
        raise RuntimeError(f"复制后的 ACE-Step 音频文件无效：{output}")

    from api.core.ffmpeg_util import run_ffmpeg

    tmp = output.with_name(f"{output.stem}.tmp.mp3")
    if tmp.exists():
        tmp.unlink()
    code, log = run_ffmpeg(
        [
            "-i",
            str(source),
            "-vn",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "2",
            str(tmp),
        ]
    )
    if code != 0 or not tmp.is_file() or tmp.stat().st_size < 1024:
        if tmp.exists():
            tmp.unlink()
        raise RuntimeError(f"转码 ACE-Step 音频为 mp3 失败：{source}\n{log[-400:]}")
    if output.exists():
        output.unlink()
    tmp.replace(output)


def _download_audio(audio_path: str, output: Path, *, not_before: float = 0.0) -> None:
    local_audio = _resolve_local_audio(audio_path, not_before=not_before)
    if local_audio is not None:
        try:
            _write_mp3(local_audio, output)
        except OSError as exc:
            raise RuntimeError(
                f"保存 ACE-Step 本地音频失败：{local_audio} -> {output}\n{exc}"
            ) from exc
        if output.is_file() and output.stat().st_size >= 1024:
            return
        raise RuntimeError(f"复制后的 ACE-Step 音频文件无效：{output}")

    if audio_path.startswith(("http://", "https://")):
        url = audio_path
    else:
        raise RuntimeError(
            "ACE-Step 返回的是音频标识，但本地缓存中尚未找到对应文件；"
            "不会请求 /v1/audio，等待任务轮询获取本地缓存文件。"
        )
    tmp = output.with_name(f"{output.stem}.download{Path(audio_path).suffix or '.bin'}")
    request = urllib.request.Request(url, headers={"Accept": "audio/*"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            tmp.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        if tmp.exists():
            tmp.unlink()
        if exc.code == 403:
            raise RuntimeError(
                "ACE-Step 音频下载被服务端拒绝（403）。"
                "已尝试本地缓存，但没有找到对应音频文件。"
            ) from exc
        raise RuntimeError(f"下载 ACE-Step 音频失败：{url}（HTTP {exc.code}）") from exc
    except urllib.error.URLError as exc:
        if tmp.exists():
            tmp.unlink()
        raise RuntimeError(f"下载 ACE-Step 音频失败：{url}") from exc
    try:
        _write_mp3(tmp, output)
    finally:
        if tmp.exists():
            tmp.unlink()
    if not output.is_file() or output.stat().st_size < 1024:
        raise RuntimeError(f"ACE-Step 音频文件无效：{output}")


def generate_ancient_bgm(
    output: str | Path,
    *,
    duration: float = 60.0,
    prompt: str = ANCIENT_BGM_PROMPT,
    lyrics: str = "",
    gender: str = "female",
    inference_steps: int = 70,
    guidance_scale: float = 4.0,
    bpm: int = 80,
    key_scale: str = "G Major",
    time_signature: str = "4",
    seed: int = -1,
    progress: Callable[[str], None] | None = None,
) -> Path:
    """调用本机 ACE-Step 生成歌曲或纯音乐并下载到 output。"""

    def notify(message: str) -> None:
        _emit_progress(progress, message)

    output_path = Path(output)
    if output_path.suffix.lower() != ".mp3":
        output_path = output_path.with_suffix(".mp3")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    task_started_at = time.time() - 1.0
    notify("提交音乐生成任务…")
    lyric_text = lyrics.strip()
    style_text = prompt.strip()
    gender_key = (gender or "female").strip().lower()
    gender_hint = ""
    if lyric_text:
        gender_hint = {
            "female": "female vocal",
            "male": "male vocal",
        }.get(gender_key, "")
    caption_parts = [part for part in (style_text, gender_hint) if part]
    if caption_parts:
        music_prompt = ", ".join(caption_parts)
    elif lyric_text:
        music_prompt = "Chinese pop song"
    else:
        music_prompt = ANCIENT_BGM_PROMPT
    seed_value = int(seed)
    created = _request_json(
        "POST",
        f"{ACESTEP_API_URL.rstrip('/')}/release_task",
        {
            "caption": music_prompt,
            "prompt": music_prompt,
            "global_caption": music_prompt,
            "lyrics": lyric_text or "[Instrumental]",
            "instrumental": not bool(lyric_text),
            "vocal_language": "zh" if lyric_text else "unknown",
            "audio_duration": max(10.0, min(600.0, float(duration))),
            "audio_format": "mp3",
            "task_type": "text2music",
            "thinking": False,
            "use_cot_caption": False,
            "use_cot_metas": False,
            "use_cot_language": False,
            "inference_steps": max(1, min(200, int(inference_steps))),
            "guidance_scale": float(guidance_scale),
            "bpm": max(30, min(300, int(bpm))),
            "key_scale": (key_scale or "G Major").strip() or "G Major",
            "time_signature": str(time_signature or "4"),
            "seed": seed_value,
            "use_random_seed": seed_value < 0,
            "batch_size": 1,
        },
    )
    task_id = _first_value(created, ("task_id", "taskId", "id"))
    if not task_id:
        audio_path = _extract_audio_path(created)
        if not audio_path:
            raise RuntimeError(f"ACE-Step 未返回任务 ID：{created!r}")
    else:
        audio_path = None
        deadline = time.monotonic() + 30 * 60
        last_notify = 0.0
        while time.monotonic() < deadline:
            time.sleep(2.0)
            result = _request_json(
                "POST",
                f"{ACESTEP_API_URL.rstrip('/')}/query_result",
                {"task_id_list": [str(task_id)]},
            )
            status, message = _result_status(result)
            audio_path = _extract_audio_path(result)
            local_audio = _resolve_local_audio(
                audio_path or "",
                not_before=task_started_at,
            )

            # 仅当本地音频文件真实存在时才认为任务完成；UUID 本身不能作为下载凭证。
            if local_audio is not None:
                audio_path = str(local_audio)
                break

            if status in (2, 3, 4) or any(
                marker in message.lower()
                for marker in ("fail", "error", "失败", "错误")
            ):
                raise RuntimeError(f"ACE-Step 生成失败：{message or result!r}")

            now = time.monotonic()
            if now - last_notify >= 10:
                notify(
                    f"ACE-Step 正在生成…（状态：{status if status is not None else '处理中'}）"
                )
                last_notify = now
        else:
            raise TimeoutError(
                "ACE-Step 生成超过 30 分钟仍未返回音频。"
                "请检查本地服务控制台是否有显存不足、模型加载或任务报错。"
            )
        if not audio_path:
            raise RuntimeError("ACE-Step 任务未返回音频路径。")

    notify("正在下载生成的背景音乐…")
    _download_audio(str(audio_path), output_path, not_before=task_started_at)
    notify(f"生成完成：{output_path}")
    return output_path
