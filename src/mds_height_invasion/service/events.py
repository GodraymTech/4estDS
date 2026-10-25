"""任务事件流：worker 追加写 JSONL，界面增量读取。

文件格式：每行一个 JSON 对象，固定字段 ``t``（时间戳）与 ``type``：

* ``overall``  整体进度：``done`` / ``total`` / ``label``
* ``stage``    进入新阶段：``label`` / ``total``
* ``advance``  当前阶段进度：``done`` / ``total``
* ``message``  提示信息：``level`` / ``text``
* ``log``      转发自日志系统的 INFO 以上日志：``level`` / ``text``
* ``final``    任务结束：``state`` / ``ok``

走文件而不是管道的好处：界面崩溃不影响 worker；另一个窗口也能只读查看；事后可复盘。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional


class EventWriter:
    """线程安全地追加写事件，每行立即 flush。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._file = self.path.open("a", encoding="utf-8")

    def emit(self, event_type: str, **fields: Any) -> None:
        record = {"t": round(time.time(), 3), "type": event_type, **fields}
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            if self._file.closed:
                return
            self._file.write(line + "\n")
            self._file.flush()

    def close(self) -> None:
        with self._lock:
            if not self._file.closed:
                self._file.close()


class JsonlReporter:
    """把 ``progress.Reporter`` 的调用写进事件流；``advance`` 做节流以免写爆文件。"""

    def __init__(self, writer: EventWriter, min_interval: float = 0.25,
                 clock: Callable[[], float] = time.monotonic):
        self._writer = writer
        self._min_interval = min_interval
        self._clock = clock
        self._last_advance = float("-inf")

    def overall(self, done: int, total: int, label: str = "") -> None:
        self._writer.emit("overall", done=done, total=total, label=label)

    def stage(self, label: str, total: Optional[int] = None) -> None:
        self._last_advance = float("-inf")
        self._writer.emit("stage", label=label, total=total)

    def advance(self, done: int, total: Optional[int] = None) -> None:
        now = self._clock()
        finished = total is not None and done >= total
        if not finished and now - self._last_advance < self._min_interval:
            return
        self._last_advance = now
        self._writer.emit("advance", done=done, total=total)

    def message(self, level: str, text: str) -> None:
        self._writer.emit("message", level=level, text=text)


def loguru_sink(writer: EventWriter) -> Callable[[Any], None]:
    """生成可交给 ``loguru.logger.add`` 的 sink，把日志转成 ``log`` 事件。"""

    def _sink(message: Any) -> None:
        record = message.record
        writer.emit("log", level=record["level"].name, text=record["message"])

    return _sink


class EventTail:
    """增量读取事件文件；容忍尚未写完的半行与文件被截断。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._offset = 0
        self._buffer = b""

    def poll(self) -> list[dict[str, Any]]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self._offset:  # 文件被重建
            self._offset, self._buffer = 0, b""
        if size == self._offset:
            return []
        try:
            with self.path.open("rb") as stream:
                stream.seek(self._offset)
                chunk = stream.read()
        except OSError:
            return []
        self._offset += len(chunk)
        *lines, self._buffer = (self._buffer + chunk).split(b"\n")
        events: list[dict[str, Any]] = []
        for raw in lines:
            raw = raw.strip()
            if not raw:
                continue
            try:
                events.append(json.loads(raw.decode("utf-8")))
            except (ValueError, UnicodeDecodeError):
                continue
        return events

    def read_all(self) -> list[dict[str, Any]]:
        """从头读完当前全部事件（只读查看他人任务时使用）。"""
        self._offset, self._buffer = 0, b""
        return self.poll()
