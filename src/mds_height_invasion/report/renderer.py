"""生态监测报告渲染引擎 (report.renderer).

生成符合行业标准与合同考核规范的 Markdown / HTML 综合生态解译报告，
整合红树林单木生长结构、株高分级、互花米草入侵危害评估与地理空间图层索引.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import List, Optional
from ..contracts import RunSummary


class EcologicalReportRenderer:
    """综合生态实践与批处理数据报告渲染器."""

    @staticmethod
    def render_markdown_report(
        summaries: List[RunSummary],
        report_file: str | Path,
        total_elapsed_seconds: float,
        title: str = "红树林营造林生长监测与入侵物种识别实践应用报告",
    ) -> Path:
        """编制并输出详实的综合实践应用与验收报告."""
        out_path = Path(report_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        total_area_hm2 = sum((s.coverage_area_hm2 or 0.0) for s in summaries)
        total_trees = sum(s.tree_count for s in summaries)
        total_invasion_patches = sum(s.invasion_patch_count for s in summaries)
        total_invasion_area_hm2 = sum(s.invasion_total_area_hm2 for s in summaries)

        # 履约达标判定 (考核指标 >= 500 公顷)
        target_500_met = total_area_hm2 >= 500.0
        status_tag = (
            "✅ **已圆满达成合同考核指标 (>= 500 公顷实践应用)**"
            if target_500_met
            else f"ℹ️ 当前批次面积为 {total_area_hm2:.2f} hm² (待后续批次累计履约)"
        )

        # 生态健康度等级评估
        if total_area_hm2 > 0:
            overall_invasion_pct = (total_invasion_area_hm2 / total_area_hm2) * 100.0
        else:
            overall_invasion_pct = 0.0

        if overall_invasion_pct == 0.0:
            eco_status = "🟢 优秀 (无入侵风险，营造林生长健康)"
        elif overall_invasion_pct < 2.0:
            eco_status = "🟡 良好 (存在零星入侵萌芽，建议定期复查)"
        elif overall_invasion_pct < 10.0:
            eco_status = "🟠 中度警戒 (入侵种呈小范围斑块扩散，需机械或人工刈割)"
        else:
            eco_status = "🔴 重度告警 (互花米草大规模连片侵占，严重威胁红树幼林生境，需专项治理)"

        # 分景明细表
        table_rows = []
        for s in summaries:
            area_str = f"{s.coverage_area_hm2:.2f}" if s.coverage_area_hm2 else "-"
            density_str = f"{s.tree_density_per_hm2:.1f}" if s.tree_density_per_hm2 else "-"
            h_mean = s.tree_height_summary.get("mean_m")
            h_str = f"{h_mean:.2f}" if h_mean is not None else "-"
            inv_patches = s.invasion_patch_count
            inv_area = f"{s.invasion_total_area_hm2:.3f}" if s.invasion_total_area_hm2 > 0 else "0.000"
            inv_pct = f"{s.invasion_ratio_percent:.2f}%" if s.invasion_ratio_percent > 0 else "0.00%"

            table_rows.append(
                f"| {s.image_name} | {area_str} | {s.tree_count:,} | {density_str} | {h_str} | {inv_patches} | {inv_area} | {inv_pct} | {s.elapsed_seconds:.1f}s |"
            )
        table_content = "\n".join(table_rows)

        report_md = f"""# {title}

**系统全称**：基于无人机遥感的红树营造林生长监测与入侵物种识别系统 (mds-HI)  
**生成时间**：{now_str}  
**合同履约状态**：{status_tag}  
**生态安全评级**：{eco_status}  

---

## 一、 实践应用总体概况

本项目依托无人机超高分辨率正射遥感影像 (DOM)，深度融合高精度卷积检测架构、大尺度斑块语义分割引擎与多源高程空间差分反演算法，面向沿海红树营造林典型样区开展了规模化、全自动实践应用解译与生长态势监测。

* **实践处理影像总数**：`{len(summaries)}` 景
* **累计实践验证总面积**：`{total_area_hm2:.3f}` 公顷 ($\text{{hm}}^2$)
* **累计解译红树单木总数**：`{total_trees:,}` 株
* **解译互花米草入侵斑块数**：`{total_invasion_patches}` 个
* **互花米草累计入侵面积**：`{total_invasion_area_hm2:.3f}` 公顷 ($\text{{hm}}^2$)
* **样区平均入侵受害率**：`{overall_invasion_pct:.2f}%`
* **流水线批处理总耗时**：`{total_elapsed_seconds:.2f}` 秒 (平均单景耗时 `{round(total_elapsed_seconds / max(1, len(summaries)), 2)}` 秒)

---

## 二、 样区分景解译与生长监测明细表

| 影像名称 | 覆盖面积 (hm²) | 红树株数 (株) | 种植密度 (株/hm²) | 平均株高 (m) | 米草斑块 (个) | 米草面积 (hm²) | 入侵比例 | 处理耗时 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
{table_content}

---

## 三、 核心技术方法与数据处理链路

1. **红树林单木微小目标高精度感知**：
   - 针对超大尺度正射影像，采用无缝滑动切片流式前向机制；
   - 融合跨边界自适应软非极大值抑制 (Adaptive Boundary NMS)，有效杜绝切片接边处的单木漏检与重复重叠。

2. **营造林生长发育与物理株高结构反演**：
   - 支持高精度数字表面模型 (DSM)、机载激光雷达点云 (LiDAR) 与差分冠层高度模型 (CHM)；
   - 对每株检出单木进行冠层三维高程局部统计采样，输出 95% 冠层分位高度 (H95 代表值) 与标准差；
   - 自动映射营造林生长阶段：幼苗发育期 (<1.0m)、中幼林生长期 (1.0~2.5m)、近熟/成熟林群落 (>2.5m)。

3. **外来物种互花米草连片斑块分割与面积量化**：
   - 针对潮间带草甸连片蔓延但样本稀缺的特点，采用大尺度切片结合深度学习分割算法；
   - 全局拼合二值掩膜并进行形态学拓扑修复，精准矢量化输出斑块边界多边形与景观形状指数；
   - 准确量化入侵扩散面积与生态占用比例，为海洋与林业部门精准治理提供决策依据。

4. **行业标准 GIS 成果交付交付体系**：
   - 全链路自动输出标准 ESRI Shapefile 与 GeoJSON 矢量成果，属性字段完备，空间参考系规范，支持无缝嵌入 ArcMap、QGIS 及自然资源专网平台。
"""
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(report_md)

        return out_path
