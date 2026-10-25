"""测试共用的合成影像与请求工厂（不依赖任何真实数据或模型权重）。"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.windows import Window

from mds_height_invasion.service import InvasionRequest

UTM = "EPSG:32649"
NO_MODEL = "/nonexistent/no-model.pt"  # 强制 EXG 基线：既确定性，又避免加载真实模型


def invasion_request(**fields) -> InvasionRequest:
    return InvasionRequest(weights=NO_MODEL, **fields)


def write_vegetation_raster(path: Path, size: int = 200) -> Path:
    """暗色背景 + 一块高绿植被：EXG 基线即可分割出米草斑块。"""
    data = np.zeros((3, size, size), dtype=np.uint8)
    data[0], data[1], data[2] = 30, 40, 30
    data[0, 50:110, 50:110] = 40
    data[1, 50:110, 50:110] = 220
    data[2, 50:110, 50:110] = 40
    with rasterio.open(
        path, "w", driver="GTiff", height=size, width=size, count=3, dtype="uint8",
        crs=UTM, transform=from_origin(110.0, 20.0, 0.1, 0.1),
    ) as target:
        target.write(data)
    return path


def write_large_raster(path: Path, size: int = 6000) -> Path:
    """大而廉价（压缩后极小）的栅格，用来让任务运行足够久以便测试取消。"""
    with rasterio.open(
        path, "w", driver="GTiff", height=size, width=size, count=3, dtype="uint8", crs=UTM,
        transform=from_origin(500000, 2500000, 0.1, 0.1), tiled=True, blockxsize=512, blockysize=512,
        compress="deflate",
    ) as target:
        strip = np.zeros((3, 512, size), dtype=np.uint8)
        strip[0], strip[1], strip[2] = 30, 40, 30
        for row in range(0, size, 512):
            height = min(512, size - row)
            target.write(strip[:, :height, :], window=Window(0, row, size, height))
    return path
