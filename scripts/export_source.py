"""导出软著源程序鉴别材料：前 32 页 + 后 32 页，共 64 页，每页 50 行，去掉注释、文档字符串和空行。

用法（reportlab 不是项目依赖，临时带上即可）：
    uv run --with reportlab python scripts/export_source.py
"""
import ast
import io
import sys
import tokenize
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "mds_height_invasion"
OUT = ROOT / "docs" / "softcopy"

TITLE = "基于无人机遥感的红树营造林生长监测与互花米草识别系统 V1.0"
OWNER = "广东省海洋发展规划研究中心"
LINES_PER_PAGE = 50
HALF = 32

HEAD = [
    "__init__.py", "config.py", "contracts.py", "scales.py", "progress.py", "log.py",
    "utils/geo_calc.py", "utils/raster_io.py", "core/tiler.py", "core/detector.py", "core/crown.py",
    "analysis/spatial.py", "invasion/segmenter.py",
]
MIDDLE = [
    "analysis/matching.py", "analysis/results.py", "analysis/quality.py", "analysis/compare.py",
    "analysis/evaluate.py", "analysis/summarize.py", "export/gis.py", "export/package.py",
    "report/renderer.py", "pipeline/validator.py", "pipeline/preflight.py", "diagnostics.py",
]
TAIL = [
    "pipeline/infer.py", "pipeline/invasion.py", "pipeline/assess.py", "pipeline/batch.py",
    "service/runner.py", "cli.py",
]


def clean(source):
    lines = source.splitlines()
    drop, pad, in_string, comments = set(), {}, set(), {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
                    and isinstance(first.value.value, str):
                drop.update(range(first.lineno - 1, first.end_lineno))
                if len(node.body) == 1:
                    pad[first.lineno - 1] = lines[first.lineno - 1][: first.col_offset] + "pass"
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            comments[tok.start[0] - 1] = tok.start[1]
        elif tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
            in_string.update(range(tok.start[0], tok.end[0] - 1))
    out = []
    for i, line in enumerate(lines):
        if i in pad:
            out.append(pad[i])
        elif i in drop:
            continue
        else:
            if i in comments:
                line = line[: comments[i]]
            line = line.rstrip()
            if line or i in in_string:
                out.append(line)
    return out


def select():
    lines = []
    for rel in HEAD + MIDDLE + TAIL:
        lines += clean((SRC / rel).read_text(encoding="utf-8"))
    need = LINES_PER_PAGE * HALF
    if len(lines) < need * 2:
        sys.exit("代码不足 3000 行，需要改为全部提交")
    chosen = lines[:need] + lines[-need:]
    return [chosen[i:i + LINES_PER_PAGE] for i in range(0, len(chosen), LINES_PER_PAGE)]


def cells(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def write_txt(pages, path):
    total = len(pages)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        for n, page in enumerate(pages, 1):
            f.write(f"{TITLE}  源程序  第 {n} 页 / 共 {total} 页\n")
            f.write("\n".join(page) + "\n")


def write_pdf(pages, path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(TTFont("song", "/mnt/c/Windows/Fonts/simsun.ttc", subfontIndex=0))
    width, height = A4
    left, right, top, bottom = 46, 28, 62, 50
    size, step = 9, 14
    usable = width - left - right
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(TITLE + " 源程序")
    c.setAuthor(OWNER)
    total = len(pages)
    for n, page in enumerate(pages, 1):
        c.setFont("song", 10.5)
        c.drawCentredString(width / 2, height - 36, TITLE + "  源程序")
        c.setLineWidth(0.6)
        c.line(left, height - 44, width - right, height - 44)
        y = height - top - size
        for i, text in enumerate(page, 1):
            w = pdfmetrics.stringWidth(text, "song", size)
            if w > usable:
                sys.exit(f"第 {n} 页第 {i} 行超宽 ({w:.0f} > {usable:.0f}): {text[:40]}")
            c.setFont("song", 6.5)
            c.setFillGray(0.45)
            c.drawRightString(left - 6, y + 1, f"{i:02d}")
            c.setFillGray(0)
            c.setFont("song", size)
            c.drawString(left, y, text)
            y -= step
        c.line(left, bottom + 12, width - right, bottom + 12)
        c.setFont("song", 9)
        c.drawCentredString(width / 2, bottom - 2, f"第 {n} 页 / 共 {total} 页")
        c.showPage()
    c.save()


if __name__ == "__main__":
    pages = select()
    assert len(pages) == HALF * 2 and all(len(p) == LINES_PER_PAGE for p in pages)
    write_txt(pages, OUT / "源程序_mds-HI_V1.0.txt")
    write_pdf(pages, OUT / "源程序_mds-HI_V1.0.pdf")
    print("已导出", len(pages), "页")
