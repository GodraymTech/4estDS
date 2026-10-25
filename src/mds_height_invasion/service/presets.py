"""操作目录、速度档位与识别灵敏度的取值表。

* 档位（速度）只改“耗时相关”的参数：窗口重叠率与米草层级数；
* 灵敏度只改“结果口径”的参数：置信度与米草最小面积；
* “标准”档 = 基础配置原值（默认即系统默认值），因此不含任何覆盖。

两张表刻意互不交叉，保证用户切换档位不会悄悄改变结果口径、影响不同期成果的可比性。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

ProfileKey = Literal["fast", "standard", "fine"]
SensitivityKey = Literal["strict", "standard", "loose"]


@dataclass(frozen=True)
class OperationSpec:
    key: str
    label: str
    summary: str
    long_running: bool = False
    tunable: bool = False
    experimental: bool = False


OPERATIONS: dict[str, OperationSpec] = {
    spec.key: spec
    for spec in (
        OperationSpec("assess", "综合评估", "对一景影像同时识别单木和互花米草，并生成评估报告", True, True),
        OperationSpec("infer", "单木识别", "识别红树单木，量化冠幅、种植密度和林冠覆盖率", True, True),
        OperationSpec("invasion", "米草识别", "识别互花米草连片斑块并统计面积与入侵率", True, True),
        OperationSpec("batch", "批量处理", "处理一个文件夹里的多景影像，支持中断后继续", True, True),
        OperationSpec("qc", "成果质检", "检查成果是否完整、几何是否有效、统计是否一致"),
        OperationSpec("package", "成果交付", "生成带校验值和数据字典的 GeoPackage 交付包"),
        OperationSpec("summarize", "分区统计", "按管理分区或规则网格汇总生态指标"),
        OperationSpec("compare", "两期对比", "比较两期成果中单木与米草的变化", experimental=True),
        OperationSpec("evaluate", "精度评估", "用人工标注评估识别精度并扫描推荐阈值", experimental=True),
        OperationSpec("inspect", "影像体检", "运行前检查坐标系、分辨率、无数据区和磁盘空间"),
        OperationSpec("info", "环境自检", "检查显卡、内存、磁盘、依赖和模型是否就绪"),
    )
}


def operation_label(key: str) -> str:
    spec = OPERATIONS.get(key)
    return spec.label if spec else key


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    description: str
    overrides: Mapping[str, Any] = field(default_factory=dict)


PROFILES: dict[str, Choice] = {
    choice.key: choice
    for choice in (
        Choice("fast", "快速", "窗口重叠少、只用单一尺度，速度最快，适合先看个大概。",
               {"detection.overlap_rate": 0.10, "invasion.overlap_rate": 0.10,
                "invasion.tile_levels": 1, "invasion.tile_sizes": None}),
        Choice("standard", "标准", "与系统默认设置一致（推荐）。"),
        Choice("fine", "精细", "窗口重叠更多、增加多尺度上下文，耗时更长，细节更完整。",
               {"detection.overlap_rate": 0.30, "invasion.overlap_rate": 0.25,
                "invasion.tile_levels": 3, "invasion.tile_sizes": None}),
    )
}

SENSITIVITIES: dict[str, Choice] = {
    choice.key: choice
    for choice in (
        Choice("strict", "严格", "只保留把握较大的结果：漏检可能增多，误检减少。",
               {"detection.conf_threshold": 0.35, "invasion.conf_threshold": 0.40,
                "invasion.min_patch_area_m2": 20.0}),
        Choice("standard", "标准", "与系统默认设置一致（推荐）。"),
        Choice("loose", "宽松", "尽量多找：误检可能增多，建议配合人工复核。",
               {"detection.conf_threshold": 0.15, "invasion.conf_threshold": 0.20,
                "invasion.min_patch_area_m2": 5.0}),
    )
}

# 档位只允许触碰的配置键 / 灵敏度只允许触碰的配置键（测试据此校验两张表互不交叉）
PROFILE_KEYS = frozenset({
    "detection.overlap_rate", "invasion.overlap_rate", "invasion.tile_levels", "invasion.tile_sizes",
})
SENSITIVITY_KEYS = frozenset({
    "detection.conf_threshold", "invasion.conf_threshold", "invasion.min_patch_area_m2",
})
