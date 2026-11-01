"""矢量读写、分析范围与空间裁剪的公共实现。"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Iterable

from affine import Affine
import geopandas as gpd
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import geometry_mask, shapes
from rasterio.windows import Window, bounds as window_bounds
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, box, mapping, shape
from shapely.ops import transform as transform_geometry
from shapely.ops import unary_union
from shapely.validation import make_valid

from ..contracts import InvasionPatch, TreeObservation
from ..utils.geo_calc import calculate_polygon_metrics, to_metric_geometry


def read_vector(path: str | Path, layer: str | None = None) -> gpd.GeoDataFrame:
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(f"矢量文件不存在: {source}")
    frame = gpd.read_file(source, layer=layer) if layer else gpd.read_file(source)
    if frame.crs is None:
        raise ValueError(f"矢量缺少 CRS: {source}")
    return frame


def write_vector(
    frame: gpd.GeoDataFrame,
    path: str | Path,
    *,
    layer: str | None = None,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if frame.crs is None:
        raise ValueError("导出矢量必须具有 CRS")
    suffix = target.suffix.lower()
    if suffix == ".gpkg":
        frame.to_file(target, layer=layer or target.stem, driver="GPKG")
    elif suffix == ".geojson":
        frame.to_file(target, driver="GeoJSON")
    elif suffix == ".shp":
        frame.to_file(target, driver="ESRI Shapefile", encoding="utf-8")
    else:
        raise ValueError(f"不支持的矢量格式: {suffix}；仅支持 .gpkg/.geojson/.shp")
    return target


def polygonal(geom):
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom if not geom.is_empty else None
    if isinstance(geom, GeometryCollection):
        polygons = [polygonal(item) for item in geom.geoms]
        polygons = [item for item in polygons if item is not None]
        return unary_union(polygons) if polygons else None
    return None


def combined_geometry(paths: Iterable[str | Path], target_crs) -> object | None:
    geometries = []
    for path in paths:
        frame = read_vector(path)
        projected = frame.to_crs(target_crs) if frame.crs != target_crs else frame
        geometries.extend(item for item in projected.geometry if item is not None and not item.is_empty)
    if not geometries:
        return None
    union = unary_union(geometries)
    return make_valid(union) if not union.is_valid else union


def resolve_analysis_extent(
    *,
    bounds,
    crs,
    aoi: str | Path | None = None,
    exclude_mask: str | Path | None = None,
    valid_mask: str | Path | None = None,
):
    """计算 AOI ∩ valid-mask − exclude-mask，并始终限制在影像范围内。"""
    extent = box(*bounds)
    if aoi:
        area = combined_geometry([aoi], crs)
        if area is None:
            raise ValueError("AOI 不包含有效几何")
        extent = extent.intersection(area)
    if valid_mask:
        valid = combined_geometry([valid_mask], crs)
        if valid is None:
            raise ValueError("有效观测掩膜不包含有效几何")
        extent = extent.intersection(valid)
    if exclude_mask:
        excluded = combined_geometry([exclude_mask], crs)
        if excluded is not None:
            extent = extent.difference(excluded)
    if not extent.is_valid:
        extent = make_valid(extent)
    if extent.is_empty or extent.area <= 0:
        raise ValueError("分析范围为空：请检查 AOI、有效掩膜与排除掩膜的空间关系")
    return extent


def raster_data_footprint(
    image_path: str | Path,
    *,
    target_crs=None,
    max_dimension: int = 4096,
    simplify_pixels: float = 2.0,
):
    """从 NoData/Alpha 数据掩膜提取有效观测足迹，避免黑边进入统计分母。"""
    with rasterio.Env(GDAL_CACHEMAX=128), rasterio.open(image_path) as source:
        if source.crs is None:
            raise ValueError("栅格缺少 CRS，无法构建有效观测足迹")
        factor = max(source.width, source.height) / max(1, max_dimension)
        out_width = max(1, round(source.width / max(1.0, factor)))
        out_height = max(1, round(source.height / max(1.0, factor)))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            mask = source.dataset_mask(out_shape=(out_height, out_width))
        if not np.any(mask):
            raise ValueError("栅格没有有效像元，无法构建分析范围")
        scale_x = source.width / out_width
        scale_y = source.height / out_height
        sampled_transform = source.transform * Affine.scale(scale_x, scale_y)
        polygons = [
            polygonal(shape(geometry))
            for geometry, value in shapes(mask, mask=mask, transform=sampled_transform)
            if value
        ]
        footprint = unary_union([item for item in polygons if item is not None])
        tolerance = (
            max(abs(source.transform.a), abs(source.transform.e)) * max(scale_x, scale_y) * simplify_pixels
        )
        footprint = footprint.simplify(tolerance, preserve_topology=True)
        if target_crs is not None and source.crs != target_crs:
            transformer = Transformer.from_crs(source.crs, target_crs, always_xy=True)
            footprint = transform_geometry(transformer.transform, footprint)
    return polygonal(footprint)


def compute_valid_area_hm2(
    image_path: str | Path,
    extent,
    crs,
    area_crs=None,
    *,
    window_size: int = 2048,
) -> float:
    """在分析范围内按流式数据掩膜统计有效面积。"""
    extent_area_m2 = calculate_polygon_metrics(extent, crs, area_crs=area_crs)[0]
    with rasterio.Env(GDAL_CACHEMAX=128), rasterio.open(image_path) as source:
        raster_extent = extent
        if source.crs != crs:
            transformer = Transformer.from_crs(crs, source.crs, always_xy=True)
            raster_extent = transform_geometry(transformer.transform, extent)
        left, bottom, right, top = raster_extent.bounds
        col_min = max(0, int((left - source.transform.c) / source.transform.a))
        col_max = min(source.width, int(np.ceil((right - source.transform.c) / source.transform.a)))
        row_min = max(0, int((top - source.transform.f) / source.transform.e))
        row_max = min(source.height, int(np.ceil((bottom - source.transform.f) / source.transform.e)))
        if col_min >= col_max or row_min >= row_max:
            return 0.0
        valid_pixels = inside_pixels = 0
        for row_off in range(row_min, row_max, window_size):
            for col_off in range(col_min, col_max, window_size):
                window = Window(
                    col_off,
                    row_off,
                    min(window_size, col_max - col_off),
                    min(window_size, row_max - row_off),
                )
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    mask = source.dataset_mask(window=window)
                inside = geometry_mask(
                    [mapping(raster_extent)],
                    out_shape=mask.shape,
                    transform=source.window_transform(window),
                    invert=True,
                )
                inside_count = int(np.count_nonzero(inside))
                if inside_count:
                    inside_pixels += inside_count
                    valid_pixels += int(np.count_nonzero(mask[inside]))
    if inside_pixels == 0:
        return 0.0
    return extent_area_m2 * min(1.0, valid_pixels / inside_pixels) / 10000.0


def save_analysis_extent(geom, crs, path: str | Path) -> Path:
    frame = gpd.GeoDataFrame({"extent_id": [1]}, geometry=[geom], crs=crs)
    return write_vector(frame, path)


def window_intersects_extent(window: Window, transform, extent) -> bool:
    return box(*window_bounds(window, transform)).intersects(extent)


def clip_tree_observations(
    observations: list[TreeObservation],
    extent,
    crs,
    area_crs=None,
) -> list[TreeObservation]:
    clipped = []
    for observation in observations:
        if observation.crown_geom_geo is None:
            continue
        center = observation.crown_geom_geo.centroid
        if not extent.covers(center):
            continue
        crown = polygonal(observation.crown_geom_geo.intersection(extent))
        if crown is None:
            continue
        area, _, _ = calculate_polygon_metrics(crown, crs, area_crs=area_crs)
        metric = to_metric_geometry(crown, crs, area_crs)
        min_x, min_y, max_x, max_y = metric.bounds
        observation.crown_geom_geo = crown
        observation.center_geo = (center.x, center.y)
        observation.crown_area_m2 = round(area, 4)
        observation.crown_width_m = round(max_x - min_x, 3)
        observation.crown_length_m = round(max_y - min_y, 3)
        clipped.append(observation)
    for index, observation in enumerate(clipped, 1):
        observation.tree_id = f"T_{index:06d}"
    return clipped


def clip_invasion_patches(
    patches: list[InvasionPatch],
    extent,
    crs,
    min_area_m2: float = 0.0,
    area_crs=None,
) -> list[InvasionPatch]:
    clipped = []
    for patch in patches:
        geometry = polygonal(patch.polygon_geo.intersection(extent))
        if geometry is None:
            continue
        area, perimeter, shape_index = calculate_polygon_metrics(geometry, crs, area_crs=area_crs)
        if area < min_area_m2:
            continue
        patch.polygon_geo = geometry
        patch.area_m2 = round(area, 2)
        patch.area_hm2 = round(area / 10000.0, 6)
        patch.perimeter_m = round(perimeter, 2)
        patch.properties["shape_idx"] = round(shape_index, 3)
        clipped.append(patch)
    for index, patch in enumerate(clipped, 1):
        patch.patch_id = f"SP_{index:04d}"
    return clipped


def extent_to_geojson(geom) -> dict:
    return mapping(geom)
