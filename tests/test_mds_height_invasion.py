"""mds-HI 单元测试套件."""
import tempfile
from pathlib import Path
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from typer.testing import CliRunner

from mds_height_invasion.config import MhiAppConfig, load_config
from mds_height_invasion.contracts import DetectionBox, HeightMetrics, TreeObservation, InvasionPatch
from mds_height_invasion.core.tiler import SlidingWindowTiler, apply_nms, compute_iou
from mds_height_invasion.height.chm_ops import compute_chm_from_dsm_dem, estimate_chm_from_dsm
from mds_height_invasion.height.estimator import TreeHeightEstimator
from mds_height_invasion.export.gis import export_tree_observations, export_invasion_patches
from mds_height_invasion.cli import app

runner = CliRunner()


def test_config_load():
    cfg = load_config()
    assert isinstance(cfg, MhiAppConfig)
    assert cfg.detection.tile_size == 1024
    assert cfg.height.max_valid_height == 15.0


def test_tiler_and_nms():
    tiler = SlidingWindowTiler(tile_size=512, overlap_rate=0.2)
    windows = tiler.generate_windows(width=1000, height=800)
    assert len(windows) > 0

    # 测试 IOU 与 NMS
    b1 = DetectionBox(10, 10, 50, 50, 0.9, 0, "TREE")
    b2 = DetectionBox(12, 12, 52, 52, 0.8, 0, "TREE")  # 高重合
    b3 = DetectionBox(200, 200, 250, 250, 0.85, 0, "TREE")  # 远距离

    iou = compute_iou(b1, b2)
    assert iou > 0.7

    kept = apply_nms([b1, b2, b3], iou_threshold=0.5)
    assert len(kept) == 2
    assert kept[0].confidence == 0.9
    assert kept[1].confidence == 0.85


def test_chm_operations():
    dsm = np.array([[5.0, 6.0], [7.0, 8.0]], dtype=np.float32)
    dem = np.array([[2.0, 2.0], [2.0, 2.0]], dtype=np.float32)

    chm = compute_chm_from_dsm_dem(dsm, dem, max_valid_height=10.0, min_valid_height=0.1)
    assert chm.shape == (2, 2)
    assert np.allclose(chm, [[3.0, 4.0], [5.0, 6.0]])

    # 测试 DSM 形态学估算
    dsm_large = np.random.uniform(2.0, 8.0, size=(30, 30)).astype(np.float32)
    est_chm = estimate_chm_from_dsm(dsm_large, window_size=5)
    assert est_chm.shape == (30, 30)
    assert np.all(est_chm >= 0.0)


def test_tree_height_estimator():
    # 构建模拟 CHM
    chm_matrix = np.full((100, 100), 2.5, dtype=np.float32)
    # 在中心放置一株高树 (4.2m)
    chm_matrix[40:60, 40:60] = 4.2
    transform = from_origin(110.0, 20.0, 0.0001, 0.0001)
    crs = rasterio.crs.CRS.from_epsg(4326)

    estimator = TreeHeightEstimator(
        chm_arr=chm_matrix,
        transform=transform,
        crs=crs,
        source_name="mock_chm",
        min_valid_height=0.1,
    )

    # 模拟树木检测框 (位于高树区域)
    # minx=110.004, miny=19.994, maxx=110.006, maxy=19.996
    box_geo = (110.004, 19.994, 110.006, 19.996)
    metrics = estimator.sample_tree_height(box_geo)

    assert metrics is not None
    assert metrics.h_max > 4.0
    assert metrics.source == "mock_chm"


def test_gis_export():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_p = Path(tmpdir)
        obs = [
            TreeObservation(
                tree_id="T_001",
                class_name="TREE",
                confidence=0.92,
                box_px=(10, 10, 50, 50),
                center_geo=(110.123, 20.456),
                crown_width_m=2.1,
                crown_height_m=2.3,
                crown_area_m2=4.8,
                properties={"height_m": 3.4, "growth_stage": "近熟林/成熟林 (>2.5m)"},
            )
        ]

        csv_file = export_tree_observations(obs, tmp_p / "test_trees.csv", export_format="csv")
        assert csv_file.exists()

        geojson_file = export_tree_observations(obs, tmp_p / "test_trees.geojson", export_format="geojson")
        assert geojson_file.exists()


def test_cli_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "infer" in result.output
    assert "batch" in result.output
    assert "invasion" in result.output
    assert "info" in result.output
