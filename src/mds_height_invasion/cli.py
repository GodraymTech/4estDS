"""mds-HI 命令行接口：生产解译、预检、变化、统计、质检、评估与交付。

本模块只是 ``service`` 层的薄适配器：Typer 参数 → 请求模型 → ``execute()`` → Rich 渲染。
业务逻辑、参数校验与默认值都在 ``mds_height_invasion.service``，因此 CLI、TUI 与 SDK 行为一致。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

# 针对 Linux / WSL2 环境下 PyTorch CUDA 13 与 Python 3.12 虚拟内存碎片问题进行自动守护
if sys.platform.startswith("linux") and os.environ.get("PYTHONMALLOC") != "malloc":
    os.environ["PYTHONMALLOC"] = "malloc"
    try:
        os.execv(sys.executable, [sys.executable] + sys.argv)
    except Exception:
        pass

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from . import __system_name__, __system_short__, __version__
from .log import get_logger, setup_logger
from .service import (
    AssessRequest,
    BatchRequest,
    CompareRequest,
    EvaluateRequest,
    InferRequest,
    InfoRequest,
    InspectRequest,
    InvasionRequest,
    PackageRequest,
    QcRequest,
    SummarizeRequest,
    execute,
    request_error_message,
)

app = typer.Typer(
    name="mhi-cli",
    help=f"{__system_name__} ({__system_short__}) 终端命令行工具集",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()
log = get_logger("cli")


def _emit(payload: dict, json_output: bool) -> None:
    if json_output:
        console.print_json(json.dumps(payload, ensure_ascii=False, default=str))


def _fail(message: str, json_output: bool = False) -> None:
    if json_output:
        _emit({"status": "error", "message": message}, True)
    else:
        console.print(f"[bold red]{message}[/bold red]")
    raise typer.Exit(1)


def _build(request_type, **fields):
    """构造请求模型；取值/互斥校验失败时转成 typer.BadParameter，保持原有提示与退出码。"""
    try:
        return request_type(**fields)
    except ValidationError as exc:
        raise typer.BadParameter(request_error_message(exc)) from exc


def _parse_floats(value: str | None) -> list[float] | None:
    if value is None:
        return None
    try:
        return [float(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise typer.BadParameter("参数必须是逗号分隔的数值列表") from exc


def _parse_ints(value: str | None) -> list[int] | None:
    if value is None:
        return None
    try:
        return [int(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise typer.BadParameter("--tile-sizes 必须是逗号分隔的正整数") from exc


@app.command(name="inspect", help="影像、模型与作业资源预检")
def inspect(
    image: str = typer.Argument(..., help="待检查的 GeoTIFF 影像"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="预检报告输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="待检查的模型权重"),
    dsm: Optional[str] = typer.Option(None, "--dsm", help="数字表面模型 DSM 栅格"),
    dem: Optional[str] = typer.Option(None, "--dem", help="数字高程模型 DEM 栅格"),
    chm: Optional[str] = typer.Option(None, "--chm", help="现成冠层高度模型 CHM 栅格"),
    las: Optional[str] = typer.Option(None, "--las", help="激光雷达点云 LAS/LAZ"),
    full: bool = typer.Option(False, "--full", help="执行全图 NoData 精确扫描"),
    max_nodata: float = typer.Option(0.90, "--max-nodata", help="NoData 警告阈值"),
    strict: bool = typer.Option(False, "--strict", help="将 WARNING 也视为失败"),
    json_output: bool = typer.Option(False, "--json", help="输出机器可读 JSON"),
):
    request = _build(
        InspectRequest,
        image=image,
        output=output or None,
        weights=weights,
        dsm_path=dsm,
        dem_path=dem,
        chm_path=chm,
        las_path=las,
        full=full,
        max_nodata=max_nodata,
        strict=strict,
    )
    result = execute(request)
    report = result.raw
    if json_output:
        _emit(result.payload, True)
    else:
        table = Table(title="影像与资源预检")
        table.add_column("检查项", style="cyan")
        table.add_column("结果")
        table.add_row("状态", "通过" if report.is_valid else "失败")
        table.add_row("扫描模式", "全图" if report.scan_mode == "full" else "采样估算")
        table.add_row("影像尺寸", f"{report.width}x{report.height}")
        table.add_row("CRS/GSD", f"{report.crs_wkt or '-'} / {report.gsd_x:.4f}m")
        table.add_row("覆盖面积", f"{report.coverage_area_hm2:.4f} hm²")
        table.add_row("有效面积估算", f"{report.valid_area_hm2:.4f} hm²")
        table.add_row("NoData/黑边比例", f"{report.nodata_ratio:.2%} / {report.black_ratio:.2%}")
        console.print(table)
        for item in report.issues:
            console.print(
                f"[{'red' if item.severity == 'ERROR' else 'yellow'}]{item.severity}[/] "
                f"[{item.component}] {item.message}"
            )
    if not result.ok:
        raise typer.Exit(1)


@app.command(name="infer", help="识别单景影像中的红树单木并估算冠幅与株高")
def infer(
    image: str = typer.Argument(..., help="待解译的正射遥感影像路径 (GeoTIFF 格式)"),
    output: str = typer.Option("outputs/infer", "--output", "-o", help="成果文件输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="目标检测模型权重路径 (.pt)"),
    conf: Optional[float] = typer.Option(None, "--conf", help="检测置信度阈值"),
    iou: Optional[float] = typer.Option(None, "--iou", help="跨切片 NMS IoU 阈值"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", "-s", help="大图切片尺寸"),
    overlap: Optional[float] = typer.Option(None, "--overlap", "-r", help="切片重叠率"),
    dsm: Optional[str] = typer.Option(None, "--dsm", help="数字表面模型 DSM 栅格"),
    dem: Optional[str] = typer.Option(None, "--dem", help="数字高程模型 DEM 栅格"),
    chm: Optional[str] = typer.Option(None, "--chm", help="现成冠层高度模型 CHM 栅格"),
    las: Optional[str] = typer.Option(None, "--las", help="激光雷达点云 LAS/LAZ"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="矢量格式: shp / geojson / csv"),
    aoi: Optional[str] = typer.Option(None, "--aoi", help="分析范围矢量 (GPKG/GeoJSON/SHP)"),
    exclude_mask: Optional[str] = typer.Option(None, "--exclude-mask", help="排除区矢量"),
    valid_mask: Optional[str] = typer.Option(None, "--valid-mask", help="有效观测区矢量"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="面积/距离统一投影 CRS"),
    no_qc: bool = typer.Option(False, "--no-qc", help="跳过成果基础 QC"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("ERROR", "--log-level", help="日志等级"),
    json_output: bool = typer.Option(False, "--json", help="输出机器可读 JSON"),
):
    run_id = setup_logger(log_level=log_level)
    request = _build(
        InferRequest,
        image=image,
        output=output,
        weights=weights,
        conf_threshold=conf,
        iou_threshold=iou,
        tile_size=tile_size,
        overlap_rate=overlap,
        dsm_path=dsm,
        dem_path=dem,
        chm_path=chm,
        las_path=las,
        export_format=export_format,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        area_crs=area_crs,
        run_qc=not no_qc,
        config_file=config_file,
    )
    try:
        result = execute(request, run_id=run_id)
        summary = result.raw
        if json_output:
            _emit(result.payload, True)
        else:
            console.print("\n[bold green]单木识别与冠幅量化成功完成！[/bold green]")
            table = Table(title=f"解译成果摘要 (作业ID: {summary.run_id})")
            table.add_column("统计指标", style="cyan")
            table.add_column("数值", style="magenta")
            table.add_row("影像名称", summary.image_name)
            table.add_row("有效分析面积", f"{summary.valid_area_hm2 or 0:.4f} hm²")
            table.add_row("检出植株总数", f"{summary.tree_count:,} 株")
            table.add_row("平均种植密度", f"{summary.tree_density_per_hm2 or 0:.2f} 株/hm²")
            table.add_row("林冠覆盖率", f"{summary.tree_crown_summary.get('canopy_cover_percent', '-')} %")
            table.add_row("成果矢量路径", summary.vector_paths.get("vector", "-"))
            table.add_row("QC 状态", summary.qc_status or "skipped")
            console.print(table)
    except Exception as exc:
        log.exception("执行单木识别失败: {}", exc)
        _fail(f"运行失败: {exc}", json_output)


@app.command(name="batch", help="可恢复的海量遥感影像批处理")
def batch(
    input_dir: str = typer.Argument(..., help="存放正射遥感影像的目录路径"),
    output: str = typer.Option("outputs/batch_run", "--output", "-o", help="批量成果输出总目录"),
    check_invasion: bool = typer.Option(False, "--check-invasion/--no-invasion", help="联动互花米草分割"),
    invasion_weights: Optional[str] = typer.Option(None, "--invasion-weights", help="米草分割权重"),
    invasion_tile_size: Optional[int] = typer.Option(
        None, "--invasion-tile-size", help="单尺度入口，与多层级参数互斥"
    ),
    invasion_tile_levels: Optional[int] = typer.Option(None, "--invasion-tile-levels", help="分割层数"),
    invasion_tile_sizes: Optional[str] = typer.Option(None, "--invasion-tile-sizes", help="自定义尺度列表"),
    invasion_model_input_size: Optional[int] = typer.Option(
        None, "--invasion-model-input-size", help="模型输入尺寸"
    ),
    invasion_overlap: Optional[float] = typer.Option(None, "--invasion-overlap", help="分割重叠率"),
    glob: str = typer.Option("*.tif", "--glob", help="匹配文件通配符"),
    dsm_dir: Optional[str] = typer.Option(None, "--dsm-dir", help="DSM 文件夹路径"),
    dem_dir: Optional[str] = typer.Option(None, "--dem-dir", help="DEM 文件夹路径"),
    chm_dir: Optional[str] = typer.Option(None, "--chm-dir", help="CHM 文件夹路径"),
    las_dir: Optional[str] = typer.Option(None, "--las-dir", help="LAS/LAZ 点云文件夹路径"),
    generate_report: bool = typer.Option(True, "--generate-report/--no-report", help="生成报告"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="导出矢量格式"),
    resume: bool = typer.Option(False, "--resume", help="跳过指纹一致的成功任务"),
    retry_failed: bool = typer.Option(False, "--retry-failed", help="仅重试失败任务"),
    force: bool = typer.Option(False, "--force", help="明确覆盖并重跑"),
    no_qc: bool = typer.Option(False, "--no-qc", help="跳过每景基础 QC"),
    aoi: Optional[str] = typer.Option(None, "--aoi", help="分析范围矢量"),
    exclude_mask: Optional[str] = typer.Option(None, "--exclude-mask", help="排除区矢量"),
    valid_mask: Optional[str] = typer.Option(None, "--valid-mask", help="有效观测区矢量"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="面积/距离统一投影 CRS"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="指定外部 YAML 配置文件"),
    log_level: str = typer.Option("ERROR", "--log-level", help="日志等级"),
    json_output: bool = typer.Option(False, "--json", help="输出机器可读 JSON"),
):
    run_id = setup_logger(log_level=log_level)
    request = _build(
        BatchRequest,
        input_dir=input_dir,
        output=output,
        dsm_dir=dsm_dir,
        dem_dir=dem_dir,
        chm_dir=chm_dir,
        las_dir=las_dir,
        check_invasion=check_invasion,
        invasion_weights=invasion_weights,
        invasion_tile_size=invasion_tile_size,
        invasion_tile_levels=invasion_tile_levels,
        invasion_tile_sizes=_parse_ints(invasion_tile_sizes),
        invasion_model_input_size=invasion_model_input_size,
        invasion_overlap_rate=invasion_overlap,
        file_glob=glob,
        generate_report=generate_report,
        export_format=export_format,
        resume=resume,
        retry_failed=retry_failed,
        force=force,
        run_qc=not no_qc,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        area_crs=area_crs,
        config_file=config_file,
    )
    try:
        result = execute(request, run_id=run_id)
        summaries = result.raw
        failed_count = result.payload["failed"]
        if json_output:
            _emit(result.payload, True)
        else:
            console.print(
                f"\n[bold green]批量任务结束：成功 {len(summaries)} 景，失败 {failed_count} 景[/bold green]"
            )
            console.print(
                f"QC 状态: "
                f"{', '.join(sorted({summary.qc_status or 'skipped' for summary in summaries})) or '-'}"
            )
            if failed_count:
                console.print(f"[bold red]失败清单已写入: {Path(output) / 'batch.json'}[/bold red]")
        if failed_count:
            raise typer.Exit(1)
    except typer.Exit:
        raise
    except Exception as exc:
        log.exception("执行批量处理失败: {}", exc)
        _fail(f"批量运行失败: {exc}", json_output)


@app.command(name="invasion", help="互花米草连片面状斑块自动识别与面积量化")
def invasion(
    image: str = typer.Argument(..., help="待检测正射影像路径"),
    output: str = typer.Option("outputs/invasion", "--output", "-o", help="成果输出目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="分割权重"),
    min_area: Optional[float] = typer.Option(None, "--min-area", help="最小斑块面积"),
    conf: Optional[float] = typer.Option(None, "--conf", help="分割置信度"),
    tile_levels: Optional[int] = typer.Option(None, "--tile-levels", help="分割层数"),
    tile_sizes: Optional[str] = typer.Option(None, "--tile-sizes", help="自定义尺度列表"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", "-s", help="单尺度入口"),
    model_input_size: Optional[int] = typer.Option(None, "--model-input-size", help="模型输入尺寸"),
    overlap: Optional[float] = typer.Option(None, "--overlap", "-r", help="分割重叠率"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="矢量格式"),
    aoi: Optional[str] = typer.Option(None, "--aoi", help="分析范围矢量"),
    exclude_mask: Optional[str] = typer.Option(None, "--exclude-mask", help="排除区矢量"),
    valid_mask: Optional[str] = typer.Option(None, "--valid-mask", help="有效观测区矢量"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="统一面积 CRS"),
    no_qc: bool = typer.Option(False, "--no-qc", help="跳过基础 QC"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="配置文件"),
    log_level: str = typer.Option("ERROR", "--log-level", help="日志等级"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    run_id = setup_logger(log_level=log_level)
    request = _build(
        InvasionRequest,
        image=image,
        output=output,
        weights=weights,
        min_area_m2=min_area,
        conf_threshold=conf,
        tile_levels=tile_levels,
        tile_sizes=_parse_ints(tile_sizes),
        tile_size=tile_size,
        model_input_size=model_input_size,
        overlap_rate=overlap,
        export_format=export_format,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        area_crs=area_crs,
        run_qc=not no_qc,
        config_file=config_file,
    )
    try:
        result = execute(request, run_id=run_id)
        summary = result.raw
        if json_output:
            _emit(result.payload, True)
        else:
            console.print("\n[bold green]互花米草斑块解译完成[/bold green]")
            console.print(
                f"斑块数: {summary.invasion_patch_count}，面积: {summary.invasion_total_area_hm2:.4f} hm²，"
                f"有效区占比: {summary.invasion_ratio_percent:.2f}%"
            )
            console.print(f"成果: {summary.vector_paths.get('invasion_spartina')}；QC: {summary.qc_status}")
    except Exception as exc:
        log.exception("米草解译失败: {}", exc)
        _fail(f"互花米草解译失败: {exc}", json_output)


@app.command(name="assess", help="单景综合生态评估")
def assess(
    image: str = typer.Argument(..., help="待评估正射影像路径"),
    output: str = typer.Option("outputs/assessment", "--output", "-o", help="成果目录"),
    weights: Optional[str] = typer.Option(None, "--weights", "-w", help="单木检测权重"),
    invasion_weights: Optional[str] = typer.Option(None, "--invasion-weights", help="米草分割权重"),
    tile_size: Optional[int] = typer.Option(None, "--tile-size", help="单木切片尺寸"),
    invasion_tile_size: Optional[int] = typer.Option(None, "--invasion-tile-size", help="单尺度入口"),
    invasion_tile_levels: Optional[int] = typer.Option(None, "--invasion-tile-levels", help="分割层数"),
    invasion_tile_sizes: Optional[str] = typer.Option(None, "--invasion-tile-sizes", help="自定义尺度列表"),
    invasion_model_input_size: Optional[int] = typer.Option(
        None, "--invasion-model-input-size", help="模型输入尺寸"
    ),
    invasion_overlap: Optional[float] = typer.Option(None, "--invasion-overlap", help="分割重叠率"),
    dsm: Optional[str] = typer.Option(None, "--dsm", help="数字表面模型 DSM 栅格"),
    dem: Optional[str] = typer.Option(None, "--dem", help="数字高程模型 DEM 栅格"),
    chm: Optional[str] = typer.Option(None, "--chm", help="现成冠层高度模型 CHM 栅格"),
    las: Optional[str] = typer.Option(None, "--las", help="激光雷达点云 LAS/LAZ"),
    export_format: str = typer.Option("shp", "--export-format", "-f", help="矢量格式"),
    aoi: Optional[str] = typer.Option(None, "--aoi", help="分析范围矢量"),
    exclude_mask: Optional[str] = typer.Option(None, "--exclude-mask", help="排除区矢量"),
    valid_mask: Optional[str] = typer.Option(None, "--valid-mask", help="有效观测区矢量"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="统一面积 CRS"),
    no_qc: bool = typer.Option(False, "--no-qc", help="跳过基础 QC"),
    config_file: Optional[str] = typer.Option(None, "--config", "-c", help="配置文件"),
    log_level: str = typer.Option("ERROR", "--log-level", help="日志等级"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    run_id = setup_logger(log_level=log_level)
    request = _build(
        AssessRequest,
        image=image,
        output=output,
        weights=weights,
        invasion_weights=invasion_weights,
        tile_size=tile_size,
        invasion_tile_size=invasion_tile_size,
        invasion_tile_levels=invasion_tile_levels,
        invasion_tile_sizes=_parse_ints(invasion_tile_sizes),
        invasion_model_input_size=invasion_model_input_size,
        invasion_overlap_rate=invasion_overlap,
        dsm_path=dsm,
        dem_path=dem,
        chm_path=chm,
        las_path=las,
        export_format=export_format,
        aoi=aoi,
        exclude_mask=exclude_mask,
        valid_mask=valid_mask,
        area_crs=area_crs,
        run_qc=not no_qc,
        config_file=config_file,
    )
    try:
        result = execute(request, run_id=run_id)
        summary = result.raw
        if json_output:
            _emit(result.payload, True)
        else:
            console.print("\n[bold green]单景综合生态评估完成[/bold green]")
            console.print(
                f"有效面积: {summary.valid_area_hm2 or 0:.4f} hm²；单木: {summary.tree_count:,} 株；"
                f"米草: {summary.invasion_patch_count} 个斑块"
            )
            console.print(
                f"评估报告: {Path(output) / f'{Path(image).stem}_ecological_assessment.md'}；"
                f"QC: {summary.qc_status}"
            )
    except Exception as exc:
        log.exception("综合评估失败: {}", exc)
        _fail(f"评估失败: {exc}", json_output)


@app.command(name="compare", help="两期单木与米草变化分析")
def compare(
    baseline: str = typer.Argument(..., help="基期运行目录或 GIS 矢量"),
    current: str = typer.Argument(..., help="现期运行目录或 GIS 矢量"),
    output: str = typer.Option(..., "--output", "-o", help="变化成果目录"),
    max_distance: float = typer.Option(10.0, "--max-distance", help="实体匹配最大距离（米）"),
    min_iou: float = typer.Option(0.05, "--min-iou", help="斑块匹配最小重叠率"),
    area_tolerance: float = typer.Option(1.0, "--area-tolerance", help="稳定/扩张判定面积容差（m²）"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="统一面积与距离 CRS"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    request = _build(
        CompareRequest,
        baseline=baseline,
        current=current,
        output=output,
        max_distance_m=max_distance,
        min_iou=min_iou,
        area_tolerance_m2=area_tolerance,
        area_crs=area_crs,
    )
    try:
        result = execute(request).payload
        if json_output:
            _emit(result, True)
        else:
            console.print("[bold green]变化分析完成[/bold green]")
            for kind, values in result["results"].items():
                console.print(
                    f"{kind}: {values['change_counts']}，"
                    f"基期/现期 {values['baseline_count']}/{values['current_count']}"
                )
            console.print(f"成果: {Path(output) / 'changes.gpkg'}")
    except Exception as exc:
        _fail(f"变化分析失败: {exc}", json_output)


@app.command(name="summarize", help="按管理分区或网格汇总生态指标")
def summarize(
    source: str = typer.Argument(..., help="运行目录或 GIS 矢量成果"),
    output: str = typer.Option(..., "--output", "-o", help="统计成果目录"),
    zones: Optional[str] = typer.Option(None, "--zones", help="分区矢量（优先于网格）"),
    zone_id: Optional[str] = typer.Option(None, "--zone-id", help="分区唯一字段"),
    grid_size: Optional[float] = typer.Option(None, "--grid-size", help="规则网格边长（米）"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="统一面积 CRS"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    request = _build(
        SummarizeRequest,
        source=source,
        output=output,
        zones=zones,
        zone_id_field=zone_id,
        grid_size_m=grid_size,
        area_crs=area_crs,
    )
    try:
        result = execute(request).payload
        if json_output:
            _emit(result, True)
        else:
            console.print(f"[bold green]分区统计完成：{result['zone_count']} 个分区[/bold green]")
            console.print(f"成果: {Path(output) / 'zonal_statistics.gpkg'}")
    except Exception as exc:
        _fail(f"分区统计失败: {exc}", json_output)


@app.command(name="qc", help="成果完整性、几何与统计一致性检查")
def qc(
    source: str = typer.Argument(..., help="运行目录或 GIS 矢量成果"),
    output: Optional[str] = typer.Option(None, "--output", "-o", help="QC 报告目录"),
    confidence: float = typer.Option(0.25, "--confidence", help="低置信度复核阈值"),
    max_tree_area: float = typer.Option(10000.0, "--max-tree-area", help="异常树冠面积上限（m²）"),
    no_full: bool = typer.Option(False, "--no-full", help="只做基础检查，不生成复核图层"),
    strict: bool = typer.Option(False, "--strict", help="将 WARNING 也视为失败"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    request = _build(
        QcRequest,
        source=source,
        output=output,
        confidence_threshold=confidence,
        max_tree_area_m2=max_tree_area,
        full=not no_full,
        strict=strict,
    )
    result = execute(request)
    report = result.raw
    if json_output:
        _emit(result.payload, True)
    else:
        console.print(f"QC 状态: [bold]{report.status}[/bold]，报告: {report.report_path}")
        for issue in report.issues:
            console.print(
                f"[{'red' if issue.severity == 'ERROR' else 'yellow'}]{issue.severity}[/] "
                f"[{issue.code}] {issue.message}"
            )
    if not result.ok:
        raise typer.Exit(1)


@app.command(name="evaluate", help="基于人工真值的精度评估与阈值扫描")
def evaluate(
    predictions: str = typer.Argument(..., help="预测运行目录或 GIS 矢量"),
    ground_truth: str = typer.Argument(..., help="人工真值矢量"),
    output: str = typer.Option(..., "--output", "-o", help="评估成果目录"),
    kind: str = typer.Option("trees", "--kind", help="评估类型: trees / invasion"),
    confidence: float = typer.Option(0.0, "--confidence", help="置信度阈值"),
    min_area: float = typer.Option(0.0, "--min-area", help="米草最小面积阈值"),
    max_distance: float = typer.Option(10.0, "--max-distance", help="最大匹配距离（米）"),
    min_iou: float = typer.Option(0.05, "--min-iou", help="最小匹配 IoU"),
    confidence_sweep: Optional[str] = typer.Option(
        None, "--confidence-sweep", help="置信度扫描列表，如 0.1,0.25,0.5"
    ),
    area_sweep: Optional[str] = typer.Option(None, "--area-sweep", help="米草最小面积扫描列表"),
    area_crs: Optional[str] = typer.Option(None, "--area-crs", help="统一面积 CRS"),
    min_precision: Optional[float] = typer.Option(None, "--min-precision", help="Precision 门禁"),
    min_recall: Optional[float] = typer.Option(None, "--min-recall", help="Recall 门禁"),
    min_f1: Optional[float] = typer.Option(None, "--min-f1", help="F1 门禁"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    request = _build(
        EvaluateRequest,
        predictions=predictions,
        ground_truth=ground_truth,
        output=output,
        kind=kind,
        confidence_threshold=confidence,
        min_area_m2=min_area,
        max_distance_m=max_distance,
        min_iou=min_iou,
        confidence_sweep=_parse_floats(confidence_sweep),
        min_area_sweep=_parse_floats(area_sweep),
        area_crs=area_crs,
        min_precision=min_precision,
        min_recall=min_recall,
        min_f1=min_f1,
    )
    try:
        task_result = execute(request)
        result = task_result.payload
        if json_output:
            _emit(result, True)
        else:
            best = result["best"]
            console.print(
                f"[bold green]精度评估完成[/bold green]："
                f"P={best['precision']:.4f} R={best['recall']:.4f} F1={best['f1']:.4f}"
            )
            console.print(f"推荐阈值: conf={best['confidence_threshold']}, min_area={best['min_area_m2']}")
        if not task_result.ok:
            raise typer.Exit(1)
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(f"精度评估失败: {exc}", json_output)


@app.command(name="package", help="生成标准 GeoPackage 成果交付包")
def package(
    source: str = typer.Argument(..., help="运行目录或 GIS 矢量成果"),
    output: str = typer.Option(..., "--output", "-o", help="必须为空的交付目录"),
    create_zip: bool = typer.Option(False, "--zip", help="同时生成 ZIP 归档"),
    no_qc: bool = typer.Option(False, "--no-qc", help="跳过交付前 QC（不推荐）"),
    json_output: bool = typer.Option(False, "--json", help="输出 JSON"),
):
    request = _build(
        PackageRequest,
        source=source,
        output=output,
        create_zip=create_zip,
        run_quality_checks=not no_qc,
    )
    try:
        result = execute(request).payload
        if json_output:
            _emit(result, True)
        else:
            console.print(
                f"[bold green]交付包生成完成[/bold green]：{Path(output) / 'ecological_results.gpkg'}"
            )
            console.print(f"QC: {result['qc_status']}；文件数: {len(result['files'])}")
    except Exception as exc:
        _fail(f"成果打包失败: {exc}", json_output)


@app.command(name="info", help="巡检运行环境，并给出项目作业的就绪度建议")
def info():
    from rich.panel import Panel

    result = execute(InfoRequest())
    snapshot, assessment = result.raw
    console.print(f"\n[bold green]{__system_name__} ({__system_short__})[/bold green]")
    console.print(f"系统版本: v1.0\n")

    table = Table(title="当前环境巡检")
    table.add_column("检查项", style="cyan", no_wrap=True)
    table.add_column("当前状态", style="green")
    table.add_row(
        "运行平台", f"{snapshot.platform} · Python {snapshot.python_version} · {snapshot.cpu_count} 核 CPU"
    )
    memory = "未知"
    if snapshot.memory_total_gb is not None:
        memory = f"{snapshot.memory_total_gb:.1f} GB"
        if snapshot.memory_available_gb is not None:
            memory += f"（可用 {snapshot.memory_available_gb:.1f} GB）"
    table.add_row("系统内存", memory)
    if snapshot.gpu_name:
        table.add_row(
            "GPU 加速",
            f"{snapshot.gpu_name} · {snapshot.gpu_memory_gb:.1f} GB 显存 · "
            f"CUDA {snapshot.cuda_version or '-'}",
        )
    else:
        table.add_row("GPU 加速", "[yellow]未检测到可用 CUDA，使用 CPU[/yellow]")
    table.add_row("工作磁盘", f"可用 {snapshot.disk_free_gb:.1f} GB / 共 {snapshot.disk_total_gb:.1f} GB")
    table.add_row(
        "深度学习库",
        f"PyTorch {snapshot.dependencies['PyTorch']} · Ultralytics {snapshot.dependencies['Ultralytics']}",
    )
    table.add_row(
        "栅格/GIS 引擎",
        f"Rasterio {snapshot.dependencies['Rasterio']} · GDAL {snapshot.dependencies['GDAL']}",
    )
    table.add_row(
        "矢量/几何栈",
        f"GeoPandas {snapshot.dependencies['GeoPandas']} · Shapely {snapshot.dependencies['Shapely']}",
    )
    for model in snapshot.models:
        display_path = Path(model.path).name if model.path else "未配置"
        if model.exists:
            value = f"已就绪 {model.size_mb:.1f} MB · {display_path}"
        else:
            value = f"[red]未找到[/red] · {display_path}"
        table.add_row(model.label, value)
    console.print(table)

    status_style = {
        "ready": "bold green",
        "ready_with_advice": "bold yellow",
        "blocked": "bold red",
    }[assessment.level]
    status_icon = {"ready": "√", "ready_with_advice": "!", "blocked": "×"}[assessment.level]
    advice = Table.grid(padding=(0, 1))
    advice.add_column()
    advice.add_row(f"[{status_style}]{status_icon} {assessment.label}[/]")
    for suggestion in assessment.suggestions:
        advice.add_row(f"[dim]•[/dim] {suggestion}")
    console.print(
        Panel(
            advice,
            title="作业准备度",
            border_style={"ready": "green", "ready_with_advice": "yellow", "blocked": "red"}[
                assessment.level
            ],
        )
    )
    if assessment.level == "blocked":
        raise typer.Exit(1)


def main():
    app()


if __name__ == "__main__":
    main()
