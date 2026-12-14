"""服务端串行任务队列与 SSE 事件调度器."""

from __future__ import annotations

import asyncio
from collections import deque
from pathlib import Path
from typing import Any, Optional

from .. import __version__
from ..log import get_logger
from ..progress import Cancelled
from ..service.errors import explain
from ..service.events import EventTail
from ..service.jobs import JobController
from ..service.launch import prepare_resume, prepare_task, task_name_for
from ..service.requests import BaseRequest
from ..service.tasks import TaskDir, TaskError, TaskRecord, TaskStore, now_iso
from ..service.workspace import Workspace
from .settings import ServerSettings

log = get_logger("server_queue")


def _compute_progress(state_dict: dict[str, Any], event: dict[str, Any]) -> None:
    etype = event.get("type")
    if etype == "overall":
        done = int(event.get("done") or 0)
        total = max(1, int(event.get("total") or 1))
        state_dict["overall_done"] = done
        state_dict["overall_total"] = total
        state_dict["overall_label"] = str(event.get("label") or "")
        state_dict["progress"] = min(99, int(round(100.0 * done / total)))
    elif etype == "stage":
        state_dict["stage"] = str(event.get("label") or "")
        state_dict["stage_done"] = 0
        state_dict["stage_total"] = event.get("total")
    elif etype == "advance":
        done = int(event.get("done") or 0)
        total = event.get("total")
        state_dict["stage_done"] = done
        state_dict["stage_total"] = total
        if total:
            ratio = min(1.0, max(0.0, done / max(1, int(total))))
            o_done = int(state_dict.get("overall_done") or 0)
            o_total = int(state_dict.get("overall_total") or 0)
            if o_total > 0:
                base = o_done / o_total
                span = 1.0 / o_total
                state_dict["progress"] = min(99, int(round(100.0 * (base + span * ratio))))
            else:
                state_dict["progress"] = min(99, int(round(100.0 * ratio)))
    elif etype == "final":
        state_dict["progress"] = 100 if event.get("ok") else state_dict.get("progress", 0)


class ServerJobQueue:
    """单 GPU 串行 FIFO 作业队列：保证多人内网并发提交时不抢占显存."""

    def __init__(self, settings: ServerSettings):
        self.settings = settings
        ws_dir = settings.workspace_dir
        model_dir = str(settings.model_dir) if settings.model_dir else None
        if Workspace.is_workspace(ws_dir):
            self.workspace = Workspace.open(ws_dir)
            if model_dir and self.workspace.load_settings().model_dir != model_dir:
                self.workspace.update_settings(model_dir=model_dir)
        else:
            self.workspace = Workspace.init(ws_dir, model_dir=model_dir)

        self.store = TaskStore(self.workspace.tasks_dir)
        self._pending: deque[str] = deque()
        self._cancelled_pending: set[str] = set()
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._live_progress: dict[str, dict[str, Any]] = {}
        self._current_task_id: Optional[str] = None
        self._controller: Optional[JobController] = None
        self._worker_loop_task: Optional[asyncio.Task[None]] = None
        self._wakeup = asyncio.Event()
        self._stopped = False

    async def start(self) -> None:
        recovered = self.store.recover_interrupted()
        if recovered:
            log.warning("服务启动清理异常中断任务 {} 个", len(recovered))
        if self.workspace.active_lock() is not None:
            try:
                self.workspace.lock_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._stopped = False
        self._worker_loop_task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stopped = True
        self._wakeup.set()
        if self._controller is not None and self._controller.running:
            await asyncio.to_thread(self._controller.cancel)
        if self._worker_loop_task is not None:
            try:
                await asyncio.wait_for(self._worker_loop_task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._worker_loop_task.cancel()
        self._worker_loop_task = None

    def enqueue(
        self,
        draft: BaseRequest,
        *,
        name: str,
        title: str,
        operator: str = "",
        advanced: Optional[dict[str, Any]] = None,
        extra_params: Optional[list[tuple[str, str]]] = None,
    ) -> TaskRecord:
        task, record = prepare_task(
            self.store,
            draft,
            name=name,
            title=title,
            app_version=__version__,
            advanced=advanced,
            extra_params=extra_params,
            operator=operator,
        )
        self._live_progress[record.task_id] = {"progress": 0, "stage": "已入队等待执行"}
        self._pending.append(record.task_id)
        self._wakeup.set()
        return record

    def resume_batch(self, task_id: str, mode: str = "resume") -> TaskRecord:
        if self._current_task_id == task_id or task_id in self._pending:
            raise ValueError("任务正在排队或运行中，无需重复恢复")
        task = self.get_task_dir(task_id)
        record = task.load()
        if record.is_active:
            raise ValueError("任务正在排队或运行中，无需重复恢复")
        updated = prepare_resume(task, mode=mode)  # type: ignore[arg-type]
        task.events_file.unlink(missing_ok=True)
        self._live_progress[updated.task_id] = {"progress": 0, "stage": "已加入断点续跑队列"}
        self._pending.append(updated.task_id)
        self._wakeup.set()
        return updated

    async def cancel(self, task_id: str) -> TaskRecord:
        task = self.get_task_dir(task_id)
        record = task.load()
        if task_id in self._pending:
            self._pending.remove(task_id)
            self._cancelled_pending.add(task_id)
            updated = task.update(
                state="cancelled",
                finished_at=now_iso(),
                error=TaskError(**explain(Cancelled()).to_dict()),
            )
            await self._broadcast(task_id, {"type": "final", "state": "cancelled", "ok": False})
            return updated

        if self._current_task_id == task_id and self._controller is not None:
            await asyncio.to_thread(self._controller.cancel)
            # 等待主循环 finalize
            for _ in range(40):
                if self._current_task_id != task_id:
                    break
                await asyncio.sleep(0.1)
            return task.load()

        if record.is_active:
            return task.update(
                state="cancelled",
                finished_at=now_iso(),
                error=TaskError(**explain(Cancelled()).to_dict()),
            )
        return record

    def get_task_dir(self, task_id: str) -> TaskDir:
        if not task_id or "/" in task_id or "\\" in task_id or ".." in task_id:
            raise ValueError("非法的任务 ID")
        candidate = self.store.tasks_dir / task_id
        if not candidate.is_dir() or not (candidate / "task.json").is_file():
            raise FileNotFoundError(f"找不到任务: {task_id}")
        return TaskDir(candidate)

    def delete_task(self, task_id: str) -> None:
        if self._current_task_id == task_id or task_id in self._pending:
            raise ValueError("运行中或排队中的任务无法删除，请先取消")
        import shutil

        task = self.get_task_dir(task_id)
        shutil.rmtree(task.path)
        self._live_progress.pop(task_id, None)

    def queue_position(self, task_id: str) -> Optional[int]:
        if self._current_task_id == task_id:
            return 0
        try:
            return list(self._pending).index(task_id) + 1
        except ValueError:
            return None

    def progress_snapshot(self, task_id: str) -> dict[str, Any]:
        return dict(self._live_progress.get(task_id) or {})

    def list_records(self) -> list[TaskRecord]:
        return [record for _, record in self.store.list_tasks()]

    def subscribe(self, task_id: str) -> tuple[asyncio.Queue[dict[str, Any]], list[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(task_id, set()).add(q)
        replay: list[dict[str, Any]] = []
        try:
            task = self.get_task_dir(task_id)
            events = EventTail(task.events_file).read_all()
            replay = events[-80:]
        except FileNotFoundError:
            pass
        return q, replay

    def unsubscribe(self, task_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(task_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._subscribers.pop(task_id, None)

    async def _broadcast(self, task_id: str, event: dict[str, Any]) -> None:
        state_dict = self._live_progress.setdefault(task_id, {"progress": 0, "stage": ""})
        _compute_progress(state_dict, event)
        enriched = {**event, "_progress": state_dict.get("progress", 0), "_stage": state_dict.get("stage", "")}
        for q in list(self._subscribers.get(task_id) or ()):
            try:
                q.put_nowait(enriched)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(enriched)
                except asyncio.QueueEmpty:
                    pass

    async def _run_loop(self) -> None:
        while not self._stopped:
            if not self._pending:
                self._wakeup.clear()
                if not self._pending and not self._stopped:
                    await self._wakeup.wait()
                continue

            task_id = self._pending.popleft()
            if task_id in self._cancelled_pending:
                self._cancelled_pending.discard(task_id)
                continue

            try:
                task = self.get_task_dir(task_id)
                record = task.load()
            except Exception:
                continue

            if not record.is_active:
                continue

            controller = JobController(self.workspace)
            self._controller = controller
            self._current_task_id = task_id
            self._live_progress[task_id] = {"progress": 2, "stage": "正在启动解译引擎..."}
            try:
                controller.start(task, record.title)
                await self._broadcast(task_id, {"type": "stage", "label": "正在启动解译引擎", "total": None})
                while controller.running and not self._stopped:
                    for ev in controller.poll():
                        if ev.get("type") != "final":
                            await self._broadcast(task_id, ev)
                    await asyncio.sleep(0.25)
                for ev in controller.poll():
                    if ev.get("type") != "final":
                        await self._broadcast(task_id, ev)
                final_record = controller.finalize()
                self._current_task_id = None
                self._controller = None
                await self._broadcast(
                    task_id,
                    {
                        "type": "final",
                        "state": final_record.state,
                        "ok": final_record.state == "succeeded",
                        "error": final_record.error.model_dump() if final_record.error else None,
                    },
                )
            except Exception as exc:
                log.exception("队列执行任务 {} 失败: {}", task_id, exc)
                try:
                    controller.finalize()
                except Exception:
                    pass
                self._current_task_id = None
                self._controller = None
                try:
                    task.update(
                        state="failed",
                        finished_at=now_iso(),
                        error=TaskError(**explain(exc).to_dict()),
                    )
                except Exception:
                    pass
                await self._broadcast(task_id, {"type": "final", "state": "failed", "ok": False})
            finally:
                self._current_task_id = None
                self._controller = None

    @staticmethod
    def safe_record_payload(record: TaskRecord) -> dict[str, Any]:
        return record.model_dump(mode="json")

    @staticmethod
    def ensure_tree_or_default(path: Optional[str]) -> Optional[str]:
        return str(Path(path)) if path else None
