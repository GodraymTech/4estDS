"""TUI 运行时全局共享状态。"""
from __future__ import annotations

from typing import Any, Optional

from ..service.jobs import JobController, run_short
from ..service.requests import InfoRequest
from ..service.workspace import Workspace, WorkspaceError


class AppState:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.job = JobController(workspace)
        # 环境自检结果：{"snapshot": {...}, "assessment": {...}}；与预检、诊断包使用同一结构
        self.env: Optional[dict[str, Any]] = None
        self.active_scheme: Optional[str] = None

    def set_workspace(self, workspace: Workspace) -> None:
        """切换工作区；任务控制器（运行锁、日志位置）必须跟着换，否则日志与运行锁会留在旧工作区。"""
        if self.job.active:
            raise WorkspaceError("当前有任务正在运行，请等它结束或取消后再切换工作区。")
        self.workspace = workspace
        self.job = JobController(workspace)
        self.env = None

    @property
    def model_dir(self) -> Optional[str]:
        """工作区设置里的模型目录；未设置则为 None（使用配置里的默认位置）。"""
        try:
            return self.workspace.load_settings().model_dir or None
        except WorkspaceError:
            return None

    def collect_environment(self) -> dict[str, Any]:
        """在 worker 子进程里做环境自检并缓存结果（界面进程不加载 torch）；会阻塞，请在线程里调用。

        返回 ``run_short`` 的原始结果；自检成功（含“被阻断”结论）时 ``payload`` 里有 snapshot / assessment。
        """
        result = run_short(InfoRequest(workspace=str(self.workspace.root), model_dir=self.model_dir), self.workspace)
        payload = result.get("payload")
        if isinstance(payload, dict) and "assessment" in payload:
            self.env = payload
        return result
