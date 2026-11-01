"""遥感栅格 I/O 与元数据解析工具库 (raster_io).

提供遥感正射影像与多光谱栅格的元数据安全读取、局部窗口裁切与植被指数计算.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely.geometry import box

from .geo_calc import calculate_polygon_metrics, compute_pixel_resolution


@dataclass
class RasterMetadata:
    """栅格影像元数据实体."""

    path: Path
    width: int
    height: int
    count: int
    dtype: str
    crs: Optional[CRS]
    transform: Affine
    nodata: Optional[float]
    gsd_x_m: float
    gsd_y_m: float
    pixel_area_m2: float
    coverage_area_hm2: float
    is_geographic: bool


def read_raster_metadata(image_path: str | Path) -> RasterMetadata:
    """安全读取遥感栅格基础元数据与物理空间属性."""
    img_p = Path(image_path)
    if not img_p.exists():
        raise FileNotFoundError(f"栅格影像文件不存在: {img_p}")

    with rasterio.open(img_p) as src:
        w, h = src.width, src.height
        crs = src.crs
        transform = src.transform
        count = src.count
        dtype = str(src.dtypes[0])
        nodata = src.nodata

        gsd_x, gsd_y, px_area = compute_pixel_resolution(transform, crs, w, h)
        footprint = box(*src.bounds)
        coverage_hm2 = calculate_polygon_metrics(footprint, crs)[0] / 10000.0
        is_geo = crs.is_geographic

    return RasterMetadata(
        path=img_p,
        width=w,
        height=h,
        count=count,
        dtype=dtype,
        crs=crs,
        transform=transform,
        nodata=nodata,
        gsd_x_m=gsd_x,
        gsd_y_m=gsd_y,
        pixel_area_m2=px_area,
        coverage_area_hm2=coverage_hm2,
        is_geographic=is_geo,
    )


def compute_exg_index(
    rgb_arr: np.ndarray,
    scale_to_255: bool = False,
) -> np.ndarray:
    """计算可见光超绿植被指数 (Excess Green Index, EXG).

    EXG = 2 * G - R - B
    用于在纯 RGB 影像中快速区分绿色冠层/植被与潮滩水体泥沙.

    Args:
        rgb_arr: 形状为 (C, H, W) 或 (H, W, C) 的三通道数组，通道顺序为 R, G, B
        scale_to_255: 是否缩放为 0-255 uint8

    Returns:
        np.ndarray: EXG 栅格矩阵 (H, W)
    """
    if rgb_arr.ndim != 3:
        raise ValueError(f"输入数组必须为 3 通道遥感影像，当前维度为: {rgb_arr.shape}")

    if rgb_arr.shape[0] in (3, 4):  # (C, H, W)
        r = rgb_arr[0].astype(np.float32)
        g = rgb_arr[1].astype(np.float32)
        b = rgb_arr[2].astype(np.float32)
    else:  # (H, W, C)
        r = rgb_arr[:, :, 0].astype(np.float32)
        g = rgb_arr[:, :, 1].astype(np.float32)
        b = rgb_arr[:, :, 2].astype(np.float32)

    exg = 2.0 * g - r - b

    if scale_to_255:
        # 稳健归一化
        p2, p98 = np.percentile(exg, (2, 98))
        denom = max(p98 - p2, 1e-5)
        clipped = np.clip((exg - p2) / denom * 255.0, 0, 255).astype(np.uint8)
        return clipped

    return exg
