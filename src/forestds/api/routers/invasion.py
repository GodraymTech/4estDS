"""外来入侵物种（互花米草等）监测工作台 API 路由。"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ...db import reader, writer
from ...invasion.segmenter import InvasionPatchRecord, export_invasion_patches
from ..deps import get_db_url
from ..schemas import (
    InvasionIngestRequest,
    InvasionPatchesSaveRequest,
    InvasionPatchStatusUpdate,
)

router = APIRouter(prefix="/invasion", tags=["invasion"])


@router.get("/tracts", summary="列出外来入侵种监测地块与时相统计列表")
def get_invasion_tracts(
    include_all: bool = Query(False, description="是否包含非入侵检测命名的全部地块"),
    db_url: str | None = Depends(get_db_url),
) -> list[dict[str, Any]]:
    return reader.list_invasion_tracts(url=db_url, include_all_tracts=include_all)


@router.get("/patches", summary="获取指定地块/时相/Run 的入侵斑块 GeoJSON 与 KPI 汇总")
def get_invasion_patches(
    tract_phase_pk: str | None = Query(None),
    tract_id: str | None = Query(None),
    phase_id: str | None = Query(None),
    run_id: str | None = Query(None),
    tiff_id: str | None = Query(None),
    db_url: str | None = Depends(get_db_url),
) -> dict[str, Any]:
    return reader.fetch_invasion_patches(
        tract_phase_pk=tract_phase_pk,
        tract_id=tract_id,
        phase_id=phase_id,
        run_id=run_id,
        tiff_id=tiff_id,
        url=db_url,
    )


@router.patch("/patches/{patch_uid}", summary="更新单个入侵斑块的除治状态或物种属性")
def patch_invasion_status(
    patch_uid: str,
    body: InvasionPatchStatusUpdate,
    db_url: str | None = Depends(get_db_url),
) -> dict[str, Any]:
    try:
        updated = writer.update_invasion_patch_status(
            patch_uid,
            management_status=body.management_status,
            species=body.species,
            notes=body.notes,
            url=db_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail=f"入侵斑块不存在: {patch_uid}")
    return updated


@router.post("/patches/save", summary="批量保存/替换工作台交互编辑后的入侵斑块集合")
def save_invasion_patches(
    body: InvasionPatchesSaveRequest,
    db_url: str | None = Depends(get_db_url),
) -> dict[str, Any]:
    features = body.geojson.get("features") if isinstance(body.geojson, dict) else []
    if not isinstance(features, list):
        raise HTTPException(status_code=400, detail="geojson.features 必须为数组")
    try:
        save_res = writer.save_invasion_patches_collection(
            tract_phase_pk=body.tract_phase_pk,
            features=features,
            run_id=body.run_id,
            tiff_id=body.tiff_id,
            default_species=body.default_species,
            mode=body.mode,
            url=db_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated_fc = reader.fetch_invasion_patches(
        tract_phase_pk=body.tract_phase_pk,
        run_id=save_res.get("run_id"),
        url=db_url,
    )
    return {
        **save_res,
        "collection": updated_fc,
    }


@router.post("/ingest", summary="将外部矢量图层转化入库为正式入侵种斑块记录")
def ingest_external_invasion_layer(
    body: InvasionIngestRequest,
    db_url: str | None = Depends(get_db_url),
) -> dict[str, Any]:
    features = body.geojson.get("features") if isinstance(body.geojson, dict) else []
    if not isinstance(features, list) or not features:
        raise HTTPException(status_code=400, detail="导入的矢量图层不包含有效要素")

    from ...db.schema import get_db_connection

    conn = get_db_connection(db_url)
    try:
        tp_row = None
        if body.tiff_id:
            tp_row = conn.execute(
                "SELECT tp.tract_phase_pk, tp.phase_id, tp.tract_id FROM tiffs tf "
                "JOIN tract_phases tp ON tp.tract_phase_pk = tf.tract_phase_pk "
                "WHERE tf.tiff_id=? AND (? IS NULL OR tf.phase_id=?) LIMIT 1",
                (body.tiff_id, body.phase_id or None, body.phase_id or None),
            ).fetchone()
    finally:
        conn.close()

    if tp_row:
        registered_tract_id = tp_row["tract_id"]
        tp_pk = tp_row["tract_phase_pk"]
        resolved_phase_id = tp_row["phase_id"]
    else:
        norm_tract_id = writer.normalize_invasion_tract_id(body.tract_id)
        registered_tract_id = writer.ensure_tract(
            phase_id=body.phase_id,
            tract_id=norm_tract_id,
            city=body.city,
            county=body.county,
            town=body.town,
            url=db_url,
        )
        conn = get_db_connection(db_url)
        try:
            tp_row = conn.execute(
                "SELECT tract_phase_pk, phase_id FROM tract_phases WHERE tract_id=? ORDER BY phase_id DESC LIMIT 1",
                (registered_tract_id,),
            ).fetchone()
        finally:
            conn.close()
        if not tp_row:
            raise HTTPException(status_code=500, detail="无法创建或定位入侵种地块时相记录")
        tp_pk = tp_row["tract_phase_pk"]
        resolved_phase_id = tp_row["phase_id"]

    save_res = writer.save_invasion_patches_collection(
        tract_phase_pk=tp_pk,
        features=features,
        tiff_id=body.tiff_id,
        default_species=body.species,
        mode=body.mode,
        url=db_url,
    )
    updated_fc = reader.fetch_invasion_patches(
        tract_phase_pk=tp_pk,
        tiff_id=body.tiff_id,
        url=db_url,
    )
    return {
        "tract_id": registered_tract_id,
        "phase_id": resolved_phase_id,
        **save_res,
        "collection": updated_fc,
    }


@router.get("/export", summary="导出指定地块/时相的入侵种斑块成果文件 (GeoJSON / Shapefile ZIP / CSV)")
def export_invasion_data(
    tract_phase_pk: str | None = Query(None),
    tract_id: str | None = Query(None),
    phase_id: str | None = Query(None),
    run_id: str | None = Query(None),
    fmt: str = Query("geojson", description="导出格式: geojson | shp | csv"),
    db_url: str | None = Depends(get_db_url),
) -> Response:
    fc_data = reader.fetch_invasion_patches(
        tract_phase_pk=tract_phase_pk,
        tract_id=tract_id,
        phase_id=phase_id,
        run_id=run_id,
        url=db_url,
    )
    features = fc_data.get("features") or []
    records: list[InvasionPatchRecord] = []
    label_tract = tract_id or "入侵种斑块"
    label_phase = phase_id or ""

    for feat in features:
        props = feat.get("properties") or {}
        if props.get("tract_id"):
            label_tract = str(props["tract_id"])
        if props.get("phase_id"):
            label_phase = str(props["phase_id"])
        records.append(
            InvasionPatchRecord(
                patch_id=str(props.get("patch_id") or "SP_0001"),
                species=str(props.get("species") or "互花米草 (Spartina alterniflora)"),
                confidence=float(props.get("confidence") or 1.0),
                area_m2=float(props.get("area_m2") or 0.0),
                area_hm2=float(props.get("area_hm2") or 0.0),
                perimeter_m=float(props.get("perimeter_m") or 0.0),
                shape_index=float(props.get("shape_index") or 1.0),
                source_levels=str(props.get("source_levels") or ""),
                management_status=str(props.get("management_status") or "pending"),
                polygon_wgs84=feat.get("geometry"),
                center_lng=float(props.get("center_lng") or 0.0),
                center_lat=float(props.get("center_lat") or 0.0),
                properties=props,
            )
        )

    fmt_clean = fmt.lower().strip()
    base_stem = f"{label_tract}_{label_phase}_invasion" if label_phase else f"{label_tract}_invasion"
    with tempfile.TemporaryDirectory(prefix="inv_export_") as tmp_dir:
        out_base = Path(tmp_dir) / base_stem
        if fmt_clean in ("shp", "shapefile", "zip"):
            target_file = export_invasion_patches(
                records, out_base, crs_wkt="EPSG:4326", export_format="shp", zip_shapefile=True
            )
            media_type = "application/zip"
            dl_name = f"{base_stem}.zip"
        elif fmt_clean == "csv":
            target_file = export_invasion_patches(
                records, out_base, crs_wkt="EPSG:4326", export_format="csv"
            )
            media_type = "text/csv; charset=utf-8"
            dl_name = f"{base_stem}.csv"
        else:
            target_file = export_invasion_patches(
                records, out_base, crs_wkt="EPSG:4326", export_format="geojson"
            )
            media_type = "application/geo+json; charset=utf-8"
            dl_name = f"{base_stem}.geojson"

        content = target_file.read_bytes()

    encoded_name = quote(dl_name)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
        },
    )
