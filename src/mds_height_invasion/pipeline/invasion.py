"""互花米草独立解译应用服务。"""

from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import Optional

from ..analysis.quality import run_qc
from ..analysis.results import create_run_manifest, read_json, save_run_manifest
from ..analysis.spatial import read_vector
from ..config import MhiAppConfig
from ..contracts import RunSummary
from ..invasion.segmenter import SpartinaSegmenter
from ..progress import Reporter, ensure_reporter
from ..utils.geo_calc import calculate_polygon_metrics
from ..utils.raster_io import read_raster_metadata


def run_invasion(
    image_path: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    *,
    weights_path: Optional[str | Path] = None,
    min_area_m2: float | None = None,
    conf_threshold: float | None = None,
    tile_sizes: list[int] | None = None,
    model_input_size: int | None = None,
    overlap_rate: float | None = None,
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
    output.mkdir(parents=True, exist_ok=True)
    meta = read_raster_metadata(image)
    segmenter = SpartinaSegmenter(
        weights_path=weights_path or config.invasion.weights,
        min_patch_area_m2=min_area_m2 if min_area_m2 is not None else config.invasion.min_patch_area_m2,
        conf_threshold=conf_threshold if conf_threshold is not None else config.invasion.conf_threshold,
        device=config.detection.device,
        tile_sizes=tile_sizes or config.invasion.tile_sizes,
        tile_levels=None if (tile_sizes or config.invasion.tile_sizes) else config.invasion.tile_levels,
        model_input_size=model_input_size or config.invasion.model_input_size,
        overlap_rate=overlap_rate if overlap_rate is not None else config.invasion.overlap_rate,
        area_crs=area_crs,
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
    artifacts = segmenter.last_output
    if artifacts is None:
        raise RuntimeError("分割任务未产生成果清单")
    extent_path = output / "analysis_extent.geojson"
    valid_area_hm2 = float(read_json(artifacts.manifest_path).get("valid_area_hm2", 0.0))
    if valid_area_hm2 <= 0:
        extent = read_vector(extent_path).geometry.iloc[0]
        valid_area_hm2 = calculate_polygon_metrics(extent, meta.crs, area_crs=area_crs)[0] / 10000.0
    summary = RunSummary(
        image_name=image.name,
        image_path=str(image),
        run_id=run_id or "run_local",
        timestamp=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        width_px=meta.width,
        height_px=meta.height,
        gsd_m=round(meta.gsd_x_m, 4),
        coverage_area_hm2=round(meta.coverage_area_hm2, 6),
        crs_wkt=meta.crs.to_wkt(),
        valid_area_hm2=round(valid_area_hm2, 6),
        analysis_extent_path=str(extent_path),
        area_crs=area_crs,
        invasion_patch_count=len(patches),
        invasion_total_area_hm2=round(sum(patch.area_hm2 for patch in patches), 6),
        invasion_ratio_percent=round(sum(patch.area_hm2 for patch in patches) / valid_area_hm2 * 100.0, 4)
        if valid_area_hm2 > 0
        else 0.0,
        vector_paths={
            "invasion_spartina": artifacts.final_vector_path,
            "invasion_manifest": artifacts.manifest_path,
        },
        elapsed_seconds=round(time.time() - started, 2),
    )
    manifest = create_run_manifest(
        output_dir=output,
        operation="invasion",
        summary=summary,
        config=config,
        artifacts={"invasion": [artifacts.final_vector_path], "metadata": [artifacts.manifest_path]},
        analysis_extent=extent_path,
        processing={
            "config": config.model_dump(mode="json"),
            "weights": str(weights_path or config.invasion.weights),
            "area_crs": area_crs,
        },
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
            raise RuntimeError(f"米草成果 QC 未通过: {qc.report_path}")
    return summary
