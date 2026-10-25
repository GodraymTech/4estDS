"""mds-HI 交互式 TUI 前端主程序入口 (MhiApp)。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Footer, Header, Static

from .. import __system_name__, __system_short__, __version__
from ..service.paths import to_native
from ..service.workspace import Workspace, last_workspace, remember_workspace
from .modals import ConfirmModal
from .screens import DiagnosticsScreen, FirstRunScreen, HistoryScreen, HomeScreen, PresetsScreen, SettingsScreen
from .state import AppState
from .theme import THEMES


class MhiApp(App):
    """mds-HI 终端图形交互应用。"""

    TITLE = f"{__system_short__} 红树林智能监测系统"
    SUB_TITLE = f"v{__version__}"
    CSS_PATH = "app.tcss"

    BINDINGS = [
        Binding("ctrl+q", "quit_app", "退出系统", show=True),
        Binding("f1", "help_info", "使用帮助", show=True),
        Binding("ctrl+h", "goto_home", "返回首页", show=True),
    ]

    def __init__(self, workspace_path: Optional[str | Path] = None, **kwargs):
        super().__init__(**kwargs)
        self.init_ws_path = Path(workspace_path) if workspace_path else None
        self.state: Optional[AppState] = None

    def on_mount(self) -> None:
        # 1. 注册主题
        for th in THEMES:
            self.register_theme(th)

        # 2. 定位工作区
        target_ws: Optional[Workspace] = None
        if self.init_ws_path:
            target_ws = Workspace.init(self.init_ws_path)
            remember_workspace(target_ws.root)
        else:
            lw = last_workspace()
            if lw and Workspace.is_workspace(lw):
                target_ws = Workspace.open(lw)

        if target_ws:
            self.state = AppState(target_ws)
            sett = target_ws.load_settings()
            self.theme = sett.theme if sett.theme in ("mangrove-dark", "mangrove-light") else "mangrove-dark"
            self.push_screen(HomeScreen())
        else:
            # 首次启动：使用临时工作区过渡，引导配置
            tmp_root = Path.home() / ".mhi_temp_ws"
            tmp_root.mkdir(parents=True, exist_ok=True)
            temp_ws = Workspace.init(tmp_root)
            self.state = AppState(temp_ws)
            self.theme = "mangrove-dark"
            self.push_screen(FirstRunScreen())

    def action_goto_home(self) -> None:
        while len(self.screen_stack) > 1:
            self.pop_screen()

    def action_quit_app(self) -> None:
        if self.state and self.state.job.running:
            def on_confirm(yes: bool) -> None:
                if yes:
                    self.state.job.cancel()
                    self.exit(0)
            self.push_screen(ConfirmModal("强行退出确认", "当前后台有正在计算的任务，退出将中断解译，确认退出？"), on_confirm)
        else:
            self.exit(0)

    def action_help_info(self) -> None:
        from .modals import MessageModal
        self.push_screen(MessageModal(
            "系统快捷键与操作指南",
            "• 使用 Tab / Shift+Tab 在输入框与按钮间跳转焦点\n"
            "• 回车键 (Enter) 激活按钮或卡片\n"
            "• Ctrl+H 随时返回主工作台\n"
            "• Ctrl+Q 安全退出系统\n"
            "• 影像文件与目录支持直接从 Windows 资源管理器复制路径并粘贴\n"
            "• 如需技术支持排障，可在‘环境巡检’页一键生成诊断包。"
        ))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mhi",
        description=f"{__system_name__} ({__system_short__}) 终端可视化交互前端",
    )
    parser.add_argument(
        "--workspace", "-w",
        default=None,
        help="指定打开的本地工作区目录 (未指定则自动恢复上次使用的工作区)",
    )
    parser.add_argument(
        "--version", "-v",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    args = parser.parse_args(argv)

    ws_path = to_native(args.workspace) if args.workspace else None
    app = MhiApp(workspace_path=ws_path)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
