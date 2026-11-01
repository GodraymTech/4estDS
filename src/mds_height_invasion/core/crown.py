"""单木冠幅形态与林冠覆盖度量化算法模块 (crown.py).

基于无人机高分辨率正射影像几何投影与仿射变换，实现：
1. 单木冠幅二维物理尺寸 (长轴宽度、短轴高度) 空间量化；
2. 单木冠幅水平投影面积 (Crown Projection Area) 计算；
3. 林分林冠覆盖度 (Canopy Cover, CC) 与空间郁闭态势统计。
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple
import numpy as np
from affine import Affine
from rasterio.crs import CRS
from shapely.geometry import Polygon
from shapely.geometry import box as shapely_box

from mds_height_invasion.contracts import DetectionBox, TreeObservation
from mds_height_invasion.utils.geo_calc import calculate_polygon_metrics, to_metric_geometry


class TreeCrownEstimator:
    """单木冠幅形态与林冠覆盖度量化算法类."""

    def __init__(
        self,
        transform: Affine,
        crs: CRS,
        gsd_x_m: float,
        gsd_y_m: float,
        total_survey_area_m2: Optional[float] = None,
    ) -> None:
        """初始化冠幅量化估算器.

        Args:
            transform: 遥感栅格仿射变换矩阵
            crs: 空间参考坐标系
            gsd_x_m: X 方向地面采样距离 (米/像素)
            gsd_y_m: Y 方向地面采样距离 (米/像素)
            total_survey_area_m2: 测区有效总面积 (平方米)，若为 None 则在统计时按外包络线计算
        """
        self.transform = transform
        self.crs = crs
        self.gsd_x_m = max(float(gsd_x_m), 1e-4)
        self.gsd_y_m = max(float(gsd_y_m), 1e-4)
        self.total_survey_area_m2 = total_survey_area_m2

    def estimate_observation(
        self,
        box: DetectionBox,
        tree_id: str,
        use_ellipse_approx: bool = True,
    ) -> TreeObservation:
        """根据单木像元检测框解析物理地理冠幅形态与投影面积.

        Args:
            box: 单木检测候选框 (像素坐标)
            tree_id: 单木全局唯一标识符
            use_ellipse_approx: 是否采用椭圆投影面积逼近自然树冠轮廓 (默认 True, 否则采用外接矩形)

        Returns:
            TreeObservation: 完整的单木空间观测实体
        """
        # 仿射变换计算像元顶点对应的地理坐标
        geo_x0, geo_y0 = self.transform * (box.xmin, box.ymin)
        geo_x1, geo_y1 = self.transform * (box.xmax, box.ymax)

        min_x, max_x = min(geo_x0, geo_x1), max(geo_x0, geo_x1)
        min_y, max_y = min(geo_y0, geo_y1), max(geo_y0, geo_y1)

        center_x = (min_x + max_x) / 2.0
        center_y = (min_y + max_y) / 2.0
        crown_geom = shapely_box(min_x, min_y, max_x, max_y)

        metric_crown = to_metric_geometry(crown_geom, self.crs)
        min_mx, min_my, max_mx, max_my = metric_crown.bounds
        crown_width_m = max_mx - min_mx
        crown_length_m = max_my - min_my
        crown_area_m2, _, _ = calculate_polygon_metrics(crown_geom, self.crs)
        if use_ellipse_approx:
            crown_area_m2 *= math.pi / 4.0

        return TreeObservation(
            tree_id=tree_id,
            class_name=box.class_name,
            confidence=box.confidence,
            box_px=(box.xmin, box.ymin, box.xmax, box.ymax),
            center_geo=(center_x, center_y),
            crown_geom_geo=crown_geom,
            crown_area_m2=round(crown_area_m2, 4),
            crown_width_m=round(crown_width_m, 3),
            crown_length_m=round(crown_length_m, 3),
        )

    def compute_canopy_metrics(
        self,
        observations: List[TreeObservation],
        survey_area_m2: Optional[float] = None,
    ) -> Dict[str, float]:
        """统计测区单木冠幅群体分布与林冠覆盖率 (Canopy Cover).

        Args:
            observations: 单木解译观测列表
            survey_area_m2: 测区总面积 (m^2)

        Returns:
            Dict[str, float]: 林冠覆盖率与冠幅综合统计指标字典
        """
        valid_areas = [
            obs.crown_area_m2
            for obs in observations
            if obs.crown_area_m2 is not None and obs.crown_area_m2 > 0.0
        ]

        if not valid_areas:
            return {
                "count": 0.0,
                "total_crown_area_m2": 0.0,
                "avg_crown_area_m2": 0.0,
                "canopy_cover_pct": 0.0,
            }

        total_crown_m2 = float(np.sum(valid_areas))
        avg_crown_m2 = float(np.mean(valid_areas))
        area_ref = survey_area_m2 or self.total_survey_area_m2

        canopy_cover = 0.0
        if area_ref and area_ref > 0.0:
            canopy_cover = min(100.0, (total_crown_m2 / area_ref) * 100.0)

        return {
            "count": float(len(observations)),
            "total_crown_area_m2": round(total_crown_m2, 2),
            "avg_crown_area_m2": round(avg_crown_m2, 3),
            "canopy_cover_pct": round(canopy_cover, 2),
        }
