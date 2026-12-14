"""核心数据结构与契约定义 (Data Contracts).

采用现代化类型标注与 Pydantic 校验，与旧系统数据模型完全解耦，提供自解释的强类型表达.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from shapely.geometry import Polygon, MultiPolygon


@dataclass
class DetectionBox:
    """图像像素坐标系下的目标检测框."""

    xmin: float
    ymin: float
    xmax: float
    ymax: float
    confidence: float
    class_id: int
    class_name: str

    @property
    def width(self) -> float:
        return max(0.0, self.xmax - self.xmin)

    @property
    def height(self) -> float:
        return max(0.0, self.ymax - self.ymin)

    @property
    def center(self) -> Tuple[float, float]:
        return (self.xmin + self.xmax) / 2.0, (self.ymin + self.ymax) / 2.0

    @property
    def area_px(self) -> float:
        return self.width * self.height


@dataclass
class TreeObservation:
    """单木观测成果实体，融合光谱识别、地理坐标、冠幅形态与株高."""

    tree_id: str
    class_name: str
    confidence: float
    box_px: Tuple[float, float, float, float]  # (xmin, ymin, xmax, ymax) 像素坐标
    center_geo: Optional[Tuple[float, float]] = None  # (lng/x, lat/y) 地理空间坐标
    crown_geom_geo: Optional[Polygon] = None  # 树冠多边形 (地理坐标系)
    crown_area_m2: Optional[float] = None  # 冠幅面积 (平方米)
    crown_width_m: Optional[float] = None  # 冠幅地理宽度 (米)
    crown_length_m: Optional[float] = None  # 冠幅地理纵长 (米)
    height_m: Optional[float] = None  # 单木株高 (米)
    height_source: Optional[str] = None  # 株高数据源 (dsm_dem/dsm_only/chm/las)
    crown_volume_m3: Optional[float] = None  # 估算树冠三维体积 (立方米)
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass
class InvasionPatch:
    """互花米草等外来入侵物种面状连片斑块."""

    patch_id: str
    species: str
    confidence: float
    area_m2: float
    area_hm2: float
    perimeter_m: float
    polygon_geo: Polygon | MultiPolygon
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RunSummary:
    """单景影像综合监测解译报告."""

    image_name: str
    image_path: str
    run_id: str
    timestamp: str
    width_px: int
    height_px: int
    gsd_m: Optional[float]
    coverage_area_hm2: Optional[float]
    crs_wkt: Optional[str]
    valid_area_hm2: Optional[float] = None
    analysis_extent_path: Optional[str] = None
    area_crs: Optional[str] = None
    qc_status: Optional[str] = None

    # 单木监测统计
    tree_count: int = 0
    tree_species_distribution: Dict[str, int] = field(default_factory=dict)
    tree_density_per_hm2: Optional[float] = None
    tree_crown_summary: Dict[str, float] = field(default_factory=dict)
    tree_height_summary: Dict[str, Any] = field(default_factory=dict)
    elevation_source: Optional[str] = None

    # 互花米草监测统计
    invasion_patch_count: int = 0
    invasion_total_area_hm2: float = 0.0
    invasion_ratio_percent: float = 0.0

    # 输出文件索引
    vector_paths: Dict[str, str] = field(default_factory=dict)
    elapsed_seconds: float = 0.0
