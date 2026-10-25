"""worker 子进程与统一执行入口的集成测试（使用合成 GeoTIFF，不依赖模型权重）。"""
from __future__ import annotations

import time
from pathlib import Path


from mds_height_invasion.service import (
    InspectRequest,
    PackageRequest,
    QcRequest,
    SummarizeRequest,
    execute,
)
from mds_height_invasion.service.events import EventTail
from mds_height_invasion.service.jobs import run_short, start_worker, stop_worker
from mds_height_invasion.service.tasks import TaskStore
from mds_height_invasion.service.workspace import Workspace
from tests.helpers import invasion_request as _invasion
from tests.helpers import write_large_raster as _write_large_raster
from tests.helpers import write_vegetation_raster as _write_vegetation_raster

def _new_task(tmp_path: Path, request_factory, name: str):
    workspace = Workspace.init(tmp_path / "工作区")
    store = TaskStore(workspace.tasks_dir)
    task = store.allocate("invasion", name)
    request = request_factory(task)
    store.initialize(task, request, title=f"米草识别 · {name}", params=[("速度档位", "标准")],
                     cli=None, app_version="test")
    return workspace, task


class Recorder:
    def __init__(self):
        self.calls = []

    def overall(self, done, total, label=""):
        self.calls.append(("overall", done, total))

    def stage(self, label, total=None):
        self.calls.append(("stage", label, total))

    def advance(self, done, total=None):
        self.calls.append(("advance", done, total))

    def message(self, level, text):
        self.calls.append(("message", level, text))


def test_execute_reports_progress_and_chains_qc_summarize_package(tmp_path):
    image = _write_vegetation_raster(tmp_path / "mock.tif")
    output = tmp_path / "run"
    recorder = Recorder()
    result = execute(
        _invasion(image=str(image), output=str(output), export_format="geojson", min_area_m2=5.0, run_qc=False),
        run_id="sdk-test", reporter=recorder,
    )
    assert result.ok and result.operation == "invasion" and result.payload["invasion_patch_count"] > 0
    assert {item["label"] for item in result.highlights} >= {"米草斑块数", "米草面积", "占有效区比例"}
    stages = [call[1] for call in recorder.calls if call[0] == "stage"]
    assert stages[0] == "读取影像与规划切片"
    assert any(label.startswith("米草分割 · 层级 1/1") for label in stages)
    advances = [call for call in recorder.calls if call[0] == "advance"]
    assert advances and advances[-1][1] == advances[-1][2]  # 最后一次进度是“全部完成”

    qc = execute(QcRequest(source=str(output)))
    assert qc.ok and qc.qc_status in ("passed", "warnings")
    assert {item["label"] for item in qc.highlights} >= {"质检结论", "必须处理（ERROR）"}
    stats = execute(SummarizeRequest(source=str(output), output=str(tmp_path / "stats"), grid_size_m=5))
    assert stats.payload["zone_count"] >= 1
    package = execute(PackageRequest(source=str(output), output=str(tmp_path / "delivery"), create_zip=True))
    assert package.ok and (tmp_path / "delivery" / "ecological_results.gpkg").exists()
    assert any(item["label"] == "ZIP 归档" for item in package.highlights)


def test_worker_runs_task_and_records_state_events_logs_and_result(tmp_path):
    image = _write_vegetation_raster(tmp_path / "mock.tif")
    workspace, task = _new_task(tmp_path, lambda task: _invasion(
        image=str(image), output=str(task.output_dir), export_format="geojson", min_area_m2=5.0,
    ), "mock")
    process = start_worker(task, workspace)
    assert process.wait(timeout=180) == 0

    record = task.load()
    assert record.state == "succeeded" and record.attempts == 1 and record.finished_at
    assert record.result["ok"] and any(item["label"] == "米草斑块数" for item in record.result["highlights"])
    result = task.read_result()
    assert result["operation"] == "invasion" and result["payload"]["invasion_patch_count"] > 0
    assert (task.output_dir / "run.json").exists()

    events = EventTail(task.events_file).read_all()
    types = [event["type"] for event in events]
    assert types[0] == "state" and types[-1] == "final" and events[-1]["state"] == "succeeded"
    assert {"stage", "advance", "log"} <= set(types)
    assert any("米草" in event.get("text", "") for event in events if event["type"] == "log")

    log_file = workspace.logs_dir / f"{task.task_id}.log"
    assert log_file.exists() and "米草" in log_file.read_text(encoding="utf-8")
    assert not (task.path / "logs").exists(), "worker 不应在当前目录凭空创建 ./logs"
    assert not (task.path / "task.json.tmp").exists()


def test_worker_failure_is_translated_into_a_friendly_error(tmp_path):
    workspace, task = _new_task(tmp_path, lambda task: _invasion(
        image=str(tmp_path / "不存在的影像.tif"), output=str(task.output_dir),
    ), "missing")
    assert start_worker(task, workspace).wait(timeout=120) == 1
    record = task.load()
    assert record.state == "failed" and record.result is None
    assert record.error.title == "找不到影像文件" and record.error.hint and "不存在的影像" in record.error.detail
    assert [event["type"] for event in EventTail(task.events_file).read_all()][-1] == "final"


def test_worker_cancel_cleans_up_and_marks_cancelled(tmp_path):
    image = _write_large_raster(tmp_path / "large.tif")
    workspace, task = _new_task(tmp_path, lambda task: _invasion(
        image=str(image), output=str(task.output_dir), export_format="geojson",
        tile_sizes=[128], overlap_rate=0.0, min_area_m2=5.0,
    ), "large")
    process = start_worker(task, workspace)
    tail = EventTail(task.events_file)
    reached = False
    deadline = time.time() + 120
    while time.time() < deadline and process.poll() is None and not reached:
        reached = any(event["type"] == "stage" and (event.get("total") or 0) >= 1000 for event in tail.poll())
        time.sleep(0.1)
    assert reached, "worker 没有进入滑动窗口推理阶段"

    assert stop_worker(process, grace=60) == 143
    record = task.load()
    assert record.state == "cancelled" and record.error.title == "任务已取消"
    assert [item for item in task.output_dir.rglob("*") if "_mhi_mask_" in item.name] == []  # 临时掩膜已清理
    final = [event for event in EventTail(task.events_file).read_all() if event["type"] == "final"]
    assert final and final[-1]["state"] == "cancelled"


def test_run_short_returns_results_and_friendly_errors_and_cleans_scratch(tmp_path):
    workspace = Workspace.init(tmp_path / "ws")
    image = _write_vegetation_raster(tmp_path / "mock.tif")
    result = run_short(InspectRequest(image=str(image)), workspace, timeout=120)
    assert result["ok"] is True and result["operation"] == "inspect"
    assert {item["label"] for item in result["highlights"]} >= {"体检结论", "影像尺寸", "地面分辨率"}

    failed = run_short(_invasion(image=str(tmp_path / "nope.tif"), output=str(tmp_path / "o")), workspace, timeout=120)
    assert failed["ok"] is False and failed["error"]["title"] == "找不到影像文件"
    assert failed["operation"] == "invasion"
    assert list(workspace.tmp_dir.iterdir()) == []  # 临时目录用完即删
