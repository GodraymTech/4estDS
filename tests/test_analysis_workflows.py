"""空间分析、QC、评估、交付与批处理安全语义的集成测试。"""
from __future__ import annotations

import tempfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Point, box
from typer.testing import CliRunner

from mds_height_invasion.analysis.compare import compare_results
from mds_height_invasion.analysis.evaluate import evaluate_results
from mds_height_invasion.analysis.quality import run_qc
from mds_height_invasion.analysis.results import create_run_manifest, read_json, save_run_manifest
from mds_height_invasion.analysis.spatial import write_vector
from mds_height_invasion.analysis.summarize import summarize_results
from mds_height_invasion.cli import app
from mds_height_invasion.config import MhiAppConfig
from mds_height_invasion.contracts import RunSummary
from mds_height_invasion.export.package import package_results
from mds_height_invasion.pipeline.batch import run_batch_inference
from mds_height_invasion.pipeline.preflight import inspect_image

UTM = "EPSG:32649"
runner = CliRunner()


def _tree_frame(items):
    return gpd.GeoDataFrame(items, geometry="geometry", crs=UTM)


def _tree(x, y, tree_id="T_000001", confidence=0.9):
    return {
        "tree_id": tree_id,
        "species": "TREE",
        "confidence": confidence,
        "crown_w_m": 5.0,
        "crown_l_m": 5.0,
        "crown_area": 25.0,
        "geometry": box(x, y, x + 5, y + 5),
    }


def _summary(run_id="run_test"):
    return RunSummary(
        image_name="site.tif", image_path="/tmp/site.tif", run_id=run_id,
        timestamp="2026-10-24 10:00:00", width_px=100, height_px=100,
        gsd_m=0.1, coverage_area_hm2=1.0, crs_wkt=UTM, valid_area_hm2=1.0,
        tree_count=1, tree_density_per_hm2=1.0,
        tree_crown_summary={"avg_crown_area_m2": 25.0, "canopy_cover_percent": 0.25},
        vector_paths={}, elapsed_seconds=1.0,
    )


def test_inspect_full_and_sampling():
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "image.tif"
        data = np.zeros((3, 100, 100), dtype=np.uint8)
        data[:, 20:80, 20:80] = 100
        with rasterio.open(
            path, "w", driver="GTiff", width=100, height=100, count=3,
            dtype="uint8", crs=UTM, transform=from_origin(500000, 2500000, 1, 1), nodata=0,
        ) as target:
            target.write(data)
        sampled = inspect_image(path, output_dir=Path(tmpdir) / "out")
        exact = inspect_image(path, output_dir=Path(tmpdir) / "out", full=True)
        assert sampled.is_valid and exact.is_valid
        assert exact.scan_mode == "full"
        assert exact.nodata_ratio == pytest.approx(0.64, abs=0.01)
        assert exact.valid_area_hm2 < exact.coverage_area_hm2
        from mds_height_invasion.analysis.spatial import compute_valid_area_hm2, raster_data_footprint
        footprint = raster_data_footprint(path)
        assert footprint.area == pytest.approx(exact.valid_area_hm2 * 10000, rel=0.03)
        assert compute_valid_area_hm2(path, footprint, UTM) == pytest.approx(0.36, rel=0.03)


def test_compare_summarize_qc_evaluate_and_package():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        baseline = _tree_frame([_tree(0, 0, "B_1"), _tree(20, 0, "B_2")])
        current = _tree_frame([_tree(0, 0, "C_1"), _tree(40, 0, "C_2")])
        base_path = write_vector(baseline, root / "baseline_trees.geojson")
        current_path = write_vector(current, root / "current_trees.geojson")

        change = compare_results(base_path, current_path, root / "change", max_distance_m=5)
        assert change["results"]["trees"]["change_counts"] == {"retained": 1, "disappeared": 1, "new": 1}
        assert (root / "change" / "changes.gpkg").exists()

        zones = gpd.GeoDataFrame(
            {"zone_id": ["west", "east"]},
            geometry=[box(-10, -10, 30, 20), box(30, -10, 50, 20)],
            crs=UTM,
        )
        zone_path = write_vector(zones, root / "zones.geojson")
        stats = summarize_results(current_path, root / "stats", zones=zone_path)
        assert stats["zone_count"] == 2
        table = gpd.read_file(root / "stats" / "zonal_statistics.gpkg")
        assert int(table.loc[table.zone_id == "west", "tree_count"].iloc[0]) == 1
        assert int(table.loc[table.zone_id == "east", "tree_count"].iloc[0]) == 1

        qc = run_qc(current_path, root / "qc")
        assert qc.is_valid
        assert (root / "qc" / "qc_report.json").exists()

        truth = gpd.GeoDataFrame(
            {"id": [1, 2]},
            geometry=[Point(2, 2), Point(42, 2)],
            crs=UTM,
        )
        truth_path = write_vector(truth, root / "truth.geojson")
        evaluation = evaluate_results(
            current_path, truth_path, root / "eval",
            confidence_sweep=[0.1, 0.95], max_distance_m=5,
        )
        assert evaluation["best"]["precision"] == 1.0
        assert evaluation["best"]["recall"] == 1.0
        assert evaluation["best"]["confidence_threshold"] == 0.1

        delivered = package_results(current_path, root / "package", create_zip=True)
        assert delivered["qc_status"] in ("passed", "warnings")
        assert (root / "package" / "ecological_results.gpkg").exists()
        assert (root / "package.zip").exists()
        assert any(item["path"].endswith(".gpkg") for item in delivered["files"])


def test_aoi_valid_and_exclude_masks_control_extent_and_clipping():
    from mds_height_invasion.analysis.spatial import clip_tree_observations, resolve_analysis_extent
    from mds_height_invasion.contracts import TreeObservation

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        aoi = write_vector(
            gpd.GeoDataFrame({"id": [1]}, geometry=[box(0, 0, 40, 40)], crs=UTM),
            root / "aoi.geojson",
        )
        valid = write_vector(
            gpd.GeoDataFrame({"id": [1]}, geometry=[box(0, 0, 30, 40)], crs=UTM),
            root / "valid.geojson",
        )
        exclude = write_vector(
            gpd.GeoDataFrame({"id": [1]}, geometry=[box(0, 0, 12, 40)], crs=UTM),
            root / "exclude.geojson",
        )
        extent = resolve_analysis_extent(
            bounds=(0, 0, 100, 100), crs=UTM, aoi=aoi, valid_mask=valid, exclude_mask=exclude,
        )
        assert extent.area == pytest.approx(18 * 40)
        observations = [
            TreeObservation("T1", "TREE", 0.9, (0, 0, 1, 1), crown_geom_geo=box(5, 5, 15, 15)),
            TreeObservation("T2", "TREE", 0.9, (0, 0, 1, 1), crown_geom_geo=box(20, 20, 25, 25)),
            TreeObservation("T3", "TREE", 0.9, (0, 0, 1, 1), crown_geom_geo=box(35, 20, 40, 25)),
            TreeObservation("T4", "TREE", 0.9, (0, 0, 1, 1), crown_geom_geo=box(27, 20, 33, 25)),
        ]
        clipped = clip_tree_observations(observations, extent, UTM)
        assert [item.tree_id for item in clipped] == ["T_000001", "T_000002"]
        assert clipped[0].crown_geom_geo.equals(box(20, 20, 25, 25))
        assert clipped[1].crown_geom_geo.equals(box(27, 20, 30, 25))


def test_summarize_grid_covers_analysis_extent_not_tree_bounds():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir) / "run"
        root.mkdir()
        trees = write_vector(_tree_frame([_tree(0, 0)]), root / "trees.geojson")
        invasion = gpd.GeoDataFrame(
            {"patch_id": ["SP_1"], "species": ["spartina"], "confidence": [0.9], "area_m2": [25.0]},
            geometry=[box(40, 0, 45, 5)], crs=UTM,
        )
        invasion_path = write_vector(invasion, root / "spartina.geojson")
        extent = write_vector(
            gpd.GeoDataFrame({"id": [1]}, geometry=[box(0, 0, 50, 50)], crs=UTM),
            root / "analysis_extent.geojson",
        )
        summary = _summary()
        summary.invasion_patch_count = 1
        summary.invasion_total_area_hm2 = 0.0025
        save_run_manifest(root, create_run_manifest(
            output_dir=root, operation="assess", summary=summary,
            artifacts={"trees": [trees], "invasion": [invasion_path]},
            analysis_extent=extent,
        ))
        stats = summarize_results(root, Path(tmpdir) / "out", grid_size_m=20)
        assert stats["totals"]["tree_count"] == 1
        assert stats["totals"]["invasion_total_area_hm2"] > 0


def test_run_manifest_roundtrip_and_legacy_warning():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        frame = _tree_frame([_tree(0, 0)])
        vector_path = write_vector(frame, root / "trees.geojson")
        summary = _summary()
        manifest = create_run_manifest(
            output_dir=root, operation="infer", summary=summary,
            artifacts={"trees": [vector_path]},
        )
        save_run_manifest(root, manifest)
        assert read_json(root / "run.json")["schema_version"] == "1.0"
        qc = run_qc(root, root / "qc")
        assert qc.layers["trees"]["feature_count"] == 1
        assert not any(issue.code == "LEGACY_RESULT" for issue in qc.issues)
        child = root / "child_manifest.json"
        child.write_text('{"path": "/tmp/.partial/output.geojson"}', encoding="utf-8")
        save_run_manifest(root, create_run_manifest(
            output_dir=root, operation="assess", summary=summary,
            artifacts={"trees": [vector_path], "metadata": [child]},
        ))
        bad_manifest_qc = run_qc(root, root / "qc_bad")
        assert not bad_manifest_qc.is_valid
        assert any(issue.code == "TEMP_PATH_IN_MANIFEST" for issue in bad_manifest_qc.issues)


def test_batch_resume_retry_and_force(monkeypatch):
    import mds_height_invasion.pipeline.batch as batch_module

    calls = []
    failures = {"site_a.tif"}

    def fake_inference(image_path, output_dir, config, **kwargs):
        image_path = Path(image_path)
        calls.append(image_path.name)
        if image_path.name in failures:
            raise RuntimeError("模拟推理失败")
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        vector = write_vector(_tree_frame([_tree(0, 0)]), output / f"{image_path.stem}_trees.geojson")
        csv = output / f"{image_path.stem}_trees.csv"
        csv.write_text("tree_id\nT_000001\n", encoding="utf-8")
        summary = _summary(run_id=kwargs.get("run_id", "test"))
        summary.image_name = image_path.name
        summary.vector_paths = {"vector": str(vector), "csv": str(csv)}
        summary.qc_status = "skipped"
        return summary

    monkeypatch.setattr(batch_module, "run_single_inference", fake_inference)
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        source = root / "images"
        source.mkdir()
        for name in ("site_a.tif", "site_b.tif"):
            with rasterio.open(
                source / name, "w", driver="GTiff", width=20, height=20, count=3,
                dtype="uint8", crs=UTM, transform=from_origin(500000, 2500000, 1, 1),
            ) as target:
                target.write(np.ones((3, 20, 20), dtype=np.uint8))
        output = root / "output"
        first = run_batch_inference(source, output, MhiAppConfig(), generate_report=False)
        assert len(first) == 1
        ledger = read_json(output / "batch.json")
        assert {task["status"] for task in ledger["tasks"]} == {"succeeded", "failed"}

        before_resume = len(calls)
        resumed = run_batch_inference(source, output, MhiAppConfig(), generate_report=False, resume=True)
        assert len(calls) == before_resume + 1  # 仅重跑失败项
        assert len(resumed) == 1

        failures.clear()
        retried = run_batch_inference(source, output, MhiAppConfig(), generate_report=False, retry_failed=True)
        assert len(retried) == 2
        ledger = read_json(output / "batch.json")
        assert all(task["status"] == "succeeded" for task in ledger["tasks"])

        before_force = len(calls)
        forced = run_batch_inference(source, output, MhiAppConfig(), generate_report=False, force=True)
        assert len(calls) == before_force + 2
        assert len(forced) == 2


def test_batch_invasion_rewrites_temp_manifest_paths(monkeypatch):
    import json
    from types import SimpleNamespace
    import mds_height_invasion.pipeline.batch as batch_module

    def fake_inference(image_path, output_dir, config, **kwargs):
        image_path, output = Path(image_path), Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        vector = write_vector(_tree_frame([_tree(0, 0)]), output / f"{image_path.stem}_trees.geojson")
        csv = output / f"{image_path.stem}_trees.csv"
        csv.write_text("tree_id\nT_000001\n", encoding="utf-8")
        summary = _summary(run_id=kwargs.get("run_id", "test"))
        summary.image_name, summary.vector_paths = image_path.name, {"vector": str(vector), "csv": str(csv)}
        return summary

    class FakeSegmenter:
        def __init__(self, **kwargs):
            self.last_artifacts = None

        def segment_image(self, image_path, output_dir, export_format="shp", **kwargs):
            output = Path(output_dir)
            frame = gpd.GeoDataFrame(
                {"patch_id": ["SP_1"], "species": ["spartina"], "confidence": [0.9], "area_m2": [25.0]},
                geometry=[box(0, 0, 5, 5)], crs=UTM,
            )
            vector = write_vector(frame, output / "site_spartina.geojson")
            manifest_path = output / "site_spartina_manifest.json"
            manifest_path.write_text(json.dumps({
                "analysis_extent": str(output / "analysis_extent.geojson"),
                "level_vector_paths": {"1": str(output / "site_spartina_level_1.geojson")},
                "final_vector_path": str(vector),
            }), encoding="utf-8")
            self.last_artifacts = SimpleNamespace(final_vector_path=str(vector), manifest_path=str(manifest_path))
            return [SimpleNamespace(area_hm2=0.0025)]

    monkeypatch.setattr(batch_module, "run_single_inference", fake_inference)
    monkeypatch.setattr(batch_module, "SpartinaSegmenter", FakeSegmenter)
    with tempfile.TemporaryDirectory() as tmpdir:
        source = Path(tmpdir) / "images"
        source.mkdir()
        (source / "site.tif").write_bytes(b"fixture")
        output = Path(tmpdir) / "output"
        summaries = run_batch_inference(
            source, output, MhiAppConfig(), check_invasion=True,
            generate_report=False, run_qc_enabled=True,
        )
        assert len(summaries) == 1
        manifest_path = output / "site" / "site_spartina_manifest.json"
        content = manifest_path.read_text(encoding="utf-8")
        assert ".partial" not in content
        assert str(output / "site") in content


def test_batch_refuses_unmanaged_nonempty_output():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        source = root / "images"
        source.mkdir()
        with rasterio.open(
            source / "site.tif", "w", driver="GTiff", width=20, height=20, count=3,
            dtype="uint8", crs=UTM, transform=from_origin(500000, 2500000, 1, 1),
        ) as target:
            target.write(np.ones((3, 20, 20), dtype=np.uint8))
        output = root / "output"
        output.mkdir()
        (output / "keep.txt").write_text("keep", encoding="utf-8")
        with pytest.raises(FileExistsError):
            run_batch_inference(source, output, MhiAppConfig())
        assert (output / "keep.txt").exists()


def test_new_cli_commands_execute_end_to_end():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        image = root / "site.tif"
        with rasterio.open(
            image, "w", driver="GTiff", width=30, height=30, count=3,
            dtype="uint8", crs=UTM, transform=from_origin(500000, 2500000, 1, 1),
        ) as target:
            target.write(np.full((3, 30, 30), 100, dtype=np.uint8))
        inspected = runner.invoke(app, ["inspect", str(image), "--output", str(root / "inspect"), "--json"])
        assert inspected.exit_code == 0, inspected.output
        assert (root / "inspect" / "inspect_report.json").exists()

        baseline = write_vector(_tree_frame([_tree(0, 0, "B_1")]), root / "baseline_trees.geojson")
        current = write_vector(_tree_frame([_tree(0, 0, "C_1")]), root / "current_trees.geojson")
        compared = runner.invoke(app, ["compare", str(baseline), str(current), "-o", str(root / "change"), "--json"])
        assert compared.exit_code == 0, compared.output
        assert (root / "change" / "change_summary.json").exists()

        packaged = runner.invoke(app, ["package", str(current), "-o", str(root / "delivery"), "--json"])
        assert packaged.exit_code == 0, packaged.output
        assert (root / "delivery" / "package.json").exists()


def test_new_cli_commands_registered():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("inspect", "compare", "summarize", "qc", "evaluate", "package"):
        assert command in result.output


def test_qc_temp_path_rule_ignores_user_folders_named_tmp():
    """用户目录里恰好有名为 tmp 的文件夹时，不应被误判为“清单混入临时路径”。"""
    import json

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir) / "tmp" / "run"
        root.mkdir(parents=True)
        vector_path = write_vector(_tree_frame([_tree(0, 0)]), root / "trees.geojson")
        child = root / "child_manifest.json"
        child.write_text(json.dumps({"path": str(vector_path)}), encoding="utf-8")  # 文本里含 /tmp/
        save_run_manifest(root, create_run_manifest(
            output_dir=root, operation="assess", summary=_summary(),
            artifacts={"trees": [vector_path], "metadata": [child]},
        ))
        report = run_qc(root, root / "qc")
        assert not any(issue.code == "TEMP_PATH_IN_MANIFEST" for issue in report.issues)
        assert report.is_valid
