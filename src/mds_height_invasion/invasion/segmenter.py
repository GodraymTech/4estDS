"""互花米草多层级切片分割引擎。

该模块把“观察范围”和“模型输入尺寸”分离：多个尺度的窗口提供不同
上下文，但每个窗口都会以同一个 ``model_input_size`` 送入 YOLO-Seg。
所有层级在一个任务中预先规划、复用同一个模型实例推理，并经由磁盘掩膜
汇总，避免超大 GeoTIFF 在内存中分配整幅数组。
"""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

import cv2
import numpy as np
import rasterio
from rasterio.features import geometry_mask, shapes
from rasterio.windows import Window, bounds as window_bounds, transform as window_transform
from scipy.ndimage import binary_closing
from shapely.geometry import MultiPolygon, Polygon, box, mapping, shape
from shapely.strtree import STRtree
from shapely.validation import make_valid

from ..analysis.spatial import (
    clip_invasion_patches,
    compute_valid_area_hm2,
    polygonal,
    raster_data_footprint,
    resolve_analysis_extent,
    save_analysis_extent,
)
from ..contracts import InvasionPatch
from ..export.gis import export_invasion_patches
from ..log import get_logger
from ..progress import Reporter, ensure_reporter
from ..scales import (  # noqa: F401  (重新导出，保持原有导入路径可用)
    DEFAULT_TILE_SIZES,
    MAX_TILE_LEVELS,
    parse_tile_sizes as _parse_tile_sizes,
    resolve_tile_sizes,
)
from ..utils.geo_calc import calculate_polygon_metrics
from ..utils.raster_io import compute_exg_index, read_raster_metadata

log = get_logger("spartina_seg")

BLOCK = 512
KERNEL = 5


@dataclass(frozen=True)
class Level:
    """一个上下文尺度及其已规划的有效窗口。"""

    index: int
    tile_size: int
    windows: tuple[tuple[int, int, int, int], ...]


@dataclass(frozen=True)
class TileConf:
    """给最终面要素回填模型置信度的轻量级切片证据。"""

    geometry: Polygon
    confidence: float


@dataclass
class SegOutput:
    """一次多层级分割任务产生的成果索引。"""

    planned_levels: list[dict]
    skipped_levels: list[dict]
    level_vector_paths: dict[int, str]
    final_vector_path: str
    manifest_path: str


class SpartinaSegmenter:
    """互花米草连片斑块多层级分割与 GIS 导出器。"""

    def __init__(
        self,
        weights_path: Optional[str | Path] = None,
        tile_size: Optional[int] = None,
        overlap_rate: float = 0.15,
        min_patch_area_m2: float = 10.0,
        conf_threshold: float = 0.25,
        device: Optional[str] = None,
        enable_morphology: bool = True,
        *,
        tile_levels: Optional[int] = None,
        tile_sizes: Optional[Sequence[int]] = None,
        model_input_size: int = 1024,
        area_crs: Optional[str] = None,
    ):
        if not 0.0 <= float(overlap_rate) < 1.0:
            raise ValueError(f"切片重叠率必须位于 [0, 1)，当前为 {overlap_rate}")
        if int(model_input_size) <= 0:
            raise ValueError("模型输入尺寸必须大于 0")

        self.weights_path = Path(weights_path) if weights_path else None
        self.tile_sizes = resolve_tile_sizes(
            tile_levels=tile_levels,
            tile_sizes=tile_sizes,
            tile_size=tile_size,
        )
        self.tile_size = self.tile_sizes[0]  # 兼容旧调用方读取。
        self.overlap_rate = float(overlap_rate)
        self.min_patch_area_m2 = float(min_patch_area_m2)
        self.conf_threshold = float(conf_threshold)
        self.device = device
        self.enable_morphology = enable_morphology
        self.model_input_size = int(model_input_size)
        self.area_crs = area_crs
        self._model = None
        self.last_output: Optional[SegOutput] = None

        if self.weights_path and self.weights_path.exists():
            log.info("加载 YOLO-Seg 分割模型: '{}'", self.weights_path)
            try:
                from ultralytics import YOLO

                self._model = YOLO(str(self.weights_path))
                log.info("YOLO-Seg 模型加载成功，模型类别: {}", getattr(self._model, "names", {}))
            except Exception as exc:
                log.warning("YOLO 模型加载异常: {}，将降级为光谱指数(EXG)启发式引擎", exc)
        else:
            log.info("未提供有效模型权重，系统采用可见光光谱指数(EXG)启发式分割引擎作为基线")

    def _generate_windows(
        self, width: int, height: int, tile_size: int
    ) -> tuple[tuple[int, int, int, int], ...]:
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

    def plan_levels(self, width: int, height: int) -> tuple[list[Level], list[dict]]:
        """一次性规划全部层级，并消除跨层级等效窗口。"""
        seen_windows: set[tuple[int, int, int, int]] = set()
        levels: list[Level] = []
        skipped: list[dict] = []
        for index, size in enumerate(self.tile_sizes, start=1):
            all_windows = self._generate_windows(width, height, size)
            unique_windows = tuple(window for window in all_windows if window not in seen_windows)
            seen_windows.update(unique_windows)
            if not unique_windows:
                skipped.append({"index": index, "tile_size": size, "reason": "与较小层级窗口完全等效"})
                continue
            levels.append(Level(index=index, tile_size=size, windows=unique_windows))
        return levels, skipped

    @staticmethod
    def _unpad_mask(canvas_mask: np.ndarray, tile_shape: tuple[int, int]) -> np.ndarray:
        """把 letterbox 画布上的掩膜逆变换回原始窗口坐标。

        ultralytics 预测默认把窗口等比缩放并居中 letterbox 到 ``imgsz`` 画布，
        ``masks.data`` 也停留在该画布上。这里按与 ultralytics ``scale_coords``
        相同的等比增益裁掉 padding 后再重采样；方形窗口下 padding 为 0，
        退化为直接缩放，与旧实现行为一致。
        """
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

    def _seg_yolo(self, tile_bgr: np.ndarray) -> tuple[np.ndarray, Optional[float]]:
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
        combined = self._unpad_mask(canvas_mask, (tile_height, tile_width))
        confidence = None
        if result.boxes is not None and len(result.boxes):
            confidence = float(result.boxes.conf.max().item())
        return combined, confidence

    @staticmethod
    def _seg_exg(tile_rgb: np.ndarray) -> tuple[np.ndarray, Optional[float]]:
        """基于 EXG 的无权重降级路径。"""
        exg = compute_exg_index(tile_rgb)
        threshold = float(np.mean(exg) + 0.85 * np.std(exg))
        return (exg > threshold).astype(np.uint8), None

    @staticmethod
    def _to_uint8(tile: np.ndarray) -> np.ndarray:
        """用数据类型的稳定范围转换为 8 位图，避免按窗口最大值漂移。"""
        if tile.dtype == np.uint8:
            return tile
        if np.issubdtype(tile.dtype, np.integer):
            maximum = max(np.iinfo(tile.dtype).max, 1)
            return np.clip(tile.astype(np.float32) * (255.0 / maximum), 0, 255).astype(np.uint8)
        finite_max = float(np.nanmax(tile)) if tile.size else 0.0
        scaled = tile * 255.0 if finite_max <= 1.0 else tile
        return np.nan_to_num(np.clip(scaled, 0, 255), nan=0).astype(np.uint8)

    @staticmethod
    def _mask_profile(meta) -> dict:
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
            "blockxsize": BLOCK,
            "blockysize": BLOCK,
            "compress": "DEFLATE",
            "BIGTIFF": "IF_SAFER",
        }

    def _close_by_block(self, source_path: Path, output_path: Path, meta) -> Path:
        """带 halo 的分块闭运算，避免整图掩膜进入内存。"""
        halo = KERNEL - 1
        structure = np.ones((KERNEL, KERNEL), dtype=bool)
        with (
            rasterio.open(source_path) as source,
            rasterio.open(output_path, "w", **self._mask_profile(meta)) as target,
        ):
            for _, core_window in source.block_windows(1):
                x1 = max(0, int(core_window.col_off) - halo)
                y1 = max(0, int(core_window.row_off) - halo)
                x2 = min(meta.width, int(core_window.col_off + core_window.width) + halo)
                y2 = min(meta.height, int(core_window.row_off + core_window.height) + halo)
                expanded = Window(x1, y1, x2 - x1, y2 - y1)
                closed = binary_closing(
                    source.read(1, window=expanded).astype(bool), structure=structure
                ).astype(np.uint8)
                row_offset = int(core_window.row_off) - y1
                col_offset = int(core_window.col_off) - x1
                core = closed[
                    row_offset : row_offset + int(core_window.height),
                    col_offset : col_offset + int(core_window.width),
                ]
                target.write(core, 1, window=core_window)
        return output_path

    @staticmethod
    def _polygonal(geometry):
        """把 make_valid 的非面几何安全收敛为 Polygon / MultiPolygon。"""
        if geometry.is_empty:
            return None
        if isinstance(geometry, (Polygon, MultiPolygon)):
            return geometry
        polygons = [
            part for part in getattr(geometry, "geoms", ()) if isinstance(part, (Polygon, MultiPolygon))
        ]
        if not polygons:
            return None
        flattened = [
            poly for part in polygons for poly in (part.geoms if isinstance(part, MultiPolygon) else [part])
        ]
        return MultiPolygon(flattened)

    @staticmethod
    def _tile_box(window: tuple[int, int, int, int], transform) -> Polygon:
        x1, y1, x2, y2 = window
        return Polygon(
            [transform * (x1, y1), transform * (x2, y1), transform * (x2, y2), transform * (x1, y2)]
        )

    @staticmethod
    def _conf_tree(confs: Sequence[TileConf]):
        if not confs:
            return None, []
        return STRtree([item.geometry for item in confs]), list(confs)

    @staticmethod
    def _conf_at(geometry, tree, confs: Sequence[TileConf]) -> Optional[float]:
        if tree is None:
            return None
        indexes = tree.query(geometry, predicate="intersects")
        values = [
            confs[int(index)].confidence
            for index in indexes
            if confs[int(index)].geometry.intersects(geometry)
        ]
        return max(values) if values else None

    @staticmethod
    def _bits_to_text(bitset: int) -> str:
        return ",".join(str(index + 1) for index in range(MAX_TILE_LEVELS) if bitset & (1 << index))

    def _fill_levels(self, patches: Sequence[InvasionPatch], provenance_path: Path) -> None:
        """单次扫描来源层级位图，为每个最终面回填真实覆盖过的层级。

        代价与影像面积成正比，而不是与「面数 x 影像块数」成正比：逐块遍历
        provenance，只对本块相交的候选面做几何栅格化，100000×100000 级影像
        也不会为单个大斑块一次性读取整图。
        """
        if not patches:
            return
        geometries = [patch.polygon_geo for patch in patches]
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
            patch.properties["src_lvls"] = self._bits_to_text(bitset)

    def _polygonize(
        self,
        mask_path: Path,
        meta,
        *,
        source_levels: Optional[str] = None,
        confs: Sequence[TileConf] = (),
    ) -> List[InvasionPatch]:
        """以 GDAL 流式扫描临时掩膜，避免 materialize 整幅 mask。"""
        conf_tree_idx, conf_items = self._conf_tree(confs)
        patches: list[InvasionPatch] = []
        engine = "YOLO-Seg" if self._model is not None else "EXG-Baseline"
        with rasterio.open(mask_path) as source:
            for geom_dict, value in shapes(
                rasterio.band(source, 1), mask=rasterio.band(source, 1), transform=source.transform
            ):
                if value != 1:
                    continue
                raw_geometry = shape(geom_dict)
                if not raw_geometry.is_valid:
                    raw_geometry = make_valid(raw_geometry)
                raw_geometry = self._polygonal(raw_geometry)
                if raw_geometry is None:
                    continue
                area_m2, perimeter_m, shape_index = calculate_polygon_metrics(
                    raw_geometry,
                    meta.crs,
                    area_crs=self.area_crs,
                )
                if area_m2 < self.min_patch_area_m2:
                    continue

                confidence = self._conf_at(raw_geometry, conf_tree_idx, conf_items)
                patches.append(
                    InvasionPatch(
                        patch_id=f"SP_{len(patches) + 1:04d}",
                        species="互花米草 (Spartina alterniflora)",
                        confidence=round(confidence or 0.0, 4),
                        area_m2=round(area_m2, 2),
                        area_hm2=round(area_m2 / 10000.0, 4),
                        perimeter_m=round(perimeter_m, 2),
                        polygon_geo=raw_geometry,
                        properties={
                            "shape_idx": round(shape_index, 3),
                            "engine": engine,
                            "src_lvls": source_levels or "",
                            "conf_mode": "tile_max" if self._model is not None else "baseline",
                        },
                    )
                )
        return patches

    def _union_levels(
        self,
        level_masks: Iterable[tuple[Level, Path]],
        final_mask_path: Path,
        provenance_path: Path,
        meta,
    ) -> None:
        """像素并集最终掩膜，并以位图记录每个像素来自哪些层级。"""
        with (
            rasterio.open(final_mask_path, "w+", **self._mask_profile(meta)) as final_mask,
            rasterio.open(provenance_path, "w+", **self._mask_profile(meta)) as provenance,
        ):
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
        export_format: str = "shp",
        aoi: Optional[str | Path] = None,
        exclude_mask: Optional[str | Path] = None,
        valid_mask: Optional[str | Path] = None,
        reporter: Optional[Reporter] = None,
    ) -> List[InvasionPatch]:
        """执行一次多层级分割任务，返回最终融合后的斑块。"""
        rep = ensure_reporter(reporter)
        rep.stage("读取影像与规划切片")
        image = Path(image_path)
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        meta = read_raster_metadata(image)
        with rasterio.open(image) as source:
            requested_extent = resolve_analysis_extent(
                bounds=source.bounds,
                crs=meta.crs,
                aoi=aoi,
                exclude_mask=exclude_mask,
                valid_mask=valid_mask,
            )
        footprint = raster_data_footprint(image, target_crs=meta.crs)
        analysis_extent = polygonal(requested_extent.intersection(footprint))
        if analysis_extent is None:
            raise ValueError("AOI 与影像有效观测区没有交集")
        extent_path = save_analysis_extent(analysis_extent, meta.crs, output / "analysis_extent.geojson")
        valid_area_hm2 = compute_valid_area_hm2(
            image,
            requested_extent,
            meta.crs,
            area_crs=self.area_crs,
        )
        levels, skipped_levels = self.plan_levels(meta.width, meta.height)
        levels = [
            Level(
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
            raise RuntimeError("分析范围内没有可执行的推理层级")

        log.info(
            "开始互花米草多层级解译: 输入='{}' 尺寸={}x{} GSD={:.3f}m "
            "覆盖面积={:.2f}hm² 层级={} 模型输入={}px",
            image.name,
            meta.width,
            meta.height,
            meta.gsd_x_m,
            meta.coverage_area_hm2,
            [(level.index, level.tile_size, len(level.windows)) for level in levels],
            self.model_input_size,
        )
        if skipped_levels:
            log.info("跳过等效层级: {}", skipped_levels)

        level_vector_paths: dict[int, str] = {}
        level_masks: list[tuple[Level, Path]] = []
        tile_confs: list[TileConf] = []
        crs_wkt = meta.crs.to_wkt() if meta.crs else None
        timings: dict[str, float] = {}
        t_task = time.perf_counter()

        with tempfile.TemporaryDirectory(prefix=f".{image.stem}_mhi_mask_", dir=output) as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            with rasterio.open(image) as source:
                bands_count = min(3, source.count)
                read_indexes = list(range(1, bands_count + 1))
                for level in levels:
                    t_level = time.perf_counter()
                    raw_mask_path = temp_dir / f"level_{level.index}_raw.tif"
                    confs: list[TileConf] = []
                    total_windows = len(level.windows)
                    progress_step = max(1, total_windows // 10)
                    rep.stage(
                        f"米草分割 · 层级 {level.index}/{len(levels)}（{level.tile_size}px 窗口）",
                        total=total_windows,
                    )
                    with rasterio.open(raw_mask_path, "w+", **self._mask_profile(meta)) as level_mask:
                        for done, (x1, y1, x2, y2) in enumerate(level.windows, start=1):
                            window = Window(x1, y1, x2 - x1, y2 - y1)
                            tile = source.read(read_indexes, window=window)
                            if bands_count < 3:
                                tile = np.repeat(tile[:1], 3, axis=0)
                            tile_rgb = self._to_uint8(np.transpose(tile[:3], (1, 2, 0)))
                            if self._model is not None:
                                tile_mask, confidence = self._seg_yolo(
                                    cv2.cvtColor(tile_rgb, cv2.COLOR_RGB2BGR)
                                )
                            else:
                                tile_mask, confidence = self._seg_exg(tile_rgb)
                            rep.advance(done, total_windows)
                            if done % progress_step == 0 or done == total_windows:
                                log.info(
                                    "层级 {} 进度: {}/{} 窗口, 已用 {:.1f}s",
                                    level.index,
                                    done,
                                    total_windows,
                                    time.perf_counter() - t_level,
                                )
                            if not np.any(tile_mask):
                                continue
                            existing = level_mask.read(1, window=window)
                            np.maximum(existing, tile_mask, out=existing)
                            level_mask.write(existing, 1, window=window)
                            if confidence is not None:
                                confs.append(
                                    TileConf(
                                        geometry=self._tile_box((x1, y1, x2, y2), meta.transform),
                                        confidence=confidence,
                                    )
                                )
                    timings[f"level_{level.index}_inference"] = time.perf_counter() - t_level

                    rep.stage(f"层级 {level.index}/{len(levels)} · 形态学修复与矢量化")
                    t_morph = time.perf_counter()
                    processed_mask_path = raw_mask_path
                    if self.enable_morphology:
                        processed_mask_path = self._close_by_block(
                            raw_mask_path, temp_dir / f"level_{level.index}_closed.tif", meta
                        )
                    timings[f"level_{level.index}_morphology"] = time.perf_counter() - t_morph

                    t_vector = time.perf_counter()
                    level_masks.append((level, processed_mask_path))
                    tile_confs.extend(confs)
                    level_patches = self._polygonize(
                        processed_mask_path, meta, source_levels=str(level.index), confs=confs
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
                        output / f"{image.stem}_spartina_level_{level.index}",
                        crs_wkt=crs_wkt,
                        export_format=export_format,
                    )
                    level_vector_paths[level.index] = str(saved_level_path)
                    timings[f"level_{level.index}_vectorize_export"] = time.perf_counter() - t_vector
                    log.info(
                        "层级 {} 完成: context={}px 窗口={} 输出斑块={} "
                        "耗时: 推理={:.1f}s 形态学={:.1f}s 矢量化导出={:.1f}s",
                        level.index,
                        level.tile_size,
                        len(level.windows),
                        len(level_patches),
                        timings[f"level_{level.index}_inference"],
                        timings[f"level_{level.index}_morphology"],
                        timings[f"level_{level.index}_vectorize_export"],
                    )

            rep.stage("合并层级与最终矢量化")
            final_mask_path = temp_dir / "final_mask.tif"
            provenance_path = temp_dir / "final_provenance.tif"
            t_merge = time.perf_counter()
            self._union_levels(level_masks, final_mask_path, provenance_path, meta)
            timings["merge_masks"] = time.perf_counter() - t_merge

            t_final = time.perf_counter()
            final_patches = self._polygonize(final_mask_path, meta, confs=tile_confs)
            final_patches = clip_invasion_patches(
                final_patches,
                analysis_extent,
                meta.crs,
                min_area_m2=self.min_patch_area_m2,
                area_crs=self.area_crs,
            )
            timings["final_vectorize"] = time.perf_counter() - t_final

            t_levels = time.perf_counter()
            self._fill_levels(final_patches, provenance_path)
            timings["final_source_levels"] = time.perf_counter() - t_levels

            rep.stage("导出米草成果")
            t_export = time.perf_counter()
            saved_final_path = export_invasion_patches(
                final_patches,
                output / f"{image.stem}_spartina",
                crs_wkt=crs_wkt,
                export_format=export_format,
            )
            timings["final_export"] = time.perf_counter() - t_export
        timings["total"] = time.perf_counter() - t_task

        total_area_hm2 = sum(item.area_hm2 for item in final_patches)
        ratio = total_area_hm2 / max(valid_area_hm2, 1e-9) * 100.0
        manifest_path = output / f"{image.stem}_spartina_manifest.json"
        manifest = {
            "image": str(image),
            "image_size_px": [meta.width, meta.height],
            "analysis_extent": str(extent_path),
            "coverage_area_hm2": round(meta.coverage_area_hm2, 6),
            "valid_area_hm2": round(valid_area_hm2, 6),
            "area_crs": self.area_crs,
            "model_input_size": self.model_input_size,
            "overlap_rate": self.overlap_rate,
            "configured_tile_sizes": list(self.tile_sizes),
            "planned_levels": [
                {"index": level.index, "tile_size": level.tile_size, "window_count": len(level.windows)}
                for level in levels
            ],
            "skipped_levels": skipped_levels,
            "level_vector_paths": level_vector_paths,
            "final_vector_path": str(saved_final_path),
            "final_patch_count": len(final_patches),
            "final_area_hm2": round(total_area_hm2, 4),
            "timings_seconds": {name: round(value, 2) for name, value in timings.items()},
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        self.last_output = SegOutput(
            planned_levels=manifest["planned_levels"],
            skipped_levels=skipped_levels,
            level_vector_paths=level_vector_paths,
            final_vector_path=str(saved_final_path),
            manifest_path=str(manifest_path),
        )
        log.info(
            "互花米草多层级解译完成: 有效斑块={} 累计面积={:.4f}hm² 样区受害率={:.2f}% 总耗时={:.1f}s",
            len(final_patches),
            total_area_hm2,
            ratio,
            timings["total"],
        )
        return final_patches
