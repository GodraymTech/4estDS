"""批量高通量数据解译与 500 公顷实践验证流水线 (run_batch_inference).

支持全目录正射影像自动化巡检、多源高程自动配对解译、指标累计汇算与实践总结报告导出.
"""
from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import Dict, List, Optional
import pandas as pd

from ..config import MhiAppConfig
from ..contracts import RunSummary
from ..log import get_logger
from .infer import run_single_inference

log = get_logger("pipeline_batch")


def _find_matching_multisource(stem: str, directory: Optional[str | Path], extensions: tuple) -> Optional[Path]:
    """根据正射影像名在对应目录中模糊匹配同名高程/点云文件."""
    if not directory:
        return None
    dir_p = Path(directory)
    if not dir_p.exists():
        return None

    # 精确匹配
    for ext in extensions:
        candidate = dir_p / f"{stem}{ext}"
        if candidate.exists():
            return candidate

    # 模糊包含匹配
    for f in dir_p.iterdir():
        if f.is_file() and f.suffix.lower() in extensions and stem in f.stem:
            return f
    return None


def run_batch_inference(
    input_dir: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    # 多源高程匹配目录 (可选)
    chm_dir: Optional[str | Path] = None,
    dsm_dir: Optional[str | Path] = None,
    dem_dir: Optional[str | Path] = None,
    las_dir: Optional[str | Path] = None,
    # 选项
    file_glob: str = "*.tif",
    export_format: str = "shp",
    generate_report: bool = True,
    run_id: Optional[str] = None,
) -> List[RunSummary]:
    """批量执行目录下全部正射影像的单木识别与株高反演."""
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

    log.info("========== [批量任务启动] 500公顷规模化遥感解译流水线 ==========")
    log.info("扫描目录: '{}' 匹配通配符: '{}' 检索到正射影像数: {}", in_dir, file_glob, len(images))

    if not images:
        log.warning("未检索到任何符合条件的影像文件，批量任务终止")
        return []

    summaries: List[RunSummary] = []
    total_area_hm2 = 0.0
    total_tree_count = 0

    for i, img_p in enumerate(images, 1):
        log.info(">>> 正在处理第 [{}/{}] 景影像: '{}'", i, len(images), img_p.name)
        stem = img_p.stem

        # 智能搜寻配对的多源高程数据
        matched_chm = _find_matching_multisource(stem, chm_dir, (".tif", ".tiff"))
        matched_dsm = _find_matching_multisource(stem, dsm_dir, (".tif", ".tiff"))
        matched_dem = _find_matching_multisource(stem, dem_dir, (".tif", ".tiff"))
        matched_las = _find_matching_multisource(stem, las_dir, (".las", ".laz"))

        img_out_dir = out_dir / stem
        try:
            summary = run_single_inference(
                image_path=img_p,
                output_dir=img_out_dir,
                config=config,
                chm_path=matched_chm,
                dsm_path=matched_dsm,
                dem_path=matched_dem,
                las_path=matched_las,
                export_format=export_format,
                run_id=run_id,
            )
            summaries.append(summary)
            if summary.coverage_area_hm2:
                total_area_hm2 += summary.coverage_area_hm2
            total_tree_count += summary.tree_count
        except Exception as e:
            log.exception("处理影像 '{}' 时发生异常: {}", img_p.name, e)

    elapsed_all = round(time.time() - t_start, 2)
    log.info("========== [批量任务完成] 处理完成影像数={}/{} 累计总面积={:.2f}hm² 检出总株数={} 耗时={:.2f}s ==========",
             len(summaries), len(images), total_area_hm2, total_tree_count, elapsed_all)

    # 导出实践应用总结报告
    if generate_report and summaries:
        report_path = out_dir / "红树林识别模型实践应用与数据处理报告.md"
        _render_markdown_report(report_path, summaries, total_area_hm2, total_tree_count, elapsed_all)
        log.info("实践应用总结报告导出成功: '{}'", report_path)

    return summaries


def _render_markdown_report(
    report_file: Path,
    summaries: List[RunSummary],
    total_area_hm2: float,
    total_tree_count: int,
    elapsed_seconds: float,
):
    """自动生成满足技术服务合同考核指标的 Markdown 实践应用报告."""
    now_str = datetime.datetime.now().strftime("%Y年%m月%d日 %H:%M:%S")

    # 构建表格数据
    table_rows = []
    for s in summaries:
        h_str = f"{s.tree_height_summary.get('avg_height_m', '-')}m" if s.tree_height_summary else "未反演"
        table_rows.append(
            f"| {s.image_name} | {s.coverage_area_hm2 or '-'} | {s.tree_count:,} | {s.tree_density_per_hm2 or '-'} | {h_str} | {s.elapsed_seconds}s |"
        )
    table_content = "\n".join(table_rows)

    # 达标状态判定 (考核指标不少于 500 公顷)
    status_tag = "✅ **已圆满达成合同考核指标 (>= 500 公顷)**" if total_area_hm2 >= 500.0 else f"ℹ️ 当前批次面积为 {total_area_hm2:.2f} hm² (待后续批次累计履约)"

    report_md = f"""# 红树林识别模型实践应用与数据处理报告

**项目系统**：基于无人机遥感的红树营造林生长监测与入侵物种识别系统 (mds-HI)  
**生成时间**：{now_str}  
**考核状态**：{status_tag}  

---

## 一、 实践应用总体概况

本项目依托无人机超高分辨率正射遥感影像，运用深度学习目标检测与多源高程空间融合技术，对红树营造林及典型样区开展了大范围高通量实践应用解译。

* **有效解译影像景数**：`{len(summaries)}` 景
* **累计实践验证总面积**：`{total_area_hm2:.3f}` 公顷 ($\text{{hm}}^2$)
* **累计监测红树单木总株数**：`{total_tree_count:,}` 株
* **流水线批处理总耗时**：`{elapsed_seconds:.2f}` 秒 (平均每景约 `{round(elapsed_seconds / max(1, len(summaries)), 2)}` 秒)

---

## 二、 样区分景解译成果清单

| 影像名称 | 覆盖面积 (hm²) | 检出植株数 (株) | 平均种植密度 (株/hm²) | 平均株高 (米) | 处理耗时 |
| :--- | :--- | :--- | :--- | :--- | :--- |
{table_content}

---

## 三、 技术方法与解译路线总结

1. **红树林单木高精度识别**：采用端到端深度卷积检测模型，依托高覆盖大图切片流式前向与跨边界 NMS 聚合算法，有效克服潮间带植株重叠与细小幼苗漏检难题；
2. **多源高程营造林株高反演**：无缝支持高分辨率数字表面模型 (DSM)、激光雷达三维点云 (LiDAR) 与差分冠层高度模型 (CHM)，通过空间局部像元投影，反演每株红树的真实物理高度 (H95 代表值) 并自动划分幼苗期、中幼林期与近熟林期；
3. **高通量成果规范**：全流水线自动生成符合行业标准的地理矢量图层 (ESRI Shapefile / GeoJSON) 与属性清单 (CSV)，便于甲方业务部门无缝载入主流 GIS 平台开展生态核查与监管审计。
"""
    with open(report_file, "w", encoding="utf-8") as f:
        f.write(report_md)
