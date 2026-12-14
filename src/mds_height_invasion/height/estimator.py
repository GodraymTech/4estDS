"""高程数据空间校验、单木株高挂接与批处理高程自动匹配."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from shapely.geometry import box

from ..config import HeightConfig
from ..contracts import TreeObservation
from ..log import get_logger
from .chm import build_chm_sampler
from .geo import resolve_geo

log = get_logger("height_estimator")

SOURCE_LABELS: dict[str, str] = {
    "chm": "CHM 冠层高度模型",
    "dsm_dem": "DSM + DEM 差分",
    "dsm_only": "单独 DSM 自动地面拟合",
    "las": "LAS/LAZ 激光雷达点云",
}

HEIGHT_BINS: tuple[tuple[str, float, Optional[float]], ...] = (
    ("0–1 m", 0.0, 1.0),
    ("1–2 m", 1.0, 2.0),
    ("2–3 m", 2.0, 3.0),
    ("3–5 m", 3.0, 5.0),
    ("5–8 m", 5.0, 8.0),
    ("≥ 8 m", 8.0, None),
)


@dataclass(frozen=True)
class _BoxProxy:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)


def _raster_wgs84_box(path: Path) -> tuple[Any, bool]:
    with rasterio.open(path) as ds:
        if ds.crs is not None:
            left, bottom, right, top = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            return box(left, bottom, right, top), True
        return box(*ds.bounds), False


def _las_wgs84_box(path: Path, fallback_crs=None) -> tuple[Any, bool]:
    import laspy

    with laspy.open(path) as fh:
        las = fh.read()
        if len(las.x) == 0:
            raise ValueError(f"点云文件为空: {path.name}")
        x_min, x_max = float(np.min(las.x)), float(np.max(las.x))
        y_min, y_max = float(np.min(las.y)), float(np.max(las.y))
        parsed_crs = None
        try:
            parsed_crs = las.header.parse_crs()
        except Exception:
            parsed_crs = None
        crs = parsed_crs or fallback_crs
        if crs is not None:
            left, bottom, right, top = transform_bounds(crs, "EPSG:4326", x_min, y_min, x_max, y_max)
            return box(left, bottom, right, top), True
        if abs(x_max) <= 360.0 and abs(y_max) <= 90.0:
            return box(x_min, y_min, x_max, y_max), True
        return box(x_min, y_min, x_max, y_max), False


def check_elevation_overlap(
    image_path: str | Path,
    *,
    dsm_path: Optional[str | Path] = None,
    dem_path: Optional[str | Path] = None,
    chm_path: Optional[str | Path] = None,
    las_path: Optional[str | Path] = None,
) -> list[dict[str, str]]:
    """校验高程文件是否存在、可读并与正射影像存在空间重叠."""
    issues: list[dict[str, str]] = []
    if dem_path and not dsm_path:
        issues.append({
            "severity": "ERROR",
            "component": "elevation",
            "message": "提供 DEM 时必须同时指定 DSM 文件",
        })
        return issues

    sources: list[tuple[str, str, Path]] = []
    for kind, label, raw in (
        ("chm", "CHM", chm_path),
        ("dsm", "DSM", dsm_path),
        ("dem", "DEM", dem_path),
        ("las", "LAS/LAZ 点云", las_path),
    ):
        if raw:
            sources.append((kind, label, Path(raw)))

    if not sources:
        return issues

    dom = Path(image_path)
    if not dom.exists():
        return issues

    try:
        with rasterio.open(dom) as ds:
            dom_crs = ds.crs
        dom_box, dom_has_crs = _raster_wgs84_box(dom)
    except Exception as exc:
        issues.append({
            "severity": "ERROR",
            "component": "elevation",
            "message": f"无法解析正射影像空间范围以校验高程重合度: {exc}",
        })
        return issues

    for kind, label, path in sources:
        if not path.is_file():
            issues.append({
                "severity": "ERROR",
                "component": "elevation",
                "message": f"{label} 文件不存在: {path}",
            })
            continue
        try:
            if kind == "las":
                elev_box, elev_has_crs = _las_wgs84_box(path, fallback_crs=dom_crs)
            else:
                elev_box, elev_has_crs = _raster_wgs84_box(path)
        except Exception as exc:
            issues.append({
                "severity": "ERROR",
                "component": "elevation",
                "message": f"{label} 文件解析失败 ({path.name}): {exc}",
            })
            continue

        if not elev_has_crs:
            issues.append({
                "severity": "WARNING",
                "component": "elevation",
                "message": f"{label} ({path.name}) 缺少坐标系信息，将按像素或原始坐标对齐",
            })
            continue
        if dom_has_crs and not dom_box.intersects(elev_box):
            issues.append({
                "severity": "ERROR",
                "component": "elevation",
                "message": f"{label} ({path.name}) 与正射影像空间范围不重叠，无法提取株高",
            })
    return issues


def build_height_histogram(heights: list[float]) -> list[dict[str, Any]]:
    """将单木株高按行业常用高度级分箱统计."""
    buckets: list[dict[str, Any]] = []
    for label, lo, hi in HEIGHT_BINS:
        if hi is None:
            cnt = sum(1 for val in heights if val >= lo)
        else:
            cnt = sum(1 for val in heights if lo <= val < hi)
        buckets.append({"label": label, "min": lo, "max": hi, "count": cnt})
    return buckets


def attach_tree_heights(
    observations: list[TreeObservation],
    *,
    rgb_path: str | Path,
    dsm_path: Optional[str | Path] = None,
    dem_path: Optional[str | Path] = None,
    chm_path: Optional[str | Path] = None,
    las_path: Optional[str | Path] = None,
    height_config: Optional[HeightConfig] = None,
) -> dict[str, Any]:
    """为单木观测列表挂接株高与冠体体积，并返回汇总统计字典."""
    if not any((dsm_path, dem_path, chm_path, las_path)):
        return {}
    if dem_path and not dsm_path:
        raise ValueError("提供 DEM 时必须同时提供 DSM")

    cfg = height_config or HeightConfig()
    rgb_geo = resolve_geo(str(rgb_path))
    sampler = build_chm_sampler(
        chm_path=str(chm_path) if chm_path else None,
        dsm_path=str(dsm_path) if dsm_path else None,
        dem_path=str(dem_path) if dem_path else None,
        las_path=str(las_path) if las_path else None,
        las_grid_size=cfg.las_grid_size,
        rgb_transform=rgb_geo.transform if rgb_geo else None,
        rgb_geo=rgb_geo,
        stat=cfg.stat,
        volume_method=cfg.volume_method,
        cbh_factor=cfg.cbh_factor,
        chm_threshold=cfg.chm_threshold,
        max_valid_height=cfg.max_valid_height,
    )
    if sampler is None:
        return {}

    heights: list[float] = []
    volumes: list[float] = []
    error_counts = {"chm_nodata": 0, "chm_outlier": 0, "chm_out_of_bounds": 0}

    for obs in observations:
        proxy = _BoxProxy(*obs.box_px)
        res = sampler.metrics_for_detection(proxy)
        if "error" in res:
            err = res["error"]
            error_counts[err] = error_counts.get(err, 0) + 1
            obs.height_m = None
            obs.height_source = err
            obs.crown_volume_m3 = None
            obs.properties["height_m"] = None
            obs.properties["height_source"] = err
            obs.properties["crown_volume_m3"] = None
            continue

        h_val = round(float(res["height"]), 2)
        v_val = round(float(res["volume_real"]), 3)
        obs.height_m = h_val
        obs.height_source = res["source_name"]
        obs.crown_volume_m3 = v_val
        obs.properties["height_m"] = h_val
        obs.properties["height_source"] = res["source_name"]
        obs.properties["crown_volume_m3"] = v_val
        heights.append(h_val)
        volumes.append(v_val)

    total = len(observations)
    src_name = sampler.source_name
    summary: dict[str, Any] = {
        "source": src_name,
        "source_label": SOURCE_LABELS.get(src_name, src_name),
        "stat": cfg.stat,
        "count_with_height": len(heights),
        "total_trees": total,
        "coverage_percent": round(100.0 * len(heights) / total, 2) if total > 0 else 0.0,
        "error_counts": error_counts,
        "histogram": build_height_histogram(heights),
    }
    if heights:
        arr = np.asarray(heights, dtype=np.float64)
        summary.update({
            "mean_height_m": round(float(np.mean(arr)), 2),
            "median_height_m": round(float(np.median(arr)), 2),
            "max_height_m": round(float(np.max(arr)), 2),
            "min_height_m": round(float(np.min(arr)), 2),
            "p95_height_m": round(float(np.percentile(arr, 95)), 2),
            "std_height_m": round(float(np.std(arr)), 2),
        })
    if volumes:
        v_arr = np.asarray(volumes, dtype=np.float64)
        summary.update({
            "mean_volume_m3": round(float(np.mean(v_arr)), 3),
            "total_volume_m3": round(float(np.sum(v_arr)), 2),
        })
    log.info(
        "株高挂接完毕 [{}]: 有效={}/{} 平均株高={}m 最大株高={}m",
        summary["source_label"],
        len(heights),
        total,
        summary.get("mean_height_m", "-"),
        summary.get("max_height_m", "-"),
    )
    return summary


def _match_in_dir(
    image_path: Path,
    directory: Optional[str | Path],
    suffixes: tuple[str, ...],
    extra_stems: tuple[str, ...],
) -> Optional[str]:
    if not directory:
        return None
    root = Path(directory)
    if not root.is_dir():
        return None

    stem = image_path.stem
    candidates_by_stem = [stem, *(f"{stem}{extra}" for extra in extra_stems)]
    files = [item for item in sorted(root.iterdir()) if item.is_file() and item.suffix.lower() in suffixes]
    by_lower = {item.stem.lower(): item for item in files}
    for cand in candidates_by_stem:
        hit = by_lower.get(cand.lower())
        if hit is not None:
            return str(hit)

    # 若高程目录只有一个文件且与当前影像空间重叠，作为整区共用的高程底座
    if len(files) == 1:
        single = files[0]
        kind = "las" if single.suffix.lower() in (".las", ".laz") else "dsm"
        issues = check_elevation_overlap(image_path, **{f"{kind}_path": single})
        if not any(item["severity"] == "ERROR" for item in issues):
            return str(single)
    return None


def resolve_elevation_for_scene(
    image_path: str | Path,
    *,
    dsm_dir: Optional[str | Path] = None,
    dem_dir: Optional[str | Path] = None,
    chm_dir: Optional[str | Path] = None,
    las_dir: Optional[str | Path] = None,
) -> dict[str, Optional[str]]:
    """为批处理单景自动匹配对应的高程文件."""
    img = Path(image_path)
    tif_exts = (".tif", ".tiff")
    las_exts = (".las", ".laz")
    dsm = _match_in_dir(img, dsm_dir, tif_exts, ("_dsm", "-dsm"))
    dem = _match_in_dir(img, dem_dir, tif_exts, ("_dem", "-dem"))
    chm = _match_in_dir(img, chm_dir, tif_exts, ("_chm", "-chm"))
    las = _match_in_dir(img, las_dir, las_exts, ("_las", "-las"))
    if dem and not dsm:
        dem = None
    return {
        "dsm_path": dsm,
        "dem_path": dem,
        "chm_path": chm,
        "las_path": las,
    }
