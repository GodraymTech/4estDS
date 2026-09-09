"""mds-HI 基础几何与栅格运算工具包."""
from .geo_calc import (
    compute_pixel_resolution,
    calculate_polygon_metrics,
    pixel_box_to_geo_polygon,
    METERS_PER_DEGREE_LAT,
)
from .raster_io import (
    RasterMetadata,
    read_raster_metadata,
    compute_exg_index,
)

__all__ = [
    "compute_pixel_resolution",
    "calculate_polygon_metrics",
    "pixel_box_to_geo_polygon",
    "METERS_PER_DEGREE_LAT",
    "RasterMetadata",
    "read_raster_metadata",
    "compute_exg_index",
]
