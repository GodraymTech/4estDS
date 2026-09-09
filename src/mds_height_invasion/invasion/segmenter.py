"""互花米草大尺度连片斑块分割引擎 (SpartinaSegmenter).

面向沿海潮间带草甸连片蔓延特性，基于小样本微调 YOLO-Seg 深度学习模型，
实现大尺度切片流式前向、全局二值掩膜拼合、形态学连通域重构与 GIS 面状矢量化导出.
在未提供模型权重时支持优雅降级为 EXG 植被指数启发式基线.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import List, Optional, Tuple
import cv2
import numpy as np
import rasterio
from rasterio.features import shapes
from rasterio.windows import Window
from scipy.ndimage import binary_closing
from shapely.geometry import shape, Polygon, MultiPolygon
from shapely.validation import make_valid

from ..contracts import InvasionPatch
from ..export.gis import export_invasion_patches
from ..log import get_logger
from ..utils.geo_calc import calculate_polygon_metrics
from ..utils.raster_io import read_raster_metadata, compute_exg_index

log = get_logger("spartina_seg")


class SpartinaSegmenter:
    """互花米草连片斑块分割与面积量化器."""

    def __init__(
        self,
        weights_path: Optional[str | Path] = None,
        tile_size: int = 2048,
        overlap_rate: float = 0.15,
        min_patch_area_m2: float = 10.0,
        conf_threshold: float = 0.25,
        device: Optional[str] = None,
        enable_morphology: bool = True,
    ):
        """初始化互花米草分割引擎.

        Args:
            weights_path: YOLO-Seg 权重文件路径 (.pt)
            tile_size: 大图切片推理尺寸 (默认 2048)
            overlap_rate: 切片滑动窗口重叠率 (0.0 ~ 0.5)
            min_patch_area_m2: 最小有效斑块面积过滤阈值 (平方米)
            conf_threshold: 深度学习置信度门限
            device: 运算设备 ('cuda', 'cpu' 或 None 自动探测)
            enable_morphology: 是否启用形态学闭运算优化草甸孔洞
        """
        self.weights_path = Path(weights_path) if weights_path else None
        self.tile_size = int(tile_size)
        self.overlap_rate = float(overlap_rate)
        self.min_patch_area_m2 = float(min_patch_area_m2)
        self.conf_threshold = float(conf_threshold)
        self.device = device
        self.enable_morphology = enable_morphology
        self._model = None

        if self.weights_path and self.weights_path.exists():
            log.info("加载 YOLO-Seg 深度学习分割模型: '{}'", self.weights_path)
            try:
                from ultralytics import YOLO
                self._model = YOLO(str(self.weights_path))
                log.info("YOLO-Seg 模型加载成功，模型类别: {}", getattr(self._model, "names", {}))
            except Exception as e:
                log.warning("YOLO 模型加载异常: {}，将降级为光谱指数(EXG)启发式引擎", e)
                self._model = None
        else:
            log.info("未提供有效模型权重，系统采用可见光光谱指数(EXG)启发式分割引擎作为基线")

    def _generate_windows(self, width: int, height: int) -> List[Tuple[int, int, int, int]]:
        """生成大尺度滑动切片窗口列表 [xmin, ymin, xmax, ymax]."""
        # 若影像小于等于切片尺寸，直接单片处理
        if width <= int(self.tile_size * 1.2) and height <= int(self.tile_size * 1.2):
            return [(0, 0, width, height)]

        stride = max(1, int(self.tile_size * (1.0 - self.overlap_rate)))
        windows = []

        y = 0
        while y < height:
            h_len = min(self.tile_size, height - y)
            x = 0
            while x < width:
                w_len = min(self.tile_size, width - x)
                windows.append((x, y, x + w_len, y + h_len))
                if x + w_len >= width:
                    break
                x += stride
            if y + h_len >= height:
                break
            y += stride

        return windows

    def _segment_tile_yolo(self, tile_bgr: np.ndarray) -> np.ndarray:
        """对单个切片执行 YOLO-Seg 推理并返回二值掩膜 (H, W)."""
        th, tw = tile_bgr.shape[:2]
        if th <= 0 or tw <= 0:
            return np.zeros((th, tw), dtype=np.uint8)

        # 快速植被信号探测 (如果全图几乎全黑或纯水无绿色，快速跳过节省计算)
        b = tile_bgr[:, :, 0].astype(np.float32)
        g = tile_bgr[:, :, 1].astype(np.float32)
        r = tile_bgr[:, :, 2].astype(np.float32)
        if np.max(g) < 20 and np.max(r) < 20:
            return np.zeros((th, tw), dtype=np.uint8)

        results = self._model.predict(
            source=tile_bgr,
            conf=self.conf_threshold,
            imgsz=min(self.tile_size, max(th, tw)),
            device=self.device,
            verbose=False,
        )

        if not results or results[0].masks is None or len(results[0].masks) == 0:
            return np.zeros((th, tw), dtype=np.uint8)

        res = results[0]
        # 聚合该切片内所有检测到的互花米草实例掩膜
        masks_tensor = res.masks.data  # shape: (N, mask_h, mask_w)
        combined_mask_t = (masks_tensor > 0.5).any(dim=0).cpu().numpy().astype(np.uint8)

        # 若输出掩膜尺寸与切片不一致，进行双线性/最近邻重采样对齐
        mh, mw = combined_mask_t.shape
        if (mh, mw) != (th, tw):
            combined_mask = cv2.resize(combined_mask_t, (tw, th), interpolation=cv2.INTER_NEAREST)
        else:
            combined_mask = combined_mask_t

        return combined_mask

    def _segment_tile_exg(self, tile_rgb: np.ndarray) -> np.ndarray:
        """基于可见光 EXG 超绿指数与自适应动态阈值的切片分割基线."""
        exg = compute_exg_index(tile_rgb)
        mean_v = float(np.mean(exg))
        std_v = float(np.std(exg))
        thresh = mean_v + 0.85 * std_v
        return (exg > thresh).astype(np.uint8)

    def segment_image(
        self,
        image_path: str | Path,
        output_dir: str | Path,
        export_format: str = "shp",
    ) -> List[InvasionPatch]:
        """对无人机正射遥感影像执行大尺度互花米草斑块解译与空间矢量导出.

        Args:
            image_path: 正射影像文件路径 (.tif)
            output_dir: 结果矢量导出目标目录
            export_format: 导出格式 ('shp' 或 'geojson')

        Returns:
            List[InvasionPatch]: 解译出的互花米草斑块领域契约对象列表
        """
        img_p = Path(image_path)
        out_d = Path(output_dir)
        out_d.mkdir(parents=True, exist_ok=True)

        meta = read_raster_metadata(img_p)
        log.info(
            "开始互花米草遥感斑块解译: 输入='{}' 尺寸={}x{} GSD={:.3f}m 覆盖面积={:.2f}hm² 最小斑块门限={:.1f}m²",
            img_p.name, meta.width, meta.height, meta.gsd_x_m, meta.coverage_area_hm2, self.min_patch_area_m2
        )

        windows = self._generate_windows(meta.width, meta.height)
        log.info("大尺度切片规划完成: 总切片数={} (tile_size={}, overlap={:.1%})",
                 len(windows), self.tile_size, self.overlap_rate)

        # 全局二值累加掩膜 (uint8, 0 或 1)
        global_mask = np.zeros((meta.height, meta.width), dtype=np.uint8)

        with rasterio.open(img_p) as src:
            for idx, (x1, y1, x2, y2) in enumerate(windows, 1):
                w_w = x2 - x1
                w_h = y2 - y1
                win = Window(x1, y1, w_w, w_h)

                # 读取 RGB 3波段数据
                bands_count = min(3, src.count)
                tile_raw = src.read(list(range(1, bands_count + 1)), window=win)

                if bands_count < 3:
                    # 单波段或双波段灰度补充
                    tile_rgb = np.repeat(tile_raw[:1], 3, axis=0)
                else:
                    tile_rgb = tile_raw[:3]

                # 转换为 (H, W, C) uint8
                tile_h_w_c = np.transpose(tile_rgb, (1, 2, 0))
                if tile_h_w_c.dtype != np.uint8:
                    # 归一化为 uint8
                    max_val = np.max(tile_h_w_c)
                    if max_val > 0:
                        tile_h_w_c = np.clip(tile_h_w_c / max_val * 255.0, 0, 255).astype(np.uint8)
                    else:
                        tile_h_w_c = tile_h_w_c.astype(np.uint8)

                # 推理二值掩膜
                if self._model is not None:
                    # YOLO-Seg (输入 BGR)
                    tile_bgr = cv2.cvtColor(tile_h_w_c, cv2.COLOR_RGB2BGR)
                    tile_mask = self._segment_tile_yolo(tile_bgr)
                else:
                    # EXG 启发式基线
                    tile_mask = self._segment_tile_exg(tile_h_w_c)

                # 将局部切片掩膜按位或合入全局全景二值图
                global_mask[y1:y2, x1:x2] |= tile_mask

        # 形态学闭运算填补草甸内部微小空洞，使斑块边界更平滑自然
        if self.enable_morphology and np.any(global_mask):
            struct = np.ones((5, 5), dtype=bool)
            global_mask = binary_closing(global_mask.astype(bool), structure=struct).astype(np.uint8)

        # 基于仿射矩阵进行地理空间多边形矢量化
        patch_records: List[InvasionPatch] = []
        mask_shapes = shapes(global_mask, mask=(global_mask == 1), transform=meta.transform)

        patch_idx = 1
        for geom_dict, val in mask_shapes:
            if val != 1:
                continue

            raw_poly = shape(geom_dict)
            if not raw_poly.is_valid:
                raw_poly = make_valid(raw_poly)

            # 计算多边形精确物理指标
            area_m2, perimeter_m, shape_idx = calculate_polygon_metrics(raw_poly, meta.crs)

            # 过滤小于设定阈值的离散微小噪点斑块
            if area_m2 < self.min_patch_area_m2:
                continue

            area_hm2 = area_m2 / 10000.0
            confidence = 0.92 if self._model is not None else 0.80

            patch_records.append(
                InvasionPatch(
                    patch_id=f"SP_{patch_idx:04d}",
                    species="互花米草 (Spartina alterniflora)",
                    confidence=confidence,
                    area_m2=round(area_m2, 2),
                    area_hm2=round(area_hm2, 4),
                    perimeter_m=round(perimeter_m, 2),
                    polygon_geo=raw_poly,
                    properties={
                        "shape_index": round(shape_idx, 3),
                        "model_engine": "YOLO-Seg" if self._model is not None else "EXG-Baseline",
                    },
                )
            )
            patch_idx += 1

        total_inv_area_hm2 = sum(p.area_hm2 for p in patch_records)
        inv_ratio = (total_inv_area_hm2 / max(1e-5, meta.coverage_area_hm2)) * 100.0

        log.info(
            "互花米草解译完成: 检出有效蔓延大斑块数={} 累计入侵面积={:.4f}hm² 样区受害率={:.2f}%",
            len(patch_records), total_inv_area_hm2, inv_ratio
        )

        # 导出 Shapefile / GeoJSON 矢量图层
        crs_wkt = meta.crs.to_wkt() if meta.crs else None
        target_vec = out_d / f"{img_p.stem}_spartina"
        export_invasion_patches(patch_records, target_vec, crs_wkt=crs_wkt, export_format=export_format)

        return patch_records
