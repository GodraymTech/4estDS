from pathlib import Path
import pytest
from fastapi import HTTPException
from forestds.preprocess.asset_tasks import AssetTaskManager, AssetTaskState, get_disk_space_info
from forestds.api.schemas import AssetTaskCreateRequest
from forestds.api.routers.assets import (
    create_asset_task,
    get_asset_disk_usage,
    cancel_asset_task_endpoint,
    list_active_asset_tasks,
    get_asset_task_status,
)


def test_get_disk_space_info(tmp_path: Path):
    test_dir = tmp_path / "storage"
    test_dir.mkdir()

    info = get_disk_space_info(target_dir=test_dir)
    assert info["total_bytes"] > 0
    assert info["free_bytes"] > 0
    assert info["total_gb"] > 0

    # 测试 API 端点
    out = get_asset_disk_usage(target_dir=str(test_dir))
    assert out.total_bytes > 0
    assert out.free_bytes > 0
    assert out.total_gb > 0


def test_asset_task_manager_concurrency_and_cancel(tmp_path: Path):
    manager = AssetTaskManager.get_instance()
    tif = tmp_path / "test_img.tif"
    tif.write_bytes(b"dummy")

    # 手动注册一个模拟运行中的任务
    task_id = "test_task_123"
    state = AssetTaskState(
        task_id=task_id,
        task_type="convert_cog",
        phase_id="20260101",
        tiff_id="test_tif_1",
        source_path=str(tif.resolve()),
        status="running",
        detail="模拟转码中",
    )
    with manager._lock:
        manager._tasks[task_id] = state

    # 验证活跃任务列表能查到
    active_tasks = list_active_asset_tasks()
    assert any(t.task_id == task_id for t in active_tasks)

    # 验证单任务查询
    task_detail = get_asset_task_status(task_id)
    assert task_detail.task_id == task_id
    assert task_detail.status == "running"

    # 重复提交同一资源的任务应该抛 409
    req = AssetTaskCreateRequest(
        task_type="build_ovr",
        phase_id="20260101",
        tiff_id="test_tif_1",
        source_path=str(tif),
    )
    with pytest.raises(HTTPException) as exc_info:
        create_asset_task(req)
    assert exc_info.value.status_code == 409
    assert "正在执行后台优化或迁移" in exc_info.value.detail

    # 取消任务
    cancel_res = cancel_asset_task_endpoint(task_id)
    assert cancel_res["cancelled"] is True

    # 再次查询已取消的任务
    state_after = manager.get_task(task_id)
    assert state_after is not None
    assert state_after.status == "cancelled"


def test_cancel_nonexistent_task():
    res = cancel_asset_task_endpoint("nonexistent-task-id")
    assert res["cancelled"] is False
    assert "不存在" in res["message"]

    with pytest.raises(HTTPException) as exc_info:
        get_asset_task_status("nonexistent-task-id")
    assert exc_info.value.status_code == 404
