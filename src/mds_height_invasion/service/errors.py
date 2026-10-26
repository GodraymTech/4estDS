"""把异常翻译成非程序员能看懂的“标题 + 原因 + 怎么办”。

只依赖标准库，按异常类名与消息文本匹配，避免为了判断异常类型而导入 torch / rasterio 等重依赖。
"""
from __future__ import annotations

import errno
from dataclasses import asdict, dataclass
from typing import Optional

_DEFAULT_HINT = "请在“诊断”页导出诊断包，把压缩包发给技术支持。"


@dataclass(frozen=True)
class UserMessage:
    """面向用户的错误说明。"""

    title: str
    reason: str
    hint: str
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _match(name: str, module: str, text: str, exc: Optional[BaseException]) -> Optional[UserMessage]:
    lowered = text.lower()
    detail = f"{name}: {text}" if name else text

    if name == "Cancelled":
        return UserMessage("任务已取消", "你中止了本次任务。",
                           "批量处理可在“历史任务”里选择“继续”，已完成的影像不会重做。", detail)

    if name == "OutOfMemoryError" or ("out of memory" in lowered and "cuda" in lowered):
        return UserMessage("显存不足", "显卡的显存不够处理当前影像或窗口。",
                           "改用“快速”档位、缩小分析范围（提供范围文件），或关闭其他占用显卡的程序后重试。", detail)
    if name == "MemoryError":
        return UserMessage("内存不足", "电脑内存不够处理当前影像。",
                           "关闭其他程序，或缩小分析范围后重试。", detail)
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == errno.ENOSPC:
        return UserMessage("磁盘空间不足", "保存成果时磁盘已经写满。",
                           "清理出更多空间（建议至少保留影像大小的 5 倍），再重新运行。", detail)
    if isinstance(exc, PermissionError):
        return UserMessage("没有访问权限", "程序无权读取或写入该位置。",
                           "换一个自己有权限的文件夹（例如工作区内），或关闭正在占用该文件的软件。", detail)

    if isinstance(exc, FileNotFoundError) or name == "FileNotFoundError":
        if "模型权重" in text:
            missing = text.split(":", 1)[1].strip() if ":" in text else ""
            reason = f"指定的模型文件不存在：{missing}" if missing else "指定的模型文件不存在。"
            return UserMessage("找不到模型权重文件", reason,
                               "请在“设置 → 模型目录”选择存放 .pt 文件的文件夹，并确认其中有对应的模型文件。", detail)
        if "影像" in text:  # “找不到正射影像文件”“栅格影像文件不存在”等流水线文案
            return UserMessage("找不到影像文件", "影像可能被移动、改名，或所在磁盘不可用。",
                               "重新选择影像；如果在移动硬盘或网络位置，请先复制到本机磁盘。", detail)
        if "输入目录" in text:
            return UserMessage("找不到输入文件夹", "文件夹可能被移动或改名。", "重新选择包含影像的文件夹。", detail)
        if "批处理账本" in text or "batch.json" in text:
            return UserMessage("没有可继续的批处理记录", "该文件夹里没有 batch.json。",
                               "请新建一个批量处理任务，而不是“继续”。", detail)
        if "运行清单" in text:
            return UserMessage("所选文件夹不是有效成果", "没有找到 run.json 运行清单。",
                               "请选择“成果”里某个任务的 output 文件夹，或批处理的输出文件夹。", detail)
        return UserMessage("找不到文件或文件夹", "程序要用的文件不存在。", "确认文件没有被移动，然后重试。", detail)

    if isinstance(exc, FileExistsError) or name == "FileExistsError":
        return UserMessage("输出位置已有内容", "目标文件夹不是空的，为避免覆盖已停止。",
                           "使用界面创建的新任务目录即可；若是手动指定的文件夹，请换一个空文件夹。", detail)

    if name in {"RasterioIOError", "CPLE_OpenFailedError"} or "not recognized as a supported file format" in lowered:
        if "no such file" in lowered:
            return UserMessage("找不到影像文件", "影像可能被移动、改名，或所在磁盘不可用。",
                               "重新选择影像；如果在移动硬盘或网络位置，请先复制到本机磁盘。", detail)
        return UserMessage("影像无法读取", "文件可能已损坏，或不是 GeoTIFF 格式。",
                           "用 QGIS 打开确认影像是否正常；必要时重新导出一份 GeoTIFF。", detail)

    if name == "ValidationError" and module.startswith("pydantic"):
        return UserMessage("参数不合法", text.splitlines()[0] if text else "某个参数的取值不在允许范围内。",
                           "回到上一步检查红色提示的参数。", detail)

    if "AOI 与影像有效观测区没有交集" in text:
        return UserMessage("分析范围与影像没有重叠", "你提供的范围文件与影像的有效区域没有交集。",
                           "检查范围文件的位置和坐标系是否与影像一致，或换一个范围文件。", detail)
    if "没有可推理窗口" in text or "没有可执行的推理层级" in text:
        return UserMessage("分析范围内没有可处理的区域", "范围太小或全部落在无数据区。",
                           "放大分析范围，或确认影像在该范围内有有效数据。", detail)
    if "目录中没有匹配" in text:
        return UserMessage("文件夹里没有符合条件的影像", "没有找到与文件名规则匹配的 GeoTIFF。",
                           "确认文件夹选对了，或修改“文件名规则”（默认 *.tif）。", detail)
    if "没有可交付的矢量图层" in text:
        return UserMessage("没有可交付的成果", "所选来源里找不到单木或米草矢量图层。",
                           "请选择已完成的识别任务的 output 文件夹。", detail)
    if "QC 未通过" in text:
        return UserMessage("成果质检未通过", "成果已生成，但检查发现了必须处理的问题。",
                           "打开质检报告查看标为 ERROR 的项目，处理后重新运行。", detail)

    return None


def explain(exc: BaseException) -> UserMessage:
    """异常对象 → 用户说明。"""
    text = str(exc) or type(exc).__name__
    matched = _match(type(exc).__name__, type(exc).__module__, text, exc)
    if matched:
        return matched
    first_line = text.strip().splitlines()[0] if text.strip() else type(exc).__name__
    return UserMessage("运行失败", first_line[:200], _DEFAULT_HINT, f"{type(exc).__name__}: {text}")


def explain_message(text: str) -> UserMessage:
    """只有错误文本（例如批处理账本里的 error 字段）时的翻译。"""
    matched = _match("", "", text or "", None)
    if matched:
        return matched
    first_line = (text or "未知错误").strip().splitlines()[0] if (text or "").strip() else "未知错误"
    return UserMessage("处理失败", first_line[:200], _DEFAULT_HINT, text or "")
