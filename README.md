# mds-HI: 基于无人机遥感的红树营造林生长监测与互花米草识别系统

**mds-HI (Mangrove Development System - Habitat & Invasion)** 面向红树林营造林与滨海湿地入侵监管业务，将无人机高分辨率正射影像 (DOM) 自动转化为可复核、可追溯、可交付的生态监测成果。

系统将深度学习算法封装为稳定、可审计、抗内存碎片与长任务容错的生产工具链，服务于林业、海洋、自然保护区、科研机构及业务系统集成。

---

## 🌟 系统特色与入口

系统提供三套完全一致的业务入口：

1. **终端交互式前端 (TUI, 推荐面向业务工作者)**：
   运行 `uv run mhi`，像桌面小工具一样通过键盘与鼠标操作，提供可视化向导、档位预设、智能预检、进度监控、成果指标看板与跨窗口运行锁。
2. **生产级命令行接口 (CLI, 适用于脚本编排与服务器)**：
   运行 `uv run mhi-cli --help`，11 个子命令全量暴露，支持 `--json` 输出与管道集成。
3. **统一 Python SDK (适用于二次开发与系统集成)**：
   导入 `mds_height_invasion.service`，统一请求对象与 `execute` 分派，与 CLI/TUI 完全同构。

---

## 🚀 快速上手

### 1. 启动交互式终端桌面 (TUI)

```bash
# 启动 TUI 界面
uv run mhi

# 或显式指定工作区目录
uv run mhi --workspace "D:\mhi工作区"
```

首次运行会自动引导建立工作区目录（推荐放置于 Windows 固定磁盘下，如 `D:\mhi工作区`），保存解译成果、处理账本、配置方案与日志。

### 2. 生产命令行 (CLI) 常用指令

```bash
# 环境与算力准备度巡检
uv run mhi-cli info

# 正射影像、模型与磁盘预检
uv run mhi-cli inspect path/to/image.tif

# 单景红树林单木高精度识别与冠幅量化
uv run mhi-cli infer path/to/image.tif --output outputs/infer

# 互花米草连片斑块多尺度分割
uv run mhi-cli invasion path/to/image.tif --output outputs/invasion

# 单景综合生态评估 (单木 + 米草联动)
uv run mhi-cli assess path/to/image.tif --output outputs/assessment

# 海量遥感影像批量处理 (支持 --resume 断点续跑)
uv run mhi-cli batch path/to/images_dir --output outputs/batch_run --check-invasion

# 成果质量检查 (QC 门禁)
uv run mhi-cli qc outputs/assessment

# 标准 GeoPackage / ZIP 交付打包
uv run mhi-cli package outputs/assessment --output deliveries/site_deliver --zip
```

---

## 💻 官方 Python SDK 调用示例

```python
from mds_height_invasion.service import AssessRequest, execute

# 构造强类型请求 (支持 profile: fast / standard / fine)
request = AssessRequest(
    image="data/site_image.tif",
    output="outputs/sdk_assess",
    profile="fine",
    sensitivity="strict",
)

# 执行生态解译流水线
result = execute(request)

if result.ok:
    print(f"解译成功！质检结论: {result.qc_status}")
    for item in result.highlights:
        print(f"• {item['label']}: {item['value']}")
else:
    print(f"解译未通过，退出码: {result.exit_code}")
```

---

## 🏗️ 核心算法与工程架构

```text
mds_height_invasion/
├── tui/            # 终端交互前端 (Textual: 步骤向导、双轨进度、实时日志)
├── cli.py          # 生产命令行薄适配层 (Typer + Rich)
├── service/        # 统一服务层 / 官方 SDK (Pydantic 请求模型、生效配置、Worker子进程)
├── pipeline/       # 业务调度流水线 (单木 infer, 批处理 batch, 综合 assess)
├── core/           # 单木感知内核 (YOLO 检测、滑动切片器、冠幅形态量化、Soft-NMS)
├── invasion/       # 互花米草分割内核 (YOLO-Seg 多层级切片、全景掩膜融合、EXG基线)
├── analysis/       # 空间分析与质检 (两期 compare, 分区 summarize, 质检 qc, 精度 evaluate)
├── export/         # 交付与导出 (Shapefile, GeoJSON, GeoPackage, KML, ZIP)
└── config.py       # Pydantic 集中式配置体系
```

---

## 🧪 自动化测试与验证

```bash
# 运行全套单元与集成回归测试 (覆盖算法、服务层、Worker子进程与 TUI)
uv run pytest tests -q
```
