"""mds-HI 单元测试套件 (单木冠幅形态与入侵物种识别)."""
import tempfile
import json
from pathlib import Path
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Polygon
from typer.testing import CliRunner

from mds_height_invasion.config import MhiAppConfig, load_config
from mds_height_invasion.contracts import DetectionBox, TreeObservation, InvasionPatch, RunSummary
from mds_height_invasion.core.tiler import SlidingWindowTiler, apply_nms, compute_iou
from mds_height_invasion.export.gis import export_tree_observations, export_invasion_patches
from mds_height_invasion.report.charts import EcologicalChartGenerator
from mds_height_invasion.report.renderer import EcologicalReportRenderer
from mds_height_invasion.cli import app

runner = CliRunner()


def test_config_load():
    cfg = load_config()
    assert isinstance(cfg, MhiAppConfig)
    assert cfg.detection.tile_size == 1024
    assert hasattr(cfg, "invasion")
    assert cfg.invasion.tile_levels == 1
    assert cfg.invasion.model_input_size == 1024
    assert not hasattr(cfg, "height")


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


def test_crown_metrics_and_charts():
    # 测试冠幅形态提取与图表生成
    obs_list = [
        TreeObservation(
            tree_id=f"T_{i:03d}",
            class_name="TREE",
            confidence=0.9,
            box_px=(10, 10, 50, 50),
            crown_width_m=2.0 + i * 0.2,
            crown_length_m=2.2 + i * 0.2,
            crown_area_m2=(2.0 + i * 0.2) * (2.2 + i * 0.2),
        )
        for i in range(10)
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        chart_p = Path(tmpdir) / "crown_dist.png"
        res = EcologicalChartGenerator.plot_crown_area_distribution(obs_list, chart_p)
        assert res is not None
        assert chart_p.exists()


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
                crown_length_m=2.3,
                crown_area_m2=4.8,
            )
        ]

        csv_file = export_tree_observations(obs, tmp_p / "test_trees.csv", export_format="csv")
        assert csv_file.exists()

        geojson_file = export_tree_observations(
            obs, tmp_p / "test_trees.geojson", crs_wkt="EPSG:32649", export_format="geojson",
        )
        assert geojson_file.exists()


def test_cli_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "infer" in result.output
    assert "batch" in result.output
    assert "invasion" in result.output
    assert "assess" in result.output
    invasion_help = runner.invoke(app, ["invasion", "--help"])
    assert invasion_help.exit_code == 0
    assert "--tile-levels" in invasion_help.output
    assert "--tile-sizes" in invasion_help.output
    assert "info" in result.output


def test_geo_calc_and_raster_io():
    from shapely.geometry import box
    from mds_height_invasion.utils.geo_calc import (
        compute_pixel_resolution,
        calculate_polygon_metrics,
    )
    from mds_height_invasion.utils.raster_io import (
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
    assert shape_idx > 1.0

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
        # 绿色草甸 (EXG 极高)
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


def test_multiscale_plan_skips_equivalent_small_image_windows():
    from mds_height_invasion.invasion.segmenter import SpartinaSegmenter, resolve_tile_sizes

    assert resolve_tile_sizes(tile_levels=4) == (2048, 4096, 8192, 16384)
    assert resolve_tile_sizes(tile_levels=3) == (2048, 4096, 8192)
    assert resolve_tile_sizes(tile_sizes=[64, 128, 64]) == (64, 128)

    segmenter = SpartinaSegmenter(weights_path=None, tile_sizes=[64, 128, 512])
    levels, skipped = segmenter.build_inference_plan(width=100, height=100)

    assert [level.index for level in levels] == [1, 2]
    assert [level.tile_size for level in levels] == [64, 128]
    assert skipped == [{"index": 3, "tile_size": 512, "reason": "与较小层级窗口完全等效"}]


def test_multiscale_exg_exports_per_level_final_and_manifest():
    from mds_height_invasion.invasion.segmenter import SpartinaSegmenter

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_p = Path(tmpdir)
        image_path = tmp_p / "multiscale.tif"
        transform = from_origin(110.0, 20.0, 0.1, 0.1)
        data = np.zeros((3, 200, 200), dtype=np.uint8)
        data[0, :, :] = 30
        data[1, :, :] = 40
        data[2, :, :] = 30
        data[0, 50:150, 50:150] = 40
        data[1, 50:150, 50:150] = 220
        data[2, 50:150, 50:150] = 40
        with rasterio.open(
            image_path,
            "w",
            driver="GTiff",
            height=200,
            width=200,
            count=3,
            dtype="uint8",
            crs="EPSG:32649",
            transform=transform,
        ) as dst:
            dst.write(data)

        segmenter = SpartinaSegmenter(
            weights_path=None,
            tile_sizes=[64, 128, 512],
            min_patch_area_m2=5.0,
        )
        patches = segmenter.segment_image(image_path, tmp_p / "out", export_format="geojson")

        assert patches
        assert segmenter.last_artifacts is not None
        artifacts = segmenter.last_artifacts
        assert set(artifacts.level_vector_paths) == {1, 2, 3}
        assert Path(artifacts.final_vector_path).exists()
        assert Path(artifacts.manifest_path).exists()
        manifest = json.loads(Path(artifacts.manifest_path).read_text(encoding="utf-8"))
        assert manifest["configured_tile_sizes"] == [64, 128, 512]
        assert manifest["final_patch_count"] == len(patches)
        final_geojson = json.loads(Path(artifacts.final_vector_path).read_text(encoding="utf-8"))
        assert final_geojson["features"]
        assert final_geojson["features"][0]["properties"]["src_lvls"] == "1,2,3"


def test_letterbox_canvas_mask_alignment():
    """方形窗口退化为直接缩放；非方形窗口必须先裁掉 letterbox padding。"""
    from mds_height_invasion.invasion.segmenter import SpartinaSegmenter

    canvas = np.zeros((1024, 1024), dtype=np.uint8)
    canvas[100:200, 300:400] = 1
    square = SpartinaSegmenter._align_canvas_mask_to_tile(canvas, (2048, 2048))
    assert square.shape == (2048, 2048)
    assert square[200:400, 600:800].all()
    assert np.count_nonzero(square) == 200 * 200

    # 2048x3000 窗口 letterbox 到 imgsz=1024 后画布为 704x1024，内容占据第 2..700 行。
    padded = np.zeros((704, 1024), dtype=np.uint8)
    padded[0:2, :] = 1
    assert np.count_nonzero(SpartinaSegmenter._align_canvas_mask_to_tile(padded, (2048, 3000))) == 0

    content = np.zeros((704, 1024), dtype=np.uint8)
    content[2:701, :] = 1
    aligned = SpartinaSegmenter._align_canvas_mask_to_tile(content, (2048, 3000))
    assert aligned.shape == (2048, 3000)
    assert aligned.all()


def test_source_level_attribution_reads_provenance_blocks():
    """最终面的 src_lvls 来自 provenance 位图，且为单次分块扫描。"""
    from mds_height_invasion.invasion.segmenter import SpartinaSegmenter

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_p = Path(tmpdir)
        provenance_path = tmp_p / "provenance.tif"
        transform = from_origin(110.0, 20.0, 0.1, 0.1)
        provenance = np.zeros((200, 200), dtype=np.uint8)
        provenance[0:100, 0:100] = 0b001  # 仅第一层
        provenance[100:200, 100:200] = 0b111  # 三层叠加
        with rasterio.open(
            provenance_path,
            "w",
            driver="GTiff",
            height=200,
            width=200,
            count=1,
            dtype="uint8",
            crs="EPSG:32649",
            transform=transform,
            nodata=0,
            tiled=True,
            blockxsize=64,
            blockysize=64,
        ) as dst:
            dst.write(provenance, 1)

        def pixel_polygon(col0: int, row0: int, col1: int, row1: int):
            return Polygon([
                transform * (col0, row0),
                transform * (col1, row0),
                transform * (col1, row1),
                transform * (col0, row1),
            ])

        patches = [
            InvasionPatch(
                patch_id=f"SP_{index:04d}",
                species="互花米草 (Spartina alterniflora)",
                confidence=0.9,
                area_m2=1.0,
                area_hm2=0.0001,
                perimeter_m=1.0,
                polygon_geo=pixel_polygon(col0, row0, col1, row1),
            )
            for index, (col0, row0, col1, row1) in enumerate(
                [(0, 0, 100, 100), (100, 100, 200, 200)], start=1
            )
        ]

        segmenter = SpartinaSegmenter(weights_path=None, tile_sizes=[64])
        segmenter._attach_source_levels(patches, provenance_path)

        assert patches[0].properties["src_lvls"] == "1"
        assert patches[1].properties["src_lvls"] == "1,2,3"


def test_ecological_report_renderer():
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
            tree_crown_summary={"avg_crown_area_m2": 4.5, "canopy_cover_percent": 15.75},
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
        assert "4.50" in content
