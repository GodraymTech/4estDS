"""运行环境巡检与作业准备度评估。"""
from __future__ import annotations

import os
import platform
import shutil
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Optional

from .config import MhiAppConfig, load_config


@dataclass
class ModelStatus:
    label: str
    path: Optional[str]
    exists: bool
    size_mb: Optional[float] = None


@dataclass
class EnvironmentSnapshot:
    platform: str
    python_version: str
    cpu_count: int
    memory_total_gb: Optional[float]
    memory_available_gb: Optional[float]
    disk_total_gb: float
    disk_free_gb: float
    gpu_name: Optional[str]
    gpu_memory_gb: Optional[float]
    cuda_version: Optional[str]
    torch_version: Optional[str]
    device_override: Optional[str] = None
    dependencies: dict[str, str] = field(default_factory=dict)
    models: list[ModelStatus] = field(default_factory=list)


@dataclass
class EnvironmentAssessment:
    level: str
    label: str
    suggestions: list[str]


def _memory_gb() -> tuple[Optional[float], Optional[float]]:
    try:
        values = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, raw = line.split(":", 1)
            values[key] = float(raw.strip().split()[0]) / 1024 / 1024
        return values.get("MemTotal"), values.get("MemAvailable")
    except (OSError, ValueError):
        return None, None


def _version(*names: str) -> str:
    for name in names:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return "未安装"


def _model_status(label: str, value: Optional[str], workspace: Path) -> ModelStatus:
    if not value:
        return ModelStatus(label=label, path=None, exists=False)
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = workspace / path
    exists = path.is_file()
    return ModelStatus(
        label=label,
        path=str(path),
        exists=exists,
        size_mb=round(path.stat().st_size / 1024 / 1024, 1) if exists else None,
    )


def collect_environment(
    workspace: str | Path | None = None,
    config: MhiAppConfig | None = None,
) -> EnvironmentSnapshot:
    """采集当前 Python、算力、内存、磁盘、依赖和模型状态。"""
    root = Path(workspace or Path.cwd()).resolve()
    disk = shutil.disk_usage(root)
    memory_total, memory_available = _memory_gb()
    try:
        import torch

        torch_version = torch.__version__
        cuda_version = torch.version.cuda
        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
        gpu_memory = (
            round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 1)
            if torch.cuda.is_available()
            else None
        )
    except Exception:
        torch_version = cuda_version = gpu_name = gpu_memory = None

    try:
        import rasterio

        gdal_version = rasterio.__gdal_version__
    except Exception:
        gdal_version = "未安装"

    cfg = config or load_config()
    dependencies = {
        "PyTorch": torch_version or "未安装",
        "Ultralytics": _version("ultralytics"),
        "Rasterio": _version("rasterio"),
        "GDAL": gdal_version,
        "GeoPandas": _version("geopandas"),
        "Shapely": _version("shapely"),
        "PyProj": _version("pyproj"),
    }
    return EnvironmentSnapshot(
        platform=platform.system() or "未知系统",
        python_version=platform.python_version(),
        cpu_count=os.cpu_count() or 1,
        memory_total_gb=round(memory_total, 1) if memory_total else None,
        memory_available_gb=round(memory_available, 1) if memory_available else None,
        disk_total_gb=round(disk.total / 1024**3, 1),
        disk_free_gb=round(disk.free / 1024**3, 1),
        gpu_name=gpu_name,
        gpu_memory_gb=gpu_memory,
        cuda_version=cuda_version,
        torch_version=torch_version,
        device_override=cfg.detection.device,
        dependencies=dependencies,
        models=[
            _model_status("单木检测模型", cfg.detection.weights, root),
            _model_status("米草分割模型", cfg.invasion.weights, root),
        ],
    )


def assess_environment(snapshot: EnvironmentSnapshot) -> EnvironmentAssessment:
    """将巡检结果转换为简洁、可执行的准备度结论。"""
    blockers: list[str] = []
    warnings: list[str] = []
    python_parts = tuple(int(part) for part in snapshot.python_version.split(".")[:2])
    if python_parts < (3, 10):
        blockers.append(f"Python {snapshot.python_version} 低于最低要求 3.10。")
    if snapshot.gpu_name and snapshot.device_override and snapshot.device_override.lower().startswith("cpu"):
        warnings.append("已检测到 CUDA GPU，但配置强制使用 CPU；请将 detection.device 设为 null 或 cuda:0。")
    if snapshot.gpu_name is None:
        warnings.append("未检测到可用 CUDA，大图推理将回退 CPU，建议启用 GPU 或改用小范围 AOI。")
    elif snapshot.gpu_memory_gb and snapshot.gpu_memory_gb < 8:
        warnings.append("显存低于 8 GB，建议降低切片尺寸或改用 16 GB 以上显存设备处理全图。")
    elif snapshot.gpu_memory_gb and snapshot.gpu_memory_gb < 16:
        warnings.append("显存可支持基础作业；全图分割建议使用 16 GB 以上显存。")

    if snapshot.memory_total_gb is not None:
        if snapshot.memory_total_gb < 16:
            warnings.append("系统内存低于 16 GB，大图处理可能触发磁盘交换，建议扩容至 32 GB。")
        elif snapshot.memory_total_gb < 32:
            warnings.append("系统内存满足基础作业；全图批处理建议配置 32 GB 以上内存。")
    if snapshot.disk_free_gb < 10:
        blockers.append(f"工作磁盘仅余 {snapshot.disk_free_gb:.1f} GB，请至少释放至 10 GB 以上。")
    elif snapshot.disk_free_gb < 50:
        warnings.append(f"工作磁盘余量 {snapshot.disk_free_gb:.1f} GB，大批量任务建议保留 50 GB 以上。")
    if snapshot.cpu_count < 4:
        warnings.append("CPU 核心数偏少，结果矢量化与报告生成可能较慢。")

    detection, invasion = snapshot.models
    if not detection.exists:
        blockers.append(f"单木检测权重不可用：{detection.path or '未配置'}。")
    if not invasion.exists:
        warnings.append("米草专用权重不可用，将回退 EXG 光谱基线，生产精度不可保证。")

    missing_dependencies = [
        name for name in ("PyTorch", "Ultralytics", "Rasterio", "GeoPandas", "Shapely", "PyProj")
        if snapshot.dependencies.get(name) in (None, "未安装")
    ]
    if missing_dependencies:
        blockers.append(f"缺少核心依赖：{', '.join(missing_dependencies)}。")

    if blockers:
        suggestions = blockers + warnings[: max(0, 3 - len(blockers))]
        return EnvironmentAssessment("blocked", "环境未就绪，请先处理阻断项", suggestions[:4])
    if warnings:
        return EnvironmentAssessment("ready_with_advice", "可运行，建议按以下事项优化", warnings[:4])
    gpu_name = snapshot.gpu_name.replace("NVIDIA GeForce ", "").replace("GeForce ", "") if snapshot.gpu_name else "CPU"
    resources = f"{gpu_name} · {snapshot.gpu_memory_gb:.0f} GB 显存" if snapshot.gpu_name else "CPU 计算"
    if snapshot.memory_available_gb is not None:
        resources += f" · {snapshot.memory_available_gb:.0f} GB 可用内存"
    return EnvironmentAssessment(
        "ready",
        "环境已具备生产作业条件",
        [
            f"{resources}，满足全图与批量作业。",
            "首次处理影像建议运行 `mhi-cli inspect --full` 复核范围与资源。",
        ],
    )
