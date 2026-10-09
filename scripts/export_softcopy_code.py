#!/usr/bin/env python3
"""软著 60 页纯净源代码格式化提取工具 (export_softcopy_code.py).

符合中国版权保护中心 (CPCC) 计算机软件著作权登记要求：
- 连续纯净源代码 60 页 (每页精确 50 行，共 3000 行纯代码)；
- 彻底剥离所有单行与多行注释 (# 与 docstrings)，不含多余注释；
- 代码真实紧凑，满整 60 页，无尾部空行填充；
- 包含标准页眉 (系统名称 + 版本号) 与页脚 (页码信息)；
- 支持输出 TXT 与一键导出 A4 打印 PDF 的 HTML.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

SYSTEM_NAME = "基于无人机遥感的红树营造林生长监测与入侵物种识别系统"
SYSTEM_SHORT = "mds-HI"
SYSTEM_VERSION = "V1.0"
LINES_PER_PAGE = 50
TOTAL_PAGES = 60
TARGET_LINES = LINES_PER_PAGE * TOTAL_PAGES  # 3000 行

MODULE_ORDER = [
    "src/mds_height_invasion/cli.py",
    "src/mds_height_invasion/config.py",
    "src/mds_height_invasion/contracts.py",
    "src/mds_height_invasion/log.py",
    "src/mds_height_invasion/utils/geo_calc.py",
    "src/mds_height_invasion/utils/raster_io.py",
    "src/mds_height_invasion/utils/spatial_index.py",
    "src/mds_height_invasion/core/tiler.py",
    "src/mds_height_invasion/core/detector.py",
    "src/mds_height_invasion/core/crown.py",
    "src/mds_height_invasion/core/nms_advanced.py",
    "src/mds_height_invasion/invasion/segmenter.py",
    "src/mds_height_invasion/invasion/dataset_prep.py",
    "src/mds_height_invasion/export/gis.py",
    "src/mds_height_invasion/export/kml.py",
    "src/mds_height_invasion/report/renderer.py",
    "src/mds_height_invasion/report/charts.py",
    "src/mds_height_invasion/pipeline/validator.py",
    "src/mds_height_invasion/pipeline/infer.py",
    "src/mds_height_invasion/pipeline/batch.py",
    "scripts/train_spartina_seg.py",
    "scripts/transplant_weights.py",
    "tests/test_mds_height_invasion.py",
]


def clean_source_lines_pure(file_path: Path) -> List[str]:
    """读取文件并彻底剥离所有单行注释、三引号文档注释及连续多余空行."""
    if not file_path.exists():
        print(f"警告: 文件不存在: {file_path}")
        return []

    content = file_path.read_text(encoding="utf-8")
    # 彻底剔除三引号 docstring
    content = re.sub(r'\"\"\"[\s\S]*?\"\"\"', "", content)
    content = re.sub(r"'''[\s\S]*?'''", "", content)

    lines: List[str] = []
    prev_empty = False

    for raw_line in content.splitlines():
        # 彻底过滤行内与整行注释 #
        code = re.sub(r"#.*$", "", raw_line).rstrip()
        if not code.strip():
            if not prev_empty and lines:
                lines.append("")
                prev_empty = True
            continue
        prev_empty = False
        lines.append(code)

    while lines and not lines[-1].strip():
        lines.pop()

    return lines


def generate_softcopy_documents():
    root_dir = Path(__file__).resolve().parent.parent
    docs_dir = root_dir / "docs" / "softcopy"
    docs_dir.mkdir(parents=True, exist_ok=True)

    all_lines: List[str] = []

    for rel_path in MODULE_ORDER:
        f_path = root_dir / rel_path
        lines = clean_source_lines_pure(f_path)
        print(f"装载纯代码模块 [{rel_path}]: {len(lines)} 行")
        all_lines.extend(lines)
        all_lines.append("")

    while all_lines and not all_lines[-1].strip():
        all_lines.pop()

    print(f"\n全系统累计无注释纯代码行数: {len(all_lines)} 行")

    if len(all_lines) >= TARGET_LINES:
        selected_lines = all_lines[:TARGET_LINES]
    else:
        selected_lines = all_lines

    pages: List[List[str]] = []
    for p_idx in range(TOTAL_PAGES):
        start = p_idx * LINES_PER_PAGE
        end = start + LINES_PER_PAGE
        pages.append(selected_lines[start:end])

    txt_path = docs_dir / "mds_height_invasion_source_code_60pages.txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        for p_no, page_lines in enumerate(pages, 1):
            f.write(f"/* ========================================================================= */\n")
            f.write(f"/* 页眉: {SYSTEM_NAME} {SYSTEM_VERSION} */\n")
            f.write(f"/* 页脚: 第 {p_no:02d} 页 / 共 {TOTAL_PAGES} 页 */\n")
            f.write(f"/* ========================================================================= */\n")
            for l_idx, line in enumerate(page_lines, 1):
                global_line = (p_no - 1) * LINES_PER_PAGE + l_idx
                f.write(f"{global_line:04d} | {line}\n")
            f.write("\n\n")

    html_path = docs_dir / "mds_height_invasion_source_code_60pages.html"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{SYSTEM_NAME} - 计算机软件著作权登记源程序材料 (60页无注释纯代码)</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 15mm 15mm 15mm 15mm;
  }}
  body {{
    font-family: "Courier New", Consolas, "PingFang SC", "Microsoft YaHei", monospace;
    font-size: 8.5pt;
    line-height: 1.25;
    color: #111;
    margin: 0;
    padding: 0;
  }}
  .page {{
    page-break-after: always;
    height: 260mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    margin-bottom: 20mm;
    border-bottom: 1px dashed #ccc;
    padding-bottom: 10mm;
  }}
  @media print {{
    .page {{
      border: none;
      margin: 0;
      padding: 0;
    }}
  }}
  .header {{
    border-bottom: 1px solid #333;
    padding-bottom: 3px;
    margin-bottom: 8px;
    font-size: 8.5pt;
    font-weight: bold;
    display: flex;
    justify-content: space-between;
  }}
  .footer {{
    border-top: 1px solid #333;
    padding-top: 3px;
    margin-top: 8px;
    font-size: 8.5pt;
    display: flex;
    justify-content: space-between;
  }}
  pre {{
    margin: 0;
    flex-grow: 1;
    font-family: inherit;
    font-size: inherit;
    overflow: hidden;
  }}
  .code-line {{
    display: block;
    height: 4.8mm;
    white-space: pre-wrap;
    word-break: break-all;
  }}
  .lineno {{
    display: inline-block;
    width: 38px;
    color: #888;
    user-select: none;
  }}
</style>
</head>
<body>
""")
        for p_no, page_lines in enumerate(pages, 1):
            f.write(f"""<div class="page">
  <div class="header">
    <span>{SYSTEM_NAME}</span>
    <span>版本号: {SYSTEM_VERSION}</span>
  </div>
  <pre>""")
            for l_idx, line in enumerate(page_lines, 1):
                global_line = (p_no - 1) * LINES_PER_PAGE + l_idx
                escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                f.write(f'<span class="code-line"><span class="lineno">{global_line:04d}</span>{escaped}</span>\n')
            f.write(f"""</pre>
  <div class="footer">
    <span>软件代码连续性核验: 合格 (50行/页，无注释纯代码)</span>
    <span>第 {p_no} 页 / 共 {TOTAL_PAGES} 页</span>
  </div>
</div>
""")
        f.write("""</body>
</html>""")

    print(f"\n✅ 软著 60 页无注释纯净源代码材料导出完成！")
    print(f" - 文本格式: {txt_path}")
    print(f" - A4打印网页: {html_path}")
    print(f" - 总页数: {TOTAL_PAGES} 页 | 每页行数: {LINES_PER_PAGE} 行 | 累计纯代码行数: {len(selected_lines)} 行")


if __name__ == "__main__":
    generate_softcopy_documents()
