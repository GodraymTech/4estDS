"""mds-HI 核心命令行交互体系 (mhi-cli).

系统化支撑：
1. infer: 单木识别与多源高程 (CHM / DSM-DEM / 点云 LAS) 树高融合反演；
2. batch: 500公顷规模化大图批量批处理与实践应用报告自动生成；
3. invasion: 互花米草等外来入侵种连片面状斑块自动分割与面积统计；
4. info: 环境软硬件自检与算力状态巡检.
"""
from __future__ import annotations

import os
import sys

# 针对 Linux / WSL2 环境下 PyTorch CUDA 13 与 Python 3.12 虚拟内存碎片问题进行自动守护
if sys.platform.startswith("linux") and os.environ.get("PYTHONMALLOC") != "malloc":
    os.environ["PYTHONMALLOC"] = "malloc"
    try:
        os.execv(sys.executable, [sys.executable] + sys.argv)
    except Exception:
        pass

from pathlib import Path
from typing import Optional
import typer
from rich.console import Console
from rich.table import Table

from . import __system_name__, __system_short__, __version__
from .config import load_config
from .log import get_logger, setup_logger

app = typer.Typer(
    name="mhi-cli",
    help=f"{__system_name__} ({__system_short__}) 终端命令行工具集",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()
log = get_logger("cli")


@app.command(name="infer", help="单景影像红树林单木识别与多源株高融合反演")
def infer(
    image: str = typer.Argument(..., help="待解译的正射遥感影像路径 (GeoTIFF 格式)"),
    output: str = typer.Option("outputs/infer", "--output", "-o", help="成果文件输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="目标检测模型权重路径 (.pt)"),
    conf: Optional[float] = typer.Option(None, "--conf", help="检测置信度阈值 (默认 0.25)"),
    iou: Optional[float] = typer.Option(None, "--iou", help="跨切片 NMS IoU 阈值 (默认 0.60)"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", "-s", help="大图切片尺寸 (默认 1024)"),
    overlap: Optional[float] = typer.Option(None, "--overlap", "-r", help="切片重叠率 (默认 0.20)"),
    # 多源高程反演参数
    chm: Optional[str] = typer.Option(None, "--chm", help="CHM 冠层高度模型栅格路径 (.tif)"),
    dsm: Optional[str] = typer.Option(None, "--dsm", help="DSM 表面高程栅格，与 --dem 配合差分求算树高"),
    dem: Optional[str] = typer.Option(None, "--dem", help="DEM 裸地高程栅格，与 --dsm 配合差分求算树高"),
    las: Optional[str] = typer.Option(None, "--las", help="激光雷达三维点云数据路径 (.las / .laz)"),
    las_grid_size: Optional[float] = typer.Option(0.05, "--las-grid-size", help="点云网格化分辨率 (单位: 米，默认 0.05m)"),
    # 输出格式
    export_format: str = typer.Option("shp", "--export-format", "-f", help="矢量导出格式: shp / geojson / csv"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级 (DEBUG / INFO / WARNING)"),
):
    run_id = setup_logger(log_level=log_level)
    cfg = load_config(config_file)

    from .pipeline.infer import run_single_inference
    try:
        summary = run_single_inference(
            image_path=image,
            output_dir=output,
            config=cfg,
            weights_path=weights,
            conf_threshold=conf,
            iou_threshold=iou,
            tile_size=tile_size,
            overlap_rate=overlap,
            chm_path=chm,
            dsm_path=dsm,
            dem_path=dem,
            las_path=las,
            las_grid_size=las_grid_size,
            export_format=export_format,
            run_id=run_id,
        )

        console.print("\n[bold green]✅ 单木识别与株高反演成功完成！[/bold green]")
        table = Table(title=f"解译成果摘要 (作业ID: {summary.run_id})")
        table.add_column("统计指标", style="cyan")
        table.add_column("数值", style="magenta")
        table.add_row("影像名称", summary.image_name)
        table.add_row("覆盖物理面积", f"{summary.coverage_area_hm2 or 0:.3f} hm²")
        table.add_row("检出植株总数", f"{summary.tree_count:,} 株")
        table.add_row("平均种植密度", f"{summary.tree_density_per_hm2 or 0:.1f} 株/hm²")
        if summary.tree_height_summary:
            table.add_row("平均冠层高度", f"{summary.tree_height_summary.get('avg_height_m', '-')} m")
            table.add_row("P95 代表株高", f"{summary.tree_height_summary.get('p95_height_m', '-')} m")
        table.add_row("成果矢量路径", summary.vector_paths.get("vector", "-"))
        table.add_row("属性表路径", summary.vector_paths.get("csv", "-"))
        table.add_row("全流程处理耗时", f"{summary.elapsed_seconds:.2f} 秒")
        console.print(table)

    except Exception as e:
        log.exception("执行单木识别失败: {}", e)
        console.print(f"[bold red]❌ 运行失败: {e}[/bold red]")
        sys.exit(1)


@app.command(name="batch", help="500公顷规模化大图批处理与应用实践报告生成")
def batch(
    input_dir: str = typer.Argument(..., help="存放正射遥感影像的目录路径"),
    output: str = typer.Option("outputs/batch_500ha", "--output", "-o", help="批量成果输出总目录"),
    chm_dir: Optional[str] = typer.Option(None, "--chm-dir", help="同名 CHM 高程栅格存放目录 (可选)"),
    dsm_dir: Optional[str] = typer.Option(None, "--dsm-dir", help="同名 DSM 表面高程存放目录 (可选)"),
    dem_dir: Optional[str] = typer.Option(None, "--dem-dir", help="同名 DEM 裸地高程存放目录 (可选)"),
    las_dir: Optional[str] = typer.Option(None, "--las-dir", help="同名激光点云 LAS/LAZ 存放目录 (可选)"),
    glob: str = typer.Option("*.tif", "--glob", help="匹配文件通配符 (默认 *.tif)"),
    generate_report: bool = typer.Option(True, "--generate-report/--no-report", help="是否自动生成实践总结报告"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="导出矢量格式 (shp / geojson / csv)"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    run_id = setup_logger(log_level=log_level)
    cfg = load_config(config_file)

    from .pipeline.batch import run_batch_inference
    try:
        summaries = run_batch_inference(
            input_dir=input_dir,
            output_dir=output,
            config=cfg,
            chm_dir=chm_dir,
            dsm_dir=dsm_dir,
            dem_dir=dem_dir,
            las_dir=las_dir,
            file_glob=glob,
            export_format=export_format,
            generate_report=generate_report,
            run_id=run_id,
        )

        total_area = sum(s.coverage_area_hm2 or 0.0 for s in summaries)
        total_trees = sum(s.tree_count for s in summaries)

        console.print(f"\n[bold green]✅ 批量流水线执行完成！共处理 {len(summaries)} 景影像，累计覆盖面积: {total_area:.2f} hm²[/bold green]")
        if total_area >= 500.0:
            console.print("[bold yellow]🎉 恭喜！累计实践验证面积已突破 500 公顷考核指标！[/bold yellow]")
        if generate_report:
            console.print(f"📄 实践应用报告已落盘: [cyan]{output}/红树林识别模型实践应用与数据处理报告.md[/cyan]")

    except Exception as e:
        log.exception("执行批量处理流水线失败: {}", e)
        console.print(f"[bold red]❌ 批量运行失败: {e}[/bold red]")
        sys.exit(1)


@app.command(name="invasion", help="互花米草 (外来入侵种) 连片面状斑块自动识别与面积量化")
def invasion(
    image: str = typer.Argument(..., help="待检测的外来入侵种正射影像路径 (.tif)"),
    output: str = typer.Option("outputs/invasion", "--output", "-o", help="斑块矢量成果输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="专用 YOLO-Seg 分割权重 (.pt，未指定时采用启发式先验基线)"),
    min_area: float = typer.Option(10.0, "--min-area", help="过滤离散微小噪点的最小斑块面积门限 (平方米)"),
    tile_size: int = typer.Option(2048, "--tile-size", "-s", help="大尺度切片边长 (默认 2048px，保留宏观边界上下文)"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="斑块矢量图层格式 (shp / geojson)"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    setup_logger(log_level=log_level)
    from .invasion.segmenter import SpartinaSegmenter

    try:
        segmenter = SpartinaSegmenter(
            weights_path=weights,
            tile_size=tile_size,
            min_patch_area_m2=min_area,
        )
        patches = segmenter.segment_image(
            image_path=image,
            output_dir=output,
            export_format=export_format,
        )

        total_m2 = sum(p.area_m2 for p in patches)
        total_hm2 = sum(p.area_hm2 for p in patches)

        console.print("\n[bold green]✅ 互花米草斑块解译与面积统计完成！[/bold green]")
        table = Table(title="互花米草入侵监测摘要")
        table.add_column("指标", style="cyan")
        table.add_column("数值", style="magenta")
        table.add_row("检出斑块多边形数", f"{len(patches)} 个")
        table.add_row("总受灾面积 (平方米)", f"{total_m2:,.2f} m²")
        table.add_row("总受灾面积 (公顷)", f"{total_hm2:,.4f} hm²")
        table.add_row("斑块 Shapefile 路径", f"{output}/{Path(image).stem}_spartina.shp")
        console.print(table)

    except Exception as e:
        log.exception("互花米草解译失败: {}", e)
        console.print(f"[bold red]❌ 入侵种解译失败: {e}[/bold red]")
        sys.exit(1)


@app.command(name="info", help="查看系统运行环境、计算硬件状态与各算法模块版本")
def info():
    import torch
    import rasterio

    console.print(f"\n[bold green]{__system_name__} ({__system_short__})[/bold green]")
    console.print(f"系统版本: v{__version__}\n")

    table = Table(title="系统计算环境巡检")
    table.add_column("组件/依赖", style="cyan")
    table.add_column("状态/版本", style="green")

    table.add_row("Python 运行时", sys.version.split()[0])
    table.add_row("PyTorch 版本", torch.__version__)
    table.add_row("CUDA GPU 加速", f"可用: {torch.cuda.get_device_name(0)}" if torch.cuda.is_available() else "未启用 (使用 CPU)")
    table.add_row("Rasterio / GDAL", f"{rasterio.__version__} (GDAL {rasterio.__gdal_version__})")
    
    try:
        import laspy
        las_status = f"可用 (v{laspy.__version__})"
    except ImportError:
        las_status = "未安装"
    table.add_row("LiDAR 点云解析 (laspy)", las_status)

    console.print(table)


def main():
    app()


if __name__ == "__main__":
    main()
