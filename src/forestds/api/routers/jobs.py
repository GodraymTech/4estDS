"""异步推理作业端点。

- POST /jobs/batch -> 202 + job_id(即顶层 run_id)，作业入 GPU 队列异步串行执行。
  一个作业 = 1~N 条**各自携带完整参数**的推理条目；单图推理即长度为 1 的批量，
  因此提交推理只有这一个端点。
- GET  /jobs/:job_id -> 从 runs 轮询状态(无行=queued)。

作业状态复用 runs 表为单一真相，不引入额外结果后端(KISS/一致性)。
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, PlainTextResponse

from ...contracts import BatchInferenceRequest, InferenceRequest, JobStatus
from ...utils.input_inspect import (
    inspect_input_path,
    normalize_user_path,
    resolve_optional_user_path,
)
from ..deps import get_db_url, get_storage_dep
from ..schemas import (
    CancelAllJobsOut,
    CancelJobOut,
    ArtifactExportOut,
    ArtifactExportRequest,
    ArtifactNode,
    ArtifactTreeOut,
    BatchInferItem,
    BatchInferSubmit,
    InputInspectImage,
    InputInspectOut,
    InputInspectRequest,
    JobHistoryItem,
    JobLogsOut,
    JobRef,
    JobStatusOut,
    WorkerStopOut,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _queue_unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail=f"推理队列不可用，请确认 Redis/worker 已启动: {exc}")

_FORMAT_PREFIX_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+\|\s+"
    r"[A-Z]+\s+\|\s+[^|]+\|\s+[^|]+\|\s+"
)


def _metrics_from_run(run: dict) -> dict:
    raw = run.get("metrics_json")
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return {}


def _params_from_run(run: dict) -> dict:
    raw = run.get("params_json")
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return {}


def _job_status(value: str | None) -> JobStatus:
    try:
        return JobStatus(value or "running")
    except ValueError:
        return JobStatus.running


def reconcile_zombie_runs(db_url: str | None = None) -> int:
    """自动清理并校准异常中断的孤儿作业。

    当本机没有正在运行的推理 Worker 进程时，所有仍处于 running 或 queued 的作业
    显然已被异常打断（例如 Worker OOM 崩溃、掉电或被 kill -9）。将其校准为 failed，
    避免前端无限轮询并永久错误显示为「推理中」。
    """
    try:
        from ...worker.control import _local_worker_roots
        from ...db import writer
        from ...db.schema import get_db_connection
        from loguru import logger as log

        # 若当前有活跃的 worker 进程在运行，不进行全局清算
        if _local_worker_roots():
            return 0

        conn = get_db_connection(db_url)
        try:
            rows = conn.execute(
                "SELECT run_id, task_type, duration_s FROM runs "
                "WHERE status IN ('running', 'queued') AND task_type IN ('infer', 'batch', 'review')"
            ).fetchall()
            if not rows:
                return 0

            for r in rows:
                writer.finish_run_log(
                    r["run_id"],
                    "failed",
                    url=db_url,
                    duration_s=r["duration_s"],
                    error="后台推理 Worker 进程已退出，未完成的作业已自动终止",
                )
            log.info("已自动对账校准 {} 个异常中断的孤儿作业为 failed", len(rows))
            return len(rows)
        finally:
            conn.close()
    except Exception:
        return 0


@router.get("", response_model=list[JobHistoryItem], summary="列出作业历史")
def list_jobs(
    task_type: str | None = Query(None),
    phase_id: str | None = Query(None),
    tiff_id: str | None = Query(None),
    parent_run_id: str | None = Query(None),
    top_level_only: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    db_url: str | None = Depends(get_db_url),
) -> list[JobHistoryItem]:
    from ...db import reader

    # 尝试自动校准异常掉线孤儿作业
    reconcile_zombie_runs(db_url)

    resolved_task_type = task_type if isinstance(task_type, str) else None
    resolved_phase_id = phase_id if isinstance(phase_id, str) else None
    resolved_tiff_id = tiff_id if isinstance(tiff_id, str) else None
    resolved_parent = parent_run_id if isinstance(parent_run_id, str) else None
    resolved_top_level = top_level_only if isinstance(top_level_only, bool) else True
    resolved_limit = limit if isinstance(limit, int) else 50
    resolved_db_url = db_url if isinstance(db_url, str) else None

    rows = reader.list_runs(
        url=resolved_db_url,
        task_type=resolved_task_type,
        phase_id=resolved_phase_id,
        tiff_id=resolved_tiff_id,
        parent_run_id=resolved_parent,
        top_level_only=resolved_top_level,
        limit=resolved_limit,
    )
    return [
        JobHistoryItem(
            run_id=row["run_id"],
            task_type=row["task_type"],
            status=_job_status(row.get("status")),
            model_arch=row.get("model_arch"),
            started_at=row.get("started_at"),
            ended_at=row.get("ended_at"),
            duration_s=row.get("duration_s"),
            input_path=row.get("input_path"),
            tract_id=row.get("tract_id"),
            phase_id=row.get("phase_id"),
            tiff_id=row.get("tiff_id"),
            geo_area=row.get("geo_area"),
            area_unit=row.get("area_unit"),
            observation_count=int(row.get("observation_count") or 0),
            invasion_patch_count=int(row.get("invasion_patch_count") or 0),
            invasion_area_hm2=float(row.get("invasion_area_hm2") or 0.0),
            error=row.get("error"),
            metrics=_metrics_from_run(row),
        )
        for row in rows
    ]


@router.post("/inspect-input", response_model=InputInspectOut, summary="检查推理输入路径")
def inspect_input(body: InputInspectRequest) -> InputInspectOut:
    try:
        kind, normalized_path, images = inspect_input_path(body.input_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    first = images[0] if images else None
    suggested_tract_id = None
    suggested_phase_id = None
    if kind == "file" and first is not None:
        from ...geo.admin import default_tract_id

        suggested_tract_id = default_tract_id(first.path)
        suggested_phase_id = first.phase_id

    return InputInspectOut(
        input_path=body.input_path,
        normalized_path=str(normalized_path),
        input_kind=kind,
        image_count=len(images),
        suggested_tract_id=suggested_tract_id,
        suggested_phase_id=suggested_phase_id,
        images=[
            InputInspectImage(
                path=item.path,
                stem=item.stem,
                width=item.width,
                height=item.height,
                crs_epsg=item.crs_epsg,
                phase_id=item.phase_id,
                phase_source=item.phase_source,
            )
            for item in images[:50]
        ],
    )


_IMAGE_SUFFIXES = {".tif", ".tiff", ".png", ".jpg", ".jpeg"}


def _resolve_item_image(item: BatchInferItem, label: str, storage) -> str:
    """把一个条目的输入解析为 Worker 可读的**单个影像文件**本地路径。"""
    if bool(item.image_key) == bool(item.input_path):
        raise HTTPException(status_code=400, detail=f"{label}：image_key 与 input_path 必须且只能提供一个")

    if item.image_key:
        if not storage.exists(item.image_key):
            raise HTTPException(status_code=404, detail=f"{label}：影像对象不存在: {item.image_key}")
        # 把存储 key 解析为 Worker 可读的本地路径(引擎使用 rasterio 窗口读，需本地文件)。
        return storage.local_path(item.image_key)

    try:
        kind, normalized_path, _images = inspect_input_path(item.input_path or "")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{label}：{exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{label}：{exc}") from exc

    if kind != "file":
        raise HTTPException(
            status_code=400,
            detail=f"{label}：目录需展开为逐张影像具体文件路径，请重新选择",
        )
    if Path(normalized_path).suffix.lower() not in _IMAGE_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"{label}：不支持的影像格式: {normalized_path}")
    return str(normalized_path)


@router.post(
    "/batch",
    response_model=JobRef,
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交推理作业(异步入队执行)",
)
def submit_batch(
    body: BatchInferSubmit,
    response: Response,
    storage=Depends(get_storage_dep),
) -> JobRef:
    """提交推理作业。每张影像作为一个独立的单图作业投递到异步工作队列。"""
    requests: list[InferenceRequest] = []
    for index, item in enumerate(body.items, 1):
        label = f"第 {index} 张影像"
        if (item.task_type or "").lower() == "invasion":
            try:
                from ...invasion.segmenter import resolve_tile_sizes

                resolve_tile_sizes(
                    tile_levels=item.tile_levels,
                    tile_sizes=item.tile_sizes,
                    tile_size=item.tile_size,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"{label}：{exc}") from exc

        requests.append(
            InferenceRequest(
                image_path=_resolve_item_image(item, label, storage),
                arch=item.arch,
                task_type=item.task_type,
                phase_id=item.phase_id,
                tract_id=item.tract_id,
                tile_size=item.tile_size,
                tile_levels=item.tile_levels,
                tile_sizes=item.tile_sizes,
                overlap_rate=item.overlap_rate,
                min_area_m2=item.min_area_m2,
                invasion_species=item.invasion_species,
                conf_threshold=item.conf_threshold,
                model_input_size=item.model_input_size,
                dsm=_resolve_aux_path(item.dsm, f"{label} DSM"),
                dem=_resolve_aux_path(item.dem, f"{label} DEM"),
                las=_resolve_aux_path(item.las, f"{label} LAS"),
                export_fmt=item.export_fmt,
                tiff_id=item.tiff_id,
                publish=True,
            )
        )

    from ...worker import enqueue_inference

    job_ids: list[str] = []
    try:
        for req in requests:
            job_ids.append(enqueue_inference(req))
    except Exception as exc:  # noqa: BLE001
        raise _queue_unavailable(exc) from exc

    first_job_id = job_ids[0] if job_ids else ""
    response.headers["Location"] = f"/api/v1/jobs/{first_job_id}"
    return JobRef(job_id=first_job_id, status=JobStatus.queued)


@router.get("/{job_id}/logs", response_model=JobLogsOut, summary="读取作业增量日志")
def get_job_logs(job_id: str, cursor: int = Query(0, ge=0)) -> JobLogsOut:
    log_path = _find_job_log(job_id)
    if log_path is None:
        return JobLogsOut(job_id=job_id, cursor=cursor, lines=[], available=False)

    size = log_path.stat().st_size
    safe_cursor = cursor if cursor <= size else 0
    with log_path.open("r", encoding="utf-8", errors="replace") as f:
        f.seek(safe_cursor)
        text = f.read()
        next_cursor = f.tell()

    lines = [_strip_log_prefix(line) for line in text.splitlines()]
    return JobLogsOut(job_id=job_id, cursor=next_cursor, lines=lines, available=True)


@router.get("/{job_id}", response_model=JobStatusOut, summary="查询作业状态")
def get_job(job_id: str, db_url: str | None = Depends(get_db_url)) -> JobStatusOut:
    from ...db import reader

    run = reader.get_run(job_id, url=db_url)
    if run is None:
        from ...cancellation import is_cancelled
        if is_cancelled(job_id):
            return JobStatusOut(job_id=job_id, status=JobStatus.canceled, error="用户已取消排队")
        # 已入队但 Worker 尚未 start_run_log。
        return JobStatusOut(job_id=job_id, status=JobStatus.queued)

    metrics = _metrics_from_run(run)
    job_status = _job_status(run.get("status"))

    # 针对单图或运行中作业：若 metrics 中缺少参数字段，从 params 中自动补齐
    params = _params_from_run(run)
    param_items = params.get("items")
    if isinstance(param_items, list) and len(param_items) == 1 and isinstance(param_items[0], dict):
        first = param_items[0]
        if "tile_size" not in metrics and first.get("tile_size") is not None:
            metrics["tile_size"] = first["tile_size"]
        if "overlap_rate" not in metrics and first.get("overlap_rate") is not None:
            metrics["overlap_rate"] = first["overlap_rate"]
        if "export_fmt" not in metrics and first.get("export_fmt") is not None:
            metrics["export_fmt"] = first["export_fmt"]
    elif isinstance(params, dict):
        if "tile_size" not in metrics and params.get("tile_size") is not None:
            metrics["tile_size"] = params["tile_size"]
        if "overlap_rate" not in metrics and params.get("overlap_rate") is not None:
            metrics["overlap_rate"] = params["overlap_rate"]
        if "export_fmt" not in metrics and params.get("export_fmt") is not None:
            metrics["export_fmt"] = params["export_fmt"]

    # 动态计算运行中的执行耗时 duration_s
    started_at = run.get("started_at")
    ended_at = run.get("ended_at")
    duration_s = run.get("duration_s")
    if duration_s is None and started_at and job_status == JobStatus.running:
        try:
            from datetime import datetime, timezone
            st = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)
            duration_s = max(0.1, round((now - st).total_seconds(), 1))
        except Exception:
            pass

    return JobStatusOut(
        job_id=job_id,
        status=job_status,
        tract_id=metrics.get("tract_id"),
        started_at=started_at,
        ended_at=ended_at,
        duration_s=duration_s,
        error=run.get("error"),
        metrics=metrics,
    )


@router.post("/{job_id}/cancel", response_model=CancelJobOut, summary="终止推理作业")
def cancel_job(job_id: str, db_url: str | None = Depends(get_db_url)) -> CancelJobOut:
    from ...cancellation import request_cancel
    from ...db import reader, writer

    request_cancel(job_id)
    run = reader.get_run(job_id, url=db_url)
    if run is None:
        if len(job_id) == 6:
            try:
                writer.start_run_log(job_id, "infer", input_path="", url=db_url)
                writer.finish_run_log(
                    job_id,
                    "canceled",
                    url=db_url,
                    duration_s=0.0,
                    error="用户已取消排队",
                )
            except Exception:
                pass
        return CancelJobOut(job_id=job_id, status=JobStatus.canceled, message="已取消排队")

    status_val = _job_status(run.get("status"))
    if status_val in (JobStatus.succeeded, JobStatus.failed, JobStatus.canceled):
        return CancelJobOut(job_id=job_id, status=status_val, message="作业已结束")

    writer.finish_run_log(
        job_id,
        "canceled",
        url=db_url,
        metrics=_metrics_from_run(run),
        duration_s=run.get("duration_s"),
        error="用户请求终止推理作业",
    )
    return CancelJobOut(job_id=job_id, status=JobStatus.canceled, message="已取消作业")


def _cancel_all_jobs(db_url: str | None, *, force_finalize: bool = False) -> CancelAllJobsOut:
    """清空 GPU 队列并向全部未结束的推理作业发出终止信号。

    善后职责划分(关键)：
    - 默认(``force_finalize=False``)只发信号，**不**替 worker 写终态。worker 会在最近的
      检查点自行收尾，从而准确区分“已完成=成功 / 被夹断=失败 / 未开始=已取消”。
      若在此处粗暴地把顶层作业标为 failed，会覆盖掉已完成影像的真实成果。
    - 仅当 worker 即将被停掉(``/jobs/stop-worker``)、已无法自我收尾时，才由 API 直接
      写入 failed 终态，避免作业永久僵在 running。
    """
    from ...cancellation import request_cancel
    from ...db import reader, writer
    from ...worker.broker import broker
    from ...worker.actors import GPU_QUEUE

    purged: list[str] = []
    try:
        broker.flush(GPU_QUEUE)
        purged.append(GPU_QUEUE)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"清空推理队列失败: {exc}") from exc

    cancelled = 0
    finalized = 0
    for row in reader.list_runs(url=db_url, limit=200):
        if row.get("task_type") not in {"infer", "batch"}:
            continue
        if _job_status(row.get("status")) not in {JobStatus.queued, JobStatus.running}:
            continue
        run_id = str(row["run_id"])
        request_cancel(run_id)
        cancelled += 1
        if force_finalize:
            writer.finish_run_log(
                run_id,
                "failed",
                url=db_url,
                metrics=_metrics_from_run(row),
                duration_s=row.get("duration_s"),
                error="用户一键终止全部推理作业",
            )
            finalized += 1

    queue_text = ", ".join(purged)
    if force_finalize:
        message = f"已终止全部推理作业：清空队列 {queue_text}，标记 {finalized} 个运行中/排队作业为失败"
    else:
        message = (
            f"已终止全部推理作业：清空队列 {queue_text}，向 {cancelled} 个运行中/排队作业发出终止信号；"
            "已完成的影像保留为成功，正在推理的记为失败，尚未开始的记为已取消"
        )

    return CancelAllJobsOut(
        cancelled=cancelled,
        finalized=finalized,
        purged_queues=purged,
        message=message,
    )


@router.post("/cancel-all", response_model=CancelAllJobsOut, summary="终止全部推理作业")
def cancel_all_jobs(db_url: str | None = Depends(get_db_url)) -> CancelAllJobsOut:
    return _cancel_all_jobs(db_url)


@router.post("/stop-worker", response_model=WorkerStopOut, summary="停止本机推理 Worker 并释放模型内存")
def stop_worker(db_url: str | None = Depends(get_db_url)) -> WorkerStopOut:
    """先取消作业，再停止当前项目下由同一用户启动的本机 worker。

    worker 即将退出，已没有机会自我收尾，因此这里必须强制写入终态。
    """
    from ...worker.control import stop_local_workers

    cancelled = _cancel_all_jobs(db_url, force_finalize=True)
    worker_pids = stop_local_workers()
    if worker_pids:
        message = cancelled.message + "；已请求停止本机推理 worker，模型内存将随进程退出释放"
    else:
        message = cancelled.message + "；未发现可由当前 API 控制的本机 worker"
    payload = cancelled.model_dump()
    payload["message"] = message
    return WorkerStopOut(
        **payload,
        worker_pids=worker_pids,
        worker_found=bool(worker_pids),
    )


@router.get("/{job_id}/artifacts", response_model=ArtifactTreeOut, summary="读取运行成果目录树")
def get_artifacts(job_id: str, db_url: str | None = Depends(get_db_url)) -> ArtifactTreeOut:
    from ... import paths

    run_dir = paths.find_run_dir(job_id, "infer", db_url=db_url)
    if run_dir is None:
        return ArtifactTreeOut(run_id=job_id, available=False)
    return ArtifactTreeOut(
        run_id=job_id,
        run_dir=str(run_dir),
        available=True,
        tree=_artifact_nodes(run_dir, run_dir),
    )


@router.get("/{job_id}/artifacts/file", summary="预览运行成果文件")
def preview_artifact(job_id: str, path: str = Query(...), db_url: str | None = Depends(get_db_url)) -> Response:
    root = _require_run_dir(job_id, db_url=db_url)
    target = _safe_artifact_path(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    suffix = target.suffix.lower()
    if suffix in {".txt", ".log", ".md", ".csv", ".json", ".geojson", ".xml", ".prj", ".cpg"}:
        return PlainTextResponse(target.read_text(encoding="utf-8", errors="replace"))
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"}:
        return FileResponse(target)
    raise HTTPException(status_code=415, detail="该文件类型暂不支持浏览器预览，请使用选择导出")


@router.post("/{job_id}/artifacts/export", response_model=ArtifactExportOut, summary="打包选择的运行成果")
def export_artifacts(job_id: str, body: ArtifactExportRequest, db_url: str | None = Depends(get_db_url)) -> ArtifactExportOut:
    root = _require_run_dir(job_id, db_url=db_url)
    selected = body.paths or ["."]
    zip_dir = root / "exports"
    zip_dir.mkdir(exist_ok=True)
    zip_path = zip_dir / f"{job_id}_selected_artifacts.zip"
    added: set[str] = set()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in selected:
            target = _safe_artifact_path(root, rel)
            if _is_ignored_artifact(root, target):
                continue
            if target.is_dir():
                for child in target.rglob("*"):
                    if child.is_file() and not _is_ignored_artifact(root, child):
                        arcname = str(child.relative_to(root))
                        if arcname not in added:
                            zf.write(child, arcname)
                            added.add(arcname)
            elif target.is_file():
                arcname = str(target.relative_to(root))
                if arcname not in added:
                    zf.write(target, arcname)
                    added.add(arcname)
    return ArtifactExportOut(
        run_id=job_id,
        filename=zip_path.name,
        url=f"/api/v1/jobs/{job_id}/artifacts/download?path={zip_path.relative_to(root)}",
    )


@router.get("/{job_id}/artifacts/download", summary="下载已打包成果")
def download_artifact(job_id: str, path: str = Query(...), db_url: str | None = Depends(get_db_url)) -> FileResponse:
    root = _require_run_dir(job_id, db_url=db_url)
    target = _safe_artifact_path(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(target, filename=target.name)


def _resolve_aux_path(raw: str | None, label: str) -> str | None:
    try:
        return resolve_optional_user_path(raw)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{label} 路径不存在: {normalize_user_path(raw or '')}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{label} 路径无效: {exc}") from exc


def _find_job_log(job_id: str):
    from ... import paths

    logs_dir = paths.logs_dir()
    formatted_matches = sorted(p for p in logs_dir.glob(f"*__{job_id}__*.log") if not p.name.endswith(".ui.log"))
    if formatted_matches:
        return formatted_matches[-1]
    raw_matches = sorted(logs_dir.glob(f"*__{job_id}__*.ui.log"))
    if raw_matches:
        return raw_matches[-1]
    return None


def _strip_log_prefix(line: str) -> str:
    return _FORMAT_PREFIX_RE.sub("", line)


_PREVIEW_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf",
    ".txt", ".log", ".md", ".csv", ".json", ".geojson", ".xml", ".prj", ".cpg",
}

_TOP_DESCRIPTIONS = {
    "multisource": "多源融合成果：点云/DSM/DEM 生成的高程热力图、剖面图、等高线和矢量结果。",
    "reports": "报告成果：Markdown 原始报告、PDF 正式报告与报告图表资源。",
    "vectors_bbox": "空间矢量成果：最终单木检测框/冠幅的 GIS 图层文件。",
}


def _require_run_dir(job_id: str, db_url: str | None = None) -> Path:
    from ... import paths

    run_dir = paths.find_run_dir(job_id, "infer", db_url=db_url)
    if run_dir is None:
        raise HTTPException(status_code=404, detail=f"未找到运行成果目录: {job_id}")
    return run_dir


def _safe_artifact_path(root: Path, rel: str) -> Path:
    candidate = (root / rel).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise HTTPException(status_code=400, detail="非法成果路径")
    return candidate


def _is_ignored_artifact(root: Path, path: Path) -> bool:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return True
    parts = rel.parts
    return bool(parts and parts[0] in {"preprocess", "exports"})


def _artifact_nodes(root: Path, base: Path) -> list[ArtifactNode]:
    nodes: list[ArtifactNode] = []
    for child in sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if _is_ignored_artifact(root, child):
            continue
        rel = child.relative_to(root)
        suffix = child.suffix.lower()
        node = ArtifactNode(
            key=str(rel),
            name=child.name,
            path=str(rel),
            type="directory" if child.is_dir() else "file",
            size=child.stat().st_size if child.is_file() else None,
            previewable=child.is_file() and suffix in _PREVIEW_SUFFIXES,
            description=_TOP_DESCRIPTIONS.get(child.name) if base == root else None,
            children=_artifact_nodes(root, child) if child.is_dir() else [],
        )
        nodes.append(node)
    return nodes
