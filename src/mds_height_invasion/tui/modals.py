"""对话框与模态窗口实现。"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Label, Select, Static

from ..service.paths import automount_root, is_wsl, to_display, to_native, windows_drives
from ..service.presets import PROFILES, SENSITIVITIES
from ..service.workspace import Scheme


class ConfirmModal(ModalScreen[bool]):
    """操作二次确认弹窗。支持 Esc 取消与 Enter 确认。"""

    BINDINGS = [
        Binding("escape", "cancel", "取消", show=True),
        Binding("enter", "confirm", "确定", show=True),
    ]
    AUTO_FOCUS = "#btn-yes"

    def __init__(self, title: str, message: str, yes_label: str = "确定", no_label: str = "取消"):
        super().__init__()
        self.modal_title = title
        self.msg = message
        self.yes_label = yes_label
        self.no_label = no_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Static(self.modal_title, classes="modal-title")
            yield Static(self.msg)
            with Horizontal(classes="modal-buttons"):
                yield Button(self.no_label, variant="default", id="btn-no")
                yield Button(self.yes_label, variant="primary", id="btn-yes")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-yes")
    def handle_yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-no")
    def handle_no(self) -> None:
        self.dismiss(False)


class MessageModal(ModalScreen[None]):
    """消息提示与错误详情弹窗。支持 Esc/Enter 快速关闭。"""

    BINDINGS = [
        Binding("escape", "close", "关闭", show=True),
        Binding("enter", "close", "确定", show=True),
        Binding("space", "close", "关闭", show=False),
    ]
    AUTO_FOCUS = "#btn-ok"

    def __init__(self, title: str, message: str, detail: str = ""):
        super().__init__()
        self.modal_title = title
        self.msg = message
        self.detail = detail

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog-wide"):
            yield Static(self.modal_title, classes="modal-title", markup=False)
            yield Static(self.msg, markup=False)
            if self.detail:
                yield Static("\n详细信息：", classes="form-label", markup=False)
                yield Static(self.detail, classes="form-hint", markup=False)
            with Horizontal(classes="modal-buttons"):
                yield Button("我知道了 (Enter / Esc)", variant="primary", id="btn-ok")

    def action_close(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-ok")
    def handle_ok(self) -> None:
        self.dismiss(None)


class TextPromptModal(ModalScreen[Optional[str]]):
    """单行文本输入弹窗。支持 Esc 取消与 Enter 提交。"""

    BINDINGS = [
        Binding("escape", "cancel", "取消", show=True),
    ]

    def __init__(self, title: str, default: str = "", placeholder: str = ""):
        super().__init__()
        self.modal_title = title
        self.input_widget = Input(value=default, placeholder=placeholder, id="prompt-input")

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Static(self.modal_title, classes="modal-title")
            yield self.input_widget
            with Horizontal(classes="modal-buttons"):
                yield Button("取消 (Esc)", variant="default", id="btn-cancel")
                yield Button("保存 (Enter)", variant="primary", id="btn-save")

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Input.Submitted, "#prompt-input")
    def on_input_submit(self) -> None:
        self.handle_save()

    @on(Button.Pressed, "#btn-save")
    def handle_save(self) -> None:
        val = self.input_widget.value.strip()
        self.dismiss(val if val else None)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.dismiss(None)


class SchemeModal(ModalScreen[Optional[Scheme]]):
    """新建“我的方案”：名称 + 速度档位 + 识别灵敏度 + 备注。"""

    BINDINGS = [
        Binding("escape", "cancel", "取消", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Static("新建方案", classes="modal-title")
            yield Static("方案名称：", classes="form-label")
            yield Input(placeholder="例如：海滩精细巡检", id="scheme-name")
            yield Static("速度档位：", classes="form-label")
            yield Select([(f"{c.label}：{c.description}", k) for k, c in PROFILES.items()],
                         value="standard", id="scheme-profile", allow_blank=False)
            yield Static("识别灵敏度：", classes="form-label")
            yield Select([(f"{c.label}：{c.description}", k) for k, c in SENSITIVITIES.items()],
                         value="standard", id="scheme-sensitivity", allow_blank=False)
            yield Static("备注（可选）：", classes="form-label")
            yield Input(id="scheme-note")
            with Horizontal(classes="modal-buttons"):
                yield Button("取消 (Esc)", variant="default", id="btn-cancel")
                yield Button("保存", variant="primary", id="btn-save")

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-save")
    def handle_save(self) -> None:
        name = self.query_one("#scheme-name", Input).value.strip()
        if not name:
            self.query_one("#scheme-name", Input).focus()
            self.notify("请先填写方案名称", severity="warning")
            return
        self.dismiss(Scheme(
            name=name,
            profile=str(self.query_one("#scheme-profile", Select).value),  # type: ignore[arg-type]
            sensitivity=str(self.query_one("#scheme-sensitivity", Select).value),  # type: ignore[arg-type]
            note=self.query_one("#scheme-note", Input).value.strip(),
        ))


class FilteredDirectoryTree(DirectoryTree):
    """按扩展名和目标类型过滤的文件目录树。"""

    def __init__(self, path: Path, is_dir_only: bool = False, valid_exts: Optional[set[str]] = None):
        super().__init__(path)
        self.is_dir_only = is_dir_only
        self.valid_exts = {e.lower() for e in (valid_exts or set())}

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        for p in paths:
            if p.name.startswith(".") and p.name != ".":
                continue
            if p.is_dir():
                yield p
            elif not self.is_dir_only:
                if not self.valid_exts or p.suffix.lower() in self.valid_exts:
                    yield p


class PathPickerModal(ModalScreen[Optional[Path]]):
    """支持盘符切换、目录展开导航与手动路径编辑的文件/文件夹选择器。"""

    BINDINGS = [
        Binding("escape", "cancel", "取消", show=True),
    ]

    def __init__(self, start_path: Optional[Path] = None, is_dir_only: bool = False, valid_exts: Optional[set[str]] = None):
        super().__init__()
        self.is_dir_only = is_dir_only
        self.valid_exts = valid_exts
        self.drives = windows_drives() if is_wsl() else []
        initial_root = start_path if (start_path and start_path.is_dir()) else (self.drives[0][1] if self.drives else Path.home())
        self.current_root = initial_root
        self.selected_path: Optional[Path] = initial_root
        self.dir_tree: Optional[FilteredDirectoryTree] = None
        self.path_input = Input(value=to_display(initial_root), placeholder="可在此直接修改或粘贴路径 (Enter 确认)", id="picker-path-input")

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog-wide"):
            tip = "选择目标文件夹" if self.is_dir_only else "选择文件或文件夹 (双击文件可直接确认选择)"
            yield Static(f"{tip} (Esc 取消):", classes="modal-title")
            with Horizontal(classes="form-group"):
                if self.drives:
                    for name, p in self.drives:
                        yield Button(name, id=f"drive-{name[0].lower()}")
                yield Button("用户主目录", id="drive-home")
            self.dir_tree = FilteredDirectoryTree(self.current_root, is_dir_only=self.is_dir_only, valid_exts=self.valid_exts)
            yield self.dir_tree
            yield Static("当前路径 (支持在树中点击展开选择，亦可直接修改或粘贴路径):", classes="form-label")
            yield self.path_input
            with Horizontal(classes="modal-buttons"):
                yield Button("取消 (Esc)", id="btn-cancel")
                yield Button("确定选择 (Enter)", variant="primary", id="btn-ok")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _sync_display(self, p: Path) -> None:
        self.selected_path = p
        self.path_input.value = to_display(p)

    @on(DirectoryTree.FileSelected)
    def handle_file_double_click(self, event: DirectoryTree.FileSelected) -> None:
        """用户在树中双击或按回车选择文件时直接确认关闭。"""
        if not self.is_dir_only:
            self.dismiss(event.path)
        else:
            self._sync_display(event.path)

    @on(DirectoryTree.DirectorySelected)
    def handle_dir_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        """用户在树中点击或回车选中目录时同步更新。"""
        self._sync_display(event.path)

    @on(DirectoryTree.NodeHighlighted)
    def handle_node_highlighted(self, event: DirectoryTree.NodeHighlighted) -> None:
        """光标在树中上下移动时实时跟随。"""
        if event.node and event.node.data and hasattr(event.node.data, "path"):
            p = event.node.data.path
            self._sync_display(p)

    @on(Input.Submitted, "#picker-path-input")
    def on_input_submit(self) -> None:
        self.confirm_selection()

    def confirm_selection(self) -> None:
        raw_val = self.path_input.value.strip()
        if raw_val:
            try:
                native_p = to_native(raw_val)
                self.dismiss(native_p)
                return
            except Exception:
                pass
        self.dismiss(self.selected_path or self.current_root)

    @on(Button.Pressed)
    def handle_button(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("drive-"):
            drv = btn_id.replace("drive-", "")
            target = Path.home() if drv == "home" else next((p for name, p in self.drives if name[0].lower() == drv), None)
            if target and target.is_dir() and self.dir_tree:
                self.current_root = target
                self.dir_tree.path = target
                self._sync_display(target)
        elif btn_id == "btn-ok":
            self.confirm_selection()
        elif btn_id == "btn-cancel":
            self.dismiss(None)
