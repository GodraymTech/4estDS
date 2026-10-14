import io
import zipfile
import pytest
from fastapi.testclient import TestClient
from forestds.api.main import create_app

app = create_app()
client = TestClient(app)

@pytest.fixture
def sample_geojson():
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"species": "红树林", "height": 4.5},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [113.1, 22.1],
                            [113.2, 22.1],
                            [113.2, 22.2],
                            [113.1, 22.2],
                            [113.1, 22.1],
                        ]
                    ],
                },
            }
        ],
    }

def test_custom_vector_crud_lifecycle(sample_geojson):
    # 1. 创建自定义矢量图层
    create_resp = client.post(
        "/api/v1/assets/custom-vectors",
        json={
            "name": "测试红树林保护区边界",
            "category": "redline",
            "geojson": sample_geojson,
            "style_config": {"mode": "single", "defaultColor": "#00f5d4"},
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    layer_id = created["layer_id"]
    assert created["name"] == "测试红树林保护区边界"
    assert created["feature_count"] == 1
    assert "Polygon" in created["geometry_types"]

    # 2. 列出图层列表
    list_resp = client.get("/api/v1/assets/custom-vectors")
    assert list_resp.status_code == 200
    layers = list_resp.json()
    assert any(l["layer_id"] == layer_id for l in layers)

    # 3. 获取图层完整数据
    get_resp = client.get(f"/api/v1/assets/custom-vectors/{layer_id}")
    assert get_resp.status_code == 200
    detail = get_resp.json()
    assert detail["geojson"]["features"][0]["properties"]["species"] == "红树林"

    # 4. 删除图层
    del_resp = client.delete(f"/api/v1/assets/custom-vectors/{layer_id}")
    assert del_resp.status_code == 200

    # 再次读取应 404
    assert client.get(f"/api/v1/assets/custom-vectors/{layer_id}").status_code == 404

def test_export_shapefile_endpoint(sample_geojson):
    resp = client.post(
        "/api/v1/assets/vector/export-shapefile",
        json={
            "name": "test_export_mangrove",
            "geojson": sample_geojson,
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"

    # 验证是否为合法 zip 且包含 .shp, .dbf, .shx 等文件
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith(".shp") for n in names)
        assert any(n.endswith(".dbf") for n in names)
        assert any(n.endswith(".shx") for n in names)
