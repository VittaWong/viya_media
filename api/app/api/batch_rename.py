"""本地文件批量重命名；绝不覆盖已有路径。"""
from pathlib import Path
import os
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.app.schemas import ApiResponse

router = APIRouter(prefix='/batch-rename', tags=['batch-rename'])


class ScanRequest(BaseModel):
    paths: list[str]


class RenameItem(BaseModel):
    path: str
    name: str


class RenameRequest(BaseModel):
    items: list[RenameItem]


def valid_name(name: str) -> bool:
    return bool(name and name not in ('.', '..') and not re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
                and not name.endswith((' ', '.'))
                and not re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', name, re.I))


def inspect(items):
    rows = []
    targets = {}
    sources = set()
    for item in items:
        source = Path(item.path)
        key = os.path.normcase(os.path.abspath(str(source)))
        target = source.parent / item.name
        target_key = os.path.normcase(os.path.abspath(str(target)))
        error = ''
        if not source.is_absolute() or not source.is_file() or source.is_symlink():
            error = '源文件不存在、不是普通文件或是符号链接'
        elif key in sources:
            error = '源文件重复'
        elif not valid_name(item.name):
            error = '文件名无效或包含系统保留字符'
        elif item.name == source.name:
            error = '名称未改变'
        elif os.path.lexists(target):
            error = '目标已存在（不支持交换名称）'
        sources.add(key)
        targets.setdefault(target_key, []).append(len(rows))
        rows.append({'path': str(source), 'name': item.name, 'error': error})
    for indices in targets.values():
        if len(indices) > 1:
            for i in indices:
                rows[i]['error'] = '目标名称重复'
    return rows


@router.post('/scan')
def scan(request: ScanRequest):
    files, errors, seen = [], [], set()
    for raw in request.paths:
        p = Path(raw.strip())
        try:
            if not p.is_absolute():
                raise ValueError('请输入绝对路径')
            if p.is_symlink():
                raise ValueError('不支持符号链接')
            entries = sorted(p.iterdir(), key=lambda x: x.name.lower()) if p.is_dir() else [p]
            for f in entries:
                if f.is_file() and not f.is_symlink():
                    key = os.path.normcase(os.path.abspath(str(f)))
                    if key not in seen:
                        files.append(str(f))
                        seen.add(key)
                elif not p.is_dir():
                    raise ValueError('文件不存在')
        except (OSError, ValueError) as exc:
            errors.append(f'{raw}: {exc}')
    return ApiResponse(data={'files': files, 'errors': errors})


@router.post('/preview')
def preview(request: RenameRequest):
    return ApiResponse(data=inspect(request.items))


@router.post('/execute')
def execute(request: RenameRequest):
    rows = inspect(request.items)
    if any(row['error'] for row in rows):
        raise HTTPException(status_code=409, detail='预检未通过，请重新预览并解决所有冲突')
    results = []
    for row in rows:
        source = Path(row['path'])
        target = source.parent / row['name']
        try:
            # 硬链接创建是排他性的，不会覆盖竞争中出现的目标；成功后删除原链接。
            os.link(source, target, follow_symlinks=False)
            try:
                source.unlink()
            except OSError:
                target.unlink()
                raise
            results.append({**row, 'status': '成功', 'new_path': str(target)})
        except OSError as exc:
            results.append({**row, 'status': '失败', 'error': str(exc)})
    return ApiResponse(data=results)
