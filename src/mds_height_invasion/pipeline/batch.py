"""具备断点恢复、失败重试与持久化任务账本的高通量批处理。"""

from __future__ import annotations

import datetime
import shutil
import time
from pathlib import Path
from typing import List, Optional

import pandas as pd

from ..analysis.quality import run_qc
from ..analysis.results import (
    BATCH_MANIFEST,
    RUN_MANIFEST,
    create_run_manifest,
    file_fingerprint,
    processing_fingerprint,
    read_json,
    save_run_manifest,
    write_json,
)
from ..config import MhiAppConfig
from ..contracts import RunSummary
from ..height import resolve_elevation_for_scene
from ..invasion.segmenter import SpartinaSegmenter
from ..log import get_logger
from ..progress import Reporter, ensure_reporter
from ..report.renderer import EcologicalReportRenderer
from .infer import run_single_inference

log = get_logger("pipeline_batch")


def _load_ledger(path: Path) -> dict | None:
    return read_json(path) if path.exists() else None


def _summary_from_task(task: dict) -> RunSummary | None:
    manifest = Path(task.get("run_manifest", ""))
    if not manifest.exists():
        return None
    payload = read_json(manifest).get("summary")
    return RunSummary(**payload) if payload else None


def _swap_prefix(value, old: str, new: str):
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_swap_prefix(item, old, new) for item in value]
    if isinstance(value, dict):
        return {key: _swap_prefix(item, old, new) for key, item in value.items()}
    return value


def run_batch_inference(
    input_dir: str | Path,
    output_dir: str | Path,
    config: MhiAppConfig,
    *,
    check_invasion: bool = False,
    invasion_weights: Optional[str | Path] = None,
    inv_scale: Optional[dict] = None,
    min_inv_area: Optional[float] = None,
    file_glob: str = "*.tif",
    export_format: str = "shp",
    generate_report: bool = True,
    run_id: Optional[str] = None,
    resume: bool = False,
    retry_failed: bool = False,
    force: bool = False,
    run_qc_enabled: bool = True,
    aoi: Optional[str | Path] = None,
    exclude_mask: Optional[str | Path] = None,
    valid_mask: Optional[str | Path] = None,
    area_crs: Optional[str] = None,
    dsm_dir: Optional[str | Path] = None,
    dem_dir: Optional[str | Path] = None,
    chm_dir: Optional[str | Path] = None,
    las_dir: Optional[str | Path] = None,
    reporter: Optional[Reporter] = None,
) -> List[RunSummary]:
    """逐景执行并原子记录成功；失败项不会破坏已完成成果。"""
    rep = ensure_reporter(reporter)
    rep.stage("扫描影像与校验批处理账本")
    if resume and retry_failed:
        raise ValueError("--resume 与 --retry-failed 不能同时使用")
    started = time.time()
    source_dir, output = Path(input_dir), Path(output_dir)
    if not source_dir.exists():
        raise FileNotFoundError(f"找不到输入目录: {source_dir}")
    images = sorted(path for path in source_dir.glob(file_glob) if path.is_file())
    if not images:
        images = sorted(path for path in source_dir.glob("*.tiff") if path.is_file())
    if not images:
        raise ValueError(f"目录中没有匹配 {file_glob} 的影像: {source_dir}")

    ledger_path = output / BATCH_MANIFEST
    ledger = _load_ledger(ledger_path)
    if output.exists() and any(output.iterdir()) and ledger is None and not force:
        raise FileExistsError("输出目录非空且无 batch.json；请使用 --resume/--retry-failed 或明确 --force")
    if (resume or retry_failed) and ledger is None:
        raise FileNotFoundError("未找到可恢复的 batch.json；请先执行新的批处理")
    if ledger is not None and not (resume or retry_failed or force):
        raise FileExistsError("输出目录已有批处理账本；请使用 --resume、--retry-failed 或 --force")
    output.mkdir(parents=True, exist_ok=True)

    batch_id = run_id or f"batch_{datetime.datetime.now():%Y%m%d_%H%M%S}"
    ledger = ledger or {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "config": config.model_dump(mode="json"),
        "tasks": [],
    }
    previous = {item["image"]: item for item in ledger.get("tasks", [])}
    tasks_by_image = {}
    detection_weights = Path(config.detection.weights) if config.detection.weights else None
    inv_weights_file = Path(invasion_weights or config.invasion.weights or "") if check_invasion else None
    weights_fingerprint = {
        "detection": file_fingerprint(detection_weights)
        if detection_weights and detection_weights.is_file()
        else str(detection_weights),
        "invasion": file_fingerprint(inv_weights_file)
        if inv_weights_file and inv_weights_file.is_file()
        else str(inv_weights_file),
    }
    for image in images:
        elev = resolve_elevation_for_scene(
            image, dsm_dir=dsm_dir, dem_dir=dem_dir, chm_dir=chm_dir, las_dir=las_dir
        )
        elev_fingerprint = {
            key: file_fingerprint(val) if val and Path(val).is_file() else None
            for key, val in elev.items()
        }
        fingerprint = processing_fingerprint(
            image,
            config,
            check_invasion=check_invasion,
            export_format=export_format,
            area_crs=area_crs,
            aoi=str(aoi),
            exclude_mask=str(exclude_mask),
            valid_mask=str(valid_mask),
            weights=weights_fingerprint,
            elevation=elev_fingerprint,
        )
        prior = previous.get(str(image.resolve())) or previous.get(str(image))
        status = prior.get("status") if prior else None
        artifact_ok = bool(prior and prior.get("run_manifest") and Path(prior["run_manifest"]).exists())
        should_run = (
            force
            or (not resume and not retry_failed)
            or (
                resume
                and (status != "succeeded" or prior.get("fingerprint") != fingerprint or not artifact_ok)
            )
            or (retry_failed and status == "failed")
        )
        tasks_by_image[image] = (fingerprint, prior, bool(should_run), status, elev)

    spartina_segmenter = None
    if check_invasion and any(item[2] for item in tasks_by_image.values()):
        rep.stage("加载米草分割模型")
        spartina_segmenter = SpartinaSegmenter(
            weights_path=invasion_weights or config.invasion.weights,
            min_patch_area_m2=(
                min_inv_area if min_inv_area is not None else config.invasion.min_patch_area_m2
            ),
            conf_threshold=config.invasion.conf_threshold,
            area_crs=area_crs,
            **(
                inv_scale
                or {
                    "tile_sizes": config.invasion.tile_sizes,
                    "tile_levels": None if config.invasion.tile_sizes else config.invasion.tile_levels,
                    "model_input_size": config.invasion.model_input_size,
                    "overlap_rate": config.invasion.overlap_rate,
                }
            ),
        )

    summaries: List[RunSummary] = []
    for index, image in enumerate(images, 1):
        rep.overall(index - 1, len(images), f"第 {index}/{len(images)} 景：{image.name}")
        fingerprint, prior, should_run, prior_status, elev = tasks_by_image[image]
        target = output / image.stem
        if not should_run:
            summary = _summary_from_task(prior) if prior and prior_status == "succeeded" else None
            if summary is not None:
                summaries.append(summary)
            continue
        log.info(">>> 正在处理第 [{}/{}] 景影像: '{}'", index, len(images), image.name)
        partial = output / f".{image.stem}.partial"
        if partial.exists():
            shutil.rmtree(partial)
        task = {
            "image": str(image.resolve()),
            "name": image.name,
            "output_dir": image.stem,
            "fingerprint": fingerprint,
            "status": "running",
            "attempts": int(prior.get("attempts", 0) if prior else 0) + 1,
            "started_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "elapsed_seconds": None,
            "error": None,
            "run_manifest": None,
            "qc_status": None,
        }
        ledger["tasks"] = [item for item in ledger.get("tasks", []) if Path(item["image"]).name != image.name]
        ledger["tasks"].append(task)
        write_json(ledger_path, ledger)
        task_started = time.time()
        try:
            summary = run_single_inference(
                image_path=image,
                output_dir=partial,
                config=config,
                dsm_path=elev.get("dsm_path"),
                dem_path=elev.get("dem_path"),
                chm_path=elev.get("chm_path"),
                las_path=elev.get("las_path"),
                export_format=export_format,
                run_id=f"{ledger['batch_id']}:{image.stem}",
                aoi=aoi,
                exclude_mask=exclude_mask,
                valid_mask=valid_mask,
                area_crs=area_crs,
                run_qc_enabled=False,
                reporter=rep,
            )
            if check_invasion and spartina_segmenter is not None:
                patches = spartina_segmenter.segment_image(
                    image,
                    partial,
                    export_format=export_format,
                    aoi=aoi,
                    exclude_mask=exclude_mask,
                    valid_mask=valid_mask,
                    reporter=rep,
                )
                summary.invasion_patch_count = len(patches)
                summary.invasion_total_area_hm2 = round(sum(patch.area_hm2 for patch in patches), 6)
                summary.invasion_ratio_percent = (
                    round(
                        summary.invasion_total_area_hm2 / summary.valid_area_hm2 * 100.0,
                        4,
                    )
                    if summary.valid_area_hm2
                    else 0.0
                )
                if spartina_segmenter.last_output:
                    summary.vector_paths["invasion_spartina"] = (
                        spartina_segmenter.last_output.final_vector_path
                    )
                    summary.vector_paths["invasion_manifest"] = spartina_segmenter.last_output.manifest_path
            if run_qc_enabled:
                rep.stage("单景成果质检")
                qc = run_qc(partial, full=False)
                summary.qc_status = qc.status
                if not qc.is_valid:
                    raise RuntimeError(f"成果 QC 未通过: {qc.report_path}")
            else:
                summary.qc_status = "skipped"
            # QC 新增的 qc 目录不纳入业务产物索引。
            artifacts = {"trees": [summary.vector_paths["vector"]], "tables": [summary.vector_paths["csv"]]}
            if "invasion_spartina" in summary.vector_paths:
                artifacts["invasion"] = [summary.vector_paths["invasion_spartina"]]
            if summary.vector_paths.get("invasion_manifest"):
                artifacts["metadata"] = [summary.vector_paths["invasion_manifest"]]
            manifest = create_run_manifest(
                output_dir=partial,
                operation="batch_scene",
                summary=summary,
                config=config,
                artifacts=artifacts,
                analysis_extent=summary.analysis_extent_path,
                processing={
                    "config": config.model_dump(mode="json"),
                    "area_crs": area_crs,
                    "fingerprint": fingerprint,
                },
                qc=qc.to_dict() if run_qc_enabled else {},
            )
            save_run_manifest(partial, manifest)
            if target.exists():
                shutil.rmtree(target)
            partial.replace(target)
            summary.vector_paths = {
                key: str(target / Path(value).relative_to(partial))
                for key, value in summary.vector_paths.items()
            }
            if summary.analysis_extent_path:
                summary.analysis_extent_path = str(
                    target / Path(summary.analysis_extent_path).relative_to(partial)
                )
            inv_manifest = summary.vector_paths.get("invasion_manifest")
            if inv_manifest:
                invasion_manifest = Path(inv_manifest)
                if invasion_manifest.exists():
                    write_json(
                        invasion_manifest,
                        _swap_prefix(read_json(invasion_manifest), str(partial), str(target)),
                    )
            if run_qc_enabled:
                qc.source = str(target)
                for field in ("report_path", "review_path"):
                    value = getattr(qc, field)
                    if value:
                        setattr(qc, field, str(target / Path(value).relative_to(partial)))
                manifest["qc"] = qc.to_dict()
                write_json(target / "qc" / "qc_report.json", qc.to_dict())
                qc_markdown = target / "qc" / "qc_report.md"
                if qc_markdown.exists():
                    qc_markdown.write_text(
                        qc_markdown.read_text(encoding="utf-8").replace(str(partial), str(target)),
                        encoding="utf-8",
                    )
            manifest["summary"] = summary.__dict__
            save_run_manifest(target, manifest)
            task.update(
                {
                    "status": "succeeded",
                    "elapsed_seconds": round(time.time() - task_started, 2),
                    "run_manifest": str(target / RUN_MANIFEST),
                    "qc_status": summary.qc_status,
                }
            )
            summaries.append(summary)
        except Exception as exc:
            log.exception("处理影像 '{}' 失败: {}", image.name, exc)
            task.update(
                {
                    "status": "failed",
                    "elapsed_seconds": round(time.time() - task_started, 2),
                    "error": str(exc),
                }
            )
            if partial.exists():
                shutil.rmtree(partial)
        ledger["tasks"] = [item for item in ledger["tasks"] if Path(item["image"]).name != image.name] + [
            task
        ]
        ledger["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        write_json(ledger_path, ledger)

    rep.overall(len(images), len(images), "全部影像已处理")
    rep.stage("汇总统计与报告")
    elapsed_all = round(time.time() - started, 2)
    if summaries:
        pd.DataFrame(
            [
                {
                    "image_name": item.image_name,
                    "coverage_area_hm2": item.coverage_area_hm2,
                    "valid_area_hm2": item.valid_area_hm2,
                    "tree_count": item.tree_count,
                    "tree_density_per_hm2": item.tree_density_per_hm2,
                    "mean_height_m": item.tree_height_summary.get("mean_height_m"),
                    "max_height_m": item.tree_height_summary.get("max_height_m"),
                    "avg_crown_area_m2": item.tree_crown_summary.get("avg_crown_area_m2"),
                    "canopy_cover_pct": item.tree_crown_summary.get("canopy_cover_percent"),
                    "invasion_patch_count": item.invasion_patch_count,
                    "invasion_total_area_hm2": item.invasion_total_area_hm2,
                    "invasion_ratio_pct": item.invasion_ratio_percent,
                    "qc_status": item.qc_status,
                    "elapsed_seconds": item.elapsed_seconds,
                }
                for item in summaries
            ]
        ).to_csv(output / "batch_summary.csv", index=False, encoding="utf-8-sig")
        if generate_report:
            EcologicalReportRenderer.render_markdown_report(
                summaries,
                output / "红树林监测与互花米草识别批量报告.md",
                elapsed_all,
                title="红树林监测与互花米草识别批量处理报告",
            )
            EcologicalReportRenderer.render_html_report(
                summaries,
                output / "红树林监测与互花米草识别批量报告.html",
                elapsed_all,
                title="红树林监测与互花米草识别批量处理报告",
            )
    failed = [task for task in ledger["tasks"] if task["status"] == "failed"]
    log.info(
        "批量任务结束: 成功={} 失败={} 总任务={} 耗时={:.2f}s",
        len(summaries),
        len(failed),
        len(images),
        elapsed_all,
    )
    return summaries
