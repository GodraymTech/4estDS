"""mds-HI 核心命令行交互体系 (mhi-cli).

系统化支撑：
1. infer: 单木高精度识别、冠幅形态与林冠覆盖度量化；
2. batch: 海量遥感大图高通量批处理与综合解译报告生成；
3. invasion: 互花米草等外来入侵种连片面状斑块自动分割与面积统计；
4. assess: 单景遥感综合生态体检 (单木 + 冠幅 + 互花米草)；
5. info: 环境软硬件自检与算力状态巡检.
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


def _invasion_scale_options(
    cfg,
    *,
    tile_levels: Optional[int],
    tile_sizes: Optional[str],
    tile_size: Optional[int],
    model_input_size: Optional[int],
    overlap: Optional[float],
) -> dict:
    """统一解析 invasion / batch / assess 的多层级命令行参数。

    返回值始终携带规范化后的显式尺度列表，校验失败以标准用法错误抛出。
    """
    explicit = sum(value is not None for value in (tile_levels, tile_sizes, tile_size))
    if explicit > 1:
        raise typer.BadParameter("--tile-levels、--tile-sizes、--tile-size 三者只能指定一个")

    if tile_sizes is not None:
        try:
            parsed_sizes = [int(value.strip()) for value in tile_sizes.split(",") if value.strip()]
        except ValueError as exc:
            raise typer.BadParameter("--tile-sizes 必须是逗号分隔的正整数，例如 2048,4096,8192") from exc
        selection: dict = {"tile_sizes": parsed_sizes}
    elif tile_size is not None:
        selection = {"tile_size": tile_size}
    elif tile_levels is not None:
        selection = {"tile_levels": tile_levels}
    elif cfg.invasion.tile_sizes:
        selection = {"tile_sizes": cfg.invasion.tile_sizes}
    else:
        selection = {"tile_levels": cfg.invasion.tile_levels}

    from .invasion.segmenter import resolve_tile_sizes

    try:
        resolved_sizes = resolve_tile_sizes(**selection)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    return {
        "tile_sizes": list(resolved_sizes),
        "model_input_size": model_input_size if model_input_size is not None else cfg.invasion.model_input_size,
        "overlap_rate": overlap if overlap is not None else cfg.invasion.overlap_rate,
    }


@app.command(name="infer", help="单景影像红树林单木高精度识别与冠幅形态量化")
def infer(
    image: str = typer.Argument(..., help="待解译的正射遥感影像路径 (GeoTIFF 格式)"),
    output: str = typer.Option("outputs/infer", "--output", "-o", help="成果文件输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="目标检测模型权重路径 (.pt)"),
    conf: Optional[float] = typer.Option(None, "--conf", help="检测置信度阈值 (默认 0.25)"),
    iou: Optional[float] = typer.Option(None, "--iou", help="跨切片 NMS IoU 阈值 (默认 0.60)"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", "-s", help="大图切片尺寸 (默认 1024)"),
    overlap: Optional[float] = typer.Option(None, "--overlap", "-r", help="切片重叠率 (默认 0.20)"),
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
            export_format=export_format,
            run_id=run_id,
        )

        console.print("\n[bold green]✅ 单木识别与冠幅量化成功完成！[/bold green]")
        table = Table(title=f"解译成果摘要 (作业ID: {summary.run_id})")
        table.add_column("统计指标", style="cyan")
        table.add_column("数值", style="magenta")
        table.add_row("影像名称", summary.image_name)
        table.add_row("覆盖物理面积", f"{summary.coverage_area_hm2 or 0:.3f} hm²")
        table.add_row("检出植株总数", f"{summary.tree_count:,} 株")
        table.add_row("平均种植密度", f"{summary.tree_density_per_hm2 or 0:.1f} 株/hm²")
        if summary.tree_crown_summary:
            table.add_row("平均冠幅面积", f"{summary.tree_crown_summary.get('avg_crown_area_m2', '-')} m²")
            table.add_row("林冠覆盖率", f"{summary.tree_crown_summary.get('canopy_cover_percent', '-')} %")
        table.add_row("成果矢量路径", summary.vector_paths.get("vector", "-"))
        table.add_row("属性表路径", summary.vector_paths.get("csv", "-"))
        table.add_row("全流程处理耗时", f"{summary.elapsed_seconds:.2f} 秒")
        console.print(table)

    except Exception as e:
        log.exception("执行单木识别失败: {}", e)
        console.print(f"[bold red]❌ 运行失败: {e}[/bold red]")
        sys.exit(1)


@app.command(name="batch", help="海量遥感大图高通量批处理与综合解译报告生成")
def batch(
    input_dir: str = typer.Argument(..., help="存放正射遥感影像的目录路径"),
    output: str = typer.Option("outputs/batch_run", "--output", "-o", help="批量成果输出总目录"),
    check_invasion: bool = typer.Option(False, "--check-invasion/--no-invasion", help="是否联动执行互花米草外来入侵种大尺度斑块分割"),
    invasion_weights: Optional[str] = typer.Option(None, "--invasion-weights", help="互花米草分割专用权重路径 (.pt)"),
    invasion_tile_size: Optional[int] = typer.Option(None, "--invasion-tile-size", help="旧版单尺度入口；与多层级参数互斥"),
    invasion_tile_levels: Optional[int] = typer.Option(None, "--invasion-tile-levels", help="层数：1=[2048]、2=加 5096、3=再加 10192"),
    invasion_tile_sizes: Optional[str] = typer.Option(None, "--invasion-tile-sizes", help="自定义上下文尺度，例如 2048,4096,8192"),
    invasion_model_input_size: Optional[int] = typer.Option(None, "--invasion-model-input-size", help="每个窗口统一缩放后的 YOLO 输入尺寸"),
    invasion_overlap: Optional[float] = typer.Option(None, "--invasion-overlap", help="入侵种切片重叠率"),
    glob: str = typer.Option("*.tif", "--glob", help="匹配文件通配符 (默认 *.tif)"),
    generate_report: bool = typer.Option(True, "--generate-report/--no-report", help="是否自动生成实践总结报告"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="导出矢量格式 (shp / geojson / csv)"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    run_id = setup_logger(log_level=log_level)
    cfg = load_config(config_file)
    invasion_scale_options = _invasion_scale_options(
        cfg,
        tile_levels=invasion_tile_levels,
        tile_sizes=invasion_tile_sizes,
        tile_size=invasion_tile_size,
        model_input_size=invasion_model_input_size,
        overlap=invasion_overlap,
    )

    from .pipeline.batch import run_batch_inference
    try:
        summaries = run_batch_inference(
            input_dir=input_dir,
            output_dir=output,
            config=cfg,
            check_invasion=check_invasion,
            invasion_weights=invasion_weights,
            invasion_scale_options=invasion_scale_options,
            file_glob=glob,
            export_format=export_format,
            generate_report=generate_report,
            run_id=run_id,
        )

        total_area = sum(s.coverage_area_hm2 or 0.0 for s in summaries)
        total_trees = sum(s.tree_count for s in summaries)
        total_inv_area = sum(s.invasion_total_area_hm2 for s in summaries)

        console.print(f"\n[bold green]✅ 批量流水线执行完成！共处理 {len(summaries)} 景影像，累计覆盖面积: {total_area:.2f} hm²[/bold green]")
        console.print(f"🌲 累计监测红树单木总株数: [bold cyan]{total_trees:,} 株[/bold cyan]")
        if check_invasion:
            console.print(f"🌿 累计识别互花米草入侵总面积: [bold red]{total_inv_area:.4f} hm²[/bold red]")
        if generate_report:
            console.print(f"📄 综合数据解译报告已生成: [cyan]{output}/红树林综合生长监测与入侵识别数据处理报告.md[/cyan]")


    except Exception as e:
        log.exception("执行批量处理流水线失败: {}", e)
        console.print(f"[bold red]❌ 批量运行失败: {e}[/bold red]")
        sys.exit(1)


@app.command(name="assess", help="单景正射遥感综合生态核查 (单木感知 + 冠幅量化 + 入侵种识别一体化)")
def assess(
    image: str = typer.Argument(..., help="待评估正射遥感影像路径 (.tif)"),
    output: str = typer.Option("outputs/assessment", "--output", "-o", help="综合成果输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="单木识别专用权重 (.pt)"),
    invasion_weights: Optional[str] = typer.Option(None, "--invasion-weights", help="互花米草分割专用权重 (.pt)"),
    tile_size: int = typer.Option(1024, "--tile-size", help="单木检测切片尺寸"),
    invasion_tile_size: Optional[int] = typer.Option(None, "--invasion-tile-size", help="旧版单尺度入口；与多层级参数互斥"),
    invasion_tile_levels: Optional[int] = typer.Option(None, "--invasion-tile-levels", help="层数：1=[2048]、2=加 5096、3=再加 10192"),
    invasion_tile_sizes: Optional[str] = typer.Option(None, "--invasion-tile-sizes", help="自定义上下文尺度，例如 2048,4096,8192"),
    invasion_model_input_size: Optional[int] = typer.Option(None, "--invasion-model-input-size", help="每个窗口统一缩放后的 YOLO 输入尺寸"),
    invasion_overlap: Optional[float] = typer.Option(None, "--invasion-overlap", help="入侵种切片重叠率"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="导出矢量格式 (shp / geojson)"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    run_id = setup_logger(log_level=log_level)
    cfg = load_config(config_file)
    invasion_scale_options = _invasion_scale_options(
        cfg,
        tile_levels=invasion_tile_levels,
        tile_sizes=invasion_tile_sizes,
        tile_size=invasion_tile_size,
        model_input_size=invasion_model_input_size,
        overlap=invasion_overlap,
    )

    from .pipeline.infer import run_single_inference
    from .invasion.segmenter import SpartinaSegmenter
    from .report.renderer import EcologicalReportRenderer

    try:
        # 1. 运行单木识别与冠幅量化
        summary = run_single_inference(
            image_path=image,
            output_dir=output,
            config=cfg,
            weights_path=weights,
            tile_size=tile_size,
            export_format=export_format,
            run_id=run_id,
        )

        # 2. 运行互花米草斑块分割
        inv_w = invasion_weights or cfg.invasion.weights
        segmenter = SpartinaSegmenter(
            weights_path=inv_w,
            min_patch_area_m2=cfg.invasion.min_patch_area_m2,
            conf_threshold=cfg.invasion.conf_threshold,
            **invasion_scale_options,
        )
        patches = segmenter.segment_image(
            image_path=image,
            output_dir=output,
            export_format=export_format,
        )

        summary.invasion_patch_count = len(patches)
        summary.invasion_total_area_hm2 = sum(p.area_hm2 for p in patches)
        if summary.coverage_area_hm2 and summary.coverage_area_hm2 > 0:
            summary.invasion_ratio_percent = round(
                (summary.invasion_total_area_hm2 / summary.coverage_area_hm2) * 100.0, 2
            )

        # 3. 输出单景生态评估卡片与报告
        rep_file = Path(output) / f"{Path(image).stem}_ecological_assessment.md"
        EcologicalReportRenderer.render_markdown_report(
            summaries=[summary],
            report_file=rep_file,
            total_elapsed_seconds=summary.elapsed_seconds,
            title=f"样区生态健康与营造林综合评估报告 - {Path(image).stem}",
        )

        console.print(f"\n[bold green]✅ 单景综合生态核查完成！[/bold green]")
        table = Table(title="样区综合生态体检报告")
        table.add_column("核查维度", style="cyan")
        table.add_column("解译指标", style="magenta")
        table.add_column("评估结果", style="green")

        table.add_row("正射影像规格", f"{summary.width_px}x{summary.height_px} px", f"GSD: {summary.gsd_m:.3f}m | 覆盖: {summary.coverage_area_hm2:.2f}hm²")
        table.add_row("红树林单木感知", f"{summary.tree_count:,} 株", f"密度: {summary.tree_density_per_hm2 or '-'} 株/hm²")
        crown_val = summary.tree_crown_summary.get('avg_crown_area_m2', '-')
        cover_val = summary.tree_crown_summary.get('canopy_cover_percent', '-')
        crown_str = f"均冠: {crown_val}m² | 覆盖: {cover_val}%" if summary.tree_crown_summary else "已量化"
        table.add_row("冠幅与林冠覆盖", crown_str, "空间几何测算")
        table.add_row("互花米草入侵种", f"{len(patches)} 个斑块", f"总面积: {summary.invasion_total_area_hm2:.4f} hm² ({summary.invasion_ratio_percent:.2f}%)")
        console.print(table)
        console.print(f"📄 综合评估报告已生成: [cyan]{rep_file}[/cyan]")

    except Exception as e:
        log.exception("综合生态核查失败: {}", e)
        console.print(f"[bold red]❌ 评估失败: {e}[/bold red]")
        sys.exit(1)



@app.command(name="invasion", help="互花米草 (外来入侵种) 连片面状斑块自动识别与面积量化")
def invasion(
    image: str = typer.Argument(..., help="待检测的外来入侵种正射影像路径 (.tif)"),
    output: str = typer.Option("outputs/invasion", "--output", "-o", help="斑块矢量成果输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="专用 YOLO-Seg 分割权重 (.pt，默认读取配置)"),
    min_area: Optional[float] = typer.Option(None, "--min-area", help="过滤离散微小噪点的最小斑块面积门限 (平方米)"),
    conf: Optional[float] = typer.Option(None, "--conf", help="YOLO-Seg 置信度阈值"),
    tile_levels: Optional[int] = typer.Option(None, "--tile-levels", help="层数：1=[2048]、2=加 5096、3=再加 10192"),
    tile_sizes: Optional[str] = typer.Option(None, "--tile-sizes", help="自定义上下文尺度，例如 2048,4096,8192"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", "-s", help="旧版单尺度入口；与多层级参数互斥"),
    model_input_size: Optional[int] = typer.Option(None, "--model-input-size", help="每个窗口统一缩放后的 YOLO 输入尺寸"),
    overlap: Optional[float] = typer.Option(None, "--overlap", "-r", help="切片重叠率"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="斑块矢量图层格式 (shp / geojson)"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("INFO", "--log-level", help="日志等级"),
):
    setup_logger(log_level=log_level)
    cfg = load_config(config_file)
    from .invasion.segmenter import SpartinaSegmenter

    invasion_scale_options = _invasion_scale_options(
        cfg,
        tile_levels=tile_levels,
        tile_sizes=tile_sizes,
        tile_size=tile_size,
        model_input_size=model_input_size,
        overlap=overlap,
    )

    try:
        segmenter = SpartinaSegmenter(
            weights_path=weights or cfg.invasion.weights,
            min_patch_area_m2=min_area if min_area is not None else cfg.invasion.min_patch_area_m2,
            conf_threshold=conf if conf is not None else cfg.invasion.conf_threshold,
            **invasion_scale_options,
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
        artifacts = segmenter.last_artifacts
        table.add_row("最终矢量路径", artifacts.final_vector_path if artifacts else "-")
        table.add_row("分层成果", ", ".join(artifacts.level_vector_paths.values()) if artifacts else "-")
        table.add_row("任务清单", artifacts.manifest_path if artifacts else "-")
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
    
    import shapely
    table.add_row("Shapely 几何引擎", f"可用 (v{shapely.__version__})")

    console.print(table)


def main():
    app()


if __name__ == "__main__":
    main()
