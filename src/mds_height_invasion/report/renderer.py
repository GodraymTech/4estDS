"""生态监测报告渲染引擎 (report.renderer).

生成符合行业规范的 Markdown 与自包含 HTML 综合生态解译报告，
整合红树林单木数量、株高分布、冠幅覆盖度与互花米草入侵斑块量化结果。
"""

from __future__ import annotations

import datetime
import html
from pathlib import Path
from typing import Any, List

from ..contracts import RunSummary


def _aggregate_metrics(summaries: List[RunSummary]) -> dict[str, Any]:
    total_area_hm2 = sum((s.valid_area_hm2 or s.coverage_area_hm2 or 0.0) for s in summaries)
    total_trees = sum(s.tree_count for s in summaries)
    total_invasion_patches = sum(s.invasion_patch_count for s in summaries)
    total_invasion_area_hm2 = sum(s.invasion_total_area_hm2 for s in summaries)

    overall_invasion_pct = (total_invasion_area_hm2 / total_area_hm2) * 100.0 if total_area_hm2 > 0 else 0.0
    if overall_invasion_pct == 0.0:
        eco_status = "优秀 (未检出互花米草入侵斑块)"
    elif overall_invasion_pct < 2.0:
        eco_status = "良好 (存在零星入侵萌芽，建议定期复查)"
    elif overall_invasion_pct < 10.0:
        eco_status = "中度警戒 (互花米草呈小范围斑块扩散，需重点监测)"
    else:
        eco_status = "重度告警 (互花米草大面积侵占，需专项治理)"

    weighted_h_sum = 0.0
    weighted_h_count = 0
    max_height_m = None
    p95_candidates: list[float] = []
    hist_totals: dict[str, int] = {}

    for summary in summaries:
        hs = summary.tree_height_summary or {}
        cnt = int(hs.get("count_with_height") or 0)
        mean_h = hs.get("mean_height_m")
        if cnt > 0 and mean_h is not None:
            weighted_h_sum += float(mean_h) * cnt
            weighted_h_count += cnt
        if hs.get("max_height_m") is not None:
            val = float(hs["max_height_m"])
            max_height_m = val if max_height_m is None else max(max_height_m, val)
        if hs.get("p95_height_m") is not None:
            p95_candidates.append(float(hs["p95_height_m"]))
        for item in hs.get("histogram") or []:
            label = str(item.get("label", ""))
            hist_totals[label] = hist_totals.get(label, 0) + int(item.get("count") or 0)

    mean_height_m = round(weighted_h_sum / weighted_h_count, 2) if weighted_h_count > 0 else None
    height_coverage_pct = round(100.0 * weighted_h_count / total_trees, 1) if total_trees > 0 and weighted_h_count > 0 else None

    return {
        "total_area_hm2": total_area_hm2,
        "total_trees": total_trees,
        "total_invasion_patches": total_invasion_patches,
        "total_invasion_area_hm2": total_invasion_area_hm2,
        "overall_invasion_pct": overall_invasion_pct,
        "eco_status": eco_status,
        "mean_height_m": mean_height_m,
        "max_height_m": round(max_height_m, 2) if max_height_m is not None else None,
        "p95_height_m": round(max(p95_candidates), 2) if p95_candidates else None,
        "height_count": weighted_h_count,
        "height_coverage_pct": height_coverage_pct,
        "histogram": [{"label": k, "count": v} for k, v in hist_totals.items()],
    }


class EcologicalReportRenderer:
    """综合生态监测与批量解译报告渲染器."""

    @staticmethod
    def render_markdown_report(
        summaries: List[RunSummary],
        report_file: str | Path,
        total_elapsed_seconds: float,
        title: str = "红树林监测与互花米草识别实践应用报告",
    ) -> Path:
        """编制并输出 Markdown 格式综合监测报告."""
        out_path = Path(report_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        agg = _aggregate_metrics(summaries)
        processing_status = f"已汇入 {len(summaries)} 景有效成果" if summaries else "无有效解译数据"

        table_rows = []
        for s in summaries:
            display_area = s.valid_area_hm2 or s.coverage_area_hm2
            area_str = f"{display_area:.2f}" if display_area else "-"
            density_str = f"{s.tree_density_per_hm2:.1f}" if s.tree_density_per_hm2 else "-"
            mean_h = (s.tree_height_summary or {}).get("mean_height_m")
            height_str = f"{mean_h:.2f}" if mean_h is not None else "-"
            crown_mean = s.tree_crown_summary.get("avg_crown_area_m2")
            crown_str = f"{crown_mean:.2f}" if crown_mean is not None else "-"
            cover_pct = s.tree_crown_summary.get("canopy_cover_percent")
            cover_str = f"{cover_pct:.2f}%" if cover_pct is not None else "-"
            inv_patches = s.invasion_patch_count
            inv_area = f"{s.invasion_total_area_hm2:.3f}" if s.invasion_total_area_hm2 > 0 else "0.000"
            inv_pct = f"{s.invasion_ratio_percent:.2f}%" if s.invasion_ratio_percent > 0 else "0.00%"

            table_rows.append(
                f"| {s.image_name} | {area_str} | {s.tree_count:,} | {density_str} | {height_str} | "
                f"{crown_str} | {cover_str} | {inv_patches} | {inv_area} | {inv_pct} | {s.elapsed_seconds:.1f}s |"
            )
        table_content = "\n".join(table_rows)

        height_lines = ""
        if agg["mean_height_m"] is not None:
            height_lines = (
                f"\n* **有效测高单木数**：`{agg['height_count']:,}` 株 (覆盖率 `{agg['height_coverage_pct']}%`)"
                f"\n* **红树林平均株高**：`{agg['mean_height_m']:.2f}` m (最大 `{agg['max_height_m']:.2f}` m)"
            )

        report_md = f"""# {title}

**系统全称**：红树林监测与互花米草识别系统 (mds-HI)  
**生成时间**：{now_str}  
**运行状态**：{processing_status}  
**生态安全评级**：{agg['eco_status']}  

---

## 一、 解译应用总体概况

本报告由红树林监测与互花米草识别系统 (mds-HI) 自动汇总生成，面向红树营造林单木生长监测（株数、密度、冠幅、株高）与互花米草外来入侵斑块识别提供可追溯、可交付的量化结果。

* **有效处理影像总数**：`{len(summaries)}` 景
* **累计解译监测总面积**：`{agg['total_area_hm2']:.3f}` 公顷 (hm²)
* **累计解译红树单木总数**：`{agg['total_trees']:,}` 株{height_lines}
* **解译互花米草入侵斑块数**：`{agg['total_invasion_patches']}` 个
* **互花米草累计入侵面积**：`{agg['total_invasion_area_hm2']:.3f}` 公顷 (hm²)
* **样区平均入侵占比**：`{agg['overall_invasion_pct']:.2f}%`
* **流水线处理总耗时**：`{total_elapsed_seconds:.2f}` 秒 (平均单景耗时 `{round(total_elapsed_seconds / max(1, len(summaries)), 2)}` 秒)

---

## 二、 分景解译与生长监测明细表

| 影像名称 | 有效分析面积 (hm²) | 红树株数 (株) | 种植密度 (株/hm²) | 平均株高 (m) | 平均冠幅 (m²) | 林冠覆盖率 | 米草斑块 (个) | 米草面积 (hm²) | 入侵比例 | 处理耗时 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
{table_content}

---

## 三、 核心技术方法与成果说明

1. **红树林单木识别与冠幅量化**：
   - 基于高分辨率无人机正射影像进行滑动窗口切片推理，并通过跨切片非极大值抑制 (NMS) 消除边界重复框；
   - 自动计算单木中心坐标、冠幅长宽、投影冠幅面积与林冠覆盖率。
2. **红树营造林株高识别（多源高程融合）**：
   - 支持现成 CHM、DSM+DEM 差分、单独 DSM 自适应地面拟合及 LAS/LAZ 激光雷达点云 4 类高程源；
   - 结合单木轮廓仿射配准与垂直断层滤波，提取单木株高与冠体三维体积。
3. **互花米草连片斑块多尺度分割**：
   - 采用多尺度上下文窗口识别潮间带互花米草连片斑块，通过地理面积测算精准统计斑块面积与入侵占比。
4. **标准 GIS 成果输出**：
   - 同步产出 ESRI Shapefile、GeoJSON、GeoPackage 与属性表 CSV，可直接导入 ArcGIS / QGIS 进行制图与核查。
"""
        out_path.write_text(report_md, encoding="utf-8")
        return out_path

    @staticmethod
    def render_html_report(
        summaries: List[RunSummary],
        report_file: str | Path,
        total_elapsed_seconds: float,
        title: str = "红树林监测与互花米草识别生态评估报告",
    ) -> Path:
        """生成零外链依赖的自包含可打印 HTML 报告."""
        out_path = Path(report_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        agg = _aggregate_metrics(summaries)

        rows_html = []
        for s in summaries:
            display_area = s.valid_area_hm2 or s.coverage_area_hm2
            hs = s.tree_height_summary or {}
            mean_h = hs.get("mean_height_m")
            max_h = hs.get("max_height_m")
            crown_mean = s.tree_crown_summary.get("avg_crown_area_m2")
            cover_pct = s.tree_crown_summary.get("canopy_cover_percent")
            rows_html.append(
                "<tr>"
                f"<td>{html.escape(s.image_name)}</td>"
                f"<td class='num'>{f'{display_area:.3f}' if display_area else '-'}</td>"
                f"<td class='num'>{s.tree_count:,}</td>"
                f"<td class='num'>{f'{s.tree_density_per_hm2:.1f}' if s.tree_density_per_hm2 else '-'}</td>"
                f"<td class='num'>{f'{mean_h:.2f}' if mean_h is not None else '-'}</td>"
                f"<td class='num'>{f'{max_h:.2f}' if max_h is not None else '-'}</td>"
                f"<td class='num'>{f'{crown_mean:.2f}' if crown_mean is not None else '-'}</td>"
                f"<td class='num'>{f'{cover_pct:.2f}%' if cover_pct is not None else '-'}</td>"
                f"<td class='num'>{s.invasion_patch_count}</td>"
                f"<td class='num'>{s.invasion_total_area_hm2:.3f}</td>"
                f"<td class='num'>{s.invasion_ratio_percent:.2f}%</td>"
                f"<td class='num'>{s.elapsed_seconds:.1f}s</td>"
                "</tr>"
            )

        hist_section = ""
        hist_items = agg.get("histogram") or []
        max_bin = max((item["count"] for item in hist_items), default=0)
        if max_bin > 0:
            bars = []
            for item in hist_items:
                pct = round(100.0 * item["count"] / max_bin, 1)
                bars.append(
                    "<div class='bar-row'>"
                    f"<span class='bar-label'>{html.escape(item['label'])}</span>"
                    "<div class='bar-track'>"
                    f"<div class='bar-fill' style='width:{pct}%'></div>"
                    "</div>"
                    f"<span class='bar-val'>{item['count']} 株</span>"
                    "</div>"
                )
            hist_section = (
                "<section class='card'>"
                "<h2>红树林株高分布</h2>"
                f"<div class='bars'>{''.join(bars)}</div>"
                "</section>"
            )

        height_kpi = (
            f"{agg['mean_height_m']:.2f} m"
            if agg["mean_height_m"] is not None
            else "未接入高程"
        )
        height_sub = (
            f"最大 {agg['max_height_m']:.2f} m · 测高覆盖 {agg['height_coverage_pct']}%"
            if agg["mean_height_m"] is not None
            else "仅进行单木冠幅与密度识别"
        )

        doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)} - mds-HI</title>
<style>
  :root {{
    --bg: #f5f7f4;
    --surface: #ffffff;
    --border: #dfe7df;
    --primary: #1e5c42;
    --primary-soft: #eaf3ee;
    --accent: #d95836;
    --text: #1c2a23;
    --muted: #5a6b62;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 32px 24px; background: var(--bg); color: var(--text);
    font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", system-ui, sans-serif;
    line-height: 1.6;
  }}
  .page {{ max-width: 1080px; margin: 0 auto; }}
  .hero {{
    background: linear-gradient(135deg, #1e5c42, #2b7556);
    color: #fff; border-radius: 14px; padding: 24px 28px; margin-bottom: 20px;
  }}
  .hero .badge {{
    display: inline-block; font-size: 12px; padding: 2px 10px; border-radius: 999px;
    background: rgba(255,255,255,0.18); margin-bottom: 8px;
  }}
  .hero h1 {{ margin: 0 0 8px; font-size: 22px; font-weight: 700; }}
  .hero .meta {{ font-size: 13px; opacity: 0.92; display: flex; flex-wrap: wrap; gap: 18px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px; margin-bottom: 20px;
  }}
  .kpi {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px;
  }}
  .kpi .label {{ font-size: 13px; color: var(--muted); }}
  .kpi .value {{
    font-size: 24px; font-weight: 700; color: var(--primary); margin: 4px 0;
    font-variant-numeric: tabular-nums;
  }}
  .kpi.warn .value {{ color: var(--accent); }}
  .kpi .sub {{ font-size: 12px; color: var(--muted); }}
  .card {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 20px 22px; margin-bottom: 18px;
  }}
  .card h2 {{
    margin: 0 0 14px; font-size: 16px; color: var(--primary);
    border-left: 4px solid var(--primary); padding-left: 10px;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ background: var(--primary-soft); color: var(--primary); font-weight: 600; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .bars {{ display: flex; flex-direction: column; gap: 8px; }}
  .bar-row {{ display: grid; grid-template-columns: 76px 1fr 76px; align-items: center; gap: 12px; font-size: 13px; }}
  .bar-track {{ height: 12px; background: #eef2ee; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; background: var(--primary); border-radius: 999px; }}
  .bar-val {{ text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }}
  .footer {{ text-align: center; font-size: 12px; color: var(--muted); margin-top: 24px; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .card, .kpi {{ break-inside: avoid; }} }}
</style>
</head>
<body>
<div class="page">
  <header class="hero">
    <div class="badge">mds-HI · 红树林监测与互花米草识别系统</div>
    <h1>{html.escape(title)}</h1>
    <div class="meta">
      <span>生成时间：{now_str}</span>
      <span>有效景数：{len(summaries)} 景</span>
      <span>生态评级：{html.escape(agg['eco_status'])}</span>
      <span>总耗时：{total_elapsed_seconds:.1f} 秒</span>
    </div>
  </header>

  <section class="kpi-grid">
    <div class="kpi">
      <div class="label">有效监测面积</div>
      <div class="value">{agg['total_area_hm2']:.3f} hm²</div>
      <div class="sub">剔除边界及无效区后有效面积</div>
    </div>
    <div class="kpi">
      <div class="label">红树林单木识别</div>
      <div class="value">{agg['total_trees']:,} 株</div>
      <div class="sub">平均株数密度与冠幅见明细表</div>
    </div>
    <div class="kpi">
      <div class="label">红树林平均株高</div>
      <div class="value">{height_kpi}</div>
      <div class="sub">{html.escape(height_sub)}</div>
    </div>
    <div class="kpi warn">
      <div class="label">互花米草入侵面积</div>
      <div class="value">{agg['total_invasion_area_hm2']:.3f} hm²</div>
      <div class="sub">共 {agg['total_invasion_patches']} 个斑块 · 占比 {agg['overall_invasion_pct']:.2f}%</div>
    </div>
  </section>

  {hist_section}

  <section class="card">
    <h2>分景解译明细</h2>
    <div style="overflow-x:auto">
      <table>
        <thead>
          <tr>
            <th>影像名称</th>
            <th class="num">有效面积 (hm²)</th>
            <th class="num">红树株数</th>
            <th class="num">密度 (株/hm²)</th>
            <th class="num">平均株高 (m)</th>
            <th class="num">最大株高 (m)</th>
            <th class="num">平均冠幅 (m²)</th>
            <th class="num">覆盖率</th>
            <th class="num">米草斑块</th>
            <th class="num">米草面积 (hm²)</th>
            <th class="num">入侵比例</th>
            <th class="num">耗时</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
    </div>
  </section>

  <section class="card">
    <h2>技术路线与成果格式说明</h2>
    <p>本报告基于无人机遥感影像自动完成红树单木感知、株高多源融合量化（CHM / DSM+DEM / 单独 DSM / LAS 点云）及互花米草多尺度斑块分割。同目录导出的 Shapefile、GeoJSON、GeoPackage 与 CSV 属性表可直接加载至 QGIS、ArcGIS 等通用地理信息软件中开展叠加核查与专题制图。</p>
  </section>

  <footer class="footer">红树林监测与互花米草识别系统 (mds-HI) 自动生成 · 支持浏览器直接打印或另存为 PDF</footer>
</div>
</body>
</html>
"""
        out_path.write_text(doc, encoding="utf-8")
        return out_path
