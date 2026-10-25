"""按管理分区或规则网格汇总单木、冠幅和入侵指标。"""
from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from pyproj import CRS, Transformer
from shapely.geometry import box
from shapely.ops import transform as transform_geometry, unary_union
from shapely.validation import make_valid

from ..utils.geo_calc import calculate_polygon_metrics, local_metric_crs
from .results import analysis_extent_paths, load_result_layers, write_json
from .spatial import combined_geometry, read_vector, write_vector


def _load_optional(source, kind, crs=None):
    try:
        frame = load_result_layers(source, kind)
        return frame.to_crs(crs) if crs is not None and frame.crs != crs else frame
    except ValueError:
        return None


def _grid_zones(reference, grid_size_m: float, area_crs=None):
    source_crs = reference.crs
    footprint = box(*reference.total_bounds)
    metric_crs = CRS.from_user_input(area_crs) if area_crs else local_metric_crs(footprint, source_crs)
    forward = Transformer.from_crs(source_crs, metric_crs, always_xy=True)
    backward = Transformer.from_crs(metric_crs, source_crs, always_xy=True)
    metric = transform_geometry(forward.transform, footprint)
    min_x, min_y, max_x, max_y = metric.bounds
    geometries = []
    row = 0
    y = min_y
    while y < max_y:
        col = 0
        x = min_x
        while x < max_x:
            cell = box(x, y, min(x + grid_size_m, max_x), min(y + grid_size_m, max_y))
            geometries.append(transform_geometry(backward.transform, cell))
            col += 1
            x += grid_size_m
        row += 1
        y += grid_size_m
    return gpd.GeoDataFrame({"zone_id": [f"GRID_{index + 1:06d}" for index in range(len(geometries))]}, geometry=geometries, crs=source_crs)


def summarize_results(
    source: str | Path,
    output_dir: str | Path,
    *,
    zones: str | Path | None = None,
    zone_id_field: str | None = None,
    grid_size_m: float | None = None,
    area_crs: str | None = None,
) -> dict:
    if not zones and not grid_size_m:
        raise ValueError("必须指定 zones 或 grid_size_m")
    trees = _load_optional(source, "trees")
    invasion = _load_optional(source, "invasion")
    reference = trees if trees is not None else invasion
    if reference is None:
        raise ValueError("没有可汇总的单木或米草成果")
    crs = reference.crs
    extent_paths = analysis_extent_paths(source)
    valid_extent = combined_geometry(extent_paths, crs) if extent_paths else None
    if zones:
        zone_frame = read_vector(zones).to_crs(crs)
        zone_frame["geometry"] = zone_frame.geometry.apply(
            lambda geom: geom if geom.is_valid else make_valid(geom)
        )
        if zone_id_field:
            if zone_id_field not in zone_frame:
                raise ValueError(f"分区字段不存在: {zone_id_field}")
        else:
            candidates = [name for name in ("zone_id", "name", "NAME", "id", "ID") if name in zone_frame]
            zone_id_field = candidates[0] if candidates else None
            if zone_id_field is None:
                zone_frame["zone_id"] = [f"ZONE_{index + 1:04d}" for index in range(len(zone_frame))]
                zone_id_field = "zone_id"
    else:
        grid_reference = gpd.GeoDataFrame(
            {"grid": [1]},
            geometry=[valid_extent] if valid_extent is not None else [box(*reference.total_bounds)],
            crs=crs,
        )
        zone_frame = _grid_zones(grid_reference, grid_size_m, area_crs)
        zone_id_field = "zone_id"
    trees = trees.to_crs(crs) if trees is not None else None
    invasion = invasion.to_crs(crs) if invasion is not None else None
    rows = []
    for _, zone in zone_frame.iterrows():
        geometry = zone.geometry
        denominator_geometry = geometry.intersection(valid_extent) if valid_extent is not None else geometry
        zone_area = calculate_polygon_metrics(denominator_geometry, crs, area_crs=area_crs)[0] if not denominator_geometry.is_empty else 0.0
        row = {
            "zone_id": str(zone[zone_id_field]),
            "zone_area_hm2": round(zone_area / 10000.0, 6),
            "tree_count": 0,
            "tree_density_per_hm2": 0.0,
            "crown_area_hm2": 0.0,
            "canopy_cover_percent": 0.0,
            "tree_species_distribution": "{}",
            "invasion_patch_count": 0,
            "invasion_total_area_hm2": 0.0,
            "invasion_ratio_percent": 0.0,
            "geometry": geometry,
        }
        if trees is not None and not trees.empty:
            centers = trees.geometry.representative_point()
            selected = trees.loc[centers.apply(lambda point: geometry.covers(point))]
            crowns = [geom.intersection(geometry) for geom in selected.geometry]
            crowns = [geom for geom in crowns if not geom.is_empty and geom.geom_type in ("Polygon", "MultiPolygon")]
            crown_area = calculate_polygon_metrics(unary_union(crowns), crs, area_crs=area_crs)[0] if crowns else 0.0
            species_field = "species" if "species" in selected else "class_name"
            distribution = selected[species_field].value_counts().to_dict() if species_field in selected else {}
            row.update({
                "tree_count": len(selected),
                "tree_density_per_hm2": round(len(selected) / (zone_area / 10000.0), 4) if zone_area > 0 else 0.0,
                "crown_area_hm2": round(crown_area / 10000.0, 6),
                "canopy_cover_percent": round(crown_area / zone_area * 100.0, 4) if zone_area > 0 else 0.0,
                "tree_species_distribution": json.dumps(distribution, ensure_ascii=False),
            })
        if invasion is not None and not invasion.empty:
            selected = invasion.loc[invasion.geometry.intersects(geometry)]
            patches = [geom.intersection(geometry) for geom in selected.geometry]
            patches = [geom for geom in patches if not geom.is_empty and geom.geom_type in ("Polygon", "MultiPolygon")]
            area = calculate_polygon_metrics(unary_union(patches), crs, area_crs=area_crs)[0] if patches else 0.0
            row.update({
                "invasion_patch_count": len(selected),
                "invasion_total_area_hm2": round(area / 10000.0, 6),
                "invasion_ratio_percent": round(area / zone_area * 100.0, 4) if zone_area > 0 else 0.0,
            })
        rows.append(row)
    result = gpd.GeoDataFrame(rows, geometry="geometry", crs=crs)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    write_vector(result, output / "zonal_statistics.gpkg", layer="zonal_statistics")
    result.drop(columns="geometry").to_csv(output / "zonal_statistics.csv", index=False, encoding="utf-8-sig")
    summary = {
        "schema_version": "1.0",
        "source": str(source),
        "zone_count": len(result),
        "valid_extent_used": valid_extent is not None,
        "area_crs": area_crs,
        "totals": {
            "tree_count": int(result.tree_count.sum()),
            "crown_area_hm2": round(float(result.crown_area_hm2.sum()), 6),
            "invasion_total_area_hm2": round(float(result.invasion_total_area_hm2.sum()), 6),
        },
    }
    write_json(output / "summary.json", summary)
    table = result.drop(columns="geometry")
    lines = ["# 分区生态统计", "", "| " + " | ".join(table.columns) + " |", "|" + "---|" * len(table.columns)]
    lines.extend("| " + " | ".join(str(value) for value in row) + " |" for row in table.itertuples(index=False, name=None))
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
