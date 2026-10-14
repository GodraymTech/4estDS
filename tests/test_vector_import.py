import json
import sqlite3
import tempfile
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon

from forestds.db.reader import list_tiffs
from forestds.db.schema import init_db
from forestds.db.writer import ensure_tract
from forestds.tasks.vector_import import inspect_vector_file, import_vector_to_tiff


@pytest.fixture
def test_db_env(tmp_path: Path):
    db_file = tmp_path / "test_forestds.db"
    db_url = f"sqlite:///{db_file}"
    init_db(db_url)

    # 创建一个模拟的 TIFF 记录
    # 模拟投影坐标系 (CGCS2000 / 3度带，单位米)
    # Affine(a, b, c, d, e, f): a=0.2, b=0, c=500000, d=0, e=-0.2, f=2500000
    geotransform = [0.2, 0.0, 500000.0, 0.0, -0.2, 2500000.0]
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    # 插入地块与时相
    tract_pk = "tract_test_001"
    tract_phase_pk = "phase_test_001"
    phase_id = "20240501"
    tiff_id = "tif01"
    
    conn.execute(
        "INSERT INTO tracts (tract_pk, region_id, city, county, tract_id, created_at, updated_at) "
        "VALUES (?, 'GD_GZ', '广州市', '黄埔区', '测试地块', datetime('now'), datetime('now'))",
        (tract_pk,),
    )
    conn.execute(
        "INSERT INTO tract_phases (tract_phase_pk, tract_pk, region_id, tract_id, phase_id, updated_at) "
        "VALUES (?, ?, 'GD_GZ', '测试地块', ?, datetime('now'))",
        (tract_phase_pk, tract_pk, phase_id),
    )
    conn.execute(
        "INSERT INTO tiffs (tiff_id, tract_phase_pk, phase_id, file_name, path_versions, tiff_type, footprint_geom, "
        "crs_epsg, geotransform, pixel_width, pixel_height, gsd, area_hm2, created_at, updated_at) "
        "VALUES (?, ?, ?, 'ortho_test', '[\"/data/ortho_test.tif\"]', 'COG', 'POLYGON((500000 2500000, 500400 2500000, 500400 2499600, 500000 2499600, 500000 2500000))', "
        "4547, ?, 2000, 2000, 0.2, 16.0, datetime('now'), datetime('now'))",
        (tiff_id, tract_phase_pk, phase_id, json.dumps(geotransform)),
    )
    conn.commit()
    conn.close()

    return db_url, phase_id, tiff_id


def test_inspect_and_import_vector_point_and_polygon(tmp_path: Path, test_db_env):
    db_url, phase_id, tiff_id = test_db_env

    # 构造一个包含点和面要素的 GeoJSON
    # 点要素在地理坐标 (500100, 2499900)，面要素在 (500200, 2499800)
    pt = Point(500100.0, 2499900.0)
    poly = Polygon([
        (500200.0, 2499800.0),
        (500204.0, 2499800.0),
        (500204.0, 2499804.0),
        (500200.0, 2499804.0),
        (500200.0, 2499800.0),
    ])

    data = {
        "geometry": [pt, poly],
        "species": ["ly", "桉树"],
        "crown_width": [3.0, 4.0],
        "height": [12.5, 18.0],
        "confidence": [0.95, 0.88],
    }
    gdf = gpd.GeoDataFrame(data, crs="EPSG:4547")
    geojson_path = tmp_path / "external_trees.geojson"
    gdf.to_file(geojson_path, driver="GeoJSON")

    # 1. 预检矢量文件
    inspection = inspect_vector_file(geojson_path)
    assert inspection.feature_count == 2
    assert "Point" in inspection.geometry_types
    assert "Polygon" in inspection.geometry_types
    assert inspection.matched_species_col == "species"
    assert inspection.matched_crown_col == "crown_width"
    assert inspection.matched_height_col == "height"

    # 2. 导入矢量成果到 TIFF
    result = import_vector_to_tiff(
        phase_id=phase_id,
        tiff_id=tiff_id,
        vector_path=geojson_path,
        default_crown_diameter_m=2.0,
        db_url=db_url,
    )

    assert result.feature_count == 2
    assert result.point_count == 1
    assert result.polygon_count == 1
    assert len(result.run_id) == 6
    assert "LY" in result.species_counts

    # 3. 验证数据库中 runs 与 observations
    conn = sqlite3.connect(db_url.replace("sqlite:///", ""))
    conn.row_factory = sqlite3.Row
    run_row = conn.execute("SELECT * FROM runs WHERE run_id=?", (result.run_id,)).fetchone()
    assert run_row is not None
    assert run_row["task_type"] == "import"
    assert run_row["model_arch"] == "external_vector"
    assert run_row["status"] == "succeeded"

    tiff_row = conn.execute("SELECT active_run_id FROM tiffs WHERE phase_id=? AND tiff_id=?", (phase_id, tiff_id)).fetchone()
    assert tiff_row["active_run_id"] == result.run_id

    obs_rows = conn.execute("SELECT * FROM tree_observations WHERE run_id=? ORDER BY observation_id", (result.run_id,)).fetchall()
    assert len(obs_rows) == 2
    
    # 验证像素坐标反算 box_px
    for obs in obs_rows:
        box_px = json.loads(obs["box_px"])
        assert len(box_px) == 4
        assert box_px[0] >= 0 and box_px[1] >= 0
        assert box_px[2] > box_px[0] and box_px[3] > box_px[1]
        assert obs["crown_width_geo"] > 0
        assert obs["crown_height_geo"] > 0
        assert obs["crown_area_geo_real"] > 0
    conn.close()

    # 4. 核心诉求验证：验证台账 reader.list_tiffs 返回值
    tiffs = list_tiffs(url=db_url)
    assert len(tiffs) == 1
    target_tiff = tiffs[0]
    
    # 关键属性表现：
    # 1. 无推理状态 (status == "")
    assert target_tiff["status"] == ""
    assert target_tiff["has_detection"] is False
    # 2. 无运行ID (run_id is None)
    assert target_tiff["run_id"] is None
    # 3. 无运行次数 (run_count == 0)
    assert target_tiff["run_count"] == 0
    # 4. 无检测时间 (detected_at is None)
    assert target_tiff["detected_at"] is None
    # 5. 但有株数且保留 active_run_id 供下钻跳转
    assert target_tiff["observation_count"] == 2
    assert target_tiff["active_run_id"] == result.run_id


def test_import_vector_overwrite_protection(tmp_path: Path, test_db_env):
    db_url, phase_id, tiff_id = test_db_env
    conn = sqlite3.connect(db_url.replace("sqlite:///", ""))

    # 模拟该 TIFF 已经有正式推理算法生成的成果 (task_type='infer')
    infer_run_id = "run999"
    now = "2026-10-13T10:00:00"
    conn.execute(
        "INSERT INTO runs (run_id, phase_id, tiff_id, task_type, model_arch, status, started_at, ended_at, created_at) "
        "VALUES (?, ?, ?, 'infer', 'yolov8', 'succeeded', ?, ?, ?)",
        (infer_run_id, phase_id, tiff_id, now, now, now),
    )
    conn.execute(
        "UPDATE tiffs SET active_run_id=? WHERE phase_id=? AND tiff_id=?",
        (infer_run_id, phase_id, tiff_id),
    )
    conn.commit()
    conn.close()

    pt = Point(500100.0, 2499900.0)
    gdf = gpd.GeoDataFrame({"geometry": [pt], "species": ["TREE"]}, crs="EPSG:4547")
    geojson_path = tmp_path / "points.geojson"
    gdf.to_file(geojson_path, driver="GeoJSON")

    # 未开启 force=True 时，必须报错拦截
    with pytest.raises(RuntimeError, match="已有正式推理或复核成果"):
        import_vector_to_tiff(
            phase_id=phase_id,
            tiff_id=tiff_id,
            vector_path=geojson_path,
            force=False,
            db_url=db_url,
        )

    # 开启 force=True 时，允许覆盖替换
    res = import_vector_to_tiff(
        phase_id=phase_id,
        tiff_id=tiff_id,
        vector_path=geojson_path,
        force=True,
        db_url=db_url,
    )
    assert res.feature_count == 1
    assert res.run_id != infer_run_id


def test_parse_vector_to_wgs84_geojson(tmp_path: Path):
    from forestds.tasks.vector_import import parse_vector_to_wgs84_geojson

    pt = Point(113.3, 23.1)
    poly = Polygon([(113.3, 23.1), (113.31, 23.1), (113.31, 23.11), (113.3, 23.11), (113.3, 23.1)])
    gdf = gpd.GeoDataFrame(
        {"name": ["点1", "面1"], "geometry": [pt, poly]},
        crs="EPSG:4326",
    )
    test_geojson = tmp_path / "test_layer.geojson"
    gdf.to_file(test_geojson, driver="GeoJSON")

    res = parse_vector_to_wgs84_geojson(test_geojson)
    assert res.layer_name == "test_layer"
    assert res.feature_count == 2
    assert "Point" in res.geometry_types
    assert "Polygon" in res.geometry_types
    assert res.bbox is not None
    assert len(res.bbox) == 4
    assert res.geojson["type"] == "FeatureCollection"
    assert len(res.geojson["features"]) == 2
