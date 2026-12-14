"""任务目录与 ``task.json``：历史记录的唯一事实源（不使用数据库）。

一个任务一个目录::

    成果/<时间>_<操作>_<名称>/
      task.json      任务记录（状态、参数快照、结果摘要、错误说明）
      request.json   提交给 worker 的请求
      config.yaml    本次任务实际使用的生效配置（可直接给 ``mhi-cli -c`` 复现）
      events.jsonl   进度与日志事件流
      result.json    worker 写出的最终结果
      output/        交给流水线的输出目录（保持“只有成果”，不放任何元数据）
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from .paths import sanitize_name
from .presets import operation_label
from .requests import BaseRequest, parse_request
from .workspace import worker_alive

TASK_FILE = "task.json"
REQUEST_FILE = "request.json"
CONFIG_FILE = "config.yaml"
RESULT_FILE = "result.json"
EVENTS_FILE = "events.jsonl"
OUTPUT_DIR = "output"

ACTIVE_STATES = ("queued", "running")
FINAL_STATES = ("succeeded", "failed", "cancelled", "interrupted")
STATE_LABELS = {
    "queued": "排队中",
    "running": "运行中",
    "succeeded": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
    "interrupted": "已中断",
}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def atomic_write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)


def atomic_write_json(path: str | Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def write_request(path: str | Path, request: BaseRequest) -> None:
    """请求以“操作名 + 载荷”的信封落盘，worker 据此还原具体的请求类型。"""
    atomic_write_json(path, {"operation": request.operation, "request": request.to_payload()})


def read_request(path: str | Path) -> BaseRequest:
    envelope = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_request(envelope["operation"], envelope["request"])


class TaskError(BaseModel):
    title: str
    reason: str = ""
    hint: str = ""
    detail: str = ""


class TaskRecord(BaseModel):
    schema_version: int = 1
    task_id: str
    operation: str
    title: str
    state: str = "queued"
    created_at: str = Field(default_factory=now_iso)
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    pid: Optional[int] = None
    attempts: int = 0
    params: list[list[str]] = Field(default_factory=list)
    request: dict[str, Any] = Field(default_factory=dict)
    result: Optional[dict[str, Any]] = None
    error: Optional[TaskError] = None
    output_dir: str = OUTPUT_DIR
    cli: Optional[str] = None
    app_version: str = ""
    operator: str = ""

    @property
    def state_label(self) -> str:
        return STATE_LABELS.get(self.state, self.state)

    @property
    def is_active(self) -> bool:
        return self.state in ACTIVE_STATES


class TaskDir:
    """单个任务目录的读写句柄。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @property
    def task_id(self) -> str:
        return self.path.name

    @property
    def task_file(self) -> Path:
        return self.path / TASK_FILE

    @property
    def request_file(self) -> Path:
        return self.path / REQUEST_FILE

    @property
    def config_file(self) -> Path:
        return self.path / CONFIG_FILE

    @property
    def events_file(self) -> Path:
        return self.path / EVENTS_FILE

    @property
    def result_file(self) -> Path:
        return self.path / RESULT_FILE

    @property
    def output_dir(self) -> Path:
        return self.path / OUTPUT_DIR

    def load(self) -> TaskRecord:
        return TaskRecord.model_validate_json(self.task_file.read_text(encoding="utf-8"))

    def save(self, record: TaskRecord) -> None:
        atomic_write_text(self.task_file, record.model_dump_json(indent=2))

    def update(self, **fields: Any) -> TaskRecord:
        record = self.load()
        for key, value in fields.items():
            setattr(record, key, value)
        self.save(record)
        return record

    def read_result(self) -> Optional[dict[str, Any]]:
        try:
            return json.loads(self.result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


class TaskStore:
    def __init__(self, tasks_dir: str | Path):
        self.tasks_dir = Path(tasks_dir)

    def allocate(self, operation: str, name: str) -> TaskDir:
        """创建一个全新的任务目录（含空的 output/），名称保证唯一。"""
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = f"{stamp}_{operation_label(operation)}_{sanitize_name(name)}"
        candidate, index = self.tasks_dir / base, 2
        while True:
            try:
                candidate.mkdir(exist_ok=False)
                break
            except FileExistsError:
                candidate = self.tasks_dir / f"{base}-{index}"
                index += 1
        (candidate / OUTPUT_DIR).mkdir()
        return TaskDir(candidate)

    def initialize(self, task: TaskDir, request: BaseRequest, *, title: str,
                   params: list[tuple[str, str]], cli: Optional[str], app_version: str,
                   operator: str = "") -> TaskRecord:
        """写入 request.json 与初始 task.json（状态 queued）。"""
        payload = request.to_payload()
        write_request(task.request_file, request)
        record = TaskRecord(
            task_id=task.task_id, operation=request.operation, title=title,
            params=[[label, value] for label, value in params],
            request=payload, cli=cli, app_version=app_version, operator=operator,
        )
        task.save(record)
        return record

    def list_tasks(self) -> list[tuple[TaskDir, TaskRecord]]:
        """全部任务（最新在前）；损坏或缺少 task.json 的目录会被跳过。"""
        items: list[tuple[TaskDir, TaskRecord]] = []
        if not self.tasks_dir.is_dir():
            return items
        for entry in self.tasks_dir.iterdir():
            if not entry.is_dir():
                continue
            task = TaskDir(entry)
            try:
                items.append((task, task.load()))
            except (OSError, ValueError):
                continue
        items.sort(key=lambda pair: (pair[1].created_at, pair[0].task_id), reverse=True)
        return items

    def recover_interrupted(self) -> list[str]:
        """把“看起来在运行、其实进程已不在”的任务标记为已中断；返回被标记的任务 ID。"""
        recovered: list[str] = []
        for task, record in self.list_tasks():
            if not record.is_active or worker_alive(record.pid):
                continue
            task.update(
                state="interrupted", finished_at=now_iso(),
                error=TaskError(
                    title="任务被中断",
                    reason="窗口被关闭或程序异常退出，任务没有完成。",
                    hint="批量处理可在历史任务里选择“继续”；其他任务请重新运行。",
                ),
            )
            recovered.append(task.task_id)
        return recovered
