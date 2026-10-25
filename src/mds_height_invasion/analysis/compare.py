"""两期单木与入侵斑块变化监测 API。"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from ..utils.geo_calc import calculate_polygon_metrics
from .matching import match_geometries
from .results import analysis_extent_paths, load_result_layers, write_json
from .spatial import combined_geometry, write_vector


def _common_extent(baseline, current, crs):
    baseline_paths = analysis_extent_paths(baseline)
    current_paths = analysis_extent_paths(current)
    if not baseline_paths or not current_paths:
        return None
    left = combined_geometry(baseline_paths, crs)
    right = combined_geometry(current_paths, crs)
    if left is None or right is None:
        return None
    common = left.intersection(right)
    if common.is_empty:
        raise ValueError("两期有效观测范围完全无交集，无法进行变化比较")
    return common


def _clip_frame(frame, extent, kind: str):
    if extent is None:
        return frame
    clipped = frame.copy()
    if kind == "trees":
        centers = clipped.geometry.representative_point()
        clipped = clipped.loc[centers.apply(lambda point: extent.covers(point))]
    clipped["geometry"] = clipped.geometry.intersection(extent)
    clipped = clipped[~clipped.geometry.is_empty & clipped.geometry.notna()]
    return clipped.reset_index(drop=True)


def _area(geom, crs, area_crs) -> float:
    if geom.geom_type not in ("Polygon", "MultiPolygon"):
        return 0.0
    return calculate_polygon_metrics(geom, crs, area_crs=area_crs)[0]


def _compare_kind(
    baseline,
    current,
    output: Path,
    kind: str,
    max_distance_m: float,
    min_iou: float,
    area_tolerance_m2: float,
    area_crs,
    common_extent,
) -> dict:
    left = _clip_frame(load_result_layers(baseline, kind), common_extent, kind)
    right = _clip_frame(load_result_layers(current, kind), common_extent, kind)
    if left.crs != right.crs:
        right = right.to_crs(left.crs)
    id_field = "tree_id" if kind == "trees" else "patch_id"
    matches = match_geometries(left, right, kind=kind, max_distance_m=max_distance_m, min_iou=min_iou, area_crs=area_crs)
    matched_left = {item.left_index: item for item in matches}
    matched_right = {item.right_index: item for item in matches}
    records = []

    def record(left_index, right_index, change, match=None):
        left_geom = left.geometry.iloc[left_index] if left_index is not None else None
        right_geom = right.geometry.iloc[right_index] if right_index is not None else None
        before = _area(left_geom, left.crs, area_crs) if left_geom is not None else 0.0
        after = _area(right_geom, right.crs, area_crs) if right_geom is not None else 0.0
        records.append({
            "baseline_id": left.iloc[left_index][id_field] if left_index is not None else None,
            "current_id": right.iloc[right_index][id_field] if right_index is not None else None,
            "change_type": change,
            "before_area_m2": round(before, 3),
            "after_area_m2": round(after, 3),
            "delta_area_m2": round(after - before, 3),
            "match_iou": round(match.iou, 5) if match else None,
            "match_distance_m": round(match.distance_m, 3) if match else None,
            "geometry": right_geom if right_geom is not None else left_geom,
        })

    for left_index in range(len(left)):
        match = matched_left.get(left_index)
        if match is None:
            record(left_index, None, "disappeared")
            continue
        right_index = match.right_index
        before = _area(left.geometry.iloc[left_index], left.crs, area_crs)
        after = _area(right.geometry.iloc[right_index], right.crs, area_crs)
        if kind == "trees":
            change = "retained"
        elif after - before > area_tolerance_m2:
            change = "expanded"
        elif before - after > area_tolerance_m2:
            change = "shrunk"
        else:
            change = "stable"
        record(left_index, right_index, change, match)
    for right_index in range(len(right)):
        if right_index not in matched_right:
            record(None, right_index, "new")
    frame = gpd.GeoDataFrame(records, geometry="geometry", crs=left.crs)
    layer = "tree_changes" if kind == "trees" else "invasion_changes"
    if not frame.empty:
        write_vector(frame, output / "changes.gpkg", layer=layer)
        write_vector(frame, output / f"{layer}.geojson")
    counts = frame["change_type"].value_counts().to_dict() if not frame.empty else {}
    return {
        "baseline_count": len(left),
        "current_count": len(right),
        "matched_count": len(matches),
        "change_counts": counts,
        "before_area_hm2": round(sum(_area(geom, left.crs, area_crs) for geom in left.geometry) / 10000.0, 6),
        "after_area_hm2": round(sum(_area(geom, right.crs, area_crs) for geom in right.geometry) / 10000.0, 6),
        "feature_layer": layer,
    }


def compare_results(
    baseline: str | Path,
    current: str | Path,
    output_dir: str | Path,
    *,
    max_distance_m: float = 10.0,
    min_iou: float = 0.05,
    area_tolerance_m2: float = 1.0,
    area_crs: str | None = None,
) -> dict:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    try:
        probe = load_result_layers(baseline, "trees")
    except ValueError:
        probe = load_result_layers(baseline, "invasion")
    common_extent = _common_extent(baseline, current, probe.crs)
    summary = {
        "schema_version": "1.0",
        "baseline": str(baseline),
        "current": str(current),
        "common_extent_used": common_extent is not None,
        "parameters": {"max_distance_m": max_distance_m, "min_iou": min_iou, "area_tolerance_m2": area_tolerance_m2, "area_crs": area_crs},
        "warnings": [] if common_extent is not None else ["至少一期没有有效范围清单；变化范围未按共同有效观测区限制"],
        "results": {},
    }
    for kind in ("trees", "invasion"):
        try:
            summary["results"][kind] = _compare_kind(
                baseline, current, output, kind, max_distance_m, min_iou,
                area_tolerance_m2, area_crs, common_extent,
            )
        except ValueError:
            continue
    if not summary["results"]:
        raise ValueError("两期成果中没有可比较的单木或米草图层")
    write_json(output / "change_summary.json", summary)
    lines = ["# 两期生态变化分析报告", "", f"- 基期: `{baseline}`", f"- 现期: `{current}`", f"- 共同有效区: {'是' if common_extent is not None else '否'}"]
    for kind, result in summary["results"].items():
        lines.extend(["", f"## {kind}", "", f"- 基期/现期对象: {result['baseline_count']} / {result['current_count']}", f"- 变化统计: `{result['change_counts']}`"])
    (output / "change_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
