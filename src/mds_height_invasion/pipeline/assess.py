"""单景综合生态评估应用服务。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from ..analysis.quality import run_qc
from ..analysis.results import create_run_manifest, save_run_manifest
from ..config import MhiAppConfig
from ..contracts import RunSummary
from ..invasion.segmenter import SpartinaSegmenter
from ..progress import Reporter, ensure_reporter
from ..report.renderer import EcologicalReportRenderer
from .infer import run_single_inference


def run_assessment(
    image_path: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    *,
    weights_path: Optional[str | Path] = None,
    invasion_weights: Optional[str | Path] = None,
    tile_size: int | None = None,
    inv_scale: dict | None = None,
    dsm_path: Optional[str | Path] = None,
    dem_path: Optional[str | Path] = None,
    chm_path: Optional[str | Path] = None,
    las_path: Optional[str | Path] = None,
    export_format: str = "shp",
    run_id: str | None = None,
    aoi: str | Path | None = None,
    exclude_mask: str | Path | None = None,
    valid_mask: str | Path | None = None,
    area_crs: str | None = None,
    run_qc_enabled: bool = True,
    reporter: Reporter | None = None,
) -> RunSummary:
    rep = ensure_reporter(reporter)
    started = time.time()
    image = Path(image_path)
    output = Path(output_dir)
    rep.overall(0, 3, "单木识别与株高冠幅量化")
    summary = run_single_inference(
        image_path=image,
        output_dir=output,
        config=config,
        weights_path=weights_path,
        tile_size=tile_size,
        dsm_path=dsm_path,
        dem_path=dem_path,
        chm_path=chm_path,
        las_path=las_path,
        export_format=export_format,
        run_id=run_id,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        area_crs=area_crs,
        run_qc_enabled=False,
        write_manifest=False,
        reporter=rep,
    )
    rep.overall(1, 3, "互花米草斑块识别")
    scale_options = inv_scale or {
        "tile_sizes": config.invasion.tile_sizes,
        "tile_levels": None if config.invasion.tile_sizes else config.invasion.tile_levels,
        "model_input_size": config.invasion.model_input_size,
        "overlap_rate": config.invasion.overlap_rate,
    }
    segmenter = SpartinaSegmenter(
        weights_path=invasion_weights or config.invasion.weights,
        min_patch_area_m2=config.invasion.min_patch_area_m2,
        conf_threshold=config.invasion.conf_threshold,
        area_crs=area_crs,
        **scale_options,
    )
    patches = segmenter.segment_image(
        image,
        output,
        export_format=export_format,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        reporter=rep,
    )
    rep.overall(2, 3, "生成报告与质检")
    rep.stage("生成综合评估报告")
    summary.invasion_patch_count = len(patches)
    summary.invasion_total_area_hm2 = round(sum(patch.area_hm2 for patch in patches), 6)
    if segmenter.last_output:
        summary.vector_paths["invasion_spartina"] = segmenter.last_output.final_vector_path
        summary.vector_paths["invasion_manifest"] = segmenter.last_output.manifest_path
    if summary.valid_area_hm2 and summary.valid_area_hm2 > 0:
        summary.invasion_ratio_percent = round(
            summary.invasion_total_area_hm2 / summary.valid_area_hm2 * 100.0, 4
        )
    summary.elapsed_seconds = round(time.time() - started, 2)
    report_path = output / f"{image.stem}_ecological_assessment.md"
    EcologicalReportRenderer.render_markdown_report(
        summaries=[summary],
        report_file=report_path,
        total_elapsed_seconds=summary.elapsed_seconds,
        title=f"样区生态健康与营造林综合评估报告 - {image.stem}",
    )
    html_report_path = output / f"{image.stem}_ecological_assessment.html"
    EcologicalReportRenderer.render_html_report(
        summaries=[summary],
        report_file=html_report_path,
        total_elapsed_seconds=summary.elapsed_seconds,
        title=f"样区生态健康与营造林综合评估报告 - {image.stem}",
    )
    artifacts = {
        "trees": [summary.vector_paths["vector"]],
        "tables": [summary.vector_paths["csv"]],
        "reports": [report_path, html_report_path],
    }
    if summary.vector_paths.get("invasion_spartina"):
        artifacts["invasion"] = [summary.vector_paths["invasion_spartina"]]
    manifest = create_run_manifest(
        output_dir=output,
        operation="assess",
        summary=summary,
        config=config,
        artifacts=artifacts,
        analysis_extent=summary.analysis_extent_path,
        processing={"config": config.model_dump(mode="json"), "area_crs": area_crs},
    )
    save_run_manifest(output, manifest)
    if run_qc_enabled:
        rep.stage("成果质检")
        qc = run_qc(output, full=False)
        summary.qc_status = qc.status
        manifest["summary"] = summary.__dict__
        manifest["qc"] = qc.to_dict()
        manifest["status"] = "succeeded" if qc.is_valid else "failed"
        save_run_manifest(output, manifest)
        if not qc.is_valid:
            raise RuntimeError(f"综合评估成果 QC 未通过: {qc.report_path}")
    rep.overall(3, 3, "完成")
    return summary
