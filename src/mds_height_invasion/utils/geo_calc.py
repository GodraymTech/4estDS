"""统一的地理空间度量与坐标转换工具。"""

from __future__ import annotations

import math
from typing import Union

from pyproj import CRS as PyprojCRS
from pyproj import Geod, Transformer
from rasterio.crs import CRS
from rasterio.transform import Affine, xy
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import transform as transform_geometry
from shapely.validation import make_valid

Geometry = Union[Polygon, MultiPolygon]


def _pyproj_crs(crs: CRS | str | PyprojCRS | None) -> PyprojCRS:
    if crs is None:
        raise ValueError("空间度量需要明确的坐标参考系统 (CRS)")
    return PyprojCRS.from_user_input(crs)


def _wgs84_geometry(geom, crs: CRS | str | PyprojCRS):
    source = _pyproj_crs(crs)
    if source == PyprojCRS.from_epsg(4326):
        return geom
    transformer = Transformer.from_crs(source, 4326, always_xy=True)
    return transform_geometry(transformer.transform, geom)


def local_metric_crs(geom, crs: CRS | str | PyprojCRS) -> PyprojCRS:
    """返回适合局部距离与面积计算的米制 CRS。"""
    source = _pyproj_crs(crs)
    if source.is_projected and source.axis_info and source.axis_info[0].unit_name == "metre":
        return source
    geographic = _wgs84_geometry(geom, source)
    center = geographic.centroid
    zone = min(60, max(1, int((center.x + 180.0) // 6.0) + 1))
    return PyprojCRS.from_epsg(32600 + zone if center.y >= 0 else 32700 + zone)


def to_metric_geometry(
    geom,
    crs: CRS | str | PyprojCRS | None,
    area_crs: CRS | str | PyprojCRS | None = None,
):
    source = _pyproj_crs(crs)
    target = _pyproj_crs(area_crs) if area_crs is not None else local_metric_crs(geom, source)
    if not target.is_projected:
        raise ValueError("面积/距离计算 CRS 必须为投影坐标系")
    if source == target:
        return geom
    transformer = Transformer.from_crs(source, target, always_xy=True)
    return transform_geometry(transformer.transform, geom)


def calculate_polygon_metrics(
    geom: Geometry,
    crs: CRS | str | PyprojCRS | None,
    center_lat: float | None = None,
    area_crs: CRS | str | PyprojCRS | None = None,
) -> tuple[float, float, float]:
    """计算物理面积、周长与形状指数；地理坐标默认使用椭球测地计算。"""
    del center_lat  # 保留旧调用签名，不再使用固定纬度近似。
    if geom is None or geom.is_empty:
        return 0.0, 0.0, 1.0
    if not geom.is_valid:
        geom = make_valid(geom)
    source = _pyproj_crs(crs)
    if area_crs is None and source.is_geographic:
        area_m2, perimeter_m = Geod(ellps="WGS84").geometry_area_perimeter(geom)
        area_m2, perimeter_m = abs(area_m2), abs(perimeter_m)
    else:
        metric = to_metric_geometry(geom, source, area_crs)
        area_m2, perimeter_m = metric.area, metric.length
    shape_index = perimeter_m / (2.0 * math.sqrt(math.pi * area_m2)) if area_m2 > 1e-9 else 1.0
    return max(0.0, area_m2), max(0.0, perimeter_m), shape_index


def compute_pixel_resolution(
    transform: Affine,
    crs: CRS | None,
    width: int,
    height: int,
) -> tuple[float, float, float]:
    """计算影像中心处物理 GSD 与像元面积。"""
    if crs is None:
        raise ValueError("栅格缺少 CRS，无法计算物理分辨率")
    res_x, res_y = abs(transform.a), abs(transform.e)
    if not crs.is_geographic:
        return res_x, res_y, res_x * res_y
    center_x, center_y = xy(transform, height / 2.0, width / 2.0)
    geod = Geod(ellps="WGS84")
    gsd_x = geod.line_length([center_x - res_x / 2, center_x + res_x / 2], [center_y, center_y])
    gsd_y = geod.line_length([center_x, center_x], [center_y - res_y / 2, center_y + res_y / 2])
    return abs(gsd_x), abs(gsd_y), abs(gsd_x * gsd_y)


def pixel_box_to_geo_polygon(
    box_px: tuple[float, float, float, float],
    transform: Affine,
) -> Polygon:
    xmin, ymin, xmax, ymax = box_px
    return Polygon(
        [
            transform * (xmin, ymin),
            transform * (xmax, ymin),
            transform * (xmax, ymax),
            transform * (xmin, ymax),
            transform * (xmin, ymin),
        ]
    )
