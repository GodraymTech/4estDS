"""批量高通量数据解译流水线 (run_batch_inference).

支持全目录正射影像自动化巡检、互花米草入侵检测联动、指标累计汇算与生态实践总结报告导出.
"""
from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import Dict, List, Optional
import pandas as pd

from ..config import MhiAppConfig
from ..contracts import RunSummary
from ..invasion.segmenter import SpartinaSegmenter
from ..log import get_logger
from ..report.renderer import EcologicalReportRenderer
from .infer import run_single_inference

log = get_logger("pipeline_batch")


def run_batch_inference(
    input_dir: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    # 互花米草入侵种联动参数
    check_invasion: bool = False,
    invasion_weights: Optional[str | Path] = None,
    invasion_scale_options: Optional[dict] = None,
    min_invasion_area_m2: float = 10.0,
    # 选项
    file_glob: str = "*.tif",
    export_format: str = "shp",
    generate_report: bool = True,
    run_id: Optional[str] = None,
) -> List[RunSummary]:
    """批量执行目录下全部正射影像的单木识别、冠幅形态量化与入侵种综合解译."""
    t_start = time.time()
    in_dir = Path(input_dir)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not in_dir.exists():
        raise FileNotFoundError(f"找不到输入目录: {in_dir}")

    # 扫描支持的正射大图
    images = sorted(list(in_dir.glob(file_glob)))
    if not images:
        images = sorted(list(in_dir.glob("*.tiff")))

    log.info("========== [批量任务启动] 大规模遥感数据自动化解译流水线 ==========")
    log.info(
        "扫描目录: '{}' 匹配通配符: '{}' 检索到正射影像数: {} 入侵联动: {}",
        in_dir, file_glob, len(images), "启用" if check_invasion else "未启用"
    )

    if not images:
        log.warning("未检索到任何符合条件的影像文件，批量任务终止")
        return []

    # 若启用入侵种联动检测，预先初始化分割器
    spartina_segmenter: Optional[SpartinaSegmenter] = None
    if check_invasion:
        inv_w = invasion_weights or config.invasion.weights
        spartina_segmenter = SpartinaSegmenter(
            weights_path=inv_w,
            min_patch_area_m2=min_invasion_area_m2 or config.invasion.min_patch_area_m2,
            conf_threshold=config.invasion.conf_threshold,
            **(
                invasion_scale_options
                or {
                    "tile_sizes": config.invasion.tile_sizes,
                    "tile_levels": None if config.invasion.tile_sizes else config.invasion.tile_levels,
                    "model_input_size": config.invasion.model_input_size,
                    "overlap_rate": config.invasion.overlap_rate,
                }
            ),
        )

    summaries: List[RunSummary] = []
    total_area_hm2 = 0.0
    total_tree_count = 0
    total_invasion_area_hm2 = 0.0

    for i, img_p in enumerate(images, 1):
        log.info(">>> 正在处理第 [{}/{}] 景影像: '{}'", i, len(images), img_p.name)
        stem = img_p.stem
        img_out_dir = out_dir / stem
        try:
            # 1. 单木感知与冠幅量化
            summary = run_single_inference(
                image_path=img_p,
                output_dir=img_out_dir,
                config=config,
                export_format=export_format,
                run_id=run_id,
            )

            # 2. 联动外来入侵种 (互花米草) 大尺度斑块分割
            if check_invasion and spartina_segmenter is not None:
                log.info("联动执行互花米草斑块分割: '{}'", img_p.name)
                inv_patches = spartina_segmenter.segment_image(
                    image_path=img_p,
                    output_dir=img_out_dir,
                    export_format=export_format,
                )
                summary.invasion_patch_count = len(inv_patches)
                summary.invasion_total_area_hm2 = sum(p.area_hm2 for p in inv_patches)
                if summary.coverage_area_hm2 and summary.coverage_area_hm2 > 0:
                    summary.invasion_ratio_percent = round(
                        (summary.invasion_total_area_hm2 / summary.coverage_area_hm2) * 100.0, 2
                    )
                summary.vector_paths["invasion_spartina"] = str(
                    img_out_dir / f"{stem}_spartina.{export_format}"
                )
                total_invasion_area_hm2 += summary.invasion_total_area_hm2

            summaries.append(summary)
            if summary.coverage_area_hm2:
                total_area_hm2 += summary.coverage_area_hm2
            total_tree_count += summary.tree_count

        except Exception as e:
            log.exception("处理影像 '{}' 时发生异常: {}", img_p.name, e)

    elapsed_all = round(time.time() - t_start, 2)
    log.info(
        "========== [批量任务完成] 完成影像={}/{} 累计面积={:.2f}hm² 检出红树={}株 米草入侵={:.3f}hm² 耗时={:.2f}s ==========",
        len(summaries), len(images), total_area_hm2, total_tree_count, total_invasion_area_hm2, elapsed_all
    )

    # 导出批量结构化汇总表 (CSV)
    if summaries:
        csv_rows = []
        for s in summaries:
            avg_crown = s.tree_crown_summary.get("avg_crown_area_m2")
            canopy_cov = s.tree_crown_summary.get("canopy_cover_percent")
            csv_rows.append({
                "image_name": s.image_name,
                "coverage_area_hm2": s.coverage_area_hm2,
                "tree_count": s.tree_count,
                "tree_density_per_hm2": s.tree_density_per_hm2,
                "avg_crown_area_m2": avg_crown,
                "canopy_cover_pct": canopy_cov,
                "invasion_patch_count": s.invasion_patch_count,
                "invasion_total_area_hm2": s.invasion_total_area_hm2,
                "invasion_ratio_pct": s.invasion_ratio_percent,
                "elapsed_seconds": s.elapsed_seconds,
            })
        csv_path = out_dir / "batch_summary.csv"
        pd.DataFrame(csv_rows).to_csv(csv_path, index=False, encoding="utf-8-sig")
        log.info("批量统计汇总表导出成功: '{}'", csv_path)

    # 导出综合数据解译报告 (Markdown)
    if generate_report and summaries:
        report_path = out_dir / "红树林综合生长监测与入侵识别数据处理报告.md"
        EcologicalReportRenderer.render_markdown_report(
            summaries=summaries,
            report_file=report_path,
            total_elapsed_seconds=elapsed_all,
            title="红树林综合生长监测与入侵识别数据处理报告",
        )
        log.info("数据解译报告导出成功: '{}'", report_path)


    return summaries
