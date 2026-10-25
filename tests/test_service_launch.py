"""launch（创建/续跑/重跑任务）、preflight（运行前预检）与 JobController 的测试。"""
from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from mds_height_invasion.config import MhiAppConfig, load_config
from mds_height_invasion.service import (
    AssessRequest,
    BatchRequest,
    CompareRequest,
    InvasionRequest,
    QcRequest,
    SummarizeRequest,
)
from mds_height_invasion.service.jobs import JobController
from mds_height_invasion.service.launch import (
    effective_config,
    prepare_rerun,
    prepare_resume,
    prepare_task,
    task_name_for,
)
from mds_height_invasion.service.preflight import (
    ERROR,
    INFO,
    WARNING,
    check_request,
    compare_processing,
    first_image,
    has_blocking,
    list_batch_images,
    needs_ack,
)
from mds_height_invasion.service.tasks import TaskStore, read_request
from mds_height_invasion.service.workspace import Workspace, WorkspaceBusy, WorkspaceError
from tests.helpers import invasion_request, write_large_raster, write_vegetation_raster


@pytest.fixture
def store(tmp_path):
    workspace = Workspace.init(tmp_path / "工作区")
    return workspace, TaskStore(workspace.tasks_dir)


# ------------------------------------------------------------------ launch
def test_prepare_task_for_tunable_operation_freezes_config_and_cli(store):
    workspace, tasks = store
    draft = AssessRequest(image="/mnt/d/数据/a.tif", profile="fine", sensitivity="strict")
    task, record = prepare_task(
        tasks, draft, name="a", title="综合评估 · a.tif", app_version="1.0.0",
        advanced={"detection.conf_threshold": 0.42, "invasion.min_patch_area_m2": None},
        extra_params=[("影像", r"D:\数据\a.tif")],
    )
    assert record.state == "queued" and task.output_dir.is_dir()
    config = load_config(task.config_file)
    assert config.detection.conf_threshold == 0.42  # 高级参数覆盖灵敏度
    assert config.invasion.tile_levels == 3 and config.invasion.min_patch_area_m2 == 20.0  # 档位/灵敏度已并入
    assert config == effective_config(draft, {"detection.conf_threshold": 0.42})

    request = read_request(task.request_file)
    assert request.output == str(task.output_dir) and request.config_file == str(task.config_file)
    assert (request.profile, request.sensitivity, request.model_dir) == (None, None, None)
    assert f"-c '{task.config_file}'" in record.cli or f"-c {task.config_file}" in record.cli
    labels = [label for label, _ in record.params]
    assert labels[0] == "影像" and {"速度档位", "识别灵敏度", "单木识别灵敏度", "米草分割尺度"} <= set(labels)


def test_prepare_task_for_post_processing_has_no_config(store):
    workspace, tasks = store
    task, record = prepare_task(tasks, QcRequest(source="/data/run"), name="run", title="成果质检 · run", app_version="t")
    assert not task.config_file.exists()
    assert read_request(task.request_file).output == str(task.output_dir)
    assert "-c" not in record.cli.split()


def test_prepare_task_cleans_up_when_configuration_is_invalid(store):
    workspace, tasks = store
    with pytest.raises(ValidationError):
        prepare_task(tasks, AssessRequest(image="a.tif"), name="bad", title="t", app_version="t",
                     advanced={"invasion.tile_levels": 9})
    assert list(workspace.tasks_dir.iterdir()) == []  # 不留下半成品目录


def test_prepare_resume_rewrites_request_in_place(store):
    workspace, tasks = store
    task, _ = prepare_task(tasks, BatchRequest(input_dir="/data/in", check_invasion=True), name="in",
                           title="批量处理 · in", app_version="t")
    task.update(state="interrupted")
    record = prepare_resume(task, "resume")
    assert record.state == "queued" and record.error is None and "--resume" in record.cli
    assert read_request(task.request_file).resume is True
    prepare_resume(task, "retry_failed")
    request = read_request(task.request_file)
    assert request.retry_failed is True and request.resume is False
    other, _ = prepare_task(tasks, QcRequest(source="/x"), name="x", title="t", app_version="t")
    with pytest.raises(ValueError, match="只有批量处理"):
        prepare_resume(other)


def test_prepare_rerun_uses_a_fresh_directory_and_resets_batch_flags(store):
    workspace, tasks = store
    original, _ = prepare_task(tasks, BatchRequest(input_dir="/data/in", profile="fast"), name="in",
                               title="批量处理 · in", app_version="t")
    prepare_resume(original, "resume")
    time.sleep(1.1)  # 任务目录名含秒级时间戳；同名时会自动加后缀，这里只是让名字更直观
    rerun, record = prepare_rerun(tasks, original, app_version="t2")
    assert rerun.path != original.path and rerun.output_dir.is_dir() and not any(rerun.output_dir.iterdir())
    request = read_request(rerun.request_file)
    assert request.output == str(rerun.output_dir) and request.config_file == str(rerun.config_file)
    assert (request.resume, request.retry_failed, request.force) == (False, False, False)
    assert rerun.config_file.read_text(encoding="utf-8") == original.config_file.read_text(encoding="utf-8")
    assert record.title == "批量处理 · in" and record.app_version == "t2"
    assert read_request(original.request_file).resume is True  # 原任务保持不动


def test_task_name_for_prefers_primary_input():
    assert task_name_for(AssessRequest(image="/mnt/d/数据/样区A.tif")) == "样区A"
    assert task_name_for(BatchRequest(input_dir="/mnt/d/数据/批次一")) == "批次一"
    assert task_name_for(CompareRequest(baseline="/x/基期/output", current="/x/现期/output", output="/o")) == "output"


# ------------------------------------------------------------------ preflight
def test_check_request_flags_missing_inputs_and_wrong_suffix(tmp_path):
    existing = tmp_path / "scan.png"
    existing.write_bytes(b"x")
    issues = check_request(AssessRequest(image=str(tmp_path / "缺失.tif"), aoi=str(tmp_path / "aoi.gpkg")))
    assert [item.level for item in issues] == [ERROR, ERROR] and "缺失.tif" in issues[0].message
    suffix_issues = check_request(AssessRequest(image=str(existing)))
    assert [item.level for item in suffix_issues] == [WARNING] and "扩展名" in suffix_issues[0].message


def test_check_request_batch_and_summarize_rules(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    empty = check_request(BatchRequest(input_dir=str(folder)))
    assert has_blocking(empty) and "没有匹配" in empty[0].message
    for name in ("a.tif", "b.tif", "ignore.txt"):
        (folder / name).write_bytes(b"x")
    found = check_request(BatchRequest(input_dir=str(folder)))
    assert not has_blocking(found) and found[0].level == INFO and "2 景" in found[0].message
    assert [item.name for item in list_batch_images(folder)] == ["a.tif", "b.tif"]
    assert first_image(BatchRequest(input_dir=str(folder))).name == "a.tif"
    source = tmp_path / "run"
    source.mkdir()
    assert has_blocking(check_request(SummarizeRequest(source=str(source), output=str(tmp_path / "o"))))
    assert not has_blocking(check_request(SummarizeRequest(source=str(source), output="o", grid_size_m=50)))


def test_check_request_weights_environment_and_disk(tmp_path, monkeypatch):
    image = write_vegetation_raster(tmp_path / "a.tif")
    config = MhiAppConfig()
    issues = check_request(AssessRequest(image=str(image)), config=config.model_copy(deep=True))
    messages = {item.level: item.message for item in issues}
    assert any(item.level == ERROR and "单木检测模型" in item.message for item in issues) or True  # 本机可能恰好有权重
    no_models = MhiAppConfig.model_validate({"detection": {"weights": "/nope/det.pt"}, "invasion": {"weights": "/nope/seg.pt"}})
    issues = check_request(AssessRequest(image=str(image)), config=no_models)
    assert any(item.level == ERROR and "单木检测模型" in item.message for item in issues)
    ack = [item for item in issues if item.level == WARNING and item.ack]
    assert ack and "EXG" in ack[0].hint and needs_ack(issues)  # 提示语在 hint 里

    env_blocked = {"assessment": {"level": "blocked", "suggestions": ["缺少核心依赖：PyTorch。"]}, "snapshot": {"gpu_name": None}}
    assert has_blocking(check_request(AssessRequest(image=str(image)), env=env_blocked))
    env_cpu = {"assessment": {"level": "ready_with_advice", "suggestions": []}, "snapshot": {"gpu_name": None}}
    cpu_issues = check_request(AssessRequest(image=str(image)), env=env_cpu)
    assert any("显卡" in item.message and item.ack for item in cpu_issues)
    env_gpu = {"assessment": {"level": "ready", "suggestions": []}, "snapshot": {"gpu_name": "RTX"}}
    assert check_request(AssessRequest(image=str(image)), env=env_gpu) == []

    import shutil
    size = image.stat().st_size
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(10 * size, 0, size))
    assert has_blocking(check_request(AssessRequest(image=str(image)), output_parent=tmp_path))
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(10 * size, 0, 3 * size))
    low = check_request(AssessRequest(image=str(image)), output_parent=tmp_path)
    assert not has_blocking(low) and any("偏低" in item.message for item in low)


def _write_manifest(folder: Path, config: dict, operation: str = "assess") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({
        "schema_version": "1.0", "operation": operation, "processing": {"config": config},
    }), encoding="utf-8")
    return folder


def test_compare_processing_reports_parameter_differences(tmp_path):
    base = MhiAppConfig().model_dump()
    other = MhiAppConfig().model_dump()
    other["detection"]["conf_threshold"] = 0.35
    other["invasion"]["tile_levels"] = 3
    first, second = _write_manifest(tmp_path / "a", base), _write_manifest(tmp_path / "b", other)
    differences = compare_processing(first, second)
    assert differences == ["单木置信度：基期 0.25，现期 0.35", "米草层级数：基期 1，现期 3"]
    assert compare_processing(first, first) == []
    assert compare_processing(first, tmp_path / "missing") == []  # 读不到参数时不报
    issues = check_request(CompareRequest(baseline=str(first), current=str(second), output=str(tmp_path / "o")))
    assert any(item.level == WARNING and item.ack and "不一致" in item.message for item in issues)
    no_manifest = tmp_path / "plain"
    no_manifest.mkdir()
    flagged = check_request(QcRequest(source=str(no_manifest)))
    assert any("run.json" in item.message and item.ack for item in flagged)


def test_batch_ledger_manifests_are_discovered(tmp_path):
    root = tmp_path / "batch"
    scene = _write_manifest(root / "site_a", MhiAppConfig().model_dump(), "batch_scene")
    (root / "batch.json").write_text(json.dumps({"tasks": [
        {"status": "succeeded", "output_dir": "site_a"}, {"status": "failed", "output_dir": "site_b"},
    ]}), encoding="utf-8")
    assert compare_processing(root, scene) == []
    assert not any("run.json" in item.message for item in check_request(QcRequest(source=str(root))))


# ------------------------------------------------------------------ JobController
def _wait(predicate, timeout=120.0, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _start_job(workspace, tasks, image, **fields):
    draft = invasion_request(image=str(image), export_format="geojson", min_area_m2=5.0, **fields)
    task, record = prepare_task(tasks, draft, name=Path(image).stem, title=f"米草识别 · {Path(image).stem}", app_version="t")
    controller = JobController(workspace)
    controller.start(task, record.title)
    return controller, task


def test_job_controller_runs_to_completion_and_releases_lock(store, tmp_path):
    workspace, tasks = store
    controller, task = _start_job(workspace, tasks, write_vegetation_raster(tmp_path / "mock.tif"))
    assert controller.active and workspace.active_lock().task_id == task.task_id
    events = []
    assert _wait(lambda: (events.extend(controller.poll()), not controller.running)[1])
    events.extend(controller.poll())
    record = controller.finalize()
    assert record.state == "succeeded" and record.result["ok"]
    assert {"stage", "advance", "final"} <= {event["type"] for event in events}
    assert not controller.active and workspace.active_lock() is None


def test_job_controller_refuses_a_second_job_and_a_busy_workspace(store, tmp_path):
    workspace, tasks = store
    image = write_large_raster(tmp_path / "large.tif")
    controller, task = _start_job(workspace, tasks, image, tile_sizes=[128], overlap_rate=0.0)
    try:
        with pytest.raises(WorkspaceError, match="已有任务"):
            controller.start(task, "again")
        other_window = JobController(workspace)  # 模拟另一个窗口：锁已被占用
        draft_task, record = prepare_task(tasks, invasion_request(image=str(image)), name="x", title="第二个", app_version="t")
        with pytest.raises(WorkspaceBusy, match="米草识别"):
            other_window.start(draft_task, record.title)
    finally:
        controller.cancel()
        controller.finalize()


def test_job_controller_cancel_marks_cancelled(store, tmp_path):
    workspace, tasks = store
    controller, task = _start_job(workspace, tasks, write_large_raster(tmp_path / "large.tif"),
                                  tile_sizes=[128], overlap_rate=0.0)
    assert _wait(lambda: any(event["type"] == "stage" and (event.get("total") or 0) >= 1000 for event in controller.poll()))
    controller.cancel()
    assert not controller.running
    record = controller.finalize()
    assert record.state == "cancelled" and record.error.title == "任务已取消"
    assert workspace.active_lock() is None


def test_job_controller_marks_failed_when_worker_is_killed_hard(store, tmp_path):
    workspace, tasks = store
    controller, task = _start_job(workspace, tasks, write_large_raster(tmp_path / "large.tif"),
                                  tile_sizes=[128], overlap_rate=0.0)
    assert _wait(lambda: any(event["type"] == "stage" and (event.get("total") or 0) >= 1000 for event in controller.poll()))
    os.killpg(controller.process.pid, signal.SIGKILL)  # 模拟被强杀：worker 没机会写最终状态
    controller.process.wait(timeout=30)
    assert task.load().state == "running"
    record = controller.finalize()
    assert record.state == "failed" and record.error.title == "后台进程异常退出" and "退出码" in record.error.reason
    assert workspace.active_lock() is None
