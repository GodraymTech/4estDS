from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import rasterio
from rasterio.windows import Window

from ..utils.raster_io import read_raster_metadata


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
    black_ratio: float = 0.0
    coverage_area_hm2: float = 0.0
    valid_area_hm2: float = 0.0
    scan_mode: str = "sampled"
    bands: int = 0
    issues: List[ValidationIssue] = field(default_factory=list)

    def add_issue(self, severity: str, message: str, component: str = "general") -> None:
        self.issues.append(ValidationIssue(severity.upper(), message, component))
        if severity.upper() in ("ERROR", "FATAL"):
            self.is_valid = False

    def to_dict(self) -> dict:
        return asdict(self)


class SpatialDataValidator:
    @staticmethod
    def validate_raster(
        file_path: str | Path,
        max_nodata_ratio: float = 0.90,
        full: bool = False,
    ) -> ValidationReport:
        path = Path(file_path)
        if not path.exists():
            report = ValidationReport(is_valid=False, source_file=str(path))
            report.add_issue("ERROR", f"文件不存在: {path}", "io")
            return report
        try:
            meta = read_raster_metadata(path)
            report = ValidationReport(
                is_valid=True,
                source_file=str(path),
                crs_wkt=meta.crs.to_wkt(),
                width=meta.width,
                height=meta.height,
                gsd_x=meta.gsd_x_m,
                gsd_y=meta.gsd_y_m,
                nodata_value=meta.nodata,
                coverage_area_hm2=meta.coverage_area_hm2,
                scan_mode="full" if full else "sampled",
                bands=meta.count,
            )
            with rasterio.Env(GDAL_CACHEMAX=128), rasterio.open(path) as source:
                if full:
                    invalid = valid = 0
                    window_size = 2048
                    for row_off in range(0, meta.height, window_size):
                        for col_off in range(0, meta.width, window_size):
                            window = Window(
                                col_off,
                                row_off,
                                min(window_size, meta.width - col_off),
                                min(window_size, meta.height - row_off),
                            )
                            mask = source.dataset_mask(window=window)
                            count = int(np.count_nonzero(mask))
                            valid += count
                            invalid += int(mask.size - count)
                    sampled = source.read(indexes=list(range(1, min(3, source.count) + 1)), out_shape=(min(3, source.count), min(512, meta.height), min(512, meta.width)))
                else:
                    out_shape = (min(512, meta.height), min(512, meta.width))
                    mask = source.dataset_mask(out_shape=out_shape)
                    valid = int(np.count_nonzero(mask))
                    invalid = int(mask.size - valid)
                    sampled = source.read(indexes=list(range(1, min(3, source.count) + 1)), out_shape=(min(3, source.count), *out_shape))
                ratio = invalid / max(1, valid + invalid)
                report.nodata_ratio = round(ratio, 6)
                report.valid_area_hm2 = round(meta.coverage_area_hm2 * (1.0 - ratio), 6)
                report.black_ratio = round(float(np.mean(np.all(sampled == 0, axis=0))), 6)
                if ratio > max_nodata_ratio:
                    report.add_issue("WARNING", f"NoData 比例过高: {ratio:.1%}", "nodata")
                if report.black_ratio > max_nodata_ratio:
                    report.add_issue("WARNING", f"黑边/全黑像元比例过高: {report.black_ratio:.1%}", "black_pixels")
            return report
        except Exception as exc:
            report = ValidationReport(is_valid=False, source_file=str(path), scan_mode="full" if full else "sampled")
            report.add_issue("ERROR", f"遥感栅格预检失败: {exc}", "rasterio")
            return report

    @staticmethod
    def check_alignment(
        primary_path: str | Path,
        secondary_path: str | Path,
        max_gsd_diff_ratio: float = 0.50,
    ) -> Tuple[bool, List[str]]:
        first, second = Path(primary_path), Path(secondary_path)
        if not first.exists() or not second.exists():
            return False, ["待比对栅格文件不存在"]
        messages = []
        with rasterio.open(first) as left, rasterio.open(second) as right:
            if left.crs != right.crs:
                messages.append(f"空间参考系不匹配: {left.crs} vs {right.crs}")
            gsd_left = (abs(left.transform.a) + abs(left.transform.e)) / 2.0
            gsd_right = (abs(right.transform.a) + abs(right.transform.e)) / 2.0
            ratio = abs(gsd_left - gsd_right) / max(1e-9, min(gsd_left, gsd_right))
            if ratio > max_gsd_diff_ratio:
                messages.append(f"分辨率差异过大: {ratio:.1%}")
            if not left.bounds.intersects(right.bounds):
                messages.append("空间边界完全无交集重叠")
        return not messages, messages
