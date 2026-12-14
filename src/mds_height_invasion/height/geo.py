"""高程栅格与点云空间仿射配准工具."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Optional

from ..log import get_logger

log = get_logger("height_geo")

_M_PER_DEG_LAT = 111320.0
_EPSG_LINEAR_UNIT_M = {9001: 1.0, 9002: 0.3048, 9003: 0.3048006096012192}
_WORLD_SUFFIXES = (".tfw", ".tifw", ".wld", ".tiffw")


@dataclass(frozen=True)
class Affine:
    """仿射变换: x = a*col + b*row + c ; y = d*col + e*row + f."""

    a: float
    b: float
    c: float
    d: float
    e: float
    f: float

    def pixel_area(self) -> float:
        return abs(self.a * self.e - self.b * self.d)

    def pixel_size_x(self) -> float:
        return math.hypot(self.a, self.d)

    def pixel_size_y(self) -> float:
        return math.hypot(self.b, self.e)

    def pixel_to_world(self, col: float, row: float) -> tuple[float, float]:
        x = self.a * col + self.b * row + self.c
        y = self.d * col + self.e * row + self.f
        return (x, y)

    def world_to_pixel(self, x: float, y: float) -> tuple[float, float]:
        det = self.a * self.e - self.b * self.d
        if abs(det) < 1e-18:
            raise ValueError("仿射矩阵不可逆 (det≈0)，无法反解像素坐标")
        dx = x - self.c
        dy = y - self.f
        col = (self.e * dx - self.b * dy) / det
        row = (-self.d * dx + self.a * dy) / det
        return (col, row)

    @classmethod
    def from_world_file(cls, lines) -> "Affine":
        vals = [float(x) for x in lines if str(x).strip() != ""]
        if len(vals) < 6:
            raise ValueError(f"世界文件需 6 个数值, 实得 {len(vals)}")
        a_val, d_val, b_val, e_val, c_val, f_val = vals[:6]
        return cls(a=a_val, b=b_val, c=c_val, d=d_val, e=e_val, f=f_val)

    @classmethod
    def from_pixel_scale(cls, sx: float, sy: float, ox: float = 0.0, oy: float = 0.0) -> "Affine":
        return cls(a=abs(sx), b=0.0, c=ox, d=0.0, e=-abs(sy), f=oy)

    @classmethod
    def from_rasterio(cls, transform) -> "Affine":
        return cls(
            a=float(transform.a),
            b=float(transform.b),
            c=float(transform.c),
            d=float(transform.d),
            e=float(transform.e),
            f=float(transform.f),
        )


@dataclass(frozen=True)
class GeoInfo:
    """仿射变换与坐标系语义，用于计算真实米制尺度与跨源对齐."""

    transform: Affine
    crs_kind: str = "unknown"  # projected | geographic | unknown
    linear_unit_m: float = 1.0
    origin_lat: Optional[float] = None
    source: str = "unknown"
    crs_epsg: Optional[int] = None
    crs_wkt: Optional[str] = None

    def pixel_area_m2(self) -> Optional[float]:
        dx = abs(self.transform.a)
        dy = abs(self.transform.e)
        pixel_sz = math.sqrt(dx * dy)

        if self.crs_kind == "geographic":
            if self.origin_lat is None:
                return None
            if -90.0 <= self.origin_lat <= 90.0 and pixel_sz < 0.5:
                m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(self.origin_lat))
                return (dx * m_per_deg_lon) * (dy * _M_PER_DEG_LAT)
        else:
            if pixel_sz < 0.005 and self.origin_lat is not None and -90.0 <= self.origin_lat <= 90.0:
                m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(self.origin_lat))
                return (dx * m_per_deg_lon) * (dy * _M_PER_DEG_LAT)

        return self.transform.pixel_area() * (self.linear_unit_m ** 2)

    def gsd_m(self) -> Optional[float]:
        pa = self.pixel_area_m2()
        if pa is None or pa <= 0:
            return None
        return math.sqrt(pa)


def _find_sidecar(image_path: str, suffixes: tuple[str, ...]) -> Optional[str]:
    base, _ = os.path.splitext(image_path)
    for suf in suffixes:
        cand = base + suf
        if os.path.isfile(cand):
            return cand
    return None


def _parse_prj(text: str) -> tuple[str, float]:
    up = text.upper()
    if "PROJCS" in up or "PROJCRS" in up:
        kind = "projected"
    elif "GEOGCS" in up or "GEOGCRS" in up:
        return "geographic", 1.0
    else:
        return "unknown", 1.0
    unit_m = 1.0
    idx = up.rfind("UNIT[")
    if idx >= 0:
        seg = text[idx + 5 :]
        try:
            parts = seg.split(",")
            factor = float(parts[1].split("]")[0].strip())
            if factor > 0:
                unit_m = factor
        except (IndexError, ValueError):
            pass
    return kind, unit_m


def _geo_from_sidecar(image_path: str) -> Optional[GeoInfo]:
    world = _find_sidecar(image_path, _WORLD_SUFFIXES)
    if world is None:
        return None
    try:
        with open(world, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        aff = Affine.from_world_file(lines)
    except (OSError, ValueError) as exc:
        log.warning("世界文件解析失败 {}: {}", world, exc)
        return None

    crs_kind, unit_m, origin_lat, crs_wkt = "unknown", 1.0, None, None
    prj = _find_sidecar(image_path, (".prj",))
    if prj is not None:
        try:
            with open(prj, encoding="utf-8") as fh:
                crs_wkt = fh.read().strip()
                crs_kind, unit_m = _parse_prj(crs_wkt)
        except OSError:
            pass
    if crs_kind == "unknown":
        crs_kind = "geographic" if aff.pixel_size_x() < 0.01 else "projected"
    if crs_kind == "geographic":
        origin_lat = aff.f
    return GeoInfo(
        transform=aff,
        crs_kind=crs_kind,
        linear_unit_m=unit_m,
        origin_lat=origin_lat,
        source="world_file",
        crs_wkt=crs_wkt,
    )


def _geo_from_rasterio(transform, crs) -> Optional[GeoInfo]:
    if transform is None:
        return None
    try:
        aff = Affine.from_rasterio(transform)
    except (AttributeError, TypeError, ValueError):
        return None
    crs_kind, unit_m, origin_lat = "unknown", 1.0, None
    crs_epsg = None
    crs_wkt = None
    if crs is not None:
        try:
            if hasattr(crs, "to_epsg"):
                crs_epsg = crs.to_epsg()
            if hasattr(crs, "to_wkt"):
                crs_wkt = crs.to_wkt()
            if getattr(crs, "is_geographic", False):
                crs_kind, origin_lat = "geographic", aff.f
            else:
                crs_kind = "projected"
                lu = getattr(crs, "linear_units", None)
                if isinstance(lu, str) and lu.lower() in ("foot", "us-ft", "ft"):
                    unit_m = 0.3048
        except Exception:
            pass
    return GeoInfo(
        transform=aff,
        crs_kind=crs_kind,
        linear_unit_m=unit_m,
        origin_lat=origin_lat,
        source="rasterio",
        crs_epsg=crs_epsg,
        crs_wkt=crs_wkt,
    )


def resolve_geo(
    image_path: Optional[str],
    *,
    transform=None,
    crs=None,
) -> Optional[GeoInfo]:
    """依次尝试传入仿射/CRS -> rasterio -> sidecar 世界文件."""
    info = _geo_from_rasterio(transform, crs)
    if info is None and image_path and os.path.isfile(image_path):
        try:
            import rasterio

            with rasterio.open(image_path) as ds:
                info = _geo_from_rasterio(ds.transform, ds.crs)
        except Exception:
            pass
    if info is None and image_path and os.path.isfile(image_path):
        info = _geo_from_sidecar(image_path)
    return info
