"""百度网盘批量分享：用数据库 Cookie 直接调网盘接口，不写 txt、不跑 exe。"""

from __future__ import annotations

import json
import random
import string
from typing import Any

import requests

SHARE_PATH_PREFIX = "/00.网盘发货/0001.绘图"
LIST_URL = "https://pan.baidu.com/api/list"
SHARE_URL = "https://pan.baidu.com/share/set"
TOKEN_URL = "https://pan.baidu.com/api/gettemplatevariable"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def share_id(cid: object) -> str:
    text = str(cid or "").strip()
    if not text:
        return ""
    if text.isdigit():
        return f"{int(text):05d}"
    return text.zfill(5)


def share_path_for(cid: object) -> str:
    return f"{SHARE_PATH_PREFIX}/{share_id(cid)}"


def _parse_cookie_header(cookie: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for part in str(cookie or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if name:
            result[name] = value.strip()
    return result


def _random_pwd(length: int = 4) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "".join(random.choice(alphabet) for _ in range(length))


def _make_session(cookie: str) -> requests.Session:
    jar = _parse_cookie_header(cookie)
    if "BDUSS" not in jar:
        raise ValueError("Cookie 中缺少 BDUSS，请到「网盘设置」重新粘贴整段 Cookie")
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": UA,
            "Referer": "https://pan.baidu.com/disk/main",
            "Origin": "https://pan.baidu.com",
            "Accept": "application/json, text/plain, */*",
        }
    )
    for name, value in jar.items():
        session.cookies.set(name, value, domain=".baidu.com")
    return session


def _get_bdstoken(session: requests.Session) -> str:
    response = session.get(
        TOKEN_URL,
        params={"fields": '["bdstoken"]'},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if int(payload.get("errno", -1)) != 0:
        raise ValueError(f"获取 bdstoken 失败（errno={payload.get('errno')}），Cookie 可能已失效")
    result = payload.get("result") or {}
    token = str(result.get("bdstoken") or "").strip()
    if not token:
        raise ValueError("未获取到 bdstoken，请到「网盘设置」更新 Cookie")
    return token


def _list_dir(session: requests.Session, directory: str) -> list[dict[str, Any]]:
    response = session.get(
        LIST_URL,
        params={
            "clienttype": 0,
            "app_id": 250528,
            "web": 1,
            "order": "name",
            "desc": 0,
            "dir": directory or "/",
            "num": 1000,
            "page": 1,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    errno = int(payload.get("errno", -1))
    if errno != 0:
        raise ValueError(f"列出目录失败：{directory}（errno={errno}）")
    return list(payload.get("list") or [])


def _find_fs_id(session: requests.Session, path: str) -> int:
    normalized = "/" + str(path or "").strip().strip("/")
    if normalized == "/":
        raise ValueError("不能分享根目录")
    parent = normalized.rsplit("/", 1)[0] or "/"
    name = normalized.rsplit("/", 1)[-1]
    for item in _list_dir(session, parent):
        server_path = str(item.get("path") or "").rstrip("/")
        server_name = str(item.get("server_filename") or "")
        if server_path == normalized or server_name == name:
            fs_id = item.get("fs_id")
            if fs_id is None:
                break
            return int(fs_id)
    raise ValueError(f"网盘中未找到目录：{normalized}")


def _create_share(
    session: requests.Session, fs_id: int, bdstoken: str, pwd: str = ""
) -> str:
    pwd = str(pwd or "").strip() or _random_pwd()
    response = session.post(
        SHARE_URL,
        params={"channel": "chunlei", "clienttype": 0, "web": 1, "bdstoken": bdstoken},
        data={
            "fid_list": json.dumps([fs_id], ensure_ascii=False),
            "period": 0,
            "pwd": pwd,
            "schannel": 4,
            "channel_list": "[]",
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    errno = int(payload.get("errno", -1))
    if errno != 0:
        raise ValueError(f"创建分享失败（errno={errno}，fs_id={fs_id}）")
    link = str(payload.get("link") or "").strip()
    shorturl = str(payload.get("shorturl") or "").strip()
    if not link and shorturl:
        link = f"https://pan.baidu.com/s/{shorturl}" if not shorturl.startswith("http") else shorturl
    if not link:
        raise ValueError("分享成功但未返回链接")
    if "pwd=" not in link and pwd:
        sep = "&" if "?" in link else "?"
        link = f"{link}{sep}pwd={pwd}"
    return link


def share_selected(
    cids: list[object], cookie: str = "", pwd: str = ""
) -> dict[str, str]:
    ids = [share_id(cid) for cid in cids]
    ids = [item for item in ids if item]
    if not ids:
        raise ValueError("请选择要获取网盘链接的素材")
    cookie_text = str(cookie or "").strip()
    if not cookie_text:
        raise ValueError("未找到百度网盘 Cookie，请先在「网盘设置」中填写并保存")
    share_pwd = str(pwd or "").strip()

    session = _make_session(cookie_text)
    try:
        bdstoken = _get_bdstoken(session)
    except requests.RequestException as exc:
        raise ValueError(f"连接百度网盘失败：{exc}") from exc

    found: dict[str, str] = {}
    errors: list[str] = []
    for item_id in ids:
        path = share_path_for(item_id)
        try:
            fs_id = _find_fs_id(session, path)
            found[item_id] = _create_share(session, fs_id, bdstoken, share_pwd)
        except (ValueError, requests.RequestException, TypeError, json.JSONDecodeError) as exc:
            errors.append(f"{path}：{exc}")

    if found:
        return found
    detail = "；".join(errors) if errors else "未知原因"
    raise ValueError(f"未读取到分享链接。{detail}")
