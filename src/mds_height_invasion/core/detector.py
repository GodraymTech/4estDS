"""红树营造林单木目标检测器 (TreeDetector).

深度封装 Ultralytics 官方 YOLO 前向接口，进行工程级脱敏与规范重塑：
1. 自动选择最佳算力后端 (CUDA / MPS / CPU)；
2. 规整切片批次输入并返回强类型 DetectionBox 列表；
3. 严格显存/内存垃圾回收，避免大批量作业内存膨胀.
"""

from __future__ import annotations

import gc
from pathlib import Path
from typing import List, Optional, Sequence, Union
import numpy as np
import torch
from ultralytics import YOLO

from ..contracts import DetectionBox
from ..log import get_logger

log = get_logger("detector")


class TreeDetector:
    """红树林单木高精度检测引擎."""

    def __init__(
        self,
        weights_path: str | Path,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.60,
        model_input: int = 1024,
        device: Optional[str] = None,
    ):
        self.weights_path = Path(weights_path)
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.model_input = model_input

        if not self.weights_path.exists():
            raise FileNotFoundError(f"找不到指定的模型权重文件: {self.weights_path}")

        # 硬件设备解析
        if device is not None:
            self.device = device
        elif torch.cuda.is_available():
            self.device = "cuda:0"
        else:
            self.device = "cpu"

        log.info(
            "加载检测模型: 路径='{}' 设备='{}' 输入尺寸={} 置信度阈值={:.2f}",
            self.weights_path.name,
            self.device,
            self.model_input,
            self.conf_threshold,
        )
        self._model = YOLO(str(self.weights_path))
        self.class_names = self._model.names

    def predict_patch(
        self,
        patch: np.ndarray,
        offset_x: float = 0.0,
        offset_y: float = 0.0,
    ) -> List[DetectionBox]:
        """对单个图像切片进行推理，并映射回全局像素坐标.

        Args:
            patch: HxWxC 格式的 RGB/BGR 图像矩阵
            offset_x: 切片左上角在全图中的 X 偏移 (像素)
            offset_y: 切片左上角在全图中的 Y 偏移 (像素)

        Returns:
            List[DetectionBox]: 检测到的单木目标列表 (已换算为全图绝对像素坐标)
        """
        results = self._model.predict(
            source=patch,
            imgsz=self.model_input,
            conf=self.conf_threshold,
            iou=self.iou_threshold,
            device=self.device,
            verbose=False,
        )

        detections: List[DetectionBox] = []
        if not results:
            return detections

        r = results[0]
        if r.boxes is None or len(r.boxes) == 0:
            return detections

        xyxy = r.boxes.xyxy.cpu().numpy()
        confs = r.boxes.conf.cpu().numpy()
        classes = r.boxes.cls.cpu().numpy().astype(int)

        for box, conf, cls_id in zip(xyxy, confs, classes):
            cls_name = self.class_names.get(cls_id, str(cls_id))
            detections.append(
                DetectionBox(
                    xmin=float(box[0] + offset_x),
                    ymin=float(box[1] + offset_y),
                    xmax=float(box[2] + offset_x),
                    ymax=float(box[3] + offset_y),
                    confidence=float(conf),
                    class_id=int(cls_id),
                    class_name=cls_name,
                )
            )
        return detections

    def release(self):
        """显式释放模型权重占用的显存/内存."""
        if hasattr(self, "_model"):
            del self._model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        gc.collect()
