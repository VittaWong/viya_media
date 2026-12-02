"""后台任务管理：视频合成 / 作图 / 音乐生成。"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ActionState:
    id: str
    kind: str  # video | image | music
    status: str = "pending"  # pending | running | success | failed | cancelled
    progress: float = 0.0
    message: str = ""
    outputs: list[str] = field(default_factory=list)
    error: str = ""
    logs: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    cancel_flag: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "outputs": list(self.outputs),
            "error": self.error,
            "logs": list(self.logs),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ActionManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, ActionState] = {}

    def create(self, kind: str) -> ActionState:
        action = ActionState(id=str(uuid.uuid4()), kind=kind, status="pending")
        with self._lock:
            self._actions[action.id] = action
        return action

    def get(self, action_id: str) -> Optional[ActionState]:
        with self._lock:
            return self._actions.get(action_id)

    def list_action(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            items = sorted(
                self._actions.values(),
                key=lambda j: j.created_at,
                reverse=True,
            )
            return [j.to_dict() for j in items[:limit]]

    def request_cancel(self, action_id: str) -> bool:
        with self._lock:
            action = self._actions.get(action_id)
            if not action:
                return False
            if action.status in ("success", "failed", "cancelled"):
                return False
            action.cancel_flag = True
            action.message = "正在取消…"
            action.updated_at = _now()
            return True

    def _update(
        self,
        action_id: str,
        *,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        message: Optional[str] = None,
        outputs: Optional[list[str]] = None,
        error: Optional[str] = None,
    ) -> None:
        with self._lock:
            action = self._actions.get(action_id)
            if not action:
                return
            if status is not None:
                action.status = status
            if progress is not None:
                action.progress = float(progress)
            if message is not None:
                action.message = message
                if message and (not action.logs or action.logs[-1] != message):
                    action.logs.append(message)
            if outputs is not None:
                action.outputs = list(outputs)
            if error is not None:
                action.error = error
            action.updated_at = _now()

    def run_in_thread(
        self,
        action: ActionState,
        worker: Callable[[ActionState, Callable[[float, str], None], Callable[[], bool]], None],
    ) -> ActionState:
        def _progress(value: float, text: str) -> None:
            self._update(action.id, status="running", progress=value, message=text)

        def _cancelled() -> bool:
            current = self.get(action.id)
            return bool(current and current.cancel_flag)

        def _target() -> None:
            self._update(action.id, status="running", progress=0.0, message="任务开始")
            try:
                worker(action, _progress, _cancelled)
                current = self.get(action.id)
                if current and current.cancel_flag:
                    self._update(
                        action.id,
                        status="cancelled",
                        message=current.message or "已取消",
                    )
                elif current and current.status == "running":
                    self._update(
                        action.id,
                        status="success",
                        progress=100.0,
                        message=current.message or "完成",
                    )
            except Exception as exc:  # noqa: BLE001
                self._update(
                    action.id,
                    status="failed",
                    error=str(exc),
                    message=str(exc),
                )

        threading.Thread(target=_target, daemon=True).start()
        return action


action_manager = ActionManager()
