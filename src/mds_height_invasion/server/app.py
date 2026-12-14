"""mds-HI FastAPI HTTP & SSE 服务端应用."""

from __future__ import annotations

import asyncio
import json
import platform
import shutil
import tempfile
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import psutil
import rasterio
import torch
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from .. import __system_name__, __system_short__, __version__
from ..analysis.results import BATCH_MANIFEST, RUN_MANIFEST, discover_result_dirs, read_json
from ..config import load_config
from ..contracts import RunSummary
from ..export.package import package_results
from ..height import check_elevation_overlap, resolve_elevation_for_scene
from ..log import get_logger
from ..pipeline.preflight import inspect_image
from ..report.renderer import EcologicalReportRenderer
from ..service.paths import sanitize_name
from ..service.presets import operation_label
from ..service.requests import AssessRequest, BatchRequest, InferRequest, InvasionRequest
from ..service.tasks import TaskDir, TaskRecord
from ..service.tuning import resolve_weights
from ..utils.raster_io import read_raster_metadata
from .job_queue import ServerJobQueue
from .raster import RasterPreviewService
from .schemas import IssueItem, PreflightRequest, PreflightResponse, TaskCreateRequest, TaskResumeRequest
from .settings import ServerSettings, get_data_root, resolve_allowed_path

log = get_logger("server_app")

_ALLOWED_UPLOAD_EXTS = {
    ".tif", ".tiff", ".las", ".laz", ".geojson", ".json", ".shp", ".dbf", ".shx", ".prj", ".cpg", ".gpkg",
}
_RASTER_EXTS = {".tif", ".tiff"}
_LAS_EXTS = {".las", ".laz"}
_VECTOR_EXTS = {".geojson", ".json", ".shp", ".gpkg"}


def _file_kind(path: Path) -> str:
    suf = path.suffix.lower()
    if suf in _RASTER_EXTS:
        return "raster"
    if suf in _LAS_EXTS:
        return "las"
    if suf in _VECTOR_EXTS:
        return "vector"
    return "other"


def _http_for_path_error(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def _resolve_opt_path(raw: Optional[str], settings: ServerSettings, *, must_exist: bool = True) -> Optional[str]:
    if not raw:
        return None
    try:
        return str(resolve_allowed_path(raw, settings, must_exist=must_exist, allow_workspace=True))
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise _http_for_path_error(exc) from exc


def _content_disposition(filename: str) -> dict[str, str]:
    sanitized = sanitize_name(filename, fallback="download")
    ascii_chars = "".join(ch if (ch.isascii() and ch.isalnum() or ch in "._- ") else "_" for ch in sanitized).strip(" ._")
    if not ascii_chars:
        ext = Path(filename).suffix
        ascii_chars = f"download{ext if ext.isascii() else ''}"
    encoded = quote(filename)
    return {"Content-Disposition": f'attachment; filename="{ascii_chars}"; filename*=UTF-8\'\'{encoded}'}


def _scene_summaries_from_record(record: TaskRecord, task_dir: Optional[TaskDir] = None) -> list[dict[str, Any]]:
    payload = (record.result or {}).get("payload") or {}
    if not payload and task_dir is not None:
        full_result = task_dir.read_result() or {}
        payload = full_result.get("payload") or {}
    if record.operation == "batch":
        return list(payload.get("summaries") or [])
    if payload:
        return [payload]
    return []


def _serialize_task(queue: ServerJobQueue, record: TaskRecord) -> dict[str, Any]:
    data = queue.safe_record_payload(record)
    data["operation_label"] = operation_label(record.operation)
    data["queue_position"] = queue.queue_position(record.task_id)
    live = queue.progress_snapshot(record.task_id)
    if record.is_active:
        data["progress"] = live.get("progress", 0)
        data["stage"] = live.get("stage", "排队等待中" if record.state == "queued" else "正在运行")
    elif record.state == "succeeded":
        data["progress"] = 100
        data["stage"] = "已完成"
    else:
        data["progress"] = live.get("progress", 0)
        data["stage"] = record.state_label
    return data


def _resolve_scene_dir(task: TaskDir, record: TaskRecord, scene: Optional[str]) -> tuple[Path, list[dict[str, Any]], Optional[dict[str, Any]]]:
    """解析单景目录或批次选定子景目录."""
    output_dir = task.output_dir
    if record.operation != "batch":
        return output_dir, [], None

    batch_file = output_dir / BATCH_MANIFEST
    scenes: list[dict[str, Any]] = []
    ledger: Optional[dict[str, Any]] = None
    if batch_file.is_file():
        ledger = read_json(batch_file)
        by_stem: dict[str, dict[str, Any]] = {}
        for item in ledger.get("tasks") or []:
            stem = item.get("output_dir") or Path(item.get("name", "")).stem
            by_stem[stem] = {
                "stem": stem,
                "name": item.get("name") or stem,
                "status": item.get("status"),
                "qc_status": item.get("qc_status"),
                "elapsed_seconds": item.get("elapsed_seconds"),
            }
        scenes = list(by_stem.values())

    if scene:
        if "/" in scene or "\\" in scene or ".." in scene:
            raise HTTPException(status_code=400, detail="非法的子景名称")
        candidate = output_dir / scene
        if not candidate.is_dir():
            raise HTTPException(status_code=404, detail=f"找不到批处理子景: {scene}")
        return candidate, scenes, ledger

    for item in scenes:
        if item.get("status") == "succeeded" and (output_dir / item["stem"]).is_dir():
            return output_dir / item["stem"], scenes, ledger
    return output_dir, scenes, ledger


def _load_run_summaries(target_dir: Path, record: TaskRecord) -> list[RunSummary]:
    summaries: list[RunSummary] = []
    for root in discover_result_dirs(target_dir):
        manifest_path = root / RUN_MANIFEST
        if not manifest_path.is_file():
            continue
        summary_dict = read_json(manifest_path).get("summary") or {}
        if summary_dict:
            valid_fields = {f.name for f in RunSummary.__dataclass_fields__.values()}
            filtered = {k: v for k, v in summary_dict.items() if k in valid_fields}
            summaries.append(RunSummary(**filtered))
    if summaries:
        return summaries
    for s in _scene_summaries_from_record(record):
        valid_fields = {f.name for f in RunSummary.__dataclass_fields__.values()}
        filtered = {k: v for k, v in s.items() if k in valid_fields}
        if filtered:
            summaries.append(RunSummary(**filtered))
    return summaries


def create_app(settings: Optional[ServerSettings] = None) -> FastAPI:
    cfg_settings = settings or ServerSettings.from_env()
    queue = ServerJobQueue(cfg_settings)
    raster = RasterPreviewService(cfg_settings.cache_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await queue.start()
        try:
            yield
        finally:
            await queue.stop()

    app = FastAPI(
        title=f"{__system_name__} API",
        description=f"{__system_short__} 服务端接口",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = cfg_settings
    app.state.queue = queue
    app.state.raster = raster

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage(str(cfg_settings.workspace_dir))
        cuda_ok = bool(torch.cuda.is_available())
        gpu_name = torch.cuda.get_device_name(0) if cuda_ok else "CPU 模式 (未检测到 CUDA GPU)"
        gpu_mem_gb = round(torch.cuda.get_device_properties(0).total_memory / (1024 ** 3), 1) if cuda_ok else 0.0

        app_cfg = load_config()
        model_dir_str = str(cfg_settings.model_dir) if cfg_settings.model_dir else None
        det_w = resolve_weights(app_cfg.detection.weights, model_dir_str)
        inv_w = resolve_weights(app_cfg.invasion.weights, model_dir_str)

        records = queue.list_records()
        running_cnt = sum(1 for r in records if r.state == "running")
        queued_cnt = sum(1 for r in records if r.state == "queued")

        return {
            "status": "ok",
            "system_name": __system_name__,
            "system_short": __system_short__,
            "version": __version__,
            "platform": platform.system(),
            "cuda_available": cuda_ok,
            "gpu_name": gpu_name,
            "gpu_memory_gb": gpu_mem_gb,
            "cpu_cores": psutil.cpu_count(logical=True) or 4,
            "memory_total_gb": round(mem.total / (1024 ** 3), 1),
            "memory_available_gb": round(mem.available / (1024 ** 3), 1),
            "disk_free_gb": round(disk.free / (1024 ** 3), 1),
            "models": {
                "detection_ready": bool(det_w and Path(det_w).is_file()),
                "invasion_ready": bool(inv_w and Path(inv_w).is_file()),
                "model_dir": model_dir_str or "",
            },
            "data_roots": [
                {"id": r.id, "label": r.label, "path": str(r.path), "exists": r.path.is_dir()}
                for r in cfg_settings.data_roots
            ],
            "upload_warn_mb": cfg_settings.upload_warn_mb,
            "upload_max_mb": cfg_settings.upload_max_mb,
            "queue": {"running": running_cnt, "queued": queued_cnt},
        }

    @app.get("/api/overview")
    async def overview() -> dict[str, Any]:
        task_pairs = queue.store.list_tasks()
        records = [rec for _, rec in task_pairs]
        total_area = 0.0
        total_trees = 0
        total_patches = 0
        total_inv_area = 0.0
        h_sum = 0.0
        h_cnt = 0
        succeeded_count = 0

        for tdir, rec in task_pairs:
            if rec.state != "succeeded":
                continue
            succeeded_count += 1
            for s in _scene_summaries_from_record(rec, tdir):
                total_area += float(s.get("valid_area_hm2") or s.get("coverage_area_hm2") or 0.0)
                total_trees += int(s.get("tree_count") or 0)
                total_patches += int(s.get("invasion_patch_count") or 0)
                total_inv_area += float(s.get("invasion_total_area_hm2") or 0.0)
                hs = s.get("tree_height_summary") or {}
                cnt = int(hs.get("count_with_height") or 0)
                mh = hs.get("mean_height_m")
                if cnt > 0 and mh is not None:
                    h_sum += float(mh) * cnt
                    h_cnt += cnt

        return {
            "total_tasks": len(records),
            "succeeded_tasks": succeeded_count,
            "running_tasks": sum(1 for r in records if r.state == "running"),
            "queued_tasks": sum(1 for r in records if r.state == "queued"),
            "total_area_hm2": round(total_area, 3),
            "total_trees": total_trees,
            "mean_height_m": round(h_sum / h_cnt, 2) if h_cnt > 0 else None,
            "total_invasion_patches": total_patches,
            "total_invasion_area_hm2": round(total_inv_area, 3),
            "recent_tasks": [_serialize_task(queue, rec) for rec in records[:6]],
        }

    @app.get("/api/files/browse")
    async def browse_files(
        root_id: Optional[str] = Query(default=None),
        rel_path: str = Query(default=""),
        kind: Optional[str] = Query(default=None, description="raster / las / vector / all"),
    ) -> dict[str, Any]:
        if not cfg_settings.data_roots:
            return {"root_id": "", "roots": [], "current_path": "", "rel_path": "", "parent_rel": None, "entries": []}

        selected = get_data_root(root_id, cfg_settings) if root_id else cfg_settings.data_roots[0]
        base = selected.path
        target = (base / rel_path.lstrip("/\\")).resolve() if rel_path else base
        if not target.is_relative_to(base):
            raise HTTPException(status_code=403, detail="禁止访问数据根目录之外的路径")
        if not target.is_dir():
            raise HTTPException(status_code=404, detail="目录不存在")

        dirs: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith("."):
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            rel = str(entry.relative_to(base)).replace("\\", "/")
            if entry.is_dir():
                dirs.append({
                    "name": entry.name,
                    "path": str(entry),
                    "rel_path": rel,
                    "is_dir": True,
                    "kind": "dir",
                    "size_mb": None,
                    "mtime": int(stat.st_mtime),
                })
            elif entry.is_file():
                fkind = _file_kind(entry)
                if kind and kind != "all" and fkind != kind:
                    continue
                files.append({
                    "name": entry.name,
                    "path": str(entry),
                    "rel_path": rel,
                    "is_dir": False,
                    "kind": fkind,
                    "size_mb": round(stat.st_size / (1024 ** 2), 2),
                    "mtime": int(stat.st_mtime),
                })

        parent_rel = None
        if target != base:
            parent = target.parent
            parent_rel = "" if parent == base else str(parent.relative_to(base)).replace("\\", "/")

        return {
            "root_id": selected.id,
            "root_label": selected.label,
            "roots": [
                {"id": r.id, "label": r.label, "path": str(r.path), "exists": r.path.is_dir()}
                for r in cfg_settings.data_roots
            ],
            "current_path": str(target),
            "rel_path": "" if target == base else str(target.relative_to(base)).replace("\\", "/"),
            "parent_rel": parent_rel,
            "entries": [*dirs, *files],
        }

    @app.post("/api/files/upload")
    async def upload_file(
        file: UploadFile = File(...),
        folder: str = Form(default=""),
    ) -> dict[str, Any]:
        orig_name = Path(file.filename or "upload.tif").name
        ext = Path(orig_name).suffix.lower()
        if ext not in _ALLOWED_UPLOAD_EXTS:
            raise HTTPException(status_code=400, detail=f"不支持的文件类型: {ext}")

        safe_name = sanitize_name(orig_name, fallback=f"upload{ext}")
        if not safe_name.lower().endswith(ext):
            safe_name = f"{Path(safe_name).stem}{ext}"

        target_dir = cfg_settings.uploads_dir
        if folder.strip():
            safe_folder = sanitize_name(folder.strip(), fallback="batch")
            target_dir = (target_dir / safe_folder).resolve()
            if not target_dir.is_relative_to(cfg_settings.uploads_dir):
                raise HTTPException(status_code=403, detail="非法的目标目录")
        target_dir.mkdir(parents=True, exist_ok=True)

        dest = target_dir / safe_name
        if dest.exists():
            dest = target_dir / f"{dest.stem}_{uuid.uuid4().hex[:6]}{ext}"

        max_bytes = cfg_settings.upload_max_mb * 1024 * 1024
        written = 0
        try:
            with dest.open("wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"文件超过服务端上传上限 ({cfg_settings.upload_max_mb} MB)，请直接拷贝到服务器共享目录",
                        )
                    out.write(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

        return {
            "filename": dest.name,
            "path": str(dest),
            "size_mb": round(written / (1024 ** 2), 2),
            "kind": _file_kind(dest),
        }

    @app.post("/api/preflight", response_model=PreflightResponse)
    async def preflight(req: PreflightRequest) -> PreflightResponse:
        app_cfg = load_config()
        model_dir_str = str(cfg_settings.model_dir) if cfg_settings.model_dir else None
        issues: list[IssueItem] = []

        # 校验模型权重
        if req.operation in ("infer", "assess", "batch"):
            det_w = resolve_weights(app_cfg.detection.weights, model_dir_str)
            if not det_w or not Path(det_w).is_file():
                issues.append(IssueItem(severity="ERROR", component="model", message=f"未找到单木模型权重: {det_w}"))
        if req.operation in ("invasion", "assess") or (req.operation == "batch" and req.check_invasion):
            inv_w = resolve_weights(app_cfg.invasion.weights, model_dir_str)
            if not inv_w or not Path(inv_w).is_file():
                issues.append(IssueItem(severity="ERROR", component="model", message=f"未找到互花米草模型权重: {inv_w}"))

        if req.operation == "batch":
            if not req.input_dir:
                raise HTTPException(status_code=400, detail="批处理预检必须提供 input_dir")
            input_dir = Path(_resolve_opt_path(req.input_dir, cfg_settings) or "")
            if not input_dir.is_dir():
                raise HTTPException(status_code=400, detail="input_dir 必须是有效目录")
            dsm_dir = _resolve_opt_path(req.dsm_dir, cfg_settings)
            dem_dir = _resolve_opt_path(req.dem_dir, cfg_settings)
            chm_dir = _resolve_opt_path(req.chm_dir, cfg_settings)
            las_dir = _resolve_opt_path(req.las_dir, cfg_settings)
            if dem_dir and not dsm_dir:
                issues.append(IssueItem(severity="ERROR", component="elevation", message="提供 DEM 目录时必须同时指定 DSM 目录"))

            def _scan_batch():
                imgs = sorted(p for p in input_dir.glob(req.file_glob) if p.is_file())
                if not imgs:
                    imgs = sorted(p for p in input_dir.glob("*.tiff") if p.is_file())
                samples = []
                matched_elev = 0
                local_issues: list[dict[str, str]] = []
                if not imgs:
                    local_issues.append({
                        "severity": "ERROR",
                        "component": "io",
                        "message": f"目录中没有匹配 {req.file_glob} 的 GeoTIFF 影像",
                    })
                    return {"total_images": 0, "matched_elevation_count": 0, "samples": []}, local_issues

                for idx, img in enumerate(imgs[:12]):
                    elev = resolve_elevation_for_scene(
                        img, dsm_dir=dsm_dir, dem_dir=dem_dir, chm_dir=chm_dir, las_dir=las_dir
                    )
                    has_elev = any(elev.values())
                    if has_elev:
                        matched_elev += 1
                    if idx == 0:
                        rep = inspect_image(img, output_dir=cfg_settings.workspace_dir, full=False)
                        for item in rep.issues:
                            local_issues.append({
                                "severity": item.severity,
                                "component": item.component,
                                "message": f"[{img.name}] {item.message}",
                            })
                    if has_elev:
                        for ov_issue in check_elevation_overlap(img, **elev):
                            local_issues.append({
                                "severity": ov_issue["severity"],
                                "component": ov_issue["component"],
                                "message": f"[{img.name}] {ov_issue['message']}",
                            })
                    samples.append({
                        "name": img.name,
                        "dsm": Path(elev["dsm_path"]).name if elev["dsm_path"] else None,
                        "dem": Path(elev["dem_path"]).name if elev["dem_path"] else None,
                        "chm": Path(elev["chm_path"]).name if elev["chm_path"] else None,
                        "las": Path(elev["las_path"]).name if elev["las_path"] else None,
                    })
                return {
                    "total_images": len(imgs),
                    "matched_elevation_count": matched_elev,
                    "samples": samples,
                }, local_issues

            batch_preview, scan_issues = await asyncio.to_thread(_scan_batch)
            issues.extend(IssueItem(**i) for i in scan_issues)
            ok = not any(i.severity == "ERROR" for i in issues)
            return PreflightResponse(ok=ok, operation=req.operation, batch_preview=batch_preview, issues=issues)

        if not req.image:
            raise HTTPException(status_code=400, detail="请先选择正射影像文件")
        img_path = Path(_resolve_opt_path(req.image, cfg_settings) or "")
        dsm_path = _resolve_opt_path(req.dsm_path, cfg_settings)
        dem_path = _resolve_opt_path(req.dem_path, cfg_settings)
        chm_path = _resolve_opt_path(req.chm_path, cfg_settings)
        las_path = _resolve_opt_path(req.las_path, cfg_settings)

        def _inspect():
            report = inspect_image(
                img_path,
                output_dir=cfg_settings.workspace_dir,
                dsm_path=dsm_path,
                dem_path=dem_path,
                chm_path=chm_path,
                las_path=las_path,
                full=False,
            )
            info = None
            if img_path.is_file():
                try:
                    meta = read_raster_metadata(img_path)
                    info = {
                        "file_name": img_path.name,
                        "file_size_mb": round(img_path.stat().st_size / (1024 ** 2), 2),
                        "width": meta.width,
                        "height": meta.height,
                        "bands": meta.count,
                        "gsd_m": round(meta.gsd_x_m, 4),
                        "crs": meta.crs.to_string() if meta.crs else "未知",
                        "coverage_area_hm2": round(meta.coverage_area_hm2, 4),
                        "valid_area_hm2": round(report.valid_area_hm2, 4),
                        "nodata_ratio": report.nodata_ratio,
                    }
                except Exception:
                    pass
            return report, info

        report, image_info = await asyncio.to_thread(_inspect)
        for item in report.issues:
            issues.append(IssueItem(severity=item.severity, component=item.component, message=item.message))
        ok = not any(i.severity == "ERROR" for i in issues)
        return PreflightResponse(ok=ok, operation=req.operation, image_info=image_info, issues=issues)

    @app.get("/api/tasks")
    async def list_tasks() -> dict[str, Any]:
        records = queue.list_records()
        return {"tasks": [_serialize_task(queue, r) for r in records]}

    @app.post("/api/tasks")
    async def create_task(req: TaskCreateRequest) -> dict[str, Any]:
        model_dir_str = str(cfg_settings.model_dir) if cfg_settings.model_dir else None
        advanced: dict[str, Any] = {}
        if req.invasion_conf_threshold is not None:
            advanced["invasion.conf_threshold"] = req.invasion_conf_threshold

        try:
            if req.operation == "infer":
                img = _resolve_opt_path(req.image, cfg_settings)
                if not img:
                    raise HTTPException(status_code=400, detail="请提供正射影像路径")
                draft = InferRequest(
                    image=img,
                    profile=req.profile,
                    sensitivity=req.sensitivity,
                    model_dir=model_dir_str,
                    tile_size=req.tile_size,
                    conf_threshold=req.conf_threshold,
                    dsm_path=_resolve_opt_path(req.dsm_path, cfg_settings),
                    dem_path=_resolve_opt_path(req.dem_path, cfg_settings),
                    chm_path=_resolve_opt_path(req.chm_path, cfg_settings),
                    las_path=_resolve_opt_path(req.las_path, cfg_settings),
                    export_format=req.export_format,
                    run_qc=req.run_qc,
                )
            elif req.operation == "invasion":
                img = _resolve_opt_path(req.image, cfg_settings)
                if not img:
                    raise HTTPException(status_code=400, detail="请提供正射影像路径")
                draft = InvasionRequest(
                    image=img,
                    profile=req.profile,
                    sensitivity=req.sensitivity,
                    model_dir=model_dir_str,
                    tile_levels=req.invasion_tile_levels,
                    conf_threshold=req.invasion_conf_threshold,
                    min_area_m2=req.min_area_m2,
                    export_format=req.export_format,
                    run_qc=req.run_qc,
                )
            elif req.operation == "assess":
                img = _resolve_opt_path(req.image, cfg_settings)
                if not img:
                    raise HTTPException(status_code=400, detail="请提供正射影像路径")
                draft = AssessRequest(
                    image=img,
                    profile=req.profile,
                    sensitivity=req.sensitivity,
                    model_dir=model_dir_str,
                    tile_size=req.tile_size,
                    invasion_tile_levels=req.invasion_tile_levels,
                    dsm_path=_resolve_opt_path(req.dsm_path, cfg_settings),
                    dem_path=_resolve_opt_path(req.dem_path, cfg_settings),
                    chm_path=_resolve_opt_path(req.chm_path, cfg_settings),
                    las_path=_resolve_opt_path(req.las_path, cfg_settings),
                    export_format=req.export_format,
                    run_qc=req.run_qc,
                )
            elif req.operation == "batch":
                inp = _resolve_opt_path(req.input_dir, cfg_settings)
                if not inp or not Path(inp).is_dir():
                    raise HTTPException(status_code=400, detail="请提供有效的影像目录路径")
                draft = BatchRequest(
                    input_dir=inp,
                    profile=req.profile,
                    sensitivity=req.sensitivity,
                    model_dir=model_dir_str,
                    dsm_dir=_resolve_opt_path(req.dsm_dir, cfg_settings),
                    dem_dir=_resolve_opt_path(req.dem_dir, cfg_settings),
                    chm_dir=_resolve_opt_path(req.chm_dir, cfg_settings),
                    las_dir=_resolve_opt_path(req.las_dir, cfg_settings),
                    check_invasion=req.check_invasion,
                    invasion_tile_levels=req.invasion_tile_levels,
                    file_glob=req.file_glob,
                    export_format=req.export_format,
                    run_qc=req.run_qc,
                )
            else:
                raise HTTPException(status_code=400, detail=f"不支持的任务类型: {req.operation}")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        from ..service.launch import task_name_for

        name = task_name_for(draft)
        title = (req.title or "").strip() or f"{operation_label(req.operation)} · {name}"
        extra_params: list[tuple[str, str]] = []
        if req.operator.strip():
            extra_params.append(("提交人", req.operator.strip()))
        record = queue.enqueue(
            draft,
            name=name,
            title=title,
            operator=req.operator.strip(),
            advanced=advanced or None,
            extra_params=extra_params or None,
        )
        return _serialize_task(queue, record)

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc
        return _serialize_task(queue, task.load())

    @app.post("/api/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str) -> dict[str, Any]:
        try:
            record = await queue.cancel(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc
        return _serialize_task(queue, record)

    @app.post("/api/tasks/{task_id}/resume")
    async def resume_task(task_id: str, req: TaskResumeRequest) -> dict[str, Any]:
        try:
            record = queue.resume_batch(task_id, mode=req.mode)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _serialize_task(queue, record)

    @app.delete("/api/tasks/{task_id}")
    async def delete_task(task_id: str) -> dict[str, str]:
        try:
            queue.delete_task(task_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "deleted", "task_id": task_id}

    @app.get("/api/tasks/{task_id}/events")
    async def stream_task_events(task_id: str):
        try:
            task = queue.get_task_dir(task_id)
            record = task.load()
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        async def _gen():
            q, replay = queue.subscribe(task_id)
            try:
                snap = queue.progress_snapshot(task_id)
                for ev in replay:
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                if not record.is_active:
                    yield f"data: {json.dumps({'type': 'final', 'state': record.state, 'ok': record.state == 'succeeded', '_progress': 100 if record.state == 'succeeded' else snap.get('progress', 0)}, ensure_ascii=False)}\n\n"
                    return
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                        if ev.get("type") == "final":
                            break
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                queue.unsubscribe(task_id, q)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @app.get("/api/tasks/{task_id}/preview")
    async def preview_task(
        task_id: str,
        scene: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        record = task.load()
        scene_dir, scenes, ledger = _resolve_scene_dir(task, record, scene)
        manifest_path = scene_dir / RUN_MANIFEST
        manifest = read_json(manifest_path) if manifest_path.is_file() else {}
        summary = manifest.get("summary") or {}
        qc_info = manifest.get("qc") or {}
        if not summary and record.operation != "batch":
            summary = ((record.result or {}).get("payload") or {})

        image_path_raw = summary.get("image_path") or record.request.get("image")
        bounds = None
        overlay_available = False
        if image_path_raw and Path(image_path_raw).is_file():
            try:
                bounds = await asyncio.to_thread(raster.get_bounds_wgs84, Path(image_path_raw))
                overlay_available = True
            except Exception as exc:
                log.warning("解析预览范围失败: {}", exc)

        available_layers: list[str] = []
        for layer in ("trees", "invasion"):
            try:
                raster.load_layer_geojson_wgs84(scene_dir, layer, max_features=1)
                available_layers.append(layer)
            except Exception:
                pass
        if (scene_dir / "analysis_extent.geojson").is_file():
            available_layers.append("extent")

        trees_rows = await asyncio.to_thread(raster.load_table_rows, scene_dir, "trees", 500)
        invasion_rows = await asyncio.to_thread(raster.load_table_rows, scene_dir, "invasion", 500)

        has_html = any(scene_dir.glob("*.html")) or any(task.output_dir.glob("*.html"))
        batch_summaries = _scene_summaries_from_record(record, task) if record.operation == "batch" else []

        return {
            "task": _serialize_task(queue, record),
            "scene": scene_dir.name if record.operation == "batch" and scene_dir != task.output_dir else None,
            "scenes": scenes,
            "batch_ledger": ledger,
            "batch_summaries": batch_summaries,
            "summary": summary,
            "qc": qc_info,
            "bounds": bounds,
            "overlay_available": overlay_available,
            "available_layers": available_layers,
            "tables": {"trees": trees_rows, "invasion": invasion_rows},
            "has_html_report": has_html or bool(summary),
        }

    @app.get("/api/tasks/{task_id}/overlay.png")
    async def task_overlay_png(
        task_id: str,
        scene: Optional[str] = Query(default=None),
    ):
        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        record = task.load()
        scene_dir, _, _ = _resolve_scene_dir(task, record, scene)
        manifest_path = scene_dir / RUN_MANIFEST
        manifest = read_json(manifest_path) if manifest_path.is_file() else {}
        summary = manifest.get("summary") or {}
        img_raw = summary.get("image_path") or record.request.get("image")
        if not img_raw or not Path(img_raw).is_file():
            raise HTTPException(status_code=404, detail="找不到对应的原始遥感影像")
        png_path, _ = await asyncio.to_thread(raster.get_overlay_png, Path(img_raw))
        return FileResponse(png_path, media_type="image/png")

    @app.get("/api/tasks/{task_id}/geojson/{layer}")
    async def task_layer_geojson(
        task_id: str,
        layer: str,
        scene: Optional[str] = Query(default=None),
    ) -> JSONResponse:
        if layer not in ("trees", "invasion", "extent"):
            raise HTTPException(status_code=400, detail="layer 仅支持 trees / invasion / extent")
        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        record = task.load()
        scene_dir, _, _ = _resolve_scene_dir(task, record, scene)
        try:
            payload = await asyncio.to_thread(raster.load_layer_geojson_wgs84, scene_dir, layer)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse(payload)

    @app.get("/api/tasks/{task_id}/report-html")
    async def task_report_html(
        task_id: str,
        scene: Optional[str] = Query(default=None),
    ) -> HTMLResponse:
        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        record = task.load()
        target_dir = task.output_dir
        if scene:
            target_dir, _, _ = _resolve_scene_dir(task, record, scene)

        html_files = sorted(target_dir.glob("*.html"))
        if html_files:
            return HTMLResponse(html_files[0].read_text(encoding="utf-8"))

        summaries = _load_run_summaries(target_dir, record)
        if not summaries:
            raise HTTPException(status_code=404, detail="该任务暂无可渲染的报告数据")
        elapsed = sum(s.elapsed_seconds for s in summaries)
        out_html = cfg_settings.cache_dir / f"report_{sanitize_name(task_id)}_{sanitize_name(scene or 'all')}.html"
        EcologicalReportRenderer.render_html_report(
            summaries,
            out_html,
            elapsed,
            title=f"{record.title} - 监测评估报告",
        )
        return HTMLResponse(out_html.read_text(encoding="utf-8"))

    @app.get("/api/tasks/{task_id}/export/{fmt}")
    async def export_task_artifact(
        task_id: str,
        fmt: str,
        scene: Optional[str] = Query(default=None),
    ):
        fmt_low = fmt.lower().strip()
        if fmt_low not in ("shp", "geojson", "csv", "html", "markdown", "gpkg", "package"):
            raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}")

        try:
            task = queue.get_task_dir(task_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _http_for_path_error(exc) from exc

        record = task.load()
        target_dir = task.output_dir
        if scene:
            target_dir, _, _ = _resolve_scene_dir(task, record, scene)

        export_root = cfg_settings.cache_dir / "exports"
        export_root.mkdir(parents=True, exist_ok=True)
        tag = f"{sanitize_name(task_id)}_{sanitize_name(scene or 'all')}"

        if fmt_low == "html":
            html_files = sorted(target_dir.glob("*.html"))
            if html_files:
                return FileResponse(html_files[0], media_type="text/html", headers=_content_disposition(html_files[0].name))
            summaries = _load_run_summaries(target_dir, record)
            if not summaries:
                raise HTTPException(status_code=404, detail="暂无可导出的报告")
            out_html = export_root / f"{tag}_report.html"
            EcologicalReportRenderer.render_html_report(summaries, out_html, sum(s.elapsed_seconds for s in summaries))
            return FileResponse(out_html, media_type="text/html", headers=_content_disposition(f"{record.title}_报告.html"))

        if fmt_low == "markdown":
            md_files = sorted(target_dir.glob("*.md"))
            if md_files:
                return FileResponse(md_files[0], media_type="text/markdown", headers=_content_disposition(md_files[0].name))
            summaries = _load_run_summaries(target_dir, record)
            if not summaries:
                raise HTTPException(status_code=404, detail="暂无可导出的报告")
            out_md = export_root / f"{tag}_report.md"
            EcologicalReportRenderer.render_markdown_report(summaries, out_md, sum(s.elapsed_seconds for s in summaries))
            return FileResponse(out_md, media_type="text/markdown", headers=_content_disposition(f"{record.title}_报告.md"))

        if fmt_low == "csv":
            csv_files = sorted(target_dir.glob("*.csv"))
            if not csv_files:
                csv_files = sorted(target_dir.rglob("*.csv"))
            if not csv_files:
                raise HTTPException(status_code=404, detail="未找到可导出的 CSV 属性表")
            if len(csv_files) == 1:
                return FileResponse(csv_files[0], media_type="text/csv", headers=_content_disposition(csv_files[0].name))
            zip_path = export_root / f"{tag}_tables.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in csv_files:
                    zf.write(item, arcname=str(item.relative_to(target_dir)))
            return FileResponse(zip_path, media_type="application/zip", headers=_content_disposition(f"{record.title}_属性表.zip"))

        if fmt_low == "shp":
            shp_stems = list(target_dir.rglob("*.shp"))
            if not shp_stems:
                raise HTTPException(status_code=404, detail="未找到 Shapefile 矢量成果")
            zip_path = export_root / f"{tag}_shapefiles.zip"
            sidecars = {".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj"}
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                added: set[Path] = set()
                for shp in shp_stems:
                    if "_level_" in shp.name:
                        continue
                    for sibling in shp.parent.glob(f"{shp.stem}.*"):
                        if sibling.suffix.lower() in sidecars and sibling not in added:
                            added.add(sibling)
                            zf.write(sibling, arcname=str(sibling.relative_to(target_dir)))
            return FileResponse(zip_path, media_type="application/zip", headers=_content_disposition(f"{record.title}_SHP矢量.zip"))

        if fmt_low == "geojson":
            zip_path = export_root / f"{tag}_geojson.zip"
            written_files: list[Path] = []
            tmp_dir = export_root / f"{tag}_gj_tmp"
            shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)
            for lyr in ("trees", "invasion"):
                try:
                    gj = await asyncio.to_thread(raster.load_layer_geojson_wgs84, target_dir, lyr, max_features=200000)
                except Exception:
                    continue
                out_gj = tmp_dir / f"{lyr}.geojson"
                out_gj.write_text(json.dumps(gj, ensure_ascii=False), encoding="utf-8")
                written_files.append(out_gj)
            if not written_files:
                raise HTTPException(status_code=404, detail="未找到可导出的矢量图层")
            if len(written_files) == 1:
                return FileResponse(written_files[0], media_type="application/geo+json", headers=_content_disposition(f"{record.title}_{written_files[0].name}"))
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in written_files:
                    zf.write(item, arcname=item.name)
            return FileResponse(zip_path, media_type="application/zip", headers=_content_disposition(f"{record.title}_GeoJSON.zip"))

        # gpkg 或 package
        pkg_dir = Path(tempfile.mkdtemp(prefix="mhi_pkg_", dir=export_root))
        out_sub = pkg_dir / sanitize_name(record.title, fallback="delivery")
        try:
            manifest = await asyncio.to_thread(
                package_results,
                target_dir,
                out_sub,
                create_zip=(fmt_low == "package"),
                run_quality_checks=False,
            )
        except Exception as exc:
            shutil.rmtree(pkg_dir, ignore_errors=True)
            raise HTTPException(status_code=404, detail=f"成果打包失败: {exc}") from exc

        if fmt_low == "gpkg":
            gpkg = out_sub / "ecological_results.gpkg"
            return FileResponse(gpkg, media_type="application/geopackage+sqlite3", headers=_content_disposition(f"{record.title}.gpkg"))
        zip_file = Path(manifest["zip_path"])
        return FileResponse(zip_file, media_type="application/zip", headers=_content_disposition(f"{record.title}_完整交付包.zip"))

    return app
