"""worker 子进程入口。

用法::

    python -m mds_height_invasion.service.worker <任务目录> --workspace <工作区> [--ephemeral]

职责：读取 ``request.json`` → 配置日志 → ``execute()`` → 写 ``result.json`` / ``task.json`` / ``events.jsonl``。

* 收到 SIGTERM / SIGINT / SIGHUP 时抛出 ``Cancelled``（BaseException），
  让 ``finally`` 与上下文管理器完成清理后再退出；
* 内置父进程存活监视：界面进程被强关时自行取消，实现“任务绑定窗口”；
* 日志只写文件（不占用 stderr，避免花屏），INFO 以上同时转成事件交给界面；
* ``--ephemeral`` 用于预检、环境自检等一次性短任务：不维护 ``task.json``，失败时把错误写进 ``result.json``。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from ..progress import Cancelled
from .errors import explain
from .events import EventWriter, JsonlReporter, loguru_sink
from .tasks import TaskDir, TaskError, atomic_write_json, now_iso, read_request

_cancel_requested = False


def _install_signal_handlers() -> None:
    def _handler(signum, frame):  # noqa: ARG001
        global _cancel_requested
        if _cancel_requested:  # 清理期间的重复信号不再打断
            return
        _cancel_requested = True
        raise Cancelled()

    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None:
            signal.signal(number, _handler)


def _watch_parent(original_ppid: int) -> None:
    """父进程消失（界面被强关）时，向自己发 SIGTERM 触发正常的取消流程。"""

    def _loop() -> None:
        while True:
            time.sleep(1.0)
            if os.getppid() != original_ppid:
                os.kill(os.getpid(), signal.SIGTERM)
                return

    threading.Thread(target=_loop, name="parent-watchdog", daemon=True).start()


def _peek_operation(task: TaskDir) -> str:
    """尽力从 request.json 的信封里取操作名（请求本身解析失败时也能给出正确的操作名）。"""
    try:
        return str(json.loads(task.request_file.read_text(encoding="utf-8")).get("operation") or "unknown")
    except (OSError, ValueError, AttributeError):
        return "unknown"


def _summary_of(result) -> dict[str, Any]:
    return {
        "operation": result.operation,
        "ok": result.ok,
        "exit_code": result.exit_code,
        "qc_status": result.qc_status,
        "highlights": result.highlights,
    }


def run_task(task: TaskDir, workspace: Optional[Path], *, ephemeral: bool = False) -> int:
    """在当前进程里完整执行一个任务目录；返回进程退出码。"""
    writer = EventWriter(task.events_file)
    _install_signal_handlers()
    _watch_parent(os.getppid())

    task_id = task.task_id
    log_file = (workspace / "日志" / f"{task_id}.log") if workspace else (task.path / "worker.log")

    # 必须先配置日志、再导入流水线：流水线模块导入期会隐式初始化日志，
    # 否则会在当前目录凭空创建 ./logs。
    from ..log import setup_logger
    setup_logger(log_level="INFO", run_id=task_id, console=False, log_file=log_file)
    from loguru import logger
    sink_id = logger.add(loguru_sink(writer), level="INFO", format="{message}")

    if not ephemeral:
        previous = task.load()
        task.update(state="running", pid=os.getpid(), started_at=now_iso(), finished_at=None,
                    attempts=previous.attempts + 1, error=None, result=None)
    writer.emit("state", state="running")

    state, exit_code = "failed", 1
    summary: Optional[dict[str, Any]] = None
    error: Optional[TaskError] = None
    result_json: Optional[dict[str, Any]] = None
    try:
        request = read_request(task.request_file)
        from .runner import execute

        result = execute(request, run_id=task_id, reporter=JsonlReporter(writer))
        result_json = result.to_json()
        state, exit_code = "succeeded", 0
        summary = _summary_of(result)
    except (Cancelled, KeyboardInterrupt) as exc:
        state, exit_code = "cancelled", 143
        error = TaskError(**explain(Cancelled() if isinstance(exc, KeyboardInterrupt) else exc).to_dict())
        logger.warning("任务已取消")
    except Exception as exc:  # noqa: BLE001  任何业务异常都要落盘成可读的错误说明
        logger.exception("任务失败: {}", exc)
        error = TaskError(**explain(exc).to_dict())
    finally:
        try:
            if result_json is None and ephemeral:
                result_json = {"operation": _peek_operation(task), "ok": False, "exit_code": exit_code,
                               "error": error.model_dump() if error else None}
            if result_json is not None:
                atomic_write_json(task.result_file, result_json)
            if not ephemeral:
                task.update(state=state, finished_at=now_iso(), result=summary, error=error)
            writer.emit("final", state=state, ok=bool(summary and summary.get("ok")))
        finally:
            logger.remove(sink_id)
            writer.close()
    return exit_code


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="mhi-worker", description="mds-HI 后台任务进程（由界面启动，请勿手动运行）")
    parser.add_argument("task_dir", help="任务目录（内含 request.json）")
    parser.add_argument("--workspace", default=None, help="工作区目录（用于存放日志）")
    parser.add_argument("--ephemeral", action="store_true", help="一次性短任务：不维护 task.json")
    args = parser.parse_args(argv)
    workspace = Path(args.workspace) if args.workspace else None
    return run_task(TaskDir(args.task_dir), workspace, ephemeral=args.ephemeral)


if __name__ == "__main__":
    sys.exit(main())
