"""服务端运行配置与路径安全边界."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class DataRoot:
    """允许桌面端浏览与引用的服务端数据根目录."""

    id: str
    label: str
    path: Path


@dataclass
class ServerSettings:
    """mds-HI HTTP 服务端配置."""

    host: str = "0.0.0.0"
    port: int = 8765
    workspace_dir: Path = field(default_factory=lambda: Path.home() / ".mds-hi" / "server-workspace")
    data_roots: list[DataRoot] = field(default_factory=list)
    model_dir: Optional[Path] = None
    upload_warn_mb: int = 500
    upload_max_mb: int = 4096

    def __post_init__(self) -> None:
        self.workspace_dir = Path(self.workspace_dir).expanduser().resolve()
        if self.model_dir is not None:
            self.model_dir = Path(self.model_dir).expanduser().resolve()
        elif os.environ.get("MHI_MODEL_DIR"):
            self.model_dir = Path(os.environ["MHI_MODEL_DIR"]).expanduser().resolve()
        else:
            default_models = PROJECT_ROOT / ".4estDS" / "models"
            if default_models.is_dir():
                self.model_dir = default_models.resolve()

        uploads_dir = (self.workspace_dir / "uploads").resolve()
        uploads_dir.mkdir(parents=True, exist_ok=True)
        cache_dir = (self.workspace_dir / "cache").resolve()
        cache_dir.mkdir(parents=True, exist_ok=True)

        normalized: list[DataRoot] = []
        seen_paths: set[Path] = set()
        for idx, root in enumerate(self.data_roots):
            resolved = Path(root.path).expanduser().resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            normalized.append(DataRoot(id=root.id or f"root_{idx}", label=root.label or resolved.name, path=resolved))

        if uploads_dir not in seen_paths:
            normalized.append(DataRoot(id="uploads", label="桌面端上传区", path=uploads_dir))
        self.data_roots = normalized

    @property
    def uploads_dir(self) -> Path:
        return self.workspace_dir / "uploads"

    @property
    def cache_dir(self) -> Path:
        return self.workspace_dir / "cache"

    @classmethod
    def from_env(
        cls,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        workspace_dir: Optional[str | Path] = None,
        data_dirs: Optional[Iterable[str | Path]] = None,
        model_dir: Optional[str | Path] = None,
    ) -> "ServerSettings":
        env_ws = workspace_dir or os.environ.get("MHI_WORKSPACE")
        ws_path = Path(env_ws) if env_ws else Path.home() / ".mds-hi" / "server-workspace"

        raw_dirs: list[Path] = []
        if data_dirs:
            raw_dirs.extend(Path(item) for item in data_dirs if str(item).strip())
        elif os.environ.get("MHI_DATA_ROOTS"):
            sep = ";" if ";" in os.environ["MHI_DATA_ROOTS"] else ","
            raw_dirs.extend(Path(item.strip()) for item in os.environ["MHI_DATA_ROOTS"].split(sep) if item.strip())
        else:
            default_data = PROJECT_ROOT / "data"
            if default_data.is_dir():
                raw_dirs.append(default_data)

        roots = [
            DataRoot(id=f"data_{idx}", label=p.expanduser().name or str(p), path=p)
            for idx, p in enumerate(raw_dirs)
        ]

        return cls(
            host=host or os.environ.get("MHI_SERVER_HOST", "0.0.0.0"),
            port=int(port or os.environ.get("MHI_SERVER_PORT", "8765")),
            workspace_dir=ws_path,
            data_roots=roots,
            model_dir=Path(model_dir) if model_dir else None,
        )


def resolve_allowed_path(
    path_str: str,
    settings: ServerSettings,
    *,
    must_exist: bool = True,
    allow_workspace: bool = False,
) -> Path:
    """校验路径必须落在已配置的数据根目录（或允许时的工作区）内，防止路径遍历."""
    raw = (path_str or "").strip()
    if not raw:
        raise ValueError("路径不能为空")
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise ValueError(f"非法路径: {exc}") from exc

    allowed_bases = [root.path for root in settings.data_roots]
    if allow_workspace:
        allowed_bases.append(settings.workspace_dir)

    if not any(resolved.is_relative_to(base) for base in allowed_bases):
        raise PermissionError(f"路径不在服务端允许的数据目录范围内: {path_str}")

    if must_exist and not resolved.exists():
        raise FileNotFoundError(f"找不到指定文件或目录: {path_str}")
    return resolved


def get_data_root(root_id: str, settings: ServerSettings) -> DataRoot:
    for root in settings.data_roots:
        if root.id == root_id:
            return root
    raise FileNotFoundError(f"未知的数据根目录: {root_id}")
