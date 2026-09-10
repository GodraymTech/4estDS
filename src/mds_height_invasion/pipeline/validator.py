from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine

from ..log import get_logger

log = get_logger("spatial_validator")


@dataclass
class ValidationIssue:
    severity: str
    message: str
    component: str


@dataclass
class ValidationReport:
    is_valid: bool
    source_file: str
    crs_wkt: Optional[str] = None
    width: int = 0
    height: int = 0
    gsd_x: float = 0.0
    gsd_y: float = 0.0
    nodata_value: Optional[float] = None
    nodata_ratio: float = 0.0
    issues: List[ValidationIssue] = field(default_factory=list)

    def add_issue(self, severity: str, message: str, component: str = "general") -> None:
        self.issues.append(ValidationIssue(severity=severity, message=message, component=component))
        if severity.upper() in ("ERROR", "FATAL"):
            self.is_valid = False


class SpatialDataValidator:

    @staticmethod
    def validate_raster(file_path: str | Path, max_nodata_ratio: float = 0.90) -> ValidationReport:
        p = Path(file_path)
        if not p.exists():
            rep = ValidationReport(is_valid=False, source_file=str(p))
            rep.add_issue("ERROR", f"文件不存在: {p}", "io")
            return rep

        try:
            with rasterio.open(p) as src:
                w, h = src.width, src.height
                crs = src.crs
                transform = src.transform
                nodata = src.nodata
                count = src.count

                gsd_x = abs(transform.a)
                gsd_y = abs(transform.e)

                rep = ValidationReport(
                    is_valid=True,
                    source_file=str(p),
                    crs_wkt=crs.to_wkt() if crs else None,
                    width=w,
                    height=h,
                    gsd_x=gsd_x,
                    gsd_y=gsd_y,
                    nodata_value=nodata,
                )

                if crs is None:
                    rep.add_issue("WARNING", "栅格数据未定义坐标参考系统 (CRS=None)", "crs")

                if count < 1:
                    rep.add_issue("ERROR", "栅格通道数为 0", "bands")

                first_band = src.read(1, out_shape=(min(h, 512), min(w, 512)))
                if nodata is not None:
                    nodata_cnt = np.count_nonzero(np.isclose(first_band, nodata) | np.isnan(first_band))
                else:
                    nodata_cnt = np.count_nonzero(np.isclose(first_band, 0))

                ratio = float(nodata_cnt) / float(first_band.size)
                rep.nodata_ratio = round(ratio, 4)

                if ratio > max_nodata_ratio:
                    rep.add_issue("WARNING", f"影像背景黑边/NoData 比例过高: {ratio*100:.1f}%", "nodata")

                return rep

        except Exception as e:
            rep = ValidationReport(is_valid=False, source_file=str(p))
            rep.add_issue("ERROR", f"打开遥感栅格失败: {e}", "rasterio")
            return rep

    @staticmethod
    def check_alignment(
        primary_path: str | Path,
        secondary_path: str | Path,
        max_gsd_diff_ratio: float = 0.50,
    ) -> Tuple[bool, List[str]]:
        p1 = Path(primary_path)
        p2 = Path(secondary_path)
        messages: List[str] = []

        if not p1.exists() or not p2.exists():
            return False, ["待比对栅格文件不存在"]

        with rasterio.open(p1) as r1, rasterio.open(p2) as r2:
            if r1.crs != r2.crs:
                messages.append(f"空间参考系不匹配: {r1.crs} vs {r2.crs}")

            gsd1 = (abs(r1.transform.a) + abs(r1.transform.e)) / 2.0
            gsd2 = (abs(r2.transform.a) + abs(r2.transform.e)) / 2.0
            ratio = abs(gsd1 - gsd2) / max(1e-6, min(gsd1, gsd2))
            if ratio > max_gsd_diff_ratio:
                messages.append(f"分辨率差异过大: GSD1={gsd1:.4f}m, GSD2={gsd2:.4f}m (差异 {ratio*100:.1f}%)")

            b1 = r1.bounds
            b2 = r2.bounds
            inter_minx = max(b1.left, b2.left)
            inter_miny = max(b1.bottom, b2.bottom)
            inter_maxx = min(b1.right, b2.right)
            inter_maxy = min(b1.top, b2.top)

            if inter_minx >= inter_maxx or inter_miny >= inter_maxy:
                messages.append("空间边界完全无交集重叠")
                return False, messages

        aligned = len(messages) == 0
        return aligned, messages
