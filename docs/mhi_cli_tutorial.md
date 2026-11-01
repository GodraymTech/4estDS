# mds-HI 命令行工具集 (mhi-cli) 用户实操指南

> **系统全称**：基于无人机遥感的红树营造林生长监测与互花米草识别系统 V1.0  
> **系统简称**：`mds-HI`  
> **核心工具**：`mhi-cli`

---

## 一、 系统架构与功能速览

`mhi-cli` 是专为林业生态核算、湿地保护区监管及红树营造林工程定制的企业级遥感 AI 命令行工具集。具备**纯 Python 极简依赖**、**超大正射切片自适应流式处理**与**空间几何拓扑多源解译**特征。

| 命令               | 核心功能                                  | 典型应用场景                                                 |
| :----------------- | :---------------------------------------- | :----------------------------------------------------------- |
| `mhi-cli infer`    | 单景正射遥感影像单木识别与冠幅形态量化    | 种植区域树木株数盘点、树种分类、冠幅外接投影与林冠覆盖率测算 |
| `mhi-cli batch`    | 规模化大图批处理与实践总结报告自动生成    | 大范围工程级连续批量解译、累计面积与植株统计、履约报告导出   |
| `mhi-cli invasion` | 互花米草 连片面状斑块自动分割             | 潮间带外来入侵草本蔓延监测、斑块多边形提取与受灾面积统计     |
| `mhi-cli assess`   | 单景遥感综合生态体检 (单木+冠幅+米草)     | 单景正射影像快速健康诊断，一键产出综合评估报告与终端体检卡片 |
| `mhi-cli info`     | 系统计算环境、CUDA 硬件加速与算法依赖巡检 | 交付验收环境检测、GPU 可用性检查与系统故障排查               |

---

## 二、 运行环境快速准备

项目推荐使用现代化 Python 包管理器 `uv` 进行环境构建：

```bash
# 1. 切换到项目工作目录
cd /path/to/4estDS-contract-2604

# 2. 一键创建虚拟环境并安装核心依赖
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -e .

# 3. 验证命令可用性
mhi-cli --help
```

---

## 三、 核心子命令与实操示例

### 1. `mhi-cli infer` —— 单木识别与冠幅量化

#### 基础用法：正射影像 (RGB DOM) 单木解译

自动进行切片滑动推理，输出红树林单木点位、树冠外接几何、冠幅面积与种植密度：

```bash
mhi-cli infer path/to/ortho.tif --output outputs/demo_infer
```

#### 参数控制用法：调整切片边长、重叠率与导出格式

支持显式控制推理窗口与格式（`shp` / `geojson` / `csv`）：

```bash
mhi-cli infer path/to/ortho.tif \
  --tile-size 1024 \
  --overlap 0.20 \
  --conf 0.25 \
  --export-format shp \
  --output outputs/infer_custom
```

---

### 2. `mhi-cli batch` —— 规模化批处理与实践报告导出

全自动遍历指定目录，批量解译无人机正射大图，累计实际核查面积并一键导出实践总结报告：

```bash
mhi-cli batch /mnt/data/ortho_survey/ \
  --output outputs/batch_deliverable \
  --check-invasion \
  --glob "*.tif" \
  --generate-report
```

- **自动生成报告**：`outputs/batch_deliverable/红树林综合生长监测与入侵识别数据处理报告.md`（包含各样区面积汇总、株数密度分布表、平均冠幅、林冠覆盖率与米草受害率）。
- **自动生成汇总表**：`outputs/batch_deliverable/batch_summary.csv`。

---

### 3. `mhi-cli invasion` —— 互花米草外来入侵物种连片面状监测

针对潮间带草甸状大斑块蔓延特征，默认采用 2048px 上下文窗口，提取面状轮廓多边形：

```bash
mhi-cli invasion path/to/spartina.tif \
  --output outputs/invasion_result \
  --min-area 10.0 \
  --tile-levels 3 \
  --model-input-size 1024 \
  --export-format shp
```

- **多层级上下文**：`--tile-levels 1/2/3/4` 对应 `2048`、`2048,4096`、`2048,4096,8192`、`2048,4096,8192,16384`；也可用 `--tile-sizes 2048,4096,8192` 自定义。每个窗口统一缩放到 `--model-input-size`（默认 1024）后推理。
- **成果图层**：除最终 `*_spartina.shp` 外，每个有效层级都会导出 `*_spartina_level_N.shp`，并生成 `*_spartina_manifest.json` 记录窗口规划、参数与成果索引。最终图层的 `src_lvls` 字段标明斑块来自哪些层级。

---

### 4. `mhi-cli assess` —— 单景正射遥感综合生态体检

对单景遥感正射大图一键执行单木感知、冠幅测算与互花米草入侵物种解译：

```bash
mhi-cli assess path/to/ortho.tif \
  --output outputs/assessment_site \
  --export-format shp
```

---

## 四、 成果文件格式与字段规范

### 1. 单木识别矢量 (`*_trees.shp` / `*_trees.csv`)

- `tree_id`：植株唯一编号（如 `T_000128`）；
- `species`：树种类别识别结果（如 `TREE` 等）；
- `confidence`：识别置信度分数 ($0.00 \sim 1.00$)；
- `crown_w_m`：树冠东西向地理跨度（宽度，米）；
- `crown_l_m`：树冠南北向地理跨度（纵长，米）；
- `crown_area`：单木树冠水平投影物理面积（平方米）。

### 2. 互花米草斑块矢量 (`*_spartina.shp`)

- `patch_id`：斑块编号；
- `species`：互花米草名称；
- `area_m2`：斑块侵蚀面积（平方米）；
- `area_hm2`：斑块侵蚀面积（公顷）；
- `perim_m`：斑块边界周长（米）。
