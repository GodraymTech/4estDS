"""成果完整性、空间几何和统计一致性质检。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import geopandas as gpd
import pandas as pd

from .results import BATCH_MANIFEST, RUN_MANIFEST, discover_result_dirs, load_result_layers, read_json, write_json
from .spatial import write_vector


# 流水线自己会留下的临时路径标记（批处理的 .partial 目录、分割器的临时掩膜目录）。
# 不再用字符串 "/tmp/" 判断：用户路径里带 tmp 文件夹（如 D:\tmp\数据）会被误报。
_TEMP_PATH_MARKERS = (".partial", "_mhi_mask_")


@dataclass
class QualityIssue:
    severity: str
    code: str
    message: str
    layer: str | None = None


@dataclass
class QualityReport:
    source: str
    status: str = "passed"
    layers: dict = field(default_factory=dict)
    issues: list[QualityIssue] = field(default_factory=list)
    report_path: str | None = None
    review_path: str | None = None

    @property
    def is_valid(self) -> bool:
        return self.status != "failed"

    def add(self, severity: str, code: str, message: str, layer: str | None = None) -> None:
        self.issues.append(QualityIssue(severity, code, message, layer))

    def finalize(self) -> None:
        if any(item.severity == "ERROR" for item in self.issues):
            self.status = "failed"
        elif self.issues:
            self.status = "warnings"
        else:
            self.status = "passed"

    def to_dict(self) -> dict:
        return asdict(self)


def _expected_counts(source: Path) -> dict[str, int]:
    expected = {"trees": 0, "invasion": 0}
    for root in discover_result_dirs(source):
        manifest = root / "run.json"
        if not manifest.exists():
            continue
        summary = read_json(manifest).get("summary", {})
        if "tree_count" in summary:
            expected["trees"] += int(summary.get("tree_count") or 0)
        if summary.get("invasion_patch_count") is not None:
            expected["invasion"] += int(summary.get("invasion_patch_count") or 0)
    return expected


def _check_manifests(source: Path, report: QualityReport) -> None:
    for root in discover_result_dirs(source):
        manifest_path = root / RUN_MANIFEST
        if not manifest_path.exists():
            continue
        manifest = read_json(manifest_path)
        if manifest.get("status") == "failed":
            report.add("ERROR", "RUN_FAILED", "运行清单状态为 failed", RUN_MANIFEST)
        for name, files in manifest.get("artifacts", {}).items():
            for relative in files:
                artifact = root / relative
                if not artifact.exists():
                    report.add("ERROR", "MISSING_ARTIFACT", f"清单引用不存在: {relative}", name)
                if artifact.suffix.lower() == ".json":
                    try:
                        text = artifact.read_text(encoding="utf-8")
                    except OSError:
                        continue
                    if any(marker in text for marker in _TEMP_PATH_MARKERS):
                        report.add("ERROR", "TEMP_PATH_IN_MANIFEST", f"子清单包含临时路径: {relative}", name)
    ledger_path = source / BATCH_MANIFEST
    if ledger_path.exists():
        ledger = read_json(ledger_path)
        for task in ledger.get("tasks", []):
            if task.get("status") == "succeeded":
                run_manifest = Path(task.get("run_manifest", ""))
                if not run_manifest.exists():
                    report.add("ERROR", "MISSING_RUN_MANIFEST", f"成功任务缺少运行清单: {task.get('name')}", "batch")
            elif task.get("status") == "failed":
                report.add("WARNING", "FAILED_TASK", f"批处理存在失败任务: {task.get('name')}", "batch")


def run_qc(
    source: str | Path,
    output_dir: str | Path | None = None,
    *,
    confidence_threshold: float = 0.25,
    max_tree_area_m2: float = 10000.0,
    full: bool = True,
) -> QualityReport:
    source_path = Path(source)
    report = QualityReport(source=str(source_path))
    expected = _expected_counts(source_path) if source_path.is_dir() else {"trees": 0, "invasion": 0}
    available = []
    for kind in ("trees", "invasion"):
        try:
            frame = load_result_layers(source_path, kind)
        except (ValueError, FileNotFoundError):
            continue
        except Exception as exc:
            report.add("ERROR", "LAYER_UNREADABLE", str(exc), kind)
            continue
        available.append(kind)
        id_field = "tree_id" if kind == "trees" else "patch_id"
        null_geometry = frame.geometry.isna() | frame.geometry.is_empty
        invalid = ~frame.geometry.is_valid & ~null_geometry
        duplicate = frame.duplicated(subset=["source_run", id_field])
        low_confidence = pd.to_numeric(frame.get("confidence", 1.0), errors="coerce").fillna(0.0) < confidence_threshold
        area_field = "crown_area" if kind == "trees" else "area_m2"
        abnormal = pd.Series(False, index=frame.index)
        if area_field in frame:
            area = pd.to_numeric(frame[area_field], errors="coerce")
            abnormal = area.isna() | (area <= 0)
            if kind == "trees":
                abnormal |= area > max_tree_area_m2
        abnormal_height_count = 0
        if kind == "trees" and "height_m" in frame:
            h_vals = pd.to_numeric(frame["height_m"], errors="coerce").dropna()
            abnormal_height_count = int(((h_vals < 0) | (h_vals > 50.0)).sum())
        metrics = {
            "feature_count": len(frame),
            "crs": frame.crs.to_string(),
            "null_geometry_count": int(null_geometry.sum()),
            "invalid_geometry_count": int(invalid.sum()),
            "duplicate_id_count": int(duplicate.sum()),
            "low_confidence_count": int(low_confidence.sum()),
            "abnormal_area_count": int(abnormal.sum()),
            "abnormal_height_count": abnormal_height_count,
        }
        report.layers[kind] = metrics
        if null_geometry.any():
            report.add("ERROR", "NULL_GEOMETRY", f"{int(null_geometry.sum())} 个空几何", kind)
        if invalid.any():
            report.add("ERROR", "INVALID_GEOMETRY", f"{int(invalid.sum())} 个无效几何", kind)
        if duplicate.any():
            report.add("ERROR", "DUPLICATE_ID", f"{int(duplicate.sum())} 个重复对象 ID", kind)
        if abnormal.any():
            report.add("WARNING", "ABNORMAL_AREA", f"{int(abnormal.sum())} 个缺失、非正或异常面积", kind)
        if abnormal_height_count > 0:
            report.add("WARNING", "ABNORMAL_HEIGHT", f"{abnormal_height_count} 个超出合理范围的株高值", kind)
        if low_confidence.any():
            report.add("WARNING", "LOW_CONFIDENCE", f"{int(low_confidence.sum())} 个低置信度对象", kind)
        if expected.get(kind) and expected[kind] != len(frame):
            report.add("ERROR", "COUNT_MISMATCH", f"清单数量 {expected[kind]}，实际 {len(frame)}", kind)
        if full:
            review = frame.loc[null_geometry | invalid | duplicate | low_confidence | abnormal].copy()
            if not review.empty:
                report.layers[kind]["review_count"] = len(review)
                report.layers[kind]["_review_frame"] = review
    if not available and not any(issue.severity == "ERROR" for issue in report.issues):
        report.add("ERROR", "NO_RESULTS", "未发现可质检的树或米草成果")
    if source_path.is_dir() and not (source_path / RUN_MANIFEST).exists() and not (source_path / BATCH_MANIFEST).exists():
        report.add("WARNING", "LEGACY_RESULT", "旧成果没有 run.json，无法进行完整血缘与产物一致性检查")
    if source_path.is_dir():
        _check_manifests(source_path, report)
    report.finalize()

    destination = Path(output_dir) if output_dir else (source_path if source_path.is_dir() else source_path.parent) / "qc"
    destination.mkdir(parents=True, exist_ok=True)
    review_frames = []
    for kind, metrics in report.layers.items():
        review = metrics.pop("_review_frame", None)
        if review is not None:
            review["review_layer"] = kind
            review_frames.append(review)
    if review_frames:
        combined = gpd.GeoDataFrame(pd.concat(review_frames, ignore_index=True), crs=review_frames[0].crs)
        review_path = write_vector(combined, destination / "review.gpkg", layer="review")
        report.review_path = str(review_path)
    report_path = write_json(destination / "qc_report.json", report.to_dict())
    lines = ["# 成果质量检查报告", "", f"- 状态: **{report.status}**", f"- 来源: `{source_path}`", "", "| 级别 | 代码 | 图层 | 说明 |", "|---|---|---|---|"]
    lines.extend(f"| {item.severity} | {item.code} | {item.layer or '-'} | {item.message} |" for item in report.issues)
    if not report.issues:
        lines.append("| PASS | QC_OK | - | 未发现问题 |")
    (destination / "qc_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    report.report_path = str(report_path)
    write_json(report_path, report.to_dict())
    return report
