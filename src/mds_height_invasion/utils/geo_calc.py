"""地理空间计算与坐标几何工具库 (geo_calc).

提供高精度的像元物理尺寸(GSD)、投影/经纬度换算、多边形面积/周长及景观生态学形状指数计算.
"""
from __future__ import annotations

import math
from typing import Tuple, Union
from rasterio.crs import CRS
from rasterio.transform import Affine, xy
from shapely.geometry import Polygon, MultiPolygon
from shapely.validation import make_valid

# WGS84 纬度 1 度近似物理距离 (米)
METERS_PER_DEGREE_LAT = 111320.0


def compute_pixel_resolution(
    transform: Affine,
    crs: CRS | None,
    width: int,
    height: int,
) -> Tuple[float, float, float]:
    """计算栅格影像像元的物理分辨率与单像元物理面积 (m²).

    Args:
        transform: 仿射变换矩阵
        crs: 坐标参考系统
        width: 影像像素宽
        height: 影像像素高

    Returns:
        Tuple[float, float, float]: (gsd_x_m, gsd_y_m, pixel_area_m2)
    """
    res_x = abs(transform.a)
    res_y = abs(transform.e)

    if crs and crs.is_geographic:
        # 经纬度地理坐标系 (如 EPSG:4326)，需按中心纬度余弦换算为米
        _, center_lat = xy(transform, height // 2, width // 2)
        lat_rad = math.radians(center_lat)
        cos_lat = max(math.cos(lat_rad), 1e-6)

        gsd_x = res_x * METERS_PER_DEGREE_LAT * cos_lat
        gsd_y = res_y * METERS_PER_DEGREE_LAT
    else:
        # 投影坐标系 (如 UTM / CGCS2000 高斯克吕格投影，单位本身即为米)
        gsd_x = res_x
        gsd_y = res_y

    pixel_area_m2 = gsd_x * gsd_y
    return gsd_x, gsd_y, pixel_area_m2


def calculate_polygon_metrics(
    geom: Union[Polygon, MultiPolygon],
    crs: CRS | None,
    center_lat: float = 23.5,
) -> Tuple[float, float, float]:
    """计算地理多边形的物理面积(m²)、周长(m)及景观形状指数(Shape Index).

    形状指数 (Shape Index): P / (2 * sqrt(pi * A))
    - 圆形斑块形状指数 = 1.0 (最紧凑)
    - 形状指数越高，表明边缘越曲折、呈带状或碎片化蔓延扩散

    Args:
        geom: Shapely 多边形几何
        crs: 坐标参考系统
        center_lat: 中心纬度 (用于经纬度坐标换算米制)

    Returns:
        Tuple[float, float, float]: (area_m2, perimeter_m, shape_index)
    """
    if not geom.is_valid:
        geom = make_valid(geom)

    raw_area = geom.area
    raw_length = geom.length

    if crs and crs.is_geographic:
        lat_rad = math.radians(center_lat)
        cos_lat = max(math.cos(lat_rad), 1e-6)
        # 经度距离系数与纬度距离系数
        m_x = METERS_PER_DEGREE_LAT * cos_lat
        m_y = METERS_PER_DEGREE_LAT

        # 面积换算
        area_m2 = raw_area * m_x * m_y
        # 周长近似换算
        avg_scale = (m_x + m_y) / 2.0
        perimeter_m = raw_length * avg_scale
    else:
        area_m2 = raw_area
        perimeter_m = raw_length

    # 计算景观形状指数
    if area_m2 > 1e-6:
        shape_index = perimeter_m / (2.0 * math.sqrt(math.pi * area_m2))
    else:
        shape_index = 1.0

    return max(0.0, area_m2), max(0.0, perimeter_m), shape_index


def pixel_box_to_geo_polygon(
    box_px: Tuple[float, float, float, float],
    transform: Affine,
) -> Polygon:
    """将像元坐标检测框 (xmin, ymin, xmax, ymax) 转换为地理空间多边形."""
    xmin, ymin, xmax, ymax = box_px
    x_coords = [xmin, xmax, xmax, xmin, xmin]
    y_coords = [ymin, ymin, ymax, ymax, ymin]

    geo_coords = []
    for px, py in zip(x_coords, y_coords):
        gx, gy = transform * (px, py)
        geo_coords.append((gx, gy))

    return Polygon(geo_coords)
