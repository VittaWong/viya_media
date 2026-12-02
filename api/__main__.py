#!/usr/bin/env python3
"""统一入口：python -m api 启动服务并打开浏览器；python -m api --api 只开服务。"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="api",
        description="Viya 批量创作。默认启动本地服务并用浏览器打开页面。",
    )
    parser.add_argument(
        "--api",
        action="store_true",
        help="只启动 HTTP 服务，不打开浏览器",
    )
    parser.add_argument("--host", default=None, help="监听地址")
    parser.add_argument("--port", type=int, default=None, help="监听端口")
    return parser.parse_args(argv)


def _index_url(host: str, port: int) -> str:
    from api.app.web_assets import web_asset_version

    return f"http://{host}:{port}/?v={web_asset_version()}"


def _open_browser_when_ready(host: str, port: int, url: str, timeout: float = 15.0) -> None:
    from api.services.local_api_server import is_api_healthy

    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_api_healthy(host, port):
            webbrowser.open(url)
            print(f"已打开浏览器：{url}", flush=True)
            return
        time.sleep(0.2)
    webbrowser.open(url)
    print(f"服务尚未就绪，仍尝试打开：{url}", flush=True)


def _run(host: str | None, port: int | None, open_browser: bool) -> int:
    from api.app.main import run
    from api.config import WEB_API_HOST, WEB_API_PORT
    from api.services.local_api_server import (
        is_api_healthy,
        is_port_open,
        is_restarting,
        prepare_listen_port,
        clear_restarting_flag,
    )

    host = host or WEB_API_HOST
    port = port or WEB_API_PORT
    url = _index_url(host, port)
    restarting = is_restarting()
    if restarting:
        clear_restarting_flag()

    if not restarting and is_api_healthy(host, port):
        print(f"已有服务在运行：{url}", flush=True)
        if open_browser:
            webbrowser.open(url)
            print("已打开浏览器。", flush=True)
        return 0

    prepare_listen_port(host, port)
    if is_port_open(host, port) and not is_api_healthy(host, port):
        print(f"[启动失败] 端口 {port} 已被占用，且现有服务无响应。", file=sys.stderr, flush=True)
        return 1

    if open_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(host, port, url),
            name="OpenBrowser",
            daemon=True,
        ).start()

    print(f"正在启动 {url}", flush=True)
    print("关闭本窗口或 Ctrl+C 结束服务。", flush=True)
    run(host=host, port=port)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return _run(args.host, args.port, open_browser=not args.api)
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
        return 0
    except ModuleNotFoundError as exc:
        missing = getattr(exc, "name", None) or str(exc)
        message = (
            "缺少依赖，无法启动。\n\n"
            f"缺失模块: {missing}\n\n"
            "请在项目目录打开终端执行:\n"
            "  pip install -r api/requirements.txt\n\n"
            f"项目路径:\n{ROOT}"
        )
        print(f"[启动失败] {message}", file=sys.stderr, flush=True)
        return 1
    except Exception:
        print("程序启动时发生错误:\n\n" + traceback.format_exc(), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
