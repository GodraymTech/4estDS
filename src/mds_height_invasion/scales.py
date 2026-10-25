"""互花米草多层级切片尺度的解析与校验。

独立成轻量模块（不依赖 cv2/rasterio/scipy），使 service 层与界面层
无需加载分割引擎即可校验用户输入；分割器再从这里重新导出，保持原有导入路径可用。
"""
from __future__ import annotations

from typing import Optional, Sequence

DEFAULT_TILE_SIZES: tuple[int, ...] = (2048, 4096, 8192, 16384)
MAX_TILE_LEVELS = 8  # provenance 掩膜以 uint8 位图记录来源层级。


def parse_tile_sizes(tile_sizes: Sequence[int]) -> tuple[int, ...]:
    """校验并稳定化自定义尺度，不依赖调用方的容器类型。"""
    parsed: list[int] = []
    for value in tile_sizes:
        try:
            size = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"切片尺度必须为正整数，当前值为: {value!r}") from exc
        if size <= 0:
            raise ValueError(f"切片尺度必须大于 0，当前值为: {size}")
        if size not in parsed:
            parsed.append(size)

    if not parsed:
        raise ValueError("至少需要一个切片尺度")
    if len(parsed) > MAX_TILE_LEVELS:
        raise ValueError(f"最多支持 {MAX_TILE_LEVELS} 个层级，当前为 {len(parsed)}")
    return tuple(parsed)


def resolve_tile_sizes(
    *,
    tile_levels: Optional[int] = None,
    tile_sizes: Optional[Sequence[int]] = None,
    tile_size: Optional[int] = None,
) -> tuple[int, ...]:
    """解析层级参数，并保留旧 ``tile_size`` 调用的兼容语义。"""
    if tile_sizes is not None:
        return parse_tile_sizes(tile_sizes)
    if tile_levels is not None:
        if tile_levels < 1 or tile_levels > len(DEFAULT_TILE_SIZES):
            raise ValueError(
                f"tile_levels 必须在 1 到 {len(DEFAULT_TILE_SIZES)} 之间，当前为 {tile_levels}"
            )
        return DEFAULT_TILE_SIZES[:tile_levels]
    if tile_size is not None:
        return parse_tile_sizes((tile_size,))
    return (DEFAULT_TILE_SIZES[0],)
