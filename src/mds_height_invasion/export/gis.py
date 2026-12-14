"""GIS 成果导出算子 (Shapefile / GeoJSON / CSV).

支持单木识别结果（含树种、坐标、冠幅形态）与互花米草斑块图层导出.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional
import json
import geopandas as gpd
import pandas as pd
from shapely.geometry import Point, Polygon

from ..contracts import InvasionPatch, TreeObservation
from ..log import get_logger

log = get_logger("gis_export")


def export_tree_observations(
    observations: List[TreeObservation],
    output_path: str | Path,
    crs_wkt: Optional[str] = None,
    export_format: str = "shp",
) -> Path:
    """将单木观测成果导出为指定格式的 GIS 矢量或属性表."""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    records = []
    geometries = []

    for obs in observations:
        props = {
            "tree_id": obs.tree_id,
            "species": obs.class_name,
            "confidence": round(obs.confidence, 3),
            "crown_w_m": round(obs.crown_width_m, 2) if obs.crown_width_m else None,
            "crown_l_m": round(obs.crown_length_m, 2) if obs.crown_length_m else None,
            "crown_area": round(obs.crown_area_m2, 2) if obs.crown_area_m2 else None,
            "height_m": round(obs.height_m, 2) if obs.height_m is not None else None,
            "height_src": obs.height_source,
            "volume_m3": round(obs.crown_volume_m3, 3) if obs.crown_volume_m3 is not None else None,
        }

        records.append(props)

        # 优先使用树冠多边形，否则使用中心点 Point
        if obs.crown_geom_geo is not None:
            geometries.append(obs.crown_geom_geo)
        elif obs.center_geo is not None:
            geometries.append(Point(obs.center_geo[0], obs.center_geo[1]))
        else:
            geometries.append(None)

    fmt = export_format.lower().strip()
    if fmt == "csv":
        df = pd.DataFrame(records)
        target = out_file.with_suffix(".csv")
        df.to_csv(target, index=False, encoding="utf_8_sig")
        log.info("单木属性表导出成功: '{}' ({} 条记录)", target, len(df))
        return target

    if not crs_wkt:
        raise ValueError("空间矢量导出需要明确的 CRS")
    gdf = gpd.GeoDataFrame(records, geometry=geometries, crs=crs_wkt)

    if fmt in ("shp", "shapefile"):
        target = out_file.with_suffix(".shp")
        gdf.to_file(target, driver="ESRI Shapefile", encoding="utf-8")
    elif fmt in ("geojson", "json"):
        target = out_file.with_suffix(".geojson")
        gdf.to_file(target, driver="GeoJSON", encoding="utf-8")
    else:
        raise ValueError(f"不支持的单木导出格式: {export_format}")

    log.info("单木空间矢量图层导出成功: '{}' ({} 株)", target, len(gdf))
    return target


def export_invasion_patches(
    patches: List[InvasionPatch],
    output_path: str | Path,
    crs_wkt: Optional[str] = None,
    export_format: str = "shp",
) -> Path:
    """将互花米草等外来入侵物种连片面状多边形导出为 GIS 矢量图层."""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    records = []
    geometries = []

    for p in patches:
        record = {
            "patch_id": p.patch_id,
            "species": p.species,
            "confidence": round(p.confidence, 3),
            "area_m2": round(p.area_m2, 2),
            "area_hm2": round(p.area_hm2, 4),
            "perim_m": round(p.perimeter_m, 2),
        }
        # 允许分割器添加来源层级、融合策略等可追溯字段。
        for key, value in p.properties.items():
            if key in record:
                continue
            if isinstance(value, (list, tuple, dict)):
                value = json.dumps(value, ensure_ascii=False)
            record[key] = value
        records.append(record)
        geometries.append(p.polygon_geo)

    if not crs_wkt:
        raise ValueError("空间矢量导出需要明确的 CRS")
    gdf = gpd.GeoDataFrame(records, geometry=geometries, crs=crs_wkt)

    fmt = export_format.lower().strip()
    if fmt in ("geojson", "json"):
        target = out_file.with_suffix(".geojson")
        gdf.to_file(target, driver="GeoJSON", encoding="utf-8")
    elif fmt in ("shp", "shapefile"):
        target = out_file.with_suffix(".shp")
        gdf.to_file(target, driver="ESRI Shapefile", encoding="utf-8")
    else:
        raise ValueError(f"不支持的入侵斑块导出格式: {export_format}")

    log.info("互花米草连片斑块矢量导出成功: '{}' ({} 个斑块)", target, len(gdf))
    return target
