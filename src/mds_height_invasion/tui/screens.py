"""TUI 各业务视图界面集合实现。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Container, Grid, Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Checkbox, DataTable, Input, Label, OptionList, RadioButton, RadioSet, Select, Static

from .. import __version__
from ..service.fmt import human_duration
from ..service.launch import effective_config, prepare_rerun, prepare_resume, prepare_task
from ..service.paths import open_in_explorer, sanitize_name, to_display, to_native, windows_drives
from ..service.preflight import check_request, has_blocking, needs_ack
from ..service.presets import OPERATIONS, PROFILES, SENSITIVITIES, operation_label
from ..service.requests import REQUEST_TYPES, BaseRequest
from ..service.tasks import TaskDir, TaskRecord, TaskStore
from ..service.tuning import summarize_config
from ..service.workspace import Scheme, Workspace, remember_workspace
from .fields import SCENE_FIELDS
from .modals import ConfirmModal, MessageModal, PathPickerModal, TextPromptModal
from .widgets import IssueList, LogPanel, MetricCard, PathField, ProgressPanel, SceneCard, StatusBadge, StepBar


class HomeScreen(Screen):
    """首页工作台：环境卡片、功能入口九宫格与近期任务列表。"""

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        ws_display = to_display(app_state.workspace.root)

        with Horizontal(id="header-bar"):
            yield Static("🌿 mds-HI 红树林智能监测", id="header-title")
            yield Static(f"当前工作区: {ws_display}", id="header-sub")
            yield Button("环境巡检", id="nav-diag", variant="default")
            yield Button("历史任务", id="nav-history", variant="default")
            yield Button("我的方案", id="nav-schemes", variant="default")
            yield Button("设置", id="nav-settings", variant="default")

        with VerticalScroll(classes="content-container"):
            yield Static("业务工作台 (选择一项任务开展自动化生态解译)", classes="section-title")
            with Grid(id="cards-grid"):
                for key, spec in OPERATIONS.items():
                    if key == "info":
                        continue
                    yield SceneCard(key, spec.label, spec.summary, experimental=spec.experimental)

            yield Static("近期作业任务", classes="section-title")
            yield DataTable(id="recent-tasks-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#recent-tasks-table", DataTable)
        table.add_columns("任务ID", "类型", "名称", "状态", "创建时间")
        self.refresh_tasks()

    def refresh_tasks(self) -> None:
        table = self.query_one("#recent-tasks-table", DataTable)
        table.clear()
        app_state = self.app.state  # type: ignore
        store = TaskStore(app_state.workspace.tasks_dir)
        tasks = store.list_tasks()[:6]
        for t_dir, rec in tasks:
            table.add_row(rec.task_id, operation_label(rec.operation), rec.title, rec.state_label, rec.created_at, key=rec.task_id)

    @on(SceneCard.Selected)
    def handle_card_select(self, event: SceneCard.Selected) -> None:
        self.app.push_screen(WizardScreen(event.key))  # type: ignore

    @on(DataTable.RowSelected, "#recent-tasks-table")
    def handle_row_select(self, event: DataTable.RowSelected) -> None:
        task_id = str(event.row_key.value)
        self.app.push_screen(ResultScreen(task_id))  # type: ignore

    @on(Button.Pressed, "#nav-diag")
    def nav_diag(self) -> None:
        self.app.push_screen(DiagnosticsScreen())  # type: ignore

    @on(Button.Pressed, "#nav-history")
    def nav_history(self) -> None:
        self.app.push_screen(HistoryScreen())  # type: ignore

    @on(Button.Pressed, "#nav-schemes")
    def nav_schemes(self) -> None:
        self.app.push_screen(PresetsScreen())  # type: ignore

    @on(Button.Pressed, "#nav-settings")
    def nav_settings(self) -> None:
        self.app.push_screen(SettingsScreen())  # type: ignore


class WizardScreen(Screen):
    """向导流：输入参数 → 速度/灵敏度 → 自动预检 → 摘要确认 → 提交执行。"""

    def __init__(self, operation_key: str):
        super().__init__()
        self.op_key = operation_key
        self.fields_def = SCENE_FIELDS.get(operation_key, [])
        self.current_step = 1
        self.is_tunable = OPERATIONS[operation_key].tunable
        self.steps = ["参数设定", "速度与灵敏度", "环境与资源预检", "最终确认"] if self.is_tunable else ["参数设定", "环境与资源预检", "最终确认"]
        self.step_bar = StepBar(self.steps, current=1)
        self.form_values: dict[str, Any] = {}
        self.selected_profile: str = "standard"
        self.selected_sensitivity: str = "standard"
        self.preflight_issues: list[Any] = []
        self.prepared_task: Optional[tuple[TaskDir, TaskRecord]] = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            op_name = operation_label(self.op_key)
            exp_badge = " [experimental]" if OPERATIONS[self.op_key].experimental else ""
            yield Static(f"向导：{op_name}{exp_badge}", id="header-title")

        yield self.step_bar

        with VerticalScroll(classes="content-container", id="wizard-body"):
            yield Container(id="step-container")

        with Horizontal(classes="modal-buttons"):
            yield Button("取消返回", id="btn-cancel", variant="default")
            yield Button("上一步", id="btn-prev", variant="default", disabled=True)
            yield Button("下一步", id="btn-next", variant="primary")

    def on_mount(self) -> None:
        self.render_step(1)

    def render_step(self, step_idx: int) -> None:
        self.current_step = step_idx
        self.step_bar.current_step = step_idx
        container = self.query_one("#step-container", Container)
        container.remove_children()

        prev_btn = self.query_one("#btn-prev", Button)
        next_btn = self.query_one("#btn-next", Button)
        prev_btn.disabled = (step_idx == 1)

        total_steps = len(self.steps)
        next_btn.label = "启动执行" if step_idx == total_steps else "下一步"

        if step_idx == 1:
            self._render_form_step(container)
        elif self.is_tunable and step_idx == 2:
            self._render_tuning_step(container)
        elif (self.is_tunable and step_idx == 3) or (not self.is_tunable and step_idx == 2):
            self._render_preflight_step(container)
        else:
            self._render_confirm_step(container)

    def _render_form_step(self, container: Container) -> None:
        container.mount(Static("请填写业务作业所需路径与范围设置：", classes="section-title"))
        for f in self.fields_def:
            val = self.form_values.get(f.name, f.default or "")
            container.mount(Static(f.label, classes="form-label"))
            if f.hint:
                container.mount(Static(f.hint, classes="form-hint"))
            if f.kind in ("path", "dir"):
                container.mount(PathField(value=str(val), is_dir=(f.kind == "dir"), id=f"field-{f.name}"))
            elif f.kind == "select":
                opts = [(lbl, real) for lbl, real in f.options]
                container.mount(Select(opts, value=val if val else Select.BLANK, id=f"field-{f.name}", allow_blank=False))
            elif f.kind == "bool":
                container.mount(Checkbox("开启该项功能", value=bool(val), id=f"field-{f.name}"))
            else:
                container.mount(Input(value=str(val), id=f"field-{f.name}"))

    def _render_tuning_step(self, container: Container) -> None:
        container.mount(Static("选择解译速度档位与识别灵敏度方案：", classes="section-title"))
        container.mount(Static("速度档位 (只改变滑动切片重叠率与层级，不影响单木/米草判别口径):", classes="form-label"))
        prof_buttons = [
            RadioButton(f"{c.label}: {c.description}", value=(k == self.selected_profile), id=f"prof-{k}")
            for k, c in PROFILES.items()
        ]
        container.mount(RadioSet(*prof_buttons, id="radio-profile"))

        container.mount(Static("\n识别灵敏度 (调节点/面置信度与过滤下限，两期对比请保持相同口径):", classes="form-label"))
        sens_buttons = [
            RadioButton(f"{c.label}: {c.description}", value=(k == self.selected_sensitivity), id=f"sens-{k}")
            for k, c in SENSITIVITIES.items()
        ]
        container.mount(RadioSet(*sens_buttons, id="radio-sensitivity"))

    def _render_preflight_step(self, container: Container) -> None:
        container.mount(Static("环境巡检与作业资源轻量预检：", classes="section-title"))
        app_state = self.app.state  # type: ignore
        req = self._build_request_object()
        cfg = effective_config(req)
        self.preflight_issues = check_request(req, config=cfg, env=app_state.env_assessment, output_parent=app_state.workspace.root)

        if not self.preflight_issues:
            container.mount(Static("✓ 检查全部通过，影像规格与运行环境已完备，可放心执行。", classes="step-done"))
        else:
            container.mount(IssueList(self.preflight_issues))

    def _render_confirm_step(self, container: Container) -> None:
        container.mount(Static("作业参数与等效 CLI 命令确认：", classes="section-title"))
        app_state = self.app.state  # type: ignore
        req = self._build_request_object()
        cfg = effective_config(req)
        summary_items = summarize_config(cfg)
        for lbl, v in summary_items:
            container.mount(Static(f"• {lbl}: {v}"))

        t_name = sanitize_name(Path(getattr(req, "image", getattr(req, "input_dir", getattr(req, "source", "task")))).stem)
        task_dir, rec = prepare_task(
            TaskStore(app_state.workspace.tasks_dir), req,
            name=t_name, title=f"{operation_label(self.op_key)} · {t_name}",
            app_version=__version__,
        )
        self.prepared_task = (task_dir, rec)

        container.mount(Static("\n等效终端 CLI 执行命令 (支持一键复制到服务器直接运行):", classes="form-label"))
        container.mount(Input(value=rec.cli or "", id="cli-cmd-display"))

    def _collect_form_values(self) -> None:
        for f in self.fields_def:
            try:
                w = self.query_one(f"#field-{f.name}")
                if isinstance(w, PathField):
                    self.form_values[f.name] = to_native(w.value) if w.value else ""
                elif isinstance(w, Select):
                    self.form_values[f.name] = w.value
                elif isinstance(w, Checkbox):
                    self.form_values[f.name] = w.value
                elif isinstance(w, Input):
                    txt = w.value.strip()
                    if f.kind == "float":
                        self.form_values[f.name] = float(txt) if txt else None
                    elif f.kind == "int":
                        self.form_values[f.name] = int(txt) if txt else None
                    else:
                        self.form_values[f.name] = txt
            except Exception:
                pass

    def _build_request_object(self) -> BaseRequest:
        payload = {k: v for k, v in self.form_values.items() if v not in (None, "")}
        if self.is_tunable:
            payload["profile"] = self.selected_profile
            payload["sensitivity"] = self.selected_sensitivity
        req_cls = REQUEST_TYPES[self.op_key]
        return req_cls.model_validate(payload)

    @on(PathField.BrowseRequested)
    def handle_browse(self, event: PathField.BrowseRequested) -> None:
        def on_picked(picked_path: Optional[Path]) -> None:
            if picked_path:
                field_widget = self.query_one(f"#{event.field_id}", PathField)
                field_widget.value = to_display(picked_path)

        self.app.push_screen(PathPickerModal(is_dir_only=event.is_dir), on_picked)  # type: ignore

    @on(Button.Pressed, "#btn-next")
    def handle_next(self) -> None:
        self._collect_form_values()
        total_steps = len(self.steps)

        # 预检关卡拦截校验
        if (self.is_tunable and self.current_step == 3) or (not self.is_tunable and self.current_step == 2):
            if has_blocking(self.preflight_issues):
                self.app.push_screen(MessageModal("无法继续", "预检发现阻断项 (ERROR)，请修正后重试。"))  # type: ignore
                return

        if self.current_step < total_steps:
            self.render_step(self.current_step + 1)
        else:
            # 最终确认：启动任务
            if self.prepared_task:
                task_dir, rec = self.prepared_task
                self.app.push_screen(RunningScreen(task_dir, rec))  # type: ignore

    @on(Button.Pressed, "#btn-prev")
    def handle_prev(self) -> None:
        self._collect_form_values()
        if self.current_step > 1:
            self.render_step(self.current_step - 1)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.app.pop_screen()


class RunningScreen(Screen):
    """任务实时监控面板：消费 events.jsonl，驱动双轨进度条与高亮日志流。"""

    def __init__(self, task_dir: TaskDir, record: TaskRecord):
        super().__init__()
        self.task_dir = task_dir
        self.record = record
        self.progress_panel = ProgressPanel(id="run-progress-panel")
        self.log_panel = LogPanel(id="run-log-panel")

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static(f"正在执行：{self.record.title}", id="header-title")
            yield Button("中断取消", id="btn-cancel-job", variant="error")

        with VerticalScroll(classes="content-container"):
            yield self.progress_panel
            yield Static("实时算法流日志：", classes="form-label")
            yield self.log_panel

    def on_mount(self) -> None:
        app_state = self.app.state  # type: ignore
        app_state.job.start(self.task_dir, self.record.title)
        self.set_interval(0.2, self.poll_events)

    def poll_events(self) -> None:
        app_state = self.app.state  # type: ignore
        events = app_state.job.poll()
        for ev in events:
            t = ev.get("type")
            if t == "overall":
                self.progress_panel.on_overall(ev.get("done", 0), ev.get("total", 1), ev.get("label", ""))
            elif t == "stage":
                self.progress_panel.on_stage(ev.get("label", ""), ev.get("total"))
            elif t == "advance":
                self.progress_panel.on_advance(ev.get("done", 0), ev.get("total"))
            elif t == "log":
                lvl = ev.get("level", "INFO")
                col = "green" if lvl == "INFO" else ("yellow" if lvl == "WARNING" else "red")
                self.log_panel.write(f"[{col}][{lvl}][/{col}] {ev.get('text', '')}")

        if not app_state.job.running:
            rec = app_state.job.finalize()
            self.app.push_screen(ResultScreen(self.task_dir.task_id))  # type: ignore

    @on(Button.Pressed, "#btn-cancel-job")
    def cancel_job(self) -> None:
        def on_confirmed(yes: bool) -> None:
            if yes:
                app_state = self.app.state  # type: ignore
                app_state.job.cancel()

        self.app.push_screen(ConfirmModal("终止任务确认", "确定要中断并取消当前后台计算进程吗？"), on_confirmed)  # type: ignore


class ResultScreen(Screen):
    """成果展示与指标卡片页面。"""

    def __init__(self, task_id: str):
        super().__init__()
        self.task_id = task_id

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        t_dir = TaskDir(app_state.workspace.tasks_dir / self.task_id)
        rec = t_dir.load()

        with Horizontal(id="header-bar"):
            yield Static(f"作业结果：{rec.title}", id="header-title")
            yield StatusBadge(rec.state, rec.state_label)

        with VerticalScroll(classes="content-container"):
            if rec.error:
                yield Static(f"❌ {rec.error.title}", classes="modal-title")
                yield Static(f"原因：{rec.error.reason}")
                if rec.error.hint:
                    yield Static(f"建议：{rec.error.hint}", classes="form-hint")
            else:
                yield Static("核心解译指标看板：", classes="section-title")
                res = rec.result or {}
                highlights = res.get("highlights", [])
                with Grid(id="cards-grid"):
                    for item in highlights:
                        yield MetricCard(item.get("label", ""), item.get("value", ""))

            yield Static("\n产物与交付操作：", classes="form-label")
            with Horizontal(classes="modal-buttons"):
                yield Button("打开成果文件夹", id="btn-open-explorer", variant="primary")
                yield Button("返回首页", id="btn-home", variant="default")

    @on(Button.Pressed, "#btn-open-explorer")
    def open_folder(self) -> None:
        app_state = self.app.state  # type: ignore
        t_dir = TaskDir(app_state.workspace.tasks_dir / self.task_id)
        open_in_explorer(t_dir.output_dir)

    @on(Button.Pressed, "#btn-home")
    def go_home(self) -> None:
        self.app.pop_screen()


class HistoryScreen(Screen):
    """历史任务清单总览页面。"""

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("历史作业任务中心", id="header-title")
            yield Button("返回首页", id="btn-back-home")

        with VerticalScroll(classes="content-container"):
            yield DataTable(id="history-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#history-table", DataTable)
        table.add_columns("任务ID", "类型", "名称", "状态", "创建时间")
        app_state = self.app.state  # type: ignore
        store = TaskStore(app_state.workspace.tasks_dir)
        for t_dir, rec in store.list_tasks():
            table.add_row(rec.task_id, operation_label(rec.operation), rec.title, rec.state_label, rec.created_at, key=rec.task_id)

    @on(DataTable.RowSelected, "#history-table")
    def select_history_row(self, event: DataTable.RowSelected) -> None:
        task_id = str(event.row_key.value)
        self.app.push_screen(ResultScreen(task_id))  # type: ignore

    @on(Button.Pressed, "#btn-back-home")
    def go_back(self) -> None:
        self.app.pop_screen()


class PresetsScreen(Screen):
    """我的方案管理页面。"""

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("我的方案配置中心", id="header-title")
            yield Button("新建方案", id="btn-create-scheme", variant="primary")
            yield Button("返回", id="btn-back")

        with VerticalScroll(classes="content-container"):
            yield DataTable(id="schemes-table", cursor_type="row")

    def on_mount(self) -> None:
        table = self.query_one("#schemes-table", DataTable)
        table.add_columns("方案名", "速度档位", "灵敏度", "备注说明", "创建时间")
        self.refresh_schemes()

    def refresh_schemes(self) -> None:
        table = self.query_one("#schemes-table", DataTable)
        table.clear()
        app_state = self.app.state  # type: ignore
        for sc in app_state.workspace.list_schemes():
            table.add_row(sc.name, PROFILES[sc.profile].label, SENSITIVITIES[sc.sensitivity].label, sc.note or "无", sc.created_at, key=sc.name)

    @on(Button.Pressed, "#btn-create-scheme")
    def create_scheme(self) -> None:
        def on_name(name: Optional[str]) -> None:
            if name:
                app_state = self.app.state  # type: ignore
                app_state.workspace.save_scheme(Scheme(name=name, profile="fine", sensitivity="strict", note="自定义预设方案"))
                self.refresh_schemes()

        self.app.push_screen(TextPromptModal("请输入新方案名称", placeholder="例如：海滩精细巡检"), on_name)  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class DiagnosticsScreen(Screen):
    """环境体检与诊断包一键生成页面。"""

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("运行计算环境自检", id="header-title")
            yield Button("生成一键诊断包(ZIP)", id="btn-export-pack", variant="primary")
            yield Button("返回", id="btn-back")

        with VerticalScroll(classes="content-container", id="diag-body"):
            yield Static("正在探测软硬件环境与模型权重状态...", id="diag-status")

    def on_mount(self) -> None:
        self.run_diag()

    @work(thread=True)
    def run_diag(self) -> None:
        from .. import diagnostics

        app_state = self.app.state  # type: ignore
        cfg = app_state.workspace.root
        snapshot = diagnostics.collect_environment(workspace=cfg)
        assessment = diagnostics.assess_environment(snapshot)
        app_state.env_snapshot = snapshot.__dict__
        app_state.env_assessment = assessment.__dict__

        def update_ui() -> None:
            body = self.query_one("#diag-body", VerticalScroll)
            body.remove_children()
            body.mount(Static(f"准备度评估结论：{assessment.label}", classes="section-title"))
            for s in assessment.suggestions:
                body.mount(Static(f"• {s}"))
            body.mount(Static("\n底层依赖与硬件巡检清单：", classes="section-title"))
            for k, v in snapshot.dependencies.items():
                body.mount(Static(f"  - {k}: {v}"))

        self.app.call_from_thread(update_ui)

    @on(Button.Pressed, "#btn-export-pack")
    def export_pack(self) -> None:
        from ..service.diagnostics_pack import export_diagnostics

        app_state = self.app.state  # type: ignore
        pack_path = export_diagnostics(app_state.workspace, app_version=__version__, environment=app_state.env_assessment)
        self.app.push_screen(MessageModal("诊断包生成成功", f"文件已保存至：\n{to_display(pack_path)}\n请将该压缩包发送给技术支持。"))  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class SettingsScreen(Screen):
    """全局设置页面。"""

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        sett = app_state.workspace.load_settings()

        with Horizontal(id="header-bar"):
            yield Static("系统全局设置", id="header-title")
            yield Button("返回", id="btn-back")

        with VerticalScroll(classes="content-container"):
            yield Static("工作区所在路径：", classes="form-label")
            yield Input(value=to_display(app_state.workspace.root), disabled=True)

            yield Static("\n模型权重存放目录 (留空使用默认)：", classes="form-label")
            yield PathField(value=to_display(sett.model_dir or ""), is_dir=True, id="setting-model-dir")

            yield Static("\n界面视觉主题风格：", classes="form-label")
            yield Select([("红树林深绿 (Dark)", "mangrove-dark"), ("海岸清新浅色 (Light)", "mangrove-light")],
                         value=sett.theme, id="setting-theme", allow_blank=False)

            with Horizontal(classes="modal-buttons"):
                yield Button("保存设置", variant="primary", id="btn-save-settings")

    @on(Button.Pressed, "#btn-save-settings")
    def save_settings(self) -> None:
        app_state = self.app.state  # type: ignore
        model_input = self.query_one("#setting-model-dir", PathField).value
        theme_val = self.query_one("#setting-theme", Select).value
        app_state.workspace.update_settings(
            model_dir=str(to_native(model_input)) if model_input else None,
            theme=str(theme_val),
        )
        self.app.theme = str(theme_val)
        self.app.push_screen(MessageModal("设置已保存", "工作区设置已成功更新。"))  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class FirstRunScreen(Screen):
    """首次运行引导配置工作区。"""

    def compose(self) -> ComposeResult:
        drives = windows_drives()
        default_ws = f"{drives[0][0]}\\mhi_workspace" if drives else str(Path.home() / "mhi_workspace")

        with Vertical(classes="modal-dialog-wide"):
            yield Static("欢迎使用 mds-HI 红树林智能监测系统", classes="modal-title")
            yield Static("首次启动请选择用于存储成果数据、解译日志与配置的工作区目录 (推荐置于 Windows 固定磁盘):")
            yield PathField(value=default_ws, is_dir=True, id="first-run-ws")
            with Horizontal(classes="modal-buttons"):
                yield Button("初始化并进入系统", variant="primary", id="btn-init-ws")

    @on(Button.Pressed, "#btn-init-ws")
    def do_init(self) -> None:
        p_str = self.query_one("#first-run-ws", PathField).value
        native_p = to_native(p_str)
        ws = Workspace.init(native_p)
        remember_workspace(ws.root)
        self.app.state.workspace = ws  # type: ignore
        self.app.pop_screen()
        self.app.push_screen(HomeScreen())  # type: ignore
