"""单图推理任务编排（tasks 层）。

把 CLI 的 ``cmd_infer`` 里的所有业务流程提取至此，实现：
- CLI 层只做"参数解析 + 调本函数 + 格式化结果"
- 本函数可被单测、批处理、SDK 直接调用，不依赖 typer
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger as log

from .. import paths

if TYPE_CHECKING:
    pass

# 导出格式合法枚举（供 CLI 参数校验引用）
VALID_EXPORT_FORMATS: tuple[str, ...] = ("geojson", "shp", "gpkg", "csv")


def _run_invasion_infer_pipeline(
    image_path: str,
    *,
    run_id: str,
    settings,
    arch: str | None = None,
    phase_id: str | None = None,
    tract_id: str | None = None,
    tile_size: int | None = None,
    tile_levels: int | None = None,
    tile_sizes: str | None = None,
    overlap_rate: float | None = None,
    min_area_m2: float | None = None,
    invasion_species: str | None = None,
    conf_threshold: float | None = None,
    model_input_size: int | None = None,
    export_fmt: str | None = None,
    tiff_id: str | None = None,
) -> dict:
    """外来入侵物种（互花米草等）多尺度实例分割推理流水线。"""
    from ..cancellation import check_cancelled
    from ..db import reader, writer
    from ..geo import compute_tract_geometry
    from ..invasion.segmenter import (
        DEFAULT_INVASION_SPECIES,
        DEFAULT_TILE_LEVELS,
        SpartinaSegmenter,
        read_raster_metadata,
        resolve_tile_sizes,
    )
    from ..utils.input_inspect import extract_image_phase_id

    t0 = time.time()
    check_cancelled(run_id)
    db_url = settings.get("url", None)

    resolved_export_fmt = export_fmt or settings.get("export.default_format") or "geojson"
    resolved_export_fmt = str(resolved_export_fmt).lower().strip()
    if resolved_export_fmt not in VALID_EXPORT_FORMATS:
        resolved_export_fmt = "geojson"

    default_phase_id, _ = extract_image_phase_id(image_path)
    final_phase_id = phase_id or default_phase_id or "00000000"
    final_tract_id = writer.normalize_invasion_tract_id(tract_id, image_path)

    meta = read_raster_metadata(image_path)
    geo = compute_tract_geometry(
        image_path,
        meta.width,
        meta.height,
        transform=meta.transform,
        crs=meta.crs,
    ) or {}

    registered_tract_id = writer.ensure_tract(
        phase_id=final_phase_id,
        tract_id=final_tract_id,
        url=db_url,
        pixel_w=geo.get("pixel_w") or meta.width,
        pixel_h=geo.get("pixel_h") or meta.height,
        gsd=geo.get("gsd") or meta.gsd_x_m,
        geo_area=geo.get("geo_area") or (meta.coverage_area_hm2 * 10000.0),
        area_unit=geo.get("area_unit"),
        crs_epsg=geo.get("crs_epsg"),
        crs_wkt=geo.get("crs_wkt"),
        image_path=image_path,
        tiff_id=tiff_id,
    )

    # 解析互斥的多尺度参数：若调用方未显式传入任一尺度参数，则读取配置或默认 3 层 (2048, 4096, 8192)
    eff_tile_levels = tile_levels
    eff_tile_sizes = tile_sizes
    eff_tile_size = tile_size
    if eff_tile_levels is None and not eff_tile_sizes and eff_tile_size is None:
        cfg_sizes = settings.get("invasion.tile_sizes", None)
        cfg_size = settings.get("invasion.tile_size", None)
        cfg_levels = settings.get("invasion.tile_levels", DEFAULT_TILE_LEVELS)
        if cfg_sizes:
            eff_tile_sizes = cfg_sizes
        elif cfg_size:
            eff_tile_size = int(cfg_size)
        else:
            eff_tile_levels = int(cfg_levels or DEFAULT_TILE_LEVELS)

    resolved_sizes = resolve_tile_sizes(
        tile_levels=eff_tile_levels,
        tile_sizes=eff_tile_sizes,
        tile_size=eff_tile_size,
    )
    eff_overlap = (
        float(overlap_rate)
        if overlap_rate is not None
        else float(settings.get("invasion.overlap_rate", 0.15))
    )
    eff_min_area = (
        float(min_area_m2)
        if min_area_m2 is not None
        else float(settings.get("invasion.min_patch_area_m2", 10.0))
    )
    eff_conf = (
        float(conf_threshold)
        if conf_threshold is not None
        else float(settings.get("invasion.conf_threshold", 0.30))
    )
    eff_model_input = (
        int(model_input_size)
        if model_input_size is not None
        else int(settings.get("invasion.model_input_size", 1024))
    )
    eff_species = (
        invasion_species
        or settings.get("invasion.species")
        or DEFAULT_INVASION_SPECIES
    )
    weights_cfg = settings.get("invasion.weights", ".4estDS/models/m08-spartina-yolo26l-seg.pt")
    use_mock = (arch or "").lower() == "mock"

    if run_id:
        try:
            writer.update_run_metrics(
                run_id,
                {
                    "task_type": "invasion",
                    "species": eff_species,
                    "image_width": meta.width,
                    "image_height": meta.height,
                    "tile_size": resolved_sizes[0],
                    "tile_sizes": list(resolved_sizes),
                    "tile_levels": len(resolved_sizes),
                    "model_input": eff_model_input,
                    "overlap_rate": eff_overlap,
                    "min_area_m2": eff_min_area,
                    "tract_id": registered_tract_id,
                    "phase_id": final_phase_id,
                },
                url=db_url,
            )
        except Exception:
            pass

    # 读取地块有效边界（若存在自定义有效区域则用于裁剪）
    effective_wgs84_geom = None
    try:
        tract_info = reader.get_tract(registered_tract_id, url=db_url)
        raw_eff = (tract_info or {}).get("effective_geom") or (tract_info or {}).get("boundary_geom")
        if raw_eff and isinstance(raw_eff, str):
            from shapely.wkt import loads as load_wkt

            effective_wgs84_geom = load_wkt(raw_eff)
    except Exception:
        effective_wgs84_geom = None

    segmenter = SpartinaSegmenter(
        weights_path=weights_cfg,
        tile_levels=eff_tile_levels,
        tile_sizes=eff_tile_sizes,
        tile_size=eff_tile_size,
        overlap_rate=eff_overlap,
        min_patch_area_m2=eff_min_area,
        conf_threshold=eff_conf,
        device=settings.get("invasion.device", settings.get("detect.device", None)),
        model_input_size=eff_model_input,
        species=eff_species,
        use_mock=use_mock,
    )

    out_dir = paths.outputs_infer_dir() / "invasion" / f"{registered_tract_id}_{final_phase_id}_{run_id}"

    def _on_progress(done_win: int, total_win: int, stage_msg: str) -> None:
        if not run_id:
            return
        try:
            writer.update_run_metrics(
                run_id,
                {
                    "tiles_total": total_win,
                    "tiles_processed": done_win,
                    "stage_detail": stage_msg,
                },
                url=db_url,
            )
        except Exception:
            pass

    patches = segmenter.segment_image(
        image_path,
        out_dir,
        export_format=resolved_export_fmt,
        effective_wgs84_geom=effective_wgs84_geom,
        run_id=run_id,
        progress_cb=_on_progress,
    )

    written = writer.write_invasion_patches(
        registered_tract_id,
        run_id,
        patches,
        url=db_url,
        slice_size=resolved_sizes[0],
        image_path=image_path,
        phase_id=final_phase_id,
        tiff_id=tiff_id,
    )

    artifacts = segmenter.last_artifacts
    total_area_hm2 = round(sum(p.area_hm2 for p in patches), 6)
    valid_area_hm2 = artifacts.valid_area_hm2 if artifacts else round(meta.coverage_area_hm2, 6)
    invasion_ratio = artifacts.invasion_ratio_percent if artifacts else 0.0
    total_windows = sum(item.get("window_count", 0) for item in (artifacts.planned_levels if artifacts else []))
    export_path = artifacts.final_vector_path if artifacts else None

    dur = time.time() - t0
    metrics = {
        "task_type": "invasion",
        "species": eff_species,
        "image_width": meta.width,
        "image_height": meta.height,
        "tile_size": resolved_sizes[0],
        "tile_sizes": list(resolved_sizes),
        "tile_levels": len(resolved_sizes),
        "model_input": eff_model_input,
        "overlap_rate": eff_overlap,
        "min_area_m2": eff_min_area,
        "tiles_total": total_windows,
        "tiles_processed": total_windows,
        "tiles_skipped_empty": 0,
        "raw_count": len(patches),
        "fused_count": written,
        "observations_written": written,
        "invasion_patch_count": written,
        "invasion_total_area_hm2": total_area_hm2,
        "invasion_valid_area_hm2": valid_area_hm2,
        "invasion_ratio_percent": invasion_ratio,
        "tract_id": registered_tract_id,
        "phase_id": final_phase_id,
        "export_fmt": resolved_export_fmt,
        "export_path": export_path,
    }
    writer.finish_run_log(run_id, "succeeded", url=db_url, metrics=metrics, duration_s=dur)

    return {
        **metrics,
        "tract_id": registered_tract_id,
        "run_id": run_id,
        "duration_s": dur,
        "report_path": artifacts.manifest_path if artifacts else None,
        "export_path": export_path,
        "vis_path": None,
    }


def run_infer_pipeline(
    image_path: str,
    *,
    run_id: str,
    settings,
    arch: str | None = None,
    task_type: str | None = "fast",
    phase_id: str | None = None,
    tract_id: str | None = None,
    tile_size: int | None = None,
    tile_levels: int | None = None,
    tile_sizes: str | None = None,
    overlap_rate: float | None = None,
    min_area_m2: float | None = None,
    invasion_species: str | None = None,
    conf_threshold: float | None = None,
    model_input_size: int | None = None,
    chm: str | None = None,
    dsm: str | None = None,
    dem: str | None = None,
    las: str | None = None,
    las_grid_size: float | None = None,
    dem_default: float | None = None,
    draw_box: bool | None = None,
    export_fmt: str | None = None,
    detector=None,
    tiff_id: str | None = None,
) -> dict:
    """单图推理完整流水线。

    按顺序执行：
    1. 初始化检测器
    2. 影像推理（自动路由 物理切片/动态COG/直推模式）
    3. GIS 投影与地块登记
    4. 多源高程融合树高标注（可选）
    5. 观测数据入库
    6. 可视化绘图（可选）
    7. 推理报告生成
    8. 切片目录清理（keep_tiles=False 时）
    9. GIS 图层导出（export_fmt 指定时）

    Returns:
        metrics dict：{tiles_total, tiles_processed, tiles_skipped_empty,
                       raw_count, fused_count, observations_written,
                       tract_id, run_id, report_path, export_path}
    Raises:
        任何未被捕获的异常会冒泡到调用方（CLI / 单测）处理。
    """
    from ..db import writer
    from ..detect import get_detector
    from ..cancellation import check_cancelled

    if (task_type or "").lower() == "invasion":
        return _run_invasion_infer_pipeline(
            image_path,
            run_id=run_id,
            settings=settings,
            arch=arch,
            phase_id=phase_id,
            tract_id=tract_id,
            tile_size=tile_size,
            tile_levels=tile_levels,
            tile_sizes=tile_sizes,
            overlap_rate=overlap_rate,
            min_area_m2=min_area_m2,
            invasion_species=invasion_species,
            conf_threshold=conf_threshold,
            model_input_size=model_input_size,
            export_fmt=export_fmt,
            tiff_id=tiff_id,
        )

    arch_val = arch or settings.get("detect.arch", "ultralytics")
    db_url = settings.get("url", None)

    # 导出格式：显式参数 > 配置文件 default_format > None（不导出）
    resolved_export_fmt = export_fmt or settings.get("export.default_format") or None
    if resolved_export_fmt:
        resolved_export_fmt = resolved_export_fmt.lower().strip()
        if resolved_export_fmt not in VALID_EXPORT_FORMATS:
            raise ValueError(
                f"不支持的导出格式 '{resolved_export_fmt}'，可选: {', '.join(VALID_EXPORT_FORMATS)}"
            )

    # ── 1. 初始化检测器 ────────────────────────────────────────────────────────
    if detector is None:
        det_weights = (
            settings.get(f"detect.models.{arch_val}.det_weights")
            or settings.get(f"detect.models.{arch_val}.weights")
            or settings.get("detect.weights")
        )
        detector = get_detector(
            arch_val,
            weights=det_weights,
            conf=float(settings.get("detect.conf_threshold", 0.25)),
            iou=float(settings.get("detect.iou_threshold", 0.6)),
            imgsz=int(settings.get("detect.model_input", settings.get("model_input", 1024))),
            device=settings.get("detect.device", settings.get("device", None)),
            verbose=settings.get("detect.verbose", False),
        )

    # ── 2. 核心推理 ────────────────────────────────────────────────────────────
    check_cancelled(run_id)
    t0 = time.time()
    from ..preprocess import prepare_inference_image
    from ..engine import InferenceConfig, run_inference
    from ..engine.sources import RasterImageSource, InMemorySource, TiledDirectorySource
    from PIL import Image
    import numpy as np

    # 2.1 委托预处理模块执行所有前置逻辑 (读尺寸、检查COG、自适应寻优、静态切片落盘)
    slice_action = settings.get("preprocess.action", "dynamic")
    seed_window_size = int(settings.get("preprocess.scope.seed_window_size", 2560))
    prep = prepare_inference_image(
        image_path=image_path,
        slice_action=slice_action,
        seed_window_size=seed_window_size,
        tile_size=tile_size,
        overlap_rate=overlap_rate,
        settings=settings,
        run_id=run_id,
        detector=detector,
    )
    check_cancelled(run_id)
    
    width = prep["width"]
    height = prep["height"]
    mode = prep["mode"]
    tiles_dir = prep["tiles_dir"]
    image_path = prep["image_path"]

    from ..utils.input_inspect import extract_image_phase_id
    from ..geo.admin import default_tract_id

    default_phase_id, _ = extract_image_phase_id(image_path)
    final_phase_id = phase_id or default_phase_id or "00000000"
    final_tract_id = tract_id or default_tract_id(image_path)

    # 2.2 构造显式 InferenceConfig 超参数配置，注入自标定（SCOPE）的最优参数
    config = InferenceConfig.from_settings(
        settings,
        tile_size=prep["tile_size"],
        overlap_rate=prep["overlap_rate"],
    )

    model_input = int(getattr(detector, "imgsz", 0) or getattr(detector, "model_input", 0) or settings.get("detect.model_input", 1024))
    if run_id:
        try:
            writer.update_run_metrics(
                run_id,
                {
                    "image_width": width,
                    "image_height": height,
                    "tile_size": prep["tile_size"],
                    "model_input": model_input,
                    "overlap_rate": prep["overlap_rate"],
                    "tract_id": final_tract_id,
                    "phase_id": final_phase_id,
                },
                url=db_url,
            )
        except Exception:
            pass

    # 2.3 路由并初始化对应的影像源适配器 (ImageSource)
    if mode == "physical_slice":
        log.info("【推理模式路由】-->「已落盘切片推理模式」")
        source = TiledDirectorySource(tiles_dir, width, height)
    elif mode == "on_the_fly":
        log.info("【推理模式路由】-->「COG 动态滑窗推理模式」")
        source = RasterImageSource(image_path)
    else:
        log.info("【推理模式路由】-->「整图直接推理模式」")
        with Image.open(image_path) as img:
            pixels = np.asarray(img.convert("RGB"))
        source = InMemorySource(pixels)

    transform_obj = getattr(source, "transform", None)
    crs_obj = getattr(source, "crs", None)
    if (transform_obj is None or crs_obj is None) and image_path.lower().endswith((".tif", ".tiff")):
        try:
            import rasterio

            with rasterio.open(image_path) as raster:
                transform_obj = raster.transform
                crs_obj = raster.crs
        except Exception:
            pass

    try:
        window_filter = None
        if transform_obj is not None and crs_obj is not None:
            from ..effective_area.windows import load_effective_window_filter

            window_filter = load_effective_window_filter(
                db_url=db_url,
                tract_ref=final_tract_id,
                phase_id=final_phase_id,
                tiff_id=None,
                image_path=image_path,
                raster_crs=crs_obj,
                geotransform=transform_obj,
                cache_size=int(settings.get("effective_area.mask_cache_size", 32)),
            )
        result = run_inference(
            source,
            detector,
            config,
            run_id=run_id,
            db_url=db_url,
            window_filter=window_filter,
        )
    finally:
        source.close()

    check_cancelled(run_id)

    # 2.4 记录切片缓存位置，供后续同图复用。
    if mode == "physical_slice" and tiles_dir:
        try:
            rel_tiles_dir = str(Path(tiles_dir).relative_to(paths.home_dir()))
        except Exception:
            rel_tiles_dir = str(tiles_dir)
        result.meta["tiles_dir"] = rel_tiles_dir

    # 2.5 树种精检分支：对 TREE 标签单木进行细粒度 7 分类（秋茄、红海榄、桐花树等）
    species_distribution: dict[str, int] = {}
    if (task_type or "fast").lower() in ("fine", "species_fine", "tree_fine"):
        log.info("【精检分支激活】开始执行细粒度树种分类 (YOLO 7cls)...")
        from ..detect.classifier import refine_species_with_classifier

        species_distribution = refine_species_with_classifier(
            result.detections,
            image_path=image_path,
            settings=settings,
        )

    # ── 3. GIS 投影 & 地块登记 ─────────────────────────────────────────────────
    from ..geo import compute_tract_geometry
    geo = compute_tract_geometry(
        image_path, result.meta.get("width"), result.meta.get("height"),
        transform=transform_obj, crs=crs_obj,
    ) or {}
    if not geo:
        log.warning(
            "输入图像未包含地理空间元数据，地理面积/林木密度等指标在报告和 DB 中将缺失。"
        )

    tract_id = writer.ensure_tract(
        phase_id=final_phase_id,
        tract_id=final_tract_id,
        pixel_w=geo.get("pixel_w") or result.meta.get("width"),
        pixel_h=geo.get("pixel_h") or result.meta.get("height"),
        gsd=geo.get("gsd"),
        geo_area=geo.get("geo_area"),
        area_unit=geo.get("area_unit"),
        crs_epsg=geo.get("crs_epsg"),
        crs_wkt=geo.get("crs_wkt"),
        image_path=image_path,
        tiff_id=tiff_id,
    )

    # ── 4. 高程融合树高（可选）────────────────────────────────────────────────
    if chm or dsm or las:
        from ..fusion import build_chm_sampler
        from ..geo import resolve_geo
        rgb_geo = resolve_geo(image_path, transform=transform_obj, crs=crs_obj)
        
        find_real_canopy_val = settings.get("fusion.find_real_canopy", True)
        if isinstance(find_real_canopy_val, str):
            find_real_canopy_val = find_real_canopy_val.lower() == "true"
        max_valid_height_val = float(settings.get("fusion.max_valid_height", 8.0))

        sampler = build_chm_sampler(
            chm_path=chm, dsm_path=dsm, dem_path=dem, las_path=las,
            las_grid_size=las_grid_size or float(settings.get("fusion.las_grid_size", settings.get("las_grid_size", 0.05))),
            dem_default_value=dem_default if dem_default is not None else float(settings.get("fusion.dem_default", settings.get("dem_default", 0.0))),
            rgb_geo=rgb_geo,
            stat=str(settings.get("fusion.height_stat", settings.get("height_stat", "max"))),
            volume_method=str(settings.get("fusion.volume_method", settings.get("volume_method", "cbh"))),
            cbh_factor=float(settings.get("fusion.cbh_factor", settings.get("cbh_factor", 0.3))),
            voxel_size=float(settings.get("fusion.voxel_size", settings.get("voxel_size", 0.2))),
            chm_threshold=float(settings.get("fusion.chm_threshold", 0.1)),
            find_real_canopy=find_real_canopy_val,
            max_valid_height=max_valid_height_val,
        )
        if sampler is not None:
            sampler.annotate(result.detections)
            for _stype, _path in (("chm", chm), ("dsm", dsm), ("dem", dem), ("las", las)):
                if _path:
                    writer.register_source(
                        tract_id,
                        _stype,
                        _path,
                        phase_id=final_phase_id,
                    )

        # 触发多源融合成果可视化输出至 multisource/ 目录
        if dsm or las:
            multisource_dir = paths.outputs_infer_dir() / "multisource"
            multisource_dir.mkdir(parents=True, exist_ok=True)
            chm_threshold_val = float(settings.get("fusion.chm_threshold", 0.1))
            if las:
                from ..utils.draw_las import draw_las_main
                log.info("触发多源融合绘图：开始为点云生成三维及格网可视化图件...")
                try:
                    draw_las_main(
                        las_path=las,
                        image_path=image_path,
                        dem=dem,
                        profile_width=0.5,
                        threshold=chm_threshold_val,
                        out_dir=multisource_dir,
                        max_valid_height=max_valid_height_val,
                    )
                except Exception as e:
                    log.warning("多源融合点云绘图失败: {}", e)
            elif dsm:
                from ..utils.draw_dsm import draw_dsm_main
                log.info("触发多源融合绘图：开始为 DSM 生成高程及等高线可视化图件...")
                try:
                    draw_dsm_main(
                        image_path=image_path,
                        dsm_path=dsm,
                        dem=dem,
                        mode="both",
                        threshold=chm_threshold_val,
                        out_dir=multisource_dir,
                        max_valid_height=max_valid_height_val,
                    )
                except Exception as e:
                    log.warning("多源融合 DSM 绘图失败: {}", e)

    # ── 5. 观测入库 ────────────────────────────────────────────────────────────
    written = writer.write_observations(
        tract_id, run_id, result.detections,
        slice_size=result.meta.get("tile_size"),
        image_path=image_path, transform=transform_obj, crs=crs_obj,
        phase_id=final_phase_id,
        tiff_id=tiff_id,
    )

    # ── 6. 可视化绘图（可选）──────────────────────────────────────────────────
    vis_path: str | None = None
    do_draw = draw_box if draw_box is not None else settings.get("postprocess.draw_box", False)
    if do_draw:
        from ..export.visualize import draw_detections_on_image
        vis_out = paths.outputs_infer_dir() / f"{Path(image_path).stem}_detected.jpg"
        if draw_detections_on_image(image_path, result.detections, output_path=vis_out, max_draw_size=5000):
            vis_path = str(vis_out)
            log.info("给原图绘制检测框: {}", vis_path)

    # ── 7. 运行指标 & run_log 终态 ─────────────────────────────────────────────
    dur = time.time() - t0
    metrics = {
        "image_width": width,
        "image_height": height,
        "tile_size": prep.get("tile_size"),
        "model_input": model_input,
        "overlap_rate": prep.get("overlap_rate"),
        "tiles_total": result.tiles_total,
        "tiles_processed": result.tiles_processed,
        "tiles_skipped_empty": result.tiles_skipped_empty,
        "raw_count": result.raw_count,
        "fused_count": result.fused_count,
        "observations_written": written,
        "tract_id": tract_id,
        "phase_id": final_phase_id,
        "export_fmt": resolved_export_fmt,
        "task_type": task_type or "fast",
    }
    if species_distribution:
        metrics["species_distribution"] = species_distribution
    if window_filter is not None:
        metrics["effective_area_hm2"] = window_filter.effective_area_hm2
        metrics["effective_area_cache_key"] = list(window_filter.cache_key or ())
    if prep.get("cog_conversion"):
        metrics["cog_conversion"] = prep["cog_conversion"]
    writer.finish_run_log(run_id, "succeeded", metrics=metrics, duration_s=dur)

    # ── 8. 推理报告（自动生成，失败不阻断）────────────────────────────────────
    report_path: str | None = None
    try:
        from ..report import generate_report
        report_fmt = settings.get("report.format", "md")
        with_charts = settings.get("report.with_charts", True)
        rep = generate_report(
            tract_id=tract_id, run_id=run_id, fmt=report_fmt,
            out_dir=paths.outputs_infer_dir(), db_url=db_url,
            with_charts=with_charts,
            vis_path=vis_path,
        )
        report_path = rep["out_path"]
    except Exception as e:
        log.warning("自动生成报告失败: {}", e)

    # ── 9. 切片目录清理（keep_tiles=False 时删除全部文件，保留空目录）─────────
    tiles_dir = result.meta.get("tiles_dir")
    if not settings.get("postprocess.keep_tiles", True) and tiles_dir:
        _purge_tile_files(Path(tiles_dir))

    # ── 10. GIS 图层导出（指定格式时触发）────────────────────────────────────
    export_path: str | None = None
    if resolved_export_fmt:
        try:
            from ..export import export_tract_to_file
            exp = export_tract_to_file(
                tract_id=tract_id, run_id=run_id, fmt=resolved_export_fmt,
                out_path=paths.outputs_infer_dir() / "vectors_bbox", db_url=db_url,
                crs_epsg=geo.get("crs_epsg"),
                crs_wkt=geo.get("crs_wkt"),
            )
            if not isinstance(exp, dict):
                raise TypeError(f"export_tract_to_file 返回了非预期类型 {type(exp).__name__}，期望 dict")
            export_path = exp["out_path"]
            if exp.get("fallback"):
                log.warning("导出降级: {}", exp["fallback"])
        except Exception as e:
            log.warning("GIS 导出失败（不影响推理结果）: {}", e)

    return {
        **metrics,
        "tract_id": tract_id,
        "run_id": run_id,
        "duration_s": dur,
        "report_path": report_path,
        "export_path": export_path,
        "vis_path": vis_path,
    }


def _purge_tile_files(td: Path) -> None:
    """删除切片目录下的全部内容，保留空目录（rmtree + mkdir，单次系统调用）。"""
    if not td.is_dir():
        return
    import shutil
    n = sum(1 for _ in td.iterdir())  # 统计删除数（仅用于日志）
    shutil.rmtree(td)
    td.mkdir()
    log.info("切片目录已清空（keep_tiles=False）: {} 项已删除，空目录保留。", n)
