"""运行前的轻量预检（只用标准库，TUI 进程里可直接调用）。

这里只检查“不需要加载重依赖”的事项：文件是否存在、磁盘是否够用、模型是否到位、
环境是否被阻断、两期成果的处理口径是否一致。影像本身能否读取、坐标系、无数据区等
由 ``inspect`` 操作（经 worker 子进程）完成。
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..config import MhiAppConfig
from .paths import path_length_issue, to_display
from .requests import BaseRequest

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"
IMAGE_SUFFIXES = (".tif", ".tiff")
_TUNABLE = ("infer", "invasion", "assess", "batch")


@dataclass
class Issue:
    level: str
    message: str
    hint: str = ""
    ack: bool = False  # 仅对 WARNING 有意义：需要用户明确勾选“已了解”才能继续


def list_batch_images(input_dir: str | Path, pattern: str = "*.tif", limit: int = 5000) -> list[Path]:
    """与批处理流水线一致的影像枚举规则（匹配不到时回退 *.tiff）。"""
    root = Path(input_dir)
    if not root.is_dir():
        return []
    images = sorted(item for item in root.glob(pattern) if item.is_file())[:limit]
    if not images:
        images = sorted(item for item in root.glob("*.tiff") if item.is_file())[:limit]
    return images


def first_image(request: BaseRequest) -> Optional[Path]:
    """需要做影像体检的那一景：单景操作取 ``image``，批处理抽查第一景。"""
    image = getattr(request, "image", None)
    if image:
        return Path(image)
    if request.operation == "batch":
        images = list_batch_images(request.input_dir, request.file_glob)
        return images[0] if images else None
    return None


def _discover_manifests(source: Path) -> list[Path]:
    """轻量版 ``discover_result_dirs``：返回各景 run.json 的路径（不导入 geopandas）。"""
    if source.is_file():
        return []
    run = source / "run.json"
    ledger = source / "batch.json"
    if run.exists():
        try:
            if json.loads(run.read_text(encoding="utf-8")).get("operation") != "batch":
                return [run]
        except (OSError, ValueError):
            return []
    if ledger.exists():
        try:
            tasks = json.loads(ledger.read_text(encoding="utf-8")).get("tasks", [])
        except (OSError, ValueError):
            return []
        return [source / item["output_dir"] / "run.json" for item in tasks
                if item.get("status") == "succeeded" and item.get("output_dir")]
    return sorted(source.glob("*/run.json"))


_PROCESSING_LABELS = (
    ("detection", "conf_threshold", "单木置信度"),
    ("detection", "iou_threshold", "单木去重 IoU"),
    ("detection", "tile_size", "单木窗口大小"),
    ("detection", "overlap_rate", "单木窗口重叠率"),
    ("invasion", "conf_threshold", "米草置信度"),
    ("invasion", "min_patch_area_m2", "米草最小斑块面积"),
    ("invasion", "tile_levels", "米草层级数"),
    ("invasion", "tile_sizes", "米草自定义尺度"),
    ("invasion", "overlap_rate", "米草窗口重叠率"),
)


def _processing_config(source: Path) -> Optional[dict[str, Any]]:
    for manifest in _discover_manifests(source):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        processing = data.get("processing") or {}
        config = processing.get("config") if isinstance(processing.get("config"), dict) else processing
        if isinstance(config, dict) and ("detection" in config or "invasion" in config):
            return config
    return None


def compare_processing(baseline: str | Path, current: str | Path) -> list[str]:
    """两期成果的处理口径差异（人可读）；读不到参数时返回空列表。"""
    first, second = _processing_config(Path(baseline)), _processing_config(Path(current))
    if first is None or second is None:
        return []
    differences = []
    for section, key, label in _PROCESSING_LABELS:
        left, right = (first.get(section) or {}).get(key), (second.get(section) or {}).get(key)
        if left != right:
            differences.append(f"{label}：基期 {left}，现期 {right}")
    return differences


def _weights_name(value: Optional[str]) -> str:
    return to_display(value) if value else "未配置"


def check_request(request: BaseRequest, *, config: Optional[MhiAppConfig] = None,
                  env: Optional[dict[str, Any]] = None, output_parent: Optional[Path] = None) -> list[Issue]:
    """对一个草稿请求做轻量预检，返回按严重程度无序的问题列表。"""
    issues: list[Issue] = []
    operation = request.operation

    for name, (kind, label) in request.path_fields().items():
        value = getattr(request, name, None)
        if not value or kind == "outdir":
            continue
        path = Path(value)
        exists = {"file": path.is_file, "weights": path.is_file, "vector": path.is_file,
                  "dir": path.is_dir}.get(kind, path.exists)()
        if not exists:
            issues.append(Issue(ERROR, f"找不到{label}：{to_display(path)}", "确认路径是否正确、文件是否被移动或磁盘是否可用。"))

    image = getattr(request, "image", None)
    if image and Path(image).suffix.lower() not in IMAGE_SUFFIXES and Path(image).exists():
        issues.append(Issue(WARNING, f"影像扩展名不是 .tif / .tiff：{Path(image).name}", "程序按 GeoTIFF 读取，格式不对会在运行时报错。"))

    if operation == "batch" and Path(request.input_dir).is_dir():
        images = list_batch_images(request.input_dir, request.file_glob)
        if not images:
            issues.append(Issue(ERROR, f"文件夹里没有匹配 {request.file_glob} 的影像", "确认文件夹选对了，或在“更多设置”里修改文件名规则。"))
        else:
            issues.append(Issue(INFO, f"找到 {len(images)} 景影像，将依次处理"))

    if operation == "summarize" and not request.zones and not request.grid_size_m:
        issues.append(Issue(ERROR, "没有指定统计方式", "请选择分区文件，或填写规则网格边长（米）。"))

    # 磁盘余量（与流水线预检同一口径：小于 2 倍影像大小阻断，小于 5 倍提醒）
    if output_parent is not None and output_parent.exists():
        sources = [first_image(request)] if operation != "batch" else list_batch_images(request.input_dir, request.file_glob)
        total = sum(item.stat().st_size for item in sources if item and item.exists())
        if total:
            free = shutil.disk_usage(output_parent).free
            if free < total * 2:
                issues.append(Issue(ERROR, "成果所在磁盘的剩余空间不足影像大小的 2 倍", "清理磁盘，或把工作区换到空间更大的磁盘（设置 → 工作区）。"))
            elif free < total * 5:
                issues.append(Issue(WARNING, "成果所在磁盘的剩余空间偏低（建议至少保留影像大小的 5 倍）", "大幅面影像或多尺度处理可能中途写满。"))
        shown = to_display(output_parent / "成果" / ("x" * 60) / "output")
        long_path = path_length_issue(shown)
        if long_path:
            issues.append(Issue(WARNING, long_path, "把工作区放在层级更浅的位置。"))

    if config is not None and operation in _TUNABLE:
        need_detection = operation in ("infer", "assess", "batch")
        need_invasion = operation in ("invasion", "assess") or (operation == "batch" and request.check_invasion)
        if need_detection and not (config.detection.weights and Path(config.detection.weights).is_file()):
            issues.append(Issue(ERROR, f"找不到单木检测模型：{_weights_name(config.detection.weights)}",
                                "请联系部署人员确认“设置 → 模型目录”里有对应的模型文件。"))
        if need_invasion and not (config.invasion.weights and Path(config.invasion.weights).is_file()):
            issues.append(Issue(WARNING, f"找不到米草分割模型：{_weights_name(config.invasion.weights)}",
                                "继续运行将改用“可见光植被指数(EXG)”基线，精度无法保证，不建议用于正式成果。", ack=True))

    if env and operation in _TUNABLE:
        assessment = env.get("assessment") or {}
        snapshot = env.get("snapshot") or {}
        if assessment.get("level") == "blocked":
            issues.append(Issue(ERROR, "运行环境未就绪：" + "；".join(assessment.get("suggestions", [])[:2]),
                                "请联系部署人员处理后再运行（诊断页可导出诊断包）。"))
        elif snapshot and not snapshot.get("gpu_name"):
            issues.append(Issue(WARNING, "没有检测到可用显卡，将使用 CPU 运行，大幅面影像可能需要数小时甚至更久",
                                "建议改用有显卡的电脑，或先用“快速”档位并缩小分析范围。", ack=True))

    if operation == "compare" and Path(request.baseline).exists() and Path(request.current).exists():
        differences = compare_processing(request.baseline, request.current)
        if differences:
            issues.append(Issue(WARNING, "两期成果的处理参数不一致，变化结果可能不可直接比较：\n  " + "\n  ".join(differences),
                                "建议用相同的速度档位与灵敏度重新处理其中一期。", ack=True))

    if operation in ("qc", "package", "summarize", "compare", "evaluate"):
        for name in ("source", "baseline", "current", "predictions"):
            value = getattr(request, name, None)
            if value and Path(value).is_dir() and not _discover_manifests(Path(value)) \
                    and not (Path(value) / "run.json").exists() and not (Path(value) / "batch.json").exists():
                issues.append(Issue(WARNING, f"{to_display(value)} 里没有 run.json / batch.json，可能不是本系统生成的成果",
                                    "请选择任务“output”文件夹，或批量处理的输出文件夹。", ack=True))
    return issues


def has_blocking(issues: list[Issue]) -> bool:
    return any(item.level == ERROR for item in issues)


def needs_ack(issues: list[Issue]) -> bool:
    return any(item.level == WARNING and item.ack for item in issues)
