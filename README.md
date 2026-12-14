# mds-HI：红树林监测与互花米草识别系统

**红树林监测与互花米草识别系统 (mds-HI)** 面向红树林营造林与滨海湿地入侵监管业务，将无人机高分辨率正射影像 (DOM)、数字表面/高程模型 (DSM/DEM/CHM) 与激光雷达点云 (LAS/LAZ) 自动转化为可复核、可追溯、可交付的生态监测成果。

本分支 (`c2604-Dapp`) 提供面向内网部署的 **GPU 计算服务端 (`mhi-server`) + Windows 桌面客户端 (`desktop/`)**，让生态业务人员无需任何命令行操作即可通过桌面软件完成全流程监测与成果导出。

---

## 系统架构与核心能力

- **C/S 内网架构**：
  - **服务端 (`mhi-server`)**：运行于配备 NVIDIA GPU 的 Linux / WSL2 主机，提供 RESTful + SSE 实时任务接口、单队列 GPU 显存保护调度、大影像目录安全挂载与轻量地图快视图生成。
  - **Windows 桌面端 (`desktop/`)**：基于 Electron + Vue 3 + Element Plus + Leaflet + ECharts 构建的零命令行桌面软件，包含工作台首页、3 步新建监测向导、任务队列与历史、双栏地图/图表/导出成果查看器。
- **核心业务功能**：
  1. **红树林单木与株高识别**：滑动窗口检测与跨切片 NMS 去重，冠幅面积/密度量化，并支持 **单独 DSM、DSM+DEM、现成 CHM、LAS/LAZ 点云** 4 类高程源自动提取单木株高与冠体体积；
  2. **互花米草多尺度入侵识别**：支持 1~4 级上下文窗口分割潮间带连片斑块，量化面积与占比；
  3. **综合生态评估与报告**：一站式产出单木、株高、互花米草矢量与自包含 HTML / Markdown 评估报告；
  4. **批量影像自动解译**：按文件名自动匹配高程目录，支持断点续跑与失败重试；
  5. **标准成果交付**：支持一键导出 ESRI Shapefile、GeoPackage (`.gpkg`)、GeoJSON、CSV 属性表及完整交付压缩包。

---

## 快速使用

### 1. 服务端启动（Linux / WSL2 GPU 主机）

```bash
uv sync
MHI_DATA_ROOTS="/mnt/d/红树林数据" ./scripts/start_server.sh
```

若宿主机为 Windows + WSL2，请管理员在宿主机 PowerShell 运行 `scripts/wsl_portproxy.ps1` 完成内网端口转发。

### 2. Windows 桌面客户端打包

```bash
cd desktop
pnpm install
pnpm build:win
```

### 3. 整理干净交付包

```bash
uv run python scripts/export_delivery.py /path/to/mds-HI-delivery --include-models
```

---

## 配套文档

- [服务端部署与 WSL2 局域网配置手册](docs/delivery/服务端部署与WSL2局域网配置手册.md)
- [桌面端业务操作手册](docs/delivery/桌面端业务操作手册.md)
