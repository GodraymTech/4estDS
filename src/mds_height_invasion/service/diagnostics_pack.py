"""导出诊断包：把远程排障需要的信息打成一个 zip，交给技术支持即可。

包内容（均为文本，体积小）：版本与系统信息、环境巡检结果、近期任务的 task.json / request.json /
config.yaml / result.json、事件流与日志的尾部。不包含影像与成果数据。
"""
from __future__ import annotations

import json
import platform
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .paths import to_display
from .tasks import TaskDir, TaskStore
from .workspace import Workspace

_TAIL_BYTES = 2 * 1024 * 1024
_RECENT_TASKS = 3


def _tail(path: Path, limit: int = _TAIL_BYTES) -> Optional[bytes]:
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > limit:
                stream.seek(size - limit)
            return stream.read()
    except OSError:
        return None


def _add_file(bundle: zipfile.ZipFile, source: Path, arcname: str, *, tail: bool = False) -> None:
    data = _tail(source) if tail else None
    if data is None:
        try:
            data = source.read_bytes()
        except OSError:
            return
    bundle.writestr(arcname, data)


def export_diagnostics(workspace: Workspace, *, app_version: str, task: Optional[TaskDir] = None,
                       environment: Optional[dict[str, Any]] = None) -> Path:
    """生成诊断包并返回其路径（位于工作区的“诊断包”目录）。"""
    workspace.packs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = workspace.packs_dir / f"诊断包_{stamp}.zip"

    store = TaskStore(workspace.tasks_dir)
    if task is not None:
        selected = [task]
    else:
        selected = [item for item, _ in store.list_tasks()[:_RECENT_TASKS]]

    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "app_version": app_version,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "workspace": to_display(workspace.root),
        "tasks": [item.task_id for item in selected],
    }
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        if environment is not None:
            bundle.writestr("environment.json", json.dumps(environment, ensure_ascii=False, indent=2, default=str))
        _add_file(bundle, workspace.settings_path, "workspace.json")
        _add_file(bundle, workspace.logs_dir / "app.log", "logs/app.log", tail=True)
        for item in selected:
            base = f"tasks/{item.task_id}"
            for name in ("task.json", "request.json", "config.yaml", "result.json"):
                _add_file(bundle, item.path / name, f"{base}/{name}")
            _add_file(bundle, item.events_file, f"{base}/events.jsonl", tail=True)
            _add_file(bundle, workspace.logs_dir / f"{item.task_id}.log", f"logs/{item.task_id}.log", tail=True)
            _add_file(bundle, workspace.logs_dir / f"{item.task_id}.stderr.log",
                      f"logs/{item.task_id}.stderr.log", tail=True)
    return target
