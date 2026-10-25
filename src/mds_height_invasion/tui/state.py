"""TUI 运行时全局共享状态。"""
from __future__ import annotations

from typing import Any, Optional

from ..service.jobs import JobController
from ..service.workspace import Workspace


class AppState:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.job = JobController(workspace)
        self.env_snapshot: Optional[dict[str, Any]] = None
        self.env_assessment: Optional[dict[str, Any]] = None
        self.active_scheme: Optional[str] = None
