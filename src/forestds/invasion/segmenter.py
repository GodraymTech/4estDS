"""互花米草等外来入侵种多层级切片分割引擎。

把“观察范围(tile_sizes)”与“模型输入尺寸(model_input_size)”解耦：
- 支持预设层级 `--tile-levels` (1~4，默认 3 层: 2048, 4096, 8192)
- 支持互斥的自定义尺度列表 `--tile-sizes` (如 "2048,4096,8192") 或单尺度 `--tile-size`
- 所有层级复用同一模型实例推理，通过磁盘分块掩膜流式汇总、闭运算、来源层级位图追踪与 GDAL 矢量化，
  避免超大正射 GeoTIFF 在内存中分配整幅数组。
"""
from __future__ import annotations

import csv
import json
import logging
import math
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Sequence, Union

import cv2
import numpy as np
import rasterio
from pyproj import CRS as PyprojCRS
from pyproj import Geod, Transformer
from rasterio.crs import CRS
from rasterio.features import geometry_mask, shapes
from rasterio.transform import Affine, xy
from rasterio.windows import Window, bounds as window_bounds, transform as window_transform
from scipy.ndimage import binary_closing
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, box, mapping, shape
from shapely.ops import transform as transform_geometry, unary_union
from shapely.strtree import STRtree
from shapely.validation import make_valid

from ..cancellation import check_cancelled
from .. import paths

log = logging.getLogger("forestds.invasion")

DEFAULT_TILE_SIZES: tuple[int, ...] = (2048, 4096, 8192, 16384)
DEFAULT_TILE_LEVELS: int = 3
MAX_TILE_LEVELS: int = 8  # provenance 掩膜以 uint8 位图记录来源层级
MASK_BLOCK_SIZE: int = 512
MORPHOLOGY_KERNEL_SIZE: int = 5
DEFAULT_INVASION_SPECIES: str = "互花米草 (Spartina alterniflora)"

Geometry = Union[Polygon, MultiPolygon]


@dataclass
class RasterMetadata:
    """栅格影像元数据实体。"""

    path: Path
    width: int
    height: int
    count: int
    dtype: str
    crs: Optional[CRS]
    transform: Affine
    nodata: Optional[float]
    gsd_x_m: float
    gsd_y_m: float
    pixel_area_m2: float
    coverage_area_hm2: float
    is_geographic: bool


@dataclass(frozen=True)
class InferenceLevel:
    """一个上下文尺度及其已规划的有效窗口。"""

    index: int
    tile_size: int
    windows: tuple[tuple[int, int, int, int], ...]


@dataclass(frozen=True)
class TileEvidence:
    """给最终面要素回填模型置信度的轻量级切片证据。"""

    geometry: Polygon
    confidence: float


@dataclass
class InvasionPatchRecord:
    """单个入侵种连片斑块记录（同时保留源 CRS 几何与 WGS84 GeoJSON）。"""

    patch_id: str
    species: str
    confidence: float
    area_m2: float
    area_hm2: float
    perimeter_m: float
    shape_index: float = 1.0
    source_levels: str = ""
    management_status: str = "pending"
    polygon_geo: Optional[Geometry] = None
    polygon_wgs84: Optional[dict[str, Any]] = None
    center_lng: float = 0.0
    center_lat: float = 0.0
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass
class SegmentationArtifacts:
    """一次多层级分割任务产生的成果索引。"""

    planned_levels: list[dict[str, Any]]
    skipped_levels: list[dict[str, Any]]
    level_vector_paths: dict[int, str]
    final_vector_path: str
    manifest_path: str
    valid_area_hm2: float = 0.0
    total_area_hm2: float = 0.0
    invasion_ratio_percent: float = 0.0


def classify_patch_risk(area_m2: float) -> str:
    """根据斑块面积 (m²) 划分爆发风险等级。

    - high: >= 1000 m² (重度核心连片区)
    - medium: 100 ~ 1000 m² (中度扩张斑块)
    - low: < 100 m² (零星早期萌发点，最高优先除治)
    """
    if area_m2 >= 1000.0:
        return "high"
    if area_m2 >= 100.0:
        return "medium"
    return "low"


def _pyproj_crs(crs: CRS | str | PyprojCRS | None) -> PyprojCRS:
    if crs is None:
        return PyprojCRS.from_epsg(4326)
    return PyprojCRS.from_user_input(crs)


def wgs84_geometry(geom: Any, crs: CRS | str | PyprojCRS | None) -> Any:
    """将任意源 CRS 的几何对象转换至 EPSG:4326 (lon, lat)。"""
    if geom is None or geom.is_empty:
        return geom
    source = _pyproj_crs(crs)
    wgs84 = PyprojCRS.from_epsg(4326)
    if source == wgs84:
        return geom
    transformer = Transformer.from_crs(source, wgs84, always_xy=True)
    return transform_geometry(transformer.transform, geom)


def from_wgs84_geometry(geom: Any, target_crs: CRS | str | PyprojCRS | None) -> Any:
    """将 EPSG:4326 几何对象转换至目标 CRS。"""
    if geom is None or geom.is_empty:
        return geom
    target = _pyproj_crs(target_crs)
    wgs84 = PyprojCRS.from_epsg(4326)
    if target == wgs84:
        return geom
    transformer = Transformer.from_crs(wgs84, target, always_xy=True)
    return transform_geometry(transformer.transform, geom)


def local_metric_crs(geom: Any, crs: CRS | str | PyprojCRS | None) -> PyprojCRS:
    """返回适合局部距离与面积计算的米制 UTM CRS。"""
    source = _pyproj_crs(crs)
    if source.is_projected and source.axis_info and source.axis_info[0].unit_name == "metre":
        return source
    geographic = wgs84_geometry(geom, source)
    center = geographic.centroid
    zone = min(60, max(1, int((center.x + 180.0) // 6.0) + 1))
    return PyprojCRS.from_epsg(32600 + zone if center.y >= 0 else 32700 + zone)


def to_metric_geometry(
    geom: Any,
    crs: CRS | str | PyprojCRS | None,
    area_crs: CRS | str | PyprojCRS | None = None,
) -> Any:
    source = _pyproj_crs(crs)
    target = _pyproj_crs(area_crs) if area_crs is not None else local_metric_crs(geom, source)
    if not target.is_projected:
        raise ValueError("面积/距离计算 CRS 必须为投影坐标系")
    if source == target:
        return geom
    transformer = Transformer.from_crs(source, target, always_xy=True)
    return transform_geometry(transformer.transform, geom)


def calculate_polygon_metrics(
    geom: Any,
    crs: CRS | str | PyprojCRS | None = "EPSG:4326",
    area_crs: CRS | str | PyprojCRS | None = None,
) -> tuple[float, float, float]:
    """计算多边形物理面积 (m²)、周长 (m) 与形状指数 (Shape Index)。"""
    if geom is None or geom.is_empty:
        return 0.0, 0.0, 1.0
    if not geom.is_valid:
        geom = make_valid(geom)
    source = _pyproj_crs(crs)
    if area_crs is None and source.is_geographic:
        geod = Geod(ellps="WGS84")
        if hasattr(geod, "geometry_area_perimeter"):
            area_m2, perimeter_m = geod.geometry_area_perimeter(geom)
            area_m2, perimeter_m = abs(float(area_m2)), abs(float(perimeter_m))
        else:
            metric = to_metric_geometry(geom, source, area_crs)
            area_m2, perimeter_m = float(metric.area), float(metric.length)
    else:
        metric = to_metric_geometry(geom, source, area_crs)
        area_m2, perimeter_m = float(metric.area), float(metric.length)
    shape_index = perimeter_m / (2.0 * math.sqrt(math.pi * area_m2)) if area_m2 > 1e-9 else 1.0
    return max(0.0, area_m2), max(0.0, perimeter_m), shape_index


def compute_pixel_resolution(
    transform: Affine,
    crs: CRS | None,
    width: int,
    height: int,
) -> tuple[float, float, float]:
    """计算影像中心处物理 GSD 与像元面积。"""
    res_x, res_y = abs(transform.a), abs(transform.e)
    if crs is None or not crs.is_geographic:
        gsd_x = res_x if res_x > 0 else 0.05
        gsd_y = res_y if res_y > 0 else 0.05
        return gsd_x, gsd_y, gsd_x * gsd_y
    center_x, center_y = xy(transform, height / 2.0, width / 2.0)
    geod = Geod(ellps="WGS84")
    gsd_x = geod.line_length([center_x - res_x / 2, center_x + res_x / 2], [center_y, center_y])
    gsd_y = geod.line_length([center_x, center_x], [center_y - res_y / 2, center_y + res_y / 2])
    return abs(gsd_x), abs(gsd_y), abs(gsd_x * gsd_y)


def read_raster_metadata(image_path: str | Path) -> RasterMetadata:
    """安全读取遥感栅格基础元数据与物理空间属性。"""
    img_p = Path(image_path)
    if not img_p.exists():
        raise FileNotFoundError(f"栅格影像文件不存在: {img_p}")

    with rasterio.open(img_p) as src:
        w, h = src.width, src.height
        crs = src.crs
        transform = src.transform
        count = src.count
        dtype = str(src.dtypes[0])
        nodata = src.nodata

        gsd_x, gsd_y, px_area = compute_pixel_resolution(transform, crs, w, h)
        footprint = box(*src.bounds)
        if crs is not None:
            coverage_hm2 = calculate_polygon_metrics(footprint, crs)[0] / 10000.0
            is_geo = bool(crs.is_geographic)
        else:
            coverage_hm2 = (w * h * px_area) / 10000.0
            is_geo = False

    return RasterMetadata(
        path=img_p,
        width=w,
        height=h,
        count=count,
        dtype=dtype,
        crs=crs,
        transform=transform,
        nodata=nodata,
        gsd_x_m=gsd_x,
        gsd_y_m=gsd_y,
        pixel_area_m2=px_area,
        coverage_area_hm2=coverage_hm2,
        is_geographic=is_geo,
    )


def compute_exg_index(rgb_arr: np.ndarray) -> np.ndarray:
    """计算可见光超绿植被指数 (EXG = 2*G - R - B)。"""
    if rgb_arr.ndim != 3:
        raise ValueError(f"输入数组必须为 3 通道遥感影像，当前维度为: {rgb_arr.shape}")
    if rgb_arr.shape[0] in (3, 4) and rgb_arr.shape[2] not in (3, 4):
        r = rgb_arr[0].astype(np.float32)
        g = rgb_arr[1].astype(np.float32)
        b = rgb_arr[2].astype(np.float32)
    else:
        r = rgb_arr[:, :, 0].astype(np.float32)
        g = rgb_arr[:, :, 1].astype(np.float32)
        b = rgb_arr[:, :, 2].astype(np.float32)
    return 2.0 * g - r - b


def parse_tile_sizes_arg(raw: Union[str, Sequence[int], None]) -> Optional[tuple[int, ...]]:
    """解析逗号分隔的字符串或整数序列为切片尺度元组。"""
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        parts = [item.strip() for item in text.split(",") if item.strip()]
        if not parts:
            raise ValueError("自定义切片尺度列表不能为空")
        return _parse_tile_sizes(parts)
    return _parse_tile_sizes(raw)


def _parse_tile_sizes(tile_sizes: Sequence[Any]) -> tuple[int, ...]:
    """校验并去重稳定化自定义尺度。"""
    parsed: list[int] = []
    for value in tile_sizes:
        try:
            size = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"切片尺度必须为正整数，当前值为: {value!r}") from exc
        if size <= 0:
            raise ValueError(f"切片尺度必须大于 0，当前值为: {size}")
        if size not in parsed:
            parsed.append(size)

    if not parsed:
        raise ValueError("至少需要一个切片尺度")
    if len(parsed) > MAX_TILE_LEVELS:
        raise ValueError(f"最多支持 {MAX_TILE_LEVELS} 个层级，当前为 {len(parsed)}")
    return tuple(parsed)


def resolve_tile_sizes(
    *,
    tile_levels: Optional[int] = None,
    tile_sizes: Optional[Union[str, Sequence[int]]] = None,
    tile_size: Optional[int] = None,
) -> tuple[int, ...]:
    """解析互斥的多尺度参数 (tile_levels / tile_sizes / tile_size)。

    默认采用 3 个层级: (2048, 4096, 8192)。
    """
    parsed_sizes = parse_tile_sizes_arg(tile_sizes)
    provided = sum(
        1
        for item in (tile_levels, parsed_sizes, tile_size)
        if item is not None
    )
    if provided > 1:
        raise ValueError("tile_levels、tile_sizes 与 tile_size 参数彼此互斥，请仅指定其中一项")

    if parsed_sizes is not None:
        return parsed_sizes
    if tile_levels is not None:
        lvl = int(tile_levels)
        if lvl < 1 or lvl > len(DEFAULT_TILE_SIZES):
            raise ValueError(
                f"tile_levels 必须在 1 到 {len(DEFAULT_TILE_SIZES)} 之间，当前为 {tile_levels}"
            )
        return DEFAULT_TILE_SIZES[:lvl]
    if tile_size is not None:
        return _parse_tile_sizes((tile_size,))
    return DEFAULT_TILE_SIZES[:DEFAULT_TILE_LEVELS]


def polygonal(geom: Any) -> Optional[Geometry]:
    """将几何安全收敛为 Polygon / MultiPolygon。"""
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom if not geom.is_empty else None
    if isinstance(geom, GeometryCollection):
        polys = [polygonal(item) for item in geom.geoms]
        polys = [item for item in polys if item is not None]
        if not polys:
            return None
        merged = unary_union(polys)
        return merged if isinstance(merged, (Polygon, MultiPolygon)) and not merged.is_empty else None
    return None


def clip_invasion_patches(
    patches: list[InvasionPatchRecord],
    extent: Any,
    crs: Any,
    min_area_m2: float = 0.0,
    area_crs: Any = None,
) -> list[InvasionPatchRecord]:
    """按有效分析范围裁剪斑块，并重算物理面积、周长、形状指数与 WGS84 几何。"""
    clipped: list[InvasionPatchRecord] = []
    for patch in patches:
        if patch.polygon_geo is None:
            continue
        geometry = polygonal(patch.polygon_geo.intersection(extent))
        if geometry is None:
            continue
        area_m2, perimeter_m, shape_index = calculate_polygon_metrics(geometry, crs, area_crs=area_crs)
        if area_m2 < min_area_m2:
            continue
        geom_wgs84 = polygonal(wgs84_geometry(geometry, crs))
        if geom_wgs84 is None:
            continue
        centroid = geom_wgs84.centroid
        patch.polygon_geo = geometry
        patch.polygon_wgs84 = mapping(geom_wgs84)
        patch.center_lng = float(centroid.x)
        patch.center_lat = float(centroid.y)
        patch.area_m2 = round(area_m2, 2)
        patch.area_hm2 = round(area_m2 / 10000.0, 6)
        patch.perimeter_m = round(perimeter_m, 2)
        patch.shape_index = round(shape_index, 3)
        patch.properties["shape_idx"] = patch.shape_index
        patch.properties["risk_level"] = classify_patch_risk(patch.area_m2)
        clipped.append(patch)

    # 按面积降序排列并编号 SP_0001 ...
    clipped.sort(key=lambda item: item.area_m2, reverse=True)
    for index, patch in enumerate(clipped, 1):
        patch.patch_id = f"SP_{index:04d}"
    return clipped


def export_invasion_patches(
    patches: Sequence[InvasionPatchRecord],
    output_path: str | Path,
    crs_wkt: Optional[str] = None,
    export_format: str = "geojson",
    zip_shapefile: bool = False,
) -> Path:
    """将互花米草等外来入侵种连片面状多边形导出为 GeoJSON / Shapefile / CSV。"""
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = (export_format or "geojson").lower().strip()

    if fmt == "csv":
        target = out_file.with_suffix(".csv")
        fieldnames = [
            "patch_id",
            "species",
            "confidence",
            "area_m2",
            "area_hm2",
            "perimeter_m",
            "shape_index",
            "risk_level",
            "management_status",
            "source_levels",
            "center_lng",
            "center_lat",
        ]
        with target.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=fieldnames)
            writer.writeheader()
            for p in patches:
                writer.writerow(
                    {
                        "patch_id": p.patch_id,
                        "species": p.species,
                        "confidence": round(p.confidence, 4),
                        "area_m2": round(p.area_m2, 2),
                        "area_hm2": round(p.area_hm2, 6),
                        "perimeter_m": round(p.perimeter_m, 2),
                        "shape_index": round(p.shape_index, 3),
                        "risk_level": classify_patch_risk(p.area_m2),
                        "management_status": p.management_status,
                        "source_levels": p.source_levels or p.properties.get("src_lvls", ""),
                        "center_lng": round(p.center_lng, 6),
                        "center_lat": round(p.center_lat, 6),
                    }
                )
        return target

    if fmt in ("geojson", "json"):
        target = out_file.with_suffix(".geojson")
        features = []
        for p in patches:
            geom_dict = p.polygon_wgs84
            if geom_dict is None and p.polygon_geo is not None:
                geom_wgs = wgs84_geometry(p.polygon_geo, crs_wkt or "EPSG:4326")
                geom_dict = mapping(geom_wgs)
            if geom_dict is None:
                continue
            props = {
                "patch_id": p.patch_id,
                "species": p.species,
                "confidence": round(p.confidence, 4),
                "area_m2": round(p.area_m2, 2),
                "area_hm2": round(p.area_hm2, 6),
                "perim_m": round(p.perimeter_m, 2),
                "shape_idx": round(p.shape_index, 3),
                "risk_level": classify_patch_risk(p.area_m2),
                "status": p.management_status,
                "src_lvls": p.source_levels or p.properties.get("src_lvls", ""),
                "center_lng": round(p.center_lng, 6),
                "center_lat": round(p.center_lat, 6),
            }
            for k, v in p.properties.items():
                if k not in props:
                    props[k] = v
            features.append({"type": "Feature", "geometry": geom_dict, "properties": props})
        fc = {"type": "FeatureCollection", "features": features}
        target.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
        return target

    if fmt in ("shp", "shapefile"):
        import geopandas as gpd

        records = []
        geometries = []
        use_wgs84 = crs_wkt is None
        for p in patches:
            geom = p.polygon_geo
            if geom is None and p.polygon_wgs84 is not None:
                geom = shape(p.polygon_wgs84)
                use_wgs84 = True
            if geom is None:
                continue
            records.append(
                {
                    "patch_id": p.patch_id,
                    "species": p.species[:80],
                    "conf": round(p.confidence, 4),
                    "area_m2": round(p.area_m2, 2),
                    "area_hm2": round(p.area_hm2, 6),
                    "perim_m": round(p.perimeter_m, 2),
                    "shape_idx": round(p.shape_index, 3),
                    "risk_lvl": classify_patch_risk(p.area_m2),
                    "status": p.management_status[:16],
                    "src_lvls": (p.source_levels or str(p.properties.get("src_lvls", "")))[:32],
                }
            )
            geometries.append(geom)

        crs_val = "EPSG:4326" if use_wgs84 else crs_wkt
        if records:
            gdf = gpd.GeoDataFrame(records, geometry=geometries, crs=crs_val)
        else:
            gdf = gpd.GeoDataFrame(
                columns=[
                    "patch_id",
                    "species",
                    "conf",
                    "area_m2",
                    "area_hm2",
                    "perim_m",
                    "shape_idx",
                    "risk_lvl",
                    "status",
                    "src_lvls",
                    "geometry",
                ],
                geometry="geometry",
                crs=crs_val,
            )
        shp_path = out_file.with_suffix(".shp")
        gdf.to_file(shp_path, driver="ESRI Shapefile", encoding="utf-8")
        if zip_shapefile:
            zip_path = out_file.with_suffix(".zip")
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg"):
                    part = out_file.with_suffix(ext)
                    if part.exists():
                        zf.write(part, arcname=part.name)
            return zip_path
        return shp_path

    raise ValueError(f"不支持的入侵斑块导出格式: {export_format}")


def resolve_invasion_weights(weights_spec: Optional[str | Path]) -> Optional[Path]:
    """解析互花米草分割模型权重路径。"""
    repo_dir = Path(__file__).resolve().parents[3]
    if not weights_spec:
        default_rel = Path(".4estDS/models/m08-spartina-yolo26l-seg.pt")
        candidates = [
            repo_dir / default_rel,
            paths.models_dir() / "m08-spartina-yolo26l-seg.pt",
        ]
        for cand in candidates:
            if cand.exists():
                return cand
        return candidates[0]

    raw = str(weights_spec).strip()
    if raw.lower() in ("mock", "exg", "none"):
        return None
    p = Path(raw)
    if p.exists():
        return p
    repo_cand = repo_dir / p
    if repo_cand.exists():
        return repo_cand
    models_cand = paths.models_dir() / p.name
    if models_cand.exists():
        return models_cand
    return p


class SpartinaSegmenter:
    """互花米草等外来入侵种连片斑块多层级分割与 GIS 导出器。"""

    def __init__(
        self,
        weights_path: Optional[str | Path] = None,
        tile_size: Optional[int] = None,
        overlap_rate: float = 0.15,
        min_patch_area_m2: float = 10.0,
        conf_threshold: float = 0.30,
        device: Optional[str] = None,
        enable_morphology: bool = True,
        *,
        tile_levels: Optional[int] = None,
        tile_sizes: Optional[Union[str, Sequence[int]]] = None,
        model_input_size: int = 1024,
        area_crs: Optional[str] = None,
        species: str = DEFAULT_INVASION_SPECIES,
        use_mock: bool = False,
    ):
        if not 0.0 <= float(overlap_rate) < 1.0:
            raise ValueError(f"切片重叠率必须位于 [0, 1)，当前为 {overlap_rate}")
        if int(model_input_size) <= 0:
            raise ValueError("模型输入尺寸必须大于 0")

        self.tile_sizes = resolve_tile_sizes(
            tile_levels=tile_levels,
            tile_sizes=tile_sizes,
            tile_size=tile_size,
        )
        self.tile_size = self.tile_sizes[0]
        self.overlap_rate = float(overlap_rate)
        self.min_patch_area_m2 = float(min_patch_area_m2)
        self.conf_threshold = float(conf_threshold)
        self.device = device
        self.enable_morphology = enable_morphology
        self.model_input_size = int(model_input_size)
        self.area_crs = area_crs
        self.species = (species or DEFAULT_INVASION_SPECIES).strip()
        self.use_mock = use_mock
        self.weights_path = None if use_mock else resolve_invasion_weights(weights_path)
        self._model = None
        self.last_artifacts: Optional[SegmentationArtifacts] = None

        if not self.use_mock and self.weights_path and self.weights_path.exists():
            log.info(f"加载 YOLO-Seg 入侵种分割模型: '{self.weights_path}'")
            try:
                from ultralytics import YOLO

                self._model = YOLO(str(self.weights_path))
                log.info(f"YOLO-Seg 模型加载成功，类别: {getattr(self._model, 'names', {})}")
            except Exception as exc:
                log.warning(f"YOLO-Seg 模型加载异常 ({exc})，降级为可见光光谱指数 (EXG) 分割引擎")
        else:
            log.info("采用可见光超绿植被指数 (EXG) 启发式分割引擎执行斑块提取")

    def _generate_windows(self, width: int, height: int, tile_size: int) -> tuple[tuple[int, int, int, int], ...]:
        """生成覆盖全图的窗口；小图只产生一个真实范围窗口。"""
        if width <= 0 or height <= 0:
            raise ValueError(f"影像尺寸必须为正数，当前为 {width}x{height}")
        stride = max(1, int(round(tile_size * (1.0 - self.overlap_rate))))
        windows: list[tuple[int, int, int, int]] = []
        y = 0
        while y < height:
            y2 = min(y + tile_size, height)
            x = 0
            while x < width:
                x2 = min(x + tile_size, width)
                windows.append((x, y, x2, y2))
                if x2 >= width:
                    break
                x += stride
            if y2 >= height:
                break
            y += stride
        return tuple(windows)

    def build_inference_plan(self, width: int, height: int) -> tuple[list[InferenceLevel], list[dict[str, Any]]]:
        """一次性规划全部层级，并消除跨层级等效窗口。"""
        seen_windows: set[tuple[int, int, int, int]] = set()
        levels: list[InferenceLevel] = []
        skipped: list[dict[str, Any]] = []
        for index, size in enumerate(self.tile_sizes, start=1):
            all_windows = self._generate_windows(width, height, size)
            unique_windows = tuple(window for window in all_windows if window not in seen_windows)
            seen_windows.update(unique_windows)
            if not unique_windows:
                skipped.append({"index": index, "tile_size": size, "reason": "与较小层级窗口完全等效"})
                continue
            levels.append(InferenceLevel(index=index, tile_size=size, windows=unique_windows))
        return levels, skipped

    @staticmethod
    def _align_canvas_mask_to_tile(canvas_mask: np.ndarray, tile_shape: tuple[int, int]) -> np.ndarray:
        """把 letterbox 画布上的掩膜逆变换回原始窗口坐标。"""
        tile_height, tile_width = int(tile_shape[0]), int(tile_shape[1])
        if tile_height <= 0 or tile_width <= 0:
            return np.zeros((max(tile_height, 0), max(tile_width, 0)), dtype=np.uint8)

        canvas_height, canvas_width = canvas_mask.shape[:2]
        gain = min(canvas_height / tile_height, canvas_width / tile_width)
        content_height = min(canvas_height, max(1, int(round(tile_height * gain))))
        content_width = min(canvas_width, max(1, int(round(tile_width * gain))))
        offset_y = max(0, (canvas_height - content_height) // 2)
        offset_x = max(0, (canvas_width - content_width) // 2)
        content = canvas_mask[offset_y : offset_y + content_height, offset_x : offset_x + content_width]
        if content.size == 0:
            return np.zeros((tile_height, tile_width), dtype=np.uint8)
        if content.shape == (tile_height, tile_width):
            return content.astype(np.uint8, copy=False)
        return cv2.resize(content, (tile_width, tile_height), interpolation=cv2.INTER_NEAREST)

    def _segment_tile_yolo(self, tile_bgr: np.ndarray) -> tuple[np.ndarray, Optional[float]]:
        """固定模型输入尺寸推理，再把掩膜逆变换回原窗口。"""
        tile_height, tile_width = tile_bgr.shape[:2]
        if tile_height <= 0 or tile_width <= 0:
            return np.zeros((tile_height, tile_width), dtype=np.uint8), None
        if np.max(tile_bgr[:, :, 1]) < 20 and np.max(tile_bgr[:, :, 2]) < 20:
            return np.zeros((tile_height, tile_width), dtype=np.uint8), None

        results = self._model.predict(
            source=tile_bgr,
            conf=self.conf_threshold,
            imgsz=self.model_input_size,
            device=self.device,
            verbose=False,
        )
        if not results or results[0].masks is None or len(results[0].masks) == 0:
            return np.zeros((tile_height, tile_width), dtype=np.uint8), None

        result = results[0]
        canvas_mask = (result.masks.data > 0.5).any(dim=0).cpu().numpy().astype(np.uint8)
        combined = self._align_canvas_mask_to_tile(canvas_mask, (tile_height, tile_width))
        confidence = None
        if result.boxes is not None and len(result.boxes):
            confidence = float(result.boxes.conf.max().item())
        return combined, confidence

    @staticmethod
    def _segment_tile_exg(tile_rgb: np.ndarray) -> tuple[np.ndarray, Optional[float]]:
        """基于 EXG 的无权重启发式分割路径。"""
        exg = compute_exg_index(tile_rgb)
        std_val = float(np.std(exg))
        if std_val < 1e-3:
            # 若整幅图像颜色均匀但 G 明显高于 R/B，也允许提取用于测试合成图像
            if float(np.mean(exg)) > 25.0:
                return np.ones(exg.shape[:2], dtype=np.uint8), 0.78
            return np.zeros(exg.shape[:2], dtype=np.uint8), None
        threshold = float(np.mean(exg) + 0.85 * std_val)
        mask = (exg > threshold).astype(np.uint8)
        if not np.any(mask):
            return mask, None
        return mask, 0.82

    @staticmethod
    def _to_uint8(tile: np.ndarray) -> np.ndarray:
        """用数据类型的稳定范围转换为 8 位图。"""
        if tile.dtype == np.uint8:
            return tile
        if np.issubdtype(tile.dtype, np.integer):
            maximum = max(np.iinfo(tile.dtype).max, 1)
            return np.clip(tile.astype(np.float32) * (255.0 / maximum), 0, 255).astype(np.uint8)
        finite_max = float(np.nanmax(tile)) if tile.size else 0.0
        scaled = tile * 255.0 if finite_max <= 1.0 else tile
        return np.nan_to_num(np.clip(scaled, 0, 255), nan=0).astype(np.uint8)

    @staticmethod
    def _mask_profile(meta: RasterMetadata) -> dict[str, Any]:
        return {
            "driver": "GTiff",
            "height": meta.height,
            "width": meta.width,
            "count": 1,
            "dtype": "uint8",
            "crs": meta.crs,
            "transform": meta.transform,
            "nodata": 0,
            "tiled": True,
            "blockxsize": MASK_BLOCK_SIZE,
            "blockysize": MASK_BLOCK_SIZE,
            "compress": "DEFLATE",
            "BIGTIFF": "IF_SAFER",
        }

    def _close_mask_tiled(self, source_path: Path, output_path: Path, meta: RasterMetadata) -> Path:
        """带 halo 的分块闭运算，避免整图掩膜进入内存。"""
        halo = MORPHOLOGY_KERNEL_SIZE - 1
        structure = np.ones((MORPHOLOGY_KERNEL_SIZE, MORPHOLOGY_KERNEL_SIZE), dtype=bool)
        with rasterio.open(source_path) as source, rasterio.open(output_path, "w", **self._mask_profile(meta)) as target:
            for _, core_window in source.block_windows(1):
                x1 = max(0, int(core_window.col_off) - halo)
                y1 = max(0, int(core_window.row_off) - halo)
                x2 = min(meta.width, int(core_window.col_off + core_window.width) + halo)
                y2 = min(meta.height, int(core_window.row_off + core_window.height) + halo)
                expanded = Window(x1, y1, x2 - x1, y2 - y1)
                closed = binary_closing(source.read(1, window=expanded).astype(bool), structure=structure).astype(np.uint8)
                row_offset = int(core_window.row_off) - y1
                col_offset = int(core_window.col_off) - x1
                core = closed[
                    row_offset : row_offset + int(core_window.height),
                    col_offset : col_offset + int(core_window.width),
                ]
                target.write(core, 1, window=core_window)
        return output_path

    @staticmethod
    def _tile_evidence_geometry(window: tuple[int, int, int, int], transform: Affine) -> Polygon:
        x1, y1, x2, y2 = window
        return Polygon([transform * (x1, y1), transform * (x2, y1), transform * (x2, y2), transform * (x1, y2)])

    @staticmethod
    def _build_evidence_index(evidence: Sequence[TileEvidence]):
        if not evidence:
            return None, []
        return STRtree([item.geometry for item in evidence]), list(evidence)

    @staticmethod
    def _evidence_confidence(geometry: Any, tree: Any, evidence: Sequence[TileEvidence]) -> Optional[float]:
        if tree is None:
            return None
        indexes = tree.query(geometry, predicate="intersects")
        values = [evidence[int(index)].confidence for index in indexes if evidence[int(index)].geometry.intersects(geometry)]
        return max(values) if values else None

    @staticmethod
    def _levels_from_bitset(bitset: int) -> str:
        return ",".join(str(index + 1) for index in range(MAX_TILE_LEVELS) if bitset & (1 << index))

    def _attach_source_levels(self, patches: Sequence[InvasionPatchRecord], provenance_path: Path) -> None:
        """单次扫描来源层级位图，为每个最终面回填真实覆盖过的层级。"""
        if not patches:
            return
        geometries = [patch.polygon_geo for patch in patches if patch.polygon_geo is not None]
        if len(geometries) != len(patches):
            return
        tree = STRtree(geometries)
        bitsets = [0] * len(geometries)

        with rasterio.open(provenance_path) as provenance:
            for _, block_window in provenance.block_windows(1):
                block_geometry = box(*window_bounds(block_window, provenance.transform))
                candidate_indexes = tree.query(block_geometry, predicate="intersects")
                if not len(candidate_indexes):
                    continue
                values = provenance.read(1, window=block_window)
                if not values.any():
                    continue

                block_transform = window_transform(block_window, provenance.transform)
                for raw_index in candidate_indexes:
                    index = int(raw_index)
                    inside = geometry_mask(
                        [mapping(geometries[index])],
                        out_shape=values.shape,
                        transform=block_transform,
                        invert=True,
                    )
                    covered = values[inside]
                    if covered.size:
                        bitsets[index] |= int(np.bitwise_or.reduce(covered, initial=0))

        for patch, bitset in zip(patches, bitsets):
            lvl_str = self._levels_from_bitset(bitset)
            patch.source_levels = lvl_str
            patch.properties["src_lvls"] = lvl_str

    def _vectorize_mask(
        self,
        mask_path: Path,
        meta: RasterMetadata,
        *,
        source_levels: Optional[str] = None,
        evidence: Sequence[TileEvidence] = (),
    ) -> List[InvasionPatchRecord]:
        """以 GDAL 流式扫描临时掩膜并矢量化为多边形记录。"""
        evidence_tree, evidence_items = self._build_evidence_index(evidence)
        patches: list[InvasionPatchRecord] = []
        engine = "YOLO-Seg" if self._model is not None else "EXG-Baseline"
        with rasterio.open(mask_path) as source:
            for geom_dict, value in shapes(rasterio.band(source, 1), mask=rasterio.band(source, 1), transform=source.transform):
                if value != 1:
                    continue
                raw_geometry = polygonal(shape(geom_dict))
                if raw_geometry is None:
                    continue
                area_m2, perimeter_m, shape_index = calculate_polygon_metrics(
                    raw_geometry, meta.crs, area_crs=self.area_crs
                )
                if area_m2 < self.min_patch_area_m2:
                    continue

                confidence = self._evidence_confidence(raw_geometry, evidence_tree, evidence_items)
                conf_val = round(confidence if confidence is not None else 0.80, 4)
                geom_wgs84 = polygonal(wgs84_geometry(raw_geometry, meta.crs))
                if geom_wgs84 is None:
                    continue
                centroid = geom_wgs84.centroid
                lvl_val = source_levels or ""
                patches.append(
                    InvasionPatchRecord(
                        patch_id=f"SP_{len(patches) + 1:04d}",
                        species=self.species,
                        confidence=conf_val,
                        area_m2=round(area_m2, 2),
                        area_hm2=round(area_m2 / 10000.0, 6),
                        perimeter_m=round(perimeter_m, 2),
                        shape_index=round(shape_index, 3),
                        source_levels=lvl_val,
                        management_status="pending",
                        polygon_geo=raw_geometry,
                        polygon_wgs84=mapping(geom_wgs84),
                        center_lng=float(centroid.x),
                        center_lat=float(centroid.y),
                        properties={
                            "shape_idx": round(shape_index, 3),
                            "engine": engine,
                            "src_lvls": lvl_val,
                            "risk_level": classify_patch_risk(area_m2),
                            "conf_mode": "tile_max" if self._model is not None else "baseline",
                        },
                    )
                )
        return patches

    def _merge_level_masks(
        self,
        level_masks: Iterable[tuple[InferenceLevel, Path]],
        final_mask_path: Path,
        provenance_path: Path,
        meta: RasterMetadata,
    ) -> None:
        """像素并集最终掩膜，并以位图记录每个像素来自哪些层级。"""
        with rasterio.open(final_mask_path, "w+", **self._mask_profile(meta)) as final_mask, rasterio.open(
            provenance_path, "w+", **self._mask_profile(meta)
        ) as provenance:
            for level, level_mask_path in level_masks:
                bit = 1 << (level.index - 1)
                with rasterio.open(level_mask_path) as level_mask:
                    for _, window in level_mask.block_windows(1):
                        present = level_mask.read(1, window=window) > 0
                        if not np.any(present):
                            continue
                        existing_mask = final_mask.read(1, window=window)
                        existing_provenance = provenance.read(1, window=window)
                        existing_mask[present] = 1
                        existing_provenance[present] |= bit
                        final_mask.write(existing_mask, 1, window=window)
                        provenance.write(existing_provenance, 1, window=window)

    def segment_image(
        self,
        image_path: str | Path,
        output_dir: str | Path,
        *,
        export_format: str = "geojson",
        effective_wgs84_geom: Optional[Any] = None,
        run_id: Optional[str] = None,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[InvasionPatchRecord]:
        """执行一次多层级分割任务，返回最终融合后的斑块列表。"""
        image = Path(image_path)
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        meta = read_raster_metadata(image)

        with rasterio.open(image) as source:
            analysis_extent = box(*source.bounds)

        if effective_wgs84_geom is not None and not effective_wgs84_geom.is_empty:
            projected_eff = polygonal(from_wgs84_geometry(effective_wgs84_geom, meta.crs))
            if projected_eff is not None:
                intersected = polygonal(analysis_extent.intersection(projected_eff))
                if intersected is not None and not intersected.is_empty:
                    analysis_extent = intersected

        levels, skipped_levels = self.build_inference_plan(meta.width, meta.height)
        levels = [
            InferenceLevel(
                level.index,
                level.tile_size,
                tuple(
                    window
                    for window in level.windows
                    if box(
                        *window_bounds(
                            Window(window[0], window[1], window[2] - window[0], window[3] - window[1]),
                            meta.transform,
                        )
                    ).intersects(analysis_extent)
                ),
            )
            for level in levels
        ]
        levels = [level for level in levels if level.windows]
        if not levels:
            raise RuntimeError("有效作业区域内没有可执行的推理窗口")

        total_planned_windows = sum(len(level.windows) for level in levels)
        done_global_windows = 0

        log.info(
            f"开始入侵种多层级分割: 输入='{image.name}' 尺寸={meta.width}x{meta.height} "
            f"GSD={meta.gsd_x_m:.3f}m 覆盖面积={meta.coverage_area_hm2:.2f}hm² "
            f"层级={[(level.index, level.tile_size, len(level.windows)) for level in levels]} "
            f"模型输入={self.model_input_size}px"
        )

        level_vector_paths: dict[int, str] = {}
        level_masks: list[tuple[InferenceLevel, Path]] = []
        all_evidence: list[TileEvidence] = []
        crs_wkt = meta.crs.to_wkt() if meta.crs else None
        timings: dict[str, float] = {}
        t_task = time.perf_counter()

        with tempfile.TemporaryDirectory(prefix=f".{image.stem}_inv_mask_", dir=output) as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            with rasterio.open(image) as source:
                bands_count = min(3, source.count)
                read_indexes = list(range(1, bands_count + 1))
                for level in levels:
                    check_cancelled(run_id)
                    t_level = time.perf_counter()
                    raw_mask_path = temp_dir / f"level_{level.index}_raw.tif"
                    evidence: list[TileEvidence] = []
                    total_windows = len(level.windows)
                    progress_step = max(1, total_windows // 10)
                    with rasterio.open(raw_mask_path, "w+", **self._mask_profile(meta)) as level_mask:
                        for done, (x1, y1, x2, y2) in enumerate(level.windows, start=1):
                            check_cancelled(run_id)
                            window = Window(x1, y1, x2 - x1, y2 - y1)
                            tile = source.read(read_indexes, window=window)
                            if bands_count < 3:
                                tile = np.repeat(tile[:1], 3, axis=0)
                            tile_rgb = self._to_uint8(np.transpose(tile[:3], (1, 2, 0)))
                            if self._model is not None:
                                tile_mask, confidence = self._segment_tile_yolo(
                                    cv2.cvtColor(tile_rgb, cv2.COLOR_RGB2BGR)
                                )
                            else:
                                tile_mask, confidence = self._segment_tile_exg(tile_rgb)

                            done_global_windows += 1
                            if progress_cb is not None:
                                progress_cb(
                                    done_global_windows,
                                    total_planned_windows,
                                    f"层级 {level.index} ({level.tile_size}px) 窗口 {done}/{total_windows}",
                                )

                            if done % progress_step == 0 or done == total_windows:
                                log.info(
                                    f"层级 {level.index} ({level.tile_size}px) 进度: "
                                    f"{done}/{total_windows} 窗口, 已用 {time.perf_counter() - t_level:.1f}s"
                                )
                            if not np.any(tile_mask):
                                continue
                            existing = level_mask.read(1, window=window)
                            np.maximum(existing, tile_mask, out=existing)
                            level_mask.write(existing, 1, window=window)
                            if confidence is not None:
                                evidence.append(
                                    TileEvidence(
                                        geometry=self._tile_evidence_geometry((x1, y1, x2, y2), meta.transform),
                                        confidence=confidence,
                                    )
                                )
                    timings[f"level_{level.index}_inference"] = time.perf_counter() - t_level

                    t_morph = time.perf_counter()
                    processed_mask_path = raw_mask_path
                    if self.enable_morphology:
                        processed_mask_path = self._close_mask_tiled(
                            raw_mask_path, temp_dir / f"level_{level.index}_closed.tif", meta
                        )
                    timings[f"level_{level.index}_morphology"] = time.perf_counter() - t_morph

                    t_vector = time.perf_counter()
                    level_masks.append((level, processed_mask_path))
                    all_evidence.extend(evidence)
                    level_patches = self._vectorize_mask(
                        processed_mask_path, meta, source_levels=str(level.index), evidence=evidence
                    )
                    level_patches = clip_invasion_patches(
                        level_patches,
                        analysis_extent,
                        meta.crs,
                        min_area_m2=self.min_patch_area_m2,
                        area_crs=self.area_crs,
                    )
                    saved_level_path = export_invasion_patches(
                        level_patches,
                        output / f"{image.stem}_invasion_level_{level.index}",
                        crs_wkt=crs_wkt,
                        export_format="geojson",
                    )
                    level_vector_paths[level.index] = str(saved_level_path)
                    timings[f"level_{level.index}_vectorize_export"] = time.perf_counter() - t_vector

            check_cancelled(run_id)
            final_mask_path = temp_dir / "final_mask.tif"
            provenance_path = temp_dir / "final_provenance.tif"
            t_merge = time.perf_counter()
            self._merge_level_masks(level_masks, final_mask_path, provenance_path, meta)
            timings["merge_masks"] = time.perf_counter() - t_merge

            t_final = time.perf_counter()
            final_patches = self._vectorize_mask(final_mask_path, meta, evidence=all_evidence)
            final_patches = clip_invasion_patches(
                final_patches,
                analysis_extent,
                meta.crs,
                min_area_m2=self.min_patch_area_m2,
                area_crs=self.area_crs,
            )
            timings["final_vectorize"] = time.perf_counter() - t_final

            t_levels = time.perf_counter()
            self._attach_source_levels(final_patches, provenance_path)
            timings["final_source_levels"] = time.perf_counter() - t_levels

            t_export = time.perf_counter()
            saved_final_path = export_invasion_patches(
                final_patches,
                output / f"{image.stem}_invasion",
                crs_wkt=crs_wkt,
                export_format=export_format or "geojson",
            )
            # 始终确保生成一份标准 GeoJSON 供前端与复查读取
            if (export_format or "geojson").lower() not in ("geojson", "json"):
                export_invasion_patches(
                    final_patches,
                    output / f"{image.stem}_invasion",
                    crs_wkt=crs_wkt,
                    export_format="geojson",
                )
            timings["final_export"] = time.perf_counter() - t_export

        timings["total"] = time.perf_counter() - t_task

        total_area_hm2 = sum(item.area_hm2 for item in final_patches)
        valid_area_hm2 = (
            calculate_polygon_metrics(analysis_extent, meta.crs, area_crs=self.area_crs)[0] / 10000.0
        )
        ratio = total_area_hm2 / max(valid_area_hm2, 1e-9) * 100.0
        manifest_path = output / f"{image.stem}_invasion_manifest.json"
        manifest = {
            "image": str(image),
            "species": self.species,
            "image_size_px": [meta.width, meta.height],
            "coverage_area_hm2": round(meta.coverage_area_hm2, 6),
            "valid_area_hm2": round(valid_area_hm2, 6),
            "area_crs": self.area_crs,
            "model_input_size": self.model_input_size,
            "overlap_rate": self.overlap_rate,
            "min_patch_area_m2": self.min_patch_area_m2,
            "configured_tile_sizes": list(self.tile_sizes),
            "planned_levels": [
                {"index": level.index, "tile_size": level.tile_size, "window_count": len(level.windows)}
                for level in levels
            ],
            "skipped_levels": skipped_levels,
            "level_vector_paths": level_vector_paths,
            "final_vector_path": str(saved_final_path),
            "final_patch_count": len(final_patches),
            "final_area_hm2": round(total_area_hm2, 6),
            "invasion_ratio_percent": round(ratio, 4),
            "timings_seconds": {name: round(value, 2) for name, value in timings.items()},
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        self.last_artifacts = SegmentationArtifacts(
            planned_levels=manifest["planned_levels"],
            skipped_levels=skipped_levels,
            level_vector_paths=level_vector_paths,
            final_vector_path=str(saved_final_path),
            manifest_path=str(manifest_path),
            valid_area_hm2=round(valid_area_hm2, 6),
            total_area_hm2=round(total_area_hm2, 6),
            invasion_ratio_percent=round(ratio, 4),
        )
        log.info(
            f"入侵种多层级分割完成: 物种='{self.species}' 有效斑块={len(final_patches)} "
            f"累计面积={total_area_hm2:.4f}hm² 样区受害率={ratio:.2f}% 总耗时={timings['total']:.1f}s"
        )
        return final_patches
