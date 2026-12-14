"""服务端轻量栅格快视图与 WGS84 GeoJSON 图层服务."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Optional

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.warp import transform_bounds

from ..analysis.results import read_json, result_layer_paths
from ..analysis.spatial import read_vector
from ..log import get_logger

log = get_logger("server_raster")


def _clean_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (np.floating, float)):
        if math.isnan(float(val)) or math.isinf(float(val)):
            return None
        return float(val)
    if isinstance(val, (np.integer, int)):
        return int(val)
    if pd.isna(val):
        return None
    return val


class RasterPreviewService:
    """将本地 GeoTIFF 与 GIS 矢量转化为桌面端 Leaflet 可直接渲染的轻量化数据."""

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_bounds_wgs84(self, image_path: Path) -> list[list[float]]:
        with rasterio.open(image_path) as ds:
            if ds.crs is not None:
                left, bottom, right, top = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            else:
                left, bottom, right, top = ds.bounds
            return [[round(bottom, 7), round(left, 7)], [round(top, 7), round(right, 7)]]

    def get_overlay_png(self, image_path: Path, max_dim: int = 1600) -> tuple[Path, list[list[float]]]:
        """生成透明背景 RGBA 遥感快视图 PNG（带文件指纹缓存）."""
        stat = image_path.stat()
        key_raw = f"{image_path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{max_dim}"
        digest = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:16]
        png_path = self.cache_dir / f"overlay_{digest}.png"
        bounds_path = self.cache_dir / f"overlay_{digest}.json"

        if png_path.is_file() and bounds_path.is_file():
            try:
                bounds = json.loads(bounds_path.read_text(encoding="utf-8"))
                return png_path, bounds
            except Exception:
                pass

        with rasterio.open(image_path) as ds:
            if ds.crs is not None:
                left, bottom, right, top = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            else:
                left, bottom, right, top = ds.bounds
            leaflet_bounds = [[round(bottom, 7), round(left, 7)], [round(top, 7), round(right, 7)]]

            scale = min(1.0, max_dim / max(ds.width, ds.height))
            out_w = max(64, int(round(ds.width * scale)))
            out_h = max(64, int(round(ds.height * scale)))

            bands = [1, 2, 3] if ds.count >= 3 else [1, 1, 1]
            data = ds.read(bands, out_shape=(3, out_h, out_w), resampling=Resampling.bilinear)
            mask = ds.dataset_mask(out_shape=(out_h, out_w))

            if data.dtype == np.uint16:
                rgb = (data / 256.0).clip(0, 255).astype(np.uint8)
            elif data.dtype != np.uint8:
                rgb_list = []
                for idx in range(3):
                    ch = data[idx].astype(np.float32)
                    valid_ch = ch[mask > 0]
                    if valid_ch.size > 0:
                        lo, hi = np.percentile(valid_ch, (2, 98))
                    else:
                        lo, hi = float(np.min(ch)), float(np.max(ch))
                    denom = max(float(hi - lo), 1e-5)
                    rgb_list.append(np.clip((ch - lo) / denom * 255.0, 0, 255).astype(np.uint8))
                rgb = np.stack(rgb_list, axis=0)
            else:
                rgb = data

            alpha = np.where(mask > 0, 255, 0).astype(np.uint8)
            # 若影像未设 nodata 但存在纯黑边框，仅将四通道全 0 边缘透明化
            if ds.nodata is None:
                is_zero = np.all(rgb == 0, axis=0)
                if np.mean(is_zero) > 0.02:
                    alpha = np.where(is_zero, 0, alpha)

            rgba = np.dstack((rgb[0], rgb[1], rgb[2], alpha))
            Image.fromarray(rgba, mode="RGBA").save(png_path, format="PNG", optimize=True)
            bounds_path.write_text(json.dumps(leaflet_bounds), encoding="utf-8")
            return png_path, leaflet_bounds

    def load_layer_geojson_wgs84(
        self,
        result_dir: Path,
        layer_kind: str,
        *,
        max_features: int = 15000,
    ) -> dict[str, Any]:
        """读取结果矢量并重投影为 EPSG:4326 GeoJSON."""
        if layer_kind == "extent":
            extent_file = result_dir / "analysis_extent.geojson"
            if not extent_file.is_file():
                raise FileNotFoundError("未找到有效分析范围图层")
            frame = read_vector(extent_file)
        elif layer_kind in ("trees", "invasion"):
            paths = result_layer_paths(result_dir, layer_kind)
            frames = [read_vector(path) for path in paths]
            if len(frames) == 1:
                frame = frames[0]
            else:
                base_crs = frames[0].crs
                aligned = [f.to_crs(base_crs) if f.crs != base_crs else f for f in frames]
                frame = gpd.GeoDataFrame(pd.concat(aligned, ignore_index=True), crs=base_crs)
        else:
            raise ValueError(f"不支持的图层类型: {layer_kind}")

        if frame.crs is not None:
            frame = frame.to_crs(epsg=4326)

        total_count = len(frame)
        truncated = total_count > max_features
        if truncated:
            frame = frame.iloc[:max_features].copy()

        features = []
        geom_col = frame.geometry.name
        attr_cols = [col for col in frame.columns if col != geom_col]
        for idx, row in frame.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            props = {str(col): _clean_value(row[col]) for col in attr_cols}
            features.append({
                "type": "Feature",
                "id": int(idx) if isinstance(idx, (int, np.integer)) else str(idx),
                "properties": props,
                "geometry": json.loads(gpd.GeoSeries([geom]).to_json())["features"][0]["geometry"],
            })

        return {
            "type": "FeatureCollection",
            "total_count": total_count,
            "returned_count": len(features),
            "truncated": truncated,
            "features": features,
        }

    def load_table_rows(self, result_dir: Path, layer_kind: str, limit: int = 500) -> list[dict[str, Any]]:
        """提取表格预览行（含 WGS84 质心，便于表格点击定位地图）."""
        try:
            paths = result_layer_paths(result_dir, layer_kind)
        except (ValueError, FileNotFoundError):
            return []

        frames = [read_vector(path) for path in paths]
        if not frames:
            return []
        frame = frames[0] if len(frames) == 1 else gpd.GeoDataFrame(
            pd.concat([f.to_crs(frames[0].crs) if f.crs != frames[0].crs else f for f in frames], ignore_index=True),
            crs=frames[0].crs,
        )
        if frame.crs is not None:
            frame = frame.to_crs(epsg=4326)
        frame = frame.iloc[:limit].copy()

        rows: list[dict[str, Any]] = []
        geom_col = frame.geometry.name
        attr_cols = [col for col in frame.columns if col != geom_col]
        for _, row in frame.iterrows():
            item = {str(col): _clean_value(row[col]) for col in attr_cols}
            geom = row.geometry
            if geom is not None and not geom.is_empty:
                c = geom.centroid
                item["_lng"] = round(float(c.x), 7)
                item["_lat"] = round(float(c.y), 7)
            rows.append(item)
        return rows
