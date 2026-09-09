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


def test_geo_calc_and_raster_io():
    from shapely.geometry import box
    from mds_height_invasion.utils.geo_calc import (
        compute_pixel_resolution,
        calculate_polygon_metrics,
        pixel_box_to_geo_polygon,
    )
    from mds_height_invasion.utils.raster_io import (
        read_raster_metadata,
        compute_exg_index,
    )

    transform = from_origin(110.0, 20.0, 0.05, 0.05)
    crs = rasterio.crs.CRS.from_epsg(32649)  # 投影坐标系 UTM

    gsd_x, gsd_y, px_area = compute_pixel_resolution(transform, crs, 100, 100)
    assert np.isclose(gsd_x, 0.05)
    assert np.isclose(gsd_y, 0.05)
    assert np.isclose(px_area, 0.0025)

    poly = box(0, 0, 10, 10)  # 10x10 = 100 m²
    area, perim, shape_idx = calculate_polygon_metrics(poly, crs)
    assert np.isclose(area, 100.0)
    assert np.isclose(perim, 40.0)
    assert shape_idx > 1.0  # 正方形形状指数约为 40 / (2 * sqrt(pi*100)) ≈ 1.128

    rgb = np.zeros((3, 50, 50), dtype=np.float32)
    rgb[1, :, :] = 100.0  # 纯绿
    exg = compute_exg_index(rgb)
    assert np.all(exg == 200.0)


def test_spartina_segmenter_with_geotiff():
    from mds_height_invasion.invasion.segmenter import SpartinaSegmenter

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_p = Path(tmpdir)
        test_tif = tmp_p / "mock_spartina.tif"
        transform = from_origin(110.0, 20.0, 0.1, 0.1)
        crs = rasterio.crs.CRS.from_epsg(32649)

        # 构造合成遥感影像: 背景暗水体，中间有大片高绿植被
        data = np.zeros((3, 200, 200), dtype=np.uint8)
        data[0, :, :] = 30
        data[1, :, :] = 40
        data[2, :, :] = 30
        # 绿色草甸 (EXG 极高，面积 60x60 = 3600 像元 = 36 m²)
        data[0, 50:110, 50:110] = 40
        data[1, 50:110, 50:110] = 220
        data[2, 50:110, 50:110] = 40

        with rasterio.open(
            test_tif,
            "w",
            driver="GTiff",
            height=200,
            width=200,
            count=3,
            dtype="uint8",
            crs=crs,
            transform=transform,
        ) as dst:
            dst.write(data)

        # 测试 baseline EXG 分割
        segmenter = SpartinaSegmenter(weights_path=None, tile_size=256, min_patch_area_m2=5.0)
        patches = segmenter.segment_image(test_tif, tmp_p / "out_vec", export_format="geojson")

        assert len(patches) > 0
        p0 = patches[0]
        assert p0.area_m2 >= 5.0
        assert "互花米草" in p0.species
        assert (tmp_p / "out_vec" / "mock_spartina_spartina.geojson").exists()


def test_ecological_report_renderer():
    from mds_height_invasion.contracts import RunSummary
    from mds_height_invasion.report.renderer import EcologicalReportRenderer

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_p = Path(tmpdir)
        rep_file = tmp_p / "test_report.md"

        s1 = RunSummary(
            image_name="test_site_a.tif",
            image_path="/path/test_site_a.tif",
            run_id="run_001",
            timestamp="2026-09-10 10:00:00",
            width_px=2000,
            height_px=2000,
            gsd_m=0.05,
            coverage_area_hm2=1.0,
            crs_wkt="EPSG:32649",
            tree_count=350,
            tree_density_per_hm2=350.0,
            tree_height_summary={"mean_m": 2.4, "max_m": 4.1},
            invasion_patch_count=3,
            invasion_total_area_hm2=0.08,
            invasion_ratio_percent=8.0,
            elapsed_seconds=12.5,
        )

        out_path = EcologicalReportRenderer.render_markdown_report([s1], rep_file, total_elapsed_seconds=12.5)
        assert out_path.exists()
        content = out_path.read_text(encoding="utf-8")
        assert "红树林营造林生长监测与入侵物种识别实践应用报告" in content
        assert "test_site_a.tif" in content
        assert "350" in content
        assert "0.080" in content

