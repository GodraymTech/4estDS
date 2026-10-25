from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_bounds

from forestds.api.main import app
from forestds.contracts import InferenceRequest
from forestds.db.reader import fetch_invasion_patches, list_invasion_tracts, list_runs, list_tiffs
from forestds.db.schema import init_db
from forestds.db.writer import normalize_invasion_tract_id
from forestds.invasion.segmenter import (
    SpartinaSegmenter,
    classify_patch_risk,
    export_invasion_patches,
    resolve_tile_sizes,
)
from forestds.service import run_inference_job


def _create_synthetic_spartina_geotiff(path: Path, width: int = 256, height: int = 256) -> Path:
    """Create a synthetic WGS84 GeoTIFF with two bright green Spartina patches."""
    img = np.zeros((3, height, width), dtype=np.uint8)
    # Mudflat/water background
    img[0, :, :] = 80
    img[1, :, :] = 75
    img[2, :, :] = 70

    # Patch 1 (large green patch)
    img[0, 40:120, 40:130] = 35
    img[1, 40:120, 40:130] = 210
    img[2, 40:120, 40:130] = 45

    # Patch 2 (smaller green patch)
    img[0, 160:210, 150:205] = 40
    img[1, 160:210, 150:205] = 195
    img[2, 160:210, 150:205] = 50

    transform = from_bounds(109.7500, 21.5500, 109.7550, 21.5550, width, height)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=height,
        width=width,
        count=3,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
    ) as dst:
        dst.write(img)
    return path


def test_resolve_tile_sizes_levels_and_custom_exclusivity():
    # Default is level 3 -> (2048, 4096, 8192)
    assert resolve_tile_sizes() == (2048, 4096, 8192)
    assert resolve_tile_sizes(tile_levels=1) == (2048,)
    assert resolve_tile_sizes(tile_levels=2) == (2048, 4096)
    assert resolve_tile_sizes(tile_levels=3) == (2048, 4096, 8192)
    assert resolve_tile_sizes(tile_levels=4) == (2048, 4096, 8192, 16384)

    # Custom --tile-sizes string or list
    assert resolve_tile_sizes(tile_sizes="2048,4096,8192") == (2048, 4096, 8192)
    assert resolve_tile_sizes(tile_sizes=[1024, 2048]) == (1024, 2048)
    assert resolve_tile_sizes(tile_size=4096) == (4096,)

    # Mutual exclusion check
    with pytest.raises(ValueError, match="互斥"):
        resolve_tile_sizes(tile_levels=3, tile_sizes="2048,4096")

    with pytest.raises(ValueError, match="互斥"):
        resolve_tile_sizes(tile_levels=2, tile_size=2048)

    with pytest.raises(ValueError, match="1 到 4"):
        resolve_tile_sizes(tile_levels=5)


def test_normalize_invasion_tract_id():
    assert normalize_invasion_tract_id("廉江红树林") == "廉江红树林"
    assert normalize_invasion_tract_id("入侵种_廉江红树林") == "入侵种_廉江红树林"
    assert normalize_invasion_tract_id("湛江互花米草入侵种监测区") == "湛江互花米草入侵种监测区"
    assert not normalize_invasion_tract_id("", "/tmp/湛江市_廉江市_安铺镇_orthophoto_202604.tif").startswith("入侵种_")



def test_spartina_segmenter_and_export(tmp_path: Path):
    tif_path = _create_synthetic_spartina_geotiff(tmp_path / "spartina_test.tif")
    segmenter = SpartinaSegmenter(
        weights_path="exg",
        tile_sizes="256",
        min_patch_area_m2=5.0,
        conf_threshold=0.25,
        use_mock=True,
    )
    patches = segmenter.segment_image(tif_path, tmp_path / "seg_out", export_format="geojson")
    assert len(patches) >= 2
    for p in patches:
        assert p.area_m2 >= 5.0
        assert p.area_hm2 == pytest.approx(p.area_m2 / 10000.0, rel=1e-2)
        assert p.perimeter_m > 0
        assert p.shape_index >= 1.0
        assert classify_patch_risk(p.area_m2) in ("high", "medium", "low")

    out_geojson = tmp_path / "out.geojson"
    export_invasion_patches(patches, out_geojson, export_format="geojson")
    assert out_geojson.exists()
    fc = json.loads(out_geojson.read_text(encoding="utf-8"))
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == len(patches)


def test_invasion_pipeline_and_api_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("forestds_HOME", str(tmp_path / ".4estDS"))
    init_db()

    tif_path = _create_synthetic_spartina_geotiff(tmp_path / "湛江市_廉江市_安铺镇_20260415.tif")
    req = InferenceRequest(
        image_path=str(tif_path),
        arch="mock",
        task_type="invasion",
        tract_id="廉江安铺",
        phase_id="20260415",
        tile_sizes="256,512",
        min_area_m2=5.0,
        publish=True,
    )
    result = run_inference_job(req)

    assert result["task_type"] == "invasion"
    assert result["tract_id"] == "廉江安铺"
    assert result["invasion_patch_count"] >= 2
    assert result["invasion_total_area_hm2"] > 0

    tracts = list_invasion_tracts()
    assert any(t["tract_id"] == "廉江安铺" for t in tracts)

    tiffs = list_tiffs()
    matched_tiff = next(t for t in tiffs if t["tract_id"] == "廉江安铺")
    assert matched_tiff["invasion_patch_count"] >= 2
    assert "入侵种" in matched_tiff["tag"]
    assert "invasion" in matched_tiff["inferred_types"]
    assert matched_tiff["active_run_model_arch"] in ("mock", "spartina_seg")

    runs = [r for r in list_runs() if r.get("tract_id") == "廉江安铺"]
    assert len(runs) == 1
    assert runs[0]["invasion_patch_count"] >= 2

    collection = fetch_invasion_patches(tract_id="廉江安铺", phase_id="20260415")
    assert collection["summary"]["patch_count"] >= 2

    client = TestClient(app)
    r_tracts = client.get("/api/v1/invasion/tracts")
    assert r_tracts.status_code == 200
    assert any(item["tract_id"] == "廉江安铺" for item in r_tracts.json())

    r_patches = client.get("/api/v1/invasion/patches", params={"tract_id": "廉江安铺", "phase_id": "20260415"})
    assert r_patches.status_code == 200
    patch_data = r_patches.json()
    assert len(patch_data["features"]) >= 2
    first_uid = patch_data["features"][0]["properties"]["patch_uid"]

    # Test status update
    r_patch_status = client.patch(
        f"/api/v1/invasion/patches/{first_uid}",
        json={"management_status": "treating"},
    )
    assert r_patch_status.status_code == 200
    assert r_patch_status.json()["management_status"] == "treating"

    # Test note and tag update via assets API
    r_patch_tiff = client.patch(
        f"/api/v1/assets/tiffs/20260415/{matched_tiff['tiff_id']}",
        json={"note": "互花米草重点监测区", "tag": ["入侵种", "重点监测"]},
    )
    assert r_patch_tiff.status_code == 200
    updated_asset = next(a for a in r_patch_tiff.json() if a["tiff_id"] == matched_tiff["tiff_id"])
    assert updated_asset["note"] == "互花米草重点监测区"
    assert updated_asset["tag"] == ["入侵种", "重点监测"]
    assert "invasion" in updated_asset["inferred_types"]

    # Test export GeoJSON and CSV
    r_exp_geo = client.get("/api/v1/invasion/export", params={"fmt": "geojson", "tract_id": "廉江安铺"})
    assert r_exp_geo.status_code == 200
    assert r_exp_geo.json()["type"] == "FeatureCollection"

    r_exp_csv = client.get("/api/v1/invasion/export", params={"fmt": "csv", "tract_id": "廉江安铺"})
    assert r_exp_csv.status_code == 200
    assert "patch_id" in r_exp_csv.text

    # Test external vector ingest
    r_ingest = client.post(
        "/api/v1/invasion/ingest",
        json={
            "tract_id": "雷州附城",
            "phase_id": "20260501",
            "city": "湛江市",
            "county": "雷州市",
            "species": "互花米草 (Spartina alterniflora)",
            "mode": "replace",
            "geojson": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"confidence": 0.92},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [110.100, 20.900],
                                    [110.102, 20.900],
                                    [110.102, 20.902],
                                    [110.100, 20.902],
                                    [110.100, 20.900],
                                ]
                            ],
                        },
                    }
                ],
            },
        },
    )
    assert r_ingest.status_code == 200
    ingest_res = r_ingest.json()
    assert ingest_res["tract_id"] == "雷州附城"
    assert ingest_res["saved_count"] == 1

