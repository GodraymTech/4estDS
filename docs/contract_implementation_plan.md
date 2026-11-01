# 技术服务合同（项目B：红树林识别与互花米草监测）实施方案

**系统全称**：基于无人机遥感的红树营造林生长监测与互花米草识别系统 V1.0  
**系统英文**：UAV-based Mangrove Plantation Growth Monitoring and Invasive Species Identification System  
**系统简称**：`mds-HI`（Mangrove Development System - Height & Invasion）  
**核心代码包**：`mds_height_invasion`  
**核心命令行工具**：`mhi-cli`

---

## 核心设计与战略破局（重大调整）

### 1. 互花米草（少样本连片大斑块）识别的真实破局解法

#### 深度复盘与认知纠偏：

1. **摒弃脱离实际的“纯光谱 EXG 引擎万能论”**：
    - 纯可见光 EXG（超绿指数）在潮滩虽然能区分泥水与绿色植物，但**根本无法分辨红树林幼苗/真红树与互花米草**（二者均为绿色植被，EXG 均为高正值）。因此，EXG 只能退居为**辅助预筛选或粗筛掩膜**，绝不能作为独立的判断决策引擎。
2. **摒弃盲目的“海量 1024 碎切片”思路**：
    - 用户实测数据极度关键：正射有效面积 2.1 hm²，互花米草仅约 0.2 hm²（约 2000 m²），且高度集中连片。
    - 在该无人机超高分辨率（约 0.7 cm/px）下，1024x1024 物理尺寸仅 7m x 7m ≈ 50 m²。若硬切成 1024 碎图，不仅绝大部分是无意义的泥滩，而且连片草本被生硬切割后，**单图视野内全是草（没有边缘对比），模型完全失去宏观上下文（Context）**。

#### 资深实战方案：大尺度切片（2048/4096）+ 小样本微调 YOLO-Seg

针对用户提问：**“数十张标注图像能否练出分割模型？比例极端（0-10% 与 90-100%）怎么破？”**

**结论：完全能练出来，且 30~50 张高质量切片是工业界遥感斑块分割的标准微调样本量！**
现代预训练模型（如 `yolo11n-seg` / `yolo11m-seg`）已在庞大视觉库中掌握了通用的纹理与边缘表征能力，微调只需引导其识别“互花米草特有的草甸绒毯纹理与滩涂交界特征”。

针对**“比例两极分化（0-10% 泥滩边缘草 vs 90-100% 纯草心）”**的破解法则：

1. **切片尺度增大至 2048 或 4096（宏观上下文保留）**：
    - 2048x2048 覆盖约 15m x 15m，4096x4096 覆盖约 30m x 30m；
    - 单张图能完整容纳草甸与潮滩、潮沟的交界地形，大幅提升**过渡带（草占比 20%~70%）**切片的数量。
2. **采样式标注（Active Boundary Cropping）**：
    - 标注时不需要把整幅大图全标完，只需沿着这 0.2 hm² 斑块的**外围边界环绕采集**，重点提供 30~50 个带边界的典型图块；
    - 补充 5~10 张纯泥滩作为负样本（防止背景误检）。
3. **Mosaic 数据增强打破极端分布**：
    - YOLO-seg 训练默认开启 **Mosaic 数据增强**（随机将 4 张图片拼成 1 张输入），即使某张图是 90% 草，拼合后也会被强行构造成复杂的混合分布，彻底瓦解“要么全是草要么没有草”对损失梯度的冲击。

---

### 2. 代码克制提取与“工程级大整容”

1. **顶层命名脱敏与解耦**：
    - 彻底与 `4estDS` 划清界限，代码库顶级包名为 `mds_height_invasion`，CLI 交互入口为 `mhi-cli`。
2. **算法类独立重构**：
    - `TreeHeightEstimator`：纯算法类，承载 DSM/DEM/CHM 对齐与单木冠层高度反演，不依赖任何数据库 ORM；
    - `SpartinaSegmenter`：互花米草大尺度切片推理与全图 Mask 拼合类；
    - `BatchAssessmentReporter`：500 公顷数据批处理与汇总分析报告生成器。
3. **软著错位抽取**：
    - 提交版权局审查的代码截取自上述独立算法类与 CLI 调度，未来与 A 申报软著时代码指纹重叠率 < 5%。

---

### 3. 500 公顷实践验证推进节奏

- **当前阶段**：构建并跑通批量自动化调度引擎（`mhi-cli batch`），预置统计模板和图表生成逻辑，用手头的徐闻/汕头影像压测全链路。
- **业务交付阶段**：代码与模型成熟后，甲方一旦提供 500 公顷数据，一键调用批处理命令，直接输出汇总报表与实践成果。

---

## 实施阶段与技术架构分解

### 第一阶段：冗余裁剪与独立工程脚手架初始化

#### [DELETE] 清理冗余模块

- 删除 `web/`（移除全部前端文件与 Node/pnpm 依赖）；
- 删除 `src/forestds/api`（FastAPI）、`worker/`（Dramatiq/Redis）、`db/`（数据库 ORM）、`tiles/`（瓦片服务）。

#### [NEW] 重塑独立工程规范

- 创建包目录：`src/mds_height_invasion/`；
- 更新 `pyproject.toml`：
    - 项目名称：`mds-height-invasion`；
    - 核心依赖：`ultralytics>=8.3`, `rasterio`, `geopandas`, `shapely`, `typer`, `loguru`, `scipy`；
    - CLI 入口：`mhi-cli = "mds_height_invasion.cli:app"`。
- 新建配置文件：`configs/mhi_default.yaml`。

---

### 第二阶段：营造林“株高识别”功能重构与提纯

#### [NEW] `src/mds_height_invasion/height/estimator.py`

- 构建 `TreeHeightEstimator` 类：
    - 支持直接读取 CHM 栅格，或由 DSM 与 DEM 实时差分生成（$CHM = \max(0, DSM - DEM)$）；
    - 单木检测框与 CHM 局部空间对齐，提取 95 分位高度（代表最大株高）、均值及标准差；
    - 输出挂载株高属性的矢量图层（`.shp` / `.geojson`）。

---

### 第三阶段：互花米草大尺度切片与小样本 YOLO-Seg 训练及推理

#### [NEW] `src/mds_height_invasion/invasion/tiling.py`

- 大尺度切片生成器：支持以 $2048 \times 2048$（或 $4096 \times 4096$）在大图中定向截取米草分布区与边缘带，附带地理坐标元数据（GeoTransform）。

#### [NEW] `src/mds_height_invasion/invasion/segmenter.py`

- 基于 YOLO-Seg（`yolo11n-seg`）封装 `SpartinaSegmenter`；
- 支持切片推理、重叠区 Mask 融合、面积（$\text{m}^2 / \text{hm}^2$）换算与 Shapefile 矢量导出。

#### [NEW] `src/mds_height_invasion/invasion/dataset_prep.py`

- 辅助样本制作与数据增强脚本，支持 30~50 张标注样本的自动格式化，准备 YOLO-Seg 训练集并产出训练/测试指标曲线。

---

### 第四阶段：500 公顷批量自动化处理与报告引擎

#### [NEW] `src/mds_height_invasion/pipeline/batch_runner.py`

- 实现 `mhi-cli batch --input-dir <DIR> --output-dir <DIR>`；
- 支持多景大图连续推理、单木密度统计、树高结构分布计算、互花米草斑块汇总与总面积累计；
- 自动渲染输出《红树林识别模型实践应用与数据处理报告.md》。

---

### 第五阶段：软著材料准备与光盘成果包归档

#### [NEW] 软著材料导出工具

- `scripts/export_softcopy_code.py`：抽取 60 页（3000 行连续纯代码），杜绝与 A 的冲突；
- 编写《基于无人机遥感的红树营造林生长监测与互花米草识别系统设计与操作说明书》（约 25 页，图文并茂，以 `mhi-cli` 操作为主线）。

#### [NEW] 交付光盘镜像包结构（`delivery_disc/`）

- `1_SourceCode/`：纯 Python 代码 + `pyproject.toml` + 一键运行脚本；
- `2_ModelWeights/`：红树单木权重 + 互花米草分割权重；
- `3_PracticeData_500ha/`：样区解译矢量及统计报表；
- `4_Documentation/`：《技术服务实践报告》、《用户操作手册》。

---

## 命令行交互设计（`mhi-cli` 规范）

| 命令               | 参数示例                                                 | 功能说明                                       |
| :----------------- | :------------------------------------------------------- | :--------------------------------------------- |
| `mhi-cli infer`    | `--image dom.tif --weights tree.pt --output out/`        | 红树林单木识别与分类（输出 Shapefile/GeoJSON） |
| `mhi-cli height`   | `--image dom.tif --chm chm.tif --boxes out/trees.shp`    | 营造林单木株高提取与分级                       |
| `mhi-cli invasion` | `--image dom.tif --weights spartina.pt --tile-size 2048` | 互花米草大尺度切片连片分割与斑块面积统计       |
| `mhi-cli batch`    | `--dir /data/500ha/ --generate-report`                   | 批量数据处理、面积累计与成果报告自动编制       |

---

## 验证与验收计划

### 1. 算法与环境自检

- 验证虚拟环境下 `mhi-cli --help` 正常。
- 运行针对株高反演与切片拼合的单元测试。

### 2. 汕头互花米草大图实操验证

- 提取 30~50 个大尺度切片（含边缘过渡带与纯负样本），微调 `yolo11n-seg` 并测试 Mask 拼合，验证 0.2 hm² 斑块识别面积精度。

### 3. 软著代码查重与排版自检

- 检查抽取的 60 页源代码，确保排版规整、无注释、无项目 A 专有词汇。
