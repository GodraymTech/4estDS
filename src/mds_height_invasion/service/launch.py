"""把“用户填好的草稿请求”变成一个可运行的任务目录：创建、续跑、重新运行。

* 生效配置（档位 + 灵敏度 + 高级参数 + 绝对化权重）落盘为任务目录里的 ``config.yaml``；
* 请求改为引用该配置（``frozen_with_config``），于是 ``request.json`` + ``config.yaml``
  就是完整、可复现的运行说明，等效命令也只需要 ``-c config.yaml``；
* 与界面无关，可以直接单测。
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Literal, Optional

from ..config import MhiAppConfig, load_config
from .cli_command import build_cli_command
from .presets import PROFILES, SENSITIVITIES, operation_label
from .requests import BaseRequest
from .tasks import TaskDir, TaskRecord, TaskStore, atomic_write_json, now_iso, read_request, write_request
from .tuning import apply_overrides, build_effective_config, summarize_config, write_config_file

_TUNABLE = ("infer", "invasion", "assess", "batch")


def effective_config(draft: BaseRequest, advanced: Optional[dict[str, Any]] = None,
                     base: Optional[MhiAppConfig] = None) -> MhiAppConfig:
    """草稿请求 → 本次任务实际使用的配置（高级参数覆盖在档位/灵敏度之上）。"""
    config = build_effective_config(base or load_config(draft.config_file), draft)
    clean = {key: value for key, value in (advanced or {}).items() if value is not None}
    return apply_overrides(config, clean) if clean else config


def task_params(draft: BaseRequest, config: Optional[MhiAppConfig],
                extra: Optional[list[tuple[str, str]]] = None) -> list[tuple[str, str]]:
    """写进 task.json 的可读参数摘要。"""
    params: list[tuple[str, str]] = list(extra or [])
    profile = getattr(draft, "profile", None)
    sensitivity = getattr(draft, "sensitivity", None)
    if profile:
        params.append(("速度档位", PROFILES[profile].label))
    if sensitivity:
        params.append(("识别灵敏度", SENSITIVITIES[sensitivity].label))
    if config is not None:
        params.extend(summarize_config(config, draft.operation,
                                      check_invasion=bool(getattr(draft, "check_invasion", False))))
    return params


def prepare_task(store: TaskStore, draft: BaseRequest, *, name: str, title: str, app_version: str,
                 advanced: Optional[dict[str, Any]] = None,
                 extra_params: Optional[list[tuple[str, str]]] = None,
                 operator: str = "") -> tuple[TaskDir, TaskRecord]:
    """创建任务目录并写入 request.json / task.json（状态 queued），返回任务句柄与记录。"""
    task = store.allocate(draft.operation, name)
    try:
        updates: dict[str, Any] = {}
        if "output" in type(draft).model_fields:
            updates["output"] = str(task.output_dir)
        request = draft.model_copy(update=updates)
        config: Optional[MhiAppConfig] = None
        config_path: Optional[str] = None
        if draft.operation in _TUNABLE:
            config = effective_config(draft, advanced)
            write_config_file(config, task.config_file)
            config_path = str(task.config_file)
            request = request.frozen_with_config(config_path)
        command = build_cli_command(request, config_path=config_path)
        record = store.initialize(
            task, request, title=title, params=task_params(draft, config, extra_params),
            cli=command, app_version=app_version, operator=operator,
        )
    except BaseException:
        shutil.rmtree(task.path, ignore_errors=True)  # 失败时不留下半成品目录
        raise
    return task, record


def prepare_resume(task: TaskDir, mode: Literal["resume", "retry_failed"] = "resume") -> TaskRecord:
    """批处理任务：在原任务目录里续跑（--resume）或只重试失败项（--retry-failed）。"""
    record = task.load()
    if record.operation != "batch":
        raise ValueError("只有批量处理任务支持继续")
    request = read_request(task.request_file).model_copy(
        update={"resume": mode == "resume", "retry_failed": mode == "retry_failed", "force": False},
    )
    write_request(task.request_file, request)
    config = str(task.config_file) if task.config_file.exists() else None
    return task.update(
        state="queued", finished_at=None, error=None, result=None, request=request.to_payload(),
        cli=build_cli_command(request, config_path=config),
    )


def prepare_rerun(store: TaskStore, source: TaskDir, *, app_version: str) -> tuple[TaskDir, TaskRecord]:
    """用同样的参数在一个全新的任务目录里重新运行（原目录保持不动）。"""
    old = source.load()
    request = read_request(source.request_file)
    suffix = old.title.split(" · ", 1)[-1] if " · " in old.title else old.task_id
    task = store.allocate(old.operation, suffix)
    try:
        updates: dict[str, Any] = {}
        if "output" in type(request).model_fields:
            updates["output"] = str(task.output_dir)
        for flag in ("resume", "retry_failed", "force"):
            if flag in type(request).model_fields:
                updates[flag] = False
        config_path: Optional[str] = None
        if source.config_file.exists():
            shutil.copy2(source.config_file, task.config_file)
            config_path = str(task.config_file)
            updates["config_file"] = config_path
        request = request.model_copy(update=updates)
        record = store.initialize(
            task, request, title=old.title, params=[(label, value) for label, value in old.params],
            cli=build_cli_command(request, config_path=config_path), app_version=app_version,
        )
    except BaseException:
        shutil.rmtree(task.path, ignore_errors=True)
        raise
    return task, record


def task_name_for(draft: BaseRequest) -> str:
    """用于任务目录命名的短名称：取主要输入的文件/文件夹名。"""
    for field in ("image", "input_dir", "source", "baseline", "predictions"):
        value = getattr(draft, field, None)
        if value:
            path = Path(value)
            return path.stem if path.suffix else path.name or "任务"
    return operation_label(draft.operation)
