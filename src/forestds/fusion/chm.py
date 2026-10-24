"""CHM 树高与树冠体积提取。

职责：
  - CHM = DSM − DEM（nodata→NaN，负值裁 0）；
  - 支持多渠道源输入（CHM, DSM+DEM, 单独DSM, 点云LAS）；
  - 将检测框映射到 CHM 地理范围包围盒内，计算树高（Max/p95）与树冠体积地学积分。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..geo import Affine, GeoInfo, resolve_geo, _M_PER_DEG_LAT
from loguru import logger as log
from ..logging_setup import log_distribution

# 树高合理上限(m)。
_MAX_PLAUSIBLE_HEIGHT = 50.0
_VALID_STATS = ("p95", "max", "median", "mean")
_VALID_VOLUME_METHODS = ("cbh", "paraboloid", "cone", "ellipsoid", "column")


def tree_height_from_chm(dsm: float, dem: float) -> float:
    """标量树高 = DSM - DEM(负值裁 0)。纯函数,便于单测。"""
    return max(0.0, float(dsm) - float(dem))


def chm_from_dsm_dem(
    dsm,
    dem,
    *,
    dsm_nodata: Optional[float] = None,
    dem_nodata: Optional[float] = None,
    clip_negative: bool = True,
) -> np.ndarray:
    """由 DSM/DEM 阵列算 CHM。nodata→NaN,负值（可选）裁 0,返回 float32。"""
    dsm = np.asarray(dsm, dtype="float32").copy()
    dem = np.asarray(dem, dtype="float32").copy()
    if dsm.shape != dem.shape:
        raise ValueError(f"DSM/DEM 尺寸不一致: {dsm.shape} vs {dem.shape}")
    if dsm_nodata is not None:
        dsm[dsm == np.float32(dsm_nodata)] = np.nan
    if dem_nodata is not None:
        dem[dem == np.float32(dem_nodata)] = np.nan
    chm = dsm - dem
    if clip_negative:
        with np.errstate(invalid="ignore"):
            chm = np.where(np.isnan(chm), np.nan, np.maximum(chm, 0.0))
    return chm.astype("float32")


def estimate_ground_dem_from_dsm(
    dsm: np.ndarray,
    pixel_size_m: float = 0.05,
    filter_radius_m: float = 20.0,
) -> np.ndarray:
    """使用低频金字塔形态学滤波从 DSM 中提取地表背景高程 DEM。

    第一性原理：
    地形起伏是宏观低频信号，林冠是微观高频突起。
    将 DSM 暂时缩放到约 1m~2m 尺度的低频小网格进行高斯平滑与小核最小值滤波，
    然后双线性放大回原尺寸，兼具物理真实性与 <0.1 秒的极速性能。
    内置航测水体/阴影失配“地学深坑”自适应识别与隔离，防止地面塌陷。
    """
    from scipy.ndimage import gaussian_filter, minimum_filter, zoom

    h, w = dsm.shape
    dsm_filled = dsm.copy()
    nan_mask = np.isnan(dsm_filled)
    if np.all(nan_mask):
        return np.zeros_like(dsm, dtype="float32")

    valid_vals = dsm_filled[~nan_mask]
    if valid_vals.size == 0:
        return np.zeros_like(dsm, dtype="float32")

    q10, q25, q50, q75 = np.percentile(valid_vals, [10, 25, 50, 75])
    iqr = max(float(q75 - q25), 1.0)
    valid_median = float(q50)

    # 地学深坑与水体摄影测量失配自适应识别与隔离：
    # 航测摄影测量在水面、反光潮沟或无纹理边缘经常出现 -30m ~ -130m 的深渊负异常。
    # 若不隔离，小核最小值滤波会把水面深坑当成林下 DEM，导致 CHM 异常飙升数十米。
    pos_mask = valid_vals > 0.0
    pos_ratio = float(np.mean(pos_mask))

    if pos_ratio >= 0.05:
        # 正高程测区（绝大多数常规陆地与滨海湿地）
        land_vals = valid_vals[pos_mask]
        land_q05 = float(np.percentile(land_vals, 5))
        pit_cutoff_stat = min(0.0, land_q05 - 5.0)
        is_pit = (~nan_mask) & ((dsm_filled < 0.0) | (dsm_filled < pit_cutoff_stat))
        ground_fill_val = land_q05
        valid_median = float(np.median(land_vals))
    else:
        # 全负海拔特殊地貌：使用稳健 IQR 剔除极端下界
        q10, q25, q50, q75 = np.percentile(valid_vals, [10, 25, 50, 75])
        iqr = max(float(q75 - q25), 1.0)
        pit_cutoff_stat = float(q25 - max(20.0, 3.0 * iqr))
        is_pit = (~nan_mask) & (dsm_filled < pit_cutoff_stat)
        ground_fill_val = float(q10)
        valid_median = float(q50)

    n_pits = int(np.sum(is_pit))
    if n_pits > 0:
        log.info(
            "地学深坑自适应剔除: 检测并隔离摄影测量水体深坑像元 {} 个 (判定阈值 < {:.2f}m, 填补基准={:.2f}m), 避免地面塌陷",
            n_pits, pit_cutoff_stat, ground_fill_val,
        )
        dsm_filled[is_pit] = ground_fill_val

    dsm_filled[nan_mask] = valid_median

    target_dim = 600
    max_dim = max(h, w)
    if max_dim > target_dim:
        scale = target_dim / max_dim
        low_h = max(10, int(round(h * scale)))
        low_w = max(10, int(round(w * scale)))
        low_pixel_size = pixel_size_m / scale
        low_dsm = zoom(dsm_filled, (low_h / h, low_w / w), order=1)
    else:
        low_h, low_w = h, w
        low_pixel_size = pixel_size_m
        low_dsm = dsm_filled

    sigma = max(1.0, 0.5 / low_pixel_size)
    low_smoothed = gaussian_filter(low_dsm, sigma=sigma)

    win_size = int(round(filter_radius_m / low_pixel_size))
    if win_size % 2 == 0:
        win_size += 1
    win_size = max(3, win_size)

    low_dem = minimum_filter(low_smoothed, size=win_size)
    low_dem = gaussian_filter(low_dem, sigma=max(1.0, 1.0 / low_pixel_size))

    if (low_h, low_w) != (h, w):
        dem_est = zoom(low_dem, (h / low_h, w / low_w), order=1)
        if dem_est.shape != (h, w):
            tmp = np.full((h, w), valid_median, dtype="float32")
            min_r = min(h, dem_est.shape[0])
            min_c = min(w, dem_est.shape[1])
            tmp[:min_r, :min_c] = dem_est[:min_r, :min_c]
            dem_est = tmp
    else:
        dem_est = low_dem

    dem_est[nan_mask] = np.nan
    return dem_est.astype("float32")


def load_single_band(path: str, max_pixels: int = 25_000_000):
    """载入单波段栅格为 float32 阵列 + GeoInfo|None。若像元超出限制，进行自适应平滑降采样防止 OOM。"""
    try:
        import rasterio  # type: ignore
        from rasterio.transform import Affine

        with rasterio.open(path) as ds:
            total_pixels = ds.width * ds.height
            nod = ds.nodata
            crs = ds.crs
            transform = ds.transform

            if total_pixels > max_pixels:
                step = int(np.ceil(np.sqrt(total_pixels / max_pixels)))
                log.info(
                    "单波段影像 {} 像元数 {} 超出限额 {}，执行自适应步进抽样 (step={}) 载入以节约内存...",
                    path, total_pixels, max_pixels, step,
                )
                ovrs = ds.overviews(1)
                best_ovr = None
                for ovr in sorted(ovrs):
                    if ovr <= step:
                        best_ovr = ovr

                if best_ovr:
                    log.info("利用 TIFF 内置金字塔 (overview={}) 极速加载...", best_ovr)
                    arr = ds.read(1, out_shape=(ds.height // best_ovr, ds.width // best_ovr)).astype("float32")
                    transform = ds.transform * Affine.scale(ds.width / arr.shape[1], ds.height / arr.shape[0])
                else:
                    target_w = ds.width // step
                    target_h = ds.height // step
                    arr = ds.read(1, out_shape=(target_h, target_w)).astype("float32")
                    transform = ds.transform * Affine.scale(ds.width / target_w, ds.height / target_h)
            else:
                arr = ds.read(1).astype("float32")

            if nod is not None:
                arr = np.where(arr == np.float32(nod), np.nan, arr).astype("float32")
            geo = resolve_geo(path, transform=transform, crs=crs)
        log.info("rasterio 载入单波段完成: {} 实际尺寸={}", path, (arr.shape[1], arr.shape[0]))
        return arr, geo
    except ImportError:
        pass
    except Exception as e:  # 损坏/不支持 -> 回退 Pillow
        log.warning("rasterio 读取失败,回退 Pillow: {} ({})", path, e)
    from PIL import Image

    with Image.open(path) as im:
        arr = np.asarray(im.convert("F"), dtype="float32")
    log.warning(
        "未装 rasterio,Pillow 整图载入单波段: {} 尺寸={}",
        path, (arr.shape[1], arr.shape[0]),
    )
    geo = resolve_geo(path)
    return arr, geo


def filter_macro_ground_points(
    gx: np.ndarray,
    gy: np.ndarray,
    gz: np.ndarray,
    macro_sz: float = 10.0,
    p_low: float = 10.0,
    p_high: float = 90.0,
    min_spread: float = 0.15,
    max_diff: float = 0.12,
    min_points_ratio: float = 0.3,
) -> tuple[np.ndarray, np.ndarray]:
    """宏观网格分位数滤波，剔除被草丛/低矮植被误分类为 Class 2 的假地面点。

    原理：
      在自然湿地、滩涂或林下草地，激光雷达常被密草表面反射并被误划分为地面点（高出真泥面 20~40cm）。
      以宏观尺度（如 10m）对区域格网化，统计局部地面点高程的低位分位数（P10）作为泥滩骨架基准；
      若格网内高程起伏明显（P90 - P10 > min_spread），剔除高于 P10 + max_diff 的草尖假地面点，
      保证后续 KD-Tree 插值出的 DEM 基准紧贴真实平整泥面。
    """
    if len(gz) < 100:
        return np.column_stack((gx, gy)), gz

    gx_min, gx_max = float(np.min(gx)), float(np.max(gx))
    gy_min, gy_max = float(np.min(gy)), float(np.max(gy))
    g_cols = max(1, int(np.ceil((gx_max - gx_min) / macro_sz)))
    g_rows = max(1, int(np.ceil((gy_max - gy_min) / macro_sz)))

    col_idx = np.clip(((gx - gx_min) / macro_sz).astype(np.int32), 0, g_cols - 1)
    row_idx = np.clip(((gy_max - gy) / macro_sz).astype(np.int32), 0, g_rows - 1)
    cell_ids = row_idx * g_cols + col_idx

    sort_order = np.argsort(cell_ids)
    sorted_cells = cell_ids[sort_order]
    sorted_z = gz[sort_order]

    unique_cells, split_indices = np.unique(sorted_cells, return_index=True)
    z_groups = np.split(sorted_z, split_indices[1:])

    keep_mask_sorted = np.ones(len(sorted_z), dtype=bool)
    offset = 0
    for grp in z_groups:
        n_pts = len(grp)
        if n_pts >= 5:
            p10 = float(np.percentile(grp, p_low))
            p90 = float(np.percentile(grp, p_high))
            if (p90 - p10) > min_spread:
                keep_mask_sorted[offset : offset + n_pts] = (grp <= (p10 + max_diff))
        offset += n_pts

    keep_mask = np.empty_like(keep_mask_sorted)
    keep_mask[sort_order] = keep_mask_sorted

    n_filtered = int(np.sum(keep_mask))
    if n_filtered >= 100 and n_filtered >= len(gz) * min_points_ratio:
        n_removed = len(gz) - n_filtered
        if n_removed > 0:
            log.info(
                "宏观泥面基底滤波: 剔除草丛/低矮植被抬升假地面点 {} 个 ({:.1f}%), 保留真实地面骨架点 {} 个",
                n_removed, 100.0 * n_removed / len(gz), n_filtered
            )
        return np.column_stack((gx[keep_mask], gy[keep_mask])), gz[keep_mask]

    return np.column_stack((gx, gy)), gz


def filter_vertical_outlier_gap(
    heights: np.ndarray,
    gap_threshold: float = 0.35,
    min_base_height: float = 0.25,
    max_upper_ratio: float = 0.20,
) -> np.ndarray:
    """自下而上检测树冠垂直高度连续性，剔除悬空孤立噪点（如竹竿、标杆、浮空点）。

    原理：
      自然单木的生物学冠层在垂直方向具备空间连续性；若冠层主体上方出现空气断层（> gap_threshold），
      且断层上方点数极少（占总有效点数比例 <= max_upper_ratio 或点数 <= 3），
      判定上方属于测量标杆、细竹竿或悬浮多路径噪点，截断剥除断层上方的浮空点群。
    """
    if heights.size <= 3:
        return heights
    sorted_h = np.sort(heights)
    diffs = np.diff(sorted_h)
    gap_indices = np.where(diffs > gap_threshold)[0]
    if gap_indices.size == 0:
        return heights

    for idx in reversed(gap_indices):
        lower_h = sorted_h[idx]
        upper_pts = sorted_h[idx + 1 :]
        upper_ratio = len(upper_pts) / len(sorted_h)
        if lower_h >= min_base_height and (upper_ratio <= max_upper_ratio or len(upper_pts) <= 3):
            return sorted_h[: idx + 1]
    return heights


def impute_canopy_mask(mask: np.ndarray) -> np.ndarray:
    """弥合激光点云欠采样在树冠内部形成的漏孔像元。

    原理：
      航测激光雷达点密度通常在 100~200 点/㎡，以 5cm 网格（需 400 点/㎡）划分时内部天然存在 40%~50% 空隙。
      利用形态学闭孔洞（binary_fill_holes）与 8 邻域支撑插补（8 邻域中 >= 4 个树冠像元），
      填补冠层内部由于光斑间隙遗漏的像元，且严格约束在原冠层内部与边缘，绝不向外裸地扩散。
    """
    from scipy.ndimage import binary_fill_holes, convolve

    filled = binary_fill_holes(mask)
    kernel = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], dtype=np.int32)
    neighbor_count = convolve(filled.astype(np.int32), kernel, mode="constant", cval=0)
    imputed = filled | (neighbor_count >= 4)
    return imputed


def chm_from_las(
    las_path: str,
    grid_size: float = 0.05,
    rgb_geo: Optional[GeoInfo] = None,
    macro_ground_filter: bool = True,
    macro_grid_size: float = 10.0,
) -> tuple[np.ndarray, Optional[GeoInfo], Optional[tuple[np.ndarray, np.ndarray, np.ndarray]]]:
    """读取 LAS 点云，进行高度归一化并格网化，生成 CHM 矩阵与 GeoInfo。

    利用地面点(Class 2)估计背景DEM，并计算非地面点的高度。支持未分类点云自动退级。
    """
    try:
        import laspy
        from scipy.spatial import cKDTree
    except ImportError as e:
        log.error("缺少点云处理依赖库，请安装 (pip install laspy scipy): {}", e)
        raise e

    log.info("开始解析点云: {} 网格大小={:.3f}m", las_path, grid_size)
    with laspy.open(las_path) as fh:
        las = fh.read()
    
    x = np.asarray(las.x, dtype="float64")
    y = np.asarray(las.y, dtype="float64")
    z = np.asarray(las.z, dtype="float32")
    
    # 提取分类，若无则默认全 1 (未分类)
    try:
        classification = np.asarray(las.classification, dtype="uint8")
    except Exception:
        classification = np.ones(len(z), dtype="uint8")

    # 1. 识别地面点与树冠点
    ground_mask = (classification == 2)
    n_ground = int(np.sum(ground_mask))
    n_total = len(z)

    # 自动退级：如果地面点极少(比如未分类或分类缺失)，采用 5m 网格局部最小值估计地面
    if n_ground < n_total * 0.05 or n_ground < 100:
        log.warning("地面点比例低({:.2f}%)或少于100个，启动形态学局部最低点地面拟合", 100.0 * n_ground / max(n_total, 1))
        # 5m 的格网尺寸来划分估算地面
        coarse_sz = 5.0
        x_min, x_max = np.min(x), np.max(x)
        y_min, y_max = np.min(y), np.max(y)
        c_cols = max(1, int(np.ceil((x_max - x_min) / coarse_sz)))
        c_rows = max(1, int(np.ceil((y_max - y_min) / coarse_sz)))
        c_col_idx = np.clip(((x - x_min) / coarse_sz).astype(np.int32), 0, c_cols - 1)
        c_row_idx = np.clip(((y_max - y) / coarse_sz).astype(np.int32), 0, c_rows - 1)
        c_flat = c_row_idx * c_cols + c_col_idx
        
        # 寻找每个粗格网的最低高程值
        min_z_grid = np.full(c_rows * c_cols, np.inf, dtype=np.float32)
        np.minimum.at(min_z_grid, c_flat, z)
        
        # 构建虚拟地面点集合
        valid_indices = np.where(min_z_grid != np.inf)[0]
        v_rows = valid_indices // c_cols
        v_cols = valid_indices % c_cols
        # 每个格网中心地理坐标
        v_x = x_min + (v_cols + 0.5) * coarse_sz
        v_y = y_max - (v_rows + 0.5) * coarse_sz
        v_z = min_z_grid[valid_indices]
        
        ground_coords = np.column_stack((v_x, v_y))
        ground_z = v_z
    else:
        gx = x[ground_mask]
        gy = y[ground_mask]
        gz = z[ground_mask]
        if macro_ground_filter:
            ground_coords, ground_z = filter_macro_ground_points(
                gx, gy, gz, macro_sz=macro_grid_size
            )
        else:
            ground_coords = np.column_stack((gx, gy))
            ground_z = gz

    # 2. 地面高程插值与归一化
    log.info("构建地面点树以计算局部 DEM (地面点数={})", len(ground_z))
    tree = cKDTree(ground_coords)
    # 每个点找最近 of 3 个地面点，以反距离权重插值计算基底高程 (启用全部 CPU 核心并行加速)
    dists, indices = tree.query(np.column_stack((x, y)), k=min(3, len(ground_z)), workers=-1)
    if dists.ndim == 1:  # 只有一个地面点的情况
        z_base = ground_z[indices]
    else:
        weights = 1.0 / np.maximum(dists, 1e-6)
        w_sum = np.sum(weights, axis=1, keepdims=True)
        z_base = np.sum(ground_z[indices] * (weights / w_sum), axis=1)

    # 相对高度
    height_above_ground = z - z_base
    height_above_ground = np.maximum(0.0, height_above_ground)

    # 3. 判定坐标系种类与网格分辨率换算
    epsg = 4326
    try:
        if las.header.parse_crs() is not None:
            epsg_str = las.header.parse_crs().to_epsg()
            if epsg_str:
                epsg = int(epsg_str)
    except Exception:
        pass
    
    x_min, x_max = np.min(x), np.max(x)
    y_min, y_max = np.min(y), np.max(y)
    
    crs_kind = "unknown"
    origin_lat = None
    import math
    if epsg == 4326:
        # 若坐标绝对值超出常规经纬度范围 (x>360 或 y>90)，属于投影坐标系但头文件缺失标准 EPSG
        if abs(x_max) > 360.0 or abs(y_max) > 90.0:
            crs_kind = "projected"
            grid_size_x = grid_size
            grid_size_y = grid_size
        else:
            crs_kind = "geographic"
            origin_lat = float(y_max + y_min) / 2.0
            grid_size_x = grid_size / (_M_PER_DEG_LAT * math.cos(math.radians(origin_lat)))
            grid_size_y = grid_size / _M_PER_DEG_LAT
    else:
        crs_kind = "projected"
        grid_size_x = grid_size
        grid_size_y = grid_size

    cols = max(1, int(np.ceil((x_max - x_min) / grid_size_x)))
    rows = max(1, int(np.ceil((y_max - y_min) / grid_size_y)))
    
    col_idx = ((x - x_min) / grid_size_x).astype(np.int32)
    row_idx = ((y_max - y) / grid_size_y).astype(np.int32)
    
    # 滤除越界点
    valid_mask = (col_idx >= 0) & (col_idx < cols) & (row_idx >= 0) & (row_idx < rows)
    col_idx = col_idx[valid_mask]
    row_idx = row_idx[valid_mask]
    h_vals = height_above_ground[valid_mask]
    
    # 极速向量化 2D 网格求最大值
    chm_flat = np.zeros(rows * cols, dtype=np.float32)
    flat_idx = row_idx * cols + col_idx
    np.maximum.at(chm_flat, flat_idx, h_vals)
    chm = chm_flat.reshape((rows, cols))
    
    # 无点覆盖的区域设为 NaN
    has_points = np.zeros(rows * cols, dtype=bool)
    has_points[flat_idx] = True
    chm[~has_points.reshape((rows, cols))] = np.nan
    
    # 构造仿射地理转换信息
    from ..geo import Affine
    new_transform = Affine(grid_size_x, 0.0, x_min, 0.0, -grid_size_y, y_max)
    
    geo_info = GeoInfo(
        transform=new_transform,
        crs_kind=crs_kind,
        origin_lat=origin_lat,
        source="las_mesh",
    )
    log.info("点云网格化成功: CHM 尺寸={}x{} 范围=[{:.2f}, {:.2f}]m", cols, rows, float(np.nanmin(chm[~np.isnan(chm)])), float(np.nanmax(chm[~np.isnan(chm)])))
    return chm, geo_info, (x, y, height_above_ground)


@dataclass
class CHMSampler:
    """在 RGB 检测框上采样 CHM 树高和树冠体积。支持仿射跨分辨率投影对齐。"""

    chm: np.ndarray
    chm_transform: Optional[Affine] = None
    rgb_transform: Optional[Affine] = None
    chm_geo: Optional[GeoInfo] = None
    rgb_geo: Optional[GeoInfo] = None
    stat: str = "max"
    max_height: float = _MAX_PLAUSIBLE_HEIGHT
    source_name: str = "chm"
    volume_method: str = "cbh"
    cbh_factor: float = 0.3
    voxel_size: float = 0.2
    raw_points: Optional[tuple[np.ndarray, np.ndarray, np.ndarray]] = None
    las_grid_size: float = 0.05
    dsm: Optional[np.ndarray] = None
    dem: Optional[np.ndarray] = None
    dem_geo: Optional[GeoInfo] = None
    chm_threshold: float = 0.1
    find_real_canopy: bool = True
    max_valid_height: float = 8.0
    filter_vertical_gap: bool = True
    vertical_gap_threshold: float = 0.35
    vertical_gap_min_base: float = 0.25
    vertical_gap_max_ratio: float = 0.20
    impute_canopy_holes: bool = True
    
    def __post_init__(self) -> None:
        if self.stat not in _VALID_STATS:
            log.warning("未知统计量 {},回退 max", self.stat)
            self.stat = "max"
        if self.volume_method not in _VALID_VOLUME_METHODS:
            log.warning("未知体积估算方法 {}, 回退 cbh", self.volume_method)
            self.volume_method = "cbh"
            
        if self.chm is not None:
            self.chm = np.minimum(self.chm, self.max_valid_height)
            
        if self.source_name == "dsm_dem" and self.dsm is not None:
            shape_h, shape_w = self.dsm.shape
        else:
            shape_h, shape_w = self.chm.shape
            
        self._stats = {
            "gap_trees": 0,
            "gap_pts": 0,
            "undersample_trees": 0,
            "fallback_cbh": 0,
        }
            
        coreg = self.chm_transform is not None and self.rgb_transform is not None
        mode = "仿射配准" if coreg else "像素对齐"
        log.info(
            "CHMSampler 初始化: CHM 尺寸={}x{} 配准模式={} 统计量={} 体积估算={} (factor={:.2f}) find_real_canopy={} max_valid_height={}m",
            shape_w, shape_h, mode, self.stat, self.volume_method, self.cbh_factor, self.find_real_canopy, self.max_valid_height
        )

    @property
    def coregistered(self) -> bool:
        return self.chm_transform is not None and self.rgb_transform is not None

    def metrics_for_detection(self, det) -> dict:
        """计算检测框对应的树高与树冠体积。

        将检测框在影像中的完整包围盒区域映射到 CHM 网格中，
        并在该包围盒切片内寻找树高估计（默认为 Max）并计算体积地学积分。
        """
        wx_min = wx_max = wy_min = wy_max = 0.0
        
        if self.source_name == "dsm_dem" and (self.chm is None or self.chm.size == 0) and self.dsm is not None and self.dem is not None:
            if not self.coregistered:
                # 像素对齐
                h_h, h_w = self.dsm.shape
                c0 = max(0, int(round(det.x1)))
                c1 = min(h_w, int(round(det.x2)) + 1)
                r0 = max(0, int(round(det.y1)))
                r1 = min(h_h, int(round(det.y2)) + 1)
                
                win_dsm = self.dsm[r0:r1, c0:c1]
                if win_dsm.size == 0:
                    return {"error": "chm_out_of_bounds"}
                win_dem = self.dem[r0:r1, c0:c1]
                if win_dem.shape != win_dsm.shape:
                    win_dem = win_dem[:win_dsm.shape[0], :win_dsm.shape[1]]
            else:
                # 仿射配准对齐
                h_h, h_w = self.dsm.shape
                wx1, wy1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
                wx2, wy2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
                wx_min, wx_max = min(wx1, wx2), max(wx1, wx2)
                wy_min, wy_max = min(wy1, wy2), max(wy1, wy2)
                
                col1, row1 = self.chm_transform.world_to_pixel(wx_min, wy_max)
                col2, row2 = self.chm_transform.world_to_pixel(wx_max, wy_min)
                
                c0 = max(0, int(round(min(col1, col2))))
                c1 = min(h_w, int(round(max(col1, col2))) + 1)
                r0 = max(0, int(round(min(row1, row2))))
                r1 = min(h_h, int(round(max(row1, row2))) + 1)
                
                win_dsm = self.dsm[r0:r1, c0:c1]
                if win_dsm.size == 0:
                    return {"error": "chm_out_of_bounds"}
                
                dem_transform = self.dem_geo.transform if self.dem_geo is not None else self.chm_transform
                dem_h, dem_w = self.dem.shape
                
                d_col1, d_row1 = dem_transform.world_to_pixel(wx_min, wy_max)
                d_col2, d_row2 = dem_transform.world_to_pixel(wx_max, wy_min)
                
                dc0 = max(0, int(round(min(d_col1, d_col2))))
                dc1 = min(dem_w, int(round(max(d_col1, d_col2))) + 1)
                dr0 = max(0, int(round(min(d_row1, d_row2))))
                dr1 = min(dem_h, int(round(max(d_row1, d_row2))) + 1)
                
                win_dem_raw = self.dem[dr0:dr1, dc0:dc1]
                if win_dem_raw.size == 0:
                    return {"error": "chm_nodata"}
                
                # 局部双线性缩放
                try:
                    from scipy.ndimage import zoom
                    zoom_y = win_dsm.shape[0] / win_dem_raw.shape[0]
                    zoom_x = win_dsm.shape[1] / win_dem_raw.shape[1]
                    win_dem = zoom(win_dem_raw, (zoom_y, zoom_x), order=1)
                    if win_dem.shape != win_dsm.shape:
                        win_dem = win_dem[:win_dsm.shape[0], :win_dsm.shape[1]]
                        if win_dem.shape != win_dsm.shape:
                            tmp = np.full_like(win_dsm, np.nan)
                            tmp[:win_dem.shape[0], :win_dem.shape[1]] = win_dem
                            win_dem = tmp
                except Exception:
                    win_dem = np.full_like(win_dsm, np.nanmedian(win_dem_raw))
            
            win = win_dsm - win_dem
            win = np.where(np.isnan(win), np.nan, np.maximum(win, 0.0))
        elif self.source_name == "dsm_only" and self.dsm is not None:
            # 方案 A：单木就地自适应地表基准（Local Adaptive Ground Reference）
            # 彻底杜绝全局形态学滤波因水面失配低值产生的黑洞塌陷，0ms 极速计算
            if not self.coregistered:
                h_h, h_w = self.dsm.shape
                c0 = max(0, int(round(det.x1)))
                c1 = min(h_w, int(round(det.x2)) + 1)
                r0 = max(0, int(round(det.y1)))
                r1 = min(h_h, int(round(det.y2)) + 1)
            else:
                h_h, h_w = self.dsm.shape
                wx1, wy1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
                wx2, wy2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
                wx_min, wx_max = min(wx1, wx2), max(wx1, wx2)
                wy_min, wy_max = min(wy1, wy2), max(wy1, wy2)

                col1, row1 = self.chm_transform.world_to_pixel(wx_min, wy_max)
                col2, row2 = self.chm_transform.world_to_pixel(wx_max, wy_min)

                c0 = max(0, int(round(min(col1, col2))))
                c1 = min(h_w, int(round(max(col1, col2))) + 1)
                r0 = max(0, int(round(min(row1, row2))))
                r1 = min(h_h, int(round(max(row1, row2))) + 1)

            if c0 >= c1 or r0 >= r1:
                return {"error": "chm_out_of_bounds"}

            box_dsm = self.dsm[r0:r1, c0:c1]
            valid_dsm = box_dsm[np.isfinite(box_dsm) & (box_dsm > 0.0)]
            if valid_dsm.size == 0:
                return {"error": "chm_nodata"}

            # 单木检测框边缘及四角天然包含树冠外围的林下泥面/裸地像元。
            # 取低位 10% 分位数作为这株树就地的真实地表高程，两者相减直接得出客观真实的相对树高
            h_ground = float(np.percentile(valid_dsm, 10))
            win = np.maximum(0.0, box_dsm - h_ground)
        else:
            if not self.coregistered:
                # 无仿射信息：假设 1:1 像素对齐
                h_h, h_w = self.chm.shape
                c0 = max(0, int(round(det.x1)))
                c1 = min(h_w, int(round(det.x2)) + 1)
                r0 = max(0, int(round(det.y1)))
                r1 = min(h_h, int(round(det.y2)) + 1)
            else:
                h_h, h_w = self.chm.shape
                # 投影检测框的 4 个地理边界点，取包围盒
                wx1, wy1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
                wx2, wy2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
                
                # 由于 Y 轴方向，做 min/max 鲁棒处理
                wx_min, wx_max = min(wx1, wx2), max(wx1, wx2)
                wy_min, wy_max = min(wy1, wy2), max(wy1, wy2)
                
                # 将地理包围盒转回 CHM 的像素格网坐标
                col1, row1 = self.chm_transform.world_to_pixel(wx_min, wy_max)
                col2, row2 = self.chm_transform.world_to_pixel(wx_max, wy_min)
                
                c0 = max(0, int(round(min(col1, col2))))
                c1 = min(h_w, int(round(max(col1, col2))) + 1)
                r0 = max(0, int(round(min(row1, row2))))
                r1 = min(h_h, int(round(max(row1, row2))) + 1)

            if c0 >= c1 or r0 >= r1:
                return {"error": "chm_out_of_bounds"}

            win = self.chm[r0:r1, c0:c1]

        # 计算单个像元地理面积
        if self.chm_geo is not None:
            pixel_area = self.chm_geo.pixel_area_m2() or 1.0
        else:
            if self.coregistered:
                pixel_area = abs(self.chm_transform.pixel_size_x() * self.chm_transform.pixel_size_y())
            else:
                pixel_area = 1.0

        # ── 提取高度指标并计算有效高度像元 ─────────────────────────────────────
        valid_h = win[~np.isnan(win) & (win >= self.chm_threshold)]
        if valid_h.size == 0:
            return {"error": "chm_nodata"}

        # 垂直连续性断层滤波（抗孤立悬空竹竿/标杆/浮空点）
        if self.filter_vertical_gap:
            valid_h_filtered = filter_vertical_outlier_gap(
                valid_h,
                gap_threshold=self.vertical_gap_threshold,
                min_base_height=self.vertical_gap_min_base,
                max_upper_ratio=self.vertical_gap_max_ratio,
            )
            if hasattr(self, "_stats") and len(valid_h_filtered) < len(valid_h):
                self._stats["gap_trees"] += 1
                self._stats["gap_pts"] += (len(valid_h) - len(valid_h_filtered))
        else:
            valid_h_filtered = valid_h

        # 1. 树高提取
        if self.stat == "max":
            h_est = float(np.max(valid_h_filtered))
        elif self.stat == "median":
            h_est = float(np.median(valid_h_filtered))
        elif self.stat == "mean":
            h_est = float(np.mean(valid_h_filtered))
        else:
            h_est = float(np.percentile(valid_h_filtered, 95))

        if h_est < 0.0 or h_est > self.max_height:
            return {"error": "chm_outlier"}

        h_cutoff = float(np.max(valid_h_filtered))

        # 2. 树冠三维体积估算

        # 计算树冠宽度和高度的地理单位长度
        if self.coregistered:
            wx1, wy1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
            wx2, wy2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
            w_geo = abs(wx2 - wx1)
            h_geo = abs(wy2 - wy1)
            
            # 如果是地理坐标系，将经纬度跨度换算为米制单位
            if self.rgb_geo is not None and self.rgb_geo.crs_kind == "geographic":
                lat = self.rgb_geo.origin_lat or 0.0
                from ..geo import _M_PER_DEG_LAT
                import math
                m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(lat))
                w_geo = w_geo * m_per_deg_lon
                h_geo = h_geo * _M_PER_DEG_LAT
        else:
            w_geo = det.width
            h_geo = det.height
            
        r_est = (w_geo + h_geo) / 4.0  # 树冠估算平均半径
        
        cbh = h_est * self.cbh_factor
        h_crown = max(0.0, h_est - cbh)

        # A. 估计轨 (est track)
        area_px_est = float(det.width * det.height)
        if self.rgb_geo is not None:
            area_geo_est = w_geo * h_geo
        else:
            area_geo_est = area_px_est * pixel_area
        vol_est = float((1.0 / 3.0) * np.pi * (r_est ** 2) * h_crown)

        # B. 真实轨 (real track)
        if self.find_real_canopy:
            # 剥除悬空断层上方伪点后的有效冠层二值掩模
            canopy_mask = (~np.isnan(win)) & (win >= self.chm_threshold) & (win <= (h_cutoff + 0.05))

            # 弥合点云采样脉冲间隔遗漏的内部孔洞
            if self.impute_canopy_holes and np.any(canopy_mask):
                canopy_mask_imputed = impute_canopy_mask(canopy_mask)
            else:
                canopy_mask_imputed = canopy_mask

            area_px_real = float(np.sum(canopy_mask_imputed))
            area_geo_real = float(area_px_real * pixel_area)

            # 点云/CHM 严重欠采样保底保护: 若点云落入点极少且测得物理面积显著低于估计值的15%
            if area_geo_est > 0 and (area_geo_real < 0.15 * area_geo_est and area_px_real < 15):
                if hasattr(self, "_stats"):
                    self._stats["undersample_trees"] += 1
                area_geo_real = max(area_geo_real, float(0.5 * area_geo_est))

            import math
            r_real = math.sqrt(area_geo_real / np.pi) if area_geo_real > 0 else 0.0

            # 欠采样孔洞弥合的体积补偿因子
            raw_pts_count = max(float(np.sum(canopy_mask)), 1.0)
            impute_scale = area_px_real / raw_pts_count if self.impute_canopy_holes else 1.0
            
            actual_method = self.volume_method
            if actual_method in ("convex_hull", "voxel") and self.raw_points is None:
                if hasattr(self, "_stats"):
                    self._stats["fallback_cbh"] += 1
                actual_method = "cbh"

            vol_real = 0.0
            valid_crown_h = valid_h[(valid_h >= self.chm_threshold) & (valid_h <= (h_cutoff + 0.05))]

            if actual_method == "column":
                forest_h = valid_crown_h[valid_crown_h >= 0.5]
                if forest_h.size > 0:
                    vol_real = float(np.sum(forest_h) * pixel_area) * impute_scale
            elif actual_method == "cbh":
                crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                if crown_pixels.size > 0:
                    vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
            elif actual_method == "paraboloid":
                vol_real = float(0.5 * np.pi * (r_real ** 2) * h_crown)
            elif actual_method == "cone":
                vol_real = float((1.0 / 3.0) * np.pi * (r_real ** 2) * h_crown)
            elif actual_method == "ellipsoid":
                vol_real = float((2.0 / 3.0) * np.pi * (r_real ** 2) * h_crown)
            elif actual_method == "convex_hull":
                x_pts, y_pts, h_pts = self.raw_points
                mask = (x_pts >= wx_min) & (x_pts <= wx_max) & (y_pts >= wy_min) & (y_pts <= wy_max)
                tree_mask = mask & (h_pts >= cbh) & (h_pts <= (h_cutoff + 0.05))
                tx = x_pts[tree_mask]
                ty = y_pts[tree_mask]
                th = h_pts[tree_mask]
                if len(tx) >= 4:
                    try:
                        from scipy.spatial import ConvexHull
                        pts_3d = np.column_stack((tx, ty, th))
                        hull = ConvexHull(pts_3d)
                        vol_real = float(hull.volume)
                    except Exception:
                        if hasattr(self, "_stats"):
                            self._stats["fallback_cbh"] += 1
                        crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                        if crown_pixels.size > 0:
                            vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
                else:
                    if hasattr(self, "_stats"):
                        self._stats["fallback_cbh"] += 1
                    crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                    if crown_pixels.size > 0:
                        vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
            elif actual_method == "voxel":
                x_pts, y_pts, h_pts = self.raw_points
                mask = (x_pts >= wx_min) & (x_pts <= wx_max) & (y_pts >= wy_min) & (y_pts <= wy_max)
                tree_mask = mask & (h_pts >= cbh) & (h_pts <= (h_cutoff + 0.05))
                tx = x_pts[tree_mask]
                ty = y_pts[tree_mask]
                th = h_pts[tree_mask]
                if len(tx) > 0:
                    vs = self.voxel_size
                    vx = (tx / vs).astype(np.int32)
                    vy = (ty / vs).astype(np.int32)
                    vh = (th / vs).astype(np.int32)
                    unique_voxels = set(zip(vx, vy, vh))
                    vol_real = float(len(unique_voxels) * (vs ** 3))
                else:
                    crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                    if crown_pixels.size > 0:
                        vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
        else:
            area_px_real = area_px_est
            area_geo_real = area_geo_est
            vol_real = vol_est

        return {
            "height": h_est,
            "volume_est": vol_est,
            "volume_real": vol_real,
            "crown_area_px_est": area_px_est,
            "crown_area_px_real": area_px_real,
            "crown_area_geo_est": area_geo_est,
            "crown_area_geo_real": area_geo_real,
            "source_name": self.source_name,
        }

    def height_for_detection(self, det) -> tuple[Optional[float], str]:
        """保持原有 height 接口，向后兼容。"""
        res = self.metrics_for_detection(det)
        if "error" in res:
            return None, res["error"]
        return res["height"], res["source_name"]

    def annotate(self, detections) -> dict:
        """为每个检测写入 extra 物理指标，返回统计摘要。"""
        n_h = n_nod = n_out = n_unreg = 0
        heights: list[float] = []
        volumes: list[float] = []
        for d in detections:
            res = self.metrics_for_detection(d)
            if not hasattr(d, "extra") or d.extra is None:
                continue
            if "error" in res:
                src = res["error"]
                d.extra["height"] = None
                d.extra["height_source"] = src
                d.extra["volume"] = None
                d.extra["crown_area_px_est"] = None
                d.extra["crown_area_px_real"] = None
                d.extra["crown_area_geo_est"] = None
                d.extra["crown_area_geo_real"] = None
                d.extra["volume_est"] = None
                d.extra["volume_real"] = None
                if src == "chm_nodata":
                    n_nod += 1
                elif src == "chm_outlier":
                    n_out += 1
                elif src == "chm_out_of_bounds":
                    n_unreg += 1
            else:
                n_h += 1
                src = res["source_name"]
                h = res["height"]
                vol = res["volume_real"]
                d.extra["height"] = h
                d.extra["height_source"] = src
                d.extra["volume"] = vol
                d.extra["crown_area_px"] = res["crown_area_px_est"]
                d.extra["crown_area_px_est"] = res["crown_area_px_est"]
                d.extra["crown_area_px_real"] = res["crown_area_px_real"]
                d.extra["crown_area_geo_est"] = res["crown_area_geo_est"]
                d.extra["crown_area_geo_real"] = res["crown_area_geo_real"]
                d.extra["volume_est"] = res["volume_est"]
                d.extra["volume_real"] = res["volume_real"]
                if h is not None:
                    heights.append(h)
                if vol is not None:
                    volumes.append(vol)
        log.info(
            "树高与体积标注: 成功={} nodata={} 超限={} 未配准={}",
            n_h, n_nod, n_out, n_unreg,
        )
        if hasattr(self, "_stats"):
            if self._stats["gap_trees"] > 0:
                log.info(
                    "单木垂直连续性断层滤波: 累计对 {} 株树截断浮空断层，剥除悬空噪点共 {} 个",
                    self._stats["gap_trees"], self._stats["gap_pts"],
                )
            if self._stats["undersample_trees"] > 0:
                log.info(
                    "单木点云欠采样融合保护: 累计为 {} 株树实施真实冠幅面积保底修正",
                    self._stats["undersample_trees"],
                )
            if self._stats["fallback_cbh"] > 0:
                log.info(
                    "单木三维体积计算回退: 累计 {} 株树因点数不足回退至枝下高(CBH)积分",
                    self._stats["fallback_cbh"],
                )
        if heights:
            log_distribution(log, "树高", heights, unit="m")
        if volumes:
            log_distribution(log, "树冠体积", volumes, unit="m³")
        return {
            "n_with_height": n_h,
            "n_nodata": n_nod,
            "n_outlier": n_out,
            "n_unregistered": n_unreg,
        }


def build_chm_sampler(
    *,
    chm_path: Optional[str] = None,
    dsm_path: Optional[str] = None,
    dem_path: Optional[str] = None,
    las_path: Optional[str] = None,
    las_grid_size: float = 0.05,
    dem_default_value: float = 0.0,
    rgb_transform: Optional[Affine] = None,
    rgb_geo: Optional[GeoInfo] = None,
    stat: str = "max",
    volume_method: str = "cbh",
    cbh_factor: float = 0.3,
    voxel_size: float = 0.2,
    chm_threshold: float = 0.1,
    find_real_canopy: bool = True,
    max_valid_height: float = 8.0,
) -> Optional[CHMSampler]:
    """根据多渠道源输入（chm、dsm+dem、单独dsm、las点云）构建统一的 CHMSampler。"""
    chm: Optional[np.ndarray] = None
    chm_geo: Optional[GeoInfo] = None
    raw_pts: Optional[tuple[np.ndarray, np.ndarray, np.ndarray]] = None
    
    if chm_path:
        chm, chm_geo = load_single_band(chm_path)
        source_name = "chm"
    elif las_path:
        chm, chm_geo, raw_pts = chm_from_las(las_path, grid_size=las_grid_size, rgb_geo=rgb_geo)
        source_name = "las"
    elif dsm_path:
        dsm, dsm_geo = load_single_band(dsm_path)
        if dem_path:
            dem, dem_geo = load_single_band(dem_path)
            # 若尺寸不同或仿射参数不同，前置一次性双线性重采样对齐 DEM 到 DSM 网格
            if dem.shape != dsm.shape or (dem_geo and dsm_geo and dem_geo.transform != dsm_geo.transform):
                log.info("DEM 尺寸 {} 与 DSM 尺寸 {} 不一致，启动一次性前置重投影对齐...", dem.shape, dsm.shape)
                try:
                    from rasterio.warp import reproject, Resampling
                    aligned_dem = np.full_like(dsm, np.nan, dtype="float32")
                    reproject(
                        source=dem,
                        destination=aligned_dem,
                        src_transform=dem_geo.transform if dem_geo else (dsm_geo.transform if dsm_geo else None),
                        src_crs=dem_geo.crs if dem_geo else (dsm_geo.crs if dsm_geo else None),
                        dst_transform=dsm_geo.transform if dsm_geo else None,
                        dst_crs=dsm_geo.crs if dsm_geo else None,
                        resampling=Resampling.bilinear,
                    )
                    dem = aligned_dem
                except Exception as e:
                    log.warning("前置重投影 DEM 失败，将采用局部回退模式: {}", e)

            chm = chm_from_dsm_dem(dsm, dem)
            chm_geo = dsm_geo
            source_name = "dsm_dem"
        else:
            # 单独 DSM 模式：自动启用低频金字塔地表高程估计提取 DEM
            log.info("单独 DSM 模式，启动自适应低频金字塔地表高程估计提取 DEM...")
            import math
            pixel_size_m = 0.05
            if dsm_geo is not None:
                area_m2 = dsm_geo.pixel_area_m2()
                if area_m2 and area_m2 > 0:
                    pixel_size_m = math.sqrt(area_m2)
                elif dsm_geo.transform:
                    pixel_size_m = math.sqrt(abs(dsm_geo.transform.a * dsm_geo.transform.e))

            dem = estimate_ground_dem_from_dsm(dsm, pixel_size_m=pixel_size_m)
            chm = chm_from_dsm_dem(dsm, dem)
            chm_geo = dsm_geo
            source_name = "dsm_only"
    else:
        return None

    if source_name == "dsm_dem" and dsm_path and dem_path:
        log.info(
            "CHM 模式: DSM/DEM 前置一次性对齐完成。DSM 尺寸={}x{} DEM 尺寸={}x{}",
            dsm.shape[1], dsm.shape[0], dem.shape[1], dem.shape[0]
        )
        chm_transform = chm_geo.transform if chm_geo is not None else None
        return CHMSampler(
            chm=chm,
            chm_transform=chm_transform,
            rgb_transform=rgb_transform or (rgb_geo.transform if rgb_geo else None),
            chm_geo=chm_geo,
            rgb_geo=rgb_geo,
            stat=stat,
            source_name=source_name,
            volume_method=volume_method,
            cbh_factor=cbh_factor,
            voxel_size=voxel_size,
            raw_points=raw_pts,
            las_grid_size=las_grid_size,
            dsm=dsm,
            dem=dem,
            dem_geo=dem_geo,
            chm_threshold=chm_threshold,
            find_real_canopy=find_real_canopy,
            max_valid_height=max_valid_height,
        )

    if chm is None or chm.size == 0:
        return None

    finite = chm[~np.isnan(chm)]
    total = int(chm.size)
    valid = int(finite.size)
    lo = float(np.min(finite)) if finite.size else float("nan")
    hi = float(np.max(finite)) if finite.size else float("nan")
    log.info(
        "CHM 生成完毕: 尺寸={} 有效像元={}/{} ({:.1f}%) 高程范围=[{:.2f}, {:.2f}]m",
        (chm.shape[1], chm.shape[0]), valid, total, 100.0 * valid / max(total, 1), lo, hi,
    )
    chm_transform = chm_geo.transform if chm_geo is not None else None
    return CHMSampler(
        chm=chm,
        chm_transform=chm_transform,
        rgb_transform=rgb_transform or (rgb_geo.transform if rgb_geo else None),
        chm_geo=chm_geo,
        rgb_geo=rgb_geo,
        stat=stat,
        source_name=source_name,
        volume_method=volume_method,
        cbh_factor=cbh_factor,
        voxel_size=voxel_size,
        raw_points=raw_pts,
        las_grid_size=las_grid_size,
        dsm=dsm,
        chm_threshold=chm_threshold,
        find_real_canopy=find_real_canopy,
        max_valid_height=max_valid_height,
    )
