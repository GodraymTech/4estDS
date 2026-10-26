"""mds-HI 交互式 TUI 前端主程序入口 (MhiApp)。"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path
from typing import Optional

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Footer, Header, Static

from .. import __system_name__, __system_short__, __version__
from ..service.paths import to_display, to_native
from ..service.workspace import Workspace, WorkspaceError, last_workspace, remember_workspace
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
        Binding("q", "quit_app", "退出系统", show=True),
        Binding("ctrl+q", "quit_app", "退出系统", show=False),
        Binding("escape", "handle_escape", "返回/退出", show=True),
        Binding("f1", "help_info", "使用帮助", show=True),
        Binding("ctrl+h", "goto_home", "返回首页", show=True),
    ]

    def __init__(self, workspace_path: Optional[str | Path] = None, **kwargs):
        super().__init__(**kwargs)
        self.init_ws_path = Path(workspace_path) if workspace_path else None
        self.state: Optional[AppState] = None
        self._env_checking = False

    def on_mount(self) -> None:
        # 1. 注册主题
        for th in THEMES:
            self.register_theme(th)

        # 2. 定位工作区
        if self.init_ws_path:
            # 命令行显式指定工作区：直接初始化并进入主工作台；无法使用时回到工作区选择页
            try:
                target_ws = Workspace.init(self.init_ws_path)
            except WorkspaceError as exc:
                self._show_first_run(to_display(self.init_ws_path))
                self.notify(str(exc), title="无法使用指定的工作区", severity="error", timeout=15)
                return
            remember_workspace(target_ws.root)
            self.state = AppState(target_ws)
            sett = target_ws.load_settings()
            self.theme = sett.theme if sett.theme in ("mangrove-dark", "mangrove-light") else "mangrove-dark"
            self.push_screen(HomeScreen())
        else:
            # 启动时显式要求用户确认或设置工作区路径
            lw = last_workspace()
            self._show_first_run(to_display(lw) if lw else None)

    def _show_first_run(self, default_ws: Optional[str]) -> None:
        # 工作区确认前界面需要一个占位的状态对象；确认后由 set_workspace 换成真正的工作区
        tmp_root = Path.home() / ".mhi_temp_ws"
        self.state = AppState(Workspace.init(tmp_root))
        self.theme = "mangrove-dark"
        self.push_screen(FirstRunScreen(default_ws=default_ws))

    def refresh_environment(self) -> None:
        """后台刷新环境自检结果（守护线程，不阻塞界面，也不拖慢退出）；已有一次在跑则忽略。"""
        state = self.state
        if state is None or self._env_checking:
            return
        self._env_checking = True

        def _run() -> None:
            try:
                state.collect_environment()
            except Exception:  # noqa: BLE001  自检失败只是缺少预检信息，不影响主流程
                pass
            finally:
                self._env_checking = False

        threading.Thread(target=_run, name="env-check", daemon=True).start()

    def action_goto_home(self) -> None:
        if isinstance(self.screen, HomeScreen):
            return
        while len(self.screen_stack) > 1 and not isinstance(self.screen, HomeScreen):
            self.pop_screen()
        if not isinstance(self.screen, HomeScreen):
            self.push_screen(HomeScreen())

    def action_handle_escape(self) -> None:
        if isinstance(self.screen, HomeScreen):
            self.action_quit_app()
        elif len(self.screen_stack) > 1:
            self.pop_screen()
            if not isinstance(self.screen, HomeScreen) and len(self.screen_stack) <= 1:
                self.push_screen(HomeScreen())
        else:
            self.action_quit_app()

    def action_quit_app(self) -> None:
        if self.state and self.state.job.running:
            def on_confirm_abort(yes: bool) -> None:
                if yes:
                    self.state.job.cancel()
                    self.exit(0)
            self.push_screen(ConfirmModal("强行退出确认", "当前后台有正在计算的任务，退出将中断解译，确认退出？"), on_confirm_abort)
        else:
            def on_confirm_quit(yes: bool) -> None:
                if yes:
                    self.exit(0)
            self.push_screen(ConfirmModal("退出确认", "确定要退出 mds-HI 红树林智能监测系统吗？"), on_confirm_quit)

    def action_help_info(self) -> None:
        from .modals import MessageModal
        self.push_screen(MessageModal(
            "系统快捷键与操作指南",
            "• 使用 Tab / Shift+Tab 在输入框与按钮间跳转焦点\n"
            "• 回车键 (Enter) 激活按钮或卡片\n"
            "• Esc 随时退回上一页 / 关闭弹窗 (在首页时触发退出确认)\n"
            "• q 或 Ctrl+Q 安全退出系统\n"
            "• Ctrl+H 随时返回主工作台\n"
            "• 影像文件与目录支持在浏览窗口中直接双击选择，亦可直接复制粘贴本地路径\n"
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
