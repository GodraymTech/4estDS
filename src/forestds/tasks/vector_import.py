"""场外 GIS 矢量数据（Shapefile、GeoJSON、KML/KMZ、GeoPackage）导入服务。

支持将外部标注或推理生成的矢量成果直接入库为 TIFF 的基准观测记录 (observation)。
底层通过专用 task_type='import' 的 Run 托管生命周期，保证数据库外键与级联删除闭环；
同时在上层台账中呈现为纯净的外部数据状态（无算法推理状态/时间，但有可点击株数）。
"""
from __future__ import annotations

import json
import math
import sqlite3
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from affine import Affine
from pyproj import CRS, Transformer
from shapely import transform as transform_geometry
from shapely.geometry import MultiPoint, MultiPolygon, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry

from ..db.schema import get_db_connection, init_db
from ..species import normalize_species_code
from ..utils.input_inspect import normalize_user_path


@dataclass
class VectorInspection:
    filename: str
    feature_count: int
    geometry_types: list[str]
    source_crs: str | None
    columns: list[str]
    matched_species_col: str | None
    matched_crown_col: str | None
    matched_height_col: str | None
    layers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class VectorImportResult:
    run_id: str
    phase_id: str
    tiff_id: str
    feature_count: int
    point_count: int
    polygon_count: int
    species_counts: dict[str, int]
    total_crown_area_m2: float
    warnings: list[str] = field(default_factory=list)


_SUPPORTED_SUFFIXES = {".shp", ".zip", ".geojson", ".json", ".gpkg", ".kml", ".kmz", ".fgb"}

_SPECIES_FIELD_CANDIDATES = [
    "species", "tree", "label", "class", "classname", "category",
    "bz", "树种", "类别", "类型", "种类", "name", "tag",
]
_CROWN_SIZE_FIELD_CANDIDATES = [
    "crown_width", "crown_diameter", "diameter", "radius", "width", "crown_size",
    "crown_w", "cd", "cw", "冠幅", "冠径", "半径", "冠宽", "冠尺寸",
]
_CROWN_AREA_FIELD_CANDIDATES = [
    "crown_area", "area", "面积", "冠面积", "ca",
]
_HEIGHT_FIELD_CANDIDATES = [
    "height", "tree_height", "h", "th", "树高", "高", "高度",
]
_CONFIDENCE_FIELD_CANDIDATES = [
    "confidence", "conf", "score", "prob", "probability", "置信度",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _find_matching_col(columns: Sequence[str], candidates: Sequence[str]) -> str | None:
    col_map = {c.casefold().strip(): c for c in columns}
    for cand in candidates:
        if cand in col_map:
            return col_map[cand]
    # 模糊包含匹配
    for col_lower, original in col_map.items():
        for cand in candidates:
            if cand in col_lower:
                return original
    return None


def _extract_zip_shapefile(zip_path: Path, dest_dir: Path) -> Path:
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        shp_members = [m for m in members if m.filename.lower().endswith(".shp")]
        if not shp_members:
            # 可能是 geojson 或 gpkg 等打包在 zip 里
            for m in members:
                ext = Path(m.filename).suffix.lower()
                if ext in {".geojson", ".json", ".gpkg", ".kml"}:
                    zf.extract(m, dest_dir)
                    return dest_dir / m.filename
            raise ValueError(f"ZIP 压缩包中未找到 .shp 或支持的矢量文件: {zip_path.name}")
        # 解压全部文件以保留 .shx, .dbf, .prj
        zf.extractall(dest_dir)
        return dest_dir / shp_members[0].filename


def _read_vector_dataframe(file_path: Path, layer: str | None = None):
    import pyogrio

    suffix = file_path.suffix.lower()
    if suffix not in _SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的矢量文件格式: {suffix} (支持 {', '.join(_SUPPORTED_SUFFIXES)})")

    target_path = file_path
    temp_dir = None
    if suffix == ".zip":
        temp_dir = tempfile.TemporaryDirectory(prefix="4estds_vec_zip_")
        target_path = _extract_zip_shapefile(file_path, Path(temp_dir.name))

    try:
        layers = pyogrio.list_layers(target_path)
        layer_names = [str(l[0]) for l in layers] if len(layers) > 0 else []
        selected_layer = layer or (layer_names[0] if len(layer_names) == 1 else None)
        df = pyogrio.read_dataframe(target_path, layer=selected_layer)
        return df, layer_names, temp_dir
    except Exception:
        if temp_dir:
            temp_dir.cleanup()
        raise


def inspect_vector_file(file_path: str | Path, layer: str | None = None) -> VectorInspection:
    """预检矢量文件并提取字段、要素量与几何类型。"""
    p = Path(normalize_user_path(str(file_path))).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")

    df, layer_names, temp_dir = _read_vector_dataframe(p, layer)
    try:
        columns = [str(c) for c in df.columns if c != "geometry"]
        geom_types = sorted({str(g.geom_type) for g in df.geometry if g is not None and not g.is_empty})
        source_crs = str(df.crs) if df.crs is not None else None

        species_col = _find_matching_col(columns, _SPECIES_FIELD_CANDIDATES)
        crown_col = _find_matching_col(columns, _CROWN_SIZE_FIELD_CANDIDATES) or _find_matching_col(columns, _CROWN_AREA_FIELD_CANDIDATES)
        height_col = _find_matching_col(columns, _HEIGHT_FIELD_CANDIDATES)

        warnings = []
        if not source_crs:
            warnings.append("矢量文件缺少 CRS 坐标系定义（如 .prj），导入时将尝试以目标 TIFF 坐标系或 WGS84 解析。")
        if "Point" in geom_types and not crown_col:
            warnings.append("矢量包含点要素且无冠幅属性列，仅生成定位几何，冠幅与面积将保持为空。")

        return VectorInspection(
            filename=p.name,
            feature_count=len(df),
            geometry_types=geom_types,
            source_crs=source_crs,
            columns=columns,
            matched_species_col=species_col,
            matched_crown_col=crown_col,
            matched_height_col=height_col,
            layers=layer_names,
            warnings=warnings,
        )
    finally:
        if temp_dir:
            temp_dir.cleanup()


def import_vector_to_tiff(
    phase_id: str,
    tiff_id: str,
    vector_path: str | Path,
    *,
    layer: str | None = None,
    default_crown_diameter_m: float = 1.5,
    default_species: str = "TREE",
    default_confidence: float = 1.0,
    force: bool = False,
    db_url: str | None = None,
) -> VectorImportResult:
    """将外部矢量成果导入为目标 TIFF 的观测记录。

    在 runs 表生成一条 task_type='import' 的运行凭证，并原子切换为 tiffs.active_run_id。
    """
    v_path = Path(normalize_user_path(str(vector_path))).expanduser().resolve()
    if not v_path.exists():
        raise FileNotFoundError(f"矢量文件不存在: {v_path}")

    init_db(db_url)
    conn = get_db_connection(db_url, timeout=30.0)
    try:
        tiff_row = conn.execute(
            "SELECT tf.*, tp.tract_id, tp.tract_pk, tp.region_id, tr.effective_geom, tr.boundary_geom "
            "FROM tiffs tf "
            "JOIN tract_phases tp ON tp.tract_phase_pk=tf.tract_phase_pk "
            "JOIN tracts tr ON tr.tract_pk=tp.tract_pk "
            "WHERE tf.phase_id=? AND tf.tiff_id=?",
            (phase_id, tiff_id),
        ).fetchone()
        if tiff_row is None:
            raise ValueError(f"未找到对应的 TIFF 记录: phase_id={phase_id}, tiff_id={tiff_id}")

        # 检查现有 active_run
        active_run_id = tiff_row["active_run_id"]
        if active_run_id:
            active_run = conn.execute("SELECT task_type FROM runs WHERE run_id=?", (active_run_id,)).fetchone()
            if active_run and active_run["task_type"] in ("infer", "review") and not force:
                raise RuntimeError(
                    f"该 TIFF 已有正式推理或复核成果 (Run {active_run_id}, 类型 {active_run['task_type']})，"
                    "请确认是否强制覆盖 (force=True)。"
                )

        # 提取 TIFF 地理参考与仿射变换
        geotransform_raw = tiff_row["geotransform"]
        if not geotransform_raw:
            raise ValueError(f"TIFF 记录缺少 geotransform，无法执行像元反算: {tiff_id}")
        gt = json.loads(geotransform_raw) if isinstance(geotransform_raw, str) else geotransform_raw
        transform = Affine(*[float(v) for v in gt[:6]])
        inv_transform = ~transform  # World -> Pixel

        gsd = float(tiff_row["gsd"]) if tiff_row["gsd"] and float(tiff_row["gsd"]) > 0 else abs(float(gt[0]))

        tiff_crs = None
        if tiff_row["crs_epsg"]:
            tiff_crs = CRS.from_epsg(int(tiff_row["crs_epsg"]))
        elif tiff_row["crs_wkt"]:
            tiff_crs = CRS.from_wkt(str(tiff_row["crs_wkt"]))

        # 读取矢量
        df, _, temp_dir = _read_vector_dataframe(v_path, layer)
        try:
            if len(df) == 0:
                raise ValueError("矢量数据为空，不包含任何要素。")

            warnings: list[str] = []
            source_crs = df.crs
            if source_crs is None:
                warnings.append("矢量文件缺少 CRS 定义，已默认匹配 TIFF 投影。")
                df_reprojected = df
            elif tiff_crs and source_crs != tiff_crs:
                try:
                    df_reprojected = df.to_crs(tiff_crs)
                except Exception as exc:
                    warnings.append(f"投影重投影失败，保留原始几何: {exc}")
                    df_reprojected = df
            else:
                df_reprojected = df

            columns = [str(c) for c in df_reprojected.columns if c != "geometry"]
            species_col = _find_matching_col(columns, _SPECIES_FIELD_CANDIDATES)
            crown_size_col = _find_matching_col(columns, _CROWN_SIZE_FIELD_CANDIDATES)
            crown_area_col = _find_matching_col(columns, _CROWN_AREA_FIELD_CANDIDATES)
            height_col = _find_matching_col(columns, _HEIGHT_FIELD_CANDIDATES)
            conf_col = _find_matching_col(columns, _CONFIDENCE_FIELD_CANDIDATES)

            point_count = 0
            polygon_count = 0
            total_crown_area = 0.0
            species_counts: dict[str, int] = {}

            observations_to_insert = []
            now_iso = _now()

            for _, row in df_reprojected.iterrows():
                geom: BaseGeometry = row["geometry"]
                if geom is None or geom.is_empty:
                    continue

                # 树种识别与归一化
                raw_sp = str(row[species_col]).strip() if species_col and row.get(species_col) is not None else default_species
                species = normalize_species_code(raw_sp, default=default_species) or default_species
                species_counts[species] = species_counts.get(species, 0) + 1

                # 置信度
                confidence = default_confidence
                if conf_col and row.get(conf_col) is not None:
                    try:
                        confidence = float(row[conf_col])
                    except (ValueError, TypeError):
                        pass

                # 树高
                height = None
                if height_col and row.get(height_col) is not None:
                    try:
                        height = float(row[height_col])
                    except (ValueError, TypeError):
                        pass

                is_projected = bool(tiff_crs.is_projected) if tiff_crs else True

                # 几何解析
                gtype = geom.geom_type
                if gtype in ("Polygon", "MultiPolygon"):
                    polygon_count += 1
                    poly_geom = geom if gtype == "Polygon" else max(geom.geoms, key=lambda p: p.area)
                    crown_geom = poly_geom.wkt
                    minx, miny, maxx, maxy = poly_geom.bounds
                    box_geo = [minx, miny, maxx, maxy]
                    centroid = poly_geom.centroid
                    center_geom = f"POINT({centroid.x} {centroid.y})"
                    if is_projected:
                        w_geo = maxx - minx
                        h_geo = maxy - miny
                        area_real = poly_geom.area
                    else:
                        lat_rad = math.radians(centroid.y)
                        m_per_deg_lat = 111320.0
                        m_per_deg_lon = max(1.0, 111320.0 * math.cos(lat_rad))
                        w_geo = (maxx - minx) * m_per_deg_lon
                        h_geo = (maxy - miny) * m_per_deg_lat
                        area_real = poly_geom.area * m_per_deg_lon * m_per_deg_lat
                    area_est = w_geo * h_geo
                elif gtype in ("Point", "MultiPoint"):
                    point_count += 1
                    pt = geom if gtype == "Point" else geom.geoms[0]
                    center_geom = f"POINT({pt.x} {pt.y})"

                    # 半径与冠幅尺寸估算 (米)
                    has_explicit_crown = False
                    r_m = (default_crown_diameter_m / 2.0) if default_crown_diameter_m else 0.5
                    if crown_size_col and row.get(crown_size_col) is not None:
                        try:
                            val = float(row[crown_size_col])
                            if val > 0:
                                r_m = val / 2.0
                                has_explicit_crown = True
                        except (ValueError, TypeError):
                            pass
                    elif crown_area_col and row.get(crown_area_col) is not None:
                        try:
                            val = float(row[crown_area_col])
                            if val > 0:
                                r_m = math.sqrt(val / math.pi)
                                has_explicit_crown = True
                        except (ValueError, TypeError):
                            pass

                    w_geo = (r_m * 2.0) if has_explicit_crown else None
                    h_geo = (r_m * 2.0) if has_explicit_crown else None
                    area_real = (math.pi * r_m * r_m) if has_explicit_crown else None
                    area_est = (w_geo * h_geo) if (has_explicit_crown and w_geo is not None and h_geo is not None) else None

                    if is_projected:
                        box_geo = [pt.x - r_m, pt.y - r_m, pt.x + r_m, pt.y + r_m]
                    else:
                        lat_rad = math.radians(pt.y)
                        m_per_deg_lat = 111320.0
                        m_per_deg_lon = max(1.0, 111320.0 * math.cos(lat_rad))
                        d_lon = r_m / m_per_deg_lon
                        d_lat = r_m / m_per_deg_lat
                        box_geo = [pt.x - d_lon, pt.y - d_lat, pt.x + d_lon, pt.y + d_lat]

                    crown_geom = (
                        f"POLYGON(({box_geo[0]} {box_geo[1]}, {box_geo[2]} {box_geo[1]}, "
                        f"{box_geo[2]} {box_geo[3]}, {box_geo[0]} {box_geo[3]}, {box_geo[0]} {box_geo[1]}))"
                    )
                else:
                    # 线或其他几何类型跳过
                    continue

                if area_real is not None:
                    total_crown_area += area_real

                # 像素反算
                pts = [
                    inv_transform * (box_geo[0], box_geo[1]),
                    inv_transform * (box_geo[2], box_geo[1]),
                    inv_transform * (box_geo[2], box_geo[3]),
                    inv_transform * (box_geo[0], box_geo[3]),
                ]
                px1 = min(p[0] for p in pts)
                py1 = min(p[1] for p in pts)
                px2 = max(p[0] for p in pts)
                py2 = max(p[1] for p in pts)
                w_px = max(0.1, px2 - px1)
                h_px = max(0.1, py2 - py1)

                obs_id = f"obs_{uuid.uuid4().hex[:12]}"
                observations_to_insert.append((
                    obs_id,
                    None,  # individual_id
                    tiff_row["tract_phase_pk"],
                    tiff_id,
                    phase_id,
                    species,
                    confidence,
                    center_geom,
                    crown_geom,
                    json.dumps([round(px1, 2), round(py1, 2), round(px2, 2), round(py2, 2)]),
                    None,  # box_px_sub
                    json.dumps(box_geo),
                    round(w_px, 2),
                    round(h_px, 2),
                    round(w_geo, 3) if w_geo is not None else None,
                    round(h_geo, 3) if h_geo is not None else None,
                    round(w_px * h_px, 2),
                    round(area_est, 3) if area_est is not None else None,
                    round(area_real, 3) if area_real is not None else None,
                    height,
                    "external" if height is not None else None,
                    "external_vector",
                    now_iso,
                ))

            if not observations_to_insert:
                raise ValueError("矢量文件中未识别出有效的面或点要素。")

            # 数据库原子写入
            conn.execute("BEGIN IMMEDIATE")

            # 清理该 TIFF 历史残留的 import Run
            old_import_runs = conn.execute(
                "SELECT run_id FROM runs WHERE phase_id=? AND tiff_id=? AND task_type='import'",
                (phase_id, tiff_id),
            ).fetchall()
            for r in old_import_runs:
                conn.execute("DELETE FROM runs WHERE run_id=?", (r[0],))

            # 分配新的 6 位唯一 run_id
            new_run_id = None
            for _ in range(30):
                candidate = uuid.uuid4().hex[:6]
                if conn.execute("SELECT 1 FROM runs WHERE run_id=?", (candidate,)).fetchone() is None:
                    new_run_id = candidate
                    break
            if not new_run_id:
                raise RuntimeError("无法分配唯一的 import run_id")

            metrics = {
                "vector_import": {
                    "source_file": v_path.name,
                    "feature_count": len(observations_to_insert),
                    "point_count": point_count,
                    "polygon_count": polygon_count,
                    "species_counts": species_counts,
                    "total_crown_area": round(total_crown_area, 2),
                }
            }
            conn.execute(
                "INSERT INTO runs (run_id, tract_phase_pk, tiff_id, phase_id, task_type, model_arch, status, "
                "input_path, params_json, metrics_json, started_at, ended_at, duration_s, created_at) "
                "VALUES (?,?,?,?,'import','external_vector','succeeded',?,?,?,?,?,0,?)",
                (
                    new_run_id, tiff_row["tract_phase_pk"], tiff_id, phase_id,
                    str(v_path), json.dumps({"source_file": v_path.name}, ensure_ascii=False),
                    json.dumps(metrics, ensure_ascii=False), now_iso, now_iso, now_iso,
                ),
            )

            # 批量插入观测数据
            conn.executemany(
                "INSERT INTO tree_observations "
                "(observation_id, individual_id, tract_phase_pk, tiff_id, phase_id, species, confidence, "
                "center_geom, crown_geom, box_px, box_px_sub, box_geo, crown_width_px, crown_height_px, "
                "crown_width_geo, crown_height_geo, crown_area_px, crown_area_geo_est, crown_area_geo_real, "
                "height, height_source, source, created_at, run_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [obs + (new_run_id,) for obs in observations_to_insert],
            )

            # 更新 TIFF active_run_id
            conn.execute(
                "UPDATE tiffs SET active_run_id=?, updated_at=? WHERE phase_id=? AND tiff_id=?",
                (new_run_id, now_iso, phase_id, tiff_id),
            )

            conn.commit()

            return VectorImportResult(
                run_id=new_run_id,
                phase_id=phase_id,
                tiff_id=tiff_id,
                feature_count=len(observations_to_insert),
                point_count=point_count,
                polygon_count=polygon_count,
                species_counts=species_counts,
                total_crown_area_m2=round(total_crown_area, 2),
                warnings=warnings,
            )
        finally:
            if temp_dir:
                temp_dir.cleanup()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@dataclass
class ParsedVectorResult:
    layer_name: str
    feature_count: int
    geometry_types: list[str]
    source_crs: str | None
    bbox: list[float] | None
    geojson: dict[str, Any]


def parse_vector_to_wgs84_geojson(
    file_path: str | Path,
    layer: str | None = None,
) -> ParsedVectorResult:
    """读取任意常见 GIS 矢量数据并转换为标准 WGS84 GeoJSON FeatureCollection。"""
    from loguru import logger

    p = Path(normalize_user_path(str(file_path))).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")

    df, layer_names, temp_dir = _read_vector_dataframe(p, layer)
    try:
        if len(df) == 0:
            raise ValueError("矢量数据为空，不包含任何要素。")

        source_crs = str(df.crs) if df.crs is not None else None
        target_crs = CRS.from_epsg(4326)

        if df.crs is not None and df.crs != target_crs:
            try:
                df = df.to_crs(target_crs)
            except Exception as exc:
                logger.warning("矢量数据重投影到 EPSG:4326 失败: {}", exc)

        geom_types = sorted({str(g.geom_type) for g in df.geometry if g is not None and not g.is_empty})
        total_bounds = df.total_bounds
        bbox = [round(float(v), 6) for v in total_bounds] if len(total_bounds) == 4 else None

        geojson_str = df.to_json()
        geojson_dict = json.loads(geojson_str)
        if isinstance(geojson_dict, dict) and isinstance(geojson_dict.get("features"), list):
            for idx, feat in enumerate(geojson_dict["features"]):
                if isinstance(feat, dict):
                    feat["id"] = idx
                    props = feat.setdefault("properties", {})
                    if isinstance(props, dict):
                        props["_fid"] = idx

        layer_name = layer or (layer_names[0] if layer_names else p.stem)

        return ParsedVectorResult(
            layer_name=layer_name,
            feature_count=len(df),
            geometry_types=geom_types,
            source_crs=source_crs,
            bbox=bbox,
            geojson=geojson_dict,
        )
    finally:
        if temp_dir:
            temp_dir.cleanup()
