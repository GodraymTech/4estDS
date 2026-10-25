"""mds-HI 统一服务层 —— 官方 Python SDK 入口。

CLI、TUI（经 worker 子进程）与 SDK 共用这里的请求模型与 :func:`execute`，行为天然一致::

    from mds_height_invasion.service import AssessRequest, execute

    result = execute(AssessRequest(image="site.tif", output="out/site", profile="fine"))
    print(result.highlights)

导入本包不会加载 torch / rasterio / geopandas，重依赖在 :func:`execute` 内按需加载。
工作区、任务目录、后台任务等界面相关能力在子模块里：``workspace``、``tasks``、``jobs``。
"""
from __future__ import annotations

from ..progress import Cancelled, NullReporter, Reporter
from .errors import UserMessage, explain, explain_message
from .presets import OPERATIONS, PROFILES, SENSITIVITIES, operation_label
from .requests import (
    AssessRequest,
    BaseRequest,
    BatchRequest,
    CompareRequest,
    EvaluateRequest,
    InferRequest,
    InfoRequest,
    InspectRequest,
    InvasionRequest,
    PackageRequest,
    QcRequest,
    SummarizeRequest,
    parse_request,
    request_error_message,
)
from .runner import TaskResult, execute
from .tuning import build_effective_config, load_effective_config, summarize_config, write_config_file

__all__ = [
    "AssessRequest", "BaseRequest", "BatchRequest", "Cancelled", "CompareRequest", "EvaluateRequest",
    "InferRequest", "InfoRequest", "InspectRequest", "InvasionRequest", "NullReporter", "OPERATIONS",
    "PROFILES", "PackageRequest", "QcRequest", "Reporter", "SENSITIVITIES", "SummarizeRequest",
    "TaskResult", "UserMessage", "build_effective_config", "execute", "explain", "explain_message",
    "load_effective_config", "operation_label", "parse_request", "request_error_message",
    "summarize_config", "write_config_file",
]
