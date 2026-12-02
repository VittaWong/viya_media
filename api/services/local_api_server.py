"""本地 HTTP 服务探测与端口清理。"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Optional

from api.config import BASE_DIR, DEBUG_MODE, WEB_API_HOST, WEB_API_PORT


def _listener_pid(port: int) -> Optional[int]:
    """返回 Windows 上监听指定端口的进程 PID。"""
    if sys.platform != "win32":
        return None
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    suffix = f":{port}"
    for line in result.stdout.splitlines():
        columns = line.split()
        if len(columns) < 5 or columns[0].upper() != "TCP":
            continue
        local_address, state, pid_text = columns[1], columns[3], columns[4]
        if not local_address.endswith(suffix) or state.upper() != "LISTENING":
            continue
        try:
            return int(pid_text)
        except ValueError:
            continue
    return None


def _kill_pid_tree(pid: int) -> bool:
    """结束指定 PID 进程树（Windows）。"""
    if sys.platform != "win32" or pid <= 0 or pid == os.getpid():
        return False
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if result.returncode == 0:
            _log(f"已结束进程树 PID {pid}")
            return True
        _log(f"结束 PID {pid} 失败：{result.stderr.strip()}")
    except (OSError, subprocess.SubprocessError) as exc:
        _log(f"结束 PID {pid} 异常：{exc}")
    return False


def api_base_url(host: str = WEB_API_HOST, port: int = WEB_API_PORT) -> str:
    return f"http://{host}:{port}/api"


def is_port_open(host: str = WEB_API_HOST, port: int = WEB_API_PORT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def is_api_healthy(host: str = WEB_API_HOST, port: int = WEB_API_PORT) -> bool:
    """health + 静态首页均可访问才算就绪（避免半死进程骗过 health）。"""
    health_url = f"http://{host}:{port}/api/health"
    index_url = f"http://{host}:{port}/"
    try:
        with urllib.request.urlopen(health_url, timeout=1.2) as resp:
            if not (200 <= getattr(resp, "status", 200) < 300):
                return False
            resp.read(200)
        with urllib.request.urlopen(index_url, timeout=1.2) as resp:
            if not (200 <= getattr(resp, "status", 200) < 300):
                return False
            html = resp.read(64)
            if b"<!DOCTYPE" not in html and b"<html" not in html.lower():
                return False
        return True
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def _log(msg: str) -> None:
    if DEBUG_MODE:
        print(f"[LocalAPI] {msg}", flush=True)


def _wait_port_free(host: str, port: int, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_port_open(host, port):
            return
        time.sleep(0.15)


def prepare_listen_port(host: str = WEB_API_HOST, port: int = WEB_API_PORT) -> None:
    """端口被占用但服务不健康时，尽量清掉残留监听进程。"""
    if is_api_healthy(host, port):
        return
    if not is_port_open(host, port):
        return
    pid = _listener_pid(port)
    if pid is None or pid == os.getpid():
        _log(f"端口 {port} 占用但无法定位 PID / 为本进程，跳过清理")
        return
    _log(f"检测到不健康占用端口 {port} 的进程 PID {pid}，尝试清理…")
    _kill_pid_tree(pid)
    _wait_port_free(host, port, timeout=4.0)


RESTART_ENV = "VIYA_RESTARTING"


def is_restarting() -> bool:
    return os.environ.get(RESTART_ENV, "") == "1"


def clear_restarting_flag() -> None:
    os.environ.pop(RESTART_ENV, None)


def _restart_argv() -> list[str]:
    cmd = [sys.executable, "-m", "api", "--api"]
    args = sys.argv[1:]
    index = 0
    while index < len(args):
        token = args[index]
        if token in {"--host", "--port"} and index + 1 < len(args):
            cmd.extend([token, args[index + 1]])
            index += 2
            continue
        if token.startswith("--host=") or token.startswith("--port="):
            cmd.append(token)
        index += 1
    return cmd


def _show_console_without_activate(pid: int) -> None:
    """Windows：控制台窗口显示但不抢焦点。"""
    if sys.platform != "win32" or pid <= 0:
        return
    import ctypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    SW_SHOWNOACTIVATE = 4
    AttachConsole = kernel32.AttachConsole
    FreeConsole = kernel32.FreeConsole
    GetConsoleWindow = kernel32.GetConsoleWindow
    ShowWindow = user32.ShowWindow
    for _ in range(30):
        if AttachConsole(int(pid)):
            hwnd = GetConsoleWindow()
            FreeConsole()
            if hwnd:
                ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            return
        time.sleep(0.05)


def spawn_restarted_api(cmd: list[str] | None = None) -> None:
    """延迟拉起新的 API 进程：弹出控制台，但不激活窗口。"""
    time.sleep(1.2)
    cmd = list(cmd or _restart_argv())
    env = os.environ.copy()
    env[RESTART_ENV] = "1"
    kw: dict = {"cwd": str(BASE_DIR), "env": env}
    if sys.platform == "win32":
        import ctypes

        user32 = ctypes.windll.user32
        prev = user32.GetForegroundWindow()
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 4  # SW_SHOWNOACTIVATE
        kw["startupinfo"] = startupinfo
        kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(cmd, **kw)
        _show_console_without_activate(proc.pid)
        if prev:
            user32.SetForegroundWindow(prev)
        return
    kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)


def schedule_restart() -> None:
    """HTTP 响应发出后退出当前进程，并重新拉起 python -m api。"""
    cmd = _restart_argv()

    def _restart() -> None:
        time.sleep(0.35)
        _log(f"正在重启：{' '.join(cmd)}")
        starter_kw: dict = {"cwd": str(BASE_DIR)}
        if sys.platform == "win32":
            starter_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        else:
            starter_kw["start_new_session"] = True
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from api.services.local_api_server import spawn_restarted_api; "
                f"spawn_restarted_api({cmd!r})",
            ],
            **starter_kw,
        )
        os._exit(0)

    threading.Thread(target=_restart, name="RestartAPI", daemon=True).start()
