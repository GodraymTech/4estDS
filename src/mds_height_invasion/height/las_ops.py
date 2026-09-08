"""激光雷达点云 (LiDAR LAS/LAZ) 归一化与 CHM 栅格化算子.

支持三维点云地面滤波分类、局部反距离加权插值与高精度像元网格化.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Optional, Tuple
import numpy as np
import rasterio
from rasterio.transform import from_origin
from scipy.spatial import cKDTree

from ..log import get_logger

log = get_logger("las_ops")


def rasterize_las_to_chm(
    las_path: str | Path,
    grid_size: float = 0.05,
    max_valid_height: float = 15.0,
) -> Tuple[np.ndarray, rasterio.Affine, int]:
    """读取 LAS/LAZ 点云，高度归一化并格网化，生成高精度 CHM 阵列与地理变换.

    Args:
        las_path: 点云文件路径 (.las / .laz)
        grid_size: 格网化物理边长分辨率 (米，默认 0.05m = 5cm)
        max_valid_height: 物理高度截断阈值 (米)

    Returns:
        Tuple[np.ndarray, rasterio.Affine, int]: (CHM 矩阵, 仿射变换, EPSG 投影代号)
    """
    try:
        import laspy
    except ImportError as e:
        log.error("缺少点云解析库 laspy，请安装: pip install 'laspy[lazrs]'")
        raise e

    las_file = Path(las_path)
    if not las_file.exists():
        raise FileNotFoundError(f"找不到点云文件: {las_path}")

    log.info("开始解析激光点云: '{}' (目标栅格像元={:.3f}m)...", las_file.name, grid_size)
    with laspy.open(str(las_file)) as fh:
        las = fh.read()

    x = np.asarray(las.x, dtype="float64")
    y = np.asarray(las.y, dtype="float64")
    z = np.asarray(las.z, dtype="float32")

    # 提取点云分类 (ASPRS 标准: 2=Ground 地面点)
    try:
        classification = np.asarray(las.classification, dtype="uint8")
    except Exception:
        classification = np.ones(len(z), dtype="uint8")

    ground_mask = (classification == 2)
    n_ground = int(np.sum(ground_mask))
    n_total = len(z)

    # 若预设地面点缺失，则采用粗网格 (5m) 局部最小值拟合虚拟地面
    if n_ground < n_total * 0.05 or n_ground < 50:
        log.warning("未检测到有效地面分类点，启动粗网格(5m)形态学地面拟合算法...")
        coarse_sz = 5.0
        x_min, x_max = float(np.min(x)), float(np.max(x))
        y_min, y_max = float(np.min(y)), float(np.max(y))
        c_cols = max(1, int(np.ceil((x_max - x_min) / coarse_sz)))
        c_rows = max(1, int(np.ceil((y_max - y_min) / coarse_sz)))

        c_col_idx = np.clip(((x - x_min) / coarse_sz).astype(np.int32), 0, c_cols - 1)
        c_row_idx = np.clip(((y_max - y) / coarse_sz).astype(np.int32), 0, c_rows - 1)
        c_flat = c_row_idx * c_cols + c_col_idx

        min_z_grid = np.full(c_rows * c_cols, np.inf, dtype=np.float32)
        np.minimum.at(min_z_grid, c_flat, z)

        valid_idx = np.where(min_z_grid != np.inf)[0]
        v_rows = valid_idx // c_cols
        v_cols = valid_idx % c_cols

        v_x = x_min + (v_cols + 0.5) * coarse_sz
        v_y = y_max - (v_rows + 0.5) * coarse_sz
        ground_coords = np.column_stack((v_x, v_y))
        ground_z = min_z_grid[valid_idx]
    else:
        ground_coords = np.column_stack((x[ground_mask], y[ground_mask]))
        ground_z = z[ground_mask]

    # 构建 KD-Tree 插值基底 DEM
    tree = cKDTree(ground_coords)
    k_neighbors = min(4, len(ground_z))
    dists, indices = tree.query(np.column_stack((x, y)), k=k_neighbors)

    if k_neighbors == 1 or dists.ndim == 1:
        z_base = ground_z[indices]
    else:
        weights = 1.0 / np.maximum(dists, 1e-5)
        w_sum = np.sum(weights, axis=1, keepdims=True)
        z_base = np.sum(ground_z[indices] * (weights / w_sum), axis=1)

    # 归一化冠层高度 (Height Above Ground)
    h_rel = np.maximum(0.0, z - z_base)
    h_rel = np.minimum(h_rel, max_valid_height)

    # 解析坐标系
    epsg = 4326
    try:
        crs_obj = las.header.parse_crs()
        if crs_obj and crs_obj.to_epsg():
            epsg = int(crs_obj.to_epsg())
    except Exception:
        pass

    x_min, x_max = float(np.min(x)), float(np.max(x))
    y_min, y_max = float(np.min(y)), float(np.max(y))

    # 投影坐标 vs 经纬度米制转换
    if epsg == 4326:
        center_lat = (y_min + y_max) / 2.0
        m_per_deg_lat = 111320.0
        m_per_deg_lon = m_per_deg_lat * math.cos(math.radians(center_lat))
        step_x = grid_size / m_per_deg_lon
        step_y = grid_size / m_per_deg_lat
    else:
        step_x = grid_size
        step_y = grid_size

    n_cols = max(1, int(np.ceil((x_max - x_min) / step_x)))
    n_rows = max(1, int(np.ceil((y_max - y_min) / step_y)))

    col_idx = ((x - x_min) / step_x).astype(np.int32)
    row_idx = ((y_max - y) / step_y).astype(np.int32)

    valid_mask = (col_idx >= 0) & (col_idx < n_cols) & (row_idx >= 0) & (row_idx < n_rows)
    col_idx = col_idx[valid_mask]
    row_idx = row_idx[valid_mask]
    h_valid = h_rel[valid_mask]

    # 点云格网最大值合成 CHM
    flat_idx = row_idx * n_cols + col_idx
    chm_flat = np.zeros(n_rows * n_cols, dtype=np.float32)
    np.maximum.at(chm_flat, flat_idx, h_valid)
    chm = chm_flat.reshape((n_rows, n_cols))

    transform = from_origin(x_min, y_max, step_x, step_y)
    log.info("点云 CHM 栅格化完成: 尺寸=({}x{}) 像元={:.3f}m 点总数={}", n_cols, n_rows, grid_size, n_total)
    return chm, transform, epsg
