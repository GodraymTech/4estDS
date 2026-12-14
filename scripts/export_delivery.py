"""一键导出干净、独立、无 git 历史的 mds-HI 交付代码包."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

BACKEND_IGNORE = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".DS_Store",
)

DESKTOP_IGNORE = shutil.ignore_patterns(
    "node_modules",
    "dist",
    "dist-electron",
    "release",
    ".vite",
    "*.log",
)

REQUIRED_MODELS = (
    "m07-yolo26x-7d20f-det-2cls-e152_baseTrain15.pt",
    "m08-spartina-yolo26l-seg.pt",
)


DELIVERY_README = """# 红树林监测与互花米草识别系统 (mds-HI)

本交付包为独立部署版本，包含服务端（运行于 GPU Linux / WSL2 主机）与 Windows 桌面客户端源码。

## 目录结构

```text
mds-HI/
├── configs/mhi_default.yaml       # 默认算法与系统配置
├── desktop/                       # Electron + Vue 3 Windows 桌面客户端工程
├── docs/                          # 服务端部署手册与桌面端业务操作手册
├── scripts/
│   ├── start_server.sh            # Linux / WSL2 一键启动服务端
│   └── wsl_portproxy.ps1          # Windows 宿主机局域网端口转发脚本
├── src/mds_height_invasion/       # 后端算法、服务内核与 FastAPI 接口
├── pyproject.toml                 # Python 工程依赖描述
└── uv.lock                        # 锁定依赖版本
```

详细安装、局域网配置与业务操作步骤请查阅 `docs/` 目录下的两份使用手册。
"""


def export_delivery(
    output_dir: Path,
    *,
    force: bool = False,
    include_models: bool = False,
) -> Path:
    dest = output_dir.resolve()
    if dest.exists():
        if not force and any(dest.iterdir()):
            raise FileExistsError(f"目标目录非空，请使用 --force 覆盖或更换路径: {dest}")
        if force:
            shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    # 1. 根目录基础文件
    for filename in ("pyproject.toml", "uv.lock", ".gitignore"):
        src = REPO_ROOT / filename
        if src.is_file():
            shutil.copy2(src, dest / filename)
    (dest / "README.md").write_text(DELIVERY_README, encoding="utf-8")

    # 2. 默认配置
    cfg_dst = dest / "configs"
    cfg_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "configs" / "mhi_default.yaml", cfg_dst / "mhi_default.yaml")

    # 3. 后端源码（不含 tests 与历史训练脚本）
    shutil.copytree(
        REPO_ROOT / "src" / "mds_height_invasion",
        dest / "src" / "mds_height_invasion",
        ignore=BACKEND_IGNORE,
    )

    # 4. 桌面端源码
    shutil.copytree(
        REPO_ROOT / "desktop",
        dest / "desktop",
        ignore=DESKTOP_IGNORE,
    )

    # 5. 部署脚本
    scripts_dst = dest / "scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for script_name in ("start_server.sh", "wsl_portproxy.ps1"):
        src = REPO_ROOT / "scripts" / script_name
        if src.is_file():
            shutil.copy2(src, scripts_dst / script_name)

    # 6. 交付手册
    docs_dst = dest / "docs"
    docs_dst.mkdir(parents=True, exist_ok=True)
    delivery_docs = REPO_ROOT / "docs" / "delivery"
    for doc_file in sorted(delivery_docs.glob("*.md")):
        shutil.copy2(doc_file, docs_dst / doc_file.name)

    # 7. 可选复制模型权重
    if include_models:
        models_src = REPO_ROOT / ".4estDS" / "models"
        models_dst = dest / ".4estDS" / "models"
        models_dst.mkdir(parents=True, exist_ok=True)
        for weight_name in REQUIRED_MODELS:
            weight_file = models_src / weight_name
            if weight_file.is_file():
                shutil.copy2(weight_file, models_dst / weight_name)

    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description="导出干净的 mds-HI 交付目录")
    parser.add_argument("output", type=Path, help="导出目标目录")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的目标目录")
    parser.add_argument("--include-models", action="store_true", help="一并拷贝单木与互花米草权重文件")
    args = parser.parse_args()

    out = export_delivery(args.output, force=args.force, include_models=args.include_models)
    print(f"交付包导出成功: {out}")


if __name__ == "__main__":
    main()
