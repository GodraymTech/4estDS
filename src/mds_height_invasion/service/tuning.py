"""生效配置：基础配置 + 档位 + 灵敏度 + 显式覆盖 → 本次任务实际使用的 ``MhiAppConfig``。

合成顺序（后者覆盖前者）：基础配置 → 速度档位 → 识别灵敏度 → 请求里显式给出的参数 → 权重路径绝对化。
CLI 的请求不带档位/灵敏度、也不带 ``model_dir``，因此行为与改造前完全一致。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from ..config import MhiAppConfig, load_config
from ..scales import resolve_tile_sizes
from .presets import PROFILES, SENSITIVITIES
from .requests import BaseRequest


def apply_overrides(config: MhiAppConfig, overrides: Mapping[str, Any]) -> MhiAppConfig:
    """按 ``"section.key"`` 覆盖配置，并整体重新校验（取值越界会抛 ValidationError）。"""
    data = config.model_dump()
    for dotted, value in overrides.items():
        section, key = dotted.split(".", 1)
        data[section][key] = value
    return MhiAppConfig.model_validate(data)


def resolve_weights(value: Optional[str], model_dir: Optional[str]) -> Optional[str]:
    """把相对路径权重解析成绝对路径。

    * 没有 ``model_dir``：保持原值（CLI 语义：相对当前目录）；
    * 绝对路径：原样使用；
    * 相对路径：只在 ``model_dir`` 里按文件名查找——不再回退到当前目录，
      这样从任何位置启动结果都一致；文件不存在时也指向模型目录，报错信息才指得对地方。
    """
    if not value or not model_dir:
        return value
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    return str(Path(model_dir).expanduser() / path.name)


def build_effective_config(base: MhiAppConfig, request: BaseRequest) -> MhiAppConfig:
    overrides: dict[str, Any] = {}
    profile = getattr(request, "profile", None)
    if profile:
        overrides.update(PROFILES[profile].overrides)
    sensitivity = getattr(request, "sensitivity", None)
    if sensitivity:
        overrides.update(SENSITIVITIES[sensitivity].overrides)
    overrides.update(request.config_overrides())
    config = apply_overrides(base, overrides)

    if request.model_dir:
        config = apply_overrides(config, {
            "detection.weights": resolve_weights(config.detection.weights, request.model_dir),
            "invasion.weights": resolve_weights(config.invasion.weights, request.model_dir),
        })
    return config


def load_effective_config(request: BaseRequest) -> MhiAppConfig:
    """从请求指定（或默认）的配置文件出发，合成生效配置。"""
    return build_effective_config(load_config(request.config_file), request)


def write_config_file(config: MhiAppConfig, path: str | Path) -> Path:
    """把生效配置写成 YAML，便于复现（也可直接作为 ``mhi-cli -c`` 的参数）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(config.model_dump(), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return target


def _scales_text(config: MhiAppConfig) -> str:
    invasion = config.invasion
    sizes = resolve_tile_sizes(
        tile_levels=None if invasion.tile_sizes else invasion.tile_levels,
        tile_sizes=invasion.tile_sizes or None,
    )
    return " + ".join(f"{size}px" for size in sizes)


def _weights_name(value: Optional[str]) -> str:
    return Path(value).name if value else "未配置"


def summarize_config(config: MhiAppConfig) -> list[tuple[str, str]]:
    """生效参数的可读摘要，用于确认页、任务记录与诊断包。"""
    detection, invasion = config.detection, config.invasion
    return [
        ("单木识别灵敏度", f"置信度 ≥ {detection.conf_threshold:.2f}"),
        ("单木检测窗口", f"{detection.tile_size}px，重叠 {detection.overlap_rate:.0%}"),
        ("米草识别灵敏度", f"置信度 ≥ {invasion.conf_threshold:.2f}，最小斑块 {invasion.min_patch_area_m2:g} m²"),
        ("米草分割尺度", f"{_scales_text(config)}，重叠 {invasion.overlap_rate:.0%}"),
        ("单木模型", _weights_name(detection.weights)),
        ("米草模型", _weights_name(invasion.weights)),
    ]
