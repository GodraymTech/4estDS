"""统一执行入口：请求 → 流水线 → 统一结果。

CLI、TUI（经 worker 子进程）与 Python SDK 都走 ``execute()``，所以三者行为天然一致。

* 本模块导入时不加载 torch / rasterio / geopandas；重依赖在各处理器内部按需加载；
* ``execute()`` 不吞异常——业务异常原样抛出，由调用方（CLI 的 ``_fail``、worker 的 ``explain``）决定如何呈现；
* 业务上的“未通过”（影像预检失败、质检有错误、精度门禁未达标）不是异常，
  用 ``TaskResult.ok / exit_code`` 表达。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ..config import MhiAppConfig, load_config
from ..progress import Reporter, ensure_reporter
from .requests import (
    AssessRequest,
    BaseRequest,
    BatchRequest,
    CompareRequest,
    EvaluateRequest,
    InferRequest,
    InfoRequest,
    InspectRequest,
    InvasionRequest,
    PackageRequest,
    QcRequest,
    SummarizeRequest,
)
from .tuning import build_effective_config

QC_LABELS = {"passed": "通过", "warnings": "通过（有警告）", "failed": "未通过", "skipped": "已跳过"}


@dataclass
class TaskResult:
    """一次操作的统一结果。"""

    operation: str
    ok: bool = True
    exit_code: int = 0
    payload: dict[str, Any] = field(default_factory=dict)
    highlights: list[dict[str, str]] = field(default_factory=list)
    output_dir: Optional[str] = None
    qc_status: Optional[str] = None
    raw: Any = None  # 原始对象（RunSummary / QualityReport / …），仅进程内使用，不参与序列化

    def to_json(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "payload": self.payload,
            "highlights": self.highlights,
            "output_dir": self.output_dir,
            "qc_status": self.qc_status,
        }


def _h(label: str, value: Any) -> dict[str, str]:
    return {"label": label, "value": str(value)}


def qc_label(status: Optional[str]) -> str:
    return QC_LABELS.get(status or "skipped", status or "未执行")


def _config(request: BaseRequest, base: Optional[MhiAppConfig]) -> MhiAppConfig:
    return build_effective_config(base or load_config(request.config_file), request)


def _scope(request: Any) -> dict[str, Any]:
    return {
        "aoi": request.aoi,
        "exclude_mask": request.exclude_mask,
        "valid_mask": request.valid_mask,
        "area_crs": request.area_crs,
    }


def _tree_highlights(summary) -> list[dict[str, str]]:
    items = [
        _h("影像", summary.image_name),
        _h("有效分析面积", f"{summary.valid_area_hm2 or 0:.4f} hm²"),
        _h("检出植株", f"{summary.tree_count:,} 株"),
        _h("平均种植密度", f"{summary.tree_density_per_hm2 or 0:.2f} 株/hm²"),
        _h("林冠覆盖率", f"{summary.tree_crown_summary.get('canopy_cover_percent', '-')} %"),
    ]
    hs = getattr(summary, "tree_height_summary", None) or {}
    if hs.get("mean_height_m") is not None:
        items.append(_h("平均株高", f"{hs['mean_height_m']:.2f} m"))
        items.append(_h("最大株高", f"{hs['max_height_m']:.2f} m"))
    return items


def _inv_highlights(summary) -> list[dict[str, str]]:
    return [
        _h("米草斑块数", f"{summary.invasion_patch_count} 个"),
        _h("米草面积", f"{summary.invasion_total_area_hm2:.4f} hm²"),
        _h("占有效区比例", f"{summary.invasion_ratio_percent:.2f} %"),
    ]


def _elevation(request: Any) -> dict[str, Any]:
    return {
        "dsm_path": getattr(request, "dsm_path", None),
        "dem_path": getattr(request, "dem_path", None),
        "chm_path": getattr(request, "chm_path", None),
        "las_path": getattr(request, "las_path", None),
    }


# ---------------------------------------------------------------- 各操作处理器
def _inspect(req: InspectRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.results import write_json
    from ..pipeline.preflight import inspect_image

    rep.stage("检查影像与运行环境")
    report = inspect_image(
        req.image,
        weights_path=req.weights,
        output_dir=req.output or None,
        full=req.full,
        max_nodata_ratio=req.max_nodata,
        **_elevation(req),
    )
    payload = report.to_dict()
    if req.output:
        destination = Path(req.output)
        destination.mkdir(parents=True, exist_ok=True)
        write_json(destination / "inspect_report.json", payload)
        lines = [
            f"# 影像预检报告: {Path(req.image).name}",
            "",
            f"- 状态: {'通过' if report.is_valid else '失败'}",
            f"- 扫描模式: {report.scan_mode}",
            f"- 覆盖面积: {report.coverage_area_hm2:.4f} hm²",
            f"- 有效面积估算: {report.valid_area_hm2:.4f} hm²",
            "",
            "## 问题",
        ]
        lines.extend(f"- **{item.severity}** [{item.component}] {item.message}" for item in report.issues)
        (destination / "inspect_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok = report.is_valid and not (req.strict and bool(report.issues))
    highlights = [
        _h("体检结论", "通过" if report.is_valid else "未通过"),
        _h("影像尺寸", f"{report.width} × {report.height} 像素"),
        _h("地面分辨率", f"{report.gsd_x:.4f} m"),
        _h("覆盖面积", f"{report.coverage_area_hm2:.4f} hm²"),
        _h("有效面积估算", f"{report.valid_area_hm2:.4f} hm²"),
        _h("无数据区比例", f"{report.nodata_ratio:.1%}"),
        _h("提示事项", f"{len(report.issues)} 条"),
    ]
    return TaskResult("inspect", ok, 0 if ok else 1, payload, highlights, req.output, None, raw=report)


def _infer(req: InferRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..pipeline.infer import run_single_inference

    summary = run_single_inference(
        image_path=req.image,
        output_dir=req.output,
        config=_config(req, base),
        export_format=req.export_format,
        run_id=run_id,
        run_qc_enabled=req.run_qc,
        reporter=rep,
        **_scope(req),
        **_elevation(req),
    )
    highlights = _tree_highlights(summary) + [_h("质检状态", qc_label(summary.qc_status))]
    return TaskResult(
        "infer", True, 0, asdict(summary), highlights, req.output, summary.qc_status, raw=summary
    )


def _invasion(req: InvasionRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..pipeline.invasion import run_invasion

    summary = run_invasion(
        req.image,
        req.output,
        _config(req, base),
        export_format=req.export_format,
        run_id=run_id,
        run_qc_enabled=req.run_qc,
        reporter=rep,
        **_scope(req),
    )
    highlights = [
        _h("影像", summary.image_name),
        _h("有效分析面积", f"{summary.valid_area_hm2 or 0:.4f} hm²"),
    ]
    highlights += _inv_highlights(summary) + [_h("质检状态", qc_label(summary.qc_status))]
    return TaskResult(
        "invasion", True, 0, asdict(summary), highlights, req.output, summary.qc_status, raw=summary
    )


def _assess(req: AssessRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..pipeline.assess import run_assessment

    summary = run_assessment(
        req.image,
        req.output,
        _config(req, base),
        export_format=req.export_format,
        run_id=run_id,
        run_qc_enabled=req.run_qc,
        reporter=rep,
        **_scope(req),
        **_elevation(req),
    )
    highlights = _tree_highlights(summary) + _inv_highlights(summary)
    highlights.append(_h("质检状态", qc_label(summary.qc_status)))
    return TaskResult(
        "assess", True, 0, asdict(summary), highlights, req.output, summary.qc_status, raw=summary
    )


def _batch(req: BatchRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.results import read_json
    from ..pipeline.batch import run_batch_inference

    summaries = run_batch_inference(
        input_dir=req.input_dir,
        output_dir=req.output,
        config=_config(req, base),
        check_invasion=req.check_invasion,
        file_glob=req.file_glob,
        export_format=req.export_format,
        generate_report=req.generate_report,
        run_id=run_id,
        resume=req.resume,
        retry_failed=req.retry_failed,
        force=req.force,
        run_qc_enabled=req.run_qc,
        dsm_dir=req.dsm_dir,
        dem_dir=req.dem_dir,
        chm_dir=req.chm_dir,
        las_dir=req.las_dir,
        reporter=rep,
        **_scope(req),
    )
    ledger = read_json(Path(req.output) / "batch.json")
    failed = [task for task in ledger.get("tasks", []) if task.get("status") == "failed"]
    payload = {
        "batch_id": ledger.get("batch_id"),
        "succeeded": len(summaries),
        "failed": len(failed),
        "failed_tasks": [{"image": task["name"], "error": task.get("error")} for task in failed],
        "summaries": [asdict(summary) for summary in summaries],
    }
    qc_states = sorted({summary.qc_status or "skipped" for summary in summaries})
    highlights = [
        _h("成功影像", f"{len(summaries)} 景"),
        _h("失败影像", f"{len(failed)} 景"),
        _h("质检状态", "、".join(qc_label(item) for item in qc_states) or "—"),
        _h("植株总数", f"{sum(item.tree_count for item in summaries):,} 株"),
    ]
    if req.check_invasion:
        highlights.append(
            _h("米草总面积", f"{sum(item.invasion_total_area_hm2 for item in summaries):.4f} hm²")
        )
    ok = not failed
    return TaskResult(
        "batch",
        ok,
        0 if ok else 1,
        payload,
        highlights,
        req.output,
        qc_states[0] if len(qc_states) == 1 else None,
        raw=summaries,
    )


def _compare(req: CompareRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.compare import compare_results

    rep.stage("对比两期成果")
    result = compare_results(
        req.baseline,
        req.current,
        req.output,
        max_distance_m=req.max_distance_m,
        min_iou=req.min_iou,
        area_tolerance_m2=req.area_tolerance_m2,
        area_crs=req.area_crs,
    )
    names = {"trees": "单木", "invasion": "米草"}
    highlights = [
        _h(
            f"{names.get(kind, kind)}变化",
            f"{values['change_counts']}（基期 {values['baseline_count']} / 现期 {values['current_count']}）",
        )
        for kind, values in result["results"].items()
    ]
    return TaskResult("compare", True, 0, result, highlights, req.output, raw=result)


def _summarize(req: SummarizeRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.summarize import summarize_results

    rep.stage("按分区/网格汇总指标")
    result = summarize_results(
        req.source,
        req.output,
        zones=req.zones,
        zone_id_field=req.zone_id_field,
        grid_size_m=req.grid_size_m,
        area_crs=req.area_crs,
    )
    highlights = [_h("统计分区数", f"{result['zone_count']} 个")]
    totals = result.get("totals") or {}
    if "tree_count" in totals:
        highlights.append(_h("单木合计", f"{totals['tree_count']:,} 株"))
    if "invasion_total_area_hm2" in totals:
        highlights.append(_h("米草面积合计", f"{totals['invasion_total_area_hm2']:.4f} hm²"))
    return TaskResult("summarize", True, 0, result, highlights, req.output, raw=result)


def _qc(req: QcRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.quality import run_qc

    rep.stage("检查成果完整性、几何与统计一致性")
    report = run_qc(
        req.source,
        req.output,
        confidence_threshold=req.confidence_threshold,
        max_tree_area_m2=req.max_tree_area_m2,
        full=req.full,
    )
    ok = report.is_valid and not (req.strict and bool(report.issues))
    errors = sum(1 for issue in report.issues if issue.severity == "ERROR")
    warnings = sum(1 for issue in report.issues if issue.severity != "ERROR")
    highlights = [
        _h("质检结论", qc_label(report.status)),
        _h("必须处理（ERROR）", f"{errors} 项"),
        _h("建议关注（WARNING）", f"{warnings} 项"),
    ]
    if report.report_path:
        highlights.append(_h("质检报告", report.report_path))
    return TaskResult(
        "qc", ok, 0 if ok else 1, report.to_dict(), highlights, req.output, report.status, raw=report
    )


def _evaluate(req: EvaluateRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..analysis.evaluate import evaluate_results

    rep.stage("计算精度并扫描阈值")
    result = evaluate_results(
        req.predictions,
        req.ground_truth,
        req.output,
        kind=req.kind,
        confidence_threshold=req.confidence_threshold,
        min_area_m2=req.min_area_m2,
        max_distance_m=req.max_distance_m,
        min_iou=req.min_iou,
        confidence_sweep=req.confidence_sweep,
        min_area_sweep=req.min_area_sweep,
        area_crs=req.area_crs,
        min_precision=req.min_precision,
        min_recall=req.min_recall,
        min_f1=req.min_f1,
    )
    best = result["best"]
    passed = bool(result["quality_gate"]["passed"])
    highlights = [
        _h("精确率 Precision", f"{best['precision']:.4f}"),
        _h("召回率 Recall", f"{best['recall']:.4f}"),
        _h("综合 F1", f"{best['f1']:.4f}"),
        _h("推荐阈值", f"置信度 {best['confidence_threshold']}，最小面积 {best['min_area_m2']}"),
        _h("质量门禁", "通过" if passed else "未通过"),
    ]
    return TaskResult("evaluate", passed, 0 if passed else 1, result, highlights, req.output, raw=result)


def _package(req: PackageRequest, run_id, rep: Reporter, base) -> TaskResult:
    from ..export.package import package_results

    result = package_results(
        req.source,
        req.output,
        create_zip=req.create_zip,
        run_quality_checks=req.run_quality_checks,
        reporter=rep,
    )
    gpkg = Path(req.output) / "ecological_results.gpkg"
    highlights = [
        _h("交付数据", str(gpkg)),
        _h("质检状态", qc_label(result.get("qc_status"))),
        _h("交付文件数", f"{len(result['files'])} 个"),
    ]
    if result.get("zip_path"):
        highlights.append(_h("ZIP 归档", result["zip_path"]))
    return TaskResult("package", True, 0, result, highlights, req.output, result.get("qc_status"), raw=result)


def _info(req: InfoRequest, run_id, rep: Reporter, base) -> TaskResult:
    from .. import diagnostics

    rep.stage("巡检显卡、内存、磁盘、依赖与模型")
    config = _config(req, base)
    extra = {"workspace": req.workspace} if req.workspace else {}
    snapshot = diagnostics.collect_environment(config=config, **extra)
    assessment = diagnostics.assess_environment(snapshot)
    gpu = (
        f"{snapshot.gpu_name} · {snapshot.gpu_memory_gb:.0f} GB 显存"
        if snapshot.gpu_name
        else "未检测到可用显卡（将使用 CPU，速度很慢）"
    )
    memory = (
        f"{snapshot.memory_total_gb:.0f} GB（可用 {snapshot.memory_available_gb or 0:.0f} GB）"
        if snapshot.memory_total_gb is not None
        else "未知"
    )
    highlights = [
        _h("环境结论", assessment.label),
        _h("显卡", gpu),
        _h("内存", memory),
        _h("磁盘余量", f"{snapshot.disk_free_gb:.0f} GB / 共 {snapshot.disk_total_gb:.0f} GB"),
    ]
    for model in snapshot.models:
        highlights.append(_h(model.label, "已就绪" if model.exists else "未找到"))
    ok = assessment.level != "blocked"
    payload = {"snapshot": asdict(snapshot), "assessment": asdict(assessment)}
    return TaskResult("info", ok, 0 if ok else 1, payload, highlights, None, raw=(snapshot, assessment))


_HANDLERS: dict[str, Callable[..., TaskResult]] = {
    "inspect": _inspect,
    "infer": _infer,
    "invasion": _invasion,
    "assess": _assess,
    "batch": _batch,
    "compare": _compare,
    "summarize": _summarize,
    "qc": _qc,
    "evaluate": _evaluate,
    "package": _package,
    "info": _info,
}


def execute(
    request: BaseRequest,
    *,
    run_id: Optional[str] = None,
    reporter: Optional[Reporter] = None,
    config: Optional[MhiAppConfig] = None,
) -> TaskResult:
    """执行一个请求。

    Args:
        request: 任一操作的请求模型（见 ``service.requests``）。
        run_id: 追踪标识；未给出时由流水线使用默认值。
        reporter: 进度汇报器；默认不汇报。
        config: 基础配置；默认读取 ``request.config_file`` 或系统默认配置。
    """
    try:
        handler = _HANDLERS[request.operation]
    except KeyError:
        raise ValueError(f"未知操作: {request.operation}") from None
    return handler(request, run_id, ensure_reporter(reporter), config)
