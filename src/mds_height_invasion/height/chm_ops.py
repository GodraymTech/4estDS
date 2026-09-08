"""栅格高程计算算子 (CHM, DSM, DEM).

提供微秒级矩阵级差分、形态学底面滤波与高程异常值规整.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple
import numpy as np
import rasterio
from rasterio.warp import reproject, Resampling
from scipy.ndimage import minimum_filter

from ..log import get_logger

log = get_logger("chm_ops")


def load_elevation_raster(raster_path: str | Path) -> Tuple[np.ndarray, rasterio.Affine, rasterio.crs.CRS, Optional[float]]:
    """读取单波段高程栅格文件 (GeoTIFF)，返回 (array, transform, crs, nodata)."""
    with rasterio.open(raster_path) as src:
        arr = src.read(1).astype("float32")
        nodata = src.nodata
        if nodata is not None:
            arr[arr == np.float32(nodata)] = np.nan
        return arr, src.transform, src.crs, nodata


def compute_chm_from_dsm_dem(
    dsm_arr: np.ndarray,
    dem_arr: np.ndarray,
    max_valid_height: float = 15.0,
    min_valid_height: float = 0.05,
) -> np.ndarray:
    """由 DSM 与 DEM 计算标准冠层高度模型 (CHM = DSM - DEM).

    Args:
        dsm_arr: 带有地物表面绝对高程的矩阵
        dem_arr: 裸地基底高程矩阵 (尺寸必须与 dsm_arr 严格对齐)
        max_valid_height: 最大有效物理株高，超出视为异常噪点截断
        min_valid_height: 最小有效物理高度，低于此值置为 0.0

    Returns:
        np.ndarray: 清洁后的 CHM 栅格矩阵 (float32)
    """
    if dsm_arr.shape != dem_arr.shape:
        raise ValueError(f"DSM 与 DEM 尺寸不一致: {dsm_arr.shape} vs {dem_arr.shape}")

    # 差分运算，忽略非法 NaN 警告
    with np.errstate(invalid="ignore"):
        chm = dsm_arr - dem_arr
        chm = np.where(np.isnan(chm), 0.0, chm)
        # 负值截断为 0 (红树林立地潮滩无负高程地物)
        chm = np.maximum(0.0, chm)
        # 过滤过低杂波
        chm = np.where(chm < min_valid_height, 0.0, chm)
        # 截断异常突变高程尖刺
        chm = np.minimum(chm, max_valid_height)

    return chm.astype("float32")


def estimate_chm_from_dsm(
    dsm_arr: np.ndarray,
    window_size: int = 21,
    max_valid_height: float = 15.0,
) -> np.ndarray:
    """当仅具备 DSM 时，采用基于形态学最小值的局部移动窗口估算裸露滩涂底面并合成 CHM."""
    log.info("仅提供 DSM 数据，启用形态学局部窗口(size={})拟合估计地表 DEM...", window_size)
    dsm_clean = np.where(np.isnan(dsm_arr), 0.0, dsm_arr)
    # 利用灰度形态学腐蚀/最小滤波提取背景底面高程
    dem_est = minimum_filter(dsm_clean, size=window_size)
    return compute_chm_from_dsm_dem(dsm_clean, dem_est, max_valid_height=max_valid_height)
