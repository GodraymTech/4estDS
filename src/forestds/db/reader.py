"""Read helpers for the tract -> phase -> TIFF -> observation schema."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from loguru import logger as log

from .schema import get_db_connection, init_db, resolve_db_path


def _connect(url: str | None) -> sqlite3.Connection:
    init_db(url)
    return get_db_connection(url)


def _rows_to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]


def _loads(raw: str | None, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _latest_path(raw: str | None) -> str | None:
    data = _loads(raw, {})
    if not isinstance(data, dict) or not data:
        return None
    key = sorted(str(k) for k in data.keys())[-1]
    return data.get(key)


def _parse_wkt_point(wkt: str | None) -> tuple[float, float] | None:
    if not wkt or not isinstance(wkt, str) or "POINT" not in wkt.upper():
        return None
    try:
        inner = wkt[wkt.index("(") + 1: wkt.rindex(")")]
        parts = inner.replace(",", " ").split()
        return float(parts[0]), float(parts[1])
    except (ValueError, IndexError):
        return None


def _parse_wkt_polygon_centroid(wkt: str | None) -> tuple[float, float] | None:
    if not wkt or "POLYGON" not in wkt.upper() or "EMPTY" in wkt.upper():
        return None
    try:
        inner = wkt[wkt.index("((") + 2 : wkt.rindex("))")]
        coords: list[tuple[float, float]] = []
        for item in inner.split(","):
            parts = item.strip().split()
            if len(parts) >= 2:
                coords.append((float(parts[0]), float(parts[1])))
        if len(coords) > 1 and coords[0] == coords[-1]:
            coords = coords[:-1]
        if not coords:
            return None
        if len(coords) < 3:
            return (
                sum(p[0] for p in coords) / len(coords),
                sum(p[1] for p in coords) / len(coords),
            )
        pts = coords + [coords[0]]
        signed_area = 0.0
        cx = 0.0
        cy = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            cross = x0 * y1 - x1 * y0
            signed_area += cross
            cx += (x0 + x1) * cross
            cy += (y0 + y1) * cross
        if abs(signed_area) < 1e-12:
            return (
                sum(p[0] for p in coords) / len(coords),
                sum(p[1] for p in coords) / len(coords),
            )
        area = signed_area * 0.5
        return cx / (6 * area), cy / (6 * area)
    except (ValueError, IndexError):
        return None


def _looks_like_lnglat(x: float, y: float) -> bool:
    return -180 <= x <= 180 and -90 <= y <= 90


def _to_wgs84(x: float, y: float, tract: dict) -> tuple[float, float] | None:
    if tract.get("crs_epsg") == 4326 or _looks_like_lnglat(x, y):
        return x, y

    crs_epsg = tract.get("crs_epsg")
    crs_wkt = tract.get("crs_wkt")
    if not crs_epsg and not crs_wkt:
        return None

    try:
        from rasterio.crs import CRS
        from rasterio.warp import transform

        src_crs = CRS.from_epsg(int(crs_epsg)) if crs_epsg else CRS.from_wkt(crs_wkt)
        lngs, lats = transform(src_crs, "EPSG:4326", [x], [y])
        lng, lat = float(lngs[0]), float(lats[0])
        if _looks_like_lnglat(lng, lat):
            return lng, lat
    except Exception as exc:  # noqa: BLE001
        log.debug("地块中心点坐标转换失败: tract={} err={}", tract.get("tract_id"), exc)
    return None


def _base_tract_query(where: str = "") -> str:
    return (
        "SELECT tr.tract_pk, tr.region_id, tr.city, tr.county, tr.town, tr.tract_id, tr.boundary_geom, tr.boundary_geom_cent, "
        "tr.effective_geom, tr.effective_area_hm2, tr.effective_source, tf.area_hm2 AS tiff_effective_area_hm2, "
        "tr.coverage_status AS tract_coverage_status, tr.notes, tr.created_at, tr.updated_at, "
        "tp.tract_phase_pk, tp.phase_id, tr.coverage_status, tf.active_run_id, "
        "tf.tiff_id, tf.file_name, tf.path_versions, tf.multisource_path_versions, "
        "tf.tiff_type, tf.footprint_geom, tf.footprint_bbox, tf.center_geom, tf.crs_epsg, tf.crs_wkt, tf.geotransform, "
        "tf.pixel_width, tf.pixel_height, tf.gsd, tf.footprint_area_hm2, tf.area_hm2, tf.band_count, "
        "tf.dtype, tf.nodata, tf.inference_status "
        "FROM tracts tr "
        "LEFT JOIN tract_phases tp ON tp.tract_phase_pk = ("
        "  SELECT tp2.tract_phase_pk FROM tract_phases tp2 "
        "  WHERE tp2.tract_pk = tr.tract_pk "
        "  ORDER BY EXISTS(SELECT 1 FROM tiffs tf3 WHERE tf3.tract_phase_pk=tp2.tract_phase_pk AND tf3.active_run_id IS NOT NULL) DESC, "
        "  tp2.phase_id DESC LIMIT 1"
        ") "
        "LEFT JOIN tiffs tf ON tf.rowid = ("
        "  SELECT tf2.rowid FROM tiffs tf2 "
        "  WHERE tf2.tract_phase_pk = tp.tract_phase_pk "
        "  ORDER BY (tf2.active_run_id IS NOT NULL) DESC, tf2.created_at DESC LIMIT 1"
        ") "
        f"{where}"
    )


def _phase_tract_query(where: str = "") -> str:
    return (
        "SELECT tr.tract_pk, tr.region_id, tr.city, tr.county, tr.town, tr.tract_id, tr.boundary_geom, tr.boundary_geom_cent, "
        "tr.effective_geom, tr.effective_area_hm2, tr.effective_source, tf.area_hm2 AS tiff_effective_area_hm2, "
        "tr.coverage_status AS tract_coverage_status, tr.notes, tr.created_at, tr.updated_at, "
        "tp.tract_phase_pk, tp.phase_id, tp.area_hm2 AS tract_phase_area_hm2, tr.coverage_status, tf.active_run_id, "
        "tf.tiff_id, tf.file_name, tf.path_versions, tf.multisource_path_versions, "
        "tf.tiff_type, tf.footprint_geom, tf.footprint_bbox, tf.center_geom, tf.crs_epsg, tf.crs_wkt, tf.geotransform, "
        "tf.pixel_width, tf.pixel_height, tf.gsd, tf.footprint_area_hm2, tf.area_hm2, tf.band_count, "
        "tf.dtype, tf.nodata, tf.inference_status "
        "FROM tract_phases tp "
        "JOIN tracts tr ON tr.tract_pk = tp.tract_pk "
        "LEFT JOIN tiffs tf ON tf.rowid = ("
        "  SELECT tf2.rowid FROM tiffs tf2 "
        "  WHERE tf2.tract_phase_pk = tp.tract_phase_pk "
        "  ORDER BY (tf2.active_run_id IS NOT NULL) DESC, tf2.created_at DESC LIMIT 1"
        ") "
        f"{where}"
    )


def _tract_row(row: dict) -> dict:
    out = dict(row)
    out["status"] = out.get("coverage_status") or out.get("tract_coverage_status")
    out["source_path"] = _latest_path(out.get("path_versions"))
    center = _parse_wkt_point(out.get("center_geom")) or _parse_wkt_polygon_centroid(out.get("boundary_geom")) or _parse_wkt_point(out.get("boundary_geom_cent"))
    if center and _looks_like_lnglat(center[0], center[1]):
        out["center_lng"], out["center_lat"] = center[0], center[1]
    else:
        out["center_lng"], out["center_lat"] = None, None
    if out.get("footprint_area_hm2") is not None:
        out["geo_area"] = float(out["footprint_area_hm2"]) * 10000.0
    try:
        from shapely.wkt import loads as load_wkt
        from ..effective_area.service import geodesic_area_hm2

        boundary_area = (
            geodesic_area_hm2(load_wkt(out["boundary_geom"]))
            if out.get("boundary_geom")
            else None
        )
    except Exception:
        boundary_area = None
    db_effective = out.get("effective_area_hm2")
    db_tract = out.get("tract_area_hm2")
    if db_tract is None:
        out["tract_area_hm2"] = boundary_area
    out["effective_area_m2"] = (
        float(db_effective) * 10_000.0
        if db_effective is not None
        else None
    )
    return out


def _latest_run_for_tract_conn(conn: sqlite3.Connection, tract_id: str) -> str | None:
    row = conn.execute(
        "SELECT o.run_id FROM tree_observations o "
        "JOIN runs r ON r.run_id = o.run_id "
        "JOIN tract_phases tp ON tp.tract_phase_pk = o.tract_phase_pk "
        "WHERE (tp.tract_id=? OR tp.tract_phase_pk=?) AND r.status='succeeded' "
        "ORDER BY r.started_at DESC LIMIT 1",
        (tract_id, tract_id),
    ).fetchone()
    return row[0] if row else None


def _mean_observation_center(
    conn: sqlite3.Connection,
    tract: dict,
) -> tuple[float, float] | None:
    tract_key = tract.get("tract_phase_pk") or tract.get("tract_id")
    if not tract_key:
        return None
    sql = (
        "SELECT o.center_geom FROM tree_observations o "
        "JOIN tract_phases tp ON tp.tract_phase_pk=o.tract_phase_pk "
        "JOIN tiffs tf ON tf.active_run_id=o.run_id "
        "WHERE (tp.tract_id=? OR tp.tract_phase_pk=?) AND o.center_geom IS NOT NULL"
    )
    params: list[str] = [tract_key, tract_key]
    points = []
    for row in conn.execute(sql, params).fetchall():
        pt = _parse_wkt_point(row["center_geom"])
        if isinstance(pt, tuple) and len(pt) == 2:
            points.append(pt)
    if not points:
        return None
    x = sum(p[0] for p in points) / len(points)
    y = sum(p[1] for p in points) / len(points)
    return _to_wgs84(x, y, tract)


def _enrich_tracts(conn: sqlite3.Connection, tracts: list[dict]) -> list[dict]:
    for tract in tracts:
        tract_key = tract.get("tract_phase_pk") or tract.get("tract_id")
        if tract_key:
            row_count = conn.execute(
                "SELECT COUNT(*) AS c FROM tree_observations o "
                "JOIN tract_phases tp ON tp.tract_phase_pk=o.tract_phase_pk "
                "JOIN tiffs tf ON tf.active_run_id=o.run_id "
                "WHERE (tp.tract_id=? OR tp.tract_phase_pk=?)",
                (tract_key, tract_key),
            ).fetchone()
            tract["observation_count"] = int(row_count["c"]) if row_count else 0
        if tract.get("center_lng") is not None and tract.get("center_lat") is not None:
            continue
        center = _mean_observation_center(conn, tract)
        if center:
            tract["center_lng"] = center[0]
            tract["center_lat"] = center[1]
    return tracts


def get_tract(tract_id: str, *, url: str | None = None) -> dict | None:
    """取单个地块元信息。支持 tract_id 或 tract_pk。"""
    conn = _connect(url)
    try:
        row = conn.execute(
            _phase_tract_query("WHERE tp.tract_phase_pk=? LIMIT 1"),
            (tract_id,),
        ).fetchone()
        if row:
            tracts = _enrich_tracts(conn, [_tract_row(dict(row))])
            return tracts[0] if tracts else None
        row = conn.execute(
            _base_tract_query("WHERE tr.tract_id=? OR tr.tract_pk=? LIMIT 1"),
            (tract_id, tract_id),
        ).fetchone()
        tracts = _enrich_tracts(conn, [_tract_row(dict(row))]) if row else []
    finally:
        conn.close()
    return tracts[0] if tracts else None


def latest_run_for_tract(tract_id: str, *, url: str | None = None) -> str | None:
    """返回地块最近一次有观测的成功 run_id。"""
    conn = _connect(url)
    try:
        return _latest_run_for_tract_conn(conn, tract_id)
    finally:
        conn.close()


def _observation_row(row: dict) -> dict:
    out = dict(row)
    out["crown_area_geo"] = out.get("crown_area_geo_real") or out.get("crown_area_geo_est")
    out["crown_volume_geo"] = out.get("crown_volume_geo_real") or out.get("crown_volume_geo_est")
    return out


def _filter_effective_observations(observations: list[dict]) -> list[dict]:
    """按当前地块有效区域执行中心点过滤；缺少可靠地理点时保守保留。"""
    if not observations:
        return observations
    from shapely.geometry import Point
    from shapely.prepared import prep
    from shapely.wkt import loads as load_wkt

    geometries: dict[str, object] = {}
    # None 表示源 CRS 已是 WGS84；False 表示 CRS 无法解析，必须保守保留记录。
    transformers: dict[tuple[object, object], object | None | bool] = {}
    kept: list[dict] = []
    for item in observations:
        raw_geometry = item.get("_effective_geom") or item.get("_boundary_geom")
        center = _parse_wkt_point(item.get("center_geom"))
        if not raw_geometry or center is None:
            for key in ("_effective_geom", "_boundary_geom", "_crs_epsg", "_crs_wkt"):
                item.pop(key, None)
            kept.append(item)
            continue
        prepared = geometries.get(raw_geometry)
        if prepared is None:
            try:
                geometry = load_wkt(raw_geometry)
                if geometry.is_empty:
                    raise ValueError("empty geometry")
                prepared = prep(geometry)
                geometries[raw_geometry] = prepared
            except Exception:  # noqa: BLE001
                for key in ("_effective_geom", "_boundary_geom", "_crs_epsg", "_crs_wkt"):
                    item.pop(key, None)
                kept.append(item)
                continue
        epsg = item.get("_crs_epsg")
        crs_wkt = item.get("_crs_wkt")
        if not epsg and not crs_wkt:
            center = None
        elif (epsg and int(epsg) != 4326) or (not epsg and crs_wkt):
            transformer_key = (epsg, crs_wkt)
            if transformer_key not in transformers:
                try:
                    from pyproj import CRS, Transformer

                    source = CRS.from_epsg(int(epsg)) if epsg else CRS.from_wkt(str(crs_wkt))
                    transformers[transformer_key] = (
                        None
                        if source.to_epsg() == 4326
                        else Transformer.from_crs(source, 4326, always_xy=True)
                    )
                except Exception:  # noqa: BLE001
                    transformers[transformer_key] = False
            transformer = transformers[transformer_key]
            if transformer is False:
                center = None
            elif transformer is not None:
                try:
                    center = transformer.transform(*center)
                except Exception:  # noqa: BLE001
                    center = None
        keep = center is None or bool(prepared.covers(Point(*center)))
        for key in ("_effective_geom", "_boundary_geom", "_crs_epsg", "_crs_wkt"):
            item.pop(key, None)
        if keep:
            kept.append(item)
    return kept


def fetch_observations(
    *,
    run_id: str | None = None,
    tract_id: str | None = None,
    tiff_id: str | None = None,
    url: str | None = None,
) -> list[dict]:
    """拉取观测记录。run_id / tract_id 至少传一个（可共同限定）。"""
    if not run_id and not tract_id:
        raise ValueError("fetch_observations 需要 run_id 或 tract_id")
    clauses, params = [], []
    if run_id:
        clauses.append("o.run_id=?")
        params.append(run_id)
    if tract_id:
        clauses.append("(tp.tract_id=? OR tp.tract_phase_pk=? OR tp.tract_pk=?)")
        params.extend([tract_id, tract_id, tract_id])
        if not run_id:
            clauses.append(
                "o.run_id IN (SELECT tf.active_run_id FROM tiffs tf "
                "WHERE tf.tract_phase_pk=tp.tract_phase_pk AND tf.active_run_id IS NOT NULL)"
            )
    if tiff_id:
        clauses.append("o.tiff_id=?")
        params.append(tiff_id)
    where = " AND ".join(clauses)
    conn = _connect(url)
    try:
        rows = conn.execute(
            "SELECT o.*, tp.tract_id, tp.region_id, tr.boundary_geom AS _boundary_geom, "
            "tr.effective_geom AS _effective_geom, tf.crs_epsg AS _crs_epsg, tf.crs_wkt AS _crs_wkt, "
            "r.task_type, r.parent_run_id "
            "FROM tree_observations o "
            "JOIN tract_phases tp ON tp.tract_phase_pk=o.tract_phase_pk "
            "JOIN tracts tr ON tr.tract_pk=tp.tract_pk "
            "JOIN runs r ON r.run_id=o.run_id "
            "LEFT JOIN tiffs tf ON tf.tiff_id=o.tiff_id AND tf.phase_id=o.phase_id "
            f"WHERE {where}",
            params,
        ).fetchall()
    finally:
        conn.close()
    obs = [_observation_row(dict(row)) for row in rows]
    obs = _filter_effective_observations(obs)
    log.debug("fetch_observations: {} 条 (run_id={} tract_id={})", len(obs), run_id, tract_id)
    return obs


def get_run(run_id: str, *, url: str | None = None) -> dict | None:
    conn = _connect(url)
    try:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def resolve_tiff_id(
    tract_id: str,
    phase_id: str | None,
    tiff_name: str,
    *,
    url: str | None = None,
) -> str | None:
    """根据地块标识、时相和文件名快速反查 tiff_id。"""
    conn = _connect(url)
    try:
        clauses = ["(tp.tract_id=? OR tp.tract_phase_pk=? OR tp.tract_pk=?)"]
        params = [tract_id, tract_id, tract_id]
        if phase_id:
            clauses.append("tf.phase_id=?")
            params.append(phase_id)
        clauses.append("(tf.file_name=? OR tf.file_name LIKE ?)")
        params.extend([tiff_name, f"{tiff_name}%"])
        row = conn.execute(
            "SELECT tf.tiff_id FROM tiffs tf JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            f"WHERE {' AND '.join(clauses)} LIMIT 1",
            params,
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def list_runs(
    *,
    url: str | None = None,
    task_type: str | None = None,
    phase_id: str | None = None,
    tiff_id: str | None = None,
    parent_run_id: str | None = None,
    top_level_only: bool = True,
    limit: int = 50,
) -> list[dict]:
    conn = _connect(url)
    try:
        try:
            bounded_limit = max(1, min(int(limit), 200))
        except (ValueError, TypeError):
            bounded_limit = 50

        select_sql = (
            "SELECT r.*, "
            "(SELECT COUNT(*) FROM tree_observations o WHERE o.run_id=r.run_id) AS observation_count, "
            "(SELECT COUNT(*) FROM invasion_patches ip WHERE ip.run_id=r.run_id) AS invasion_patch_count, "
            "(SELECT COALESCE(SUM(ip.area_m2) / 10000.0, 0.0) FROM invasion_patches ip WHERE ip.run_id=r.run_id) AS invasion_area_hm2, "
            "tp.tract_id, tf.footprint_area_hm2, tf.area_hm2, tf.effective_area_hm2 "
            "FROM runs r "
            "LEFT JOIN tract_phases tp ON tp.tract_phase_pk = r.tract_phase_pk "
            "LEFT JOIN tiffs tf ON tf.tiff_id=r.tiff_id AND tf.phase_id=r.phase_id "
        )
        clauses: list[str] = []
        params: list[object] = []
        task_types = (
            tuple(part.strip() for part in task_type.split(",") if part.strip())
            if isinstance(task_type, str)
            else ()
        )
        if task_types:
            placeholders = ", ".join("?" for _ in task_types)
            clauses.append(f"r.task_type IN ({placeholders})")
            params.extend(task_types)
        if isinstance(phase_id, str) and phase_id:
            clauses.append("r.phase_id=?")
            params.append(phase_id)
        if isinstance(tiff_id, str) and tiff_id:
            clauses.append("r.tiff_id=?")
            params.append(tiff_id)
        if isinstance(parent_run_id, str) and parent_run_id:
            clauses.append("r.parent_run_id=?")
            params.append(parent_run_id)
        elif top_level_only is True:
            clauses.append("r.parent_run_id IS NULL")

        where = "WHERE " + " AND ".join(clauses) + " " if clauses else ""
        rows = conn.execute(
            select_sql + where + "ORDER BY r.started_at DESC LIMIT ?",
            (*params, bounded_limit),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(rows)


def tract_for_run(run_id: str, *, url: str | None = None) -> str | None:
    conn = _connect(url)
    try:
        row = conn.execute(
            "SELECT tp.tract_id FROM runs r "
            "LEFT JOIN tract_phases tp ON tp.tract_phase_pk=r.tract_phase_pk "
            "WHERE r.run_id=?",
            (run_id,),
        ).fetchone()
        if row and row["tract_id"]:
            return row["tract_id"]
        row = conn.execute(
            "SELECT tp.tract_id FROM tree_observations o "
            "JOIN tract_phases tp ON tp.tract_phase_pk=o.tract_phase_pk "
            "WHERE o.run_id=? LIMIT 1",
            (run_id,),
        ).fetchone()
    finally:
        conn.close()
    return row["tract_id"] if row else None


def list_tracts(*, url: str | None = None) -> list[dict]:
    conn = _connect(url)
    try:
        rows = conn.execute(_phase_tract_query("ORDER BY tp.phase_id DESC, tr.tract_id")).fetchall()
        tracts = _enrich_tracts(conn, [_tract_row(dict(row)) for row in rows])
    finally:
        conn.close()
    return tracts


def list_tiffs(*, url: str | None = None) -> list[dict]:
    """返回全部 TIFF 资产明细，供地图总览与看板按影像维度聚合。"""
    conn = _connect(url)
    try:
        rows = conn.execute(
            "WITH run_aggregate AS ("
            " SELECT tiff_id, phase_id, COUNT(*) AS run_count, "
            " SUM(status='queued') AS queued_count, SUM(status='running') AS running_count, "
            " SUM(status='succeeded') AS succeeded_count, SUM(status='failed') AS failed_count, "
            " SUM(status='canceled') AS canceled_count "
            " FROM runs WHERE task_type IN ('infer', 'review') GROUP BY phase_id, tiff_id"
            ") "
            "SELECT tr.tract_pk, tr.region_id, tr.city, tr.county, tr.town, tr.tract_id, "
            "tr.boundary_geom, tr.boundary_geom_cent, tr.effective_geom, tr.effective_area_hm2, tr.effective_source, "
            "tp.tract_phase_pk, tp.phase_id, tp.area_hm2 AS tract_phase_area_hm2, tf.active_run_id, "
            "tf.tiff_id, tf.file_name, tf.path_versions, tf.tiff_type, tf.footprint_geom, tf.footprint_bbox, "
            "tf.center_geom, tf.crs_epsg, tf.crs_wkt, tf.geotransform, "
            "tf.pixel_width, tf.pixel_height, tf.gsd, tf.footprint_area_hm2, tf.area_hm2, tf.effective_area_hm2, tf.band_count, tf.dtype, tf.nodata, "
            "tf.inference_status, tf.note, tf.tag, tf.effective_area_hm2 AS tiff_effective_area_hm2, tf.created_at, tf.updated_at, "
            "tf.active_run_id AS run_id, ar.status AS active_run_status, ar.task_type AS active_run_task_type, ar.model_arch AS active_run_model_arch, "
            "COALESCE(ar.ended_at, ar.started_at) AS detected_at, "
            "COALESCE(ra.run_count, 0) AS run_count, COALESCE(ra.queued_count, 0) AS queued_count, "
            "COALESCE(ra.running_count, 0) AS running_count, COALESCE(ra.succeeded_count, 0) AS succeeded_count, "
            "COALESCE(ra.failed_count, 0) AS failed_count, COALESCE(ra.canceled_count, 0) AS canceled_count, "
            "(SELECT COUNT(*) FROM tree_observations o WHERE o.tiff_id=tf.tiff_id AND o.phase_id=tf.phase_id AND (o.run_id=tf.active_run_id OR NOT EXISTS (SELECT 1 FROM tree_observations o2 WHERE o2.run_id=tf.active_run_id))) AS observation_count, "
            "(SELECT COUNT(*) FROM invasion_patches ip WHERE (ip.tiff_id=tf.tiff_id AND ip.phase_id=tf.phase_id) OR (ip.tiff_id IS NULL AND ip.tract_phase_pk=tp.tract_phase_pk)) AS invasion_patch_count, "
            "(SELECT COALESCE(SUM(ip.area_m2) / 10000.0, 0.0) FROM invasion_patches ip WHERE (ip.tiff_id=tf.tiff_id AND ip.phase_id=tf.phase_id) OR (ip.tiff_id IS NULL AND ip.tract_phase_pk=tp.tract_phase_pk)) AS invasion_area_hm2, "
            "EXISTS (SELECT 1 FROM runs r WHERE r.tiff_id=tf.tiff_id AND r.phase_id=tf.phase_id AND r.status='succeeded' AND r.task_type IN ('infer', 'review') "
            " AND COALESCE(r.model_arch, '') != 'spartina_seg' "
            " AND COALESCE(r.params_json, '') NOT LIKE '%\"task_type\":\"invasion\"%' AND COALESCE(r.params_json, '') NOT LIKE '%\"task_type\": \"invasion\"%' "
            " AND COALESCE(r.params_json, '') NOT LIKE '%\"task_type\":\"tree_species\"%' AND COALESCE(r.params_json, '') NOT LIKE '%\"task_type\": \"tree_species\"%' "
            " AND COALESCE(r.params_json, '') NOT LIKE '%\"classify_enabled\":true%' AND COALESCE(r.params_json, '') NOT LIKE '%\"classify_enabled\": true%') AS has_tree_only_run, "
            "(EXISTS (SELECT 1 FROM runs r WHERE r.tiff_id=tf.tiff_id AND r.phase_id=tf.phase_id AND r.status='succeeded' AND r.task_type IN ('infer', 'review') "
            " AND (COALESCE(r.params_json, '') LIKE '%\"task_type\":\"tree_species\"%' OR COALESCE(r.params_json, '') LIKE '%\"task_type\": \"tree_species\"%' "
            " OR COALESCE(r.params_json, '') LIKE '%\"classify_enabled\":true%' OR COALESCE(r.params_json, '') LIKE '%\"classify_enabled\": true%')) "
            " OR EXISTS (SELECT 1 FROM tree_observations o WHERE o.tiff_id=tf.tiff_id AND o.phase_id=tf.phase_id AND o.species IS NOT NULL AND o.species != '' AND o.species != 'TREE')) AS has_species_run, "
            "(EXISTS (SELECT 1 FROM invasion_patches ip WHERE (ip.tiff_id=tf.tiff_id AND ip.phase_id=tf.phase_id) OR (ip.tiff_id IS NULL AND ip.tract_phase_pk=tp.tract_phase_pk)) "
            " OR EXISTS (SELECT 1 FROM runs r WHERE r.tiff_id=tf.tiff_id AND r.phase_id=tf.phase_id AND r.status='succeeded' "
            " AND (r.model_arch='spartina_seg' OR COALESCE(r.params_json, '') LIKE '%\"task_type\":\"invasion\"%' OR COALESCE(r.params_json, '') LIKE '%\"task_type\": \"invasion\"%'))) AS has_invasion_run "
            "FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "JOIN tracts tr ON tr.tract_pk=tp.tract_pk "
            "LEFT JOIN runs ar ON ar.run_id=tf.active_run_id "
            "LEFT JOIN run_aggregate ra ON ra.tiff_id=tf.tiff_id AND ra.phase_id=tf.phase_id "
            "ORDER BY tr.tract_id, tp.phase_id DESC, tf.file_name"
        ).fetchall()
    finally:
        conn.close()

    out: list[dict] = []
    for row in rows:
        item = dict(row)
        if item.get("file_name"):
            item["file_name"] = Path(str(item["file_name"])).stem
        source_path = _latest_path(item.get("path_versions"))
        center = None
        if item.get("center_lng") is not None and item.get("center_lat") is not None:
            c = (float(item["center_lng"]), float(item["center_lat"]))
            if _looks_like_lnglat(c[0], c[1]):
                center = c
        if center is None:
            c = _parse_wkt_point(item.get("center_geom"))
            if c and _looks_like_lnglat(c[0], c[1]):
                center = c
        if center is None:
            c = _parse_wkt_polygon_centroid(item.get("footprint_geom"))
            if c and _looks_like_lnglat(c[0], c[1]):
                center = c
        if center is None:
            c = _parse_wkt_point(item.get("boundary_geom_cent"))
            if c and _looks_like_lnglat(c[0], c[1]):
                center = c
        count = int(item.get("observation_count") or 0)
        has_tree_only_run = bool(item.pop("has_tree_only_run", 0))
        has_species_run = bool(item.pop("has_species_run", 0))
        has_invasion_run = bool(item.pop("has_invasion_run", 0))

        status_counts = {
            status_name: int(item.pop(f"{status_name}_count") or 0)
            for status_name in ("queued", "running", "succeeded", "failed", "canceled")
        }
        item["run_status_counts"] = {key: value for key, value in status_counts.items() if value}

        is_import_run = (item.get("active_run_task_type") == "import")
        inferred_types: list[str] = []
        if has_species_run and not is_import_run:
            inferred_types.append("tree_species")
        elif (has_tree_only_run or count > 0) and not is_import_run:
            inferred_types.append("tree_only")
        if has_invasion_run:
            inferred_types.append("invasion")

        if is_import_run and not inferred_types:
            status = ""
            item["run_id"] = None
            item["detected_at"] = None
            has_detection = False
        else:
            if not inferred_types and item.get("active_run_id"):
                inferred_types.append("tree_only")
            status = "已检测" if (inferred_types or item.get("active_run_id")) else "未检测"
            if not inferred_types and not item.get("active_run_id") and (status_counts["queued"] or status_counts["running"]):
                status = "检测中"
            elif not inferred_types and not item.get("active_run_id") and status_counts["failed"]:
                status = "检测失败"
            has_detection = status == "已检测"

        raw_tags = _loads(item.get("tag"), [])
        parsed_tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

        eff_hm2 = item.get("effective_area_hm2") or item.get("area_hm2") or item.get("footprint_area_hm2")
        item.update(
            {
                "source_path": source_path,
                "path_exists": bool(source_path and Path(source_path).expanduser().exists()),
                "center_lng": center[0] if center else None,
                "center_lat": center[1] if center else None,
                "geo_area": float(eff_hm2) * 10000.0 if eff_hm2 is not None else None,
                "status": status,
                "has_detection": has_detection,
                "inferred_types": inferred_types,
                "note": str(item.get("note") or ""),
                "tag": parsed_tags,
            }
        )
        for geom_key in ("footprint_geom", "boundary_geom", "effective_geom"):
            if item.get(geom_key) and isinstance(item[geom_key], str):
                from shapely.wkt import loads as load_wkt
                from shapely.geometry import mapping
                try:
                    item[geom_key] = mapping(load_wkt(item[geom_key]))
                except Exception:
                    pass
        out.append(item)
    return out


def find_cached_tiles(input_path: str, *, url: str | None = None) -> Path | None:
    """查找该图像最近一次成功运行保留的切片目录。"""
    p = Path(input_path)
    resolved = str(p.resolve())
    filename = p.name

    conn = _connect(url)
    try:
        row = conn.execute(
            "SELECT run_id, tiles_dir FROM runs "
            "WHERE status='succeeded' AND tiles_dir IS NOT NULL "
            "AND (input_path=? OR input_path LIKE ?) "
            "ORDER BY CASE WHEN input_path=? THEN 0 ELSE 1 END, started_at DESC LIMIT 1",
            (resolved, f"%/{filename}", resolved),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return None
    td = Path(row["tiles_dir"])
    if td.is_dir() and any(td.glob("*.*")):
        log.warning("命中切片缓存, 无需执行切割: run_id={} tiles_dir={}", row["run_id"], td)
        return td
    log.warning("缓存记录存在变动，但目录已失效: {}", td)
    return None


def active_run_for_tract(tract_id: str, *, url: str | None = None) -> str | None:
    """返回地块当前激活/发布的 run_id。"""
    conn = _connect(url)
    try:
        row = conn.execute(
            "SELECT tf.active_run_id FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "WHERE (tp.tract_id=? OR tp.tract_phase_pk=? OR tp.tract_pk=?) AND tf.active_run_id IS NOT NULL "
            "ORDER BY tp.phase_id DESC, tf.updated_at DESC LIMIT 1",
            (tract_id, tract_id, tract_id),
        ).fetchone()
    finally:
        conn.close()
    return row["active_run_id"] if row else None


def latest_tiff_path_for_tract(tract_id: str, *, url: str | None = None) -> str | None:
    conn = _connect(url)
    try:
        row = conn.execute(
            "SELECT tf.path_versions FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "WHERE (tp.tract_id=? OR tp.tract_phase_pk=? OR tp.tract_pk=?) "
            "ORDER BY tp.phase_id DESC, tf.updated_at DESC LIMIT 1",
            (tract_id, tract_id, tract_id),
        ).fetchone()
    finally:
        conn.close()
    return _latest_path(row["path_versions"]) if row else None


def tiff_path(
    *,
    tract_id: str | None = None,
    phase_id: str | None = None,
    tiff_id: str | None = None,
    file_name: str | None = None,
    tract_phase_pk: str | None = None,
    url: str | None = None,
) -> str | None:
    clauses: list[str] = []
    params: list[str] = []
    if tract_id:
        clauses.append("tp.tract_id=?")
        params.append(tract_id)
    if phase_id:
        clauses.append("tp.phase_id=?")
        params.append(phase_id)
    if tract_phase_pk:
        clauses.append("tp.tract_phase_pk=?")
        params.append(tract_phase_pk)
    if tiff_id:
        clauses.append("tf.tiff_id=?")
        params.append(tiff_id)
    if file_name:
        clauses.append("(tf.file_name=? OR tf.file_name=? OR tf.file_name=? OR tf.file_name LIKE ?)")
        params.extend([file_name, Path(file_name).name, Path(file_name).stem, Path(file_name).stem + ".%"])
    if not clauses:
        return None
    conn = _connect(url)
    try:
        row = conn.execute(
            "SELECT tf.path_versions FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "WHERE " + " AND ".join(clauses) + " "
            "ORDER BY tp.phase_id DESC, tf.updated_at DESC LIMIT 1",
            params,
        ).fetchone()
    finally:
        conn.close()
    return _latest_path(row["path_versions"]) if row else None


def active_runs_for_tract_phase(tract_id: str, *, url: str | None = None) -> list[str]:
    """返回地块时相下每个 TIFF 资产已发布的 run_id 列表。"""
    conn = _connect(url)
    try:
        rows = conn.execute(
            "SELECT tf.active_run_id AS run_id FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "WHERE (tp.tract_id=? OR tp.tract_phase_pk=? OR tp.tract_pk=?) AND tf.active_run_id IS NOT NULL "
            "ORDER BY tf.created_at",
            (tract_id, tract_id, tract_id),
        ).fetchall()
        return [row["run_id"] for row in rows]
    finally:
        conn.close()


def query_tree_observations_paginated(
    *,
    tiff_id: str | None = None,
    run_id: str | None = None,
    phase_id: str | None = None,
    tract_phase_pk: str | None = None,
    tract_id: str | None = None,
    species: str | None = None,
    min_confidence: float | None = None,
    max_confidence: float | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 50,
    sort_by: str = "observation_id",
    sort_order: str = "asc",
    url: str | None = None,
) -> dict:
    """分页查询 tree_observations 列表及过滤元数据。"""
    conn = _connect(url)
    try:
        where_items: list[tuple[str, list[object]]] = []

        if isinstance(tiff_id, str) and tiff_id:
            where_items.append(("o.tiff_id = ?", [tiff_id]))
        if isinstance(run_id, str) and run_id:
            where_items.append(("o.run_id = ?", [run_id]))
        if isinstance(phase_id, str) and phase_id:
            where_items.append(("o.phase_id = ?", [phase_id]))
        if isinstance(tract_phase_pk, str) and tract_phase_pk:
            where_items.append(("o.tract_phase_pk = ?", [tract_phase_pk]))
        if isinstance(tract_id, str) and tract_id:
            where_items.append(("(tp.tract_id = ? OR t.tract_id = ?)", [tract_id, tract_id]))
        if isinstance(species, str) and species:
            where_items.append(("o.species = ?", [species]))
        if isinstance(min_confidence, (int, float)):
            where_items.append(("o.confidence >= ?", [float(min_confidence)]))
        if isinstance(max_confidence, (int, float)):
            where_items.append(("o.confidence <= ?", [float(max_confidence)]))
        if isinstance(keyword, str) and keyword.strip():
            clean_kw = keyword.strip().lstrip("#").strip()
            if clean_kw:
                kw = f"%{clean_kw}%"
                where_items.append((
                    "(CAST(o.observation_id AS TEXT) LIKE ? OR "
                    "CAST(o.individual_id AS TEXT) LIKE ? OR "
                    "o.species LIKE ? OR "
                    "o.tiff_id LIKE ?)",
                    [kw, kw, kw, kw],
                ))

        where_clauses = [item[0] for item in where_items]
        params: list[object] = []
        for item in where_items:
            params.extend(item[1])

        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        # 统计总数
        count_sql = (
            f"SELECT COUNT(*) AS total FROM tree_observations o "
            f"LEFT JOIN tract_phases tp ON o.tract_phase_pk = tp.tract_phase_pk "
            f"LEFT JOIN tracts t ON tp.tract_pk = t.tract_pk "
            f"{where_sql}"
        )
        total_row = conn.execute(count_sql, params).fetchone()
        total = int(total_row["total"]) if total_row else 0

        # 获取该数据集下所有可用树种分类（用于前端下拉筛选）
        species_where_clauses = [
            item[0] for item in where_items if not item[0].startswith("o.species =")
        ]
        species_params: list[object] = []
        for item in where_items:
            if not item[0].startswith("o.species ="):
                species_params.extend(item[1])

        species_where_sql = ("WHERE " + " AND ".join(species_where_clauses)) if species_where_clauses else ""
        species_sql = (
            f"SELECT DISTINCT o.species FROM tree_observations o "
            f"LEFT JOIN tract_phases tp ON o.tract_phase_pk = tp.tract_phase_pk "
            f"LEFT JOIN tracts t ON tp.tract_pk = t.tract_pk "
            f"{species_where_sql} "
            f"ORDER BY o.species"
        )
        species_rows = conn.execute(species_sql, species_params).fetchall()
        available_species = [
            r["species"] for r in species_rows if r["species"] is not None and r["species"] != ""
        ]

        # 排序字段安全白名单映射
        sort_map = {
            "observation_id": "o.observation_id",
            "individual_id": "o.individual_id",
            "species": "o.species",
            "confidence": "o.confidence",
            "height": "o.height",
            "crown_width_geo": "o.crown_width_geo",
            "crown_height_geo": "o.crown_height_geo",
            "crown_area_geo_est": "o.crown_area_geo_est",
            "crown_area_geo_real": "o.crown_area_geo_real",
            "crown_volume_geo_est": "o.crown_volume_geo_est",
            "crown_volume_geo_real": "o.crown_volume_geo_real",
            "source": "o.source",
            "created_at": "o.created_at",
        }
        order_col = sort_map.get(sort_by, "o.observation_id")
        order_dir = "DESC" if str(sort_order).lower() in ("desc", "descend") else "ASC"

        # 分页参数控制
        page = max(1, int(page))
        if page_size == -1:
            limit_clause = ""
        else:
            page_size = max(1, min(100000, int(page_size)))
            offset = (page - 1) * page_size
            limit_clause = f"LIMIT {page_size} OFFSET {offset}"

        query_sql = (
            f"SELECT o.*, COALESCE(t.tract_id, tp.tract_id) AS tract_id, t.city, t.county, t.town "
            f"FROM tree_observations o "
            f"LEFT JOIN tract_phases tp ON o.tract_phase_pk = tp.tract_phase_pk "
            f"LEFT JOIN tracts t ON tp.tract_pk = t.tract_pk "
            f"{where_sql} "
            f"ORDER BY {order_col} {order_dir} "
            f"{limit_clause}".strip()
        )
        data_rows = conn.execute(query_sql, params).fetchall()
        items = [dict(r) for r in data_rows]

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "available_species": available_species,
        }
    finally:
        conn.close()


def _wkt_to_geojson_dict(wkt_text: str | None) -> dict | None:
    if not wkt_text or not isinstance(wkt_text, str):
        return None
    if wkt_text.startswith("{"):
        return _loads(wkt_text, None)
    try:
        from shapely.geometry import mapping
        from shapely.wkt import loads as load_wkt

        geom = load_wkt(wkt_text)
        if geom.is_empty:
            return None
        return mapping(geom)
    except Exception:
        return None


def list_invasion_tracts(
    *,
    url: str | None = None,
    include_all_tracts: bool = False,
) -> list[dict]:
    """查询所有外来入侵种监测地块及时相列表（含面积、斑块数、风险分级统计）。"""
    conn = _connect(url)
    try:
        where_clause = ""
        if not include_all_tracts:
            where_clause = (
                "WHERE EXISTS (SELECT 1 FROM tiffs tf WHERE tf.tract_phase_pk = tp.tract_phase_pk AND tf.tag LIKE '%入侵种%') "
                "OR EXISTS (SELECT 1 FROM invasion_patches ip WHERE ip.tract_phase_pk = tp.tract_phase_pk) "
                "OR EXISTS (SELECT 1 FROM runs r WHERE r.tract_phase_pk = tp.tract_phase_pk AND r.model_arch = 'spartina_seg') "
                "OR tr.tract_id LIKE '%入侵种%' "
            )
        rows = conn.execute(
            _phase_tract_query(f"{where_clause} ORDER BY tp.phase_id DESC, tr.tract_id")
        ).fetchall()

        out: list[dict] = []
        for row in rows:
            item = _tract_row(dict(row))
            tp_pk = item["tract_phase_pk"]

            # 获取该地块时相下的所有 TIFF 列表（含 note/tag 与单图斑块统计）
            tiff_rows = conn.execute(
                "SELECT tf.tiff_id, tf.phase_id, tf.file_name, tf.path_versions, tf.active_run_id, "
                "tf.footprint_geom, tf.center_geom, tf.effective_area_hm2, tf.area_hm2, tf.footprint_area_hm2, "
                "tf.gsd, tf.pixel_width, tf.pixel_height, tf.note, tf.tag, "
                "(SELECT COUNT(*) FROM invasion_patches ip WHERE ip.tiff_id=tf.tiff_id AND ip.phase_id=tf.phase_id) AS patch_count, "
                "(SELECT COALESCE(SUM(ip.area_m2) / 10000.0, 0.0) FROM invasion_patches ip WHERE ip.tiff_id=tf.tiff_id AND ip.phase_id=tf.phase_id) AS invasion_area_hm2 "
                "FROM tiffs tf WHERE tf.tract_phase_pk=? ORDER BY tf.created_at DESC",
                (tp_pk,),
            ).fetchall()
            tiffs_list = []
            for tf in tiff_rows:
                tf_d = dict(tf)
                tf_d["source_path"] = _latest_path(tf_d.get("path_versions"))
                tf_d["footprint_geom"] = _wkt_to_geojson_dict(tf_d.get("footprint_geom"))
                raw_tags = _loads(tf_d.get("tag"), [])
                tf_d["tag"] = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
                tf_d["note"] = str(tf_d.get("note") or "")
                tiffs_list.append(tf_d)

            patch_filter_sql = "WHERE tract_phase_pk=?"
            patch_params: list[object] = [tp_pk]

            agg = conn.execute(
                f"SELECT COUNT(*) AS patch_count, "
                f"COALESCE(SUM(area_m2), 0.0) AS total_area_m2, "
                f"COALESCE(SUM(area_m2) / 10000.0, 0.0) AS total_area_hm2, "
                f"COALESCE(MAX(area_m2), 0.0) AS max_patch_area_m2, "
                f"COALESCE(AVG(shape_index), 1.0) AS mean_shape_index, "
                f"COALESCE(AVG(confidence), 0.0) AS mean_confidence, "
                f"SUM(CASE WHEN area_m2 >= 1000.0 THEN 1 ELSE 0 END) AS high_risk_count, "
                f"SUM(CASE WHEN area_m2 >= 100.0 AND area_m2 < 1000.0 THEN 1 ELSE 0 END) AS medium_risk_count, "
                f"SUM(CASE WHEN area_m2 < 100.0 THEN 1 ELSE 0 END) AS low_risk_count "
                f"FROM invasion_patches {patch_filter_sql}",
                patch_params,
            ).fetchone()

            species_rows = conn.execute(
                f"SELECT DISTINCT species FROM invasion_patches {patch_filter_sql} ORDER BY species",
                patch_params,
            ).fetchall()
            species_list = [r["species"] for r in species_rows if r["species"]]

            patch_count = int(agg["patch_count"] or 0) if agg else 0
            total_area_m2 = round(float(agg["total_area_m2"] or 0.0), 2) if agg else 0.0
            total_area_hm2 = round(float(agg["total_area_hm2"] or 0.0), 6) if agg else 0.0
            max_patch_area_m2 = round(float(agg["max_patch_area_m2"] or 0.0), 2) if agg else 0.0
            mean_shape_index = round(float(agg["mean_shape_index"] or 1.0), 3) if agg else 1.0
            mean_confidence = round(float(agg["mean_confidence"] or 0.0), 4) if agg else 0.0

            eff_hm2 = (
                item.get("effective_area_hm2")
                or item.get("tract_phase_area_hm2")
                or item.get("area_hm2")
                or item.get("footprint_area_hm2")
                or 0.0
            )
            eff_hm2_val = float(eff_hm2 or 0.0)
            infestation_ratio = (
                round((total_area_hm2 / eff_hm2_val) * 100.0, 4)
                if eff_hm2_val > 1e-9
                else 0.0
            )

            item.update(
                {
                    "boundary_geom": _wkt_to_geojson_dict(item.get("boundary_geom")),
                    "effective_geom": _wkt_to_geojson_dict(item.get("effective_geom")),
                    "footprint_geom": _wkt_to_geojson_dict(item.get("footprint_geom")),
                    "tiffs": tiffs_list,
                    "patch_count": patch_count,
                    "total_area_m2": total_area_m2,
                    "total_area_hm2": total_area_hm2,
                    "max_patch_area_m2": max_patch_area_m2,
                    "mean_shape_index": mean_shape_index,
                    "mean_confidence": mean_confidence,
                    "effective_area_hm2": round(eff_hm2_val, 4) if eff_hm2_val > 0 else None,
                    "infestation_ratio_percent": infestation_ratio,
                    "high_risk_count": int(agg["high_risk_count"] or 0) if agg else 0,
                    "medium_risk_count": int(agg["medium_risk_count"] or 0) if agg else 0,
                    "low_risk_count": int(agg["low_risk_count"] or 0) if agg else 0,
                    "pending_count": patch_count,
                    "treating_count": 0,
                    "cleared_count": 0,
                    "species_list": species_list or ["互花米草 (Spartina alterniflora)"],
                }
            )
            out.append(item)
        return out
    finally:
        conn.close()


def fetch_invasion_patches(
    *,
    tract_phase_pk: str | None = None,
    tract_id: str | None = None,
    phase_id: str | None = None,
    run_id: str | None = None,
    tiff_id: str | None = None,
    url: str | None = None,
) -> dict:
    """拉取指定地块/时相/Run/TIFF 下的入侵种斑块 GeoJSON FeatureCollection 与统计摘要。"""
    from shapely.geometry import shape
    from ..invasion.segmenter import classify_patch_risk

    conn = _connect(url)
    try:
        resolved_tp_pk = tract_phase_pk
        if not resolved_tp_pk and tract_id:
            if phase_id:
                tp_row = conn.execute(
                    "SELECT tract_phase_pk FROM tract_phases WHERE (tract_id=? OR tract_pk=?) AND phase_id=? LIMIT 1",
                    (tract_id, tract_id, phase_id),
                ).fetchone()
            else:
                tp_row = conn.execute(
                    "SELECT tract_phase_pk FROM tract_phases WHERE (tract_id=? OR tract_pk=?) ORDER BY phase_id DESC LIMIT 1",
                    (tract_id, tract_id),
                ).fetchone()
            if tp_row:
                resolved_tp_pk = tp_row["tract_phase_pk"]

        clauses: list[str] = []
        params: list[object] = []
        if run_id:
            clauses.append("ip.run_id=?")
            params.append(run_id)
        if resolved_tp_pk:
            clauses.append("ip.tract_phase_pk=?")
            params.append(resolved_tp_pk)
        if tiff_id:
            clauses.append("ip.tiff_id=?")
            params.append(tiff_id)
        if phase_id and not resolved_tp_pk:
            clauses.append("ip.phase_id=?")
            params.append(phase_id)

        where_sql = " AND ".join(clauses) if clauses else "1=1"
        rows = conn.execute(
            f"SELECT ip.*, tp.tract_id, tp.tract_pk, tr.effective_area_hm2 AS tract_effective_area_hm2, "
            f"tp.area_hm2 AS phase_area_hm2 "
            f"FROM invasion_patches ip "
            f"LEFT JOIN tract_phases tp ON tp.tract_phase_pk = ip.tract_phase_pk "
            f"LEFT JOIN tracts tr ON tr.tract_pk = tp.tract_pk "
            f"WHERE {where_sql} "
            f"ORDER BY ip.area_m2 DESC, ip.patch_uid ASC",
            params,
        ).fetchall()

        features: list[dict] = []
        total_area_m2 = 0.0
        total_area_hm2 = 0.0
        max_patch_area_m2 = 0.0
        shape_sum = 0.0
        high_cnt = med_cnt = low_cnt = 0
        high_area = med_area = low_area = 0.0

        for idx, r in enumerate(rows, start=1):
            d = dict(r)
            geom = _loads(d.get("polygon_geom"), None)
            if not geom:
                continue
            area_m2 = float(d.get("area_m2") or 0.0)
            area_hm2 = round(area_m2 / 10000.0, 6)
            perim_m = float(d.get("perimeter_m") or 0.0)
            shape_idx = float(d.get("shape_index") or 1.0)
            risk_lvl = classify_patch_risk(area_m2)

            center_lng = 0.0
            center_lat = 0.0
            try:
                cent = shape(geom).centroid
                center_lng = round(float(cent.x), 6)
                center_lat = round(float(cent.y), 6)
            except Exception:
                pass

            total_area_m2 += area_m2
            total_area_hm2 += area_hm2
            max_patch_area_m2 = max(max_patch_area_m2, area_m2)
            shape_sum += shape_idx

            if risk_lvl == "high":
                high_cnt += 1
                high_area += area_m2
            elif risk_lvl == "medium":
                med_cnt += 1
                med_area += area_m2
            else:
                low_cnt += 1
                low_area += area_m2

            props = {
                "patch_uid": d["patch_uid"],
                "patch_id": f"SP_{idx:04d}",
                "run_id": d.get("run_id"),
                "tract_phase_pk": d["tract_phase_pk"],
                "tract_id": d.get("tract_id"),
                "tiff_id": d.get("tiff_id"),
                "phase_id": d.get("phase_id"),
                "species": d["species"],
                "confidence": round(float(d.get("confidence") or 1.0), 4),
                "area_m2": round(area_m2, 2),
                "area_hm2": area_hm2,
                "perimeter_m": round(perim_m, 2),
                "shape_index": round(shape_idx, 3),
                "risk_level": risk_lvl,
                "center_lng": center_lng,
                "center_lat": center_lat,
                "created_at": d.get("created_at"),
            }
            features.append(
                {
                    "type": "Feature",
                    "id": d["patch_uid"],
                    "geometry": geom,
                    "properties": props,
                }
            )

        eff_hm2 = 0.0
        if resolved_tp_pk:
            tp_meta = conn.execute(
                "SELECT tr.effective_area_hm2, tp.area_hm2 FROM tract_phases tp "
                "JOIN tracts tr ON tr.tract_pk = tp.tract_pk WHERE tp.tract_phase_pk=?",
                (resolved_tp_pk,),
            ).fetchone()
            if tp_meta:
                eff_hm2 = float(tp_meta["effective_area_hm2"] or tp_meta["area_hm2"] or 0.0)

        patch_count = len(features)
        mean_shape = round(shape_sum / patch_count, 3) if patch_count > 0 else 1.0
        ratio_pct = round((total_area_hm2 / eff_hm2) * 100.0, 4) if eff_hm2 > 1e-9 else 0.0

        return {
            "type": "FeatureCollection",
            "tract_phase_pk": resolved_tp_pk,
            "features": features,
            "summary": {
                "patch_count": patch_count,
                "total_area_m2": round(total_area_m2, 2),
                "total_area_hm2": round(total_area_hm2, 6),
                "max_patch_area_m2": round(max_patch_area_m2, 2),
                "mean_shape_index": mean_shape,
                "effective_area_hm2": round(eff_hm2, 4),
                "infestation_ratio_percent": ratio_pct,
                "high_risk_count": high_cnt,
                "high_risk_area_m2": round(high_area, 2),
                "medium_risk_count": med_cnt,
                "medium_risk_area_m2": round(med_area, 2),
                "low_risk_count": low_cnt,
                "low_risk_area_m2": round(low_area, 2),
                "pending_count": patch_count,
                "treating_count": 0,
                "cleared_count": 0,
            },
        }
    finally:
        conn.close()

