"""流水线进度与取消的最小契约。

本模块不依赖任何第三方库：流水线、service 层与界面层共用同一套协议，
避免 pipeline 反向依赖 service。

约定的进度模型分两层：

* ``overall``：任务整体进度（例如批处理的第几景、综合评估的第几步）；
* ``stage`` / ``advance``：当前阶段及其内部进度（例如滑动窗口推理）。
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


class Cancelled(BaseException):
    """任务被用户取消。

    继承 ``BaseException`` 而非 ``Exception``：批处理循环里的 ``except Exception``
    不能吞掉取消信号，否则取消后会继续处理下一景。
    """


@runtime_checkable
class Reporter(Protocol):
    """进度汇报接口。所有方法都应当快速返回，且不得抛出业务异常。"""

    def overall(self, done: int, total: int, label: str = "") -> None:
        """汇报整体进度：已完成 ``done`` / 共 ``total`` 步。"""

    def stage(self, label: str, total: Optional[int] = None) -> None:
        """进入新阶段；``total`` 为 None 表示无法量化（界面显示为忙碌状态）。"""

    def advance(self, done: int, total: Optional[int] = None) -> None:
        """汇报当前阶段已完成 ``done`` 单位。"""

    def message(self, level: str, text: str) -> None:
        """面向用户的提示信息；level 取 INFO / WARNING / ERROR。"""


class NullReporter:
    """什么都不做的汇报器（默认值）。"""

    def overall(self, done: int, total: int, label: str = "") -> None:
        return None

    def stage(self, label: str, total: Optional[int] = None) -> None:
        return None

    def advance(self, done: int, total: Optional[int] = None) -> None:
        return None

    def message(self, level: str, text: str) -> None:
        return None


NULL_REPORTER = NullReporter()


def ensure_reporter(reporter: Optional[Reporter]) -> Reporter:
    """把可选的 reporter 规整为可直接调用的对象。"""
    return reporter if reporter is not None else NULL_REPORTER
