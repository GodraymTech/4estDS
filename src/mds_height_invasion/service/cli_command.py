"""把请求还原成等效的 ``mhi-cli`` 命令行，供确认页展示与技术支持复现。

TUI 里的档位/灵敏度并不对应命令行参数；因此确认页给出的命令用 ``-c`` 指向
任务目录里保存的“生效配置”文件，保证命令与界面运行结果完全一致。
"""
from __future__ import annotations

import shlex
from typing import Any, Optional

from .requests import BaseRequest

# 每个操作：位置参数、取值型选项、开关、取反开关（值为 False 时才输出）
_SPECS: dict[str, dict[str, list]] = {
    "inspect": {
        "positional": ["image"],
        "values": [("output", "-o"), ("weights", "-w"), ("max_nodata", "--max-nodata"),
                   ("dsm_path", "--dsm"), ("dem_path", "--dem"), ("chm_path", "--chm"), ("las_path", "--las")],
        "flags": [("full", "--full"), ("strict", "--strict")],
        "negated": [],
    },
    "infer": {
        "positional": ["image"],
        "values": [("output", "-o"), ("weights", "-w"), ("conf_threshold", "--conf"), ("iou_threshold", "--iou"),
                   ("tile_size", "-s"), ("overlap_rate", "-r"), ("export_format", "-f"),
                   ("dsm_path", "--dsm"), ("dem_path", "--dem"), ("chm_path", "--chm"), ("las_path", "--las"),
                   ("aoi", "--aoi"), ("exclude_mask", "--exclude-mask"), ("valid_mask", "--valid-mask"),
                   ("area_crs", "--area-crs")],
        "flags": [],
        "negated": [("run_qc", "--no-qc")],
    },
    "invasion": {
        "positional": ["image"],
        "values": [("output", "-o"), ("weights", "-w"), ("min_area_m2", "--min-area"), ("conf_threshold", "--conf"),
                   ("tile_levels", "--tile-levels"), ("tile_sizes", "--tile-sizes"), ("tile_size", "-s"),
                   ("model_input_size", "--model-input-size"), ("overlap_rate", "-r"), ("export_format", "-f"),
                   ("aoi", "--aoi"), ("exclude_mask", "--exclude-mask"), ("valid_mask", "--valid-mask"),
                   ("area_crs", "--area-crs")],
        "flags": [],
        "negated": [("run_qc", "--no-qc")],
    },
    "assess": {
        "positional": ["image"],
        "values": [("output", "-o"), ("weights", "-w"), ("invasion_weights", "--invasion-weights"),
                   ("tile_size", "--tile-size"), ("invasion_tile_size", "--invasion-tile-size"),
                   ("invasion_tile_levels", "--invasion-tile-levels"), ("invasion_tile_sizes", "--invasion-tile-sizes"),
                   ("invasion_model_input_size", "--invasion-model-input-size"),
                   ("invasion_overlap_rate", "--invasion-overlap"), ("export_format", "-f"),
                   ("dsm_path", "--dsm"), ("dem_path", "--dem"), ("chm_path", "--chm"), ("las_path", "--las"),
                   ("aoi", "--aoi"), ("exclude_mask", "--exclude-mask"), ("valid_mask", "--valid-mask"),
                   ("area_crs", "--area-crs")],
        "flags": [],
        "negated": [("run_qc", "--no-qc")],
    },
    "batch": {
        "positional": ["input_dir"],
        "values": [("output", "-o"), ("invasion_weights", "--invasion-weights"),
                   ("invasion_tile_size", "--invasion-tile-size"), ("invasion_tile_levels", "--invasion-tile-levels"),
                   ("invasion_tile_sizes", "--invasion-tile-sizes"),
                   ("invasion_model_input_size", "--invasion-model-input-size"),
                   ("invasion_overlap_rate", "--invasion-overlap"), ("file_glob", "--glob"),
                   ("export_format", "-f"), ("dsm_dir", "--dsm-dir"), ("dem_dir", "--dem-dir"),
                   ("chm_dir", "--chm-dir"), ("las_dir", "--las-dir"), ("aoi", "--aoi"),
                   ("exclude_mask", "--exclude-mask"), ("valid_mask", "--valid-mask"), ("area_crs", "--area-crs")],
        "flags": [("check_invasion", "--check-invasion"), ("resume", "--resume"),
                  ("retry_failed", "--retry-failed"), ("force", "--force")],
        "negated": [("generate_report", "--no-report"), ("run_qc", "--no-qc")],
    },
    "compare": {
        "positional": ["baseline", "current"],
        "values": [("output", "-o"), ("max_distance_m", "--max-distance"), ("min_iou", "--min-iou"),
                   ("area_tolerance_m2", "--area-tolerance"), ("area_crs", "--area-crs")],
        "flags": [], "negated": [],
    },
    "summarize": {
        "positional": ["source"],
        "values": [("output", "-o"), ("zones", "--zones"), ("zone_id_field", "--zone-id"),
                   ("grid_size_m", "--grid-size"), ("area_crs", "--area-crs")],
        "flags": [], "negated": [],
    },
    "qc": {
        "positional": ["source"],
        "values": [("output", "-o"), ("confidence_threshold", "--confidence"), ("max_tree_area_m2", "--max-tree-area")],
        "flags": [("strict", "--strict")],
        "negated": [("full", "--no-full")],
    },
    "evaluate": {
        "positional": ["predictions", "ground_truth"],
        "values": [("output", "-o"), ("kind", "--kind"), ("confidence_threshold", "--confidence"),
                   ("min_area_m2", "--min-area"), ("max_distance_m", "--max-distance"), ("min_iou", "--min-iou"),
                   ("confidence_sweep", "--confidence-sweep"), ("min_area_sweep", "--area-sweep"),
                   ("area_crs", "--area-crs"), ("min_precision", "--min-precision"), ("min_recall", "--min-recall"),
                   ("min_f1", "--min-f1")],
        "flags": [], "negated": [],
    },
    "package": {
        "positional": ["source"],
        "values": [("output", "-o")],
        "flags": [("create_zip", "--zip")],
        "negated": [("run_quality_checks", "--no-qc")],
    },
    "info": {"positional": [], "values": [], "flags": [], "negated": []},
}

_ALWAYS = {"output"}


def _format(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ",".join(_format(item) for item in value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _default(request: BaseRequest, name: str) -> Any:
    field = type(request).model_fields.get(name)
    return field.default if field is not None else None


def build_cli_command(request: BaseRequest, *, config_path: Optional[str] = None) -> str:
    """生成可直接粘贴运行的 ``mhi-cli`` 命令（路径需已是本机路径）。"""
    spec = _SPECS[request.operation]
    parts = ["mhi-cli", request.operation]
    for name in spec["positional"]:
        parts.append(shlex.quote(str(getattr(request, name))))
    for name, flag in spec["values"]:
        value = getattr(request, name, None)
        if value is None:
            continue
        if name not in _ALWAYS and value == _default(request, name):
            continue
        parts += [flag, shlex.quote(_format(value))]
    for name, flag in spec["flags"]:
        if getattr(request, name, False):
            parts.append(flag)
    for name, flag in spec["negated"]:
        if not getattr(request, name, True):
            parts.append(flag)
    if config_path:
        parts += ["-c", shlex.quote(config_path)]
    return " ".join(parts)
