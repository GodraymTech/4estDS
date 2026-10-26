"""TUI 专用业务组件封装。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Iterable, Optional

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.message import Message
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, Label, ProgressBar, RichLog, Static

from ..service.fmt import human_duration
from ..service.paths import clean_pasted, to_display, to_native
from ..service.preflight import ERROR, Issue, WARNING


class StepBar(Widget):
    """顶部步骤指示条。"""

    current_step: reactive[int] = reactive(1)

    def __init__(self, steps: list[str], current: int = 1, id: Optional[str] = "step-bar"):
        super().__init__(id=id)
        self.steps = steps
        self.current_step = current

    def render(self) -> Text:
        res = Text()
        total = len(self.steps)
        for idx, name in enumerate(self.steps, 1):
            if idx < self.current_step:
                res.append(f"✓ {name}", style="bold #388E3C")
            elif idx == self.current_step:
                res.append(f"[{idx}] {name}", style="bold #43A047 underline")
            else:
                res.append(f"{idx}. {name}", style="dim #888888")
            if idx < total:
                res.append("  →  ", style="dim #555555")
        return res


class PathField(Widget):
    """带“浏览...”按钮的文件/文件夹路径输入框。支持拖拽粘贴清洗。"""

    class BrowseRequested(Message):
        def __init__(self, field_id: str, current_value: str, is_dir: bool):
            super().__init__()
            self.field_id = field_id
            self.current_value = current_value
            self.is_dir = is_dir

    def __init__(self, value: str = "", placeholder: str = "", is_dir: bool = False, id: Optional[str] = None):
        super().__init__(id=id)
        self.is_dir = is_dir
        self.input_widget = Input(value=value, placeholder=placeholder, id=f"{id}-input" if id else None)
        self.browse_btn = Button("浏览...", id=f"{id}-browse" if id else None)

    def compose(self) -> ComposeResult:
        yield self.input_widget
        yield self.browse_btn

    @property
    def value(self) -> str:
        return clean_pasted(self.input_widget.value)

    @value.setter
    def value(self, val: str) -> None:
        self.input_widget.value = val

    @on(Button.Pressed)
    def handle_browse(self) -> None:
        self.post_message(self.BrowseRequested(self.id or "", self.value, self.is_dir))

    @on(Input.Changed)
    def handle_input_change(self, event: Input.Changed) -> None:
        cleaned = clean_pasted(event.value)
        if cleaned != event.value:
            self.input_widget.value = cleaned


class SceneCard(Widget):
    """首页功能卡片。"""

    class Selected(Message):
        def __init__(self, key: str):
            super().__init__()
            self.key = key

    def __init__(self, key: str, title: str, desc: str, experimental: bool = False, id: Optional[str] = None):
        super().__init__(id=id, classes="scene-card")
        self.key = key
        self.card_title = title
        self.desc = desc
        self.experimental = experimental
        self.can_focus = True

    def compose(self) -> ComposeResult:
        title_text = f"{self.card_title} [experimental]" if self.experimental else self.card_title
        yield Static(title_text, classes="scene-card-title")
        yield Static(self.desc, classes="scene-card-desc")
        yield Static("↵ click/Enter", classes="scene-card-action")

    def on_click(self, event: Any = None) -> None:
        self.post_message(self.Selected(self.key))

    def on_key(self, event: Any) -> None:
        if event.key in ("enter", "space"):
            self.post_message(self.Selected(self.key))


class MetricCard(Widget):
    """关键指标呈现卡片。"""

    def __init__(self, label: str, value: str, id: Optional[str] = None):
        super().__init__(id=id, classes="metric-card")
        self.label = label
        self.val = value

    def compose(self) -> ComposeResult:
        yield Static(self.label, classes="metric-label")
        yield Static(self.val, classes="metric-value")


class StatusBadge(Static):
    """任务状态/质检状态文字徽标。"""

    def __init__(self, status: str, label: Optional[str] = None):
        text, style = self._format(status, label)
        super().__init__(Text(text, style=style))

    @staticmethod
    def _format(status: str, label: Optional[str]) -> tuple[str, str]:
        lbl = label or status
        table = {
            "succeeded": (f"[完成] {lbl}", "bold #388E3C"),
            "passed": (f"[通过] {lbl}", "bold #388E3C"),
            "warnings": (f"[提示] {lbl}", "bold #F57F17"),
            "failed": (f"[失败] {lbl}", "bold #D32F2F"),
            "running": (f"[运行] {lbl}", "bold #00838F"),
            "cancelled": (f"[取消] {lbl}", "dim #888888"),
            "interrupted": (f"[中断] {lbl}", "bold #D32F2F"),
            "queued": (f"[等待] {lbl}", "dim #888888"),
        }
        return table.get(status, (lbl, "default"))


class ProgressPanel(Widget):
    """运行期双轨进度面板（总体进度 + 细分阶段进度 + ETA 预估）。"""

    def __init__(self, id: Optional[str] = None):
        super().__init__(id=id)
        self.overall_label = Static("总体进度：准备就绪")
        self.overall_bar = ProgressBar(total=100, show_eta=False, id="overall-bar")
        self.stage_label = Static("当前阶段：等待启动")
        self.stage_bar = ProgressBar(total=None, show_eta=True, id="stage-bar")
        self.start_time = time.monotonic()

    def compose(self) -> ComposeResult:
        with Vertical(id="progress-box"):
            yield self.overall_label
            yield self.overall_bar
            yield self.stage_label
            yield self.stage_bar

    def reset(self) -> None:
        self.start_time = time.monotonic()
        self.overall_bar.update(total=100, progress=0)
        self.stage_bar.update(total=None, progress=0)
        self.overall_label.update("总体进度：准备就绪")
        self.stage_label.update("当前阶段：等待启动")

    def on_overall(self, done: int, total: int, label: str = "") -> None:
        pct = (done / total * 100) if total > 0 else 0
        txt = f"总体进度：[{done}/{total}] {label}" if label else f"总体进度：[{done}/{total}] ({pct:.1f}%)"
        self.overall_label.update(Text(txt))
        self.overall_bar.update(total=total, progress=done)

    def on_stage(self, label: str, total: Optional[int] = None) -> None:
        self.stage_label.update(Text(f"当前阶段：{label}"))
        self.stage_bar.update(total=total, progress=0)

    def on_advance(self, done: int, total: Optional[int] = None) -> None:
        self.stage_bar.update(total=total, progress=done)


class LogPanel(RichLog):
    """带自动滚动与清屏控制的高亮日志查看器。"""

    def __init__(self, id: Optional[str] = None):
        super().__init__(id=id or "log-box", max_lines=1000, highlight=True, markup=True)


class IssueList(Widget):
    """预检与质检发现问题的展示列表。"""

    def __init__(self, issues: list[Issue], id: Optional[str] = None):
        super().__init__(id=id)
        self.issues = issues

    def compose(self) -> ComposeResult:
        with Vertical():
            for idx, issue in enumerate(self.issues):
                color = "red" if issue.level == ERROR else ("yellow" if issue.level == WARNING else "cyan")
                line = Text(f"[{issue.level}] {issue.message}", style=f"bold {color}")
                yield Static(line)
                if issue.hint:
                    yield Static(f"  建议：{issue.hint}", classes="form-hint")
                if issue.ack:
                    yield Checkbox(f"我已了解该情况，确认继续操作", id=f"ack-{idx}")
