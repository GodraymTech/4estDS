"""TUI 各业务视图界面集合实现。"""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Grid, Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Checkbox, DataTable, Footer, Input, Label, OptionList, RadioButton, RadioSet, Select, Static

from .. import __version__
from ..service.fmt import human_duration
from ..service.launch import effective_config, prepare_rerun, prepare_resume, prepare_task, task_name_for
from ..service.errors import explain
from ..service.paths import PathError, open_in_explorer, sanitize_name, to_display, to_native, windows_drives
from ..service.preflight import ERROR, INFO, WARNING, Issue, check_request, has_blocking
from ..service.presets import OPERATIONS, PROFILES, SENSITIVITIES, operation_label
from ..service.requests import REQUEST_TYPES, BaseRequest, request_error_message
from ..service.tasks import TaskDir, TaskRecord, TaskStore
from ..service.tuning import summarize_config
from ..service.workspace import Scheme, Workspace, WorkspaceError, remember_workspace
from .fields import SCENE_FIELDS
from .modals import ConfirmModal, MessageModal, PathPickerModal, SchemeModal
from .widgets import IssueList, LogPanel, MetricCard, PathField, ProgressPanel, SceneCard, StatusBadge, StepBar


def _find_sample_path(op_key: str) -> dict[str, str]:
    """根据操作类型，自动探测工程内置的演示数据；影像类操作自带小范围 AOI，几十秒内即可跑完。"""
    project_root = Path(__file__).resolve().parents[3]
    for_test_dir = project_root / "data" / "for_test"
    invasion_dir = project_root / "data" / "invasion"
    cli_dir = project_root / "data" / "all_sub_CLI_test"
    fixtures = cli_dir / "00_fixtures"

    test_img = invasion_dir / "江门汶村互花米草.tif"
    if for_test_dir.is_dir():
        tifs = sorted([*for_test_dir.glob("*.tif"), *for_test_dir.glob("*.tiff")])
        if tifs:
            test_img = tifs[0]
    demo_aoi = fixtures / "center_aoi.geojson"
    trees_result = cli_dir / "13_infer_aoi"
    assess_result = cli_dir / "15_assess_aoi"

    samples: dict[str, str] = {}
    if op_key in ("assess", "infer", "invasion"):
        if test_img.is_file():
            samples["image"] = str(test_img)
            # 仅演示数据附带的 AOI 与其影像匹配，用户自己的影像不能套用
            if test_img.parent == invasion_dir and demo_aoi.is_file():
                samples["aoi"] = str(demo_aoi)
    elif op_key == "inspect":
        if test_img.is_file():
            samples["image"] = str(test_img)
    elif op_key == "batch":
        batch_dir = for_test_dir if (for_test_dir.is_dir() and any(for_test_dir.glob("*.tif"))) else invasion_dir
        if batch_dir.is_dir():
            samples["input_dir"] = str(batch_dir)
            if batch_dir == invasion_dir and demo_aoi.is_file():
                samples["aoi"] = str(demo_aoi)
    elif op_key in ("qc", "package", "summarize"):
        if (assess_result / "run.json").is_file():
            samples["source"] = str(assess_result)
            if op_key == "summarize":
                samples["grid_size_m"] = "100"
    elif op_key == "compare":
        current = cli_dir / "19_compare_fixture" / "current"
        if (assess_result / "run.json").is_file() and (current / "run.json").is_file():
            samples["baseline"] = str(assess_result)
            samples["current"] = str(current)
    elif op_key == "evaluate":
        truth = fixtures / "controlled_tree_truth.geojson"
        if (trees_result / "run.json").is_file() and truth.is_file():
            samples["predictions"] = str(trees_result)
            samples["ground_truth"] = str(truth)
            samples["kind"] = "trees"
    return samples


class HomeScreen(Screen):
    """首页工作台：环境卡片、功能入口九宫格与近期任务列表。"""

    BINDINGS = [
        Binding("q", "quit_app", "退出系统", show=True),
        Binding("f1", "help_info", "使用帮助", show=True),
    ]

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        ws_display = to_display(app_state.workspace.root)

        with Horizontal(id="header-bar"):
            yield Static("🌿 mds-HI 红树林智能监测", id="header-title")
            yield Static(f"工作区: {ws_display}", id="header-sub")
            yield Button("环境巡检", id="nav-diag", variant="default")
            yield Button("历史任务", id="nav-history", variant="default")
            yield Button("我的方案", id="nav-schemes", variant="default")
            yield Button("设置", id="nav-settings", variant="default")
            yield Button("退出", id="nav-quit", variant="error")

        with VerticalScroll(classes="content-container"):
            yield Static("业务工作台", classes="section-title")
            with Grid(id="cards-grid"):
                for key, spec in OPERATIONS.items():
                    if key == "info":
                        continue
                    yield SceneCard(key, spec.label, spec.summary, experimental=spec.experimental)

            yield Static("近期作业任务", classes="section-title")
            yield DataTable(id="recent-tasks-table", cursor_type="row")

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#recent-tasks-table", DataTable)
        table.add_columns("任务ID", "类型", "名称", "状态", "创建时间")
        self.refresh_tasks()
        self.app.refresh_environment()  # type: ignore  后台做一次环境自检，向导预检直接复用

    def on_screen_resume(self, event: Any = None) -> None:
        self.refresh_workspace_header()
        self.refresh_tasks()

    def refresh_workspace_header(self) -> None:
        app_state = self.app.state  # type: ignore
        ws_display = to_display(app_state.workspace.root)
        try:
            header_sub = self.query_one("#header-sub", Static)
            header_sub.update(f"工作区: {ws_display}")
        except Exception:
            pass

    def refresh_tasks(self) -> None:
        table = self.query_one("#recent-tasks-table", DataTable)
        table.clear()
        app_state = self.app.state  # type: ignore
        store = TaskStore(app_state.workspace.tasks_dir)
        if not app_state.job.active:  # 上次异常退出遗留的“运行中/排队中”任务标记为已中断
            store.recover_interrupted()
        tasks = store.list_tasks()[:6]
        for t_dir, rec in tasks:
            table.add_row(rec.task_id, operation_label(rec.operation), rec.title, rec.state_label, rec.created_at, key=rec.task_id)

    def action_quit_app(self) -> None:
        self.app.action_quit_app()

    def action_help_info(self) -> None:
        self.app.action_help_info()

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

    @on(Button.Pressed, "#nav-quit")
    def nav_quit(self) -> None:
        self.app.action_quit_app()


def start_task(app: Any, task_dir: TaskDir, record: TaskRecord) -> bool:
    """获取运行锁并启动后台进程；失败时弹出说明并返回 False（任务目录由调用方决定是否清理）。"""
    try:
        app.state.job.start(task_dir, record.title)
    except WorkspaceError as exc:  # 含 WorkspaceBusy：另一个窗口正在运行任务
        app.push_screen(MessageModal("现在不能启动任务", str(exc)))
        return False
    except Exception as exc:  # noqa: BLE001  启动失败要说清楚，不能让界面崩掉
        msg = explain(exc)
        app.push_screen(MessageModal(msg.title, msg.reason, msg.hint + ("\n" + msg.detail if msg.detail else "")))
        return False
    return True


class WizardScreen(Screen):
    """向导流：输入参数 → 速度/灵敏度 → 自动预检 → 摘要确认 → 提交执行。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回上一级", show=True),
    ]

    def __init__(self, operation_key: str):
        super().__init__()
        self.op_key = operation_key
        self.fields_def = SCENE_FIELDS.get(operation_key, [])
        self.current_step = 1
        self.is_tunable = OPERATIONS[operation_key].tunable
        self.steps = ["参数设定", "速度与灵敏度", "环境与资源预检", "最终确认"] if self.is_tunable else ["参数设定", "环境与资源预检", "最终确认"]
        self.step_bar = StepBar(self.steps, current=1)
        self.form_values: dict[str, Any] = {}
        self.form_errors: list[str] = []
        self.selected_profile: str = "standard"
        self.selected_sensitivity: str = "standard"
        self.selected_scheme: str = ""
        self.scheme_advanced: dict[str, Any] = {}
        self.preflight_issues: list[Any] = []
        self.prepared_task: Optional[tuple[TaskDir, TaskRecord]] = None
        self._launched = False

    # ------------------------------------------------------------ 框架
    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            op_name = operation_label(self.op_key)
            exp_badge = " [experimental]" if OPERATIONS[self.op_key].experimental else ""
            yield Static(f"向导：{op_name}{exp_badge}", id="header-title", markup=False)
            yield Static("", id="header-sub")
            yield Button("返回主页", id="btn-back-home", variant="default")

        yield self.step_bar

        with VerticalScroll(classes="content-container", id="wizard-body"):
            yield Container(id="step-container")

        with Horizontal(id="wizard-action-bar"):
            yield Button("填入演示样例", id="btn-sample", variant="default")
            yield Button("取消返回 (Esc)", id="btn-cancel", variant="default")
            yield Button("上一步", id="btn-prev", variant="default", disabled=True)
            yield Button("下一步", id="btn-next", variant="primary")

        yield Footer()

    def on_mount(self) -> None:
        self.render_step(1)

    def on_unmount(self) -> None:
        self._discard_prepared()

    def _discard_prepared(self) -> None:
        """没有真正启动的任务不能留在历史里：离开确认页、取消或退出向导时删除预建的任务目录。"""
        if self.prepared_task is not None and not self._launched:
            shutil.rmtree(self.prepared_task[0].path, ignore_errors=True)
        self.prepared_task = None

    def action_go_back(self) -> None:
        if self.current_step > 1:
            self.handle_prev()
        else:
            self.handle_cancel()

    @property
    def _preflight_step(self) -> int:
        return 3 if self.is_tunable else 2

    def render_step(self, step_idx: int) -> None:
        self._discard_prepared()
        self.current_step = step_idx
        self.step_bar.current_step = step_idx
        container = self.query_one("#step-container", Container)
        container.remove_children()

        prev_btn = self.query_one("#btn-prev", Button)
        next_btn = self.query_one("#btn-next", Button)
        sample_btn = self.query_one("#btn-sample", Button)

        prev_btn.disabled = (step_idx == 1)
        sample_btn.display = (step_idx == 1)

        total_steps = len(self.steps)
        next_btn.label = "启动执行" if step_idx == total_steps else "下一步"

        if step_idx == 1:
            self._render_form_step(container)
        elif self.is_tunable and step_idx == 2:
            self._render_tuning_step(container)
        elif step_idx == self._preflight_step:
            self._render_preflight_step(container)
        else:
            self._render_confirm_step(container)
        self.query_one("#wizard-body", VerticalScroll).scroll_home(animate=False)

    # ------------------------------------------------------------ 各步骤
    def _render_form_step(self, container: Container) -> None:
        container.mount(Static("请填写业务作业所需路径与范围设置：", classes="section-title"))
        for f in self.fields_def:
            val = self.form_values.get(f.name, f.default if f.default is not None else "")
            container.mount(Static(f.label, classes="form-label", markup=False))
            if f.hint:
                container.mount(Static(f.hint, classes="form-hint", markup=False))
            if f.kind in ("path", "dir"):
                container.mount(PathField(value=to_display(val) if val else "", is_dir=(f.kind == "dir"), id=f"field-{f.name}"))
            elif f.kind == "select":
                opts = [(lbl, real) for lbl, real in f.options]
                container.mount(Select(opts, value=val if val else opts[0][1], id=f"field-{f.name}", allow_blank=False))
            elif f.kind == "bool":
                container.mount(Checkbox("开启该项功能", value=bool(val), id=f"field-{f.name}"))
            else:
                container.mount(Input(value=str(val), id=f"field-{f.name}"))

    def _render_tuning_step(self, container: Container) -> None:
        container.mount(Static("选择解译速度档位与识别灵敏度方案：", classes="section-title"))
        app_state = self.app.state  # type: ignore
        schemes = app_state.workspace.list_schemes()
        if schemes:
            options = [("不套用（手动选择下方档位）", "")] + [(sc.name, sc.name) for sc in schemes]
            container.mount(Static("套用“我的方案”：", classes="form-label"))
            container.mount(Select(options, value=self.selected_scheme if any(o[1] == self.selected_scheme for o in options) else "",
                                   id="select-scheme", allow_blank=False))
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

    @on(Select.Changed, "#select-scheme")
    def handle_scheme_changed(self, event: Select.Changed) -> None:
        name = str(event.value) if event.value is not Select.BLANK else ""
        if name == self.selected_scheme:
            return
        self.selected_scheme = name
        scheme = next((sc for sc in self.app.state.workspace.list_schemes() if sc.name == name), None)  # type: ignore
        self.scheme_advanced = dict(scheme.advanced) if scheme else {}
        if scheme:
            self.selected_profile, self.selected_sensitivity = scheme.profile, scheme.sensitivity
            # 直接切换单选项（不重绘整页：移除旧控件是异步的，立刻重建同名控件会 ID 冲突）
            self.query_one(f"#prof-{scheme.profile}", RadioButton).value = True
            self.query_one(f"#sens-{scheme.sensitivity}", RadioButton).value = True

    def _render_preflight_step(self, container: Container) -> None:
        container.mount(Static("环境巡检与作业资源轻量预检：", classes="section-title"))
        app_state = self.app.state  # type: ignore
        try:
            req = self._build_request_object()
            cfg = effective_config(req, self.scheme_advanced)
            self.preflight_issues = check_request(req, config=cfg, env=app_state.env, output_parent=app_state.workspace.root)
        except Exception as exc:  # noqa: BLE001  参数/配置问题要显示成阻断项，而不是放行或崩溃
            msg = explain(exc)
            self.preflight_issues = [Issue(ERROR, f"参数配置解析异常：{msg.reason}", msg.hint)]

        if app_state.env is None:
            self.preflight_issues.append(Issue(INFO, "运行环境自检尚未完成，未纳入本次预检", "稍等几秒返回上一步再进入本页，或到“环境巡检”页查看。"))

        if not self.preflight_issues:
            container.mount(Static("✓ 检查全部通过，影像规格与运行环境已完备，可放心执行。", classes="step-done"))
        else:
            container.mount(IssueList(self.preflight_issues))

    def _render_confirm_step(self, container: Container) -> None:
        container.mount(Static("作业参数与等效 CLI 命令确认：", classes="section-title"))
        app_state = self.app.state  # type: ignore
        try:
            req = self._build_request_object()
            cfg = effective_config(req, self.scheme_advanced) if self.is_tunable else None
        except Exception as exc:  # noqa: BLE001
            msg = explain(exc)
            container.mount(Static(f"❌ 参数配置异常：{msg.reason}", classes="modal-title", markup=False))
            return

        for f in self.fields_def:
            value = self.form_values.get(f.name)
            if value in (None, "", False) and f.kind != "bool":
                continue
            shown = ("是" if value else "否") if f.kind == "bool" else (to_display(value) if f.kind in ("path", "dir") else str(value))
            container.mount(Static(f"• {f.label}: {shown}", markup=False))
        if self.is_tunable:
            container.mount(Static(f"• 速度档位: {PROFILES[self.selected_profile].label}", markup=False))
            container.mount(Static(f"• 识别灵敏度: {SENSITIVITIES[self.selected_sensitivity].label}", markup=False))
            if self.selected_scheme:
                container.mount(Static(f"• 套用方案: {self.selected_scheme}", markup=False))
        if cfg is not None:
            for lbl, v in summarize_config(cfg, self.op_key, check_invasion=bool(getattr(req, "check_invasion", False))):
                container.mount(Static(f"• {lbl}: {v}", markup=False))

        name = task_name_for(req)
        try:
            self.prepared_task = prepare_task(
                TaskStore(app_state.workspace.tasks_dir), req,
                name=name, title=f"{operation_label(self.op_key)} · {name}",
                app_version=__version__, advanced=self.scheme_advanced,
            )
        except Exception as exc:  # noqa: BLE001
            msg = explain(exc)
            container.mount(Static(f"❌ 无法创建任务：{msg.reason}", classes="modal-title", markup=False))
            return

        record = self.prepared_task[1]
        container.mount(Static("\n等效终端 CLI 执行命令 (支持一键复制到服务器直接运行):", classes="form-label"))
        container.mount(Input(value=record.cli or "", id="cli-cmd-display"))

    # ------------------------------------------------------------ 取值与校验
    def _collect_form_values(self) -> None:
        self.form_errors = []
        for f in self.fields_def:
            try:
                w = self.query_one(f"#field-{f.name}")
            except Exception:  # noqa: BLE001  当前不在表单步骤，沿用已保存的值
                continue
            if isinstance(w, PathField):
                self.form_values[f.name] = self._native_text(w.value, f.label)
            elif isinstance(w, Select):
                self.form_values[f.name] = w.value
            elif isinstance(w, Checkbox):
                self.form_values[f.name] = w.value
            elif isinstance(w, Input):
                txt = w.value.strip()
                try:
                    if f.kind == "float":
                        self.form_values[f.name] = float(txt) if txt else None
                    elif f.kind == "int":
                        self.form_values[f.name] = int(txt) if txt else None
                    else:
                        self.form_values[f.name] = txt
                except ValueError:
                    self.form_errors.append(f"“{f.label}”需要填写数字，当前为：{txt}")

        if self.is_tunable:
            for rs_id, attr, prefix in (("#radio-profile", "selected_profile", "prof-"),
                                        ("#radio-sensitivity", "selected_sensitivity", "sens-")):
                try:
                    pressed = self.query_one(rs_id, RadioSet).pressed_button
                except Exception:  # noqa: BLE001
                    continue
                if pressed is not None and pressed.id:
                    setattr(self, attr, pressed.id.removeprefix(prefix))

    def _native_text(self, raw: str, label: str) -> str:
        if not raw:
            return ""
        try:
            return str(to_native(raw))
        except PathError as exc:
            self.form_errors.append(f"“{label}”路径无法识别：{exc}")
            return raw

    def _validate_step1(self) -> Optional[str]:
        required_map = {
            "assess": [("image", "正射遥感影像")],
            "infer": [("image", "正射遥感影像")],
            "invasion": [("image", "正射遥感影像")],
            "inspect": [("image", "待检正射影像")],
            "batch": [("input_dir", "影像输入目录")],
            "qc": [("source", "成果目录或文件")],
            "package": [("source", "已质检成果目录")],
            "summarize": [("source", "成果数据来源")],
            "compare": [("baseline", "基期成果来源"), ("current", "现期成果来源")],
            "evaluate": [("predictions", "模型预测成果"), ("ground_truth", "人工标注真值")],
        }
        reqs = required_map.get(self.op_key, [])
        missing = []
        for field_name, label in reqs:
            val = self.form_values.get(field_name)
            if not val or not str(val).strip():
                missing.append(f"{label} ({field_name})")
        if missing:
            return "以下必需参数尚未填写，请补充后再进入下一步：\n• " + "\n• ".join(missing)
        if self.form_errors:
            return "以下参数格式不对：\n• " + "\n• ".join(self.form_errors)
        if self.op_key == "summarize" and not self.form_values.get("zones") and not self.form_values.get("grid_size_m"):
            return "请选择“管理分区矢量”，或填写“规则网格边长”。"
        try:
            self._build_request_object()
        except ValidationError as exc:
            return request_error_message(exc)
        except ValueError as exc:
            return str(exc)
        return None

    def _build_request_object(self) -> BaseRequest:
        payload: dict[str, Any] = {}
        for k, v in self.form_values.items():
            if v in (None, ""):
                continue
            payload[k] = str(v) if isinstance(v, Path) else v

        app_state = self.app.state  # type: ignore
        if app_state.model_dir:
            payload["model_dir"] = app_state.model_dir
        if self.is_tunable:
            payload["profile"] = self.selected_profile
            payload["sensitivity"] = self.selected_sensitivity
        req_cls = REQUEST_TYPES[self.op_key]
        return req_cls.model_validate(payload)

    def _unacknowledged(self) -> list[str]:
        """预检里需要用户明确勾选“我已了解”、却还没勾的提醒。"""
        pending = []
        for idx, issue in enumerate(self.preflight_issues):
            if issue.level != WARNING or not issue.ack:
                continue
            try:
                checked = self.query_one(f"#ack-{idx}", Checkbox).value
            except Exception:  # noqa: BLE001
                checked = False
            if not checked:
                pending.append(issue.message.splitlines()[0])
        return pending

    # ------------------------------------------------------------ 事件
    @on(PathField.BrowseRequested)
    def handle_browse(self, event: PathField.BrowseRequested) -> None:
        def on_picked(picked_path: Optional[Path]) -> None:
            if picked_path:
                field_widget = self.query_one(f"#{event.field_id}", PathField)
                field_widget.value = to_display(picked_path)

        start_p = None
        if event.current_value:
            try:
                start_p = to_native(event.current_value)
            except PathError:
                start_p = None
        if start_p and not start_p.exists():
            start_p = start_p.parent if start_p.parent.exists() else None
        self.app.push_screen(PathPickerModal(start_path=start_p, is_dir_only=event.is_dir), on_picked)  # type: ignore

    @on(Button.Pressed, "#btn-sample")
    def handle_fill_sample(self) -> None:
        samples = _find_sample_path(self.op_key)
        if not samples:
            self.app.push_screen(MessageModal("无可用样例", "在工程目录下未找到对应预置演示数据，请手动输入路径或使用“浏览...”选取。"))
            return

        for k, v in samples.items():
            self.form_values[k] = v
            try:
                w = self.query_one(f"#field-{k}")
            except Exception:  # noqa: BLE001
                continue
            if isinstance(w, PathField):
                w.value = to_display(v)
            elif isinstance(w, Input):
                w.value = v
            elif isinstance(w, Select):
                w.value = v
        self.app.push_screen(MessageModal("已填入样例", "已自动填入预置演示数据路径，您可以直接点击“下一步”进行体验。"))

    @on(Button.Pressed, "#btn-next")
    def handle_next(self) -> None:
        self._collect_form_values()
        total_steps = len(self.steps)

        if self.current_step == 1:
            err = self._validate_step1()
            if err:
                self.app.push_screen(MessageModal(
                    "参数未填写完整", err,
                    detail="您可以点击输入框右侧的“浏览...”按钮选择本地文件，或点击“填入演示样例”一键填入演示数据。"
                ))
                return

        # 预检关卡拦截校验
        if self.current_step == self._preflight_step:
            if has_blocking(self.preflight_issues):
                self.app.push_screen(MessageModal("无法继续", "预检发现阻断项 (ERROR)，请修正后重试。"))  # type: ignore
                return
            pending = self._unacknowledged()
            if pending:
                self.app.push_screen(MessageModal(
                    "请先确认提醒事项", "以下提醒需要您勾选“我已了解”后才能继续：\n• " + "\n• ".join(pending)))  # type: ignore
                return

        if self.current_step < total_steps:
            self.render_step(self.current_step + 1)
            return

        # 最终确认：启动任务
        if self.prepared_task is None:
            self.app.push_screen(MessageModal("无法启动", "任务尚未准备好，请返回上一步检查参数。"))  # type: ignore
            return
        task_dir, rec = self.prepared_task
        if not start_task(self.app, task_dir, rec):
            return
        self._launched = True
        self.app.pop_screen()
        self.app.push_screen(RunningScreen(task_dir, rec))  # type: ignore

    @on(Button.Pressed, "#btn-prev")
    def handle_prev(self) -> None:
        self._collect_form_values()
        if self.current_step > 1:
            self.render_step(self.current_step - 1)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.app.pop_screen()

    @on(Button.Pressed, "#btn-back-home")
    def handle_back_home(self) -> None:
        self.app.action_goto_home()


class RunningScreen(Screen):
    """任务实时监控面板：消费 events.jsonl，驱动双轨进度条与高亮日志流。

    任务已由调用方（向导 / 结果页）启动；本界面只负责展示与取消。
    """

    BINDINGS = [
        Binding("escape", "go_back", "取消/返回", show=True),
    ]

    def __init__(self, task_dir: TaskDir, record: TaskRecord):
        super().__init__()
        self.task_dir = task_dir
        self.record = record
        self.progress_panel = ProgressPanel(id="run-progress-panel")
        self.log_panel = LogPanel(id="run-log-panel")
        self.poll_timer = None
        self._cancelling = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static(f"正在执行：{self.record.title}", id="header-title", markup=False)
            yield Static("", id="header-sub")
            yield Button("中断取消 (Esc)", id="btn-cancel-job", variant="error")

        with VerticalScroll(classes="content-container"):
            yield self.progress_panel
            yield Static("实时算法流日志：", classes="form-label")
            yield self.log_panel

        yield Footer()

    def on_mount(self) -> None:
        self.poll_timer = self.set_interval(0.2, self.poll_events)

    def on_unmount(self) -> None:
        if self.poll_timer is not None:
            self.poll_timer.stop()
            self.poll_timer = None

    def action_go_back(self) -> None:
        self.cancel_job()

    def _render_events(self, events: list[dict[str, Any]]) -> None:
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
                msg = Text()
                msg.append(f"[{lvl}] ", style=f"bold {col}")
                msg.append(str(ev.get("text", "")))
                self.log_panel.write(msg)

    def poll_events(self) -> None:
        app_state = self.app.state  # type: ignore
        self._render_events(app_state.job.poll())

        if not app_state.job.running:
            if self.poll_timer is not None:
                self.poll_timer.stop()
                self.poll_timer = None
            self._render_events(app_state.job.poll())  # 进程退出前最后写出的事件
            app_state.job.finalize()
            self.app.pop_screen()
            self.app.push_screen(ResultScreen(self.task_dir.task_id))  # type: ignore

    def _cancel_in_thread(self) -> None:
        """cancel() 会阻塞到 worker 退出（最长约 10 秒），放在线程里，界面保持响应。"""
        self.app.state.job.cancel()  # type: ignore

    @on(Button.Pressed, "#btn-cancel-job")
    def cancel_job(self) -> None:
        if self._cancelling:
            return

        def on_confirmed(yes: Optional[bool]) -> None:
            if yes and not self._cancelling:
                self._cancelling = True
                self.progress_panel.stage_label.update("正在安全中止，请稍候...")
                self.run_worker(self._cancel_in_thread, thread=True, exclusive=False)

        self.app.push_screen(ConfirmModal("终止任务确认", "确定要中断并取消当前后台计算进程吗？"), on_confirmed)  # type: ignore


class ResultScreen(Screen):
    """成果展示与指标卡片页面。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回首页", show=True),
        Binding("enter", "go_back", "返回首页", show=False),
    ]

    def __init__(self, task_id: str):
        super().__init__()
        self.task_id = task_id
        self.record: Optional[TaskRecord] = None

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        t_dir = TaskDir(app_state.workspace.tasks_dir / self.task_id)
        try:
            rec = t_dir.load()
        except (OSError, ValueError):
            with Horizontal(id="header-bar"):
                yield Static("作业结果", id="header-title")
            with VerticalScroll(classes="content-container"):
                yield Static("❌ 找不到该任务的记录（task.json 缺失或损坏）。", markup=False)
                with Horizontal(classes="modal-buttons"):
                    yield Button("返回首页 (Esc)", id="btn-home", variant="default")
            yield Footer()
            return
        self.record = rec

        with Horizontal(id="header-bar"):
            yield Static(f"作业结果：{rec.title}", id="header-title", markup=False)
            yield StatusBadge(rec.state, rec.state_label)

        with VerticalScroll(classes="content-container"):
            if rec.error:
                yield Static(f"❌ {rec.error.title}", classes="modal-title", markup=False)
                yield Static(f"原因：{rec.error.reason}", markup=False)
                if rec.error.hint:
                    yield Static(f"建议：{rec.error.hint}", classes="form-hint", markup=False)
                if rec.error.detail:
                    yield Static(f"详细信息：{rec.error.detail}", classes="form-hint", markup=False)
            elif rec.is_active:
                yield Static("该任务尚未结束（排队中或仍在运行）。", markup=False)
            else:
                yield Static("核心解译指标看板：", classes="section-title")
                res = rec.result or {}
                highlights = res.get("highlights", [])
                with Grid(id="cards-grid"):
                    for item in highlights:
                        yield MetricCard(item.get("label", ""), item.get("value", ""))
                if res and not res.get("ok", True):
                    yield Static("⚠ 任务已执行完毕，但业务检查未通过（如质检/精度门禁），请查看成果目录中的报告。", markup=False)

            yield Static(f"\n成果目录：{to_display(t_dir.output_dir)}", classes="form-hint", markup=False)
            if rec.cli:
                yield Static(f"等效命令：{rec.cli}", classes="form-hint", markup=False)

            yield Static("\n产物与交付操作：", classes="form-label")
            with Horizontal(classes="modal-buttons"):
                yield Button("打开成果文件夹", id="btn-open-explorer", variant="primary")
                if not rec.is_active:
                    if rec.operation == "batch" and rec.state in ("cancelled", "interrupted", "failed"):
                        yield Button("继续未完成的影像", id="btn-resume", variant="warning")
                    yield Button("用相同参数重新运行", id="btn-rerun", variant="default")
                yield Button("返回首页 (Esc)", id="btn-home", variant="default")

        yield Footer()

    def action_go_back(self) -> None:
        self.go_home()

    @on(Button.Pressed, "#btn-open-explorer")
    def open_folder(self) -> None:
        app_state = self.app.state  # type: ignore
        t_dir = TaskDir(app_state.workspace.tasks_dir / self.task_id)
        success = open_in_explorer(t_dir.output_dir)
        if not success:
            self.app.push_screen(MessageModal(
                "成果文件夹路径",
                f"当前环境无法直接唤起图形文件管理器。\n成果目录实际物理路径如下：\n{to_display(t_dir.output_dir)}"
            ))

    def _launch(self, task_dir: TaskDir, record: TaskRecord) -> bool:
        if not start_task(self.app, task_dir, record):
            return False
        self.app.pop_screen()
        self.app.push_screen(RunningScreen(task_dir, record))  # type: ignore
        return True

    @on(Button.Pressed, "#btn-rerun")
    def rerun(self) -> None:
        app_state = self.app.state  # type: ignore
        try:
            task_dir, record = prepare_rerun(
                TaskStore(app_state.workspace.tasks_dir), TaskDir(app_state.workspace.tasks_dir / self.task_id),
                app_version=__version__,
            )
        except Exception as exc:  # noqa: BLE001
            msg = explain(exc)
            self.app.push_screen(MessageModal(msg.title, msg.reason, msg.hint))  # type: ignore
            return
        if not self._launch(task_dir, record):
            shutil.rmtree(task_dir.path, ignore_errors=True)

    @on(Button.Pressed, "#btn-resume")
    def resume(self) -> None:
        app_state = self.app.state  # type: ignore
        task_dir = TaskDir(app_state.workspace.tasks_dir / self.task_id)
        try:
            record = prepare_resume(task_dir, "resume")
        except Exception as exc:  # noqa: BLE001
            msg = explain(exc)
            self.app.push_screen(MessageModal(msg.title, msg.reason, msg.hint))  # type: ignore
            return
        self._launch(task_dir, record)

    @on(Button.Pressed, "#btn-home")
    def go_home(self) -> None:
        self.app.action_goto_home()


class HistoryScreen(Screen):
    """历史任务清单总览页面。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回首页", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("历史作业任务中心", id="header-title")
            yield Static("", id="header-sub")
            yield Button("返回首页 (Esc)", id="btn-back-home")

        with VerticalScroll(classes="content-container"):
            yield DataTable(id="history-table", cursor_type="row")

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#history-table", DataTable)
        table.add_columns("任务ID", "类型", "名称", "状态", "创建时间")
        app_state = self.app.state  # type: ignore
        store = TaskStore(app_state.workspace.tasks_dir)
        for t_dir, rec in store.list_tasks():
            table.add_row(rec.task_id, operation_label(rec.operation), rec.title, rec.state_label, rec.created_at, key=rec.task_id)

    def action_go_back(self) -> None:
        self.go_back()

    @on(DataTable.RowSelected, "#history-table")
    def select_history_row(self, event: DataTable.RowSelected) -> None:
        task_id = str(event.row_key.value)
        self.app.push_screen(ResultScreen(task_id))  # type: ignore

    @on(Button.Pressed, "#btn-back-home")
    def go_back(self) -> None:
        self.app.pop_screen()


class PresetsScreen(Screen):
    """我的方案管理页面。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("我的方案配置中心", id="header-title")
            yield Static("", id="header-sub")
            yield Button("新建方案", id="btn-create-scheme", variant="primary")
            yield Button("删除所选", id="btn-delete-scheme", variant="warning")
            yield Button("返回 (Esc)", id="btn-back")

        with VerticalScroll(classes="content-container"):
            yield DataTable(id="schemes-table", cursor_type="row")

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#schemes-table", DataTable)
        table.add_columns("方案名", "速度档位", "灵敏度", "备注说明", "创建时间")
        self.refresh_schemes()

    def action_go_back(self) -> None:
        self.go_back()

    def refresh_schemes(self) -> None:
        table = self.query_one("#schemes-table", DataTable)
        table.clear()
        app_state = self.app.state  # type: ignore
        for sc in app_state.workspace.list_schemes():
            table.add_row(sc.name, PROFILES[sc.profile].label, SENSITIVITIES[sc.sensitivity].label, sc.note or "无", sc.created_at, key=sc.name)

    @on(Button.Pressed, "#btn-create-scheme")
    def create_scheme(self) -> None:
        def on_done(scheme: Optional[Scheme]) -> None:
            if scheme:
                self.app.state.workspace.save_scheme(scheme)  # type: ignore
                self.refresh_schemes()

        self.app.push_screen(SchemeModal(), on_done)  # type: ignore

    @on(Button.Pressed, "#btn-delete-scheme")
    def delete_scheme(self) -> None:
        table = self.query_one("#schemes-table", DataTable)
        if table.row_count == 0:
            return
        name = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)

        def on_confirm(yes: Optional[bool]) -> None:
            if yes:
                self.app.state.workspace.delete_scheme(name)  # type: ignore
                self.refresh_schemes()

        self.app.push_screen(ConfirmModal("删除方案", f"确定删除方案“{name}”吗？"), on_confirm)  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class DiagnosticsScreen(Screen):
    """环境体检与诊断包一键生成页面。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="header-bar"):
            yield Static("运行计算环境自检", id="header-title")
            yield Static("", id="header-sub")
            yield Button("生成一键诊断包(ZIP)", id="btn-export-pack", variant="primary")
            yield Button("返回 (Esc)", id="btn-back")

        with VerticalScroll(classes="content-container", id="diag-body"):
            yield Static("正在探测软硬件环境与模型权重状态...", id="diag-status")

        yield Footer()

    def on_mount(self) -> None:
        self.run_diag()

    def action_go_back(self) -> None:
        self.go_back()

    @work(thread=True)
    def run_diag(self) -> None:
        """环境自检放到 worker 子进程里做（界面进程不加载 torch），结果与向导预检共用。"""
        app_state = self.app.state  # type: ignore
        result = app_state.collect_environment()

        def update_ui() -> None:
            if not self.is_attached:  # 巡检期间用户已经离开本页
                return
            body = self.query_one("#diag-body", VerticalScroll)
            body.remove_children()
            payload = result.get("payload") or {}
            if "assessment" not in payload:
                err = result.get("error") or {}
                body.mount(Static("❌ 环境自检未能完成", classes="section-title"))
                body.mount(Static(f"{err.get('title', '')}：{err.get('reason', '')}", markup=False))
                body.mount(Static(f"{err.get('hint', '')}\n{err.get('detail', '')}", classes="form-hint", markup=False))
                return
            assessment, snapshot = payload["assessment"], payload["snapshot"]
            body.mount(Static(f"准备度评估结论：{assessment['label']}", classes="section-title", markup=False))
            for item in assessment["suggestions"]:
                body.mount(Static(f"• {item}", markup=False))
            body.mount(Static("\n运行资源：", classes="section-title"))
            gpu = f"{snapshot['gpu_name']} · {snapshot['gpu_memory_gb']} GB 显存" if snapshot.get("gpu_name") else "未检测到可用显卡"
            body.mount(Static(f"  - 显卡: {gpu}", markup=False))
            body.mount(Static(f"  - 磁盘余量: {snapshot['disk_free_gb']} GB / {snapshot['disk_total_gb']} GB", markup=False))
            body.mount(Static("\n模型文件（实际使用的完整路径）：", classes="section-title"))
            for model in snapshot.get("models", []):
                mark = "✓ 已就绪" if model["exists"] else "✗ 未找到"
                body.mount(Static(f"  - {model['label']}: {mark}\n      {to_display(model['path']) if model['path'] else '未配置'}", markup=False))
            body.mount(Static("\n底层依赖清单：", classes="section-title"))
            for k, v in snapshot["dependencies"].items():
                body.mount(Static(f"  - {k}: {v}", markup=False))

        self.app.call_from_thread(update_ui)

    @on(Button.Pressed, "#btn-export-pack")
    def export_pack(self) -> None:
        from ..service.diagnostics_pack import export_diagnostics

        app_state = self.app.state  # type: ignore
        pack_path = export_diagnostics(app_state.workspace, app_version=__version__, environment=app_state.env)
        self.app.push_screen(MessageModal("诊断包生成成功", f"文件已保存至：\n{to_display(pack_path)}\n请将该压缩包发送给技术支持。"))  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class SettingsScreen(Screen):
    """全局设置页面。"""

    BINDINGS = [
        Binding("escape", "go_back", "返回", show=True),
    ]

    def compose(self) -> ComposeResult:
        app_state = self.app.state  # type: ignore
        sett = app_state.workspace.load_settings()

        with Horizontal(id="header-bar"):
            yield Static("系统全局设置", id="header-title")
            yield Static("", id="header-sub")
            yield Button("返回 (Esc)", id="btn-back")

        with VerticalScroll(classes="content-container"):
            yield Static("工作区所在路径 (修改并保存可切换到新工作区)：", classes="form-label")
            yield PathField(value=to_display(app_state.workspace.root), is_dir=True, id="setting-workspace-dir")

            yield Static("\n模型权重存放目录 (留空使用默认)：", classes="form-label")
            yield PathField(value=to_display(sett.model_dir or ""), is_dir=True, id="setting-model-dir")

            yield Static("\n界面视觉主题风格：", classes="form-label")
            yield Select([("红树林深绿 (Dark)", "mangrove-dark"), ("海岸清新浅色 (Light)", "mangrove-light")],
                         value=sett.theme, id="setting-theme", allow_blank=False)

            with Horizontal(classes="modal-buttons"):
                yield Button("保存设置", variant="primary", id="btn-save-settings")

        yield Footer()

    def action_go_back(self) -> None:
        self.go_back()

    @on(PathField.BrowseRequested)
    def handle_browse(self, event: PathField.BrowseRequested) -> None:
        def on_picked(picked_path: Optional[Path]) -> None:
            if picked_path:
                field_widget = self.query_one(f"#{event.field_id}", PathField)
                field_widget.value = to_display(picked_path)

        start_p = to_native(event.current_value) if event.current_value else None
        if start_p and not start_p.exists():
            start_p = start_p.parent if start_p.parent.exists() else None
        self.app.push_screen(PathPickerModal(start_path=start_p, is_dir_only=True), on_picked)  # type: ignore

    @on(Button.Pressed, "#btn-save-settings")
    def save_settings(self) -> None:
        app_state = self.app.state  # type: ignore
        ws_input = self.query_one("#setting-workspace-dir", PathField).value.strip()
        model_input = self.query_one("#setting-model-dir", PathField).value.strip()
        theme_val = self.query_one("#setting-theme", Select).value

        try:
            native_model = to_native(model_input) if model_input else None
            native_ws = to_native(ws_input) if ws_input else None
        except PathError as exc:
            self.app.push_screen(MessageModal("路径无法识别", str(exc)))  # type: ignore
            return
        if native_model is not None and not native_model.is_dir():
            self.app.push_screen(MessageModal("模型目录不存在", f"找不到文件夹：{to_display(native_model)}", "请重新选择存放 .pt 模型文件的文件夹，或留空。"))  # type: ignore
            return

        switched = False
        if native_ws is not None and native_ws != app_state.workspace.root:
            try:
                new_ws = Workspace.init(native_ws)
                app_state.set_workspace(new_ws)
            except WorkspaceError as exc:
                self.app.push_screen(MessageModal("无法切换工作区", str(exc)))  # type: ignore
                return
            remember_workspace(new_ws.root)
            switched = True

        app_state.workspace.update_settings(
            model_dir=str(native_model) if native_model else None,
            theme=str(theme_val),
        )
        app_state.env = None  # 模型目录变了，环境自检结果作废
        self.app.refresh_environment()  # type: ignore
        self.app.theme = str(theme_val)
        msg = "工作区已切换并更新设置。" if switched else "工作区设置已成功更新。"
        self.app.push_screen(MessageModal("设置已保存", msg))  # type: ignore

    @on(Button.Pressed, "#btn-back")
    def go_back(self) -> None:
        self.app.pop_screen()


class FirstRunScreen(Screen):
    """引导配置/确认工作区路径。"""

    BINDINGS = [
        Binding("escape", "quit_app", "退出系统", show=True),
        Binding("q", "quit_app", "退出系统", show=True),
    ]

    def __init__(self, default_ws: Optional[str] = None):
        super().__init__()
        if default_ws:
            self.default_ws = default_ws
        else:
            drives = windows_drives()
            self.default_ws = f"{drives[0][0]}\\mhi_workspace" if drives else str(Path.home() / "mhi_workspace")

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog-wide"):
            yield Static("🌿 mds-HI 红树林智能监测系统 · 工作区配置", classes="modal-title")
            yield Static("请确认或设置用于存储成果数据、解译日志与配置的工作区目录 (推荐置于 Windows 固定磁盘):")
            yield PathField(value=self.default_ws, is_dir=True, id="first-run-ws")
            with Horizontal(classes="modal-buttons"):
                yield Button("退出系统 (q / Esc)", variant="default", id="btn-quit-firstrun")
                yield Button("进入系统 (Enter)", variant="primary", id="btn-init-ws")

        yield Footer()

    def action_quit_app(self) -> None:
        self.app.action_quit_app()

    @on(Button.Pressed, "#btn-quit-firstrun")
    def handle_quit(self) -> None:
        self.app.action_quit_app()

    @on(PathField.BrowseRequested)
    def handle_browse(self, event: PathField.BrowseRequested) -> None:
        def on_picked(picked_path: Optional[Path]) -> None:
            if picked_path:
                field_widget = self.query_one(f"#{event.field_id}", PathField)
                field_widget.value = to_display(picked_path)

        start_p = to_native(event.current_value) if event.current_value else None
        if start_p and not start_p.exists():
            start_p = start_p.parent if start_p.parent.exists() else None
        self.app.push_screen(PathPickerModal(start_path=start_p, is_dir_only=True), on_picked)  # type: ignore

    @on(Button.Pressed, "#btn-init-ws")
    def do_init(self) -> None:
        p_str = self.query_one("#first-run-ws", PathField).value.strip()
        if not p_str:
            self.app.push_screen(MessageModal("路径不能为空", "请输入或选择有效的工作区目录路径。"))  # type: ignore
            return
        try:
            ws = Workspace.init(to_native(p_str))
        except (PathError, WorkspaceError) as exc:
            self.app.push_screen(MessageModal("无法使用该工作区", str(exc)))  # type: ignore
            return
        remember_workspace(ws.root)
        self.app.state.set_workspace(ws)  # type: ignore
        sett = ws.load_settings()
        self.app.theme = sett.theme if sett.theme in ("mangrove-dark", "mangrove-light") else "mangrove-dark"
        self.app.pop_screen()
        self.app.push_screen(HomeScreen())  # type: ignore
