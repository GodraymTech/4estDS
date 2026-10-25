"""环境巡检与作业准备度测试。"""
from __future__ import annotations

from typer.testing import CliRunner

from mds_height_invasion.cli import app
from mds_height_invasion.diagnostics import (
    EnvironmentSnapshot,
    ModelStatus,
    assess_environment,
)

runner = CliRunner()


def _snapshot(**overrides):
    values = {
        "platform": "Linux",
        "python_version": "3.12.13",
        "cpu_count": 16,
        "memory_total_gb": 64.0,
        "memory_available_gb": 48.0,
        "disk_total_gb": 1000.0,
        "disk_free_gb": 500.0,
        "gpu_name": "NVIDIA GeForce RTX 4090",
        "gpu_memory_gb": 24.0,
        "cuda_version": "13.0",
        "torch_version": "2.14.0",
        "dependencies": {
            "PyTorch": "2.14.0",
            "Ultralytics": "8.4.143",
            "Rasterio": "1.5.1",
            "GDAL": "3.12.4",
            "GeoPandas": "1.1.4",
            "Shapely": "2.1.2",
            "PyProj": "3.7.2",
        },
        "models": [
            ModelStatus("单木检测模型", "/models/tree.pt", True, 112.9),
            ModelStatus("米草分割模型", "/models/spartina.pt", True, 60.6),
        ],
    }
    values.update(overrides)
    return EnvironmentSnapshot(**values)


def test_ready_environment_gives_concise_resource_advice():
    assessment = assess_environment(_snapshot())
    assert assessment.level == "ready"
    assert len(assessment.suggestions) == 2
    assert "RTX 4090" in assessment.suggestions[0]
    assert "inspect --full" in assessment.suggestions[1]


def test_cpu_only_environment_reports_advice():
    assessment = assess_environment(_snapshot(gpu_name=None, gpu_memory_gb=None, cuda_version=None))
    assert assessment.level == "ready_with_advice"
    assert any("CUDA" in item for item in assessment.suggestions)


def test_missing_detection_weight_blocks_production():
    assessment = assess_environment(_snapshot(models=[
        ModelStatus("单木检测模型", "/models/missing.pt", False),
        ModelStatus("米草分割模型", "/models/spartina.pt", True, 60.6),
    ]))
    assert assessment.level == "blocked"
    assert any("单木检测权重" in item for item in assessment.suggestions)


def test_forced_cpu_with_gpu_available_is_flagged():
    assessment = assess_environment(_snapshot(device_override="cpu"))
    assert assessment.level == "ready_with_advice"
    assert any("强制使用 CPU" in item for item in assessment.suggestions)


def test_info_command_shows_inspection_and_readiness():
    result = runner.invoke(app, ["info"])
    assert result.exit_code == 0
    assert "当前环境巡检" in result.output
    assert "作业准备度" in result.output
    assert "单木检测模型" in result.output
    assert "米草分割模型" in result.output


def test_info_command_exits_nonzero_when_blocked(monkeypatch):
    from mds_height_invasion.diagnostics import EnvironmentAssessment

    snapshot = _snapshot()
    monkeypatch.setattr("mds_height_invasion.diagnostics.collect_environment", lambda **kwargs: snapshot)
    monkeypatch.setattr(
        "mds_height_invasion.diagnostics.assess_environment",
        lambda value: EnvironmentAssessment("blocked", "环境未就绪", ["缺少核心依赖"]),
    )
    result = runner.invoke(app, ["info"])
    assert result.exit_code == 1
    assert "环境未就绪" in result.output
