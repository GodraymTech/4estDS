"""API 请求/响应模型。

与 contracts.py 的域 DTO 分开：这里是 *传输层* 形状(HTTP 边界)，避免把 Web 关心
泄露到域模型(SOLID: 关注分离)。推理请求复用 contracts.InferenceRequest 的子集字段。
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field

from ..contracts import ExportFormat, JobStatus


class UploadResponse(BaseModel):
    key: str = Field(..., description="存储对象 key，提交推理时回传")
    filename: str
    size: int


class BatchInferItem(BaseModel):
    """作业队列中的**一个影像条目**：一张影像 + 它自己完整的一套参数。

    ``image_key`` 来自 /uploads；``input_path`` 是后端/Worker 可访问的本地文件路径。
    二者二选一，路由层负责校验存在性。目录在提交时展开为多条具体文件条目，
    后端只接受具体文件，以保证每张影像的参数都保持纯粹独立。
    """

    image_key: Optional[str] = Field(None, description="已上传影像的存储 key")
    input_path: Optional[str] = Field(None, description="本地影像文件路径")
    arch: Optional[str] = None
    task_type: Optional[str] = Field("fast", description="任务类型: fast (红树速检) | fine (树种精检) | invasion (入侵检测)")
    phase_id: Optional[str] = Field(None, description="地块时相 YYYYMMDD")
    tract_id: Optional[str] = None
    tile_size: Optional[int] = Field(None, ge=1)
    tile_levels: Optional[int] = Field(None, ge=1, le=4, description="多尺度分割层数 1~4 (默认 3)")
    tile_sizes: Optional[str] = Field(None, description="自定义切片尺度列表 (逗号分隔，如 2048,4096,8192)")
    overlap_rate: Optional[float] = Field(None, ge=0.0, le=0.5)
    min_area_m2: Optional[float] = Field(None, ge=0.0, description="最小有效图斑面积 (m²)")
    invasion_species: Optional[str] = Field(None, description="入侵种物种标识")
    conf_threshold: Optional[float] = Field(None, ge=0.0, le=1.0, description="置信度阈值")
    model_input_size: Optional[int] = Field(None, ge=64, description="模型输入尺寸 (像素)")
    dsm: Optional[str] = None
    dem: Optional[str] = None
    las: Optional[str] = None
    export_fmt: Optional[ExportFormat] = None
    tiff_id: Optional[str] = Field(None, description="绑定的 TIFF 资产 ID (可选)")


class BatchInferSubmit(BaseModel):
    """提交推理作业的唯一请求体：按顺序串行执行的推理条目列表。

    单图直接推理即 ``len(items) == 1``，与批量共用同一条服务端路径。
    """

    items: list[BatchInferItem] = Field(..., min_length=1, description="推理条目列表")


class InputInspectRequest(BaseModel):
    input_path: str = Field(..., description="本地影像文件或目录路径")


class InputInspectImage(BaseModel):
    path: str
    stem: str
    width: Optional[int] = None
    height: Optional[int] = None
    crs_epsg: Optional[int] = None
    phase_id: Optional[str] = None
    phase_source: Optional[str] = None


class InputInspectOut(BaseModel):
    input_path: str
    normalized_path: str
    input_kind: str
    image_count: int
    suggested_tract_id: Optional[str] = None
    suggested_phase_id: Optional[str] = None
    images: list[InputInspectImage] = Field(default_factory=list)


class JobRef(BaseModel):
    job_id: str = Field(..., description="作业标识(即 run_id)")
    status: JobStatus


class JobLogsOut(BaseModel):
    job_id: str
    cursor: int = 0
    lines: list[str] = Field(default_factory=list)
    available: bool = False


class JobStatusOut(BaseModel):
    job_id: str
    status: JobStatus
    tract_id: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_s: Optional[float] = None
    error: Optional[str] = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class JobHistoryItem(BaseModel):
    run_id: str
    task_type: str
    status: JobStatus
    model_arch: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_s: Optional[float] = None
    input_path: Optional[str] = None
    tract_id: Optional[str] = None
    phase_id: Optional[str] = None
    tiff_id: Optional[str] = None
    geo_area: Optional[float] = None
    area_unit: Optional[str] = None
    observation_count: int = 0
    invasion_patch_count: int = 0
    invasion_area_hm2: float = 0.0
    error: Optional[str] = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class CancelJobOut(BaseModel):
    job_id: str
    status: JobStatus
    message: str


class CancelAllJobsOut(BaseModel):
    cancelled: int = Field(0, description="已发出终止信号的运行中/排队中作业数")
    finalized: int = Field(0, description="因 worker 即将停机而由 API 直接写入终态的作业数")
    purged_queues: list[str] = Field(default_factory=list)
    message: str


class WorkerStopOut(CancelAllJobsOut):
    worker_pids: list[int] = Field(default_factory=list)
    worker_found: bool = False


class ArtifactNode(BaseModel):
    key: str
    name: str
    path: str
    type: str
    size: Optional[int] = None
    previewable: bool = False
    description: Optional[str] = None
    children: list["ArtifactNode"] = Field(default_factory=list)


class ArtifactTreeOut(BaseModel):
    run_id: str
    run_dir: Optional[str] = None
    available: bool = False
    tree: list[ArtifactNode] = Field(default_factory=list)


class ArtifactExportRequest(BaseModel):
    paths: list[str] = Field(default_factory=list, description="相对 run_dir 的文件或目录路径；空列表表示全量导出")


class ArtifactExportOut(BaseModel):
    run_id: str
    filename: str
    url: str


class TractOut(BaseModel):
    """地块台账行(宽松字段，直接透传 reader 行)。"""

    model_config = {"extra": "allow"}

    tract_id: str
    phase_id: Optional[str] = None
    geo_area: Optional[float] = None
    area_unit: Optional[str] = None
    crs_epsg: Optional[int] = None
    active_run_id: Optional[str] = None
    status: Optional[str] = None


class EffectiveAreaPut(BaseModel):
    """保存当前地块唯一有效区域；updated_at 用于乐观并发。"""

    geometry: Optional[dict[str, Any]] = None
    updated_at: str = Field(..., min_length=1)
    clip_to_boundary: bool = False


class EffectiveAreaOut(BaseModel):
    tract_pk: str
    boundary_geometry: dict[str, Any]
    geometry: dict[str, Any]
    tract_area_hm2: float
    tract_phase_area_hm2: float = 0.0
    effective_area_hm2: float
    effective_ratio: float
    updated_at: str
    warnings: tuple[str, ...] = ()
    is_default: bool


class EffectiveAreaImportOut(BaseModel):
    tract_pk: str
    geometry: dict[str, Any]
    source_crs: str
    target_crs: str
    feature_count: int
    polygon_count: int
    layer: Optional[str] = None
    layers: tuple[str, ...] = ()
    effective_area_hm2: float
    effective_ratio: float
    requires_clip: bool
    warnings: tuple[str, ...] = ()


class ReviewCreate(BaseModel):
    phase_id: str = Field(..., pattern=r"^\d{8}$")
    tiff_id: str = Field(..., min_length=1)
    mode: Literal["inherit", "fresh"] = "inherit"
    base_run_id: Optional[str] = None


class ReviewOperationBatch(BaseModel):
    revision: int = Field(..., ge=0)
    operation_id: str = Field(..., min_length=1)
    operations: list[dict[str, Any]] = Field(..., min_length=1)




class ReviewRevisionCommand(BaseModel):
    revision: int = Field(..., ge=0)
    operation_id: str = Field(..., min_length=1)


class ReviewCancelCommand(BaseModel):
    revision: int = Field(..., ge=0)


class ReviewSessionOut(BaseModel):
    session_id: str
    phase_id: str
    tiff_id: str
    tract_phase_pk: str
    mode: Literal["inherit", "fresh"]
    base_run_id: Optional[str] = None
    expected_active_run_id: Optional[str] = None
    status: str
    revision: int
    published_run_id: Optional[str] = None
    created_at: str
    updated_at: str
    image_name: Optional[str] = None
    city: Optional[str] = None
    tract_id: Optional[str] = None


class ReviewWorkspaceOut(BaseModel):
    revision: int
    items: list[dict[str, Any]] = Field(default_factory=list)
    category_catalog: list[dict[str, Any]] = Field(default_factory=list)
    visible_categories: list[str] = Field(default_factory=list)
    active_category: Optional[str] = None
    text_prompts: list[dict[str, Any]] = Field(default_factory=list)
    visual_exemplars: list[dict[str, Any]] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    total_items: int = 0
    page_offset: int = 0
    page_limit: Optional[int] = None


class ReviewPatchOut(BaseModel):
    session_id: str
    revision: int
    items: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
    changed_items: list[dict[str, Any]] = Field(default_factory=list)
    deleted_item_ids: list[str] = Field(default_factory=list)
    replace_all: bool = False


class ReviewPublishOut(BaseModel):
    session_id: str
    run_id: str
    observation_count: int
    status: str


class ReviewRegionScope(BaseModel):
    """以图像像素为准的正方形识别范围。"""

    type: Literal["region"]
    center_px: tuple[float, float]
    side_px: float = Field(..., gt=0)


class ReviewFullScope(BaseModel):
    """全图识别范围。"""

    type: Literal["full"]


ReviewAttemptScope = Annotated[
    Union[ReviewRegionScope, ReviewFullScope],
    Field(discriminator="type"),
]


class ReviewAttemptCreate(BaseModel):
    revision: int = Field(..., ge=0)
    prompt_type: Literal["text", "visual", "direct"]
    prompts: list[dict[str, Any]] = Field(default_factory=list)
    visual_exemplars: list[dict[str, Any]] = Field(default_factory=list)
    scope: ReviewAttemptScope
    merge_mode: Literal["append", "replace_all"] = "append"
    threshold: float = Field(0.25, ge=0, le=1)


class ReviewAttemptApply(BaseModel):
    revision: int = Field(..., ge=0)
    merge_mode: Optional[Literal["append", "replace_all"]] = None
    threshold: Optional[float] = None


class ReviewAttemptExpand(BaseModel):
    revision: int = Field(..., ge=0)


class ReviewAttemptOut(BaseModel):
    model_config = {"extra": "allow"}

    attempt_id: str
    status: str
    prompt_type: str
    scope: dict[str, Any]
    merge_mode: str
    threshold: float
    progress: int = 0
    completed_windows: int = 0
    total_windows: int = 0
    candidate_count: int = 0
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    queue_ahead_count: int = 0
    error: Optional[str] = None


class TiffOut(BaseModel):
    """TIFF 影像资产行(地图标注与看板聚合的影像维度事实源)。"""
    model_config = {"extra": "allow"}
    tract_id: str
    tract_phase_pk: str
    phase_id: str
    tiff_id: str
    file_name: Optional[str] = None
    source_path: Optional[str] = None
    path_exists: bool = False
    tiff_type: Optional[Literal["normal", "tiled", "ext_ovr", "COG", "invalid"]] = None
    center_geom: Optional[str] = None
    center_lng: Optional[float] = None
    center_lat: Optional[float] = None
    crs_epsg: Optional[int] = None
    crs_wkt: Optional[str] = None
    geotransform: Optional[str] = None
    pixel_width: Optional[int] = None
    pixel_height: Optional[int] = None
    gsd: Optional[float] = None
    geo_area: Optional[float] = None
    area_unit: Optional[str] = None
    band_count: Optional[int] = None
    dtype: Optional[str] = None
    nodata: Optional[float] = None
    observation_count: int = 0
    active_run_id: Optional[str] = None
    run_id: Optional[str] = None
    run_count: int = 0
    run_status_counts: dict[str, int] = Field(default_factory=dict)
    active_run_status: Optional[str] = None
    detected_at: Optional[str] = None
    status: str = "未检测"
    has_detection: bool = False


class TractImageryOut(BaseModel):
    """地块多时相真影像瓦片配置(供前端时相卷帘刷开真影像)。

    tiles 为空 / available=False 时前端回退默认底图, 保证降级可用。
    """

    tract_id: str
    phase_id: Optional[str] = None
    tiles: Optional[list[str]] = None
    tile_size: int = 256
    attribution: Optional[str] = None
    min_zoom: Optional[int] = None
    max_zoom: Optional[int] = None
    available: bool = False
    source_path: Optional[str] = None
    source_format: Optional[str] = None
    tile_service: Optional[str] = None


class TractSummaryOut(BaseModel):
    """地块统计摘要(复用 report.metrics 的结构化产物)。"""

    model_config = {"extra": "allow"}

    tract_id: Optional[str] = None
    tract_phase_pk: Optional[str] = None
    phase_id: Optional[str] = None
    run_id: Optional[str] = None
    tree_count: int = 0
    species: dict[str, int] = Field(default_factory=dict)
    density_per_ha: Optional[float] = None
    crown_width_geo: dict[str, Any] = Field(default_factory=dict)
    crown_height_geo: dict[str, Any] = Field(default_factory=dict)
    crown_area_geo: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


class ChangeCompareOut(BaseModel):
    """时序变化对比(两个 run/时相)。"""

    tract_id: str
    base_run_id: Optional[str] = None
    target_run_id: Optional[str] = None
    base_count: int = 0
    target_count: int = 0
    delta_count: int = 0
    base_crown_area: Optional[float] = None
    target_crown_area: Optional[float] = None
    delta_crown_area: Optional[float] = None


class AssetInspectRequest(BaseModel):
    input_path: Optional[str] = None
    lng: Optional[float] = None
    lat: Optional[float] = None


class AssetInspectOut(BaseModel):
    input_path: Optional[str] = None
    normalized_path: Optional[str] = None
    exists: bool = False
    inspect_error: Optional[str] = None
    image_name: Optional[str] = None
    suggested_tract_id: Optional[str] = None
    suggested_phase_id: Optional[str] = None
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    region_id: Optional[str] = None
    lng: Optional[float] = None
    lat: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    crs_epsg: Optional[int] = None
    tiff_type: Optional[
        Literal[
            "normal",
            "tiled",
            "ext_ovr",
            "COG",
            "invalid",
        ]
    ] = None
    tiff_type_label: Optional[str] = None
    cog_required: bool = False
    suggested_cog_path: Optional[str] = None
    suggested_cog_display_path: Optional[str] = None
    geo_error: Optional[str] = None
    estimated_cog_seconds: Optional[float] = None


class AssetCogConvertRequest(BaseModel):
    input_path: str


class AssetCogConvertOut(BaseModel):
    input_path: str
    source_path: str
    source_display_path: str
    cog_path: str
    cog_display_path: str
    tiff_type: str
    tiff_type_label: str
    converted: bool = False


class AssetTiffCreate(BaseModel):
    input_path: str
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    tract_id: Optional[str] = None
    phase_id: Optional[str] = None
    image_name: Optional[str] = None
    vector_path: Optional[str] = Field(None, description="可选初始场外矢量文件路径")
    note: Optional[str] = None
    tag: Optional[list[str]] = None


class AssetPatch(BaseModel):
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    tract_id: Optional[str] = None
    phase_id: Optional[str] = None
    image_name: Optional[str] = None
    new_path: Optional[str] = None
    tiff_type: Optional[Literal["normal", "tiled", "ext_ovr", "COG", "invalid"]] = None
    inference_status: Optional[str] = None
    note: Optional[str] = None
    tag: Optional[list[str]] = None


class AssetDeletePreview(BaseModel):
    phase_id: str
    tiff_id: str
    observation_count: int = 0
    requires_confirmation: bool = False


class AssetRow(BaseModel):
    model_config = {"extra": "allow"}

    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    region_id: Optional[str] = None
    tract_pk: Optional[str] = None
    tract_id: Optional[str] = None
    tract_phase_pk: Optional[str] = None
    phase_id: Optional[str] = None
    tiff_id: Optional[str] = None
    image_name: Optional[str] = None
    source_path: Optional[str] = None
    tiff_type: Optional[Literal["normal", "tiled", "ext_ovr", "COG", "invalid"]] = None
    run_id: Optional[str] = None
    active_run_id: Optional[str] = None
    run_count: int = 0
    run_status_counts: dict[str, int] = Field(default_factory=dict)
    active_run_status: Optional[str] = None
    footprint_area_hm2: Optional[float] = None
    area_hm2: Optional[float] = None
    geo_area: Optional[float] = None
    effective_area_hm2: Optional[float] = None
    tract_area_hm2: Optional[float] = None
    tract_phase_area_hm2: Optional[float] = None
    observation_count: int = 0
    invasion_patch_count: int = 0
    invasion_area_hm2: float = 0.0
    inferred_types: list[str] = Field(default_factory=list)
    note: str = ""
    tag: list[str] = Field(default_factory=list)
    active_run_model_arch: Optional[str] = None
    detected_at: Optional[str] = None
    pixel_width: Optional[int] = None
    pixel_height: Optional[int] = None
    estimated_cog_seconds: Optional[float] = None
    file_size_gb: Optional[float] = Field(None, description="影像��文件大小(GB)")
    is_converting: bool = Field(False, description="是否正在后台转码为 COG")
    file_exists: bool = Field(True, description="原始 TIFF 文件是否存在于当前磁盘路径")


class AssetCogCancelRequest(BaseModel):
    input_path: str = Field(..., description="要取消转码的本地 TIFF 文件路径")


class AssetCogCancelOut(BaseModel):
    message: str
    cancelled: bool


class AssetCogStatusOut(BaseModel):
    is_converting: bool = Field(False, description="是否正在转码")
    progress: float = Field(0.0, description="物理转码真实百分比 0.0~100.0")
    elapsed_seconds: float = Field(0.0, description="已消耗时间(秒)")
    eta_seconds: float = Field(0.0, description="动态估算剩余秒数")
    status: str = Field("none", description="状态: none | converting | completed | failed")


class GeoPlaceOut(BaseModel):
    id: str
    name: str
    address: Optional[str] = None
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    adcode: Optional[str] = None
    lng: float
    lat: float
    source: str


class GeoSearchOut(BaseModel):
    query: str
    places: list[GeoPlaceOut] = Field(default_factory=list)


class GeoReverseOut(BaseModel):
    lng: float
    lat: float
    city: str
    county: str
    town: str
    region_id: str
    formatted_address: Optional[str] = None
    adcode: Optional[str] = None


class ServerFileItem(BaseModel):
    name: str
    path: str
    is_dir: bool
    size: Optional[int] = None


class ServerFileBrowseOut(BaseModel):
    current_path: str
    parent_path: Optional[str] = None
    selected_path: Optional[str] = None
    items: list[ServerFileItem] = Field(default_factory=list)


class TreeObservationItemOut(BaseModel):
    observation_id: str
    individual_id: Optional[str] = None
    run_id: str
    tract_phase_pk: str
    tiff_id: Optional[str] = None
    phase_id: Optional[str] = None
    species: Optional[str] = None
    confidence: Optional[float] = None
    center_geom: Optional[str] = None
    crown_geom: Optional[str] = None
    box_px: Optional[str] = None
    box_px_sub: Optional[str] = None
    box_geo: Optional[str] = None
    crown_width_px: Optional[float] = None
    crown_height_px: Optional[float] = None
    crown_width_geo: Optional[float] = None
    crown_height_geo: Optional[float] = None
    crown_area_px: Optional[float] = None
    crown_area_geo_est: Optional[float] = None
    crown_area_geo_real: Optional[float] = None
    height: Optional[float] = None
    height_source: Optional[str] = None
    source: str = "infer"
    crown_volume_geo_est: Optional[float] = None
    crown_volume_geo_real: Optional[float] = None
    source_subimage_path: Optional[str] = None
    slice_size: Optional[int] = None
    created_at: str
    tract_id: Optional[str] = None
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None


class TreeObservationListOut(BaseModel):
    items: list[TreeObservationItemOut] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    available_species: list[str] = Field(default_factory=list)


class BlackboardNoteOut(BaseModel):
    note_id: str
    title: str
    content_json: str
    plain_text: str
    updated_by: str
    created_at: str
    updated_at: str


class BlackboardNoteUpdate(BaseModel):
    title: Optional[str] = None
    content_json: str
    plain_text: Optional[str] = ""
    updated_by: Optional[str] = "团队成员"


class VectorInspectRequest(BaseModel):
    vector_path: str = Field(..., description="服务端矢量文件路径")
    layer: Optional[str] = Field(None, description="图层名称")


class VectorInspectOut(BaseModel):
    filename: str
    feature_count: int
    geometry_types: list[str] = Field(default_factory=list)
    source_crs: Optional[str] = None
    columns: list[str] = Field(default_factory=list)
    matched_species_col: Optional[str] = None
    matched_crown_col: Optional[str] = None
    matched_height_col: Optional[str] = None
    layers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class VectorImportRequest(BaseModel):
    vector_path: str = Field(..., description="服务端矢量文件路径")
    layer: Optional[str] = Field(None, description="图层名称")
    default_crown_diameter_m: float = Field(1.5, description="点要素默认冠幅直径(米)")
    default_species: str = Field("TREE", description="无法识别时的默认树种代码")
    default_confidence: float = Field(1.0, description="默认置信度")
    force: bool = Field(False, description="若已有算法推理成果，是否强制覆盖")


class VectorImportOut(BaseModel):
    run_id: str
    phase_id: str
    tiff_id: str
    feature_count: int
    point_count: int
    polygon_count: int
    species_counts: dict[str, int] = Field(default_factory=dict)
    total_crown_area_m2: float
    warnings: list[str] = Field(default_factory=list)


class ParsedVectorLayerOut(BaseModel):
    layer_name: str
    feature_count: int
    geometry_types: list[str] = Field(default_factory=list)
    source_crs: Optional[str] = None
    bbox: Optional[list[float]] = None
    geojson: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


class CustomVectorLayerCreate(BaseModel):
    name: str
    category: str = "default"
    tract_id: Optional[str] = None
    geojson: dict[str, Any]
    style_config: dict[str, Any] = Field(default_factory=dict)
    source_crs: Optional[str] = None


class CustomVectorLayerUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    tract_id: Optional[str] = None
    style_config: Optional[dict[str, Any]] = None


class CustomVectorLayerItem(BaseModel):
    layer_id: str
    name: str
    category: str
    tract_id: Optional[str] = None
    feature_count: int
    geometry_types: list[str] = Field(default_factory=list)
    bbox: Optional[list[float]] = None
    style_config: dict[str, Any] = Field(default_factory=dict)
    file_size_bytes: Optional[int] = None
    created_at: str
    updated_at: str


class CustomVectorLayerDetailOut(CustomVectorLayerItem):
    geojson: dict[str, Any]


class VectorExportShapefileRequest(BaseModel):
    name: str
    geojson: dict[str, Any]


class AssetDiskUsageOut(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    total_gb: float
    used_gb: float
    free_gb: float
    usage_percent: float


class AssetTaskCreateRequest(BaseModel):
    task_type: Literal["convert_cog", "build_ovr", "move_file"]
    phase_id: str
    tiff_id: str
    source_path: str
    target_mode: Optional[Literal["local", "inplace"]] = "local"
    custom_target_dir: Optional[str] = None
    target_dir: Optional[str] = None


class AssetTaskStateOut(BaseModel):
    task_id: str
    task_type: str
    phase_id: str
    tiff_id: str
    source_path: str
    target_path: Optional[str] = None
    status: str
    progress: float
    elapsed_seconds: float
    eta_seconds: float
    detail: str
    error: Optional[str] = None
    created_at: float
    updated_at: float


class InvasionPatchStatusUpdate(BaseModel):
    management_status: Optional[Literal["pending", "treating", "cleared"]] = None
    species: Optional[str] = None
    notes: Optional[str] = None


class InvasionPatchesSaveRequest(BaseModel):
    tract_phase_pk: str
    run_id: Optional[str] = None
    tiff_id: Optional[str] = None
    default_species: str = "互花米草 (Spartina alterniflora)"
    mode: Literal["replace", "append"] = "replace"
    geojson: dict[str, Any]


class InvasionIngestRequest(BaseModel):
    tract_id: str
    phase_id: str
    tiff_id: Optional[str] = None
    city: Optional[str] = None
    county: Optional[str] = None
    town: Optional[str] = None
    species: str = "互花米草 (Spartina alterniflora)"
    mode: Literal["replace", "append"] = "append"
    geojson: dict[str, Any]



