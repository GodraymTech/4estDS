"""配置管理与加载模块.

支持从 YAML 文件、环境变量动态解析系统与算法超参数.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional
import yaml
from pydantic import BaseModel, Field


class DetectionConfig(BaseModel):
    weights: Optional[str] = ".4estDS/models/m07-yolo26x-7d20f-det-2cls-e152_baseTrain15.pt"
    conf_threshold: float = 0.25
    iou_threshold: float = 0.60
    model_input: int = 1024
    tile_size: int = 1024
    overlap_rate: float = 0.20
    device: Optional[str] = None


class InvasionConfig(BaseModel):
    weights: Optional[str] = ".4estDS/models/m08-spartina-yolo26l-seg.pt"
    # tile_size 保留为旧配置兼容入口；未显式指定时使用 tile_levels 的标准映射。
    tile_size: int = 2048
    tile_levels: int = Field(default=1, ge=1, le=4)
    tile_sizes: Optional[list[int]] = None
    model_input_size: int = Field(default=1024, gt=0)
    overlap_rate: float = 0.15
    min_patch_area_m2: float = 10.0
    conf_threshold: float = 0.30


class BatchConfig(BaseModel):
    output_dir: str = "outputs"
    generate_report: bool = True
    export_format: str = "shp"


class HeightConfig(BaseModel):
    stat: str = "p95"
    chm_threshold: float = 0.10
    max_valid_height: float = 20.0
    las_grid_size: float = 0.05
    volume_method: str = "cbh"
    cbh_factor: float = 0.30


class SystemConfig(BaseModel):
    name: str = "mds-HI"
    log_level: str = "INFO"
    log_dir: str = "logs"


class MhiAppConfig(BaseModel):
    system: SystemConfig = Field(default_factory=SystemConfig)
    detection: DetectionConfig = Field(default_factory=DetectionConfig)
    invasion: InvasionConfig = Field(default_factory=InvasionConfig)
    height: HeightConfig = Field(default_factory=HeightConfig)
    batch: BatchConfig = Field(default_factory=BatchConfig)


def load_config(config_path: Optional[str | Path] = None) -> MhiAppConfig:
    """载入配置文件，如未提供则依次检查环境变量与缺省配置文件."""
    resolved_path = None
    if config_path:
        resolved_path = Path(config_path)
    elif os.getenv("MHI_CONFIG"):
        resolved_path = Path(os.environ["MHI_CONFIG"])
    else:
        # 默认寻找 configs/mhi_default.yaml
        candidates = [
            Path("configs/mhi_default.yaml"),
            Path(__file__).resolve().parent.parent.parent / "configs" / "mhi_default.yaml",
        ]
        for candidate in candidates:
            if candidate.exists():
                resolved_path = candidate
                break

    if resolved_path and resolved_path.exists():
        with open(resolved_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
            return MhiAppConfig.model_validate(data)

    return MhiAppConfig()
