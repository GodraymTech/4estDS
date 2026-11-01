"""企业级结构化日志体系.

支持彩色终端输出、日志按天/按尺寸自动轮转、压缩归档与运行追踪标记 (run_id).
确保项目排查、异常复盘、审计溯源全程可查.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Optional
from loguru import logger

import warnings

# 过滤第三方遥感库中常见的非致命常规警告（如 Rasterio Alpha波段与NoData重叠提示）
try:
    from rasterio.errors import NodataShadowWarning

    warnings.filterwarnings("ignore", category=NodataShadowWarning)
except ImportError:
    warnings.filterwarnings("ignore", message=r".*nodata attribute is shadowing.*")

# 预设输出格式
_CONSOLE_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)

_FILE_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | "
    "{level: <8} | "
    "run_id={extra[run_id]} | "
    "{name}:{function}:{line} - "
    "{message}"
)

_INITIALIZED = False


def setup_logger(
    log_level: str = "ERROR",
    log_dir: Optional[str | Path] = None,
    run_id: Optional[str] = None,
    rotation: str = "50 MB",
    retention: str = "30 days",
    *,
    console: bool = True,
    log_file: Optional[str | Path] = None,
) -> str:
    """初始化并配置全局企业级日志.

    Args:
        log_level: 日志输出等级 (DEBUG, INFO, WARNING, ERROR)
        log_dir: 日志持久化目录，默认为当前工作区 ./logs
        run_id: 运行作业唯一标识，如未指定则自动生成短 UUID
        rotation: 日志轮转规则 (默认 50MB)
        retention: 日志保留周期 (默认 30 天)
        console: 是否输出到终端 stderr；交互界面的后台进程应关闭，避免花屏
        log_file: 显式指定单个日志文件（不按天轮转），用于“一个任务一个日志”

    Returns:
        str: 当前作业绑定的 run_id
    """
    global _INITIALIZED

    current_run_id = run_id or uuid.uuid4().hex[:8]
    level_str = log_level.upper() if isinstance(log_level, str) else "WARN"

    # 清除原有 handler 防止重复添加
    logger.remove()

    # 1. 终端输出（带色彩高亮）
    if console:
        logger.add(
            sys.stderr,
            level=level_str,
            format=_CONSOLE_FORMAT,
            colorize=True,
            enqueue=True,
        )

    # 2. 持久化日志文件
    if log_file is not None:
        explicit_file = Path(log_file)
        explicit_file.parent.mkdir(parents=True, exist_ok=True)
        logger.add(
            str(explicit_file),
            level="DEBUG",  # 文件始终记录 DEBUG 级别以备溯源
            format=_FILE_FORMAT,
            encoding="utf-8",
            enqueue=False,
            backtrace=True,
            diagnose=True,
        )
    else:
        target_dir = Path(log_dir or "logs")
        target_dir.mkdir(parents=True, exist_ok=True)

        daily_file = target_dir / "mhi_{time:YYYY-MM-DD}.log"
        logger.add(
            str(daily_file),
            level="DEBUG",  # 文件始终记录 DEBUG 级别以备溯源
            format=_FILE_FORMAT,
            rotation=rotation,
            retention=retention,
            compression="zip",
            encoding="utf-8",
            enqueue=False,
            backtrace=True,
            diagnose=True,
        )

    # 绑定全局 extra
    logger.configure(extra={"run_id": current_run_id, "module": "root"})
    _INITIALIZED = True

    logger.info(
        "日志已启动 级别={} 轮转={} 保留={} run_id={}", level_str, rotation, retention, current_run_id
    )
    return current_run_id


def get_logger(module_name: Optional[str] = None):
    """获取带上下文的 logger 实例."""
    if not _INITIALIZED:
        setup_logger()
    return logger.bind(module=module_name or "root")
