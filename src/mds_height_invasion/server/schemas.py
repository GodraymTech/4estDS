"""FastAPI 请求与响应数据模型."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from ..service.presets import ProfileKey, SensitivityKey


class PreflightRequest(BaseModel):
    operation: Literal["infer", "invasion", "assess", "batch"]
    image: Optional[str] = None
    input_dir: Optional[str] = None
    file_glob: str = "*.tif"
    check_invasion: bool = False
    dsm_path: Optional[str] = None
    dem_path: Optional[str] = None
    chm_path: Optional[str] = None
    las_path: Optional[str] = None
    dsm_dir: Optional[str] = None
    dem_dir: Optional[str] = None
    chm_dir: Optional[str] = None
    las_dir: Optional[str] = None


class TaskCreateRequest(BaseModel):
    operation: Literal["infer", "invasion", "assess", "batch"]
    operator: str = Field(default="", max_length=64)
    title: Optional[str] = None
    # 单景输入
    image: Optional[str] = None
    # 批处理输入
    input_dir: Optional[str] = None
    file_glob: str = "*.tif"
    check_invasion: bool = False
    # 通用预设与高程参数
    profile: ProfileKey = "standard"
    sensitivity: SensitivityKey = "standard"
    dsm_path: Optional[str] = None
    dem_path: Optional[str] = None
    chm_path: Optional[str] = None
    las_path: Optional[str] = None
    dsm_dir: Optional[str] = None
    dem_dir: Optional[str] = None
    chm_dir: Optional[str] = None
    las_dir: Optional[str] = None
    # 局部可调参数
    tile_size: Optional[int] = Field(None, gt=0)
    conf_threshold: Optional[float] = Field(None, ge=0, le=1)
    invasion_tile_levels: Optional[int] = Field(None, ge=1, le=4)
    invasion_conf_threshold: Optional[float] = Field(None, ge=0, le=1)
    min_area_m2: Optional[float] = Field(None, ge=0)
    export_format: str = "shp"
    run_qc: bool = True


class TaskResumeRequest(BaseModel):
    mode: Literal["resume", "retry_failed"] = "resume"


class IssueItem(BaseModel):
    severity: str
    component: str
    message: str


class PreflightResponse(BaseModel):
    ok: bool
    operation: str
    image_info: Optional[dict[str, Any]] = None
    batch_preview: Optional[dict[str, Any]] = None
    issues: list[IssueItem] = Field(default_factory=list)
