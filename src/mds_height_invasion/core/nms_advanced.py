from __future__ import annotations

import math
from typing import List, Tuple
import numpy as np

from ..contracts import DetectionBox


def compute_pairwise_iou_matrix(boxes: List[DetectionBox]) -> np.ndarray:
    n = len(boxes)
    if n == 0:
        return np.zeros((0, 0), dtype=np.float32)

    coords = np.array([[b.xmin, b.ymin, b.xmax, b.ymax] for b in boxes], dtype=np.float32)
    x1 = coords[:, 0]
    y1 = coords[:, 1]
    x2 = coords[:, 2]
    y2 = coords[:, 3]

    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)

    xx1 = np.maximum(x1[:, None], x1[None, :])
    yy1 = np.maximum(y1[:, None], y1[None, :])
    xx2 = np.minimum(x2[:, None], x2[None, :])
    yy2 = np.minimum(y2[:, None], y2[None, :])

    w = np.maximum(0.0, xx2 - xx1)
    h = np.maximum(0.0, yy2 - yy1)
    intersection = w * h

    union = areas[:, None] + areas[None, :] - intersection
    iou_matrix = np.divide(intersection, np.maximum(union, 1e-6))
    np.fill_diagonal(iou_matrix, 1.0)

    return iou_matrix


def apply_soft_nms(
    boxes: List[DetectionBox],
    sigma: float = 0.5,
    score_threshold: float = 0.15,
    method: str = "gaussian",
) -> List[DetectionBox]:
    if not boxes:
        return []

    boxes_work = [
        [b.xmin, b.ymin, b.xmax, b.ymax, b.confidence, b.class_id, b.class_name]
        for b in boxes
    ]
    boxes_arr = np.array([b[:5] for b in boxes_work], dtype=np.float32)

    n = len(boxes_work)
    indices = np.arange(n)

    kept_boxes: List[DetectionBox] = []

    while len(indices) > 0:
        max_idx = int(np.argmax(boxes_arr[indices, 4]))
        best_i = indices[max_idx]

        b_best = boxes_work[best_i]
        kept_boxes.append(
            DetectionBox(
                xmin=float(b_best[0]),
                ymin=float(b_best[1]),
                xmax=float(b_best[2]),
                ymax=float(b_best[3]),
                confidence=float(b_best[4]),
                class_id=int(b_best[5]),
                class_name=str(b_best[6]),
            )
        )

        indices = np.delete(indices, max_idx)
        if len(indices) == 0:
            break

        cur_box = boxes_arr[best_i]
        rem_boxes = boxes_arr[indices]

        xx1 = np.maximum(cur_box[0], rem_boxes[:, 0])
        yy1 = np.maximum(cur_box[1], rem_boxes[:, 1])
        xx2 = np.minimum(cur_box[2], rem_boxes[:, 2])
        yy2 = np.minimum(cur_box[3], rem_boxes[:, 3])

        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h

        area_cur = (cur_box[2] - cur_box[0]) * (cur_box[3] - cur_box[1])
        area_rem = (rem_boxes[:, 2] - rem_boxes[:, 0]) * (rem_boxes[:, 3] - rem_boxes[:, 1])
        union = area_cur + area_rem - inter
        ious = inter / np.maximum(union, 1e-6)

        if method == "gaussian":
            decay = np.exp(-(ious * ious) / sigma)
            boxes_arr[indices, 4] *= decay
        else:
            overlap_mask = ious > sigma
            boxes_arr[indices[overlap_mask], 4] *= (1.0 - ious[overlap_mask])

        surviving = boxes_arr[indices, 4] >= score_threshold
        indices = indices[surviving]

    return kept_boxes
