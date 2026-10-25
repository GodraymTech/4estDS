"""影像资产台账端点。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from loguru import logger as log

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile

from ...db import writer
from ...db.schema import init_db, resolve_db_path
from ...geo.admin import (
    UNKNOWN_CITY,
    UNKNOWN_COUNTY,
    UNKNOWN_TOWN,
    default_tract_id,
    inspect_image_center,
    normalize_city,
    normalize_county,
    region_id as make_region_id,
    split_region_id,
)
from ...utils.input_inspect import inspect_input_path
from ...utils.input_inspect import normalize_user_path
from ..deps import get_db_url
from .geo import AmapConfigError, AmapServiceError, reverse_admin
from ..schemas import (
    AssetCogCancelOut,
    AssetCogCancelRequest,
    AssetCogConvertOut,
    AssetCogConvertRequest,
    AssetCogStatusOut,
    AssetDiskUsageOut,
    AssetTaskCreateRequest,
    AssetTaskStateOut,
    AssetDeletePreview,
    AssetInspectOut,
    AssetInspectRequest,
    AssetPatch,
    AssetRow,
    AssetTiffCreate,
    ServerFileItem,
    ServerFileBrowseOut,
    VectorInspectOut,
    VectorInspectRequest,
    VectorImportOut,
    VectorImportRequest,
    ParsedVectorLayerOut,
    CustomVectorLayerCreate,
    CustomVectorLayerUpdate,
    CustomVectorLayerItem,
    CustomVectorLayerDetailOut,
    VectorExportShapefileRequest,
)

router = APIRouter(prefix="/assets", tags=["assets"])


def _connect(url: str | None) -> sqlite3.Connection:
    init_db(url)
    from ...db.schema import get_db_connection
    return get_db_connection(url)


def _loads(raw: str | None, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _latest_path(raw: str | None) -> str | None:
    data = _loads(raw, {})
    if not isinstance(data, dict) or not data:
        return None
    key = sorted(str(k) for k in data.keys())[-1]
    value = data.get(key)
    return str(value) if value else None


def _image_stem(path_or_name: str | None) -> str | None:
    if not path_or_name:
        return None
    return Path(path_or_name).stem


def _display_user_path(path: str | Path | None) -> str | None:
    if path is None:
        return None
    text = str(path)
    if text.startswith("/mnt/") and len(text) > 7 and text[6] == "/":
        drive = text[5].upper()
        rest = text[7:].replace("/", "\\")
        return f"{drive}:\\{rest}"
    return text


@router.get("", response_model=list[AssetRow], summary="影像资产台账")
def list_assets(db_url: str | None = Depends(get_db_url)) -> list[AssetRow]:
    from ...db import reader

    out: list[AssetRow] = []
    for row in reader.list_tiffs(url=db_url):
        city = row.get("city")
        county = row.get("county")
        if (not city or not county) and row.get("region_id"):
            city, county = split_region_id(row["region_id"])

        tiff_type = row.get("tiff_type")
        estimated_cog_seconds = None
        if tiff_type and tiff_type != "COG" and tiff_type != "invalid":
            from ...preprocess.cog import estimate_cog_seconds
            estimated_cog_seconds = estimate_cog_seconds(
                row.get("pixel_width"), row.get("pixel_height")
            )

        file_size_gb: float | None = None
        file_exists: bool = False
        source_path = row.get("source_path")
        if source_path:
            try:
                norm_p = normalize_user_path(source_path)
                p = Path(norm_p)
                if p.is_file():
                    file_exists = True
                    try:
                        file_size_gb = round(p.stat().st_size / (1024 ** 3), 2)
                    except OSError:
                        file_size_gb = None
            except Exception:
                file_exists = False

        if file_size_gb is None and row.get("pixel_width") and row.get("pixel_height"):
            # 如果源文件不在本地，从分辨率粗略估算解压 Raw Byte 大小 (3 通道 uint8)
            raw_bytes = int(row["pixel_width"]) * int(row["pixel_height"]) * int(row.get("band_count") or 3)
            file_size_gb = round(raw_bytes / (1024 ** 3), 2)

        is_converting = False
        if source_path:
            try:
                from ...preprocess.cog import get_cog_task_status
                norm_p = str(Path(normalize_user_path(source_path)).expanduser().resolve())
                task_st = get_cog_task_status(norm_p)
                if task_st.get("is_converting") or norm_p in _active_cog_locks or source_path in _active_cog_locks:
                    is_converting = True
            except Exception:
                pass

        out.append(
            AssetRow(
                city=city,
                county=county,
                town=row.get("town"),
                region_id=row.get("region_id"),
                tract_pk=row.get("tract_pk"),
                tract_id=row.get("tract_id"),
                tract_phase_pk=row.get("tract_phase_pk"),
                phase_id=row.get("phase_id"),
                tiff_id=row.get("tiff_id"),
                image_name=_image_stem(row.get("file_name")),
                source_path=row.get("source_path"),
                tiff_type=tiff_type,
                active_run_id=row.get("active_run_id"),
                run_id=row.get("run_id"),
                run_count=int(row.get("run_count") or 0),
                run_status_counts=row.get("run_status_counts") or {},
                active_run_status=row.get("active_run_status"),
                status=row.get("status") or "未检测",
                footprint_area_hm2=row.get("footprint_area_hm2"),
                area_hm2=(row.get("area_hm2") if (row.get("area_hm2") is not None and row.get("area_hm2") > 0) else (row.get("footprint_area_hm2") or row.get("tiff_effective_area_hm2"))),
                geo_area=(row.get("area_hm2") if (row.get("area_hm2") is not None and row.get("area_hm2") > 0) else (row.get("footprint_area_hm2") or row.get("tiff_effective_area_hm2"))),
                observation_count=int(row.get("observation_count") or 0),
                invasion_patch_count=int(row.get("invasion_patch_count") or 0),
                invasion_area_hm2=float(row.get("invasion_area_hm2") or 0.0),
                inferred_types=row.get("inferred_types") or [],
                note=str(row.get("note") or ""),
                tag=row.get("tag") or [],
                active_run_model_arch=row.get("active_run_model_arch"),
                detected_at=row.get("detected_at"),
                pixel_width=row.get("pixel_width"),
                pixel_height=row.get("pixel_height"),
                estimated_cog_seconds=estimated_cog_seconds,
                file_size_gb=file_size_gb,
                is_converting=is_converting,
                file_exists=file_exists,
                effective_area_hm2=row.get("tiff_effective_area_hm2") if row.get("tiff_effective_area_hm2") is not None else row.get("area_hm2"),
                tract_area_hm2=row.get("effective_area_hm2"),
                tract_phase_area_hm2=row.get("tract_phase_area_hm2"),
            )
        )
    return out


@router.post("/inspect-image", response_model=AssetInspectOut, summary="检查影像行政区划与时间属性")
def inspect_asset_image(body: AssetInspectRequest) -> AssetInspectOut:
    lng = body.lng
    lat = body.lat
    normalized_path: str | None = None
    image = None
    inspect_error: str | None = None
    exists = False
    tiff_type: str | None = None
    tiff_type_label: str | None = None
    suggested_cog_path: str | None = None
    if body.input_path:
        normalized_path = normalize_user_path(body.input_path)
        try:
            kind, path, images = inspect_input_path(body.input_path)
        except FileNotFoundError as exc:
            inspect_error = str(exc)
        except ValueError as exc:
            inspect_error = str(exc)
        else:
            exists = True
            if kind != "file" or not images:
                inspect_error = "请录入单张 TIFF/影像文件"
            else:
                image = images[0]
                normalized_path = str(path)
                lng, lat = inspect_image_center(normalized_path)
                if path.suffix.lower() in {".tif", ".tiff"}:
                    from ...preprocess.cog import (
                        TIFF_FORMAT_LABELS,
                        TIFF_INVALID,
                        inspect_tiff_error,
                        inspect_tiff_format,
                        is_tiff_tile_ready,
                    )

                    tiff_type = inspect_tiff_format(path)
                    tiff_type_label = TIFF_FORMAT_LABELS.get(tiff_type, tiff_type)
                    if tiff_type == TIFF_INVALID:
                        inspect_error = inspect_tiff_error(path) or "TIFF 无法被 GDAL/rasterio 读取"
                    if tiff_type != TIFF_INVALID and not is_tiff_tile_ready(tiff_type):
                        suggested_cog_path = str(path.parent / f"{path.stem}_cog.tif")

    geo_error: str | None = None
    try:
        admin = reverse_admin(lng, lat)
        city, county, town = admin.city, admin.county, admin.town
    except (AmapConfigError, AmapServiceError) as exc:
        city, county, town = "未知市", UNKNOWN_COUNTY, UNKNOWN_TOWN
        geo_error = str(exc)
    fallback_name = Path(normalized_path).name if normalized_path else None
    fallback_stem = _image_stem(fallback_name)

    estimated_cog_seconds = None
    if image and tiff_type and tiff_type != "COG" and tiff_type != "invalid":
        from ...preprocess.cog import estimate_cog_seconds
        estimated_cog_seconds = estimate_cog_seconds(image.width, image.height)

    return AssetInspectOut(
        input_path=body.input_path,
        normalized_path=normalized_path,
        exists=exists,
        inspect_error=inspect_error,
        image_name=fallback_stem,
        suggested_tract_id=(
            default_tract_id(image.path) if image else (default_tract_id(normalized_path) if normalized_path else None)
        ),
        suggested_phase_id=image.phase_id if image else None,
        city=city,
        county=county,
        town=town,
        region_id=make_region_id(city, county),
        lng=lng,
        lat=lat,
        width=image.width if image else None,
        height=image.height if image else None,
        crs_epsg=image.crs_epsg if image else None,
        tiff_type=tiff_type,
        tiff_type_label=tiff_type_label,
        cog_required=bool(tiff_type and suggested_cog_path),
        suggested_cog_path=suggested_cog_path,
        suggested_cog_display_path=_display_user_path(suggested_cog_path),
        geo_error=geo_error,
        estimated_cog_seconds=estimated_cog_seconds,
    )


@router.get("/disk-usage", response_model=AssetDiskUsageOut, summary="获取指定路径或默认受管目录的磁盘空间容量")
def get_asset_disk_usage(target_dir: str | None = Query(None, description="目标目录路径")) -> AssetDiskUsageOut:
    from ...preprocess.asset_tasks import get_disk_space_info
    info = get_disk_space_info(target_dir)
    return AssetDiskUsageOut(**info)


@router.post("/tasks", response_model=AssetTaskStateOut, summary="提交异步资产任务 (COG转码/OVR构建/文件移动)")
def create_asset_task(body: AssetTaskCreateRequest, db_url: str | None = Depends(get_db_url)) -> AssetTaskStateOut:
    from ...preprocess.asset_tasks import AssetTaskManager
    mgr = AssetTaskManager()

    active_existing = mgr.get_active_task_for_tiff(body.phase_id, body.tiff_id)
    if active_existing:
        raise HTTPException(
            status_code=409,
            detail=f"该资产正在执行后台优化或迁移任务 ({active_existing.task_id}, {active_existing.status})，请勿重复提交",
        )

    if body.task_type == "convert_cog":
        state = mgr.submit_convert_cog(
            phase_id=body.phase_id,
            tiff_id=body.tiff_id,
            source_path=body.source_path,
            target_mode=body.target_mode or "local",
            custom_target_dir=body.custom_target_dir,
            db_url=db_url,
        )
    elif body.task_type == "build_ovr":
        state = mgr.submit_build_ovr(
            phase_id=body.phase_id,
            tiff_id=body.tiff_id,
            source_path=body.source_path,
            db_url=db_url,
        )
    elif body.task_type == "move_file":
        if not body.target_dir:
            raise HTTPException(status_code=400, detail="移动文件任务必须指定 target_dir")
        state = mgr.submit_move_file(
            phase_id=body.phase_id,
            tiff_id=body.tiff_id,
            source_path=body.source_path,
            target_dir=body.target_dir,
            db_url=db_url,
        )
    else:
        raise HTTPException(status_code=400, detail=f"不支持的资产任务类型: {body.task_type}")

    return AssetTaskStateOut(**state.to_dict())


@router.get("/tasks/active", response_model=list[AssetTaskStateOut], summary="获取当前所有处于运行或排队状态的资产任务")
def list_active_asset_tasks() -> list[AssetTaskStateOut]:
    from ...preprocess.asset_tasks import AssetTaskManager
    active = AssetTaskManager().list_active_tasks()
    return [AssetTaskStateOut(**t.to_dict()) for t in active]


@router.get("/tasks/{task_id}", response_model=AssetTaskStateOut, summary="查询单个资产任务状态与进度")
def get_asset_task_status(task_id: str) -> AssetTaskStateOut:
    from ...preprocess.asset_tasks import AssetTaskManager
    task = AssetTaskManager().get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"未找到资产任务: {task_id}")
    return AssetTaskStateOut(**task.to_dict())


@router.post("/tasks/{task_id}/cancel", summary="取消/强杀指定的资产维护任务")
def cancel_asset_task_endpoint(task_id: str) -> dict[str, Any]:
    from ...preprocess.asset_tasks import AssetTaskManager
    cancelled = AssetTaskManager().cancel_task(task_id)
    return {"task_id": task_id, "cancelled": cancelled, "message": "已成功取消任务" if cancelled else "任务不存在或已完成"}


@router.get("/cog-status", response_model=AssetCogStatusOut, summary="获取指定 TIFF 的物理真实转码进度与 ETA")
def get_asset_cog_status(path: str = Query(..., description="TIFF 源文件路径")) -> AssetCogStatusOut:
    from ...preprocess.cog import get_cog_task_status
    normalized = normalize_user_path(path)
    res = get_cog_task_status(normalized)
    return AssetCogStatusOut(**res)


_active_cog_locks: set[str] = set()


@router.post("/convert-cog", response_model=AssetCogConvertOut, summary="将单个 TIFF 转为严格 COG")
def convert_asset_cog(body: AssetCogConvertRequest, db_url: str | None = Depends(get_db_url)) -> AssetCogConvertOut:
    from ...preprocess.cog import (
        TIFF_COG,
        TIFF_FORMAT_LABELS,
        inspect_tiff_format,
        prepared_cog_path,
        calculate_exact_effective_ratio,
    )
    from ...db.writer import _compute_tiff_metadata

    normalized = normalize_user_path(body.input_path)
    path = Path(normalized).expanduser().resolve()
    lock_key = str(path)

    if lock_key in _active_cog_locks:
        raise HTTPException(status_code=409, detail="该文件正在转码中，请勿重复操作")

    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"TIFF 不存在: {path}")
    if path.suffix.lower() not in {".tif", ".tiff"}:
        raise HTTPException(status_code=415, detail="只支持 tif/tiff 单文件转换")

    _active_cog_locks.add(lock_key)
    try:
        source_type = inspect_tiff_format(path)
        cog_path, prepared_type = prepared_cog_path(path, force=True)
        if prepared_type != TIFF_COG:
            raise HTTPException(status_code=500, detail=f"COG 转换失败: {prepared_type}")
    finally:
        _active_cog_locks.discard(lock_key)

    # 【方案B】：转码成功后，100% 精准更新数据库里的物理数据与有效面积
    if prepared_type == TIFF_COG:
        try:
            exact_ratio = calculate_exact_effective_ratio(cog_path)
            tiff_meta = _compute_tiff_metadata(
                cog_path,
                phase_id="00000000",
                tract_phase_pk="dummy",
            )
            if tiff_meta:
                exact_effective_area = None
                if tiff_meta.get("footprint_area_hm2") is not None:
                    exact_effective_area = round(tiff_meta["footprint_area_hm2"] * exact_ratio, 4)

                conn = _connect(db_url)
                try:
                    # 匹配包含该 TIFF 文件路径的行
                    rows = conn.execute(
                        "SELECT tiff_id, phase_id, tract_phase_pk FROM tiffs "
                        "WHERE path_versions LIKE ? OR path_versions LIKE ?",
                        (f"%{str(path)}%", f"%{body.input_path}%")
                    ).fetchall()
                    for r in rows:
                        t_id = r["tiff_id"]
                        ph_id = r["phase_id"]
                        tp_pk = r["tract_phase_pk"]

                        tp_row = conn.execute(
                            "SELECT tract_pk FROM tract_phases WHERE tract_phase_pk=?",
                            (tp_pk,)
                        ).fetchone()

                        # 更新 tiffs 表数据属性与精确有效面积
                        conn.execute(
                            "UPDATE tiffs SET "
                            "path_versions=?, tiff_type=?, "
                            "pixel_width=?, pixel_height=?, footprint_area_hm2=?, "
                            "area_hm2=?, updated_at=datetime('now') "
                            "WHERE tiff_id=? AND phase_id=?",
                            (
                                json.dumps([str(x) for x in tiff_meta["path_versions"]]) if isinstance(tiff_meta["path_versions"], (list, tuple)) else str(tiff_meta["path_versions"]),
                                "COG",
                                tiff_meta["pixel_width"],
                                tiff_meta["pixel_height"],
                                tiff_meta.get("footprint_area_hm2"),
                                exact_effective_area,
                                t_id,
                                ph_id,
                            )
                        )
                    conn.commit()
                finally:
                    conn.close()
        except Exception as e:
            log.warning("转 COG 后更新数据库失败: {}", e)

    return AssetCogConvertOut(
        input_path=body.input_path,
        source_path=str(path),
        source_display_path=_display_user_path(path) or str(path),
        cog_path=str(cog_path),
        cog_display_path=_display_user_path(cog_path) or str(cog_path),
        tiff_type=prepared_type,
        tiff_type_label=TIFF_FORMAT_LABELS[prepared_type],
        converted=str(path.resolve()) != str(cog_path.resolve()) or source_type != TIFF_COG,
    )


@router.post("/cancel-cog", response_model=AssetCogCancelOut, summary="取消/终止指定 TIFF 的 COG 转码任务")
def cancel_asset_cog(body: AssetCogCancelRequest) -> AssetCogCancelOut:
    from ...preprocess.cog import cancel_cog_task

    normalized = normalize_user_path(body.input_path)
    path = Path(normalized).expanduser().resolve()
    lock_key = str(path)

    for k in (lock_key, body.input_path, str(path.resolve()), normalized):
        if k:
            _active_cog_locks.discard(k)
    cancelled = True

    task_cancelled = cancel_cog_task(path) or cancel_cog_task(body.input_path)
    cancelled = cancelled or task_cancelled

    msg = "已终止该 TIFF 的 COG 转码任务并释放锁" if cancelled else "该文件未在转码中"
    log.info("手动终止 COG 转码: path={} cancelled={}", body.input_path, cancelled)
    return AssetCogCancelOut(message=msg, cancelled=cancelled)


@router.post("/tiffs", response_model=list[AssetRow], summary="手动录入 TIFF")
def create_tiff_asset(body: AssetTiffCreate, db_url: str | None = Depends(get_db_url)) -> list[AssetRow]:
    inspected = inspect_asset_image(AssetInspectRequest(input_path=body.input_path))
    if inspected.inspect_error:
        raise HTTPException(status_code=400, detail=inspected.inspect_error)
    tract_id = body.tract_id or inspected.suggested_tract_id or default_tract_id(body.input_path)
    phase_id = body.phase_id or inspected.suggested_phase_id or "00000000"
    city = body.city or inspected.city
    county = body.county or inspected.county
    town = body.town or inspected.town
    image_path = inspected.normalized_path or body.input_path
    writer.ensure_tract(
        phase_id,
        tract_id,
        url=db_url,
        city=city,
        county=county,
        town=town,
        image_path=image_path,
    )
    image_name = _image_stem(body.image_name or inspected.image_name or image_path)
    if image_name or body.note is not None or body.tag is not None:
        conn = _connect(db_url)
        try:
            tiff_row = conn.execute(
                "SELECT tiff_id, note, tag FROM tiffs WHERE phase_id=? AND (path_versions LIKE ? OR path_versions LIKE ?) ORDER BY updated_at DESC LIMIT 1",
                (phase_id, f"%{image_path}%", f"%{body.input_path}%"),
            ).fetchone()
            if tiff_row:
                next_note = body.note.strip() if body.note is not None else (tiff_row["note"] or "")
                existing_tags = _loads(tiff_row["tag"], [])
                if not isinstance(existing_tags, list):
                    existing_tags = []
                if body.tag is not None:
                    merged_tags: list[str] = [str(t).strip() for t in existing_tags if str(t).strip()]
                    for t in body.tag:
                        clean_t = str(t).strip()
                        if clean_t and clean_t not in merged_tags:
                            merged_tags.append(clean_t)
                    next_tag_json = _dump(merged_tags)
                else:
                    next_tag_json = _dump(existing_tags)
                conn.execute(
                    "UPDATE tiffs SET file_name=COALESCE(?, file_name), note=?, tag=?, updated_at=datetime('now') "
                    "WHERE phase_id=? AND tiff_id=?",
                    (image_name, next_note, next_tag_json, phase_id, tiff_row["tiff_id"]),
                )
            conn.commit()
        finally:
            conn.close()

    if body.vector_path and body.vector_path.strip():
        conn = _connect(db_url)
        try:
            tiff_row = conn.execute(
                "SELECT tiff_id FROM tiffs WHERE phase_id=? AND (path_versions LIKE ? OR path_versions LIKE ?)",
                (phase_id, f"%{image_path}%", f"%{body.input_path}%"),
            ).fetchone()
            if tiff_row:
                from ...tasks.vector_import import import_vector_to_tiff
                norm_v = normalize_user_path(body.vector_path.strip())
                import_vector_to_tiff(
                    phase_id=phase_id,
                    tiff_id=tiff_row["tiff_id"],
                    vector_path=norm_v,
                    db_url=db_url,
                )
        except Exception as exc:
            log.warning("录入 TIFF 时自动导入场外矢量失败: err={}", exc)
        finally:
            conn.close()

    return list_assets(db_url)


@router.post("/tiffs/inspect-vector", response_model=VectorInspectOut, summary="预检外部矢量文件(路径)")
def inspect_vector_asset(body: VectorInspectRequest) -> VectorInspectOut:
    from ...tasks.vector_import import inspect_vector_file
    try:
        norm_p = normalize_user_path(body.vector_path)
        res = inspect_vector_file(norm_p, layer=body.layer)
        return VectorInspectOut(
            filename=res.filename,
            feature_count=res.feature_count,
            geometry_types=res.geometry_types,
            source_crs=res.source_crs,
            columns=res.columns,
            matched_species_col=res.matched_species_col,
            matched_crown_col=res.matched_crown_col,
            matched_height_col=res.matched_height_col,
            layers=res.layers,
            warnings=res.warnings,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"矢量预检失败: {exc}")


@router.post("/tiffs/upload-inspect-vector", response_model=VectorInspectOut, summary="上传并预检矢量文件")
async def upload_and_inspect_vector_asset(
    file: UploadFile = File(...),
    layer: str | None = Form(None),
) -> VectorInspectOut:
    import shutil
    import tempfile
    from ...tasks.vector_import import inspect_vector_file

    suffix = Path(file.filename or "").suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)
    try:
        res = inspect_vector_file(tmp_path, layer=layer)
        return VectorInspectOut(
            filename=file.filename or res.filename,
            feature_count=res.feature_count,
            geometry_types=res.geometry_types,
            source_crs=res.source_crs,
            columns=res.columns,
            matched_species_col=res.matched_species_col,
            matched_crown_col=res.matched_crown_col,
            matched_height_col=res.matched_height_col,
            layers=res.layers,
            warnings=res.warnings,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"矢量文件解析失败: {exc}")
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


@router.post("/tiffs/{phase_id}/{tiff_id}/import-vector", response_model=VectorImportOut, summary="导入场外矢量到 TIFF 资产(路径)")
def import_vector_asset(
    phase_id: str,
    tiff_id: str,
    body: VectorImportRequest,
    db_url: str | None = Depends(get_db_url),
) -> VectorImportOut:
    from ...tasks.vector_import import import_vector_to_tiff
    try:
        norm_p = normalize_user_path(body.vector_path)
        res = import_vector_to_tiff(
            phase_id=phase_id,
            tiff_id=tiff_id,
            vector_path=norm_p,
            layer=body.layer,
            default_crown_diameter_m=body.default_crown_diameter_m,
            default_species=body.default_species,
            default_confidence=body.default_confidence,
            force=body.force,
            db_url=db_url,
        )
        return VectorImportOut(
            run_id=res.run_id,
            phase_id=res.phase_id,
            tiff_id=res.tiff_id,
            feature_count=res.feature_count,
            point_count=res.point_count,
            polygon_count=res.polygon_count,
            species_counts=res.species_counts,
            total_crown_area_m2=res.total_crown_area_m2,
            warnings=res.warnings,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/tiffs/{phase_id}/{tiff_id}/upload-vector", response_model=VectorImportOut, summary="上传并导入场外矢量到 TIFF 资产")
async def upload_and_import_vector_asset(
    phase_id: str,
    tiff_id: str,
    file: UploadFile = File(...),
    layer: str | None = Form(None),
    default_crown_diameter_m: float = Form(1.5),
    default_species: str = Form("TREE"),
    default_confidence: float = Form(1.0),
    force: bool = Form(False),
    db_url: str | None = Depends(get_db_url),
) -> VectorImportOut:
    import shutil
    import tempfile
    from ...tasks.vector_import import import_vector_to_tiff

    suffix = Path(file.filename or "").suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)
    try:
        res = import_vector_to_tiff(
            phase_id=phase_id,
            tiff_id=tiff_id,
            vector_path=tmp_path,
            layer=layer,
            default_crown_diameter_m=default_crown_diameter_m,
            default_species=default_species,
            default_confidence=default_confidence,
            force=force,
            db_url=db_url,
        )
        return VectorImportOut(
            run_id=res.run_id,
            phase_id=res.phase_id,
            tiff_id=res.tiff_id,
            feature_count=res.feature_count,
            point_count=res.point_count,
            polygon_count=res.polygon_count,
            species_counts=res.species_counts,
            total_crown_area_m2=res.total_crown_area_m2,
            warnings=res.warnings,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


@router.patch("/tracts/{tract_pk}", response_model=list[AssetRow], summary="修改地块")
def patch_tract(tract_pk: str, body: AssetPatch, db_url: str | None = Depends(get_db_url)) -> list[AssetRow]:
    conn = _connect(db_url)
    try:
        row = conn.execute("SELECT * FROM tracts WHERE tract_pk=?", (tract_pk,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="地块不存在")
        city = body.city or row["city"]
        county = body.county or row["county"]
        town = body.town or row["town"]
        tract_id = body.tract_id or row["tract_id"]
        region_id = make_region_id(city, county)
        conn.execute(
            "UPDATE tracts SET region_id=?, city=?, county=?, town=?, tract_id=?, updated_at=datetime('now') WHERE tract_pk=?",
            (region_id, city, county, town, tract_id, tract_pk),
        )
        conn.execute(
            "UPDATE tract_phases SET region_id=?, tract_id=?, updated_at=datetime('now') WHERE tract_pk=?",
            (region_id, tract_id, tract_pk),
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        if "UNIQUE constraint failed" in str(e):
            raise HTTPException(status_code=409, detail="该行政区下已存在同名地块")
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {e}")
    finally:
        conn.close()
    return list_assets(db_url)


def _resolve_tract_target(conn: sqlite3.Connection, phase_id: str, tiff_id: str, body: AssetPatch) -> tuple[str, str]:
    """返回 (当前地块 tract_pk, 目标地块 tract_pk)。

    若请求体提供了市/县/地块名/乡镇，则按目标身份查找或创建地块并返回其 tract_pk；
    若未提供任何地块字段，则目标地块即为当前地块。
    """
    current = conn.execute(
        "SELECT tr.tract_pk, tr.city, tr.county, tr.town, tr.tract_id FROM tiffs tf "
        "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
        "JOIN tracts tr ON tr.tract_pk=tp.tract_pk "
        "WHERE tf.phase_id=? AND tf.tiff_id=?",
        (phase_id, tiff_id),
    ).fetchone()
    if current is None:
        raise HTTPException(status_code=404, detail="TIFF 不存在")
    current_pk = current["tract_pk"]
    if not any((body.city, body.county, body.town, body.tract_id)):
        return current_pk, current_pk

    city = normalize_city(body.city or current["city"])
    county = normalize_county(body.county or current["county"])
    town = body.town or current["town"]
    tract_name = (body.tract_id or current["tract_id"]).strip()
    target_pk = writer.ensure_tract_identity(
        conn,
        region_id=make_region_id(city, county),
        tract_id=tract_name,
        city=city,
        county=county,
        town=town,
    )
    return current_pk, target_pk


@router.patch("/tiffs/{phase_id}/{tiff_id}", response_model=list[AssetRow], summary="修改 TIFF")
def patch_tiff(
    phase_id: str,
    tiff_id: str,
    body: AssetPatch,
    db_url: str | None = Depends(get_db_url),
) -> list[AssetRow]:
    import re

    # 迁移影像时需改写 runs/tree_observations 上的复合外键 (tiff_id, phase_id)；须在任何写入前关闭外键检查。
    conn = _connect(db_url)
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        row = conn.execute("SELECT * FROM tiffs WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="TIFF 不存在")
        path_versions = row["path_versions"]
        tiff_type = body.tiff_type
        if body.new_path:
            data = _loads(path_versions, {})
            data[Path(body.new_path).name + ":" + str(len(data) + 1)] = body.new_path
            path_versions = _dump(data)
            if not tiff_type:
                from ...preprocess.cog import inspect_tiff_format

                tiff_type = inspect_tiff_format(normalize_user_path(body.new_path))
        image_name = _image_stem(body.image_name) if body.image_name else None

        new_phase_id = phase_id
        if body.phase_id:
            new_phase_id = writer._normalize_phase_id(body.phase_id)
            if not re.match(r"^\d{8}$", new_phase_id):
                raise HTTPException(status_code=400, detail="时相格式无效，须为 8 位数字（如 20260711）")

        current_tract_pk, target_tract_pk = _resolve_tract_target(conn, phase_id, tiff_id, body)
        next_note = body.note if body.note is not None else (row["note"] if "note" in row.keys() else "")
        if body.tag is not None:
            clean_tags: list[str] = []
            for t in body.tag:
                ct = str(t).strip()
                if ct and ct not in clean_tags:
                    clean_tags.append(ct)
            next_tag_json = _dump(clean_tags)
        else:
            next_tag_json = row["tag"] if "tag" in row.keys() else "[]"
        next_inf_status = body.inference_status if body.inference_status is not None else row["inference_status"]

        conn.execute(
            "UPDATE tiffs SET file_name=COALESCE(?, file_name), path_versions=?, "
            "tiff_type=COALESCE(?, tiff_type), inference_status=COALESCE(?, inference_status), "
            "note=?, tag=?, updated_at=datetime('now') "
            "WHERE phase_id=? AND tiff_id=?",
            (image_name, path_versions, tiff_type, next_inf_status, next_note, next_tag_json, phase_id, tiff_id),
        )
        if target_tract_pk != current_tract_pk or new_phase_id != phase_id:
            writer.relocate_tiff(
                conn,
                phase_id=phase_id,
                tiff_id=tiff_id,
                target_tract_pk=target_tract_pk,
                target_phase_id=new_phase_id,
            )
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        if "UNIQUE constraint failed" in str(e):
            raise HTTPException(status_code=409, detail="修改后的时相下已存在该 TIFF 资产")
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {e}")
    except ValueError as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()
    return list_assets(db_url)


@router.delete("/tiffs/{phase_id}/{tiff_id}", response_model=list[AssetRow], summary="删除 TIFF")
def delete_tiff(
    phase_id: str,
    tiff_id: str,
    force: bool = Query(False),
    db_url: str | None = Depends(get_db_url),
) -> list[AssetRow]:
    conn = _connect(db_url)
    try:
        row = conn.execute(
            "SELECT tract_phase_pk FROM tiffs WHERE phase_id=? AND tiff_id=?",
            (phase_id, tiff_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="TIFF 不存在")
        tract_phase_pk = row["tract_phase_pk"]
        tract_row = conn.execute(
            "SELECT tract_pk FROM tract_phases WHERE tract_phase_pk=?",
            (tract_phase_pk,),
        ).fetchone()
        tract_pk = tract_row["tract_pk"] if tract_row else None
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM tree_observations WHERE phase_id=? AND tiff_id=?",
            (phase_id, tiff_id),
        ).fetchone()["c"]
        if int(count) > 0 and not force:
            raise HTTPException(status_code=409, detail=f"将移除 {count} 株推理结果、观测和相关运行记录，再次确认")
        conn.execute("DELETE FROM tree_observations WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id))
        conn.execute("DELETE FROM invasion_patches WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id))
        conn.execute("DELETE FROM runs WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id))
        conn.execute("DELETE FROM tiffs WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id))
        phase_children = conn.execute(
            "SELECT COUNT(*) AS c FROM tiffs WHERE tract_phase_pk=?",
            (tract_phase_pk,),
        ).fetchone()["c"]
        if int(phase_children) == 0:
            conn.execute("DELETE FROM tract_phases WHERE tract_phase_pk=?", (tract_phase_pk,))
        if tract_pk:
            tract_children = conn.execute(
                "SELECT COUNT(*) AS c FROM tract_phases WHERE tract_pk=?",
                (tract_pk,),
            ).fetchone()["c"]
            if int(tract_children) == 0:
                conn.execute("DELETE FROM tracts WHERE tract_pk=?", (tract_pk,))
            else:
                from ...db.writer import update_tract_geom_from_tiffs
                update_tract_geom_from_tiffs(conn, tract_pk)
        conn.commit()
    finally:
        conn.close()
    return list_assets(db_url)


@router.get(
    "/tiffs/{phase_id}/{tiff_id}/delete-preview",
    response_model=AssetDeletePreview,
    summary="预览删除 TIFF 的影响范围",
)
def preview_delete_tiff(
    phase_id: str,
    tiff_id: str,
    db_url: str | None = Depends(get_db_url),
) -> AssetDeletePreview:
    conn = _connect(db_url)
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM tiffs WHERE phase_id=? AND tiff_id=?",
            (phase_id, tiff_id),
        ).fetchone()
        if not row or int(row["c"] or 0) == 0:
            raise HTTPException(status_code=404, detail="TIFF 不存在")
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM tree_observations WHERE phase_id=? AND tiff_id=?",
            (phase_id, tiff_id),
        ).fetchone()["c"]
    finally:
        conn.close()
    return AssetDeletePreview(
        phase_id=phase_id,
        tiff_id=tiff_id,
        observation_count=int(count or 0),
        requires_confirmation=bool(count),
    )


@router.get("/browse-files", response_model=ServerFileBrowseOut, summary="浏览服务器本地文件与目录")
def browse_files(
    path: str | None = Query(None),
    extensions: str | None = Query(None, description="逗号分隔的扩展名白名单，留空则包含所有常见 GIS 矢量、影像与压缩包"),
) -> ServerFileBrowseOut:
    import os
    selected_path = None
    if not path:
        target_path = Path("/").resolve()
    else:
        norm_p = normalize_user_path(path)
        target_path = Path(norm_p).resolve()

    if not target_path.exists():
        raise HTTPException(status_code=404, detail="路径不存在")
    if target_path.is_file():
        selected_path = str(target_path)
        target_path = target_path.parent
    elif not target_path.is_dir():
        raise HTTPException(status_code=400, detail="指定路径不是有效的目录或文件")

    if extensions:
        allowed_exts = {f".{ext.strip().lstrip('.').lower()}" for ext in extensions.split(",") if ext.strip()}
    else:
        allowed_exts = {
            # 常见影像与高程栅格
            ".tif", ".tiff", ".img", ".png", ".jpg", ".jpeg", ".dem", ".dsm",
            # 常见 GIS 矢量格式
            ".shp", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb",
            # 点云与常用打包
            ".las", ".laz", ".zip", ".tar", ".gz",
        }

    items = []
    try:
        for entry in os.scandir(target_path):
            if entry.name.startswith("."):
                continue
            is_dir = entry.is_dir()
            
            if not is_dir:
                ext = Path(entry.name).suffix.lower()
                if ext not in allowed_exts:
                    continue

            try:
                stat = entry.stat()
                size = stat.st_size
            except OSError:
                size = None

            items.append(
                ServerFileItem(
                    name=entry.name,
                    path=str(Path(entry.path).absolute()),
                    is_dir=is_dir,
                    size=size,
                )
            )
    except PermissionError:
        raise HTTPException(status_code=403, detail="没有权限访问该目录")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    items.sort(key=lambda x: (not x.is_dir, x.name.lower()))
    
    parent_path = str(target_path.parent) if target_path != target_path.parent else None

    return ServerFileBrowseOut(
        current_path=str(target_path),
        parent_path=parent_path,
        selected_path=selected_path,
        items=items,
    )


@router.post("/vector/parse", response_model=ParsedVectorLayerOut, summary="解析服务端矢量文件为 GeoJSON")
def parse_vector_endpoint(body: VectorInspectRequest) -> ParsedVectorLayerOut:
    from ...tasks.vector_import import parse_vector_to_wgs84_geojson
    try:
        norm_p = normalize_user_path(body.vector_path)
        res = parse_vector_to_wgs84_geojson(norm_p, layer=body.layer)
        return ParsedVectorLayerOut(
            layer_name=res.layer_name,
            feature_count=res.feature_count,
            geometry_types=res.geometry_types,
            source_crs=res.source_crs,
            bbox=res.bbox,
            geojson=res.geojson,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"矢量解析失败: {exc}")


@router.post("/vector/upload-parse", response_model=ParsedVectorLayerOut, summary="上传并解析矢量文件为 GeoJSON")
async def upload_and_parse_vector_endpoint(
    file: UploadFile = File(...),
    layer: str | None = Form(None),
) -> ParsedVectorLayerOut:
    import shutil
    import tempfile
    from ...tasks.vector_import import parse_vector_to_wgs84_geojson

    suffix = Path(file.filename or "").suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)
    try:
        res = parse_vector_to_wgs84_geojson(tmp_path, layer=layer)
        display_name = layer or (file.filename or res.layer_name)
        return ParsedVectorLayerOut(
            layer_name=display_name,
            feature_count=res.feature_count,
            geometry_types=res.geometry_types,
            source_crs=res.source_crs,
            bbox=res.bbox,
            geojson=res.geojson,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"矢量上传解析失败: {exc}")
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


VECTOR_STORAGE_DIR = Path("data/vector_layers").resolve()
VECTOR_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


@router.get("/custom-vectors", response_model=list[CustomVectorLayerItem], summary="获取所有自定义通用矢量资产与入侵种检测库图层")
def list_custom_vectors_endpoint(db_url: str | None = Depends(get_db_url)) -> list[CustomVectorLayerItem]:
    from ...db.schema import get_db_connection
    conn = get_db_connection(db_url)
    try:
        rows = conn.execute(
            "SELECT layer_id, name, category, tract_id, feature_count, geometry_types, bbox_json, style_json, file_size_bytes, created_at, updated_at "
            "FROM custom_vector_layers ORDER BY updated_at DESC"
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                CustomVectorLayerItem(
                    layer_id=r["layer_id"],
                    name=r["name"],
                    category=r["category"],
                    tract_id=r["tract_id"] if "tract_id" in r.keys() else None,
                    feature_count=r["feature_count"],
                    geometry_types=json.loads(r["geometry_types"] or "[]"),
                    bbox=json.loads(r["bbox_json"]) if r["bbox_json"] else None,
                    style_config=json.loads(r["style_json"] or "{}"),
                    file_size_bytes=r["file_size_bytes"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
            )

        # 同时列出表3: 入侵种检测库 (invasion_patches) 中的矢量斑块集合
        inv_rows = conn.execute(
            """
            SELECT
                ip.tract_phase_pk,
                COALESCE(ip.tiff_id, '') AS tiff_id,
                MAX(ip.phase_id) AS phase_id,
                COUNT(*) AS feature_count,
                MIN(ip.created_at) AS created_at,
                MAX(ip.created_at) AS updated_at,
                SUM(LENGTH(ip.polygon_geom)) AS approx_bytes,
                tp.tract_id,
                tp.tract_pk,
                tf.file_name,
                tf.footprint_bbox
            FROM invasion_patches ip
            LEFT JOIN tract_phases tp ON tp.tract_phase_pk = ip.tract_phase_pk
            LEFT JOIN tiffs tf ON tf.tract_phase_pk = ip.tract_phase_pk AND tf.tiff_id = ip.tiff_id
            GROUP BY ip.tract_phase_pk, COALESCE(ip.tiff_id, '')
            ORDER BY MAX(ip.created_at) DESC
            """
        ).fetchall()
        for ir in inv_rows:
            tp_pk = ir["tract_phase_pk"]
            tid = ir["tiff_id"] or ""
            layer_id = f"inv__{tp_pk}__{tid}"
            stem = _image_stem(ir["file_name"]) or tid or ir["tract_id"] or tp_pk
            phase_label = ir["phase_id"] or ""
            layer_name = f"{stem} · 入侵斑块 ({phase_label})" if phase_label else f"{stem} · 入侵斑块"
            bbox_val = json.loads(ir["footprint_bbox"]) if ir["footprint_bbox"] else None
            out.append(
                CustomVectorLayerItem(
                    layer_id=layer_id,
                    name=layer_name,
                    category="入侵种检测库",
                    tract_id=ir["tract_id"] or ir["tract_pk"],
                    feature_count=int(ir["feature_count"] or 0),
                    geometry_types=["Polygon"],
                    bbox=bbox_val,
                    style_config={},
                    file_size_bytes=int(ir["approx_bytes"] or 0),
                    created_at=ir["created_at"] or "",
                    updated_at=ir["updated_at"] or "",
                )
            )
        return out
    finally:
        conn.close()


@router.post("/custom-vectors", response_model=CustomVectorLayerItem, summary="保存矢量图层到通用资产库")
def create_custom_vector_endpoint(
    body: CustomVectorLayerCreate,
    db_url: str | None = Depends(get_db_url),
) -> CustomVectorLayerItem:
    import uuid
    from datetime import datetime, timezone
    from shapely.geometry import shape
    from ...db.schema import get_db_connection

    features = body.geojson.get("features", [])
    geom_types = set()
    bounds_list = []

    for f in features:
        geom = f.get("geometry")
        if geom:
            g_type = geom.get("type")
            if g_type:
                geom_types.add(g_type)
            try:
                s = shape(geom)
                if not s.is_empty:
                    bounds_list.append(s.bounds)
            except Exception:
                pass

    total_bbox = None
    if bounds_list:
        min_x = min(b[0] for b in bounds_list)
        min_y = min(b[1] for b in bounds_list)
        max_x = max(b[2] for b in bounds_list)
        max_y = max(b[3] for b in bounds_list)
        total_bbox = [round(min_x, 6), round(min_y, 6), round(max_x, 6), round(max_y, 6)]

    layer_id = f"vec_{uuid.uuid4().hex[:10]}"
    file_path = VECTOR_STORAGE_DIR / f"{layer_id}.geojson"

    content_str = json.dumps(body.geojson, ensure_ascii=False)
    file_path.write_text(content_str, encoding="utf-8")
    file_size = len(content_str.encode("utf-8"))

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = get_db_connection(db_url)
    tract_id_val = body.tract_id.strip() if body.tract_id and body.tract_id.strip() else None
    with conn:
        conn.execute(
            "INSERT INTO custom_vector_layers "
            "(layer_id, name, category, tract_id, feature_count, geometry_types, bbox_json, style_json, file_path, source_crs, file_size_bytes, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                layer_id,
                body.name,
                body.category,
                tract_id_val,
                len(features),
                json.dumps(sorted(list(geom_types))),
                json.dumps(total_bbox) if total_bbox else None,
                json.dumps(body.style_config, ensure_ascii=False),
                str(file_path),
                body.source_crs,
                file_size,
                now,
                now,
            ),
        )

    return CustomVectorLayerItem(
        layer_id=layer_id,
        name=body.name,
        category=body.category,
        tract_id=tract_id_val,
        feature_count=len(features),
        geometry_types=sorted(list(geom_types)),
        bbox=total_bbox,
        style_config=body.style_config,
        file_size_bytes=file_size,
        created_at=now,
        updated_at=now,
    )


@router.get("/custom-vectors/{layer_id}", response_model=CustomVectorLayerDetailOut, summary="获取指定自定义矢量或入侵种检测库图层的完整内容")
def get_custom_vector_endpoint(layer_id: str, db_url: str | None = Depends(get_db_url)) -> CustomVectorLayerDetailOut:
    from ...db.schema import get_db_connection

    if layer_id.startswith("inv__"):
        from shapely.geometry import shape
        from ...db import reader

        parts = layer_id.split("__", 2)
        if len(parts) < 2:
            raise HTTPException(status_code=400, detail="无效的入侵种图层 ID")
        tp_pk = parts[1]
        tid = parts[2] if len(parts) >= 3 and parts[2] else None
        fc = reader.fetch_invasion_patches(tract_phase_pk=tp_pk, tiff_id=tid, url=db_url)
        feats = fc.get("features") or []
        if not feats:
            raise HTTPException(status_code=404, detail="指定的入侵种斑块图层不存在")

        bounds_list = []
        for f in feats:
            geom = f.get("geometry")
            if geom:
                try:
                    s = shape(geom)
                    if not s.is_empty:
                        bounds_list.append(s.bounds)
                except Exception:
                    pass
        total_bbox = None
        if bounds_list:
            total_bbox = [
                round(min(b[0] for b in bounds_list), 6),
                round(min(b[1] for b in bounds_list), 6),
                round(max(b[2] for b in bounds_list), 6),
                round(max(b[3] for b in bounds_list), 6),
            ]
        first_props = feats[0].get("properties") or {}
        tract_id_val = first_props.get("tract_id")
        phase_id_val = first_props.get("phase_id") or ""
        created_at_val = first_props.get("created_at") or ""

        conn = get_db_connection(db_url)
        try:
            tf_row = None
            if tid:
                tf_row = conn.execute(
                    "SELECT file_name FROM tiffs WHERE tract_phase_pk=? AND tiff_id=? LIMIT 1",
                    (tp_pk, tid),
                ).fetchone()
            stem = (_image_stem(tf_row["file_name"]) if tf_row else None) or tid or tract_id_val or tp_pk
        finally:
            conn.close()

        layer_name = f"{stem} · 入侵斑块 ({phase_id_val})" if phase_id_val else f"{stem} · 入侵斑块"
        geojson_obj = {"type": "FeatureCollection", "features": feats}
        raw_bytes = len(json.dumps(geojson_obj, ensure_ascii=False).encode("utf-8"))
        return CustomVectorLayerDetailOut(
            layer_id=layer_id,
            name=layer_name,
            category="入侵种检测库",
            tract_id=tract_id_val,
            feature_count=len(feats),
            geometry_types=["Polygon"],
            bbox=total_bbox,
            style_config={},
            file_size_bytes=raw_bytes,
            created_at=created_at_val,
            updated_at=created_at_val,
            geojson=geojson_obj,
        )

    conn = get_db_connection(db_url)
    row = conn.execute(
        "SELECT * FROM custom_vector_layers WHERE layer_id = ?",
        (layer_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="指定的矢量图层不存在")

    file_p = Path(row["file_path"])
    if not file_p.exists():
        raise HTTPException(status_code=404, detail="图层实体文件已丢失")

    geojson_data = json.loads(file_p.read_text(encoding="utf-8"))

    return CustomVectorLayerDetailOut(
        layer_id=row["layer_id"],
        name=row["name"],
        category=row["category"],
        tract_id=row["tract_id"] if "tract_id" in row.keys() else None,
        feature_count=row["feature_count"],
        geometry_types=json.loads(row["geometry_types"] or "[]"),
        bbox=json.loads(row["bbox_json"]) if row["bbox_json"] else None,
        style_config=json.loads(row["style_json"] or "{}"),
        file_size_bytes=row["file_size_bytes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        geojson=geojson_data,
    )


@router.patch("/custom-vectors/{layer_id}", response_model=CustomVectorLayerItem, summary="修改自定义矢量图层元数据")
def update_custom_vector_endpoint(
    layer_id: str,
    body: CustomVectorLayerUpdate,
    db_url: str | None = Depends(get_db_url),
) -> CustomVectorLayerItem:
    from ...db.schema import get_db_connection

    conn = get_db_connection(db_url)
    row = conn.execute(
        "SELECT * FROM custom_vector_layers WHERE layer_id = ?",
        (layer_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="指定的矢量图层不存在")

    new_name = body.name.strip() if body.name is not None and body.name.strip() else row["name"]
    new_cat = body.category.strip() if body.category is not None and body.category.strip() else row["category"]
    new_tract_id = row["tract_id"] if "tract_id" in row.keys() else None
    if body.tract_id is not None:
        new_tract_id = body.tract_id.strip() if body.tract_id.strip() else None

    new_style_json = (
        json.dumps(body.style_config, ensure_ascii=False) if body.style_config is not None else row["style_json"]
    )
    now = datetime.now(timezone.utc).isoformat()

    with conn:
        conn.execute(
            """
            UPDATE custom_vector_layers
            SET name = ?, category = ?, tract_id = ?, style_json = ?, updated_at = ?
            WHERE layer_id = ?
            """,
            (new_name, new_cat, new_tract_id, new_style_json, now, layer_id),
        )

    updated_row = conn.execute(
        "SELECT * FROM custom_vector_layers WHERE layer_id = ?",
        (layer_id,),
    ).fetchone()

    return CustomVectorLayerItem(
        layer_id=updated_row["layer_id"],
        name=updated_row["name"],
        category=updated_row["category"],
        tract_id=updated_row["tract_id"] if "tract_id" in updated_row.keys() else None,
        feature_count=updated_row["feature_count"],
        geometry_types=json.loads(updated_row["geometry_types"] or "[]"),
        bbox=json.loads(updated_row["bbox_json"]) if updated_row["bbox_json"] else None,
        style_config=json.loads(updated_row["style_json"] or "{}"),
        file_size_bytes=updated_row["file_size_bytes"],
        created_at=updated_row["created_at"],
        updated_at=updated_row["updated_at"],
    )


@router.delete("/custom-vectors/{layer_id}", summary="删除自定义矢量图层或入侵种检测库斑块集合")
def delete_custom_vector_endpoint(layer_id: str, db_url: str | None = Depends(get_db_url)):
    from ...db.schema import get_db_connection
    conn = get_db_connection(db_url)
    if layer_id.startswith("inv__"):
        parts = layer_id.split("__", 2)
        if len(parts) < 2:
            conn.close()
            raise HTTPException(status_code=400, detail="无效的入侵种图层 ID")
        tp_pk = parts[1]
        tid = parts[2] if len(parts) >= 3 and parts[2] else None
        try:
            with conn:
                if tid:
                    conn.execute(
                        "DELETE FROM invasion_patches WHERE tract_phase_pk=? AND tiff_id=?",
                        (tp_pk, tid),
                    )
                else:
                    conn.execute(
                        "DELETE FROM invasion_patches WHERE tract_phase_pk=? AND (tiff_id IS NULL OR tiff_id='')",
                        (tp_pk,),
                    )
        finally:
            conn.close()
        return {"status": "ok", "deleted_layer_id": layer_id}

    row = conn.execute(
        "SELECT file_path FROM custom_vector_layers WHERE layer_id = ?",
        (layer_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="图层不存在")

    file_p = Path(row["file_path"])
    with conn:
        conn.execute("DELETE FROM custom_vector_layers WHERE layer_id = ?", (layer_id,))

    if file_p.exists():
        try:
            file_p.unlink()
        except OSError:
            pass

    return {"status": "ok", "deleted_layer_id": layer_id}


@router.post("/vector/export-shapefile", summary="将 GeoJSON 转换为 ESRI Shapefile 并以 zip 打包下载")
def export_shapefile_endpoint(
    body: VectorExportShapefileRequest,
    background_tasks: BackgroundTasks,
):
    import re
    import tempfile
    import shutil
    import zipfile
    import geopandas as gpd
    from fastapi.responses import FileResponse

    features = body.geojson.get("features", [])
    if not features:
        raise HTTPException(status_code=400, detail="GeoJSON 中没有要素数据")

    temp_dir = Path(tempfile.mkdtemp(prefix="shp_export_"))
    clean_stem = re.sub(r'[\\/*?:"<>|]', "_", body.name.replace(".shp", "").replace(".zip", "").strip()) or "layer"
    shp_path = temp_dir / f"{clean_stem}.shp"

    try:
        gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
        if gdf.empty:
            raise ValueError("矢量数据不包含任何要素")

        # 1. 过滤同质几何类型，避免 Shapefile 不支持混合类型导致崩溃
        geom_types = gdf.geometry.type.unique()
        if len(geom_types) > 1:
            # 统计各类型要素数量，保留主流几何类型
            type_counts = gdf.geometry.type.value_counts()
            dominant_type = type_counts.index[0]
            gdf = gdf[gdf.geometry.type == dominant_type]

        # 2. 字段名 10 字符截断与冲突去重映射（ESRI DBF 强制标准）
        col_rename_map = {}
        used_cols = set()
        for col in gdf.columns:
            if col == "geometry":
                continue
            base = col[:10]
            candidate = base
            counter = 1
            while candidate in used_cols:
                suffix = f"_{counter}"
                candidate = f"{base[:10 - len(suffix)]}{suffix}"
                counter += 1
            used_cols.add(candidate)
            if candidate != col:
                col_rename_map[col] = candidate

        if col_rename_map:
            gdf = gdf.rename(columns=col_rename_map)

        gdf.to_file(shp_path, driver="ESRI Shapefile", encoding="utf-8")

        # 3. 显式写入 .cpg 编码声明文件，确保 ArcGIS 等打开时中文绝不乱码
        cpg_path = temp_dir / f"{clean_stem}.cpg"
        cpg_path.write_text("UTF-8\n", encoding="utf-8")

        zip_path = temp_dir / f"{clean_stem}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in temp_dir.iterdir():
                if f != zip_path and f.is_file():
                    zf.write(f, arcname=f.name)

        background_tasks.add_task(shutil.rmtree, temp_dir, ignore_errors=True)

        return FileResponse(
            path=str(zip_path),
            filename=f"{clean_stem}.zip",
            media_type="application/zip",
        )
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Shapefile 打包导出失败: {exc}")
