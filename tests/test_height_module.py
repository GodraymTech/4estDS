"""株高与冠体三维体积识别单元测试."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

from mds_height_invasion.config import HeightConfig
from mds_height_invasion.contracts import RunSummary, TreeObservation
from mds_height_invasion.export.gis import export_tree_observations
from mds_height_invasion.height import attach_tree_heights, check_elevation_overlap, resolve_elevation_for_scene
from mds_height_invasion.report.renderer import EcologicalReportRenderer


def _write_raster(path: Path, arr: np.ndarray, *, crs: str = "EPSG:32649", transform=None, nodata=None) -> Path:
    transform = transform or from_origin(500000.0, 2300000.0, 0.1, 0.1)
    count = 1 if arr.ndim == 2 else arr.shape[0]
    h, w = (arr.shape[0], arr.shape[1]) if arr.ndim == 2 else (arr.shape[1], arr.shape[2])
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=w,
        height=h,
        count=count,
        dtype=str(arr.dtype),
        crs=crs,
        transform=transform,
        nodata=nodata,
    ) as dst:
        if arr.ndim == 2:
            dst.write(arr, 1)
        else:
            dst.write(arr)
    return path


def test_attach_heights_dsm_dem_dsm_only_and_chm(tmp_path):
    rgb = np.full((3, 120, 120), 100, dtype=np.uint8)
    dom_path = _write_raster(tmp_path / "site.tif", rgb)

    dem = np.full((120, 120), 1.0, dtype=np.float32)
    dsm = dem.copy()
    dsm[20:45, 20:45] = 4.2  # 树高 3.2m
    dsm[70:95, 70:95] = 6.5  # 树高 5.5m

    chm_true = np.maximum(0.0, dsm - dem).astype(np.float32)
    dsm_path = _write_raster(tmp_path / "site_dsm.tif", dsm, nodata=-9999.0)
    dem_path = _write_raster(tmp_path / "site_dem.tif", dem, nodata=-9999.0)
    chm_path = _write_raster(tmp_path / "site_chm.tif", chm_true, nodata=-9999.0)

    def make_obs():
        return [
            TreeObservation(
                tree_id="T_1",
                class_name="MANGROVE",
                confidence=0.95,
                box_px=(20.0, 20.0, 45.0, 45.0),
                center_geo=(500003.2, 2299996.8),
                crown_geom_geo=box(500002.0, 2299995.5, 500004.5, 2299998.0),
                crown_area_m2=6.25,
            ),
            TreeObservation(
                tree_id="T_2",
                class_name="MANGROVE",
                confidence=0.91,
                box_px=(70.0, 70.0, 95.0, 95.0),
                center_geo=(500008.2, 2299991.8),
                crown_geom_geo=box(500007.0, 2299990.5, 500009.5, 2299993.0),
                crown_area_m2=6.25,
            ),
        ]

    # 1. DSM + DEM
    obs_dd = make_obs()
    s_dd = attach_tree_heights(obs_dd, rgb_path=dom_path, dsm_path=dsm_path, dem_path=dem_path, height_config=HeightConfig(stat="max"))
    assert s_dd["source"] == "dsm_dem"
    assert s_dd["count_with_height"] == 2
    assert obs_dd[0].height_m == pytest.approx(3.2, abs=0.1)
    assert obs_dd[1].height_m == pytest.approx(5.5, abs=0.1)

    # 2. 单独 DSM
    obs_do = make_obs()
    s_do = attach_tree_heights(obs_do, rgb_path=dom_path, dsm_path=dsm_path, height_config=HeightConfig(stat="max"))
    assert s_do["source"] == "dsm_only"
    assert s_do["count_with_height"] == 2
    assert obs_do[0].height_m and obs_do[0].height_m > 2.5
    assert obs_do[1].height_m and obs_do[1].height_m > 4.5

    # 3. 现成 CHM
    obs_chm = make_obs()
    s_chm = attach_tree_heights(obs_chm, rgb_path=dom_path, chm_path=chm_path, height_config=HeightConfig(stat="max"))
    assert s_chm["source"] == "chm"
    assert obs_chm[0].height_m == pytest.approx(3.2, abs=0.1)

    # 4. GIS 导出包含株高与体积字段
    vec = export_tree_observations(obs_dd, tmp_path / "out_trees.geojson", crs_wkt="EPSG:32649", export_format="geojson")
    text = vec.read_text(encoding="utf-8")
    assert '"height_m": 3.2' in text
    assert '"volume_m3":' in text


def test_elevation_overlap_and_batch_resolve(tmp_path):
    dom = _write_raster(tmp_path / "scene_a.tif", np.ones((3, 50, 50), dtype=np.uint8))
    dsm_dir = tmp_path / "dsm"
    dsm_dir.mkdir()
    dsm_ok = _write_raster(dsm_dir / "scene_a_dsm.tif", np.ones((50, 50), dtype=np.float32))
    dsm_far = _write_raster(
        tmp_path / "far_dsm.tif",
        np.ones((50, 50), dtype=np.float32),
        transform=from_origin(700000.0, 2600000.0, 0.1, 0.1),
    )

    assert check_elevation_overlap(dom, dsm_path=dsm_ok) == []
    bad = check_elevation_overlap(dom, dsm_path=dsm_far)
    assert any(item["severity"] == "ERROR" and "不重叠" in item["message"] for item in bad)

    matched = resolve_elevation_for_scene(dom, dsm_dir=dsm_dir)
    assert matched["dsm_path"] == str(dsm_ok)


def test_html_report_renders_self_contained_with_heights(tmp_path):
    summary = RunSummary(
        image_name="xuwen.tif",
        image_path="/data/xuwen.tif",
        run_id="r1",
        timestamp="2026-12-14 10:00:00",
        width_px=1000,
        height_px=1000,
        gsd_m=0.02,
        coverage_area_hm2=1.2,
        crs_wkt="EPSG:32649",
        valid_area_hm2=1.0,
        tree_count=20,
        tree_density_per_hm2=20.0,
        tree_crown_summary={"avg_crown_area_m2": 3.5, "canopy_cover_percent": 12.0},
        tree_height_summary={
            "source": "dsm_only",
            "count_with_height": 20,
            "mean_height_m": 1.85,
            "max_height_m": 3.4,
            "histogram": [{"label": "1–2 m", "count": 14}, {"label": "2–3 m", "count": 6}],
        },
        invasion_patch_count=2,
        invasion_total_area_hm2=0.05,
        invasion_ratio_percent=5.0,
        elapsed_seconds=3.4,
    )
    html_file = EcologicalReportRenderer.render_html_report([summary], tmp_path / "report.html", 3.4)
    html_text = html_file.read_text(encoding="utf-8")
    assert "红树林监测与互花米草识别系统" in html_text
    assert "1.85 m" in html_text
    assert "xuwen.tif" in html_text
    assert "http://" not in html_text and "https://" not in html_text
