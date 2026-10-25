"""红树林主题定义：深色（默认：红树林深绿 + 海蓝点缀）与浅色。"""
from __future__ import annotations

from textual.theme import Theme

MANGROVE_DARK = Theme(
    name="mangrove-dark",
    primary="#2E7D32",       # 森林深绿
    secondary="#00838F",     # 滨海青蓝
    accent="#43A047",        # 嫩绿
    warning="#F57F17",       # 暖橙
    error="#D32F2F",         # 警示红
    success="#388E3C",       # 成功绿
    foreground="#E8F5E9",    # 浅灰绿高亮
    background="#0A1810",    # 极深林绿背景
    surface="#12251B",       # 卡片底色
    panel="#1A3427",         # 边框/悬浮底色
    dark=True,
)

MANGROVE_LIGHT = Theme(
    name="mangrove-light",
    primary="#1B5E20",
    secondary="#00695C",
    accent="#2E7D32",
    warning="#E65100",
    error="#C62828",
    success="#2E7D32",
    foreground="#1C2D24",
    background="#F4F8F5",
    surface="#FFFFFF",
    panel="#E2EBE5",
    dark=False,
)

THEMES = [MANGROVE_DARK, MANGROVE_LIGHT]
DEFAULT_THEME = "mangrove-dark"
