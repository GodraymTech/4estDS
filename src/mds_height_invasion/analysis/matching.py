"""基于空间索引的一对一成果匹配，供变化分析与精度评估复用。"""
from __future__ import annotations

from dataclasses import dataclass

from shapely.strtree import STRtree

from ..utils.geo_calc import to_metric_geometry


@dataclass(frozen=True)
class GeometryMatch:
    left_index: int
    right_index: int
    score: float
    iou: float
    distance_m: float


def _iou(left, right) -> float:
    if not left.intersects(right):
        return 0.0
    intersection = left.intersection(right).area
    union = left.area + right.area - intersection
    return intersection / union if union > 0 else 0.0


def match_geometries(
    left_frame,
    right_frame,
    *,
    kind: str,
    max_distance_m: float = 10.0,
    min_iou: float = 0.05,
    area_crs=None,
) -> list[GeometryMatch]:
    """候选对按空间相似度确定性排序后一对一占用，避免多对一重复匹配。"""
    if left_frame.empty or right_frame.empty:
        return []
    if left_frame.crs != right_frame.crs:
        right_frame = right_frame.to_crs(left_frame.crs)
    left = [to_metric_geometry(geom, left_frame.crs, area_crs) for geom in left_frame.geometry]
    right = [to_metric_geometry(geom, right_frame.crs, area_crs) for geom in right_frame.geometry]
    tree = STRtree(right)
    candidates = []
    for left_index, left_geom in enumerate(left):
        search = left_geom.buffer(max_distance_m) if max_distance_m > 0 else left_geom
        for raw_right_index in tree.query(search):
            right_index = int(raw_right_index)
            right_geom = right[right_index]
            is_polygon = left_geom.geom_type != "Point" and right_geom.geom_type != "Point"
            iou = _iou(left_geom, right_geom) if is_polygon else 0.0
            if kind == "trees" and right_geom.geom_type == "Point":
                distance = 0.0 if left_geom.covers(right_geom) else left_geom.distance(right_geom)
                score = distance / max(max_distance_m, 1e-9)
                accepted = distance <= max_distance_m
            elif kind == "trees":
                distance = left_geom.centroid.distance(right_geom.centroid)
                score = distance / max(max_distance_m, 1e-9) - 0.25 * iou
                accepted = distance <= max_distance_m
            else:
                distance = left_geom.distance(right_geom)
                score = 1.0 - iou + min(distance / max(max_distance_m, 1e-9), 1.0) * 0.1
                accepted = iou >= min_iou or distance <= max_distance_m
            if accepted:
                candidates.append((score, left_index, right_index, iou, distance))
    used_left, used_right, matches = set(), set(), []
    for score, left_index, right_index, iou, distance in sorted(candidates):
        if left_index in used_left or right_index in used_right:
            continue
        used_left.add(left_index)
        used_right.add(right_index)
        matches.append(GeometryMatch(left_index, right_index, score, iou, distance))
    return sorted(matches, key=lambda item: item.left_index)
