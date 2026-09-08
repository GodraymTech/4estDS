"""超大正射遥感影像滑动窗口切片与边界融合引擎 (SlidingWindowTiler).

支持超大 TIF 图像在内存受限场景下的分块推断与无缝边界 NMS 聚合.
"""
from __future__ import annotations

from typing import Generator, List, Tuple
import numpy as np
import rasterio
from rasterio.windows import Window

from ..contracts import DetectionBox
from ..log import get_logger

log = get_logger("tiler")


def compute_iou(box1: DetectionBox, box2: DetectionBox) -> float:
    """计算两个绝对像素框的交并比 (IoU)."""
    xx1 = max(box1.xmin, box2.xmin)
    yy1 = max(box1.ymin, box2.ymin)
    xx2 = min(box1.xmax, box2.xmax)
    yy2 = min(box1.ymax, box2.ymax)

    w = max(0.0, xx2 - xx1)
    h = max(0.0, yy2 - yy1)
    intersection = w * h

    union = box1.area_px + box2.area_px - intersection
    if union <= 0:
        return 0.0
    return intersection / union


def apply_nms(boxes: List[DetectionBox], iou_threshold: float = 0.5) -> List[DetectionBox]:
    """对跨切片收集的所有检测框执行非极大值抑制 (NMS)."""
    if not boxes:
        return []

    # 按置信度降序排序
    sorted_boxes = sorted(boxes, key=lambda b: b.confidence, reverse=True)
    keep: List[DetectionBox] = []

    while sorted_boxes:
        best = sorted_boxes.pop(0)
        keep.append(best)
        sorted_boxes = [
            b for b in sorted_boxes
            if compute_iou(best, b) < iou_threshold
        ]
    return keep


class SlidingWindowTiler:
    """大图切片流式生成与融合器."""

    def __init__(
        self,
        tile_size: int = 1024,
        overlap_rate: float = 0.20,
        max_nodata_ratio: float = 0.85,
    ):
        self.tile_size = tile_size
        self.overlap_rate = overlap_rate
        self.step = int(round(tile_size * (1.0 - overlap_rate)))
        self.max_nodata_ratio = max_nodata_ratio

    def generate_windows(
        self,
        width: int,
        height: int,
    ) -> List[Window]:
        """计算全图覆盖的栅格窗口列表."""
        windows = []
        y = 0
        while y < height:
            h_curr = min(self.tile_size, height - y)
            x = 0
            while x < width:
                w_curr = min(self.tile_size, width - x)
                windows.append(Window(col_off=x, row_off=y, width=w_curr, height=h_curr))
                if x + w_curr >= width:
                    break
                x += self.step
            if y + h_curr >= height:
                break
            y += self.step
        return windows

    def is_tile_valid(
        self,
        patch: np.ndarray,
        nodata_val: float | None = None,
    ) -> bool:
        """快速筛除全黑、全白或大面积 nodata 的无效潮滩/背景子图."""
        if patch.size == 0:
            return False

        # 若提供了 nodata
        if nodata_val is not None:
            if np.isnan(nodata_val):
                invalid_ratio = np.mean(np.isnan(patch))
            else:
                invalid_ratio = np.mean(patch == nodata_val)
            if invalid_ratio > self.max_nodata_ratio:
                return False

        # 若是 4 通道且有 Alpha
        if patch.ndim == 3 and patch.shape[2] == 4:
            alpha = patch[:, :, 3]
            if np.mean(alpha == 0) > self.max_nodata_ratio:
                return False

        # 检查全黑/近全黑背景
        if np.mean(patch == 0) > self.max_nodata_ratio:
            return False

        return True
