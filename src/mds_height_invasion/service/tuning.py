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


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def resolve_weights(value: Optional[str], model_dir: Optional[str]) -> Optional[str]:
    """把权重路径一律解析成绝对路径（worker 的工作目录是任务目录，相对路径在那里必然失效）。

    * 绝对路径：原样使用；
    * 给了 ``model_dir``：只在模型目录里按文件名查找——不回退到当前目录，
      这样从任何位置启动结果都一致；文件不存在时也指向模型目录，报错信息才指得对地方；
    * 没给 ``model_dir``：先按当前目录解析，不存在再按项目根目录解析
      （默认配置里的 ``.4estDS/models/...`` 就是相对项目根目录写的），都不存在则取当前目录的绝对路径。
    """
    if not value:
        return value
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    if model_dir:
        return str(Path(model_dir).expanduser().resolve() / path.name)
    for base in (Path.cwd(), PROJECT_ROOT):
        if (base / path).is_file():
            return str(base / path)
    return str(Path.cwd() / path)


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
    return apply_overrides(config, {
        "detection.weights": resolve_weights(config.detection.weights, request.model_dir),
        "invasion.weights": resolve_weights(config.invasion.weights, request.model_dir),
    })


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


def _weights_text(value: Optional[str]) -> str:
    """模型权重的完整绝对路径（让用户一眼看清到底用的是哪个文件）。"""
    return value if value else "未配置"


def summarize_config(config: MhiAppConfig, operation: str = "assess", *,
                     check_invasion: bool = False) -> list[tuple[str, str]]:
    """生效参数的可读摘要，用于确认页、任务记录与诊断包；只列出该操作真正用到的参数。"""
    detection, invasion = config.detection, config.invasion
    use_trees = operation in ("infer", "assess", "batch")
    use_invasion = operation in ("invasion", "assess") or (operation == "batch" and check_invasion)
    rows: list[tuple[str, str]] = []
    if use_trees:
        rows += [
            ("单木识别灵敏度", f"置信度 ≥ {detection.conf_threshold:.2f}"),
            ("单木检测窗口", f"{detection.tile_size}px，重叠 {detection.overlap_rate:.0%}"),
            ("株高统计口径", f"{config.height.stat.upper()}（阈值 ≥ {config.height.chm_threshold:.2f} m）"),
        ]
    if use_invasion:
        rows += [
            ("米草识别灵敏度", f"置信度 ≥ {invasion.conf_threshold:.2f}，最小斑块 {invasion.min_patch_area_m2:g} m²"),
            ("米草分割尺度", f"{_scales_text(config)}，重叠 {invasion.overlap_rate:.0%}"),
        ]
    if use_trees:
        rows.append(("单木模型", _weights_text(detection.weights)))
    if use_invasion:
        rows.append(("米草模型", _weights_text(invasion.weights)))
    return rows
