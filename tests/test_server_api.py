"""FastAPI 服务端核心接口、路径安全、排队与导出单元测试."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin

from mds_height_invasion.server import DataRoot, ServerSettings, create_app
from mds_height_invasion.service.requests import InvasionRequest


def _make_geotiff(path: Path, *, width: int = 80, height: int = 80, origin_x: float = 500000.0) -> Path:
    data = np.zeros((3, height, width), dtype=np.uint8)
    data[0, :, :] = 30
    data[1, :, :] = 45
    data[2, :, :] = 30
    data[0, 15:65, 15:65] = 35
    data[1, 15:65, 15:65] = 225
    data[2, 15:65, 15:65] = 35
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=3,
        dtype="uint8",
        crs="EPSG:32649",
        transform=from_origin(origin_x, 2300000.0, 0.2, 0.2),
    ) as dst:
        dst.write(data)
    return path


def test_server_health_browse_security_and_upload(tmp_path):
    data_dir = tmp_path / "shared_data"
    data_dir.mkdir()
    img = _make_geotiff(data_dir / "sample.tif")
    secret = tmp_path / "secret.tif"
    _make_geotiff(secret)

    settings = ServerSettings(
        workspace_dir=tmp_path / "ws",
        data_roots=[DataRoot(id="shared", label="共享数据", path=data_dir)],
    )

    with TestClient(create_app(settings)) as client:
        # 1. 健康检查
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        assert body["system_short"] == "mds-HI"
        assert body["system_name"] == "红树林监测与互花米草识别系统"
        assert any(r["id"] == "shared" for r in body["data_roots"])

        # 2. 目录浏览与路径遍历拦截
        browse = client.get("/api/files/browse", params={"root_id": "shared"})
        assert browse.status_code == 200
        names = [e["name"] for e in browse.json()["entries"]]
        assert "sample.tif" in names

        escape = client.get("/api/files/browse", params={"root_id": "shared", "rel_path": "../"})
        assert escape.status_code == 403

        # 3. 预检拦截允许目录外的路径
        bad_preflight = client.post("/api/preflight", json={"operation": "invasion", "image": str(secret)})
        assert bad_preflight.status_code == 403

        # 4. 正常预检
        ok_preflight = client.post("/api/preflight", json={"operation": "invasion", "image": str(img)})
        assert ok_preflight.status_code == 200
        assert ok_preflight.json()["image_info"]["width"] == 80

        # 5. 上传白名单与正常上传
        bad_up = client.post("/api/files/upload", files={"file": ("hack.exe", b"123")})
        assert bad_up.status_code == 400

        with img.open("rb") as fh:
            up = client.post("/api/files/upload", files={"file": ("uploaded.tif", fh.read())}, data={"folder": "demo"})
        assert up.status_code == 200
        assert Path(up.json()["path"]).is_file()


def test_server_preview_overlay_geojson_and_export(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    img = _make_geotiff(data_dir / "site.tif")

    settings = ServerSettings(
        workspace_dir=tmp_path / "ws",
        data_roots=[DataRoot(id="data", label="数据", path=data_dir)],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        # 使用 queue.enqueue + 直接运行 EXG 无权重米草分割快速产出真实成果目录，验证预览、GeoJSON、Overlay、导出全流程
        queue = app.state.queue
        record = queue.enqueue(
            InvasionRequest(image=str(img), run_qc=False),
            name="site",
            title="米草识别 · site.tif",
            operator="测试员",
        )
        task_dir = queue.get_task_dir(record.task_id)

        # 通过真实执行器直接跑一次快速 EXG（不依赖外部权重）来填充成果
        from mds_height_invasion.config import MhiAppConfig
        from mds_height_invasion.pipeline.invasion import run_invasion

        cfg = MhiAppConfig()
        cfg.invasion.weights = None
        cfg.invasion.tile_sizes = [64]
        cfg.invasion.min_patch_area_m2 = 1.0
        summary = run_invasion(img, task_dir.output_dir, cfg, export_format="shp", run_qc_enabled=False)
        task_dir.update(state="succeeded", result={"operation": "invasion", "ok": True, "payload": summary.__dict__})

        # 1. Overview 聚合
        ov = client.get("/api/overview")
        assert ov.status_code == 200
        assert ov.json()["succeeded_tasks"] == 1
        assert ov.json()["total_invasion_patches"] >= 1

        # 2. Preview
        prev = client.get(f"/api/tasks/{record.task_id}/preview")
        assert prev.status_code == 200
        pdata = prev.json()
        assert pdata["overlay_available"] is True
        assert "invasion" in pdata["available_layers"]
        assert len(pdata["bounds"]) == 2

        # 3. Overlay RGBA PNG
        png_res = client.get(f"/api/tasks/{record.task_id}/overlay.png")
        assert png_res.status_code == 200
        assert png_res.content[:8] == b"\x89PNG\r\n\x1a\n"

        # 4. GeoJSON WGS84
        gj_res = client.get(f"/api/tasks/{record.task_id}/geojson/invasion")
        assert gj_res.status_code == 200
        gj = gj_res.json()
        assert gj["type"] == "FeatureCollection"
        assert len(gj["features"]) >= 1

        # 5. HTML 报告 & 导出格式 (shp, geojson, gpkg, package)
        html_res = client.get(f"/api/tasks/{record.task_id}/report-html")
        assert html_res.status_code == 200
        assert "红树林监测与互花米草识别系统" in html_res.text

        shp_res = client.get(f"/api/tasks/{record.task_id}/export/shp")
        assert shp_res.status_code == 200
        out_zip = tmp_path / "shp.zip"
        out_zip.write_bytes(shp_res.content)
        with zipfile.ZipFile(out_zip) as zf:
            names = zf.namelist()
            assert any(n.endswith(".shp") for n in names)
            assert any(n.endswith(".dbf") for n in names)

        gj_exp = client.get(f"/api/tasks/{record.task_id}/export/geojson")
        assert gj_exp.status_code == 200
        assert "FeatureCollection" in gj_exp.text

        gpkg_exp = client.get(f"/api/tasks/{record.task_id}/export/gpkg")
        assert gpkg_exp.status_code == 200
        assert len(gpkg_exp.content) > 1000

        md_exp = client.get(f"/api/tasks/{record.task_id}/export/markdown")
        assert md_exp.status_code == 200
        assert "红树林监测与互花米草识别" in md_exp.text

        html_exp = client.get(f"/api/tasks/{record.task_id}/export/html")
        assert html_exp.status_code == 200
        assert "<html" in html_exp.text

        pkg_res = client.get(f"/api/tasks/{record.task_id}/export/package")
        assert pkg_res.status_code == 200
        pkg_zip = tmp_path / "pkg.zip"
        pkg_zip.write_bytes(pkg_res.content)
        with zipfile.ZipFile(pkg_zip) as zf:
            assert any(n.endswith("ecological_results.gpkg") for n in zf.namelist())


def test_server_queue_create_cancel_and_delete(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    img = _make_geotiff(data_dir / "q.tif")

    settings = ServerSettings(
        workspace_dir=tmp_path / "ws",
        data_roots=[DataRoot(id="data", label="数据", path=data_dir)],
    )
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/tasks",
            json={"operation": "invasion", "image": str(img), "operator": "张工", "run_qc": False},
        )
        assert created.status_code == 200
        task_id = created.json()["task_id"]
        assert created.json()["operator"] == "张工"

        listed = client.get("/api/tasks")
        assert listed.status_code == 200
        assert any(t["task_id"] == task_id for t in listed.json()["tasks"])

        cancelled = client.post(f"/api/tasks/{task_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] in ("cancelled", "succeeded", "failed")

        deleted = client.delete(f"/api/tasks/{task_id}")
        assert deleted.status_code == 200
        assert client.get(f"/api/tasks/{task_id}").status_code == 404
