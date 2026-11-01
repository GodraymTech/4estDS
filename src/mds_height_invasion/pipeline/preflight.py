"""影像、模型与作业资源的统一预检 API。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .validator import SpatialDataValidator, ValidationReport


def inspect_image(
    image_path: str | Path,
    *,
    weights_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    full: bool = False,
    max_nodata_ratio: float = 0.90,
) -> ValidationReport:
    report = SpatialDataValidator.validate_raster(image_path, max_nodata_ratio=max_nodata_ratio, full=full)
    if weights_path and not Path(weights_path).is_file():
        report.add_issue("ERROR", f"模型权重不存在: {weights_path}", "model")
    if output_dir:
        output = Path(output_dir)
        try:
            output.mkdir(parents=True, exist_ok=True)
            if not os.access(output, os.W_OK):
                report.add_issue("ERROR", f"输出目录不可写: {output}", "io")
            image_size = Path(image_path).stat().st_size if Path(image_path).exists() else 0
            free = shutil.disk_usage(output).free
            if free < image_size * 2:
                report.add_issue("ERROR", "输出磁盘剩余空间不足影像大小的两倍", "disk")
            elif free < image_size * 5:
                report.add_issue("WARNING", "输出磁盘余量偏低，建议至少保留影像大小的五倍", "disk")
        except OSError as exc:
            report.add_issue("ERROR", f"输出目录检查失败: {exc}", "io")
    return report
