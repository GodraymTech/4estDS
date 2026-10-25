"""外来入侵物种（互花米草等）多尺度实例分割与 GIS 斑块分析引擎。"""
from .segmenter import (
    DEFAULT_TILE_LEVELS,
    DEFAULT_TILE_SIZES,
    InvasionPatchRecord,
    RasterMetadata,
    SegmentationArtifacts,
    SpartinaSegmenter,
    calculate_polygon_metrics,
    classify_patch_risk,
    export_invasion_patches,
    parse_tile_sizes_arg,
    read_raster_metadata,
    resolve_tile_sizes,
    wgs84_geometry,
)

__all__ = [
    "DEFAULT_TILE_LEVELS",
    "DEFAULT_TILE_SIZES",
    "InvasionPatchRecord",
    "RasterMetadata",
    "SegmentationArtifacts",
    "SpartinaSegmenter",
    "calculate_polygon_metrics",
    "classify_patch_risk",
    "export_invasion_patches",
    "parse_tile_sizes_arg",
    "read_raster_metadata",
    "resolve_tile_sizes",
    "wgs84_geometry",
]
