"""单景影像单木识别与多源株高融合主流水线 (run_single_inference).

支持独立正射影像、或联动 CHM/DSM/DEM/LAS 执行端到端一体化解译与矢量落盘.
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
from ..core.detector import TreeDetector
from ..core.tiler import SlidingWindowTiler, apply_nms
from ..export.gis import export_tree_observations
from ..height.estimator import TreeHeightEstimator
from ..log import get_logger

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
    # 多源高程输入参数
    chm_path: Optional[str | Path] = None,
    dsm_path: Optional[str | Path] = None,
    dem_path: Optional[str | Path] = None,
    las_path: Optional[str | Path] = None,
    las_grid_size: Optional[float] = None,
    # 成果导出格式
    export_format: str = "shp",
    draw_preview: bool = True,
    run_id: Optional[str] = None,
) -> RunSummary:
    """端到端执行单景正射影像的单木识别与树高解译."""
    t_start = time.time()
    img_file = Path(image_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not img_file.exists():
        raise FileNotFoundError(f"找不到正射影像文件: {img_file}")

    log.info("========== [任务启动] 单景正射影像综合监测流水线 ==========")
    log.info("输入影像: '{}' 输出目录: '{}'", img_file.name, out_dir)

    # 1. 探测遥感影像元数据
    with rasterio.open(img_file) as src:
        width = src.width
        height = src.height
        bands = src.count
        transform = src.transform
        crs = src.crs
        nodata = src.nodata
        crs_wkt = crs.to_wkt() if crs else None

        # 计算像元物理分辨率 (GSD)
        gsd_x = abs(transform.a)
        gsd_y = abs(transform.e)
        gsd_val = (gsd_x + gsd_y) / 2.0
        
        # 经纬度米制换算
        is_geographic = crs and crs.is_geographic
        if is_geographic:
            # 取图像中心点纬度
            _, center_lat = xy(transform, height // 2, width // 2)
            m_per_deg_lat = 111320.0
            m_per_deg_lon = m_per_deg_lat * math.cos(math.radians(center_lat))
            gsd_m = float((gsd_x * m_per_deg_lon + gsd_y * m_per_deg_lat) / 2.0)
            area_m2 = float(width * height * gsd_x * m_per_deg_lon * gsd_y * m_per_deg_lat)
        else:
            gsd_m = float(gsd_val)
            area_m2 = float(width * height * gsd_x * gsd_y)

        coverage_hm2 = round(area_m2 / 10000.0, 4)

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

    for idx, b in enumerate(merged_boxes):
        tree_id = f"T_{idx+1:06d}"
        species_counter[b.class_name] = species_counter.get(b.class_name, 0) + 1

        # 换算地理坐标
        geo_x0, geo_y0 = xy(transform, b.ymin, b.xmin)
        geo_x1, geo_y1 = xy(transform, b.ymax, b.xmax)
        min_x, max_x = min(geo_x0, geo_x1), max(geo_x0, geo_x1)
        min_y, max_y = min(geo_y0, geo_y1), max(geo_y0, geo_y1)
        
        c_x = (min_x + max_x) / 2.0
        c_y = (min_y + max_y) / 2.0
        crown_geom = shapely_box(min_x, min_y, max_x, max_y)

        # 估算冠幅地理物理长宽
        if is_geographic:
            width_m = (max_x - min_x) * m_per_deg_lon
            height_m = (max_y - min_y) * m_per_deg_lat
        else:
            width_m = max_x - min_x
            height_m = max_y - min_y
        crown_area_m2 = width_m * height_m

        observations.append(
            TreeObservation(
                tree_id=tree_id,
                class_name=b.class_name,
                confidence=b.confidence,
                box_px=(b.xmin, b.ymin, b.xmax, b.ymax),
                center_geo=(c_x, c_y),
                crown_geom_geo=crown_geom,
                crown_area_m2=crown_area_m2,
                crown_width_m=width_m,
                crown_height_m=height_m,
            )
        )

    # 6. 多源高程驱动的营造林株高反演 (若提供了对应数据)
    height_estimator = TreeHeightEstimator.from_inputs(
        chm_path=chm_path,
        dsm_path=dsm_path,
        dem_path=dem_path,
        las_path=las_path,
        las_grid_size=las_grid_size or config.height.las_grid_size,
        min_valid_height=config.height.min_valid_height,
        max_valid_height=config.height.max_valid_height,
    )

    height_summary: Dict[str, float] = {}
    if height_estimator is not None:
        observations = height_estimator.annotate_observations(observations, transform)
        valid_heights = [
            obs.height_metrics.h_max
            for obs in observations
            if obs.height_metrics and obs.height_metrics.h_max > 0.0
        ]
        if valid_heights:
            height_summary = {
                "avg_height_m": round(float(np.mean(valid_heights)), 2),
                "max_height_m": round(float(np.max(valid_heights)), 2),
                "min_height_m": round(float(np.min(valid_heights)), 2),
                "p95_height_m": round(float(np.percentile(valid_heights, 95)), 2),
            }
            log.info("营造林株高统计汇总: 均高={:.2f}m 最大高={:.2f}m P95={:.2f}m", 
                     height_summary["avg_height_m"], height_summary["max_height_m"], height_summary["p95_height_m"])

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
        tree_height_summary=height_summary,
        vector_paths={"vector": str(saved_vec), "csv": str(csv_path)},
        elapsed_seconds=elapsed,
    )

    log.info("========== [任务完成] 单木识别与株高反演耗时: {:.2f}s ==========", elapsed)
    return summary
