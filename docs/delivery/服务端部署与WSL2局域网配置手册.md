# 红树林监测与互花米草识别系统 (mds-HI)

# 服务端部署与 WSL2 局域网配置手册

本手册面向系统管理员，指导如何在配备 NVIDIA GPU 的 Windows + WSL2（或原生 Linux）主机上部署 `mds-HI` 计算服务端，并让内网其他 Windows 办公电脑通过桌面客户端（APP）零命令行访问。

---

## 一、部署架构说明

```text
[内网业务电脑 A/B/C (Windows)]              [高性能 GPU 主机 (Windows + WSL2)]
  mds-HI 桌面客户端 (.exe)  <-- HTTP/SSE -->  Windows 端口转发 (8765)
                                                └── WSL2 Ubuntu: mhi-server
                                                    ├── 单木/株高/米草 AI 引擎
                                                    └── 挂载共享影像目录 (/mnt/d/...)
```

- **单队列显存保护**：内网多人同时提交解译任务时，服务端自动进入单队列依次调度 GPU 显卡计算，防止显存溢出崩溃。
- **大影像零等待访问**：无人机正射影像（DOM）、数字表面模型（DSM）与激光点云（LAS）体积通常较大，可直接放在 GPU 宿主机磁盘目录（如 `D:\红树林监测数据`），WSL2 中映射为 `/mnt/d/红树林监测数据`，客户端直接勾选目录即可运行，无需网络上传。

---

## 二、服务端环境准备（WSL2 / Linux）

### 1. 基础环境要求

- 操作系统：Ubuntu 22.04 / 24.04（WSL2 或原生 Linux）
- 显卡驱动：Windows 宿主机已安装支持 CUDA 的最新 NVIDIA 显卡驱动（WSL2 内可直接识别 `nvidia-smi`）
- Python 管理工具：`uv`（Python 3.12）

### 2. 安装 Python 依赖与检查权重

进入交付包根目录后执行：

```bash
# 1. 创建并同步虚拟环境
uv sync

# 2. 检查 CUDA 与核心依赖是否就绪
uv run mhi-cli info
```

确认模型权重文件位于项目根目录 `.4estDS/models/` 下：

- 红树林单木检测权重：`m07-yolo26x-7d20f-det-2cls-e152_baseTrain15.pt`
- 互花米草分割权重：`m08-spartina-yolo26l-seg.pt`

若模型保存在其他磁盘目录（如 `/mnt/d/mds_models`），启动服务端时通过 `MHI_MODEL_DIR` 环境变量或 `--model-dir` 参数指定即可。

---

## 三、启动服务端

### 方式 1：使用一键启动脚本（推荐）

假设您把甲方拷入的遥感影像统一存放在 Windows 宿主机 `D:\红树林数据`（WSL2 中对应 `/mnt/d/红树林数据`）：

```bash
chmod +x scripts/start_server.sh

MHI_DATA_ROOTS="/home/ray/rays/repos/4estDS/data/for_test" ./scripts/start_server.sh
# 指定共享数据根目录并启动服务（默认监听 0.0.0.0:8765）
MHI_DATA_ROOTS="/mnt/d/红树林数据" ./scripts/start_server.sh
```

若需要同时挂载多个磁盘分区目录（如 D 盘和 E 盘），用逗号分隔：

```bash
MHI_DATA_ROOTS="/mnt/d/红树林数据,/mnt/e/历史归档影像" ./scripts/start_server.sh
```

### 方式 2：使用环境变量自定义端口或工作区

| 环境变量         | 说明                                     | 默认值                          |
| :--------------- | :--------------------------------------- | :------------------------------ |
| `MHI_PORT`       | 服务端监听端口                           | `8765`                          |
| `MHI_WORKSPACE`  | 任务记录、缓存与上传文件的存放目录       | `~/.mds-hi/server-workspace`    |
| `MHI_DATA_ROOTS` | 允许桌面端浏览的影像目录列表（逗号分隔） | 项目内 `data/` 与工作区上传目录 |
| `MHI_MODEL_DIR`  | 模型权重目录                             | `.4estDS/models`                |

### 验证服务端运行状态

在 WSL2 终端打开另一个窗口执行：

```bash
curl http://127.0.0.1:8765/api/health
```

返回 `"status":"ok"` 且包含 GPU 型号及模型就绪状态，即表示服务端启动成功。

---

## 四、Windows 宿主机局域网端口转发（关键步骤）

WSL2 默认使用虚拟内网地址，局域网内其他业务电脑无法直接访问 WSL2 内部端口。需要在运行服务的 **Windows 宿主机** 上完成一次端口映射。

1. 在 Windows 宿主机上，右键点击 **“Windows PowerShell”**，选择 **“以管理员身份运行”**。
2. 切换至交付包下的 `scripts` 目录并运行脚本：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\wsl_portproxy.ps1 -Port 8765
```

3. 脚本会自动完成以下操作：
    - 获取当前 WSL2 的虚拟 IP；
    - 建立 `0.0.0.0:8765 -> WSL2_IP:8765` 端口转发规则；
    - 在 Windows 防火墙中添加名为 `mds-HI Server Port 8765` 的入站放行规则；
    - 在屏幕打印本机局域网地址（例如 `http://192.168.1.100:8765`）。

> **注意**：若 Windows 宿主机重启后 WSL2 分配到了新的内部 IP，只需重新以管理员身份运行一次 `.\wsl_portproxy.ps1` 即可恢复局域网连通。

---

## 五、Windows 桌面客户端打包（供业务电脑分发）

若需要重新构建或更新给业务员分发的 Windows 桌面端 `.exe` 安装包，在装有 Node.js (v20+) 与 `pnpm` 的 Windows 电脑上进入 `desktop/` 目录执行：

```bash
cd desktop
pnpm install
pnpm dev        # 本地预览桌面端窗口
pnpm build:win  # 必要时添加 gsudo
```

打包完成后，安装包与免安装绿色版位于 `desktop/release/` 目录：

- 安装版：`mds-HI-Setup-1.1.0-x64.exe`（带桌面快捷方式与开始菜单入口）
- 绿色版：`mds-HI-Portable-1.1.0-x64.exe`（双击直接运行，无需安装）

---

## 六、常见运维问题排查

1. **业务员桌面端提示“无法连接服务器”**：
    - 确认 WSL2 中的 `./scripts/start_server.sh` 处于运行状态；
    - 在 Windows 宿主机执行 `.\wsl_portproxy.ps1` 刷新端口映射；
    - 确认业务员电脑与 GPU 宿主机在同一内网，可先在业务电脑浏览器访问 `http://<宿主机IP>:8765/api/health` 测试连通性。
2. **桌面端找不到 U 盘刚拷贝的影像**：
    - 请确认文件已拷贝到 `MHI_DATA_ROOTS` 所挂载的宿主机目录下，文件扩展名为 `.tif` / `.tiff` / `.las` / `.laz`，且不要以 `.` 开头。
3. **如何备份或迁移任务成果**：
    - 所有历史任务与结果矢量均按目录保存在 `MHI_WORKSPACE/tasks/` 下，目录自包含完整 `run.json`、`config.yaml` 与成果文件，直接复制备份即可。
