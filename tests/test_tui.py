"""Textual Pilot 自动化无头回归测试：界面初始化、导航切屏与向导流程。"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from mds_height_invasion.service.workspace import Workspace
from mds_height_invasion.tui.app import MhiApp
from mds_height_invasion.tui.screens import DiagnosticsScreen, HistoryScreen, HomeScreen, PresetsScreen, SettingsScreen, WizardScreen


def test_tui_first_run_or_workspace_load(tmp_path):
    ws_path = tmp_path / "test_workspace"
    ws = Workspace.init(ws_path)

    async def run_app():
        app = MhiApp(workspace_path=str(ws_path))
        async with app.run_test(headless=True) as pilot:
            # 确认进入了 HomeScreen
            assert isinstance(app.screen, HomeScreen)
            assert "红树林智能监测" in app.screen.query_one("#header-title").render().plain

            # 测试导航跳转
            from mds_height_invasion.tui.modals import MessageModal
            await pilot.press("f1")
            await pilot.pause()
            assert isinstance(app.screen, MessageModal)
            await pilot.click("#btn-ok")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

            # 测试进入向导
            app.push_screen(WizardScreen("assess"))
            await pilot.pause()
            assert isinstance(app.screen, WizardScreen)
            assert "综合评估" in app.screen.query_one("#header-title").render().plain

            # 点击下一步
            await pilot.click("#btn-next")
            await pilot.pause()
            assert app.screen.current_step == 2

            # 返回
            await pilot.click("#btn-prev")
            await pilot.pause()
            assert app.screen.current_step == 1

            # 取消返回 Home
            await pilot.click("#btn-cancel")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run_app())


def test_tui_subscreens_navigation(tmp_path):
    ws = Workspace.init(tmp_path / "ws")

    async def run_subscreens():
        app = MhiApp(workspace_path=str(ws.root))
        async with app.run_test(headless=True) as pilot:
            # 进入历史
            app.push_screen(HistoryScreen())
            await pilot.pause()
            assert isinstance(app.screen, HistoryScreen)
            await pilot.click("#btn-back-home")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

            # 进入设置
            app.push_screen(SettingsScreen())
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen)
            await pilot.click("#btn-back")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

            # 进入预设方案
            app.push_screen(PresetsScreen())
            await pilot.pause()
            assert isinstance(app.screen, PresetsScreen)
            await pilot.click("#btn-back")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run_subscreens())
