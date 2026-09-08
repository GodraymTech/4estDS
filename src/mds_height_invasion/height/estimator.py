"""营造林单木株高反演评估器 (TreeHeightEstimator).

将多源高程数据（CHM / DSM-DEM / 激光点云）与二维检测框空间对齐，
反演单木株高结构指标 (H95, Hmean, Hstd) 与林木生长阶段分级.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple, Union
import numpy as np
import rasterio
from rasterio.transform import rowcol, xy
from rasterio.warp import reproject, Resampling

from ..contracts import DetectionBox, HeightMetrics, TreeObservation
from ..log import get_logger
from .chm_ops import compute_chm_from_dsm_dem, estimate_chm_from_dsm, load_elevation_raster
from .las_ops import rasterize_las_to_chm

log = get_logger("estimator")


class TreeHeightEstimator:
    """多源高程驱动的营造林单木树高反演核心类."""

    def __init__(
        self,
        chm_arr: np.ndarray,
        transform: rasterio.Affine,
        crs: rasterio.crs.CRS,
        source_name: str,
        min_valid_height: float = 0.10,
        max_valid_height: float = 15.0,
    ):
        self.chm_arr = chm_arr
        self.transform = transform
        self.crs = crs
        self.source_name = source_name
        self.min_valid_height = min_valid_height
        self.max_valid_height = max_valid_height

    @classmethod
    def from_inputs(
        cls,
        chm_path: Optional[str | Path] = None,
        dsm_path: Optional[str | Path] = None,
        dem_path: Optional[str | Path] = None,
        las_path: Optional[str | Path] = None,
        las_grid_size: float = 0.05,
        min_valid_height: float = 0.10,
        max_valid_height: float = 15.0,
    ) -> Optional["TreeHeightEstimator"]:
        """智能解析多源高程输入并自动构建 Estimator 实例."""
        # 1. 优先使用直接提供的 CHM
        if chm_path and Path(chm_path).exists():
            log.info("构建高程反演器: 采用直接输入 CHM 栅格 '{}'", Path(chm_path).name)
            arr, transform, crs, _ = load_elevation_raster(chm_path)
            clean_chm = np.where(np.isnan(arr), 0.0, arr)
            clean_chm = np.clip(clean_chm, 0.0, max_valid_height)
            return cls(clean_chm, transform, crs, "chm", min_valid_height, max_valid_height)

        # 2. 激光点云 LAS / LAZ
        if las_path and Path(las_path).exists():
            log.info("构建高程反演器: 采用三维激光点云 '{}'", Path(las_path).name)
            arr, transform, epsg = rasterize_las_to_chm(
                las_path, grid_size=las_grid_size, max_valid_height=max_valid_height
            )
            crs = rasterio.crs.CRS.from_epsg(epsg)
            return cls(arr, transform, crs, "las", min_valid_height, max_valid_height)

        # 3. DSM + DEM 差分模式
        if dsm_path and Path(dsm_path).exists():
            dsm_p = Path(dsm_path)
            dsm_arr, dsm_tf, dsm_crs, _ = load_elevation_raster(dsm_p)

            if dem_path and Path(dem_path).exists():
                dem_p = Path(dem_path)
                log.info("构建高程反演器: 采用 DSM ('{}') - DEM ('{}') 双栅格差分", dsm_p.name, dem_p.name)
                dem_arr, dem_tf, dem_crs, _ = load_elevation_raster(dem_p)

                # 若 DEM 尺寸或投影不一致，自动重采样对齐至 DSM 网格
                if dem_arr.shape != dsm_arr.shape or dem_tf != dsm_tf or dem_crs != dsm_crs:
                    log.info("DEM 与 DSM 网格未对齐，执行空间双线性重采样对齐...")
                    aligned_dem = np.full_like(dsm_arr, np.nan, dtype=np.float32)
                    reproject(
                        source=dem_arr,
                        destination=aligned_dem,
                        src_transform=dem_tf,
                        src_crs=dem_crs,
                        dst_transform=dsm_tf,
                        dst_crs=dsm_crs,
                        resampling=Resampling.bilinear,
                    )
                    dem_arr = aligned_dem

                chm = compute_chm_from_dsm_dem(dsm_arr, dem_arr, max_valid_height=max_valid_height, min_valid_height=min_valid_height)
                return cls(chm, dsm_tf, dsm_crs, "dsm_dem", min_valid_height, max_valid_height)
            else:
                # 仅有 DSM 时采用形态学估算
                log.info("构建高程反演器: 仅提供 DSM，采用自适应形态学滤波拟合地表 DEM")
                chm = estimate_chm_from_dsm(dsm_arr, max_valid_height=max_valid_height)
                return cls(chm, dsm_tf, dsm_crs, "dsm_morphology", min_valid_height, max_valid_height)

        log.debug("未提供任何高程或点云数据，跳过树高融合反演")
        return None

    def sample_tree_height(
        self,
        box_geo: Tuple[float, float, float, float],
    ) -> Optional[HeightMetrics]:
        """根据地理空间矩形包围盒 (minx, miny, maxx, maxy) 在 CHM 中反演树高指标."""
        minx, miny, maxx, maxy = box_geo

        # 将地理四至坐标转换为 CHM 栅格的行列号
        try:
            r0, c0 = rowcol(self.transform, minx, maxy)
            r1, c1 = rowcol(self.transform, maxx, miny)
        except Exception:
            return None

        row_min, row_max = max(0, min(r0, r1)), min(self.chm_arr.shape[0], max(r0, r1) + 1)
        col_min, col_max = max(0, min(c0, c1)), min(self.chm_arr.shape[1], max(c0, c1) + 1)

        if row_min >= row_max or col_min >= col_max:
            return None

        patch = self.chm_arr[row_min:row_max, col_min:col_max]
        # 提取有效高度像元 (大于最小滤波门限)
        valid_vals = patch[patch >= self.min_valid_height]

        if len(valid_vals) == 0:
            return HeightMetrics(
                h_max=0.0,
                h_mean=0.0,
                h_std=0.0,
                source=self.source_name,
                raw_max=0.0,
                pixel_count=patch.size,
            )

        raw_max = float(np.max(valid_vals))
        # 95 分位代表株高 (能消除由于鸟类或细枝噪点引起的异常最高点)
        h_p95 = float(np.percentile(valid_vals, 95))
        h_mean = float(np.mean(valid_vals))
        h_std = float(np.std(valid_vals))

        return HeightMetrics(
            h_max=round(h_p95, 3),
            h_mean=round(h_mean, 3),
            h_std=round(h_std, 3),
            source=self.source_name,
            raw_max=round(raw_max, 3),
            pixel_count=len(valid_vals),
        )

    def annotate_observations(
        self,
        observations: List[TreeObservation],
        dom_transform: rasterio.Affine,
    ) -> List[TreeObservation]:
        """批量对单木观测实体进行树高属性挂载与林龄分级."""
        annotated_count = 0
        for obs in observations:
            xmin, ymin, xmax, ymax = obs.box_px
            # 将像素坐标换算为地理坐标
            geo_x0, geo_y0 = xy(dom_transform, ymin, xmin)
            geo_x1, geo_y1 = xy(dom_transform, ymax, xmax)
            box_geo = (min(geo_x0, geo_x1), min(geo_y0, geo_y1), max(geo_x0, geo_x1), max(geo_y0, geo_y1))

            metrics = self.sample_tree_height(box_geo)
            if metrics:
                obs.height_metrics = metrics
                # 业务分级：营造林生长阶段判定
                h = metrics.h_max
                if h < 1.0:
                    stage = "幼龄林/幼苗期 (<1.0m)"
                elif h < 2.5:
                    stage = "中幼林期 (1.0~2.5m)"
                else:
                    stage = "近熟林/成熟林 (>2.5m)"
                obs.properties["height_m"] = metrics.h_max
                obs.properties["growth_stage"] = stage
                obs.properties["height_source"] = metrics.source
                annotated_count += 1

        log.info("营造林株高反演完毕: 成功挂载树高属性植株数={}/{}", annotated_count, len(observations))
        return observations
