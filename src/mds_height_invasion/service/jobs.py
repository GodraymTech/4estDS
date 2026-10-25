"""启动 / 取消 worker 子进程，以及一次性短任务（预检、环境自检）。

所有重活都在 worker 子进程里完成，因此：界面进程不 import torch、可以随时取消、
崩溃互相隔离、任务结束后显存立即释放。
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ..progress import Cancelled
from .errors import UserMessage, explain
from .events import EventTail
from .requests import BaseRequest
from .tasks import REQUEST_FILE, RESULT_FILE, TaskDir, TaskError, TaskRecord, now_iso, write_request
from .workspace import HEARTBEAT_SECONDS, RunLock, Workspace, WorkspaceError

WORKER_MODULE = "mds_height_invasion.service.worker"


def worker_command(task_dir: str | Path, workspace: Optional[str | Path], *, ephemeral: bool = False) -> list[str]:
    command = [sys.executable, "-m", WORKER_MODULE, str(task_dir)]
    if workspace:
        command += ["--workspace", str(workspace)]
    if ephemeral:
        command.append("--ephemeral")
    return command


def worker_env() -> dict[str, str]:
    """worker 的环境变量；显式设置 PYTHONMALLOC，替代 cli.py 里的 os.execv 守护。"""
    env = os.environ.copy()
    if sys.platform.startswith("linux"):
        env["PYTHONMALLOC"] = "malloc"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    return env


def start_worker(task: TaskDir, workspace: Workspace) -> subprocess.Popen:
    """以新会话启动 worker；stderr 落盘，便于分析硬崩溃。"""
    workspace.logs_dir.mkdir(parents=True, exist_ok=True)
    stderr = open(workspace.logs_dir / f"{task.task_id}.stderr.log", "ab")
    try:
        return subprocess.Popen(
            worker_command(task.path, workspace.root),
            cwd=task.path, env=worker_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=stderr, start_new_session=True,
        )
    finally:
        stderr.close()


def stop_worker(process: subprocess.Popen, grace: float = 10.0) -> Optional[int]:
    """先温和取消（SIGTERM → 抛 Cancelled 并清理），超时再强杀；会阻塞，请在线程里调用。"""
    if process.poll() is not None:
        return process.returncode
    try:
        os.killpg(process.pid, signal.SIGTERM)  # 新会话：进程组 ID == pid，连带子进程一起取消
    except ProcessLookupError:
        return process.poll()
    except OSError:
        process.terminate()
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return process.returncode
        time.sleep(0.1)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    return process.poll()


def run_short(request: BaseRequest, workspace: Workspace, *, timeout: float = 180.0) -> dict[str, Any]:
    """同步跑一个一次性短任务（影像预检、环境自检），返回 ``result.json`` 的内容。

    失败不抛业务异常：返回里带 ``error``（标题/原因/怎么办）。仅在超时或 worker 异常退出时
    返回同样结构的错误字典，调用方统一处理即可。会阻塞，请在线程里调用。
    """
    scratch = workspace.tmp_dir / f"{request.operation}-{uuid.uuid4().hex[:8]}"
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        write_request(scratch / REQUEST_FILE, request)
        try:
            completed = subprocess.run(
                worker_command(scratch, workspace.root, ephemeral=True),
                cwd=scratch, env=worker_env(), stdin=subprocess.DEVNULL,
                capture_output=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return _error_result(request, UserMessage(
                "检查超时", f"超过 {int(timeout)} 秒仍未完成。", "稍后重试；若反复出现请导出诊断包联系技术支持。"))
        try:
            return json.loads((scratch / RESULT_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = completed.stderr.decode("utf-8", errors="ignore").strip()[-600:]
            return _error_result(request, UserMessage(
                "后台进程异常退出", "没有得到检查结果。", "请导出诊断包联系技术支持。", tail))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _error_result(request: BaseRequest, message: UserMessage) -> dict[str, Any]:
    return {"operation": request.operation, "ok": False, "exit_code": 1, "error": message.to_dict()}


class JobController:
    """本窗口里“唯一一个运行中的任务”的生命周期：加锁 → 启动 → 轮询事件/心跳 → 取消 → 收尾。

    不依赖任何界面库，界面只负责定时调用 ``poll()`` 并把结果画出来。
    """

    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.task: Optional[TaskDir] = None
        self.title = ""
        self.process: Optional[subprocess.Popen] = None
        self.cancel_requested = False
        self.started_at = 0.0
        self._lock: Optional[RunLock] = None
        self._tail: Optional[EventTail] = None
        self._last_heartbeat = 0.0
        self._finalized = True

    @property
    def active(self) -> bool:
        """有任务尚未收尾（正在运行，或已退出但还没调用 finalize）。"""
        return self.task is not None and not self._finalized

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, task: TaskDir, title: str) -> None:
        """获取运行锁并启动 worker；其他窗口正在运行任务时抛 ``WorkspaceBusy``。"""
        if self.active:
            raise WorkspaceError("本窗口已有任务在运行，请等它结束。")
        lock = self.workspace.acquire_lock(task.task_id, title)
        try:
            process = start_worker(task, self.workspace)
        except OSError:
            lock.release()
            raise
        self.task, self.title, self.process, self._lock = task, title, process, lock
        self._tail = EventTail(task.events_file)
        self.cancel_requested = False
        self.started_at = time.monotonic()
        self._last_heartbeat = self.started_at
        self._finalized = False

    def poll(self) -> list[dict[str, Any]]:
        """取走新事件，并按需刷新运行锁心跳。"""
        events = self._tail.poll() if self._tail else []
        now = time.monotonic()
        if self._lock is not None and now - self._last_heartbeat >= HEARTBEAT_SECONDS:
            self._lock.heartbeat()
            self._last_heartbeat = now
        return events

    def cancel(self) -> None:
        """取消当前任务；会阻塞到 worker 退出，请在线程里调用。"""
        self.cancel_requested = True
        if self.process is not None:
            stop_worker(self.process)

    def finalize(self) -> TaskRecord:
        """worker 退出后收尾：必要时补写最终状态、释放运行锁，返回最终记录。"""
        if self.task is None:
            raise WorkspaceError("没有可收尾的任务")
        record = self.task.load()
        if record.is_active:  # worker 没来得及写最终状态（被强杀或硬崩溃）
            if self.cancel_requested:
                record = self.task.update(state="cancelled", finished_at=now_iso(),
                                          error=TaskError(**explain(Cancelled()).to_dict()))
            else:
                code = self.process.returncode if self.process else None
                tail = self._stderr_tail()
                record = self.task.update(state="failed", finished_at=now_iso(), error=TaskError(
                    title="后台进程异常退出", reason=f"进程退出码 {code}，没有留下结果。",
                    hint="请在“诊断”页导出诊断包，把压缩包发给技术支持。", detail=tail))
        if self._lock is not None:
            self._lock.release()
            self._lock = None
        self._finalized = True
        return record

    def _stderr_tail(self, limit: int = 800) -> str:
        if self.task is None:
            return ""
        try:
            data = (self.workspace.logs_dir / f"{self.task.task_id}.stderr.log").read_bytes()
        except OSError:
            return ""
        return data[-limit:].decode("utf-8", errors="ignore").strip()
