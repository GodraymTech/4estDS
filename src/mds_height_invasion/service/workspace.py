"""工作区：配置、“我的方案”、日志、任务成果的统一落脚点，以及跨窗口的运行锁。

目录布局（建议放在 Windows 盘上，WSL 重装或镜像更新都不会丢数据）::

    <工作区>/
      workspace.json      工作区设置（模型目录、主题…）
      方案/*.yaml         “我的方案”
      成果/<任务目录>/    每个任务一个目录，见 tasks.py
      日志/               任务日志、界面日志
      诊断包/             导出的诊断压缩包
      .mhi/running.lock   运行锁（同一时间只允许一个运行中的任务）
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import platformdirs
import yaml
from pydantic import BaseModel, Field

from .paths import sanitize_name
from .presets import ProfileKey, SensitivityKey

SETTINGS_FILE = "workspace.json"
LOCK_STALE_SECONDS = 120.0
HEARTBEAT_SECONDS = 10.0


class WorkspaceError(RuntimeError):
    """工作区不可用；消息可直接展示给用户。"""


class WorkspaceBusy(WorkspaceError):
    """另一个窗口正在运行任务。"""

    def __init__(self, info: "LockInfo"):
        label = info.title or info.task_id
        super().__init__(f"另一个窗口正在运行任务：{label}。请等它结束，或在那个窗口里取消后再试。")
        self.info = info


class WorkspaceSettings(BaseModel):
    schema_version: int = 1
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    model_dir: Optional[str] = None
    theme: str = "mangrove-dark"


class LockInfo(BaseModel):
    pid: int
    boot_id: str = ""
    task_id: str
    title: str = ""
    started_at: float
    heartbeat: float


class Scheme(BaseModel):
    """“我的方案”：档位 + 灵敏度 + 高级参数覆盖（配置键 → 取值）。"""

    name: str
    profile: ProfileKey = "standard"
    sensitivity: SensitivityKey = "standard"
    advanced: dict[str, Any] = Field(default_factory=dict)
    note: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def pid_alive(pid: Optional[int]) -> bool:
    """进程是否仍然存活（无权限视为存活）。"""
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def worker_alive(pid: Optional[int]) -> bool:
    """pid 存活且确实是 worker 进程（避免 PID 被复用后误判）。"""
    if not pid_alive(pid):
        return False
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", errors="ignore")
    except OSError:
        return True
    return "mds_height_invasion.service.worker" in cmdline


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _write_json_atomic(path: Path, payload: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class RunLock:
    """已获得的运行锁；窗口运行任务期间需定期 ``heartbeat()``。"""

    def __init__(self, workspace: "Workspace", info: LockInfo):
        self._workspace = workspace
        self.info = info

    def heartbeat(self) -> None:
        self.info.heartbeat = time.time()
        try:
            _write_json_atomic(self._workspace.lock_path, self.info.model_dump())
        except OSError:
            pass

    def release(self) -> None:
        current = self._workspace.read_lock()
        if current is not None and current.pid == self.info.pid and current.task_id == self.info.task_id:
            try:
                self._workspace.lock_path.unlink()
            except FileNotFoundError:
                pass


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    # ---- 目录 ----
    @property
    def tasks_dir(self) -> Path:
        return self.root / "成果"

    @property
    def logs_dir(self) -> Path:
        return self.root / "日志"

    @property
    def schemes_dir(self) -> Path:
        return self.root / "方案"

    @property
    def packs_dir(self) -> Path:
        return self.root / "诊断包"

    @property
    def meta_dir(self) -> Path:
        return self.root / ".mhi"

    @property
    def tmp_dir(self) -> Path:
        return self.meta_dir / "tmp"

    @property
    def lock_path(self) -> Path:
        return self.meta_dir / "running.lock"

    @property
    def settings_path(self) -> Path:
        return self.root / SETTINGS_FILE

    # ---- 创建 / 打开 ----
    @classmethod
    def is_workspace(cls, root: str | Path) -> bool:
        return (Path(root) / SETTINGS_FILE).is_file()

    @classmethod
    def init(cls, root: str | Path, *, model_dir: Optional[str] = None) -> "Workspace":
        """创建（或补全）工作区；顺带验证目录可写。"""
        workspace = cls(root)
        try:
            for directory in (workspace.root, workspace.tasks_dir, workspace.logs_dir, workspace.schemes_dir,
                              workspace.packs_dir, workspace.meta_dir, workspace.tmp_dir):
                directory.mkdir(parents=True, exist_ok=True)
            probe = workspace.meta_dir / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            raise WorkspaceError(f"无法在该位置创建工作区（{exc.strerror or exc}）。请换一个有写入权限、空间充足的磁盘位置。") from exc
        if workspace.settings_path.exists():
            workspace.load_settings()
            if model_dir:
                workspace.update_settings(model_dir=model_dir)
        else:
            workspace.save_settings(WorkspaceSettings(model_dir=model_dir))
        return workspace

    @classmethod
    def open(cls, root: str | Path) -> "Workspace":
        workspace = cls(root)
        if not workspace.settings_path.is_file():
            raise WorkspaceError(f"这个文件夹不是 mhi 工作区（缺少 {SETTINGS_FILE}）。")
        workspace.load_settings()
        for directory in (workspace.tasks_dir, workspace.logs_dir, workspace.schemes_dir,
                          workspace.packs_dir, workspace.meta_dir, workspace.tmp_dir):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise WorkspaceError(f"工作区目录不可写：{directory}（{exc.strerror or exc}）") from exc
        return workspace

    # ---- 设置 ----
    def load_settings(self) -> WorkspaceSettings:
        try:
            return WorkspaceSettings.model_validate_json(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WorkspaceError(f"工作区设置文件损坏：{self.settings_path}") from exc

    def save_settings(self, settings: WorkspaceSettings) -> None:
        _write_json_atomic(self.settings_path, settings.model_dump())

    def update_settings(self, **fields: Any) -> WorkspaceSettings:
        settings = self.load_settings()
        for key, value in fields.items():
            setattr(settings, key, value)
        self.save_settings(settings)
        return settings

    # ---- 运行锁 ----
    def read_lock(self) -> Optional[LockInfo]:
        try:
            return LockInfo.model_validate_json(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @staticmethod
    def lock_is_stale(info: Optional[LockInfo], *, now: Optional[float] = None) -> bool:
        if info is None:
            return True
        current_boot = boot_id()
        if current_boot and info.boot_id and info.boot_id != current_boot:
            return True
        if not pid_alive(info.pid):
            return True
        return (now if now is not None else time.time()) - info.heartbeat > LOCK_STALE_SECONDS

    def active_lock(self) -> Optional[LockInfo]:
        """当前仍有效的运行锁（没有或已陈旧则为 None）。"""
        info = self.read_lock()
        if self.lock_path.exists() and not self.lock_is_stale(info):
            return info
        return None

    def acquire_lock(self, task_id: str, title: str = "") -> RunLock:
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        info = LockInfo(pid=os.getpid(), boot_id=boot_id(), task_id=task_id, title=title,
                        started_at=now, heartbeat=now)
        for _ in range(3):
            try:
                descriptor = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                existing = self.read_lock()
                if existing is not None and not self.lock_is_stale(existing):
                    raise WorkspaceBusy(existing) from None
                try:
                    self.lock_path.unlink()
                except FileNotFoundError:
                    pass
                continue
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(info.model_dump(), ensure_ascii=False))
            return RunLock(self, info)
        raise WorkspaceError("无法获得运行锁，请稍后重试。")

    # ---- 我的方案 ----
    def _scheme_path(self, name: str) -> Path:
        return self.schemes_dir / f"{sanitize_name(name, fallback='方案')}.yaml"

    def list_schemes(self) -> list[Scheme]:
        schemes: list[Scheme] = []
        for path in sorted(self.schemes_dir.glob("*.yaml")):
            try:
                schemes.append(Scheme.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))
            except (OSError, ValueError, yaml.YAMLError):
                continue
        return schemes

    def save_scheme(self, scheme: Scheme) -> Path:
        self.schemes_dir.mkdir(parents=True, exist_ok=True)
        path = self._scheme_path(scheme.name)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            yaml.safe_dump(scheme.model_dump(), allow_unicode=True, sort_keys=False), encoding="utf-8",
        )
        os.replace(tmp, path)
        return path

    def delete_scheme(self, name: str) -> None:
        try:
            self._scheme_path(name).unlink()
        except FileNotFoundError:
            pass


# ---- 用户级状态：记住上次使用的工作区 ----
def _app_state_path() -> Path:
    override = os.environ.get("MHI_CONFIG_DIR")
    if override:
        return Path(override) / "app.json"
    return Path(platformdirs.user_config_dir("mhi", appauthor=False)) / "app.json"


def load_app_state() -> dict[str, Any]:
    try:
        return json.loads(_app_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_app_state(**fields: Any) -> None:
    path = _app_state_path()
    state = load_app_state()
    state.update(fields)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(path, state)
    except OSError:
        pass


def last_workspace() -> Optional[Path]:
    value = load_app_state().get("workspace")
    if value and Workspace.is_workspace(value):
        # 只有在确为用户默认全局配置文件时，才过滤遗留的测试/临时目录
        default_cfg = Path(platformdirs.user_config_dir("mhi", appauthor=False)) / "app.json"
        if _app_state_path() == default_cfg:
            p_str = str(value)
            if "/pytest-" in p_str or p_str.startswith("/tmp/"):
                return None
        return Path(value)
    return None


def remember_workspace(root: str | Path) -> None:
    save_app_state(workspace=str(root))
