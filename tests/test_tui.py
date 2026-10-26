"""Textual Pilot 自动化无头回归测试：界面初始化、导航切屏与向导流程。"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from mds_height_invasion.service.paths import to_display
from mds_height_invasion.service.workspace import Workspace
from mds_height_invasion.tui.app import MhiApp
from mds_height_invasion.tui.modals import ConfirmModal, MessageModal, PathPickerModal
from mds_height_invasion.tui.screens import DiagnosticsScreen, FirstRunScreen, HistoryScreen, HomeScreen, PresetsScreen, SettingsScreen, WizardScreen
from mds_height_invasion.tui.widgets import PathField


def test_tui_first_run_explicit_prompt(tmp_path, monkeypatch):
    """验证不带 -w 启动时，必须先显式要求用户确认或设置工作区路径。"""
    monkeypatch.setenv("MHI_CONFIG_DIR", str(tmp_path / "cfg"))

    async def run_app():
        app = MhiApp()
        async with app.run_test(headless=True) as pilot:
            # 必须显式停留在 FirstRunScreen
            assert isinstance(app.screen, FirstRunScreen)
            field = app.screen.query_one("#first-run-ws", PathField)
            assert field is not None

            # 设置一个合法的工作区并点击进入系统
            user_ws = tmp_path / "my_custom_workspace"
            field.value = str(user_ws)
            await pilot.click("#btn-init-ws")
            await pilot.pause()

            # 确认成功进入 HomeScreen，且顶部显示该工作区
            assert isinstance(app.screen, HomeScreen)
            header_sub = app.screen.query_one("#header-sub").render().plain
            assert to_display(user_ws) in header_sub

    asyncio.run(run_app())


def test_tui_first_run_or_workspace_load(tmp_path, monkeypatch):
    monkeypatch.setenv("MHI_CONFIG_DIR", str(tmp_path / "cfg"))
    ws_path = tmp_path / "test_workspace"
    ws = Workspace.init(ws_path)

    async def run_app():
        app = MhiApp(workspace_path=str(ws_path))
        async with app.run_test(headless=True) as pilot:
            # 确认进入了 HomeScreen
            assert isinstance(app.screen, HomeScreen)
            assert "红树林智能监测" in app.screen.query_one("#header-title").render().plain

            # 测试帮助快捷键与 Esc 关闭
            await pilot.press("f1")
            await pilot.pause()
            assert isinstance(app.screen, MessageModal)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

            # 测试进入向导
            app.push_screen(WizardScreen("assess"))
            await pilot.pause()
            assert isinstance(app.screen, WizardScreen)
            assert "综合评估" in app.screen.query_one("#header-title").render().plain

            # 未填参数点下一步应该弹窗拦截
            await pilot.click("#btn-next")
            await pilot.pause()
            assert isinstance(app.screen, MessageModal)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, WizardScreen)

            # 填充演示样例后可进入下一步
            await pilot.click("#btn-sample")
            await pilot.pause()
            if isinstance(app.screen, MessageModal):
                await pilot.press("escape")
                await pilot.pause()

            # 点击下一步进入第 2 步
            await pilot.click("#btn-next")
            await pilot.pause()
            assert app.screen.current_step == 2

            # 返回第 1 步
            await pilot.click("#btn-prev")
            await pilot.pause()
            assert app.screen.current_step == 1

            # 取消返回 Home
            await pilot.click("#btn-cancel")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run_app())


def test_tui_subscreens_and_workspace_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("MHI_CONFIG_DIR", str(tmp_path / "cfg"))
    ws = Workspace.init(tmp_path / "ws1")

    async def run_subscreens():
        app = MhiApp(workspace_path=str(ws.root))
        async with app.run_test(headless=True) as pilot:
            # 进入设置
            app.push_screen(SettingsScreen())
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen)

            # 切换工作区路径到 ws2
            new_ws_path = tmp_path / "ws2"
            ws_field = app.screen.query_one("#setting-workspace-dir", PathField)
            ws_field.value = str(new_ws_path)

            # 保存设置
            await pilot.click("#btn-save-settings")
            await pilot.pause()
            if isinstance(app.screen, MessageModal):
                await pilot.press("escape")
                await pilot.pause()

            # 返回 HomeScreen，验证顶部工作区信息实时刷新
            await pilot.click("#btn-back")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)
            header_sub = app.screen.query_one("#header-sub").render().plain
            assert to_display(new_ws_path) in header_sub

            # 测试首页按 q 退出弹窗
            await pilot.press("q")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmModal)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run_subscreens())


def test_tui_all_ten_operations_flow(tmp_path, monkeypatch):
    """全量回归测试：依次打开全部 10 项操作向导，验证表单可见性、样例填充、预检、确认及启动运行。"""
    from mds_height_invasion.tui.screens import RunningScreen, ResultScreen

    monkeypatch.setenv("MHI_CONFIG_DIR", str(tmp_path / "cfg"))
    ws = Workspace.init(tmp_path / "ws")
    app = MhiApp(workspace_path=str(ws.root))

    ops_to_test = [
        "assess", "infer", "invasion", "batch", "qc",
        "package", "summarize", "compare", "evaluate", "inspect"
    ]

    async def run_wizards():
        async with app.run_test(size=(120, 36), headless=True) as pilot:
            for op in ops_to_test:
                wiz = WizardScreen(op)
                app.push_screen(wiz)
                await pilot.pause()

                assert isinstance(app.screen, WizardScreen)
                step_bar = wiz.query_one("#step-bar")
                wiz_body = wiz.query_one("#wizard-body")
                step_container = wiz.query_one("#step-container")

                # 1. 验证向导布局高度与输入项正常可见，绝无挤扁
                assert step_bar.size.height == 2 or step_bar.region.height == 3
                assert wiz_body.size.height > 15
                assert len(step_container.children) > 0

                # 2. 填入演示样例并推进向导
                wiz.handle_fill_sample()
                await pilot.pause()
                if isinstance(app.screen, MessageModal):
                    await pilot.press("escape")
                    await pilot.pause()

                step_count = len(wiz.steps)
                tries = 0
                while wiz.current_step < step_count and tries < 10:
                    tries += 1
                    cur = wiz.current_step
                    wiz.handle_next()
                    await pilot.pause()
                    if isinstance(app.screen, MessageModal):
                        title = app.screen.query_one(".modal-title").render().plain
                        await pilot.press("escape")
                        await pilot.pause()
                        raise AssertionError(f"[{op}] Blocked at step {cur} by Modal: {title}")

                # 3. 验证最终确认与任务生成
                assert wiz.current_step == step_count
                assert wiz.prepared_task is not None

                # 4. 启动执行进入 RunningScreen
                wiz.handle_next()
                await pilot.pause()
                assert isinstance(app.screen, RunningScreen)

                await asyncio.sleep(0.3)
                await pilot.pause()

                # 5. 取消任务并等待平滑过渡到 ResultScreen
                app.state.job.cancel()
                for _ in range(20):
                    await asyncio.sleep(0.1)
                    await pilot.pause()
                    if isinstance(app.screen, ResultScreen):
                        break

                assert isinstance(app.screen, ResultScreen)

                # 6. 安全返回主页，无黑屏与堆栈泄露
                app.screen.action_go_back()
                await pilot.pause()
                assert isinstance(app.screen, HomeScreen)

    asyncio.run(run_wizards())

