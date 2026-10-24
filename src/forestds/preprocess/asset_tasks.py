"""资产异步维护任务引擎 (Asset Task Manager)。

支持 COG 转码、外部金字塔 (OVR) 极速构建、文件移动 (MV) 的后台异步执行与真实物理进度追踪。
特性：
- 任务脱离 HTTP 请求在后台安全运行，前端刷新/切换页面任务不中断；
- 支持随时物理强杀 (Process Kill) 并安全清理未完成的垃圾临时文件；
- 任务完成后下沉原子同步更新 SQLite 数据库，避免前端二次重复 patch 竞争；
- 提供物理磁盘空间嗅探 (shutil.disk_usage)，展示总容量、可用容量及预计增量。
"""
from __future__ import annotations

import os
import time
import uuid
import json
import shutil
import threading
import multiprocessing
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Literal
from loguru import logger as log

from ..paths import home_dir
from ..utils.input_inspect import normalize_user_path


TaskType = Literal["convert_cog", "build_ovr", "move_file"]
TaskStatus = Literal["pending", "running", "completed", "failed", "cancelled"]


@dataclass
class AssetTaskState:
    task_id: str
    task_type: TaskType
    phase_id: str
    tiff_id: str
    source_path: str
    target_path: str | None = None
    status: TaskStatus = "pending"
    progress: float = 0.0  # 0.0 ~ 100.0
    elapsed_seconds: float = 0.0
    eta_seconds: float = 0.0
    detail: str = ""
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AssetTaskManager:
    """资产任务管理器单例。"""

    _instance: AssetTaskManager | None = None

    def __new__(cls) -> AssetTaskManager:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._tasks = {}
            cls._instance._processes = {}
            cls._instance._stop_events = {}
            cls._instance._lock = threading.Lock()
        return cls._instance

    @classmethod
    def get_instance(cls) -> AssetTaskManager:
        return cls()

    def __init__(self):
        # 避免反复初始化
        pass

    def get_task(self, task_id: str) -> AssetTaskState | None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task and task.status == "running":
                task.elapsed_seconds = round(time.time() - task.created_at, 1)
            return task

    def get_active_task_for_tiff(self, phase_id: str, tiff_id: str) -> AssetTaskState | None:
        with self._lock:
            for task in reversed(list(self._tasks.values())):
                if task.phase_id == phase_id and task.tiff_id == tiff_id and task.status in ("pending", "running"):
                    task.elapsed_seconds = round(time.time() - task.created_at, 1)
                    return task
            return None

    def list_active_tasks(self) -> list[AssetTaskState]:
        with self._lock:
            active = []
            for task in self._tasks.values():
                if task.status in ("pending", "running"):
                    task.elapsed_seconds = round(time.time() - task.created_at, 1)
                    active.append(task)
            return active

    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task.status not in ("pending", "running"):
                return False

            task.status = "cancelled"
            task.detail = "用户手动取消"
            task.updated_at = time.time()

            # 触发线程取消事件
            event = self._stop_events.get(task_id)
            if event:
                event.set()

            # 物理杀进程
            proc = self._processes.pop(task_id, None)
            if proc and proc.is_alive():
                try:
                    proc.terminate()
                    proc.join(timeout=1.0)
                    if proc.is_alive():
                        proc.kill()
                    log.info("已物理终止资产任务子进程 task_id={} PID={}", task_id, proc.pid)
                except Exception as exc:
                    log.warning("终止资产任务子进程失败: {}", exc)

            # 异步清理脏文件
            target_p = Path(task.target_path) if task.target_path else None
            if target_p and target_p.exists():
                try:
                    target_p.unlink(missing_ok=True)
                    log.info("已清理取消任务残留的半成品文件: {}", target_p)
                except Exception:
                    pass

            return True

    def submit_convert_cog(
        self,
        phase_id: str,
        tiff_id: str,
        source_path: str,
        target_mode: Literal["local", "inplace"] = "local",
        custom_target_dir: str | None = None,
        db_url: str | None = None,
    ) -> AssetTaskState:
        normalized_source = str(Path(normalize_user_path(source_path)).expanduser().resolve())
        src_p = Path(normalized_source)
        if not src_p.is_file():
            raise FileNotFoundError(f"源文件不存在: {src_p}")

        # 确定目标输出路径
        if target_mode == "local":
            if custom_target_dir:
                base_dir = Path(normalize_user_path(custom_target_dir)).expanduser().resolve()
            else:
                base_dir = home_dir() / "storage" / "cogs" / phase_id
            base_dir.mkdir(parents=True, exist_ok=True)
            stem = src_p.stem
            if not stem.endswith("_cog"):
                stem = f"{stem}_cog"
            target_path = str(base_dir / f"{stem}.tif")
        else:
            # inplace: 紧邻原图
            stem = src_p.stem
            if not stem.endswith("_cog"):
                stem = f"{stem}_cog"
            target_path = str(src_p.parent / f"{stem}.tif")

        task_id = f"cog_{uuid.uuid4().hex[:8]}"
        state = AssetTaskState(
            task_id=task_id,
            task_type="convert_cog",
            phase_id=phase_id,
            tiff_id=tiff_id,
            source_path=normalized_source,
            target_path=target_path,
            status="running",
            detail="准备开始 COG 转换...",
        )

        with self._lock:
            self._tasks[task_id] = state
            self._stop_events[task_id] = threading.Event()

        threading.Thread(
            target=self._run_convert_cog_worker,
            args=(state, db_url),
            daemon=True,
        ).start()

        return state

    def submit_build_ovr(
        self,
        phase_id: str,
        tiff_id: str,
        source_path: str,
        db_url: str | None = None,
    ) -> AssetTaskState:
        normalized_source = str(Path(normalize_user_path(source_path)).expanduser().resolve())
        src_p = Path(normalized_source)
        if not src_p.is_file():
            raise FileNotFoundError(f"源文件不存在: {src_p}")

        target_path = f"{normalized_source}.ovr"
        task_id = f"ovr_{uuid.uuid4().hex[:8]}"
        state = AssetTaskState(
            task_id=task_id,
            task_type="build_ovr",
            phase_id=phase_id,
            tiff_id=tiff_id,
            source_path=normalized_source,
            target_path=target_path,
            status="running",
            detail="准备构建外部金字塔 (.ovr)...",
        )

        with self._lock:
            self._tasks[task_id] = state
            self._stop_events[task_id] = threading.Event()

        threading.Thread(
            target=self._run_build_ovr_worker,
            args=(state, db_url),
            daemon=True,
        ).start()

        return state

    def submit_move_file(
        self,
        phase_id: str,
        tiff_id: str,
        source_path: str,
        target_dir: str,
        db_url: str | None = None,
    ) -> AssetTaskState:
        normalized_source = str(Path(normalize_user_path(source_path)).expanduser().resolve())
        src_p = Path(normalized_source)
        if not src_p.is_file():
            raise FileNotFoundError(f"源文件不存在: {src_p}")

        dst_dir = Path(normalize_user_path(target_dir)).expanduser().resolve()
        dst_dir.mkdir(parents=True, exist_ok=True)
        target_path = str(dst_dir / src_p.name)

        task_id = f"mv_{uuid.uuid4().hex[:8]}"
        state = AssetTaskState(
            task_id=task_id,
            task_type="move_file",
            phase_id=phase_id,
            tiff_id=tiff_id,
            source_path=normalized_source,
            target_path=target_path,
            status="running",
            detail="准备移动文件...",
        )

        with self._lock:
            self._tasks[task_id] = state
            self._stop_events[task_id] = threading.Event()

        threading.Thread(
            target=self._run_move_file_worker,
            args=(state, db_url),
            daemon=True,
        ).start()

        return state

    # -------------------------------------------------------------------------
    # 异步执行工作线程
    # -------------------------------------------------------------------------
    def _run_convert_cog_worker(self, state: AssetTaskState, db_url: str | None):
        from .cog import estimate_cog_seconds, _run_cog_subprocess, calculate_exact_effective_ratio
        from ..db.writer import _compute_tiff_metadata
        from ..db.schema import get_db_connection

        src_p = Path(state.source_path)
        out_p = Path(state.target_path)
        stop_event = self._stop_events.get(state.task_id)

        try:
            is_mounted_in = str(src_p).startswith("/mnt/")
            is_target_local = not str(out_p).startswith("/mnt/")

            est_sec = 10.0
            try:
                import rasterio
                with rasterio.open(src_p) as s:
                    est_sec = estimate_cog_seconds(s.width, s.height, 512)
            except Exception:
                pass
            state.eta_seconds = est_sec

            # 如果源文件在挂载盘，但目标是本地，则先拷贝源文件到 /tmp 进行极速转码
            stage_dir: Path | None = None
            exec_in_p = src_p
            exec_out_p = out_p

            if is_mounted_in:
                stage_dir = Path(f"/tmp/4estds_cog_stage_{state.task_id}")
                stage_dir.mkdir(parents=True, exist_ok=True)
                exec_in_p = stage_dir / src_p.name
                state.detail = "正在将图像从磁盘拉至服务器 (1/3)..."
                state.progress = 5.0
                _fast_chunk_copy(src_p, exec_in_p, stop_event, progress_cb=lambda p: self._update_progress(state, 5.0 + p * 0.15))
                if stop_event and stop_event.is_set():
                    return

            if not is_target_local:
                # 目标也是挂载盘，则在 /tmp 中转生成
                if not stage_dir:
                    stage_dir = Path(f"/tmp/4estds_cog_stage_{state.task_id}")
                    stage_dir.mkdir(parents=True, exist_ok=True)
                exec_out_p = stage_dir / out_p.name

            state.detail = "正在计算多级金字塔 (2/3)..."
            state.progress = 20.0

            ctx = multiprocessing.get_context("spawn")
            result_queue = ctx.Queue()
            proc = ctx.Process(
                target=_run_cog_subprocess,
                args=(exec_in_p, exec_out_p, 512, "zstd", "nearest", 256, result_queue),
                daemon=True,
            )
            self._processes[state.task_id] = proc
            proc.start()

            # 监控转码子进程
            start_t = time.time()
            while proc.is_alive():
                if stop_event and stop_event.is_set():
                    proc.terminate()
                    break
                time.sleep(0.5)
                elapsed = time.time() - start_t
                ratio = min(90.0, 20.0 + (elapsed / max(1.0, est_sec)) * 70.0)
                state.progress = round(ratio, 1)
                state.elapsed_seconds = round(time.time() - state.created_at, 1)
                state.eta_seconds = max(1.0, round(est_sec - elapsed, 1))

            proc.join()
            self._processes.pop(state.task_id, None)

            if stop_event and stop_event.is_set():
                state.status = "cancelled"
                return

            if proc.exitcode != 0:
                raise RuntimeError(f"COG 转码子进程异常退出 (exitcode={proc.exitcode})")

            # 如果需要回传挂载盘
            if not is_target_local and exec_out_p.exists():
                state.detail = "正在回传结果至磁盘 (3/3)..."
                state.progress = 90.0
                _fast_chunk_copy(exec_out_p, out_p, stop_event, progress_cb=lambda p: self._update_progress(state, 90.0 + p * 0.08))

            # 完成
            state.progress = 98.0
            state.detail = "转码成功，正在同步数据库台账..."

            # 同步更新数据库
            self._sync_tiff_db_after_cog(state.phase_id, state.tiff_id, str(out_p), db_url)

            state.progress = 100.0
            state.status = "completed"
            state.detail = f"已成功转换为标准 COG: {out_p.name}"
            state.updated_at = time.time()
            log.info("资产任务 [COG] 顺利完成: phase={} tiff={} -> {}", state.phase_id, state.tiff_id, out_p)
        except Exception as exc:
            state.status = "failed"
            state.error = str(exc)
            state.detail = f"转码失败: {exc}"
            state.updated_at = time.time()
            log.error("资产任务 [COG] 失败: {}", exc)
        finally:
            if stage_dir and stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    def _run_build_ovr_worker(self, state: AssetTaskState, db_url: str | None):
        import shutil
        import subprocess
        import threading
        from ..db.schema import get_db_connection
        from .cog import clear_tiff_format_cache

        stop_event = self._stop_events.get(state.task_id)

        src_p = Path(state.source_path).resolve()
        is_mnt = str(src_p).startswith("/mnt/") or "/mnt/" in str(src_p)
        stage_dir: Path | None = None
        exec_target = src_p
        final_ovr = Path(f"{src_p}.ovr")
        tmp_ovr: Path | None = None

        try:
            state.detail = "正在准备构建金字塔..."
            state.progress = 2.0

            # 若为挂载盘，利用软链接在 /tmp 高速原生文件系统暂存生成，消灭 9P 随机写延迟
            if is_mnt:
                stage_dir = Path(f"/tmp/4estds_ovr_stage_{state.task_id}")
                stage_dir.mkdir(parents=True, exist_ok=True)
                tmp_link = stage_dir / src_p.name
                if tmp_link.exists() or tmp_link.is_symlink():
                    tmp_link.unlink()
                tmp_link.symlink_to(src_p)
                exec_target = tmp_link
                tmp_ovr = stage_dir / f"{src_p.name}.ovr"

            cmd = [
                "gdaladdo",
                "-r", "average",
                "--config", "COMPRESS_OVERVIEW", "DEFLATE",
                "--config", "GDAL_TIFF_OVR_BLOCKSIZE", "512",
                "--config", "BIGTIFF_OVERVIEW", "IF_SAFER",
                "--config", "GDAL_CACHEMAX", "1024",
                "--config", "GDAL_NUM_THREADS", "ALL_CPUS",
                "-ro",
                str(exec_target),
                "2", "4", "8", "16", "32", "64", "128", "256",
            ]

            state.detail = "正在计算多级金字塔..."
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )

            # 流式解析 gdaladdo 真实百分比输出: 0...10...20...
            def read_progress():
                buf = ""
                while proc.poll() is None or (proc.stdout and not proc.stdout.closed):
                    try:
                        ch = proc.stdout.read(1) if proc.stdout else ""
                    except Exception:
                        break
                    if not ch:
                        break
                    if ch.isdigit():
                        buf += ch
                    else:
                        if buf:
                            try:
                                val = float(buf)
                                if 0.0 <= val <= 100.0:
                                    target_p = 2.0 + val * (0.86 if is_mnt else 0.95)
                                    self._update_progress(state, target_p)
                            except ValueError:
                                pass
                            buf = ""

            progress_thread = threading.Thread(target=read_progress, daemon=True)
            progress_thread.start()

            start_t = time.time()
            while proc.poll() is None:
                if stop_event and stop_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                time.sleep(0.4)
                state.elapsed_seconds = round(time.time() - start_t, 1)

            progress_thread.join(timeout=1.0)

            if stop_event and stop_event.is_set():
                state.status = "cancelled"
                if tmp_ovr and tmp_ovr.exists():
                    tmp_ovr.unlink(missing_ok=True)
                if final_ovr.exists():
                    final_ovr.unlink(missing_ok=True)
                return

            if proc.returncode != 0:
                stderr = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"gdaladdo 外部金字塔构建失败: {stderr}")

            # 若通过暂存生成，以顺序块流写回目标盘
            if is_mnt and tmp_ovr and tmp_ovr.exists():
                state.detail = "正在回传结果至磁盘..."
                state.progress = 88.0
                _fast_chunk_copy(
                    tmp_ovr,
                    final_ovr,
                    stop_event,
                    progress_cb=lambda p: self._update_progress(state, 88.0 + p * 0.1),
                )
                if stop_event and stop_event.is_set():
                    state.status = "cancelled"
                    if final_ovr.exists():
                        final_ovr.unlink(missing_ok=True)
                    return

            state.progress = 98.0
            state.detail = "正在同步数据库台账..."

            clear_tiff_format_cache()

            # 更新数据库 tiff_type = 'ext_ovr'
            conn = get_db_connection(db_url, timeout=30.0)
            try:
                conn.execute(
                    "UPDATE tiffs SET tiff_type='ext_ovr', updated_at=datetime('now') WHERE phase_id=? AND tiff_id=?",
                    (state.phase_id, state.tiff_id),
                )
                conn.commit()
            finally:
                conn.close()

            state.progress = 100.0
            state.status = "completed"
            state.detail = f"已成功构建外部金字塔: {final_ovr.name}"
            state.updated_at = time.time()
            log.info("资产任务 [OVR] 顺利完成: phase={} tiff={}", state.phase_id, state.tiff_id)
        except Exception as exc:
            state.status = "failed"
            state.error = str(exc)
            state.detail = f"金字塔构建失败: {exc}"
            state.updated_at = time.time()
            log.error("资产任务 [OVR] 失败: {}", exc)
            if final_ovr.exists():
                final_ovr.unlink(missing_ok=True)
        finally:
            if stage_dir and stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    def _run_move_file_worker(self, state: AssetTaskState, db_url: str | None):
        from ..db.schema import get_db_connection
        from ..db.writer import _merge_path_version
        stop_event = self._stop_events.get(state.task_id)

        try:
            src_p = Path(state.source_path)
            dst_p = Path(state.target_path)
            state.detail = "正在迁移文件..."
            state.progress = 10.0

            # 伴生的 .ovr 文件
            ovr_src = Path(f"{src_p}.ovr")
            ovr_dst = Path(f"{dst_p}.ovr")

            # 跨盘复制并更新进度
            _fast_chunk_copy(src_p, dst_p, stop_event, progress_cb=lambda p: self._update_progress(state, 10.0 + p * 0.75))

            if stop_event and stop_event.is_set():
                dst_p.unlink(missing_ok=True)
                state.status = "cancelled"
                return

            # 如果存在伴生 .ovr，也迁移
            if ovr_src.exists():
                state.detail = "正在迁移伴生外部金字塔 (.ovr)..."
                _fast_chunk_copy(ovr_src, ovr_dst, stop_event, progress_cb=lambda p: self._update_progress(state, 85.0 + p * 0.1))
                if stop_event and stop_event.is_set():
                    dst_p.unlink(missing_ok=True)
                    ovr_dst.unlink(missing_ok=True)
                    state.status = "cancelled"
                    return
                ovr_src.unlink(missing_ok=True)

            # 主文件复制完毕，删除源主文件（完成 mv）
            src_p.unlink(missing_ok=True)

            state.progress = 96.0
            state.detail = "文件迁移完成，正在同步数据库台账与版本..."

            # 同步数据库路径与版本
            conn = get_db_connection(db_url, timeout=30.0)
            try:
                row = conn.execute(
                    "SELECT path_versions FROM tiffs WHERE phase_id=? AND tiff_id=?",
                    (state.phase_id, state.tiff_id),
                ).fetchone()
                existing_ver = row["path_versions"] if row else "{}"
                new_ver = _merge_path_version(existing_ver, str(dst_p))

                conn.execute(
                    "UPDATE tiffs SET path_versions=?, file_name=?, updated_at=datetime('now') WHERE phase_id=? AND tiff_id=?",
                    (new_ver, dst_p.stem, state.phase_id, state.tiff_id),
                )
                conn.commit()
            finally:
                conn.close()

            state.progress = 100.0
            state.status = "completed"
            state.detail = f"文件已成功移动至: {dst_p}"
            state.updated_at = time.time()
            log.info("资产任务 [MOVE] 顺利完成: phase={} tiff={} -> {}", state.phase_id, state.tiff_id, dst_p)
        except Exception as exc:
            state.status = "failed"
            state.error = str(exc)
            state.detail = f"移动失败: {exc}"
            state.updated_at = time.time()
            log.error("资产任务 [MOVE] 失败: {}", exc)

    def _update_progress(self, state: AssetTaskState, progress: float):
        state.progress = round(min(99.0, max(state.progress, progress)), 1)
        state.elapsed_seconds = round(time.time() - state.created_at, 1)

    def _sync_tiff_db_after_cog(self, phase_id: str, tiff_id: str, cog_path: str, db_url: str | None):
        from ..db.schema import get_db_connection
        from ..db.writer import _compute_tiff_metadata, _merge_path_version
        from .cog import calculate_exact_effective_ratio

        conn = get_db_connection(db_url, timeout=30.0)
        try:
            row = conn.execute(
                "SELECT tract_phase_pk, path_versions FROM tiffs WHERE phase_id=? AND tiff_id=?",
                (phase_id, tiff_id),
            ).fetchone()
            if not row:
                return

            tp_pk = row["tract_phase_pk"]
            existing_ver = row["path_versions"] or "{}"

            # 安全修复 PosixPath 序列化
            tiff_meta = _compute_tiff_metadata(cog_path, phase_id=phase_id, tract_phase_pk=tp_pk)
            if not tiff_meta:
                return

            exact_ratio = calculate_exact_effective_ratio(cog_path)
            exact_effective_area = None
            if tiff_meta.get("footprint_area_hm2") is not None and exact_ratio:
                exact_effective_area = round(tiff_meta["footprint_area_hm2"] * exact_ratio, 4)

            # 新路径追加到版本
            new_path_ver = _merge_path_version(existing_ver, str(cog_path))

            conn.execute(
                "UPDATE tiffs SET "
                "path_versions=?, tiff_type='COG', "
                "pixel_width=?, pixel_height=?, footprint_area_hm2=?, "
                "area_hm2=?, updated_at=datetime('now') "
                "WHERE phase_id=? AND tiff_id=?",
                (
                    new_path_ver,
                    tiff_meta["pixel_width"],
                    tiff_meta["pixel_height"],
                    tiff_meta.get("footprint_area_hm2"),
                    exact_effective_area,
                    phase_id,
                    tiff_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def _fast_chunk_copy(
    src: Path,
    dst: Path,
    stop_event: threading.Event | None = None,
    progress_cb: Any = None,
    chunk_size: int = 8 * 1024 * 1024,
):
    """带流式分块进度回报的大文件安全复制。"""
    total_size = src.stat().st_size
    copied = 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = Path(str(dst) + f".part_{uuid.uuid4().hex[:6]}")

    with open(src, "rb") as fsrc, open(tmp_dst, "wb") as fdst:
        while True:
            if stop_event and stop_event.is_set():
                break
            buf = fsrc.read(chunk_size)
            if not buf:
                break
            fdst.write(buf)
            copied += len(buf)
            if progress_cb and total_size > 0:
                progress_cb(min(100.0, (copied / total_size) * 100.0))

    if stop_event and stop_event.is_set():
        tmp_dst.unlink(missing_ok=True)
        return

    tmp_dst.replace(dst)


def get_disk_space_info(target_dir: str | Path | None = None) -> dict[str, Any]:
    """返回目标存储路径所在磁盘分区的总容量、已用空间与可用空间。"""
    try:
        p = Path(target_dir).expanduser().resolve() if target_dir else home_dir() / "storage"
        p.mkdir(parents=True, exist_ok=True)
        stat = shutil.disk_usage(p)
        total_gb = round(stat.total / (1024**3), 2)
        used_gb = round(stat.used / (1024**3), 2)
        free_gb = round(stat.free / (1024**3), 2)
        usage_pct = round((stat.used / stat.total) * 100.0, 1) if stat.total > 0 else 0.0

        return {
            "path": str(p),
            "total_bytes": stat.total,
            "used_bytes": stat.used,
            "free_bytes": stat.free,
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "usage_percent": usage_pct,
        }
    except Exception as exc:
        log.warning("获取磁盘空间失败: {}", exc)
        return {
            "path": str(home_dir()),
            "total_bytes": 0,
            "used_bytes": 0,
            "free_bytes": 0,
            "total_gb": 0.0,
            "used_gb": 0.0,
            "free_gb": 0.0,
            "usage_percent": 0.0,
        }
