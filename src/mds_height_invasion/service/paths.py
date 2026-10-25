"""Windows 与 WSL 路径互转，以及对 NTFS 友好的命名工具。

面向“用户在 Windows 上看到 ``D:\\数据\\xxx.tif``，程序在 WSL 里需要 ``/mnt/d/数据/xxx.tif``”
的场景。本模块只依赖标准库，导入时不产生任何副作用。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse


class PathError(ValueError):
    """路径无法识别或不受支持；消息可直接展示给用户。"""


_DRIVE_RE = re.compile(r"^([A-Za-z]):(?:[\\/]+(.*))?$")
_UNC_WSL_RE = re.compile(r"^[\\/]{2}wsl(?:\.localhost|\$)[\\/]+([^\\/]+)(?:[\\/]+(.*))?$", re.IGNORECASE)
_UNC_RE = re.compile(r"^[\\/]{2}[^\\/]+")

_ILLEGAL_CHARS = set('<>:"/\\|?*')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_QUOTES = "\"'“”‘’`"


def is_wsl() -> bool:
    """当前进程是否运行在 WSL 中。"""
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def wsl_distro() -> Optional[str]:
    return os.environ.get("WSL_DISTRO_NAME") or None


def automount_root() -> str:
    """读取 ``/etc/wsl.conf`` 的 ``[automount] root``，缺省为 ``/mnt/``。"""
    try:
        text = Path("/etc/wsl.conf").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return "/mnt/"
    section = ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if section == "automount" and "=" in line:
            key, value = (part.strip() for part in line.split("=", 1))
            if key.lower() == "root" and value:
                return value if value.endswith("/") else value + "/"
    return "/mnt/"


def clean_pasted(text: str) -> str:
    """清洗粘贴/拖入的路径：去引号、首尾空白、``file://`` 前缀与不可见字符。"""
    if not text:
        return ""
    cleaned = text.replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return ""
    value = lines[0].strip(_QUOTES + " \t")
    if value.lower().startswith("file:"):
        parsed = urlparse(value)
        path = unquote(parsed.path or "")
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            path = f"//{parsed.netloc}{path}"
        # file:///D:/x → /D:/x，去掉多余的前导斜杠
        if re.match(r"^/[A-Za-z]:[\\/]", path):
            path = path[1:]
        value = path
    return value


def looks_like_windows_path(text: str) -> bool:
    """是否像 Windows 路径（盘符开头或 UNC）。"""
    value = text.strip()
    if _DRIVE_RE.match(value):
        return True
    return value[:2] in ("\\\\", "//") and bool(_UNC_RE.match(value.replace("/", "\\")))


def windows_to_wsl(path: str, *, mount_root: str = "/mnt/", distro: Optional[str] = None) -> str:
    """把 Windows 风格路径转成 WSL 路径；非 Windows 风格原样返回。"""
    text = path.strip()
    unc_wsl = _UNC_WSL_RE.match(text)
    if unc_wsl:
        target_distro, rest = unc_wsl.group(1), unc_wsl.group(2) or ""
        if distro and target_distro.lower() != distro.lower():
            raise PathError(f"该路径位于另一个 WSL 发行版（{target_distro}），请改用 Windows 磁盘上的文件。")
        return "/" + rest.replace("\\", "/").strip("/")
    drive = _DRIVE_RE.match(text)
    if drive:
        letter, rest = drive.group(1).lower(), (drive.group(2) or "")
        tail = rest.replace("\\", "/").strip("/")
        base = f"{mount_root.rstrip('/')}/{letter}"
        return f"{base}/{tail}" if tail else base
    if text[:2] in ("\\\\", "//") and _UNC_RE.match(text.replace("/", "\\")):
        raise PathError("暂不支持网络共享路径（\\\\服务器\\共享），请先把数据复制到本机磁盘。")
    return text


def wsl_to_windows(path: str | Path, *, mount_root: str = "/mnt/", distro: Optional[str] = None) -> str:
    """把 WSL 路径转成 Windows 风格路径；无法转换时原样返回。"""
    text = str(path)
    root = mount_root if mount_root.endswith("/") else mount_root + "/"
    if text.startswith(root):
        letter, _, tail = text[len(root):].partition("/")
        if len(letter) == 1 and letter.isalpha():
            tail = tail.replace("/", "\\")
            return f"{letter.upper()}:\\{tail}"
    if distro and text.startswith("/"):
        return f"\\\\wsl.localhost\\{distro}" + text.replace("/", "\\")
    return text


def to_native(text: str | Path, *, mount_root: Optional[str] = None, distro: Optional[str] = None) -> Path:
    """用户输入 → 程序可直接使用的本机路径（支持 Windows 风格、引号、file://）。"""
    value = clean_pasted(str(text))
    if not value:
        raise PathError("路径为空")
    root = mount_root or automount_root()
    converted = windows_to_wsl(value, mount_root=root, distro=distro if distro is not None else wsl_distro())
    return Path(os.path.expanduser(converted))


def to_display(path: str | Path, *, mount_root: Optional[str] = None, distro: Optional[str] = None,
               wsl: Optional[bool] = None) -> str:
    """本机路径 → 展示给用户的路径（WSL 下显示为 Windows 风格）。"""
    use_wsl = is_wsl() if wsl is None else wsl
    if not use_wsl:
        return str(path)
    return wsl_to_windows(
        path,
        mount_root=mount_root or automount_root(),
        distro=distro if distro is not None else wsl_distro(),
    )


def windows_drives(mount_root: Optional[str] = None) -> list[tuple[str, Path]]:
    """列出已挂载的 Windows 盘符，例如 ``[("C:", Path('/mnt/c')), ("D:", Path('/mnt/d'))]``。"""
    root = Path(mount_root or automount_root())
    drives: list[tuple[str, Path]] = []
    try:
        for entry in sorted(root.iterdir(), key=lambda item: item.name.lower()):
            if len(entry.name) == 1 and entry.name.isalpha():
                try:
                    if entry.is_dir():
                        drives.append((f"{entry.name.upper()}:", entry))
                except OSError:
                    continue
    except OSError:
        pass
    return drives


def name_issues(name: str) -> list[str]:
    """检查文件/文件夹名在 Windows(NTFS) 下是否合法，返回问题描述列表。"""
    issues: list[str] = []
    bad = sorted({ch for ch in name if ch in _ILLEGAL_CHARS or ord(ch) < 32})
    if bad:
        issues.append("含有 Windows 不允许的字符：" + " ".join(repr(ch)[1:-1] for ch in bad))
    if name and name[-1] in " .":
        issues.append("名称不能以空格或句点结尾")
    if name.split(".")[0].upper() in _RESERVED_NAMES:
        issues.append("名称是 Windows 保留名")
    return issues


def sanitize_name(name: str, *, max_len: int = 40, fallback: str = "任务") -> str:
    """把任意文本整理成可安全用作文件夹名的短名称。"""
    cleaned = "".join("_" if (ch in _ILLEGAL_CHARS or ord(ch) < 32) else ch for ch in name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if cleaned.split(".")[0].upper() in _RESERVED_NAMES:
        cleaned = "_" + cleaned
    cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or fallback


def path_length_issue(display_path: str, limit: int = 240) -> Optional[str]:
    """Windows 传统路径上限约 260 个字符；留出余量提前提醒。"""
    if len(display_path) > limit:
        return f"路径长度 {len(display_path)} 个字符，超过 {limit}，Windows 下可能无法打开，请缩短文件夹层级或名称。"
    return None


def open_in_explorer(path: str | Path) -> bool:
    """在系统文件管理器中打开文件夹（WSL 下调用 Windows 资源管理器）。"""
    target = Path(path)
    folder = target if target.is_dir() else target.parent
    try:
        if is_wsl():
            explorer = shutil.which("explorer.exe")
            if not explorer and Path("/mnt/c/Windows/explorer.exe").exists():
                explorer = "/mnt/c/Windows/explorer.exe"
            if not explorer:
                return False
            subprocess.Popen(
                [explorer, wsl_to_windows(folder, mount_root=automount_root(), distro=wsl_distro())],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return True
        opener = shutil.which("xdg-open")
        if not opener:
            return False
        subprocess.Popen([opener, str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
