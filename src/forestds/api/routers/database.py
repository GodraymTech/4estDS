"""数据库管理路由 (SQLite 工程库管理)。

支持用户多 SQLite 数据库的新增、删除、切换、重命名、导入与导出/备份，
为用户提供从零开始构建干净台账、隔离不同批次/项目数据的能力。
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ... import paths
from ...db.schema import checkpoint_wal, init_db

router = APIRouter(prefix="/database", tags=["database"])

_VALID_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_\-\u4e00-\u9fa5]+$")
SQLITE_HEADER = b"SQLite format 3\x00"


def _clean_name(name: str) -> str:
    raw = name.strip()
    if raw.endswith(".sqlite"):
        raw = raw[:-7]
    if not raw or not _VALID_NAME_PATTERN.match(raw):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="数据库名称不合法，仅支持中文、字母、数字、下划线及减号，且不可包含路径字符",
        )
    return f"{raw}.sqlite"


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _query_stats(db_path: Path) -> dict[str, Any]:
    stats = {
        "tract_count": 0,
        "tiff_count": 0,
        "run_count": 0,
        "is_valid": True,
    }
    if not db_path.is_file():
        return stats
    try:
        with sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True, timeout=2.0) as conn:
            # 检查表是否存在
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "tracts" in tables:
                stats["tract_count"] = conn.execute("SELECT count(*) FROM tracts").fetchone()[0]
            if "tiffs" in tables:
                stats["tiff_count"] = conn.execute("SELECT count(*) FROM tiffs").fetchone()[0]
            if "runs" in tables:
                stats["run_count"] = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
    except Exception:
        stats["is_valid"] = False
    return stats


class DatabaseItem(BaseModel):
    name: str = Field(..., description="数据库文件名 (如 project.sqlite)")
    display_name: str = Field(..., description="展示名称 (去除了 .sqlite 扩展名)")
    is_active: bool = Field(..., description="是否为当前激活数据库")
    size_bytes: int = Field(..., description="文件大小 (字节)")
    size_formatted: str = Field(..., description="人性化格式大小 (如 65.7 MB)")
    updated_at: str = Field(..., description="最后修改时间")
    tract_count: int = Field(0, description="地块数量")
    tiff_count: int = Field(0, description="影像数量")
    run_count: int = Field(0, description="解译运行轮次")
    is_valid: bool = Field(True, description="SQLite 文件完整性")


class DatabaseListOut(BaseModel):
    active_db: str
    databases: list[DatabaseItem]


class DatabaseCreateRequest(BaseModel):
    name: str = Field(..., description="新建数据库名称")
    switch_now: bool = Field(True, description="创建完成后是否立即切换至该库")


class DatabaseSwitchRequest(BaseModel):
    name: str = Field(..., description="要切换的目标数据库文件名")


class DatabaseRenameRequest(BaseModel):
    old_name: str = Field(..., description="原数据库名称")
    new_name: str = Field(..., description="新数据库名称")


class DatabaseImportServerRequest(BaseModel):
    server_path: str = Field(..., description="服务器本地已有的 SQLite 文件路径")
    custom_name: str | None = Field(None, description="自定义保存名称")
    switch_now: bool = Field(False, description="导入后是否立即切换")


@router.get("/list", response_model=DatabaseListOut)
def list_databases() -> DatabaseListOut:
    """列出数据目录下所有 SQLite 数据库，并展示当前激活状态及统计概要。"""
    db_dir = paths.db_dir()
    db_dir.mkdir(parents=True, exist_ok=True)

    active_name = paths.active_db_name()
    default_p = db_dir / "4estds.sqlite"
    if not default_p.exists() and active_name == "4estds.sqlite":
        # 兜底确保默认库存在
        init_db(default_p)

    sqlite_files = sorted(db_dir.glob("*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True)
    items: list[DatabaseItem] = []

    for f in sqlite_files:
        st = f.stat()
        mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        is_cur = (f.name == active_name)
        stats = _query_stats(f)

        items.append(
            DatabaseItem(
                name=f.name,
                display_name=f.stem,
                is_active=is_cur,
                size_bytes=st.st_size,
                size_formatted=_format_size(st.st_size),
                updated_at=mtime,
                tract_count=stats["tract_count"],
                tiff_count=stats["tiff_count"],
                run_count=stats["run_count"],
                is_valid=stats["is_valid"],
            )
        )

    return DatabaseListOut(active_db=active_name, databases=items)


@router.post("/create", response_model=DatabaseItem)
def create_database(req: DatabaseCreateRequest) -> DatabaseItem:
    """新建空白 SQLite 工程数据库并自动初始化全套数据表结构。"""
    filename = _clean_name(req.name)
    target = paths.db_dir() / filename
    if target.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"数据库「{req.name}」已存在，请换一个名称",
        )

    # 初始化全新数据库表结构
    init_db(target)

    if req.switch_now:
        paths.set_active_db_name(filename)

    st = target.stat()
    return DatabaseItem(
        name=filename,
        display_name=target.stem,
        is_active=req.switch_now,
        size_bytes=st.st_size,
        size_formatted=_format_size(st.st_size),
        updated_at=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        tract_count=0,
        tiff_count=0,
        run_count=0,
        is_valid=True,
    )


@router.post("/switch")
def switch_database(req: DatabaseSwitchRequest):
    """切换当前激活使用的数据库。"""
    filename = _clean_name(req.name)
    target = paths.db_dir() / filename
    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"目标数据库「{req.name}」不存在",
        )

    # 切换前确保该数据库已补齐最新架构迁移
    init_db(target)
    paths.set_active_db_name(filename)

    return {
        "status": "ok",
        "active_db": filename,
        "message": f"成功切换到数据库「{target.stem}」",
    }


@router.post("/rename")
def rename_database(req: DatabaseRenameRequest):
    """重命名指定的 SQLite 数据库文件及关联的 WAL / SHM 临时缓存文件。"""
    old_file = _clean_name(req.old_name)
    new_file = _clean_name(req.new_name)

    if old_file == new_file:
        return {"status": "ok", "name": new_file}

    db_dir = paths.db_dir()
    src = db_dir / old_file
    dst = db_dir / new_file

    if not src.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"待重命名数据库「{req.old_name}」不存在",
        )
    if dst.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"目标数据库名称「{req.new_name}」已存在",
        )

    # 若有正在打开的写入，先做一次 passive checkpoint
    try:
        checkpoint_wal(src)
    except Exception:
        pass

    was_active = (paths.active_db_name() == old_file)

    # 重命名主文件
    shutil.move(str(src), str(dst))

    # 同步重命名 wal / shm 文件
    for ext in ("-wal", "-shm"):
        wal_src = db_dir / f"{old_file}{ext}"
        wal_dst = db_dir / f"{new_file}{ext}"
        if wal_src.exists():
            shutil.move(str(wal_src), str(wal_dst))

    # 若被重命名的是当前激活库，同步指针
    if was_active:
        paths.set_active_db_name(new_file)

    return {
        "status": "ok",
        "old_name": old_file,
        "new_name": new_file,
        "active_db": paths.active_db_name(),
    }


@router.delete("/{name}")
def delete_database(name: str):
    """删除指定的数据库文件。当前处于激活状态的库禁止删除。"""
    filename = _clean_name(name)
    db_dir = paths.db_dir()
    target = db_dir / filename

    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"数据库「{name}」不存在",
        )

    if paths.active_db_name() == filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前激活使用的数据库不可删除。请先切换至其他数据库后再执行删除。",
        )

    # 至少保留一个数据库
    sqlite_files = list(db_dir.glob("*.sqlite"))
    if len(sqlite_files) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="系统至少需要保留一个数据库文件，不可全部删除。",
        )

    # 移除文件及关联 wal / shm
    target.unlink(missing_ok=True)
    for ext in ("-wal", "-shm"):
        (db_dir / f"{filename}{ext}").unlink(missing_ok=True)

    return {"status": "ok", "deleted": filename}


@router.get("/download/{name}")
def download_database(name: str):
    """下载导出数据库文件（执行 WAL 归档整理后提供完整二进制流）。"""
    filename = _clean_name(name)
    target = paths.db_dir() / filename
    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"数据库「{name}」不存在",
        )

    try:
        checkpoint_wal(target, mode="TRUNCATE")
    except Exception:
        pass

    return FileResponse(
        path=str(target),
        filename=filename,
        media_type="application/x-sqlite3",
    )


@router.post("/import/upload")
async def import_database_upload(
    file: UploadFile = File(...),
    custom_name: str | None = None,
    switch_now: bool = False,
):
    """通过文件上传方式导入外部 SQLite 数据库。"""
    chosen_name = custom_name.strip() if custom_name and custom_name.strip() else file.filename
    if not chosen_name:
        chosen_name = f"imported_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite"

    filename = _clean_name(chosen_name)
    target = paths.db_dir() / filename
    if target.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"同名数据库「{filename}」已存在，请在导入时指定新名称",
        )

    temp_path = paths.db_dir() / f".tmp_{filename}"
    try:
        with open(temp_path, "wb") as buffer:
            header = await file.read(16)
            if not header.startswith(SQLITE_HEADER):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="上传的文件并非标准的 SQLite 格式数据库文件",
                )
            buffer.write(header)
            while chunk := await file.read(1024 * 1024):
                buffer.write(chunk)

        shutil.move(str(temp_path), str(target))
        init_db(target)
        if switch_now:
            paths.set_active_db_name(filename)

        return {
            "status": "ok",
            "name": filename,
            "is_active": switch_now,
            "message": f"成功导入数据库「{filename}」",
        }
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


@router.post("/import/server-path")
def import_database_server_path(req: DatabaseImportServerRequest):
    """从服务器本地文件路径直接导入或复制 SQLite 数据库。"""
    src = Path(req.server_path).expanduser().resolve()
    if not src.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"指定的文件不存在: {req.server_path}",
        )

    # 校验文件头
    try:
        with open(src, "rb") as f:
            header = f.read(16)
            if not header.startswith(SQLITE_HEADER):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="目标文件并非标准 SQLite 数据库文件",
                )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"读取目标文件失败: {exc}",
        )

    chosen_name = req.custom_name.strip() if req.custom_name and req.custom_name.strip() else src.name
    filename = _clean_name(chosen_name)
    dst = paths.db_dir() / filename

    if dst.resolve() == src.resolve():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="目标数据库已存在于数据目录中，无需重复导入",
        )
    if dst.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"同名数据库「{filename}」已存在，请指定不同的自定义名称",
        )

    shutil.copyfile(str(src), str(dst))
    init_db(dst)
    if req.switch_now:
        paths.set_active_db_name(filename)

    return {
        "status": "ok",
        "name": filename,
        "is_active": req.switch_now,
        "message": f"成功从服务器路径导入数据库「{filename}」",
    }
