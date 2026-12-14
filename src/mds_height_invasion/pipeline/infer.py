"""单景影像单木识别与冠幅形态量化主流水线 (run_single_inference).

支持正射遥感大图的高通量单木感知、跨切片接边去重、冠幅特征量化与 GIS 矢量落盘.
"""

from __future__ import annotations

import datetime
import math
import time
from pathlib import Path
from typing import Dict, List, Optional
import numpy as np
import rasterio

from ..analysis.quality import run_qc
from ..analysis.results import create_run_manifest, save_run_manifest
from ..analysis.spatial import (
    clip_tree_observations,
    compute_valid_area_hm2,
    polygonal,
    raster_data_footprint,
    resolve_analysis_extent,
    save_analysis_extent,
    window_intersects_extent,
)
from ..config import MhiAppConfig
from ..contracts import DetectionBox, RunSummary, TreeObservation
from ..core.crown import TreeCrownEstimator
from ..core.detector import TreeDetector
from ..core.tiler import SlidingWindowTiler, apply_nms
from ..export.gis import export_tree_observations
from ..height import attach_tree_heights
from ..log import get_logger
from ..progress import Reporter, ensure_reporter
from ..utils.raster_io import read_raster_metadata

log = get_logger("pipeline_infer")


def run_single_inference(
    image_path: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    weights_path: Optional[str | Path] = None,
    conf_threshold: Optional[float] = None,
    iou_threshold: Optional[float] = None,
    tile_size: Optional[int] = None,
    overlap_rate: Optional[float] = None,
    # 高程数据源 (可选，用于株高识别)
    dsm_path: Optional[str | Path] = None,
    dem_path: Optional[str | Path] = None,
    chm_path: Optional[str | Path] = None,
    las_path: Optional[str | Path] = None,
    # 成果导出格式
    export_format: str = "shp",
    draw_preview: bool = True,
    run_id: Optional[str] = None,
    aoi: Optional[str | Path] = None,
    exclude_mask: Optional[str | Path] = None,
    valid_mask: Optional[str | Path] = None,
    area_crs: Optional[str] = None,
    run_qc_enabled: bool = True,
    write_manifest: bool = True,
    reporter: Optional[Reporter] = None,
) -> RunSummary:
    """端到端执行单景正射影像的单木识别与冠幅量化."""
    rep = ensure_reporter(reporter)
    rep.stage("读取影像与分析范围")
    t_start = time.time()
    img_file = Path(image_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not img_file.exists():
        raise FileNotFoundError(f"找不到正射影像文件: {img_file}")

    log.info("开始单木识别")
    log.info("输入影像: '{}' 输出目录: '{}'", img_file.name, out_dir)

    # 1. 探测遥感影像元数据
    meta = read_raster_metadata(img_file)
    width = meta.width
    height = meta.height
    bands = meta.count
    transform = meta.transform
    crs = meta.crs
    nodata = meta.nodata
    crs_wkt = crs.to_wkt() if crs else None
    gsd_m = meta.gsd_x_m
    coverage_hm2 = meta.coverage_area_hm2
    with rasterio.open(img_file) as source:
        requested_extent = resolve_analysis_extent(
            bounds=source.bounds,
            crs=crs,
            aoi=aoi,
            exclude_mask=exclude_mask,
            valid_mask=valid_mask,
        )
    footprint = raster_data_footprint(img_file, target_crs=crs)
    analysis_extent = polygonal(requested_extent.intersection(footprint))
    if analysis_extent is None:
        raise ValueError("AOI 与影像有效观测区没有交集")
    extent_path = save_analysis_extent(analysis_extent, crs, out_dir / "analysis_extent.geojson")
    valid_area_hm2 = compute_valid_area_hm2(img_file, requested_extent, crs, area_crs=area_crs)

    log.info(
        "影像规格: 分辨率={}x{} 波段数={} GSD={:.4f}m 覆盖面积={:.3f}hm² 坐标系={}",
        width,
        height,
        bands,
        gsd_m,
        coverage_hm2,
        crs.to_string() if crs else "未知",
    )

    # 2. 初始化目标检测器与滑动切片器
    rep.stage("加载单木检测模型")
    weights = weights_path or config.detection.weights
    detector = TreeDetector(
        weights_path=weights,
        conf_threshold=conf_threshold if conf_threshold is not None else config.detection.conf_threshold,
        iou_threshold=iou_threshold if iou_threshold is not None else config.detection.iou_threshold,
        model_input=config.detection.model_input,
        device=config.detection.device,
    )

    t_size = tile_size or config.detection.tile_size
    o_rate = overlap_rate if overlap_rate is not None else config.detection.overlap_rate
    tiler = SlidingWindowTiler(tile_size=t_size, overlap_rate=o_rate)
    windows = [
        window
        for window in tiler.generate_windows(width, height)
        if window_intersects_extent(window, transform, analysis_extent)
    ]
    if not windows:
        raise ValueError("分析范围内没有可推理窗口")
    log.info("生成滑动推理窗口: 切片边长={}px 重叠率={:.1%} 总切片数={}", t_size, o_rate, len(windows))

    # 3. 流式分块推断与目标收集
    all_raw_detections: List[DetectionBox] = []
    rep.stage("单木检测（滑动窗口推理）", total=len(windows))
    with rasterio.open(img_file) as src:
        valid_tile_count = 0
        for i, win in enumerate(windows):
            rep.advance(i, len(windows))
            # 仅读取前 3 波段 (RGB)
            read_bands = min(3, bands)
            indexes = list(range(1, read_bands + 1))
            patch_data = src.read(indexes=indexes, window=win)
            # 转换为 HxWxC
            patch_rgb = np.transpose(patch_data, (1, 2, 0))

            if not tiler.is_tile_valid(patch_rgb, nodata_val=nodata):
                continue

            valid_tile_count += 1
            boxes = detector.predict_patch(
                patch_rgb,
                offset_x=float(win.col_off),
                offset_y=float(win.row_off),
            )
            all_raw_detections.extend(boxes)

    rep.advance(len(windows), len(windows))
    log.info(
        "切片推理完毕: 有效前景切片={}/{} 原始检出目标框={}",
        valid_tile_count,
        len(windows),
        len(all_raw_detections),
    )

    # 4. 全局跨切片边界 NMS 去重
    rep.stage("跨切片去重与冠幅量化")
    merged_boxes = apply_nms(all_raw_detections, iou_threshold=detector.iou_threshold)
    log.info("跨切片 NMS 融合完毕: 去重保留植株目标数={}", len(merged_boxes))
    detector.release()

    # 5. 构造成单木观测实体 (TreeObservation)
    observations: List[TreeObservation] = []
    species_counter: Dict[str, int] = {}
    crown_estimator = TreeCrownEstimator(
        transform=transform,
        crs=meta.crs,
        gsd_x_m=meta.gsd_x_m,
        gsd_y_m=meta.gsd_y_m,
        total_survey_area_m2=valid_area_hm2 * 10000.0,
    )

    for idx, b in enumerate(merged_boxes):
        observations.append(
            crown_estimator.estimate_observation(b, tree_id=f"T_{idx + 1:06d}", use_ellipse_approx=False)
        )
    observations = clip_tree_observations(observations, analysis_extent, crs, area_crs=area_crs)
    for observation in observations:
        species_counter[observation.class_name] = species_counter.get(observation.class_name, 0) + 1

    # 6. 单木冠幅与林冠覆盖度量化分析
    crown_areas = [
        obs.crown_area_m2 for obs in observations if obs.crown_area_m2 is not None and obs.crown_area_m2 > 0.0
    ]
    crown_summary: Dict[str, float] = {}
    if crown_areas:
        canopy_metrics = crown_estimator.compute_canopy_metrics(observations)
        crown_summary = {
            "avg_crown_area_m2": canopy_metrics["avg_crown_area_m2"],
            "max_crown_area_m2": round(float(np.max(crown_areas)), 2),
            "min_crown_area_m2": round(float(np.min(crown_areas)), 2),
            "total_crown_area_m2": canopy_metrics["total_crown_area_m2"],
            "canopy_cover_percent": canopy_metrics["canopy_cover_pct"],
        }
        log.info(
            "林木冠幅统计汇总: 平均冠幅={:.2f}m² 总冠幅面积={:.2f}m² 林冠覆盖率={:.2f}%",
            crown_summary["avg_crown_area_m2"],
            crown_summary["total_crown_area_m2"],
            crown_summary["canopy_cover_percent"],
        )

    # 6.5 单木株高与冠体体积提取（提供高程源时自动启用）
    height_summary: dict = {}
    elevation_source: Optional[str] = None
    if any((dsm_path, dem_path, chm_path, las_path)):
        rep.stage("融合高程数据提取单木株高")
        height_summary = attach_tree_heights(
            observations,
            rgb_path=img_file,
            dsm_path=dsm_path,
            dem_path=dem_path,
            chm_path=chm_path,
            las_path=las_path,
            height_config=config.height,
        )
        elevation_source = height_summary.get("source")

    # 7. 导出空间矢量与报表文件
    rep.stage("导出单木成果")
    stem_name = img_file.stem
    vec_path = out_dir / f"{stem_name}_trees"
    saved_vec = export_tree_observations(
        observations,
        output_path=vec_path,
        crs_wkt=crs_wkt,
        export_format=export_format,
    )
    # 同时生成一份便于直接浏览的 CSV
    csv_path = out_dir / f"{stem_name}_trees.csv"
    export_tree_observations(observations, output_path=csv_path, export_format="csv")

    elapsed = round(time.time() - t_start, 2)
    density = round(len(observations) / valid_area_hm2, 4) if valid_area_hm2 > 0 else None

    summary = RunSummary(
        image_name=img_file.name,
        image_path=str(img_file),
        run_id=run_id or "run_local",
        timestamp=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        width_px=width,
        height_px=height,
        gsd_m=round(gsd_m, 4) if gsd_m else None,
        coverage_area_hm2=coverage_hm2,
        crs_wkt=crs_wkt,
        valid_area_hm2=valid_area_hm2,
        analysis_extent_path=str(extent_path),
        area_crs=area_crs,
        tree_count=len(observations),
        tree_species_distribution=species_counter,
        tree_density_per_hm2=density,
        tree_crown_summary=crown_summary,
        tree_height_summary=height_summary,
        elevation_source=elevation_source,
        vector_paths={"vector": str(saved_vec), "csv": str(csv_path)},
        elapsed_seconds=elapsed,
    )
    if write_manifest:
        manifest = create_run_manifest(
            output_dir=out_dir,
            operation="infer",
            summary=summary,
            config=config,
            artifacts={"trees": [saved_vec], "tables": [csv_path]},
            analysis_extent=extent_path,
            processing={
                "config": config.model_dump(mode="json"),
                "weights": str(weights),
                "area_crs": area_crs,
            },
        )
        save_run_manifest(out_dir, manifest)
        if run_qc_enabled:
            rep.stage("成果质检")
            qc = run_qc(out_dir, full=False)
            summary.qc_status = qc.status
            manifest["summary"] = create_run_manifest(
                output_dir=out_dir,
                operation="infer",
                summary=summary,
                config=config,
            )["summary"]
            manifest["qc"] = qc.to_dict()
            manifest["status"] = "succeeded" if qc.is_valid else "failed"
            save_run_manifest(out_dir, manifest)
            if not qc.is_valid:
                raise RuntimeError(f"单木成果 QC 未通过: {qc.report_path}")

    log.info("单木识别完成，用时 {:.2f}s", elapsed)
    return summary
