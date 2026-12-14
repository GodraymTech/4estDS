"""CHM 株高与树冠三维体积提取引擎.

支持四种高程数据源：
  1. 现成 CHM 栅格 (chm_path)
  2. DSM + DEM 双栅格差分 (dsm_path + dem_path)
  3. 单独 DSM 自动估算地表背景 DEM (dsm_path)
  4. 激光雷达点云 LAS/LAZ 归一化与格网化 (las_path)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..log import get_logger
from .geo import _M_PER_DEG_LAT, Affine, GeoInfo, resolve_geo

log = get_logger("height_chm")

_MAX_PLAUSIBLE_HEIGHT = 50.0
_VALID_STATS = ("p95", "max", "median", "mean")
_VALID_VOLUME_METHODS = ("cbh", "paraboloid", "cone", "ellipsoid", "column")


def tree_height_from_chm(dsm: float, dem: float) -> float:
    """标量株高 = DSM - DEM（负值裁 0）."""
    return max(0.0, float(dsm) - float(dem))


def chm_from_dsm_dem(
    dsm,
    dem,
    *,
    dsm_nodata: Optional[float] = None,
    dem_nodata: Optional[float] = None,
    clip_negative: bool = True,
) -> np.ndarray:
    """由 DSM 与 DEM 阵列计算冠层高度模型 CHM，返回 float32."""
    dsm_arr = np.asarray(dsm, dtype="float32").copy()
    dem_arr = np.asarray(dem, dtype="float32").copy()
    if dsm_arr.shape != dem_arr.shape:
        raise ValueError(f"DSM/DEM 尺寸不一致: {dsm_arr.shape} vs {dem_arr.shape}")
    if dsm_nodata is not None:
        dsm_arr[dsm_arr == np.float32(dsm_nodata)] = np.nan
    if dem_nodata is not None:
        dem_arr[dem_arr == np.float32(dem_nodata)] = np.nan
    chm = dsm_arr - dem_arr
    if clip_negative:
        with np.errstate(invalid="ignore"):
            chm = np.where(np.isnan(chm), np.nan, np.maximum(chm, 0.0))
    return chm.astype("float32")


def estimate_ground_dem_from_dsm(
    dsm: np.ndarray,
    pixel_size_m: float = 0.05,
    filter_radius_m: float = 20.0,
) -> np.ndarray:
    """使用低频金字塔形态学滤波从单景 DSM 中估算地表背景高程 DEM.

    内置航测水体/阴影摄影测量失配“地学深坑”自适应隔离，防止水面负异常值拉塌地表基准。
    """
    from scipy.ndimage import gaussian_filter, minimum_filter, zoom

    h, w = dsm.shape
    dsm_filled = dsm.astype("float32", copy=True)
    nan_mask = np.isnan(dsm_filled)
    if np.all(nan_mask):
        return np.zeros_like(dsm, dtype="float32")

    valid_vals = dsm_filled[~nan_mask]
    if valid_vals.size == 0:
        return np.zeros_like(dsm, dtype="float32")

    pos_mask = valid_vals > 0.0
    pos_ratio = float(np.mean(pos_mask))

    if pos_ratio >= 0.05:
        land_vals = valid_vals[pos_mask]
        land_q05 = float(np.percentile(land_vals, 5))
        pit_cutoff_stat = min(0.0, land_q05 - 5.0)
        is_pit = (~nan_mask) & ((dsm_filled < 0.0) | (dsm_filled < pit_cutoff_stat))
        ground_fill_val = land_q05
        valid_median = float(np.median(land_vals))
    else:
        q10, q25, q50, q75 = np.percentile(valid_vals, [10, 25, 50, 75])
        iqr = max(float(q75 - q25), 1.0)
        pit_cutoff_stat = float(q25 - max(20.0, 3.0 * iqr))
        is_pit = (~nan_mask) & (dsm_filled < pit_cutoff_stat)
        ground_fill_val = float(q10)
        valid_median = float(q50)

    n_pits = int(np.sum(is_pit))
    if n_pits > 0:
        log.info(
            "地学深坑自适应剔除: 隔离摄影测量异常像元 {} 个 (判定阈值 < {:.2f}m, 基准={:.2f}m)",
            n_pits,
            pit_cutoff_stat,
            ground_fill_val,
        )
        dsm_filled[is_pit] = ground_fill_val

    dsm_filled[nan_mask] = valid_median

    target_dim = 600
    max_dim = max(h, w)
    if max_dim > target_dim:
        scale = target_dim / max_dim
        low_h = max(10, int(round(h * scale)))
        low_w = max(10, int(round(w * scale)))
        low_pixel_size = max(pixel_size_m, 1e-4) / scale
        low_dsm = zoom(dsm_filled, (low_h / h, low_w / w), order=1)
    else:
        low_h, low_w = h, w
        low_pixel_size = max(pixel_size_m, 1e-4)
        low_dsm = dsm_filled

    sigma = max(1.0, 0.5 / low_pixel_size)
    low_smoothed = gaussian_filter(low_dsm, sigma=sigma)

    win_size = int(round(filter_radius_m / low_pixel_size))
    if win_size % 2 == 0:
        win_size += 1
    win_size = max(3, min(win_size, max(low_h, low_w)))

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


def load_single_band(path: str, max_pixels: int = 25_000_000) -> tuple[np.ndarray, Optional[GeoInfo]]:
    """载入单波段栅格为 float32 阵列 + GeoInfo；大图自动利用金字塔或降采样防 OOM."""
    try:
        import rasterio
        from rasterio.transform import Affine as RioAffine

        with rasterio.open(path) as ds:
            total_pixels = ds.width * ds.height
            nod = ds.nodata
            crs = ds.crs
            transform = ds.transform

            if total_pixels > max_pixels:
                step = int(np.ceil(np.sqrt(total_pixels / max_pixels)))
                log.info(
                    "单波段栅格 {} 像元数 {} 超出限额 {}，执行自适应降采样 (step={})",
                    path,
                    total_pixels,
                    max_pixels,
                    step,
                )
                ovrs = ds.overviews(1)
                best_ovr = None
                for ovr in sorted(ovrs):
                    if ovr <= step:
                        best_ovr = ovr

                if best_ovr:
                    arr = ds.read(1, out_shape=(ds.height // best_ovr, ds.width // best_ovr)).astype("float32")
                    transform = ds.transform @ RioAffine.scale(ds.width / arr.shape[1], ds.height / arr.shape[0])
                else:
                    target_w = max(1, ds.width // step)
                    target_h = max(1, ds.height // step)
                    arr = ds.read(1, out_shape=(target_h, target_w)).astype("float32")
                    transform = ds.transform @ RioAffine.scale(ds.width / target_w, ds.height / target_h)
            else:
                arr = ds.read(1).astype("float32")

            if nod is not None:
                arr = np.where(arr == np.float32(nod), np.nan, arr).astype("float32")
            geo = resolve_geo(path, transform=transform, crs=crs)
        return arr, geo
    except ImportError:
        pass
    except Exception as exc:
        log.warning("rasterio 读取单波段失败, 尝试 Pillow 回退: {} ({})", path, exc)

    from PIL import Image

    with Image.open(path) as im:
        arr = np.asarray(im.convert("F"), dtype="float32")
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
    """宏观网格分位数滤波，剔除被草丛或低矮灌木误分类为地面点的假地面点."""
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

    _, split_indices = np.unique(sorted_cells, return_index=True)
    z_groups = np.split(sorted_z, split_indices[1:])

    keep_mask_sorted = np.ones(len(sorted_z), dtype=bool)
    offset = 0
    for grp in z_groups:
        n_pts = len(grp)
        if n_pts >= 5:
            p10 = float(np.percentile(grp, p_low))
            p90 = float(np.percentile(grp, p_high))
            if (p90 - p10) > min_spread:
                keep_mask_sorted[offset : offset + n_pts] = grp <= (p10 + max_diff)
        offset += n_pts

    keep_mask = np.empty_like(keep_mask_sorted)
    keep_mask[sort_order] = keep_mask_sorted

    n_filtered = int(np.sum(keep_mask))
    if n_filtered >= 100 and n_filtered >= len(gz) * min_points_ratio:
        return np.column_stack((gx[keep_mask], gy[keep_mask])), gz[keep_mask]
    return np.column_stack((gx, gy)), gz


def filter_vertical_outlier_gap(
    heights: np.ndarray,
    gap_threshold: float = 0.35,
    min_base_height: float = 0.25,
    max_upper_ratio: float = 0.20,
) -> np.ndarray:
    """自下而上检测树冠垂直高度连续性，截断剥除断层上方的浮空噪点."""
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
    """弥合点云欠采样在树冠内部形成的漏孔像元."""
    from scipy.ndimage import binary_fill_holes, convolve

    filled = binary_fill_holes(mask)
    kernel = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], dtype=np.int32)
    neighbor_count = convolve(filled.astype(np.int32), kernel, mode="constant", cval=0)
    return filled | (neighbor_count >= 4)


def chm_from_las(
    las_path: str,
    grid_size: float = 0.05,
    rgb_geo: Optional[GeoInfo] = None,
    macro_ground_filter: bool = True,
    macro_grid_size: float = 10.0,
) -> tuple[np.ndarray, Optional[GeoInfo], Optional[tuple[np.ndarray, np.ndarray, np.ndarray]]]:
    """读取 LAS/LAZ 点云，进行地面归一化并栅格化生成 CHM 矩阵与 GeoInfo."""
    try:
        import laspy
        from scipy.spatial import cKDTree
    except ImportError as exc:
        raise ImportError(f"缺少点云处理依赖库 (laspy / scipy): {exc}") from exc

    log.info("开始解析激光点云: {} (网格={:.3f}m)", las_path, grid_size)
    with laspy.open(las_path) as fh:
        las = fh.read()

    x = np.asarray(las.x, dtype="float64")
    y = np.asarray(las.y, dtype="float64")
    z = np.asarray(las.z, dtype="float32")

    if len(z) == 0:
        raise ValueError(f"点云文件不包含任何三维点: {las_path}")

    try:
        classification = np.asarray(las.classification, dtype="uint8")
    except Exception:
        classification = np.ones(len(z), dtype="uint8")

    # 判定坐标系种类与网格分辨率换算
    epsg: Optional[int] = None
    crs_wkt: Optional[str] = None
    try:
        parsed_crs = las.header.parse_crs()
        if parsed_crs is not None:
            crs_wkt = parsed_crs.to_wkt()
            epsg = parsed_crs.to_epsg()
    except Exception:
        pass

    x_min, x_max = float(np.min(x)), float(np.max(x))
    y_min, y_max = float(np.min(y)), float(np.max(y))

    origin_lat: Optional[float] = None
    is_geo_coords = (epsg == 4326) or (abs(x_max) <= 360.0 and abs(y_max) <= 90.0)
    if epsg is not None and epsg != 4326 and not (abs(x_max) <= 360.0 and abs(y_max) <= 90.0):
        is_geo_coords = False

    if is_geo_coords:
        crs_kind = "geographic"
        origin_lat = (y_max + y_min) / 2.0
        m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(origin_lat))
        grid_size_x = grid_size / max(m_per_deg_lon, 1.0)
        grid_size_y = grid_size / _M_PER_DEG_LAT
        macro_deg = macro_grid_size / _M_PER_DEG_LAT
        coarse_step_x = 5.0 / max(m_per_deg_lon, 1.0)
        coarse_step_y = 5.0 / _M_PER_DEG_LAT
    else:
        crs_kind = "projected"
        grid_size_x = grid_size
        grid_size_y = grid_size
        macro_deg = macro_grid_size
        coarse_step_x = 5.0
        coarse_step_y = 5.0

    # 1. 识别地面点，必要时回退 5m 粗网格局部最小值
    ground_mask = classification == 2
    n_ground = int(np.sum(ground_mask))
    n_total = len(z)

    if n_ground < n_total * 0.05 or n_ground < 100:
        log.warning(
            "点云地面点比例低 ({:.2f}%)，启用 5m 粗网格局部最低点地面拟合",
            100.0 * n_ground / max(n_total, 1),
        )
        c_cols = max(1, int(np.ceil((x_max - x_min) / max(coarse_step_x, 1e-9))))
        c_rows = max(1, int(np.ceil((y_max - y_min) / max(coarse_step_y, 1e-9))))
        c_col_idx = np.clip(((x - x_min) / max(coarse_step_x, 1e-9)).astype(np.int32), 0, c_cols - 1)
        c_row_idx = np.clip(((y_max - y) / max(coarse_step_y, 1e-9)).astype(np.int32), 0, c_rows - 1)
        c_flat = c_row_idx * c_cols + c_col_idx

        min_z_grid = np.full(c_rows * c_cols, np.inf, dtype=np.float32)
        np.minimum.at(min_z_grid, c_flat, z)

        valid_indices = np.where(min_z_grid != np.inf)[0]
        v_rows = valid_indices // c_cols
        v_cols = valid_indices % c_cols
        v_x = x_min + (v_cols + 0.5) * coarse_step_x
        v_y = y_max - (v_rows + 0.5) * coarse_step_y
        ground_coords = np.column_stack((v_x, v_y))
        ground_z = min_z_grid[valid_indices]
    else:
        gx, gy, gz = x[ground_mask], y[ground_mask], z[ground_mask]
        if macro_ground_filter:
            ground_coords, ground_z = filter_macro_ground_points(gx, gy, gz, macro_sz=macro_deg)
        else:
            ground_coords = np.column_stack((gx, gy))
            ground_z = gz

    # 2. 反距离权重插值求局部 DEM
    tree = cKDTree(ground_coords)
    k = min(3, len(ground_z))
    dists, indices = tree.query(np.column_stack((x, y)), k=k, workers=-1)
    if dists.ndim == 1:
        z_base = ground_z[indices]
    else:
        weights = 1.0 / np.maximum(dists, 1e-9)
        w_sum = np.sum(weights, axis=1, keepdims=True)
        z_base = np.sum(ground_z[indices] * (weights / w_sum), axis=1)

    height_above_ground = np.maximum(0.0, z - z_base).astype("float32")

    # 3. 2D 网格化生成 CHM（限制极端大网格防止 OOM）
    cols = max(1, int(np.ceil((x_max - x_min) / max(grid_size_x, 1e-9))))
    rows = max(1, int(np.ceil((y_max - y_min) / max(grid_size_y, 1e-9))))
    total_cells = cols * rows
    if total_cells > 36_000_000:
        scale_up = math.sqrt(total_cells / 36_000_000)
        grid_size_x *= scale_up
        grid_size_y *= scale_up
        cols = max(1, int(np.ceil((x_max - x_min) / grid_size_x)))
        rows = max(1, int(np.ceil((y_max - y_min) / grid_size_y)))

    col_idx = ((x - x_min) / grid_size_x).astype(np.int32)
    row_idx = ((y_max - y) / grid_size_y).astype(np.int32)
    valid_mask = (col_idx >= 0) & (col_idx < cols) & (row_idx >= 0) & (row_idx < rows)
    col_idx = col_idx[valid_mask]
    row_idx = row_idx[valid_mask]
    h_vals = height_above_ground[valid_mask]

    chm_flat = np.zeros(rows * cols, dtype=np.float32)
    flat_idx = row_idx * cols + col_idx
    np.maximum.at(chm_flat, flat_idx, h_vals)
    chm = chm_flat.reshape((rows, cols))

    has_points = np.zeros(rows * cols, dtype=bool)
    has_points[flat_idx] = True
    chm[~has_points.reshape((rows, cols))] = np.nan

    new_transform = Affine(grid_size_x, 0.0, x_min, 0.0, -grid_size_y, y_max)
    if crs_wkt is None and rgb_geo is not None and rgb_geo.crs_wkt:
        crs_wkt = rgb_geo.crs_wkt
    geo_info = GeoInfo(
        transform=new_transform,
        crs_kind=crs_kind,
        origin_lat=origin_lat,
        source="las_mesh",
        crs_epsg=epsg,
        crs_wkt=crs_wkt,
    )
    finite = chm[~np.isnan(chm)]
    lo = float(np.min(finite)) if finite.size else 0.0
    hi = float(np.max(finite)) if finite.size else 0.0
    log.info("点云 CHM 网格化成功: {}x{} 高度范围=[{:.2f}, {:.2f}]m", cols, rows, lo, hi)
    return chm, geo_info, (x, y, height_above_ground)


def _build_crs_transformer(rgb_geo: Optional[GeoInfo], chm_geo: Optional[GeoInfo]):
    """若 RGB 与高程栅格水平坐标系不同，返回 pyproj.Transformer."""
    if not rgb_geo or not chm_geo or not rgb_geo.crs_wkt or not chm_geo.crs_wkt:
        return None
    try:
        from pyproj import CRS as PyprojCRS
        from pyproj import Transformer

        src_crs = PyprojCRS.from_user_input(rgb_geo.crs_wkt).to_2d()
        dst_crs = PyprojCRS.from_user_input(chm_geo.crs_wkt).to_2d()
        if src_crs == dst_crs:
            return None
        return Transformer.from_crs(src_crs, dst_crs, always_xy=True)
    except Exception:
        return None


@dataclass
class CHMSampler:
    """在单木检测框上采样株高与树冠三维体积，支持仿射与跨投影配准."""

    chm: np.ndarray
    chm_transform: Optional[Affine] = None
    rgb_transform: Optional[Affine] = None
    chm_geo: Optional[GeoInfo] = None
    rgb_geo: Optional[GeoInfo] = None
    stat: str = "p95"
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
    max_valid_height: float = 20.0
    filter_vertical_gap: bool = True
    vertical_gap_threshold: float = 0.35
    vertical_gap_min_base: float = 0.25
    vertical_gap_max_ratio: float = 0.20
    impute_canopy_holes: bool = True

    def __post_init__(self) -> None:
        if self.stat not in _VALID_STATS:
            log.warning("未知株高统计量 {}, 回退 p95", self.stat)
            self.stat = "p95"
        if self.volume_method not in _VALID_VOLUME_METHODS:
            log.warning("未知体积估算方法 {}, 回退 cbh", self.volume_method)
            self.volume_method = "cbh"
        if self.chm is not None:
            self.chm = np.minimum(self.chm, self.max_valid_height)
        self._stats = {"gap_trees": 0, "gap_pts": 0, "undersample_trees": 0, "fallback_cbh": 0}
        self._coord_transformer = _build_crs_transformer(self.rgb_geo, self.chm_geo)

    @property
    def coregistered(self) -> bool:
        return self.chm_transform is not None and self.rgb_transform is not None

    def _box_world_bounds(self, det) -> tuple[float, float, float, float]:
        assert self.rgb_transform is not None
        wx1, wy1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
        wx2, wy2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
        if self._coord_transformer is not None:
            wx1, wy1 = self._coord_transformer.transform(wx1, wy1)
            wx2, wy2 = self._coord_transformer.transform(wx2, wy2)
        return min(wx1, wx2), max(wx1, wx2), min(wy1, wy2), max(wy1, wy2)

    def _chm_window_indices(self, det, h_h: int, h_w: int) -> tuple[int, int, int, int, float, float, float, float]:
        if not self.coregistered:
            c0 = max(0, int(round(det.x1)))
            c1 = min(h_w, int(round(det.x2)) + 1)
            r0 = max(0, int(round(det.y1)))
            r1 = min(h_h, int(round(det.y2)) + 1)
            return c0, c1, r0, r1, 0.0, 0.0, 0.0, 0.0

        assert self.chm_transform is not None
        wx_min, wx_max, wy_min, wy_max = self._box_world_bounds(det)
        col1, row1 = self.chm_transform.world_to_pixel(wx_min, wy_max)
        col2, row2 = self.chm_transform.world_to_pixel(wx_max, wy_min)
        c0 = max(0, int(round(min(col1, col2))))
        c1 = min(h_w, int(round(max(col1, col2))) + 1)
        r0 = max(0, int(round(min(row1, row2))))
        r1 = min(h_h, int(round(max(row1, row2))) + 1)
        return c0, c1, r0, r1, wx_min, wx_max, wy_min, wy_max

    def metrics_for_detection(self, det) -> dict:
        """提取单个检测框对应区域的株高 (m) 与冠体体积 (m³)."""
        if (
            self.source_name == "dsm_dem"
            and (self.chm is None or self.chm.size == 0)
            and self.dsm is not None
            and self.dem is not None
        ):
            h_h, h_w = self.dsm.shape
            c0, c1, r0, r1, wx_min, wx_max, wy_min, wy_max = self._chm_window_indices(det, h_h, h_w)
            if c0 >= c1 or r0 >= r1:
                return {"error": "chm_out_of_bounds"}
            win_dsm = self.dsm[r0:r1, c0:c1]
            win_dem = self.dem[r0:r1, c0:c1]
            if win_dem.shape != win_dsm.shape:
                win_dem = win_dem[: win_dsm.shape[0], : win_dsm.shape[1]]
            win = np.where(np.isnan(win_dsm - win_dem), np.nan, np.maximum(win_dsm - win_dem, 0.0))
        elif self.source_name == "dsm_only" and self.dsm is not None:
            # 优先使用全局低频滤波估算的 CHM，仅在全局 CHM 窗口无有效值时回退框内 P10 地表基准
            h_h, h_w = self.chm.shape if self.chm is not None else self.dsm.shape
            c0, c1, r0, r1, wx_min, wx_max, wy_min, wy_max = self._chm_window_indices(det, h_h, h_w)
            if c0 >= c1 or r0 >= r1:
                return {"error": "chm_out_of_bounds"}
            win_global = self.chm[r0:r1, c0:c1] if self.chm is not None else np.array([])
            valid_global = win_global[~np.isnan(win_global) & (win_global >= self.chm_threshold)]
            if valid_global.size > 0:
                win = win_global
            else:
                box_dsm = self.dsm[r0:r1, c0:c1]
                valid_dsm = box_dsm[np.isfinite(box_dsm)]
                if valid_dsm.size == 0:
                    return {"error": "chm_nodata"}
                h_ground = float(np.percentile(valid_dsm, 10))
                win = np.maximum(0.0, box_dsm - h_ground)
        else:
            h_h, h_w = self.chm.shape
            c0, c1, r0, r1, wx_min, wx_max, wy_min, wy_max = self._chm_window_indices(det, h_h, h_w)
            if c0 >= c1 or r0 >= r1:
                return {"error": "chm_out_of_bounds"}
            win = self.chm[r0:r1, c0:c1]

        if self.chm_geo is not None:
            pixel_area = self.chm_geo.pixel_area_m2() or 1.0
        elif self.coregistered and self.chm_transform is not None:
            pixel_area = abs(self.chm_transform.pixel_size_x() * self.chm_transform.pixel_size_y())
        else:
            pixel_area = 1.0

        valid_h = win[~np.isnan(win) & (win >= self.chm_threshold)]
        if valid_h.size == 0:
            return {"error": "chm_nodata"}

        if self.filter_vertical_gap:
            valid_h_filtered = filter_vertical_outlier_gap(
                valid_h,
                gap_threshold=self.vertical_gap_threshold,
                min_base_height=self.vertical_gap_min_base,
                max_upper_ratio=self.vertical_gap_max_ratio,
            )
            if len(valid_h_filtered) < len(valid_h):
                self._stats["gap_trees"] += 1
                self._stats["gap_pts"] += len(valid_h) - len(valid_h_filtered)
        else:
            valid_h_filtered = valid_h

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

        # 树冠三维体积估算
        if self.rgb_transform is not None:
            rx1, ry1 = self.rgb_transform.pixel_to_world(det.x1, det.y1)
            rx2, ry2 = self.rgb_transform.pixel_to_world(det.x2, det.y2)
            w_geo = abs(rx2 - rx1)
            h_geo = abs(ry2 - ry1)
            if self.rgb_geo is not None and self.rgb_geo.crs_kind == "geographic":
                lat = self.rgb_geo.origin_lat or 0.0
                m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(lat))
                w_geo *= m_per_deg_lon
                h_geo *= _M_PER_DEG_LAT
        else:
            w_geo = float(det.width)
            h_geo = float(det.height)

        r_est = (w_geo + h_geo) / 4.0
        cbh = h_est * self.cbh_factor
        h_crown = max(0.0, h_est - cbh)

        area_px_est = float(det.width * det.height)
        area_geo_est = (w_geo * h_geo) if self.rgb_geo is not None else (area_px_est * pixel_area)
        vol_est = float((1.0 / 3.0) * math.pi * (r_est ** 2) * h_crown)

        if self.find_real_canopy:
            canopy_mask = (~np.isnan(win)) & (win >= self.chm_threshold) & (win <= (h_cutoff + 0.05))
            if self.impute_canopy_holes and np.any(canopy_mask):
                canopy_mask_imputed = impute_canopy_mask(canopy_mask)
            else:
                canopy_mask_imputed = canopy_mask

            area_px_real = float(np.sum(canopy_mask_imputed))
            area_geo_real = float(area_px_real * pixel_area)
            if area_geo_est > 0 and (area_geo_real < 0.15 * area_geo_est and area_px_real < 15):
                self._stats["undersample_trees"] += 1
                area_geo_real = max(area_geo_real, float(0.5 * area_geo_est))

            r_real = math.sqrt(area_geo_real / math.pi) if area_geo_real > 0 else 0.0
            raw_pts_count = max(float(np.sum(canopy_mask)), 1.0)
            impute_scale = area_px_real / raw_pts_count if self.impute_canopy_holes else 1.0

            actual_method = self.volume_method
            if actual_method in ("convex_hull", "voxel") and self.raw_points is None:
                self._stats["fallback_cbh"] += 1
                actual_method = "cbh"

            vol_real = 0.0
            valid_crown_h = valid_h_filtered[(valid_h_filtered >= self.chm_threshold) & (valid_h_filtered <= (h_cutoff + 0.05))]
            if actual_method == "column":
                forest_h = valid_crown_h[valid_crown_h >= 0.5]
                if forest_h.size > 0:
                    vol_real = float(np.sum(forest_h) * pixel_area) * impute_scale
            elif actual_method == "cbh":
                crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                if crown_pixels.size > 0:
                    vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
            elif actual_method == "paraboloid":
                vol_real = float(0.5 * math.pi * (r_real ** 2) * h_crown)
            elif actual_method == "cone":
                vol_real = float((1.0 / 3.0) * math.pi * (r_real ** 2) * h_crown)
            elif actual_method == "ellipsoid":
                vol_real = float((2.0 / 3.0) * math.pi * (r_real ** 2) * h_crown)
            elif actual_method == "convex_hull" and self.raw_points is not None:
                x_pts, y_pts, h_pts = self.raw_points
                mask = (x_pts >= wx_min) & (x_pts <= wx_max) & (y_pts >= wy_min) & (y_pts <= wy_max)
                tree_mask = mask & (h_pts >= cbh) & (h_pts <= (h_cutoff + 0.05))
                tx, ty, th = x_pts[tree_mask], y_pts[tree_mask], h_pts[tree_mask]
                if len(tx) >= 4:
                    try:
                        from scipy.spatial import ConvexHull

                        vol_real = float(ConvexHull(np.column_stack((tx, ty, th))).volume)
                    except Exception:
                        crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                        if crown_pixels.size > 0:
                            vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
                else:
                    crown_pixels = valid_crown_h[valid_crown_h >= cbh]
                    if crown_pixels.size > 0:
                        vol_real = float(np.sum(crown_pixels - cbh) * pixel_area) * impute_scale
            elif actual_method == "voxel" and self.raw_points is not None:
                x_pts, y_pts, h_pts = self.raw_points
                mask = (x_pts >= wx_min) & (x_pts <= wx_max) & (y_pts >= wy_min) & (y_pts <= wy_max)
                tree_mask = mask & (h_pts >= cbh) & (h_pts <= (h_cutoff + 0.05))
                tx, ty, th = x_pts[tree_mask], y_pts[tree_mask], h_pts[tree_mask]
                if len(tx) > 0:
                    vs = self.voxel_size
                    unique_voxels = set(zip((tx / vs).astype(np.int32), (ty / vs).astype(np.int32), (th / vs).astype(np.int32)))
                    vol_real = float(len(unique_voxels) * (vs ** 3))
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


def build_chm_sampler(
    *,
    chm_path: Optional[str] = None,
    dsm_path: Optional[str] = None,
    dem_path: Optional[str] = None,
    las_path: Optional[str] = None,
    las_grid_size: float = 0.05,
    rgb_transform: Optional[Affine] = None,
    rgb_geo: Optional[GeoInfo] = None,
    stat: str = "p95",
    volume_method: str = "cbh",
    cbh_factor: float = 0.3,
    voxel_size: float = 0.2,
    chm_threshold: float = 0.1,
    find_real_canopy: bool = True,
    max_valid_height: float = 20.0,
) -> Optional[CHMSampler]:
    """根据高程数据源构建统一 CHMSampler."""
    chm: Optional[np.ndarray] = None
    chm_geo: Optional[GeoInfo] = None
    raw_pts: Optional[tuple[np.ndarray, np.ndarray, np.ndarray]] = None
    dsm: Optional[np.ndarray] = None
    dem: Optional[np.ndarray] = None
    dem_geo: Optional[GeoInfo] = None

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
            if dem.shape != dsm.shape or (dem_geo and dsm_geo and dem_geo.transform != dsm_geo.transform):
                log.info("DEM 尺寸 {} 与 DSM 尺寸 {} 不一致，执行重投影对齐", dem.shape, dsm.shape)
                try:
                    from rasterio.transform import Affine as RioAffine
                    from rasterio.warp import Resampling, reproject

                    def _rio_aff(aff_obj):
                        return None if aff_obj is None else RioAffine(aff_obj.a, aff_obj.b, aff_obj.c, aff_obj.d, aff_obj.e, aff_obj.f)

                    aligned_dem = np.full_like(dsm, np.nan, dtype="float32")
                    reproject(
                        source=dem,
                        destination=aligned_dem,
                        src_transform=_rio_aff(dem_geo.transform if dem_geo else (dsm_geo.transform if dsm_geo else None)),
                        src_crs=dem_geo.crs_wkt if dem_geo else (dsm_geo.crs_wkt if dsm_geo else None),
                        dst_transform=_rio_aff(dsm_geo.transform if dsm_geo else None),
                        dst_crs=dsm_geo.crs_wkt if dsm_geo else None,
                        resampling=Resampling.bilinear,
                    )
                    dem = aligned_dem
                except Exception as exc:
                    log.warning("重投影 DEM 失败，使用原 DEM: {}", exc)
            chm = chm_from_dsm_dem(dsm, dem)
            chm_geo = dsm_geo
            source_name = "dsm_dem"
        else:
            pixel_size_m = 0.05
            if dsm_geo is not None:
                gsd = dsm_geo.gsd_m()
                if gsd and gsd > 0:
                    pixel_size_m = gsd
            dem = estimate_ground_dem_from_dsm(dsm, pixel_size_m=pixel_size_m)
            chm = chm_from_dsm_dem(dsm, dem)
            chm_geo = dsm_geo
            source_name = "dsm_only"
    else:
        return None

    if chm is None or chm.size == 0:
        return None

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
