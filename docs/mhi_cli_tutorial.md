# mds-HI 命令行工具集 (mhi-cli) 用户实操指南

> **系统全称**：基于无人机遥感的红树营造林生长监测与入侵物种识别系统 V1.0  
> **系统简称**：`mds-HI`  
> **核心工具**：`mhi-cli`  

---

## 一、 系统架构与功能速览

`mhi-cli` 是专为林业碳汇核算、湿地保护区监管及红树营造林工程定制的企业级遥感 AI 命令行工具集。具备**纯 Python 极简依赖**、**超大正射切片自适应流式处理**与**多源地理空间数据一体化融合**特征。

| 命令 | 核心功能 | 典型应用场景 |
| :--- | :--- | :--- |
| `mhi-cli infer` | 单景正射遥感影像单木识别与多源高程株高反演 | 种植区域树木株数盘点、树种分类、单株树高与生长阶段反演 |
| `mhi-cli batch` | 规模化大图批处理与 500 公顷实践报告自动生成 | 500 公顷工程级大范围核查、多工区连续批量解译与履约报告导出 |
| `mhi-cli invasion` | 互花米草 (外来入侵种) 连片面状斑块自动分割 | 潮间带外来入侵草本蔓延监测、斑块多边形提取与受灾面积统计 |
| `mhi-cli info` | 系统计算环境、CUDA 硬件加速与算法依赖巡检 | 交付验收环境检测、GPU 可用性检查与故障排查 |

---

## 二、 运行环境快速准备

项目推荐使用现代化 Python 包管理器 `uv` 进行环境构建：

```bash
# 1. 切换到项目工作目录
cd /path/to/4estDS-contract-2604

# 2. 一键创建虚拟环境并安装核心依赖
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[pointcloud]"

# 3. 验证命令可用性
mhi-cli --help
```

---

## 三、 核心子命令与实操示例

### 1. `mhi-cli infer` —— 单木识别与多源株高反演

#### 基础用法：仅正射影像 (RGB DOM)
自动进行切片滑动推理，输出红树林单木点位、树冠几何与种植密度：
```bash
mhi-cli infer path/to/ortho.tif --output outputs/demo_infer
```

#### 进阶用法 A：融合 CHM 冠层高度模型
直接输入 CHM 栅格，系统会自动将每个树冠检测框投影到 CHM 上提取 $H_{95}$ 代表株高：
```bash
mhi-cli infer path/to/ortho.tif \
  --chm path/to/chm.tif \
  --output outputs/infer_with_chm \
  --export-format shp
```

#### 进阶用法 B：融合 DSM + DEM 双栅格
系统将自动执行空间重采样对齐并差分求算 $CHM = \max(0, DSM - DEM)$，进而反演树高：
```bash
mhi-cli infer path/to/ortho.tif \
  --dsm path/to/dsm.tif \
  --dem path/to/dem.tif \
  --output outputs/infer_dsm_dem
```

#### 进阶用法 C：融合三维激光雷达点云 (LiDAR .las / .laz)
内置点云地面点自动滤波分类与 KD-Tree 插值，实现厘米级激光雷达株高融合：
```bash
mhi-cli infer path/to/ortho.tif \
  --las path/to/cloud.las \
  --las-grid-size 0.05 \
  --output outputs/infer_las
```

---

### 2. `mhi-cli batch` —— 500公顷规模化批处理与实践报告导出

针对项目履约要求（应用面积不少于 500 公顷），该命令全自动遍历指定目录，智能匹配同名高程数据，累计实际核查面积并一键导出实践总结报告：

```bash
mhi-cli batch /mnt/data/ortho_500ha/ \
  --output outputs/batch_500ha \
  --dsm-dir /mnt/data/dsm_500ha/ \
  --dem-dir /mnt/data/dem_500ha/ \
  --glob "*.tif" \
  --generate-report
```

* **自动生成报告**：`outputs/batch_500ha/红树林识别模型实践应用与数据处理报告.md`（包含各样区面积汇总、株数密度分布表、考核达标状态与技术路线）。

---

### 3. `mhi-cli invasion` —— 互花米草外来入侵种连片面状监测

针对潮间带草甸状大斑块蔓延特征，采用大尺度切片（2048/4096px）保留宏观边缘上下文，提取面状轮廓多边形：

```bash
mhi-cli invasion path/to/spartina.tif \
  --output outputs/invasion_result \
  --min-area 10.0 \
  --tile-size 2048 \
  --export-format shp
```

* **成果图层**：输出包含 `patch_id`、`area_m2`、`area_hm2`（公顷）、`perim_m` 属性的 ESRI Shapefile 矢量面，可直接导入 ArcGIS / QGIS 开展空间受灾面积核算。

---

## 四、 成果文件格式与字段规范

### 1. 单木识别矢量 (`*_trees.shp` / `*_trees.csv`)
* `tree_id`：植株唯一编号（如 `T_000128`）；
* `species`：树种类别识别结果（如 `TREE` / `GG` 等）；
* `confidence`：识别置信度分数 ($0.00 \sim 1.00$)；
* `crown_w_m`：树冠东西向地理跨度（米）；
* `crown_h_m`：树冠南北向地理跨度（米）；
* `crown_area`：单木树冠水平投影投影面积（平方米）；
* `height_m`：反演株高代表值 ($H_{95}$，米)；
* `growth_stg`：营造林生长阶段评定（幼龄林期 / 中幼林期 / 成熟林期）；
* `h_source`：树高来源（`chm` / `dsm_dem` / `las`）。

### 2. 入侵种斑块矢量 (`*_spartina.shp`)
* `patch_id`：斑块编号；
* `species`：入侵物种名称（互花米草）；
* `area_m2`：斑块侵蚀面积（平方米）；
* `area_hm2`：斑块侵蚀面积（公顷）；
* `perim_m`：斑块边界周长（米）。
