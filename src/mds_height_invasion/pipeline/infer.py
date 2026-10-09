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
from rasterio.transform import xy
from shapely.geometry import box as shapely_box

from ..config import MhiAppConfig
from ..contracts import DetectionBox, RunSummary, TreeObservation
from ..core.crown import TreeCrownEstimator
from ..core.detector import TreeDetector
from ..core.tiler import SlidingWindowTiler, apply_nms
from ..export.gis import export_tree_observations
from ..log import get_logger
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
    # 成果导出格式
    export_format: str = "shp",
    draw_preview: bool = True,
    run_id: Optional[str] = None,
) -> RunSummary:
    """端到端执行单景正射影像的单木识别与冠幅量化."""
    t_start = time.time()
    img_file = Path(image_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not img_file.exists():
        raise FileNotFoundError(f"找不到正射影像文件: {img_file}")

    log.info("========== [任务启动] 单景正射影像综合监测流水线 ==========")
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

    log.info(
        "影像规格: 分辨率={}x{} 波段数={} GSD={:.4f}m 覆盖面积={:.3f}hm² 坐标系={}",
        width, height, bands, gsd_m, coverage_hm2, crs.to_string() if crs else "未知"
    )

    # 2. 初始化目标检测器与滑动切片器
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
    windows = tiler.generate_windows(width, height)
    log.info("生成滑动推理窗口: 切片边长={}px 重叠率={:.1%} 总切片数={}", t_size, o_rate, len(windows))

    # 3. 流式分块推断与目标收集
    all_raw_detections: List[DetectionBox] = []
    with rasterio.open(img_file) as src:
        valid_tile_count = 0
        for i, win in enumerate(windows):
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

    log.info("切片推理完毕: 有效前景切片={}/{} 原始检出目标框={}", valid_tile_count, len(windows), len(all_raw_detections))

    # 4. 全局跨切片边界 NMS 去重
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
        total_survey_area_m2=coverage_hm2 * 10000.0 if coverage_hm2 else None,
    )

    for idx, b in enumerate(merged_boxes):
        tree_id = f"T_{idx+1:06d}"
        species_counter[b.class_name] = species_counter.get(b.class_name, 0) + 1
        obs = crown_estimator.estimate_observation(b, tree_id=tree_id, use_ellipse_approx=False)
        observations.append(obs)

    # 6. 单木冠幅与林冠覆盖度量化分析
    crown_areas = [
        obs.crown_area_m2
        for obs in observations
        if obs.crown_area_m2 is not None and obs.crown_area_m2 > 0.0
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

    # 7. 导出空间矢量与报表文件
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
    density = round(len(observations) / max(0.001, coverage_hm2), 1) if coverage_hm2 else None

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
        tree_count=len(observations),
        tree_species_distribution=species_counter,
        tree_density_per_hm2=density,
        tree_crown_summary=crown_summary,
        vector_paths={"vector": str(saved_vec), "csv": str(csv_path)},
        elapsed_seconds=elapsed,
    )

    log.info("========== [任务完成] 单木识别与冠幅量化耗时: {:.2f}s ==========", elapsed)
    return summary
