from __future__ import annotations

import os
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from forestds import paths
from forestds.api.main import create_app
from forestds.api.routers.database import SQLITE_HEADER


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("forestds_HOME", str(tmp_path / ".4estDS"))
    app = create_app()
    return TestClient(app)


def test_database_crud_and_switching(client: TestClient, tmp_path: Path):
    # 1. 初始列表
    res = client.get("/api/v1/database/list")
    assert res.status_code == 200
    data = res.json()
    assert data["active_db"] == "4estds.sqlite"
    assert len(data["databases"]) >= 1

    # 2. 新建数据库
    res = client.post("/api/v1/database/create", json={"name": "test_project", "switch_now": True})
    assert res.status_code == 200
    item = res.json()
    assert item["name"] == "test_project.sqlite"
    assert item["is_active"] is True

    # 3. 再次查询确认已切换
    res = client.get("/api/v1/database/list")
    assert res.status_code == 200
    data = res.json()
    assert data["active_db"] == "test_project.sqlite"
    names = [d["name"] for d in data["databases"]]
    assert "test_project.sqlite" in names
    assert "4estds.sqlite" in names

    # 4. 重命名
    res = client.post("/api/v1/database/rename", json={"old_name": "test_project.sqlite", "new_name": "renamed_project"})
    assert res.status_code == 200
    assert res.json()["new_name"] == "renamed_project.sqlite"
    assert res.json()["active_db"] == "renamed_project.sqlite"

    # 5. 切换回 4estds.sqlite
    res = client.post("/api/v1/database/switch", json={"name": "4estds.sqlite"})
    assert res.status_code == 200
    assert res.json()["active_db"] == "4estds.sqlite"

    # 6. 删除 renamed_project.sqlite
    res = client.delete("/api/v1/database/renamed_project.sqlite")
    assert res.status_code == 200

    # 7. 尝试删除当前激活库应报错
    res = client.delete("/api/v1/database/4estds.sqlite")
    assert res.status_code == 400

    # 8. 下载测试
    res = client.get("/api/v1/database/download/4estds.sqlite")
    assert res.status_code == 200
    assert res.content.startswith(SQLITE_HEADER)
