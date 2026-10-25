"""对话框与模态窗口实现。"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Label, Static

from ..service.paths import automount_root, is_wsl, to_display, windows_drives


class ConfirmModal(ModalScreen[bool]):
    """操作二次确认弹窗。"""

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

    @on(Button.Pressed, "#btn-yes")
    def handle_yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-no")
    def handle_no(self) -> None:
        self.dismiss(False)


class MessageModal(ModalScreen[None]):
    """消息提示与错误详情弹窗。"""

    def __init__(self, title: str, message: str, detail: str = ""):
        super().__init__()
        self.modal_title = title
        self.msg = message
        self.detail = detail

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog-wide"):
            yield Static(self.modal_title, classes="modal-title")
            yield Static(self.msg)
            if self.detail:
                yield Static("\n详细信息：", classes="form-label")
                yield Static(self.detail, classes="form-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("我知道了", variant="primary", id="btn-ok")

    @on(Button.Pressed, "#btn-ok")
    def handle_ok(self) -> None:
        self.dismiss(None)


class TextPromptModal(ModalScreen[Optional[str]]):
    """单行文本输入弹窗（例如保存自定义方案名称）。"""

    def __init__(self, title: str, default: str = "", placeholder: str = ""):
        super().__init__()
        self.modal_title = title
        self.input_widget = Input(value=default, placeholder=placeholder)

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog"):
            yield Static(self.modal_title, classes="modal-title")
            yield self.input_widget
            with Horizontal(classes="modal-buttons"):
                yield Button("取消", variant="default", id="btn-cancel")
                yield Button("保存", variant="primary", id="btn-save")

    @on(Button.Pressed, "#btn-save")
    def handle_save(self) -> None:
        val = self.input_widget.value.strip()
        self.dismiss(val if val else None)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.dismiss(None)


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
    """支持盘符切换与文件过滤的树状选择器。"""

    def __init__(self, start_path: Optional[Path] = None, is_dir_only: bool = False, valid_exts: Optional[set[str]] = None):
        super().__init__()
        self.is_dir_only = is_dir_only
        self.valid_exts = valid_exts
        self.drives = windows_drives() if is_wsl() else []
        self.current_root = start_path if (start_path and start_path.is_dir()) else (self.drives[0][1] if self.drives else Path.home())
        self.tree: Optional[FilteredDirectoryTree] = None
        self.selected_path: Optional[Path] = None
        self.path_display = Static("")

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-dialog-wide"):
            yield Static("选择文件或文件夹 (可在顶部点击盘符切换根目录):", classes="modal-title")
            with Horizontal(classes="form-group"):
                if self.drives:
                    for name, p in self.drives:
                        yield Button(name, id=f"drive-{name[0].lower()}")
                yield Button("WSL用户目录", id="drive-home")
            self.tree = FilteredDirectoryTree(self.current_root, is_dir_only=self.is_dir_only, valid_exts=self.valid_exts)
            yield self.tree
            self.path_display.update(f"当前选中: {to_display(self.current_root)}")
            yield self.path_display
            with Horizontal(classes="modal-buttons"):
                yield Button("取消", id="btn-cancel")
                yield Button("确定选择", variant="primary", id="btn-ok")

    @on(DirectoryTree.NodeSelected)
    def handle_select(self, event: DirectoryTree.NodeSelected) -> None:
        p = event.node.data.path
        self.selected_path = p
        self.path_display.update(f"当前选中: {to_display(p)}")

    @on(Button.Pressed)
    def handle_button(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("drive-"):
            drv = btn_id.replace("drive-", "")
            target = Path.home() if drv == "home" else next((p for name, p in self.drives if name[0].lower() == drv), None)
            if target and target.is_dir() and self.tree:
                self.current_root = target
                self.tree.path = target
                self.path_display.update(f"切换至: {to_display(target)}")
        elif btn_id == "btn-ok":
            self.dismiss(self.selected_path or self.current_root)
        elif btn_id == "btn-cancel":
            self.dismiss(None)
