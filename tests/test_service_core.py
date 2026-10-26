"""service 层单元测试：路径、档位/灵敏度、请求模型、事件流、任务目录、工作区与错误说明。"""
from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from mds_height_invasion.config import MhiAppConfig
from mds_height_invasion.progress import Cancelled
from mds_height_invasion.service import (
    AssessRequest,
    BatchRequest,
    InferRequest,
    InvasionRequest,
    build_effective_config,
    explain,
    explain_message,
    parse_request,
    request_error_message,
    summarize_config,
)
from mds_height_invasion.service import paths
from mds_height_invasion.service.cli_command import build_cli_command
from mds_height_invasion.service.events import EventTail, EventWriter, JsonlReporter
from mds_height_invasion.service.presets import (
    PROFILE_KEYS,
    PROFILES,
    SENSITIVITIES,
    SENSITIVITY_KEYS,
)
from mds_height_invasion.service.requests import REQUEST_TYPES
from mds_height_invasion.service.tasks import TaskStore, now_iso
from mds_height_invasion.service.workspace import (
    LockInfo,
    Scheme,
    Workspace,
    WorkspaceBusy,
    WorkspaceError,
    boot_id,
    last_workspace,
    remember_workspace,
    worker_alive,
)


# ------------------------------------------------------------------ paths
@pytest.mark.parametrize("source, expected", [
    (r"D:\数据\a.tif", "/mnt/d/数据/a.tif"),
    ("d:/data/a.tif", "/mnt/d/data/a.tif"),
    ("C:", "/mnt/c"),
    ("C:\\", "/mnt/c"),
    ('  "D:\\a b\\c.tif"  ', "/mnt/d/a b/c.tif"),
    ("'D:\\a b\\c.tif'", "/mnt/d/a b/c.tif"),
    ("file:///D:/data/a%20b.tif", "/mnt/d/data/a b.tif"),
    ("/home/ray/x.tif", "/home/ray/x.tif"),
])
def test_to_native_accepts_windows_posix_quotes_and_uri(source, expected):
    assert paths.to_native(source, mount_root="/mnt/", distro="Ubuntu") == Path(expected)


def test_wsl_internal_unc_paths_and_other_distro_rejected():
    assert paths.to_native(r"\\wsl.localhost\Ubuntu\home\ray\x", mount_root="/mnt/", distro="Ubuntu") == Path("/home/ray/x")
    assert paths.to_native(r"\\wsl$\Ubuntu\home\ray", mount_root="/mnt/", distro="Ubuntu") == Path("/home/ray")
    with pytest.raises(paths.PathError, match="另一个 WSL"):
        paths.to_native(r"\\wsl.localhost\Debian\home\x", mount_root="/mnt/", distro="Ubuntu")
    with pytest.raises(paths.PathError, match="网络共享"):
        paths.to_native(r"\\server\share\x.tif", mount_root="/mnt/", distro="Ubuntu")
    with pytest.raises(paths.PathError):
        paths.to_native("   ")


def test_custom_automount_root_is_respected():
    assert paths.windows_to_wsl(r"E:\x\y", mount_root="/windir/") == "/windir/e/x/y"
    assert paths.wsl_to_windows("/windir/e/x/y", mount_root="/windir/") == r"E:\x\y"


def test_display_uses_windows_style_only_on_wsl():
    kwargs = {"mount_root": "/mnt/", "distro": "Ubuntu"}
    assert paths.to_display("/mnt/d/数据/a.tif", wsl=True, **kwargs) == r"D:\数据\a.tif"
    assert paths.to_display("/mnt/d", wsl=True, **kwargs) == "D:\\"
    assert paths.to_display("/home/ray/x", wsl=True, **kwargs) == r"\\wsl.localhost\Ubuntu\home\ray\x"
    assert paths.to_display("/mnt/d/a", wsl=False, **kwargs) == "/mnt/d/a"


def test_ntfs_name_helpers():
    assert paths.name_issues("ok.tif") == []
    assert any("不允许的字符" in item for item in paths.name_issues("a:b.tif"))
    assert any("保留名" in item for item in paths.name_issues("CON"))
    assert any("结尾" in item for item in paths.name_issues("name."))
    assert paths.sanitize_name('a:b*c?.tif ') == "a_b_c_.tif"
    assert paths.sanitize_name("   ", fallback="任务") == "任务"
    assert paths.sanitize_name("x" * 100, max_len=10) == "x" * 10
    assert paths.sanitize_name("CON").startswith("_")
    assert paths.path_length_issue("D:\\" + "a" * 300) is not None
    assert paths.path_length_issue("D:\\short") is None


def test_windows_drives_lists_single_letter_directories(tmp_path):
    for name in ("c", "d", "wsl", "x"):
        (tmp_path / name).mkdir()
    (tmp_path / "e").write_text("not a dir")
    assert paths.windows_drives(str(tmp_path)) == [("C:", tmp_path / "c"), ("D:", tmp_path / "d"), ("X:", tmp_path / "x")]


# ------------------------------------------------------ 档位 / 灵敏度 / 请求
def test_profile_and_sensitivity_tables_do_not_overlap():
    assert all(set(choice.overrides) <= PROFILE_KEYS for choice in PROFILES.values())
    assert all(set(choice.overrides) <= SENSITIVITY_KEYS for choice in SENSITIVITIES.values())
    assert not (PROFILE_KEYS & SENSITIVITY_KEYS)


def test_standard_equals_base_config_and_profile_never_changes_result_caliber():
    base = MhiAppConfig()
    standard = build_effective_config(base, AssessRequest(image="a.tif", profile="standard", sensitivity="standard"))
    # 除“权重路径被绝对化”外，标准档与基础配置完全一致
    assert standard.model_copy(update={"detection": base.detection, "invasion": base.invasion}) == base
    assert standard.detection.model_dump(exclude={"weights"}) == base.detection.model_dump(exclude={"weights"})
    assert standard.invasion.model_dump(exclude={"weights"}) == base.invasion.model_dump(exclude={"weights"})
    for profile in ("fast", "fine"):
        config = build_effective_config(base, AssessRequest(image="a.tif", profile=profile))
        assert config.detection.conf_threshold == base.detection.conf_threshold
        assert config.invasion.conf_threshold == base.invasion.conf_threshold
        assert config.invasion.min_patch_area_m2 == base.invasion.min_patch_area_m2
    for sensitivity in ("strict", "loose"):
        config = build_effective_config(base, AssessRequest(image="a.tif", sensitivity=sensitivity))
        assert config.detection.overlap_rate == base.detection.overlap_rate
        assert config.invasion.tile_levels == base.invasion.tile_levels
        assert config.invasion.overlap_rate == base.invasion.overlap_rate


def test_profile_values_and_explicit_overrides_precedence():
    base = MhiAppConfig()
    fine = build_effective_config(base, AssessRequest(image="a.tif", profile="fine", sensitivity="strict"))
    assert fine.detection.overlap_rate == 0.30 and fine.invasion.tile_levels == 3
    assert fine.detection.conf_threshold == 0.35 and fine.invasion.min_patch_area_m2 == 20.0
    # 显式参数优先于档位
    explicit = build_effective_config(base, AssessRequest(image="a.tif", profile="fine", invasion_tile_levels=2))
    assert explicit.invasion.tile_levels == 2 and explicit.invasion.tile_sizes is None
    custom = build_effective_config(base, InvasionRequest(image="a.tif", tile_sizes=[512, 1024], profile="fine"))
    assert custom.invasion.tile_sizes == [512, 1024]
    assert dict(summarize_config(custom))["米草分割尺度"].startswith("512px + 1024px")


def test_tile_levels_cap_is_four():
    assert build_effective_config(MhiAppConfig(), InvasionRequest(image="a.tif", tile_levels=4)).invasion.tile_levels == 4
    with pytest.raises(ValidationError) as excinfo:
        InvasionRequest(image="a.tif", tile_levels=5)
    assert "1 到 4" in request_error_message(excinfo.value)


def test_scale_options_are_mutually_exclusive_with_original_message():
    for request_type, fields in (
        (InvasionRequest, {"image": "a.tif", "tile_levels": 2, "tile_size": 512}),
        (AssessRequest, {"image": "a.tif", "invasion_tile_levels": 2, "invasion_tile_sizes": [512]}),
        (BatchRequest, {"input_dir": "d", "invasion_tile_size": 512, "invasion_tile_sizes": [512]}),
    ):
        with pytest.raises(ValidationError) as excinfo:
            request_type(**fields)
        assert request_error_message(excinfo.value) == "--tile-levels、--tile-sizes、--tile-size 三者只能指定一个"


def test_range_validation_and_unknown_fields_rejected():
    with pytest.raises(ValidationError):
        InferRequest(image="a.tif", conf_threshold=1.5)
    with pytest.raises(ValidationError):
        InferRequest(image="a.tif", overlap_rate=1.0)
    with pytest.raises(ValidationError):
        InferRequest(image="a.tif", no_such_field=1)


def test_model_dir_resolves_relative_weights(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    detector = models / "m07-yolo26x-7d20f-det-2cls-e152_baseTrain15.pt"
    detector.write_bytes(b"x")
    request = InferRequest(image="a.tif", model_dir=str(models))
    config = build_effective_config(MhiAppConfig(), request)
    assert config.detection.weights == str(detector)
    assert config.invasion.weights == str(models / "m08-spartina-yolo26l-seg.pt")  # 不存在也指向模型目录


def test_default_weights_are_absolute_and_independent_of_cwd(tmp_path, monkeypatch):
    """worker 的工作目录是任务目录：生效配置里的权重必须是绝对路径，且从任何目录启动结果一致。"""
    from mds_height_invasion.service.tuning import PROJECT_ROOT

    monkeypatch.chdir(tmp_path)
    config = build_effective_config(MhiAppConfig(), InferRequest(image="a.tif"))
    for weights in (config.detection.weights, config.invasion.weights):
        assert Path(weights).is_absolute()
    expected = PROJECT_ROOT / MhiAppConfig().detection.weights
    if expected.is_file():  # 开发机上存在默认模型时，必须按项目根目录找到它
        assert config.detection.weights == str(expected)


def test_summarize_config_only_lists_models_the_operation_uses():
    config = MhiAppConfig()
    infer_rows = dict(summarize_config(config, "infer"))
    assert "单木模型" in infer_rows and "米草模型" not in infer_rows and "米草识别灵敏度" not in infer_rows
    invasion_rows = dict(summarize_config(config, "invasion"))
    assert "米草模型" in invasion_rows and "单木模型" not in invasion_rows
    assert {"单木模型", "米草模型"} <= set(dict(summarize_config(config, "assess")))
    assert "米草模型" not in dict(summarize_config(config, "batch"))
    assert "米草模型" in dict(summarize_config(config, "batch", check_invasion=True))


MINIMAL = {
    "inspect": {"image": "a.tif"},
    "infer": {"image": "a.tif"},
    "invasion": {"image": "a.tif"},
    "assess": {"image": "a.tif"},
    "batch": {"input_dir": "dir"},
    "compare": {"baseline": "a", "current": "b", "output": "o"},
    "summarize": {"source": "s", "output": "o"},
    "qc": {"source": "s"},
    "evaluate": {"predictions": "p", "ground_truth": "g", "output": "o"},
    "package": {"source": "s", "output": "o"},
    "info": {},
}


def test_every_operation_roundtrips_and_has_cli_command():
    assert set(MINIMAL) == set(REQUEST_TYPES)
    for operation, data in MINIMAL.items():
        request = parse_request(operation, data)
        assert parse_request(operation, request.to_payload()) == request
        assert build_cli_command(request).startswith(f"mhi-cli {operation}")
    with pytest.raises(ValueError, match="未知操作"):
        parse_request("nope", {})


def test_frozen_request_references_config_and_cli_command_is_reproducible():
    request = AssessRequest(
        image="/mnt/d/数据/a b.tif", output="/mnt/d/ws/成果/x/output",
        profile="fine", sensitivity="loose", model_dir="/models", tile_size=2048,
    )
    frozen = request.frozen_with_config("/mnt/d/ws/成果/x/config.yaml")
    assert (frozen.profile, frozen.sensitivity, frozen.model_dir, frozen.tile_size) == (None, None, None, None)
    assert frozen.config_file == "/mnt/d/ws/成果/x/config.yaml"
    command = build_cli_command(frozen, config_path=frozen.config_file)
    # shlex.quote 会给含中文/空格的路径加单引号，粘贴到 shell 中仍然有效
    assert command == (
        "mhi-cli assess '/mnt/d/数据/a b.tif' -o '/mnt/d/ws/成果/x/output' -c '/mnt/d/ws/成果/x/config.yaml'"
    )


def test_cli_command_flags_and_negations():
    batch = BatchRequest(input_dir="/data/in", output="/data/out", check_invasion=True, resume=True,
                         generate_report=False, run_qc=False, invasion_tile_sizes=[512, 1024])
    command = build_cli_command(batch)
    for token in ("--check-invasion", "--resume", "--no-report", "--no-qc", "--invasion-tile-sizes 512,1024"):
        assert token in command
    assert "--force" not in command and "--retry-failed" not in command


# ------------------------------------------------------------------ 错误说明
def test_explain_translates_common_failures():
    assert explain(Cancelled()).title == "任务已取消"
    assert explain(FileNotFoundError("找不到正射影像文件: x.tif")).title == "找不到影像文件"
    assert explain(FileNotFoundError("栅格影像文件不存在: /x.tif")).title == "找不到影像文件"
    assert explain(FileNotFoundError("找不到指定的模型权重文件: m.pt")).title == "找不到模型权重文件"
    assert explain(FileExistsError("交付目录必须为空")).title == "输出位置已有内容"
    assert explain(MemoryError()).title == "内存不足"
    assert explain(PermissionError("denied")).title == "没有访问权限"
    assert explain(OSError(errno.ENOSPC, "No space left")).title == "磁盘空间不足"
    assert explain(ValueError("AOI 与影像有效观测区没有交集")).title == "分析范围与影像没有重叠"
    assert explain(RuntimeError("单木成果 QC 未通过: /x/qc_report.md")).title == "成果质检未通过"
    assert explain(RuntimeError("CUDA out of memory. Tried to allocate")).title == "显存不足"
    unknown = explain(KeyError("weird"))
    assert unknown.title == "运行失败" and "诊断包" in unknown.hint and "KeyError" in unknown.detail
    assert explain_message("目录中没有匹配 *.tif 的影像: /x").title == "文件夹里没有符合条件的影像"


# ------------------------------------------------------------------ 事件流
class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_jsonl_reporter_throttles_advance_but_always_emits_completion(tmp_path):
    clock = FakeClock()
    writer = EventWriter(tmp_path / "events.jsonl")
    reporter = JsonlReporter(writer, min_interval=1.0, clock=clock)
    reporter.overall(0, 3, "第 1 景")
    reporter.stage("检测", total=100)
    for done in range(1, 50):
        reporter.advance(done, 100)  # 同一时刻的大量调用只会写出第一条
    clock.now += 2.0
    reporter.advance(60, 100)
    reporter.advance(100, 100)  # 完成必写
    reporter.message("WARNING", "注意")
    writer.close()
    events = EventTail(tmp_path / "events.jsonl").read_all()
    types = [event["type"] for event in events]
    assert types.count("advance") == 3 and types[0] == "overall" and types[-1] == "message"
    assert events[-2]["done"] == 100


def test_event_tail_handles_partial_lines_and_truncation(tmp_path):
    path = tmp_path / "events.jsonl"
    tail = EventTail(path)
    assert tail.poll() == []  # 文件还不存在
    with path.open("ab") as stream:
        stream.write(b'{"type": "stage", "label": "a"}\n{"type": "adv')
    assert [event["type"] for event in tail.poll()] == ["stage"]
    with path.open("ab") as stream:
        stream.write(b'ance", "done": 1}\nnot json\n')
    assert [event["type"] for event in tail.poll()] == ["advance"]
    path.write_bytes(b'{"type": "final"}\n')  # 被重建（比偏移量短）
    assert [event["type"] for event in tail.poll()] == ["final"]


# ------------------------------------------------------------------ 工作区
def test_workspace_init_open_and_settings(tmp_path):
    root = tmp_path / "工作区"
    workspace = Workspace.init(root, model_dir="/models")
    for directory in (workspace.tasks_dir, workspace.logs_dir, workspace.schemes_dir, workspace.packs_dir, workspace.tmp_dir):
        assert directory.is_dir()
    assert Workspace.is_workspace(root)
    reopened = Workspace.open(root)
    assert reopened.load_settings().model_dir == "/models"
    reopened.update_settings(theme="mangrove-light")
    assert Workspace.open(root).load_settings().theme == "mangrove-light"
    with pytest.raises(WorkspaceError, match="不是 mhi 工作区"):
        Workspace.open(tmp_path / "other")
    (root / "workspace.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="损坏"):
        Workspace.open(root)


def test_workspace_init_reports_unwritable_location(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(WorkspaceError, match="无法在该位置创建工作区"):
        Workspace.init(blocker / "inside")


def test_run_lock_exclusion_release_and_stale_detection(tmp_path):
    workspace = Workspace.init(tmp_path / "ws")
    lock = workspace.acquire_lock("task-1", "米草识别")
    assert workspace.active_lock().task_id == "task-1"
    with pytest.raises(WorkspaceBusy, match="米草识别"):
        workspace.acquire_lock("task-2", "第二个任务")
    lock.heartbeat()
    lock.release()
    assert workspace.active_lock() is None and not workspace.lock_path.exists()

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    now = time.time()
    stale_cases = {
        "dead pid": LockInfo(pid=dead.pid, boot_id=boot_id(), task_id="old", started_at=now, heartbeat=now),
        "other boot": LockInfo(pid=os.getpid(), boot_id="other-boot", task_id="old", started_at=now, heartbeat=now),
        "old heartbeat": LockInfo(pid=os.getpid(), boot_id=boot_id(), task_id="old", started_at=now, heartbeat=now - 3600),
    }
    for name, info in stale_cases.items():
        if name == "other boot" and not boot_id():
            continue
        workspace.lock_path.write_text(info.model_dump_json(), encoding="utf-8")
        assert workspace.lock_is_stale(info), name
        replaced = workspace.acquire_lock("fresh", "新任务")  # 陈旧锁被自动接管
        assert workspace.active_lock().task_id == "fresh"
        replaced.release()
    workspace.lock_path.write_text("{corrupt", encoding="utf-8")
    workspace.acquire_lock("after-corrupt").release()


def test_release_does_not_remove_someone_elses_lock(tmp_path):
    workspace = Workspace.init(tmp_path / "ws")
    lock = workspace.acquire_lock("mine")
    other = LockInfo(pid=os.getpid(), boot_id=boot_id(), task_id="theirs", started_at=time.time(), heartbeat=time.time())
    workspace.lock_path.write_text(other.model_dump_json(), encoding="utf-8")
    lock.release()
    assert workspace.read_lock().task_id == "theirs"


def test_schemes_roundtrip_and_remembered_workspace(tmp_path, monkeypatch):
    workspace = Workspace.init(tmp_path / "ws")
    scheme = Scheme(name="严格 · 精细/试验", profile="fine", sensitivity="strict",
                    advanced={"detection.conf_threshold": 0.4}, note="示例")
    path = workspace.save_scheme(scheme)
    assert path.suffix == ".yaml" and "/" not in path.name.replace(str(path.parent), "")
    loaded = workspace.list_schemes()
    assert [(item.profile, item.sensitivity, item.advanced) for item in loaded] == [("fine", "strict", {"detection.conf_threshold": 0.4})]
    workspace.delete_scheme(scheme.name)
    assert workspace.list_schemes() == []

    monkeypatch.setattr("mds_height_invasion.service.workspace._app_state_path", lambda: tmp_path / "state" / "app.json")
    assert last_workspace() is None
    remember_workspace(workspace.root)
    assert last_workspace() == workspace.root
    (workspace.root / "workspace.json").unlink()
    assert last_workspace() is None  # 指向的目录已不再是工作区


# ------------------------------------------------------------------ 任务目录
def test_task_store_allocate_initialize_list_and_unique_names(tmp_path):
    workspace = Workspace.init(tmp_path / "ws")
    store = TaskStore(workspace.tasks_dir)
    first = store.allocate("assess", "样区 A:1")
    second = store.allocate("assess", "样区 A:1")
    assert first.path != second.path and first.output_dir.is_dir() and not any(first.output_dir.iterdir())
    assert "综合评估" in first.task_id and ":" not in first.task_id
    request = AssessRequest(image="/mnt/d/a.tif", output=str(first.output_dir))
    record = store.initialize(first, request, title="综合评估 · a.tif", params=[("速度档位", "标准")],
                              cli="mhi-cli assess a.tif", app_version="1.0.0")
    assert record.state == "queued" and record.params == [["速度档位", "标准"]]
    envelope = json.loads(first.request_file.read_text(encoding="utf-8"))
    assert envelope["operation"] == "assess" and envelope["request"]["image"] == "/mnt/d/a.tif"
    listed = [task.task_id for task, _ in store.list_tasks()]
    assert listed == [first.task_id]  # 第二个目录没有 task.json，被跳过
    (store.tasks_dir / "broken").mkdir()
    (store.tasks_dir / "broken" / "task.json").write_text("{bad", encoding="utf-8")
    assert len(store.list_tasks()) == 1


def test_recover_interrupted_only_touches_tasks_without_a_live_worker(tmp_path):
    workspace = Workspace.init(tmp_path / "ws")
    store = TaskStore(workspace.tasks_dir)
    request = AssessRequest(image="a.tif")

    def make(name, state, pid):
        task = store.allocate("assess", name)
        store.initialize(task, request, title=name, params=[], cli=None, app_version="t")
        task.update(state=state, pid=pid)
        return task

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    crashed = make("crashed", "running", dead.pid)
    reused = make("pid-reused", "running", os.getpid())  # 进程活着，但不是 worker
    finished = make("finished", "succeeded", None)
    queued = make("queued", "queued", None)
    assert not worker_alive(os.getpid())
    recovered = store.recover_interrupted()
    assert set(recovered) == {crashed.task_id, reused.task_id, queued.task_id}
    record = crashed.load()
    assert record.state == "interrupted" and record.error.title == "任务被中断" and record.finished_at
    assert finished.load().state == "succeeded"
    assert now_iso() >= record.finished_at
