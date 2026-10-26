"""11 个操作场景在向导步骤中的字段元数据定义。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class FieldDef:
    name: str
    label: str
    kind: str  # "path", "dir", "text", "float", "int", "bool", "select"
    hint: str = ""
    default: Any = None
    options: list[tuple[str, str]] = field(default_factory=list)  # (显示名, 真实值)
    advanced: bool = False
    config_key: Optional[str] = None  # 对应 MhiAppConfig 键


# 基础范围/掩膜字段，多个业务流水线共享
COMMON_SCOPE_FIELDS = [
    FieldDef("aoi", "分析范围 (AOI)", "path", "限定统计与分析的多边形矢量 (GeoJSON/SHP/GPKG)", advanced=True),
    FieldDef("exclude_mask", "排除区掩膜", "path", "水体或道路等非植被需过滤区矢量", advanced=True),
    FieldDef("valid_mask", "有效观测区", "path", "已知有效观测范围矢量", advanced=True),
    FieldDef("area_crs", "统一投影坐标系", "text", "指定度量投影 (如 EPSG:4547)，留空则自适应", advanced=True),
]

SCENE_FIELDS: dict[str, list[FieldDef]] = {
    "assess": [
        FieldDef("image", "正射遥感影像", "path", "待评估的超大幅面 GeoTIFF 影像 (*.tif, *.tiff)"),
        FieldDef("export_format", "矢量导出格式", "select", "交付的地理空间数据格式", default="shp",
                 options=[("ESRI Shapefile (.shp)", "shp"), ("GeoJSON (.geojson)", "geojson")]),
        *COMMON_SCOPE_FIELDS,
    ],
    "infer": [
        FieldDef("image", "正射遥感影像", "path", "待解译的红树林正射航片 (*.tif, *.tiff)"),
        FieldDef("export_format", "矢量导出格式", "select", "单木定位与冠幅矢量格式", default="shp",
                 options=[("ESRI Shapefile (.shp)", "shp"), ("GeoJSON (.geojson)", "geojson"), ("CSV 表格 (.csv)", "csv")]),
        *COMMON_SCOPE_FIELDS,
    ],
    "invasion": [
        FieldDef("image", "正射遥感影像", "path", "待解译的滨海湿地遥感影像 (*.tif, *.tiff)"),
        FieldDef("export_format", "矢量导出格式", "select", "斑块面状矢量格式", default="shp",
                 options=[("ESRI Shapefile (.shp)", "shp"), ("GeoJSON (.geojson)", "geojson")]),
        *COMMON_SCOPE_FIELDS,
    ],
    "batch": [
        FieldDef("input_dir", "影像输入目录", "dir", "包含多景无人机 GeoTIFF 影像的文件夹"),
        FieldDef("check_invasion", "联动识别米草", "bool", "在单木解译的同时自动执行互花米草面状斑块分割", default=False),
        FieldDef("file_glob", "文件匹配规则", "text", "通配符过滤条件，默认 *.tif", default="*.tif", advanced=True),
        FieldDef("export_format", "矢量导出格式", "select", "批处理成果矢量格式", default="shp",
                 options=[("ESRI Shapefile (.shp)", "shp"), ("GeoJSON (.geojson)", "geojson")]),
        *COMMON_SCOPE_FIELDS,
    ],
    "qc": [
        FieldDef("source", "成果目录或文件", "path", "待质检的单木/米草成果文件夹或图层文件"),
        FieldDef("strict", "严格拦截模式", "bool", "将警告(WARNING)同样判定为未通过", default=False),
    ],
    "package": [
        FieldDef("source", "已质检成果目录", "path", "通过 QC 的任务 output 目录或 GIS 矢量文件夹"),
        FieldDef("create_zip", "同时压缩归档", "bool", "生成标准 ZIP 归档包", default=True),
    ],
    "summarize": [
        FieldDef("source", "成果数据来源", "path", "单木/米草成果文件夹或 GIS 矢量"),
        FieldDef("zones", "管理分区矢量", "path", "保护区/林班/行政区划边界矢量 (与网格二选一)"),
        FieldDef("grid_size_m", "规则网格边长(米)", "float", "无分区边界时生成规则网格 (如 100)", default=100.0),
    ],
    "compare": [
        FieldDef("baseline", "基期成果来源", "path", "前期监测成果目录或矢量图层 (基准)"),
        FieldDef("current", "现期成果来源", "path", "当期监测成果目录或矢量图层 (现势)"),
        FieldDef("max_distance_m", "单木匹配最大距离", "float", "判定同一植株的最大空间位移距离(米)", default=10.0, advanced=True),
        FieldDef("min_iou", "斑块匹配最小重叠率", "float", "判定斑块连通的最小 IoU", default=0.05, advanced=True),
    ],
    "evaluate": [
        FieldDef("predictions", "模型预测成果", "path", "系统解译产出的单木或米草矢量图层"),
        FieldDef("ground_truth", "人工标注真值", "path", "人工勾画复核的标准真值矢量图层"),
        FieldDef("kind", "评估对象类型", "select", "评估指标口径", default="trees",
                 options=[("单木植株 (trees)", "trees"), ("互花米草斑块 (invasion)", "invasion")]),
    ],
    "inspect": [
        FieldDef("image", "待检正射影像", "path", "待执行健康检查的 GeoTIFF 影像"),
        FieldDef("full", "全图精确扫描", "bool", "逐像素全量扫描 NoData 与黑边 (较耗时)", default=False),
    ],
    "info": [],
}
