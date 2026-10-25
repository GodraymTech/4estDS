"""基于人工真值的单木检测与米草分割精度评估和阈值扫描。"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.ops import unary_union

from ..utils.geo_calc import calculate_polygon_metrics
from .matching import match_geometries
from .results import load_result_layers, write_json
from .spatial import read_vector, write_vector


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def _area(geom, crs, area_crs):
    return calculate_polygon_metrics(geom, crs, area_crs=area_crs)[0]


def _evaluate_once(predictions, truth, kind, confidence, min_area, max_distance, min_iou, area_crs):
    predicted = predictions.copy()
    predicted["confidence"] = pd.to_numeric(predicted.get("confidence", 1.0), errors="coerce").fillna(0.0)
    predicted = predicted.loc[predicted.confidence >= confidence].reset_index(drop=True)
    if kind == "invasion" and min_area > 0:
        areas = predicted.geometry.apply(lambda geom: _area(geom, predicted.crs, area_crs))
        predicted = predicted.loc[areas >= min_area].reset_index(drop=True)
    if predicted.crs != truth.crs:
        truth = truth.to_crs(predicted.crs)
    matches = match_geometries(predicted, truth, kind=kind, max_distance_m=max_distance, min_iou=min_iou, area_crs=area_crs)
    tp = len(matches)
    fp = len(predicted) - tp
    fn = len(truth) - tp
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    result = {
        "kind": kind,
        "confidence_threshold": confidence,
        "min_area_m2": min_area if kind == "invasion" else None,
        "prediction_count": len(predicted),
        "ground_truth_count": len(truth),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(_ratio(2 * precision * recall, precision + recall), 6),
        "mean_match_iou": round(_ratio(sum(item.iou for item in matches), tp), 6),
        "mean_distance_m": round(_ratio(sum(item.distance_m for item in matches), tp), 6),
    }
    if kind == "invasion" and not predicted.empty and not truth.empty:
        predicted_union = unary_union(list(predicted.geometry))
        truth_union = unary_union(list(truth.geometry))
        intersection = _area(predicted_union.intersection(truth_union), predicted.crs, area_crs)
        predicted_area = _area(predicted_union, predicted.crs, area_crs)
        truth_area = _area(truth_union, predicted.crs, area_crs)
        union_area = predicted_area + truth_area - intersection
        result.update({
            "area_iou": round(_ratio(intersection, union_area), 6),
            "dice": round(_ratio(2 * intersection, predicted_area + truth_area), 6),
            "predicted_area_hm2": round(predicted_area / 10000.0, 6),
            "ground_truth_area_hm2": round(truth_area / 10000.0, 6),
            "area_relative_error": round(_ratio(abs(predicted_area - truth_area), truth_area), 6),
        })
    return result, matches, predicted, truth


def evaluate_results(
    predictions: str | Path,
    ground_truth: str | Path,
    output_dir: str | Path,
    *,
    kind: str = "trees",
    confidence_threshold: float = 0.0,
    min_area_m2: float = 0.0,
    max_distance_m: float = 10.0,
    min_iou: float = 0.05,
    confidence_sweep: list[float] | None = None,
    min_area_sweep: list[float] | None = None,
    area_crs: str | None = None,
    min_precision: float | None = None,
    min_recall: float | None = None,
    min_f1: float | None = None,
) -> dict:
    if kind not in ("trees", "invasion"):
        raise ValueError("kind 必须为 trees 或 invasion")
    predicted = load_result_layers(predictions, kind)
    truth = read_vector(ground_truth)
    confidences = confidence_sweep or [confidence_threshold]
    min_areas = (min_area_sweep or [min_area_m2]) if kind == "invasion" else [0.0]
    evaluations = []
    cached = {}
    for confidence in confidences:
        for min_area in min_areas:
            result = _evaluate_once(predicted, truth, kind, float(confidence), float(min_area), max_distance_m, min_iou, area_crs)
            evaluations.append(result[0])
            cached[(float(confidence), float(min_area))] = result
    best = max(evaluations, key=lambda item: (item["f1"], item["area_iou"] if "area_iou" in item else item["mean_match_iou"], item["recall"]))
    best_key = (float(best["confidence_threshold"]), float(best["min_area_m2"] or 0.0))
    _, matches, filtered, truth = cached[best_key]
    gate_failures = []
    for name, threshold in (("precision", min_precision), ("recall", min_recall), ("f1", min_f1)):
        if threshold is not None and best[name] < threshold:
            gate_failures.append(f"{name}={best[name]:.4f} 低于门禁 {threshold:.4f}")
    summary = {
        "schema_version": "1.0",
        "predictions": str(predictions),
        "ground_truth": str(ground_truth),
        "best": best,
        "evaluations": evaluations,
        "recommendation": {"confidence_threshold": best["confidence_threshold"], "min_area_m2": best["min_area_m2"], "selection": "优先 F1，其次 IoU 与 Recall；不自动修改配置"},
        "quality_gate": {"passed": not gate_failures, "failures": gate_failures},
    }
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "evaluation.json", summary)
    pd.DataFrame(evaluations).to_csv(output / "evaluation_sweep.csv", index=False, encoding="utf-8-sig")
    matched_left = {item.left_index: item for item in matches}
    matched_right = {item.right_index: item for item in matches}
    records = []
    for index, row in filtered.iterrows():
        match = matched_left.get(index)
        records.append({"role": "prediction", "status": "TP" if match else "FP", "matched_index": match.right_index if match else None, "iou": match.iou if match else None, "distance_m": match.distance_m if match else None, "geometry": row.geometry})
    for index, row in truth.iterrows():
        match = matched_right.get(index)
        records.append({"role": "ground_truth", "status": "matched" if match else "FN", "matched_index": match.left_index if match else None, "iou": match.iou if match else None, "distance_m": match.distance_m if match else None, "geometry": row.geometry})
    if records:
        write_vector(gpd.GeoDataFrame(records, geometry="geometry", crs=filtered.crs), output / "evaluation_matches.gpkg", layer="matches")
    lines = ["# 成果精度评估报告", "", f"- 最佳 F1: **{best['f1']:.4f}**", f"- Precision / Recall: {best['precision']:.4f} / {best['recall']:.4f}", f"- 推荐置信度阈值: `{best['confidence_threshold']}`", f"- 推荐最小面积: `{best['min_area_m2']}`", f"- 质量门禁: {'通过' if not gate_failures else '；'.join(gate_failures)}"]
    (output / "evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
