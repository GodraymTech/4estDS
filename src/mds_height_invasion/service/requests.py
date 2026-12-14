"""各操作的请求模型：service 层（官方 SDK 入口）的输入契约。

设计要点：

* 一个操作一个 pydantic 模型，字段名与流水线函数的参数名保持一致；
* 只做“类型 / 取值范围 / 互斥”校验，不检查文件是否存在（存在性交给预检，
  这样 CLI 的原有报错行为不变）；
* ``config_overrides()`` 把显式给出的算法参数翻译成配置键，统一由
  ``tuning.build_effective_config`` 合成“生效配置”；
* 本模块不导入 torch / rasterio / geopandas，TUI 进程可以放心导入。
"""
from __future__ import annotations

from typing import Any, ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..scales import resolve_tile_sizes
from .presets import ProfileKey, SensitivityKey

SCALE_EXCLUSIVE_MESSAGE = "--tile-levels、--tile-sizes、--tile-size 三者只能指定一个"


def _compact(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _check_scales(levels: Optional[int], sizes: Optional[list[int]], size: Optional[int]) -> None:
    """互斥校验 + 复用分割器同一套取值校验与报错文案。"""
    if sum(value is not None for value in (levels, sizes, size)) > 1:
        raise ValueError(SCALE_EXCLUSIVE_MESSAGE)
    resolve_tile_sizes(tile_levels=levels, tile_sizes=sizes, tile_size=size)


def _scale_overrides(prefix: str, levels: Optional[int], sizes: Optional[list[int]],
                     size: Optional[int]) -> dict[str, Any]:
    if sizes is not None:
        return {f"{prefix}.tile_sizes": list(sizes)}
    if size is not None:
        return {f"{prefix}.tile_sizes": [size]}
    if levels is not None:
        return {f"{prefix}.tile_levels": levels, f"{prefix}.tile_sizes": None}
    return {}


class BaseRequest(BaseModel):
    """所有请求的公共基类。"""

    model_config = ConfigDict(extra="forbid")
    operation: ClassVar[str] = ""

    OVERRIDE_FIELDS: ClassVar[tuple[str, ...]] = ()

    config_file: Optional[str] = Field(None, description="外部 YAML 配置文件")
    model_dir: Optional[str] = Field(None, description="相对路径权重的查找目录；为空则保持配置原值")

    def frozen_with_config(self, config_path: str) -> "BaseRequest":
        """生效配置落盘后，改用 ``config_file`` 引用它，并清空已并入配置的字段。

        这样任务目录里的 ``request.json`` + ``config.yaml`` 就是完整、可复现的运行说明，
        等效命令也只需 ``-c config.yaml``。
        """
        update: dict[str, Any] = {name: None for name in self.OVERRIDE_FIELDS}
        update["config_file"] = config_path
        update["model_dir"] = None
        for name in ("profile", "sensitivity"):
            if name in type(self).model_fields:
                update[name] = None
        return self.model_copy(update=update)

    def config_overrides(self) -> dict[str, Any]:
        """显式给出的算法参数 → ``{"detection.conf_threshold": 0.3, ...}``。"""
        return {}

    def path_fields(self) -> dict[str, tuple[str, str]]:
        """需要预检存在性的路径字段：``{字段名: (类型, 中文名)}``。

        类型取值：file / dir / vector / source / weights / outdir。
        """
        return {}

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


class ScopeMixin(BaseModel):
    """分析范围与面积口径。"""

    aoi: Optional[str] = Field(None, description="分析范围矢量")
    exclude_mask: Optional[str] = Field(None, description="排除区矢量")
    valid_mask: Optional[str] = Field(None, description="有效观测区矢量")
    area_crs: Optional[str] = Field(None, description="面积/距离统一投影坐标系，如 EPSG:4547")


class TuningMixin(BaseModel):
    """速度档位与识别灵敏度；为空表示不套用预设（CLI 语义）。"""

    profile: Optional[ProfileKey] = None
    sensitivity: Optional[SensitivityKey] = None


def _scope_paths(request: "ScopeMixin") -> dict[str, tuple[str, str]]:
    fields: dict[str, tuple[str, str]] = {}
    for name, label in (("aoi", "分析范围"), ("exclude_mask", "排除区"), ("valid_mask", "有效观测区")):
        if getattr(request, name):
            fields[name] = ("vector", label)
    return fields


class ElevationMixin(BaseModel):
    """可选高程数据（用于单木株高与冠体三维体积计算）。"""

    dsm_path: Optional[str] = Field(None, description="数字表面模型 DSM 栅格")
    dem_path: Optional[str] = Field(None, description="数字高程模型 DEM 栅格（需配合 DSM）")
    chm_path: Optional[str] = Field(None, description="现成冠层高度模型 CHM 栅格")
    las_path: Optional[str] = Field(None, description="激光雷达点云 LAS/LAZ")

    @model_validator(mode="after")
    def _validate_elevation(self):
        if self.dem_path and not self.dsm_path:
            raise ValueError("指定 DEM 时必须同时指定 DSM 文件")
        return self


def _elevation_paths(request: "ElevationMixin") -> dict[str, tuple[str, str]]:
    fields: dict[str, tuple[str, str]] = {}
    for name, label in (
        ("dsm_path", "DSM 栅格"),
        ("dem_path", "DEM 栅格"),
        ("chm_path", "CHM 栅格"),
        ("las_path", "LAS/LAZ 点云"),
    ):
        if getattr(request, name):
            fields[name] = ("file", label)
    return fields


class InspectRequest(BaseRequest, ElevationMixin):
    operation: ClassVar[str] = "inspect"
    image: str
    output: Optional[str] = None
    weights: Optional[str] = None
    full: bool = False
    max_nodata: float = Field(0.90, ge=0, le=1)
    strict: bool = False

    def path_fields(self):
        fields = {"image": ("file", "影像"), **_elevation_paths(self)}
        if self.weights:
            fields["weights"] = ("weights", "模型权重")
        return fields


class InferRequest(BaseRequest, ScopeMixin, TuningMixin, ElevationMixin):
    operation: ClassVar[str] = "infer"
    OVERRIDE_FIELDS: ClassVar[tuple[str, ...]] = (
        "weights", "conf_threshold", "iou_threshold", "tile_size", "overlap_rate",
    )
    image: str
    output: str = "outputs/infer"
    weights: Optional[str] = None
    conf_threshold: Optional[float] = Field(None, ge=0, le=1)
    iou_threshold: Optional[float] = Field(None, ge=0, le=1)
    tile_size: Optional[int] = Field(None, gt=0)
    overlap_rate: Optional[float] = Field(None, ge=0, lt=1)
    export_format: str = "shp"
    run_qc: bool = True

    def config_overrides(self):
        return _compact({
            "detection.weights": self.weights,
            "detection.conf_threshold": self.conf_threshold,
            "detection.iou_threshold": self.iou_threshold,
            "detection.tile_size": self.tile_size,
            "detection.overlap_rate": self.overlap_rate,
        })

    def path_fields(self):
        fields = {
            "image": ("file", "影像"),
            "output": ("outdir", "输出位置"),
            **_scope_paths(self),
            **_elevation_paths(self),
        }
        if self.weights:
            fields["weights"] = ("weights", "单木模型权重")
        return fields


class InvasionRequest(BaseRequest, ScopeMixin, TuningMixin):
    operation: ClassVar[str] = "invasion"
    OVERRIDE_FIELDS: ClassVar[tuple[str, ...]] = (
        "weights", "min_area_m2", "conf_threshold", "tile_levels", "tile_sizes", "tile_size",
        "model_input_size", "overlap_rate",
    )
    image: str
    output: str = "outputs/invasion"
    weights: Optional[str] = None
    min_area_m2: Optional[float] = Field(None, ge=0)
    conf_threshold: Optional[float] = Field(None, ge=0, le=1)
    tile_levels: Optional[int] = None
    tile_sizes: Optional[list[int]] = None
    tile_size: Optional[int] = None
    model_input_size: Optional[int] = Field(None, gt=0)
    overlap_rate: Optional[float] = Field(None, ge=0, lt=1)
    export_format: str = "shp"
    run_qc: bool = True

    @model_validator(mode="after")
    def _validate_scales(self):
        _check_scales(self.tile_levels, self.tile_sizes, self.tile_size)
        return self

    def config_overrides(self):
        overrides = _compact({
            "invasion.weights": self.weights,
            "invasion.min_patch_area_m2": self.min_area_m2,
            "invasion.conf_threshold": self.conf_threshold,
            "invasion.model_input_size": self.model_input_size,
            "invasion.overlap_rate": self.overlap_rate,
        })
        overrides.update(_scale_overrides("invasion", self.tile_levels, self.tile_sizes, self.tile_size))
        return overrides

    def path_fields(self):
        fields = {"image": ("file", "影像"), "output": ("outdir", "输出位置"), **_scope_paths(self)}
        if self.weights:
            fields["weights"] = ("weights", "米草模型权重")
        return fields


class AssessRequest(BaseRequest, ScopeMixin, TuningMixin, ElevationMixin):
    operation: ClassVar[str] = "assess"
    OVERRIDE_FIELDS: ClassVar[tuple[str, ...]] = (
        "weights", "invasion_weights", "tile_size", "invasion_tile_size", "invasion_tile_levels",
        "invasion_tile_sizes", "invasion_model_input_size", "invasion_overlap_rate",
    )
    image: str
    output: str = "outputs/assessment"
    weights: Optional[str] = None
    invasion_weights: Optional[str] = None
    tile_size: Optional[int] = Field(None, gt=0)
    invasion_tile_size: Optional[int] = None
    invasion_tile_levels: Optional[int] = None
    invasion_tile_sizes: Optional[list[int]] = None
    invasion_model_input_size: Optional[int] = Field(None, gt=0)
    invasion_overlap_rate: Optional[float] = Field(None, ge=0, lt=1)
    export_format: str = "shp"
    run_qc: bool = True

    @model_validator(mode="after")
    def _validate_scales(self):
        _check_scales(self.invasion_tile_levels, self.invasion_tile_sizes, self.invasion_tile_size)
        return self

    def config_overrides(self):
        overrides = _compact({
            "detection.weights": self.weights,
            "detection.tile_size": self.tile_size,
            "invasion.weights": self.invasion_weights,
            "invasion.model_input_size": self.invasion_model_input_size,
            "invasion.overlap_rate": self.invasion_overlap_rate,
        })
        overrides.update(_scale_overrides(
            "invasion", self.invasion_tile_levels, self.invasion_tile_sizes, self.invasion_tile_size,
        ))
        return overrides

    def path_fields(self):
        fields = {
            "image": ("file", "影像"),
            "output": ("outdir", "输出位置"),
            **_scope_paths(self),
            **_elevation_paths(self),
        }
        if self.weights:
            fields["weights"] = ("weights", "单木模型权重")
        if self.invasion_weights:
            fields["invasion_weights"] = ("weights", "米草模型权重")
        return fields


class BatchRequest(BaseRequest, ScopeMixin, TuningMixin):
    operation: ClassVar[str] = "batch"
    OVERRIDE_FIELDS: ClassVar[tuple[str, ...]] = (
        "invasion_weights", "invasion_tile_size", "invasion_tile_levels", "invasion_tile_sizes",
        "invasion_model_input_size", "invasion_overlap_rate",
    )
    input_dir: str
    output: str = "outputs/batch_run"
    dsm_dir: Optional[str] = None
    dem_dir: Optional[str] = None
    chm_dir: Optional[str] = None
    las_dir: Optional[str] = None
    check_invasion: bool = False
    invasion_weights: Optional[str] = None
    invasion_tile_size: Optional[int] = None
    invasion_tile_levels: Optional[int] = None
    invasion_tile_sizes: Optional[list[int]] = None
    invasion_model_input_size: Optional[int] = Field(None, gt=0)
    invasion_overlap_rate: Optional[float] = Field(None, ge=0, lt=1)
    file_glob: str = "*.tif"
    generate_report: bool = True
    export_format: str = "shp"
    resume: bool = False
    retry_failed: bool = False
    force: bool = False
    run_qc: bool = True

    @model_validator(mode="after")
    def _validate_scales(self):
        _check_scales(self.invasion_tile_levels, self.invasion_tile_sizes, self.invasion_tile_size)
        if self.dem_dir and not self.dsm_dir:
            raise ValueError("指定 DEM 目录时必须同时指定 DSM 目录")
        return self

    def config_overrides(self):
        overrides = _compact({
            "invasion.weights": self.invasion_weights,
            "invasion.model_input_size": self.invasion_model_input_size,
            "invasion.overlap_rate": self.invasion_overlap_rate,
        })
        overrides.update(_scale_overrides(
            "invasion", self.invasion_tile_levels, self.invasion_tile_sizes, self.invasion_tile_size,
        ))
        return overrides

    def path_fields(self):
        fields = {"input_dir": ("dir", "影像文件夹"), "output": ("outdir", "输出位置"), **_scope_paths(self)}
        for name, label in (
            ("dsm_dir", "DSM 文件夹"),
            ("dem_dir", "DEM 文件夹"),
            ("chm_dir", "CHM 文件夹"),
            ("las_dir", "LAS/LAZ 文件夹"),
        ):
            if getattr(self, name):
                fields[name] = ("dir", label)
        if self.invasion_weights:
            fields["invasion_weights"] = ("weights", "米草模型权重")
        return fields


class CompareRequest(BaseRequest):
    operation: ClassVar[str] = "compare"
    baseline: str
    current: str
    output: str = "outputs/comparison"
    max_distance_m: float = Field(10.0, gt=0)
    min_iou: float = Field(0.05, ge=0, le=1)
    area_tolerance_m2: float = Field(1.0, ge=0)
    area_crs: Optional[str] = None

    def path_fields(self):
        return {"baseline": ("source", "基期成果"), "current": ("source", "现期成果"), "output": ("outdir", "输出位置")}


class SummarizeRequest(BaseRequest):
    operation: ClassVar[str] = "summarize"
    source: str
    output: str = "outputs/summary"
    zones: Optional[str] = None
    zone_id_field: Optional[str] = None
    grid_size_m: Optional[float] = Field(None, gt=0)
    area_crs: Optional[str] = None

    def path_fields(self):
        fields = {"source": ("source", "成果来源"), "output": ("outdir", "输出位置")}
        if self.zones:
            fields["zones"] = ("vector", "分区矢量")
        return fields


class QcRequest(BaseRequest):
    operation: ClassVar[str] = "qc"
    source: str
    output: Optional[str] = None
    confidence_threshold: float = Field(0.25, ge=0, le=1)
    max_tree_area_m2: float = Field(10000.0, gt=0)
    full: bool = True
    strict: bool = False

    def path_fields(self):
        fields = {"source": ("source", "成果来源")}
        if self.output:
            fields["output"] = ("outdir", "报告位置")
        return fields


class EvaluateRequest(BaseRequest):
    operation: ClassVar[str] = "evaluate"
    predictions: str
    ground_truth: str
    output: str = "outputs/evaluation"
    kind: str = "trees"
    confidence_threshold: float = Field(0.0, ge=0, le=1)
    min_area_m2: float = Field(0.0, ge=0)
    max_distance_m: float = Field(10.0, gt=0)
    min_iou: float = Field(0.05, ge=0, le=1)
    confidence_sweep: Optional[list[float]] = None
    min_area_sweep: Optional[list[float]] = None
    area_crs: Optional[str] = None
    min_precision: Optional[float] = Field(None, ge=0, le=1)
    min_recall: Optional[float] = Field(None, ge=0, le=1)
    min_f1: Optional[float] = Field(None, ge=0, le=1)

    def path_fields(self):
        return {
            "predictions": ("source", "识别成果"),
            "ground_truth": ("vector", "人工标注"),
            "output": ("outdir", "输出位置"),
        }


class PackageRequest(BaseRequest):
    operation: ClassVar[str] = "package"
    source: str
    output: str = "outputs/package"
    create_zip: bool = False
    run_quality_checks: bool = True

    def path_fields(self):
        return {"source": ("source", "成果来源"), "output": ("outdir", "输出位置")}


class InfoRequest(BaseRequest):
    operation: ClassVar[str] = "info"
    workspace: Optional[str] = Field(None, description="用于统计磁盘余量的目录")


REQUEST_TYPES: dict[str, type[BaseRequest]] = {
    cls.operation: cls
    for cls in (
        InspectRequest, InferRequest, InvasionRequest, AssessRequest, BatchRequest,
        CompareRequest, SummarizeRequest, QcRequest, EvaluateRequest, PackageRequest, InfoRequest,
    )
}


def parse_request(operation: str, data: dict[str, Any]) -> BaseRequest:
    """按操作名把 JSON 字典还原成请求模型。"""
    try:
        request_type = REQUEST_TYPES[operation]
    except KeyError:
        raise ValueError(f"未知操作: {operation}") from None
    return request_type.model_validate(data)


def request_error_message(exc: ValidationError) -> str:
    """从 pydantic 的 ValidationError 里取出面向用户的原始报错文案。"""
    errors = exc.errors()
    if not errors:
        return str(exc)
    first = errors[0]
    original = (first.get("ctx") or {}).get("error")
    if isinstance(original, Exception):
        return str(original)
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", "参数不合法")
    return f"{location}: {message}" if location else message
