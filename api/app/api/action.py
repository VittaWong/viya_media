"""合成 / 作图 / 音乐任务 API。"""

from __future__ import annotations

import traceback

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from api.app.api.material import load_music_text_files
from api.app.converters import (
    dict_to_edit_setting,
    dict_to_image_edit_setting,
    dict_to_image_selection,
    dict_to_material_selection,
)
from api.app.action_manager import ActionState, action_manager
from api.app.schemas import (
    ApiResponse,
    DraftComposeBody,
    IdBody,
    ImageComposeBody,
    MusicGenerateBody,
    VideoComposeBody,
    api_error,
)
from api.config import (
    KEY_DRAFT_DIR,
    KEY_IMAGE_EXPORT_DIR,
    KEY_MUSIC_EXPORT_DIR,
    KEY_VIDEO_EXPORT_DIR,
)
from api.services.catalog import load_catalog_paths
from api.services import compose_service, draft_service, image_service, music_service

router = APIRouter(prefix="/action", tags=["action"])


@router.get("/get_list")
def list_action() -> ApiResponse:
    return ApiResponse(data={"list": action_manager.list_action()})


@router.get("/get")
def get_action(id: str = Query(..., alias="id")) -> ApiResponse:
    action = action_manager.get(id)
    if not action:
        raise HTTPException(status_code=404, detail="任务不存在")
    return ApiResponse(data=action.to_dict())


@router.post("/cancel")
def cancel_action(body: IdBody) -> ApiResponse:
    ok = action_manager.request_cancel(body.id)
    if not ok:
        return api_error("无法取消该任务（不存在或已结束）")
    return ApiResponse(message="已请求取消", data=action_manager.get(body.id).to_dict())  # type: ignore[union-attr]


@router.post("/add_draft")
def start_draft_action(body: DraftComposeBody) -> ApiResponse:
    """生成剪映草稿（video_draft 工作台）。"""
    paths = load_catalog_paths()
    export_dir = body.export_dir or paths.get(KEY_DRAFT_DIR, "")
    selection = dict_to_material_selection(body.selection.model_dump())
    template = str((body.setting or {}).get("template") or "sequence")
    material_type = str((body.setting or {}).get("material_type") or "image")
    err = draft_service.validate_draft_request(selection, export_dir, template, material_type)
    if err:
        return api_error(err)

    action = action_manager.create("draft")

    def worker(
        state: ActionState,
        on_progress,
        is_cancelled,
    ) -> None:
        try:
            result = draft_service.run_draft_compose(
                selection=selection,
                template=template,
                export_dir=export_dir,
                material_type=material_type,
                on_progress=on_progress,
                is_cancelled=is_cancelled,
            )
        except Exception as exc:
            detail = traceback.format_exc()
            print(f"[剪映草稿][任务 {state.id}] 未处理异常：\n{detail}", flush=True)
            stage = action_manager.get(state.id)
            stage_text = stage.message if stage else "未知阶段"
            raise RuntimeError(
                f"剪映草稿生成失败（阶段：{stage_text}）：{exc}"
            ) from exc
        outputs = list(result.draft_paths or [])
        if not outputs and result.draft_path:
            outputs = [result.draft_path]
        if result.cancelled:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="cancelled",
                message=result.message or "已取消",
                outputs=outputs,
            )
        elif result.ok:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="success",
                progress=100.0,
                message=result.message or "剪映草稿已生成",
                outputs=outputs,
            )
        else:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="failed",
                error=result.message,
                message=result.message,
                outputs=outputs,
            )

    action_manager.run_in_thread(action, worker)
    return ApiResponse(message="剪映草稿任务已启动", data=action.to_dict())


@router.post("/add_video")
def start_video_action(body: VideoComposeBody) -> ApiResponse:
    paths = load_catalog_paths()
    export_dir = body.export_dir or paths.get(KEY_VIDEO_EXPORT_DIR, "")
    selection = dict_to_material_selection(body.selection.model_dump())
    setting = dict_to_edit_setting(body.setting)
    req = compose_service.build_request(selection, setting, export_dir)
    err = compose_service.validate_request(req)
    if err:
        return api_error(err)

    action = action_manager.create("video")

    def worker(
        state: ActionState,
        on_progress,
        is_cancelled,
    ) -> None:
        result = compose_service.run_compose(
            req,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )
        if result.cancelled:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="cancelled",
                message=result.message or "已取消",
                outputs=result.outputs,
            )
        elif result.ok:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="success",
                progress=100.0,
                message=result.message or f"完成，共 {len(result.outputs)} 个文件",
                outputs=result.outputs,
            )
        else:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="failed",
                error=result.message,
                message=result.message,
                outputs=result.outputs,
            )

    action_manager.run_in_thread(action, worker)
    return ApiResponse(message="视频合成任务已启动", data=action.to_dict())


@router.post("/add_image")
def start_image_action(body: ImageComposeBody) -> ApiResponse:
    paths = load_catalog_paths()
    export_dir = body.export_dir or paths.get(KEY_IMAGE_EXPORT_DIR, "")
    selection = dict_to_image_selection(body.selection.model_dump())
    setting = dict_to_image_edit_setting(body.setting)
    req = image_service.build_image_request(selection, setting, export_dir)
    err = image_service.validate_image_request(req)
    if err:
        return api_error(err)

    action = action_manager.create("image")

    def worker(
        state: ActionState,
        on_progress,
        is_cancelled,
    ) -> None:
        result = image_service.run_image_compose(
            req,
            on_progress=on_progress,
            is_cancelled=is_cancelled,
        )
        if result.cancelled:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="cancelled",
                message=result.message or "已取消",
                outputs=result.outputs,
            )
        elif result.ok:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="success",
                progress=100.0,
                message=result.message or f"完成，共 {len(result.outputs)} 个文件",
                outputs=result.outputs,
            )
        else:
            action_manager._update(  # noqa: SLF001
                state.id,
                status="failed",
                error=result.message,
                message=result.message,
                outputs=result.outputs,
            )

    action_manager.run_in_thread(action, worker)
    return ApiResponse(message="批量作图任务已启动", data=action.to_dict())


@router.post("/add_music")
def start_music_action(body: MusicGenerateBody) -> ApiResponse:
    paths = load_catalog_paths()
    output_dir = body.output_dir or paths.get(KEY_MUSIC_EXPORT_DIR) or ""
    if not str(output_dir).strip():
        return api_error("请先配置音乐导出目录")
    music_text_paths = [str(item).strip() for item in body.music_text_paths if str(item).strip()]
    music_text_items: list[dict[str, str]] = []
    if music_text_paths:
        music_text_items, _missing, _rejected = load_music_text_files(music_text_paths)
        if not music_text_items:
            return api_error("没有可读的歌词文件，请重新选择歌词素材。")
    elif not body.prompt.strip() and not body.lyrics.strip():
        return api_error("请先选择歌词素材，或填写歌曲风格。")
    if body.gender not in {"female", "male", "unspecified"}:
        return api_error("歌手性别只能选择女、男或无指定。")
    if body.count < 1 or body.count > 100:
        return api_error("生成数量需在 1～100")
    if body.duration < 10 or body.duration > 600:
        return api_error("时长需在 10～600 秒")
    if body.inference_steps < 1 or body.inference_steps > 200:
        return api_error("采样步数需在 1～200")
    if body.guidance_scale < 0 or body.guidance_scale > 20:
        return api_error("cfg 系数需在 0～20")
    if body.bpm < 30 or body.bpm > 300:
        return api_error("节奏需在 30～300 BPM")
    if str(body.time_signature) not in {"2", "3", "4", "6"}:
        return api_error("拍号只能选择 2、3、4 或 6。")

    copies = max(1, int(body.count))
    if music_text_items:
        tasks = [
            {
                "lyrics": item["content"],
                "stem": item["stem"] or "song",
                "copy_index": copy_index,
                "copy_total": copies,
            }
            for item in music_text_items
            for copy_index in range(copies)
        ]
    else:
        base_name = (body.filename or "song").strip() or "song"
        tasks = [
            {
                "lyrics": body.lyrics,
                "stem": base_name,
                "copy_index": copy_index,
                "copy_total": copies,
            }
            for copy_index in range(copies)
        ]
    if len(tasks) > 100:
        return api_error("一次最多生成 100 首，请减少所选歌词或数量。")

    action = action_manager.create("music")

    def worker(
        state: ActionState,
        on_progress,
        is_cancelled,
    ) -> None:
        def progress_msg(msg: str) -> None:
            on_progress(state.progress or 5.0, msg)

        try:
            if not music_service.start_acestep_service(progress=progress_msg):
                raise RuntimeError("无法启动 ACE-Step 本地服务")

            out_dir = Path(output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            outputs: list[str] = []
            total = max(1, len(tasks))
            used_names: set[str] = set()
            for i, task in enumerate(tasks):
                if is_cancelled():
                    action_manager._update(  # noqa: SLF001
                        state.id,
                        status="cancelled",
                        message="已取消",
                        outputs=outputs,
                    )
                    return
                on_progress((i / total) * 100.0, f"生成第 {i + 1}/{total} 首…")
                stem = str(task["stem"] or "song")
                if int(task["copy_total"]) > 1:
                    stem = f"{stem}_{int(task['copy_index']) + 1}"
                file_stem = stem
                suffix = 2
                while file_stem.lower() in used_names or (out_dir / f"{file_stem}.mp3").exists():
                    file_stem = f"{stem}_{suffix}"
                    suffix += 1
                used_names.add(file_stem.lower())
                target = out_dir / f"{file_stem}.mp3"
                result = music_service.generate_ancient_bgm(
                    target,
                    duration=float(body.duration),
                    prompt=body.prompt,
                    lyrics=str(task["lyrics"] or ""),
                    gender=body.gender,
                    inference_steps=int(body.inference_steps),
                    guidance_scale=float(body.guidance_scale),
                    bpm=int(body.bpm),
                    key_scale=body.key_scale,
                    time_signature=str(body.time_signature),
                    seed=int(body.seed),
                    progress=progress_msg,
                )
                outputs.append(str(result))
                on_progress(((i + 1) / total) * 100.0, f"已完成 {i + 1}/{total}")

            on_progress(100.0, "正在关闭 ACE-Step 窗口…")
            music_service.stop_acestep_service()
            action_manager._update(  # noqa: SLF001
                state.id,
                status="success",
                progress=100.0,
                message=f"音乐生成完成，共 {len(outputs)} 首",
                outputs=outputs,
            )
        finally:
            music_service.stop_acestep_service()

    action_manager.run_in_thread(action, worker)
    return ApiResponse(message="音乐生成任务已启动", data=action.to_dict())
