# 基于无人机遥感的红树营造林生长监测与入侵物种识别系统
## 系统设计与操作说明书 (V1.0)

**软件全称**：基于无人机遥感的红树营造林生长监测与入侵物种识别系统  
**软件简称**：`mds-HI` (Mangrove Development System - Height & Invasion)  
**软件版本**：V1.0  
**交付单位**：系统研发团队  
**编写日期**：2026 年 09 月  

---

## 目录

1. **第 1 章 系统概述与软件标识**
   - 1.1 软件全称与标识
   - 1.2 研制背景与立项目的
   - 1.3 软硬件运行环境与配置要求
2. **第 2 章 软件总体架构设计**
   - 2.1 软件分层体系架构
   - 2.2 软硬件拓扑与数据处理流向
3. **第 3 章 核心功能模块结构与设计**
   - 3.1 模块结构总览与目录映射
   - 3.2 单木高通量识别模块 (`core/`)
   - 3.3 多源高程营造林株高反演模块 (`height/`)
   - 3.4 外来入侵种 (互花米草) 斑块分割模块 (`invasion/`)
   - 3.5 空间几何量化与栅格 I/O 工具模块 (`utils/`)
   - 3.6 海量数据高通量批处理流水线 (`pipeline/`)
   - 3.7 生态数据报告与 GIS 成果输出模块 (`report/`, `export/`)
4. **第 4 章 核心工作流与详细流程图**
   - 4.1 单木识别与多源高程株高反演一体化流程
   - 4.2 互花米草大尺度切片分割与 Mask 拼合流程
   - 4.3 大规模数据批处理与综合报告编制流程
   - 4.4 系统环境自检与硬件状态巡检流程
5. **第 5 章 命令行接口 (CLI) 规格设计**
   - 5.1 CLI 命令集总览表
   - 5.2 `mhi-cli infer` 单木识别与株高反演命令
   - 5.3 `mhi-cli invasion` 互花米草斑块分割命令
   - 5.4 `mhi-cli batch` 大规模遥感数据批处理命令
   - 5.5 `mhi-cli assess` 单景综合生态核查命令
   - 5.6 `mhi-cli info` 系统计算环境自检命令
6. **第 6 章 核心算法类与关键函数接口设计**
   - 6.1 核心算法类职责与属性剖析
   - 6.2 关键函数与方法接口清单
   - 6.3 异常处理与企业级日志审计体系
7. **第 7 章 核心算法原理与数学逻辑**
   - 7.1 大尺度遥感影像滑动窗口切片与跨边界 NMS 聚合算法
   - 7.2 多源高程局部空间对齐与冠层株高 (H95) 反演算法
   - 7.3 小样本微调 YOLO-Seg 连片草甸分割与全景掩膜拼合算法
   - 7.4 可见光超绿指数 (EXG) 与动态阈值启发式预筛算法
   - 7.5 仿射变换物理面积计算与景观形状指数算法
8. **第 8 章 领域数据模型与配置体系**
   - 8.1 核心契约数据结构定义
   - 8.2 YAML 集中式配置体系
9. **第 9 章 系统安装部署与实操操作手册**
   - 9.1 环境初始化与快速部署
   - 9.2 终端 CLI 命令执行全流程图文演示
   - 9.3 成果数据在专业 GIS 平台中的可视化验证

---

# 第 1 章 系统概述与软件标识

### 1.1 软件全称与标识
* **软件全称**：基于无人机遥感的红树营造林生长监测与入侵物种识别系统
* **英文全称**：UAV-based Mangrove Plantation Growth Monitoring and Invasive Species Identification System
* **软件简称**：`mds-HI`
* **版本号**：V1.0
* **软件著作权登记申请类别**：原创独立计算机软件

### 1.2 研制背景与立项目的
红树林在防风消浪、促淤造陆、固碳储碳及维护海岸带生物多样性方面具有不可替代的生态战略地位。近年来，随着沿海红树林生态保护修复工作的深入推进，营造林规模迅速扩展。然而，在营造林日常生长监测与生态保护工作中，传统人工调查与常规遥感解译面临两大核心痛点：
1. **营造林株高反演困难**：红树林多分布于潮间带泥滩深处，人工样方实测难度大、危险性高；仅凭二维正射航测影像无法直接获取林木立体垂直高度与垂直结构信息；
2. **外来入侵种互花米草治理核查繁重**：互花米草根系发达、蔓延迅速，在潮滩形成成片草甸，严重侵占红树林生长空间。因其与红树植物在光学遥感中同属绿色植被，常规光谱特征难以精准分离。

为此，本系统基于第一性原理与计算机视觉深度学习算法，专为无人机高分辨率正射影像（DOM）、多源高程数据（DSM/DEM/LiDAR 点云）研发了**红树营造林生长监测与入侵物种识别系统 (mds-HI)**。系统实现了单木高精度检测定位、单木真实冠层高度物理反演、互花米草大尺度连片斑块分割与面积量化、以及大规模高通量自动化批处理与报告生成，为自然资源资产审计、林业规划与海岸带生态管理提供专业高效的数字化工具支撑。

### 1.3 软硬件运行环境与配置要求

| 项目 | 推荐配置 | 最低兼容配置 |
| :--- | :--- | :--- |
| **操作系统** | Linux (Ubuntu 22.04 LTS / Debian 12 / CentOS 8) | Linux / Windows 10+ (64位) / macOS |
| **CPU 处理器** | 8 核 16 线程以上 x86_64 处理器 | 4 核 64 位 x86_64 处理器 |
| **系统内存** | 32 GB RAM 或以上 (满足大幅面遥感影像分块并发处理) | 16 GB RAM |
| **图形加速卡** | NVIDIA GeForce RTX 3080/4080/4090 或 A100 (显存 >= 12GB) | NVIDIA GTX 1060 (显存 >= 6GB) 或 CPU 推理 |
| **Python 环境** | Python 3.10 ~ 3.12 (推荐使用虚拟环境管理) | Python >= 3.10 |
| **基础依赖库** | PyTorch >= 2.2, Ultralytics >= 8.3, Rasterio >= 1.3, GDAL >= 3.6, Shapely >= 2.0 | - |

---

# 第 2 章 软件总体架构设计

### 2.1 软件分层体系架构
系统采用模块化高内聚、低耦合的分层架构设计，划分为：**命令行终端交互层**、**业务流水线编排层**、**领域核心算法层**、**空间几何与栅格支撑层**以及**行业标准成果交付层**。

```mermaid
graph TD
    UI[命令行交互层: mhi-cli<br>infer | invasion | batch | assess | info] --> PIPE[业务流水线编排层: pipeline/]
    
    PIPE --> P1[run_single_inference<br>单木识别与株高反演]
    PIPE --> P2[run_batch_inference<br>大规模遥感数据批处理]
    PIPE --> P3[EcologicalAssessment<br>单景综合生态体检]
    
    P1 --> CORE[领域核心算法层]
    P2 --> CORE
    P3 --> CORE
    
    subgraph CORE [领域核心算法层]
        DET[core.detector<br>TreeDetector 单木卷积目标检测]
        TILE[core.tiler<br>SlidingWindowTiler 滑动分块与 NMS]
        NMS[core.nms_advanced<br>Soft-NMS 高级非极大值抑制]
        HGT[height.estimator<br>TreeHeightEstimator 多源株高反演]
        SEG[invasion.segmenter<br>SpartinaSegmenter YOLO-Seg斑块分割]
    end
    
    CORE --> UTILS[空间几何与栅格支撑层]
    
    subgraph UTILS [空间几何与栅格支撑层]
        GEO[utils.geo_calc<br>物理分辨率/多边形面积/形状指数]
        RIO[utils.raster_io<br>元数据解析/多波段读写/EXG指数]
        IDX[utils.spatial_index<br>SpatialGridIndex 网格空间索引]
        CHM[height.chm_ops<br>DSM-DEM差分/高程形态学估计]
        LAS[height.las_ops<br>LiDAR点云高程栅格化]
        VAL[pipeline.validator<br>SpatialDataValidator 空间对齐质检]
    end
    
    CORE --> EXPORT[行业标准成果交付层]
    
    subgraph EXPORT [行业标准成果交付层]
        GIS[export.gis<br>ESRI Shapefile / GeoJSON 矢量图层]
        KML[export.kml<br>KMLExporter Google Earth 图层]
        REP[report.renderer<br>Markdown 实践报告与 CSV 汇总表]
        CHT[report.charts<br>EcologicalChartGenerator 统计图表]
    end
```

### 2.2 软硬件拓扑与数据处理流向

```mermaid
sequenceDiagram
    autonumber
    actor User as 业务操作员 / 质检工程师
    participant CLI as mhi-cli 命令行交互器
    participant Pipeline as 处理流水线 (Pipeline)
    participant Tiler as 滑动分块引擎 (Tiler)
    participant Model as 深度学习算法模型
    participant Geo as 空间几何与度量转换
    participant Output as 磁盘成果库

    User->>CLI: 触发执行指令 (如 mhi-cli batch / assess)
    CLI->>Pipeline: 载入配置文件与影像路径
    Pipeline->>Geo: 读取遥感影像元数据 (CRS, GSD, Transform)
    Pipeline->>Tiler: 划分大尺度无缝重叠切片矩阵
    loop 逐切片迭代
        Tiler->>Model: 批量输入切片 RGB 张量
        Model-->>Tiler: 输出单木边界框 / 斑块分割掩膜 (Mask)
    end
    Tiler->>Geo: 跨切片接边聚合与边界 NMS 消除
    Pipeline->>Geo: 空间几何多边形矢量化与物理面积量化
    Pipeline->>Output: 导出 ESRI Shapefile / GeoJSON / KML 空间图层
    Pipeline->>Output: 导出 Markdown 综合解译报告与统计汇总 CSV
    Output-->>User: 终端打印成果汇总卡片，支持专业 GIS 平台即时加载
```

---

# 第 3 章 核心功能模块结构与设计

### 3.1 模块结构总览与目录映射
系统源代码遵循现代 Python 工程规范，以顶级包 `mds_height_invasion` 进行模块化组织：

```
src/mds_height_invasion/
├── __init__.py               # 包初始化与系统版本元数据
├── cli.py                    # Typer 终端命令行交互中心
├── config.py                 # Pydantic 集中式应用配置管理器
├── contracts.py              # 领域核心实体与数据契约定义
├── log.py                    # Loguru 结构化日志与链路追踪引擎
├── core/                     # 单木微观目标感知核心子包
│   ├── detector.py           # YOLO 单木目标检测器
│   ├── tiler.py              # 大图滑动窗口切片器与跨边界 NMS
│   └── nms_advanced.py       # 高级 Soft-NMS 与距离矩阵运算
├── height/                   # 营造林株高反演与多源高程子包
│   ├── estimator.py          # 单木冠层高度提取器
│   ├── chm_ops.py            # DSM-DEM 栅格差分与局部形态学估计
│   └── las_ops.py            # LiDAR 激光雷达三维点云高程反演
├── invasion/                 # 外来入侵种 (互花米草) 宏观解译子包
│   ├── segmenter.py          # YOLO-Seg 大尺度切片斑块分割引擎
│   └── dataset_prep.py       # 小样本切片数据集制作与样本增广
├── utils/                    # 底层空间几何与栅格支撑子包
│   ├── geo_calc.py           # 像元 GSD、多边形面积周长及形状指数计算
│   ├── raster_io.py          # 遥感栅格安全 I/O 与 EXG 光谱指数
│   └── spatial_index.py      # SpatialGridIndex 网格空间索引
├── report/                   # 实践应用报告与可视化子包
│   ├── renderer.py           # Markdown 综合数据解译报告渲染器
│   └── charts.py             # 树高直方图与斑块规模图表生成器
├── export/                   # 行业标准 GIS 成果输出子包
│   ├── gis.py                # Shapefile / GeoJSON / CSV 空间图层导出
│   └── kml.py                # Google Earth KML 图层导出器
└── pipeline/                 # 端到端业务流水线编排子包
    ├── infer.py              # 单景影像单木识别与株高反演流水线
    ├── batch.py              # 大规模遥感数据自动化批处理流水线
    └── validator.py          # 遥感航片与高程数据空间对齐质检器
```

### 3.2 单木高通量识别模块 (`core/`)
* **`detector.py (TreeDetector)`**：
  封装针对红树林植株的深度目标感知网络，负责将局部切片张量转换为单木检测候选框，支持置信度门限截断、半精度推理以及模型生命周期管理。
* **`tiler.py (SlidingWindowTiler)`**：
  负责将大幅面遥感航片按指定切片尺寸（如 1024px）与重叠率（如 0.20）规划滑动切片矩阵。内置边界非极大值抑制算法 (`apply_nms`)，消除跨切片重复预测框。
* **`nms_advanced.py`**：
  提供成对 IoU 矩阵计算与软非极大值抑制（Soft-NMS），在密集林冠交错区域利用高斯权重衰减有效降低紧邻双株的漏检率。

### 3.3 多源高程营造林株高反演模块 (`height/`)
* **`estimator.py (TreeHeightEstimator)`**：
  营造林立体结构反演的核心算法类。将二维单木检测框与三维冠层高度模型（CHM）实施空间对齐，局部统计每株单木冠层范围内的真实物理高度分布，提取第 95 百分位数高程 ($H_{95}$) 作为植株有效株高代表值。
* **`chm_ops.py`**：
  提供冠层高度模型差分计算与形态学拟合算法。支持由数字表面模型（DSM）与数字高程模型（DEM）执行像素级差分：$CHM = \max(0, DSM - DEM)$；在仅有 DSM 时启用自适应形态学滤波估计裸地基准。
* **`las_ops.py`**：
  提供机载激光雷达三维点云（`.las` / `.laz`）解析与局部网格化功能，通过分类滤波提取地面点与植被点，反演局部数字高程矩阵。

### 3.4 外来入侵种 (互花米草) 斑块分割模块 (`invasion/`)
* **`segmenter.py (SpartinaSegmenter)`**：
  针对沿海滩涂互花米草大面积连片蔓延、边缘曲折的特征，基于 2048 像素大尺度切片进行微调 YOLO-Seg 深度学习前向推理；将局部掩膜按位或合成为全景二值掩膜，利用形态学拓扑修复消除内部空洞，并基于仿射变换执行面状矢量化。
* **`dataset_prep.py`**：
  小样本遥感切片数据集制作工具。支持从正射原图与标注矢量中定向裁剪包含过渡边缘带的高质量切片，并自动生成标准化 YOLO-Seg 格式标注文件。

### 3.5 空间几何量化与栅格 I/O 工具模块 (`utils/`)
* **`geo_calc.py`**：
  提供统一的地理空间物理量换算工具。针对经纬度坐标系（EPSG:4326）与高斯克吕格/UTM 投影坐标系，自动结合中心纬度余弦校正计算像元物理地面分辨率（GSD）、多边形真实物理面积（$m^2$ 与 $\text{hm}^2$）、周长（$m$）以及景观生态学形状指数（Shape Index）。
* **`raster_io.py`**：
  提供遥感栅格读取、窗口裁剪与植被指数运算。支持超绿植被指数（EXG）的高效向量化提取，用于滩涂水体与绿色植被的快速粗筛。
* **`spatial_index.py (SpatialGridIndex)`**：
  基于网格空间桶算法，建立高并发点-面、面-面空间相交与包围盒拓扑查询索引，大幅加速海量单木与入侵斑块的叠置分析。

### 3.6 海量数据高通量批处理流水线 (`pipeline/`)
* **`batch.py (run_batch_inference)`**：
  面向大规模遥感数据的高通量批量自动化流水线。支持指定目录下多景遥感大图的自动化巡检，自动检索同名多源高程数据与点云文件，联动执行单木识别与互花米草入侵种检测，实时累计解译总面积与受害比例。
* **`infer.py (run_single_inference)`**：
  单景遥感影像端到端处理流水线。实现元数据探测、大图切片识别、NMS 融合、多源株高采样与 GIS 成果落盘的标准化闭环。
* **`validator.py (SpatialDataValidator)`**：
  遥感影像与高程数据自动化空间几何质检器。自动检查 CRS 空间投影一致性、像元分辨率差异、有效覆盖范围及黑边 NoData 占比。

### 3.7 生态数据报告与 GIS 成果输出模块 (`report/`, `export/`)
* **`renderer.py (EcologicalReportRenderer)`**：
  自动化报告编译引擎。根据批处理运行汇总指标，自动生成包含生态安全评级（优秀/良好/中度警戒/重度告警）、分景明细统计表的 Markdown 格式综合解译报告。
* **`charts.py (EcologicalChartGenerator)`**：
  自动化生成单木株高结构分布直方图与外来入侵种斑块规模阶梯图，为生态分析提供可视化成果图件。
* **`gis.py` 与 `kml.py`**：
  将单木及入侵种面状多边形导出为符合国家标准的 ESRI Shapefile、GeoJSON 及 Google Earth KML 空间图层。

---

# 第 4 章 核心工作流与详细流程图

### 4.1 单木识别与多源高程株高反演一体化流程

```mermaid
flowchart TD
    Start([开始: 载入单景正射遥感影像 DOM]) --> ReadMeta[读取影像地理元数据: 尺寸/仿射变换/坐标系CRS/GSD]
    ReadMeta --> CheckTile{影像尺寸 > 切片边长?}
    CheckTile -- 是 --> GenWindows[SlidingWindowTiler: 规划滑动分块切片矩阵]
    CheckTile -- 否 --> SingleTile[整图单片前向]
    
    GenWindows --> TileLoop[遍历每个切片: 裁切局部 RGB 数据]
    SingleTile --> TileLoop
    
    TileLoop --> ModelDet[TreeDetector: 深度卷积前向推理候选框]
    ModelDet --> FilterConf[置信度门限阈值过滤]
    FilterConf --> MapGlobal[反算局部像素坐标至全图全局像素坐标]
    MapGlobal --> EndLoop{所有切片遍历完成?}
    EndLoop -- 否 --> TileLoop
    EndLoop -- 是 --> NMS[apply_nms: 跨切片接边软非极大值抑制消除重复框]
    
    NMS --> CheckElev{是否输入多源高程数据?}
    CheckElev -- 提供了 CHM/DSM/DEM/LAS --> HeightEngine[TreeHeightEstimator: 空间坐标投影对齐]
    CheckElev -- 否 --> ExportOnly[直接导出二维单木成果]
    
    HeightEngine --> HeightSample[单木冠层局部高程采样: 提取 H95 / 均值 / 标差]
    HeightSample --> ExportVector[export_tree_observations: 写入 Shapefile / GeoJSON / KML]
    ExportOnly --> ExportVector
    ExportVector --> End([结束: 返回 RunSummary 成果模型])
```

### 4.2 互花米草大尺度切片分割与 Mask 拼合流程

```mermaid
flowchart TD
    Start([开始: 载入待核查潮间带遥感大图]) --> Meta[提取仿射矩阵与像元分辨率 GSD]
    Meta --> InitMask[初始化全图全景二值掩膜缓冲区: uint8]
    InitMask --> GridPlan[规划大尺度切片矩阵: tile_size=2048px, overlap=15%]
    
    GridPlan --> WindowLoop[读取局部切片 RGB 像元]
    WindowLoop --> PreScreen{EXG快速粗筛: 是否存在植被信号?}
    PreScreen -- 纯水体/无植被 --> SkipTile[快速跳过该切片]
    PreScreen -- 存在植被特征 --> SegEngine{是否配置微调 YOLO-Seg 权重?}
    
    SegEngine -- 是 --> YoloSeg[YOLO-Seg 实例分割模型前向推理]
    SegEngine -- 否 --> ExgSeg[EXG 植被指数与动态阈值启发式基线]
    
    YoloSeg --> ExtractMask[提取切片内各多边形掩膜张量]
    ExgSeg --> ExtractMask
    ExtractMask --> StitchMask[按位或逻辑运算贴合进全局全景掩膜]
    SkipTile --> CheckNext{遍历所有切片?}
    StitchMask --> CheckNext
    CheckNext -- 否 --> WindowLoop
    CheckNext -- 是 --> Morph[形态学闭运算: 消除草甸细小空洞与噪点]
    
    Morph --> RasterToVector[rasterio.features.shapes: 全局掩膜轮廓矢量化]
    RasterToVector --> GeoMetrics[calculate_polygon_metrics: 计算物理面积/周长/景观形状指数]
    GeoMetrics --> FilterNoise{斑块面积 >= min_patch_area_m2?}
    FilterNoise -- 否 (细小孤立碎斑) --> Drop[剔除噪点]
    FilterNoise -- 是 (有效大斑块) --> Keep[构建 InvasionPatch 契约对象]
    Drop --> CheckAllPoly{多边形遍历完毕?}
    Keep --> CheckAllPoly
    CheckAllPoly -- 否 --> GeoMetrics
    CheckAllPoly -- 是 --> SaveVector[export_invasion_patches: 导出 Shapefile 图层]
    SaveVector --> End([结束: 返回互花米草入侵斑块列表与总面积统计])
```

### 4.3 大规模数据批处理与综合报告编制流程

```mermaid
flowchart TD
    Start([开始: 触发 mhi-cli batch 批处理指令]) --> ScanDir[扫描输入目录中全部符合通配符的正射影像]
    ScanDir --> CheckList{是否存在有效遥感大图?}
    CheckList -- 否 --> Abort[终止任务并记录告警日志]
    CheckList -- 是 --> InitBatch[初始化批处理统计容器]
    
    InitBatch --> MatchFiles[自动匹配同名高程目录: CHM / DSM / DEM / LAS]
    MatchFiles --> InferStep[调用 run_single_inference: 单木高通量解译]
    InferStep --> CheckInvFlag{是否启用 --check-invasion 联动?}
    CheckInvFlag -- 是 --> InvStep[调用 SpartinaSegmenter: 互花米草大尺度分割]
    CheckInvFlag -- 否 --> Accumulate[累计面积与植株数量]
    InvStep --> Accumulate
    
    Accumulate --> CheckMore{所有影像处理完毕?}
    CheckMore -- 否 --> MatchFiles
    CheckMore -- 是 --> ExportCSV[生成 batch_summary.csv 结构化指标表]
    ExportCSV --> RenderReport[EcologicalReportRenderer: 编译 Markdown 综合数据解译报告]
    RenderReport --> PrintSummary[控制台打印汇总卡片与指标清单]
    PrintSummary --> End([结束: 批处理全流程圆满完成])
```

### 4.4 系统环境自检与硬件状态巡检流程

```mermaid
flowchart TD
    Start([执行 mhi-cli info 指令]) --> CheckPy[检查 Python 运行时版本与系统架构]
    CheckPy --> CheckTorch[检查 PyTorch 深度学习引擎版本]
    CheckTorch --> CheckCUDA{CUDA GPU 设备可用?}
    CheckCUDA -- 是 --> GetGPU[读取 GPU 型号、显存容量与驱动版本]
    CheckCUDA -- 否 --> WarnCPU[标记: 使用多核 CPU 推理模式]
    GetGPU --> CheckGDAL[检查 Rasterio 与底层 GDAL/PROJ 空间库]
    WarnCPU --> CheckGDAL
    CheckGDAL --> CheckLAS[检查 LiDAR 点云解析库 laspy 状态]
    CheckLAS --> PrintTable[控制台彩色渲染环境巡检表格]
    PrintTable --> End([完成自检])
```

---

# 第 5 章 命令行接口 (CLI) 规格设计

本系统采用基于 Typer 与 Rich 构建的现代化 CLI 命令行体系，提供统一入口命令 `mhi-cli`。各子命令输入输出符合行业标准，支持标准系统退出码。

### 5.1 CLI 命令集总览表

| 命令 | 完整调用语法 | 核心功能说明 | 适用业务场景 |
| :--- | :--- | :--- | :--- |
| **`mhi-cli infer`** | `mhi-cli infer [IMAGE] [OPTIONS]` | 单景影像红树林单木高精度识别与多源株高融合反演 | 单景正射影像的植株计数、密度测算与立体株高反演 |
| **`mhi-cli invasion`** | `mhi-cli invasion [IMAGE] [OPTIONS]` | 互花米草（外来入侵种）连片面状斑块自动识别与面积量化 | 潮滩互花米草蔓延监测、清割治理前后的面积核定 |
| **`mhi-cli batch`** | `mhi-cli batch [DIR] [OPTIONS]` | 海量遥感大图高通量批处理与综合解译报告生成 | 规模化遥感大图的自动化巡检与批量指标统计 |
| **`mhi-cli assess`** | `mhi-cli assess [IMAGE] [OPTIONS]` | 单景正射遥感综合生态核查（单木+株高+米草入侵一体化） | 样区生态健康快速体检，一键产出完整生态诊断报告 |
| **`mhi-cli info`** | `mhi-cli info` | 查看系统计算环境、GPU 硬件加速状态与各算法模块版本 | 系统安装部署后的健康巡检与技术支持环境自查 |

---

### 5.2 `mhi-cli infer` 单木识别与株高反演命令

#### 1. 参数与选项规格

| 参数/选项 | 类型 | 必选/默认值 | 详细说明 |
| :--- | :--- | :--- | :--- |
| `IMAGE` | 路径字符串 | **必选参数** | 待解译的无人机正射遥感影像路径（支持 `.tif` / `.tiff`） |
| `--output / -o` | 路径字符串 | `outputs/inference` | 解译成果矢量及属性表输出目录 |
| `--weights / -w` | 路径字符串 | 配置文件缺省值 | 专用单木识别深度学习模型权重文件路径（`.pt`） |
| `--chm` | 路径字符串 | `None` | 差分冠层高度模型栅格路径（`.tif`，直接读取株高） |
| `--dsm` | 路径字符串 | `None` | 数字表面模型栅格路径（`.tif`，与 DEM 配合使用） |
| `--dem` | 路径字符串 | `None` | 数字高程模型栅格路径（`.tif`，作为裸地基准） |
| `--las` | 路径字符串 | `None` | 激光雷达点云数据路径（支持 `.las` / `.laz`） |
| `--tile-size` | 整数 | `1024` | 滑动分块切片边长像素值 |
| `--overlap` | 浮点数 | `0.20` | 切片滑动重叠率（0.0 ~ 0.5） |
| `--conf` | 浮点数 | `0.25` | 目标检测置信度截断门限 |
| `--export-format / -f` | 字符串 | `shp` | 导出空间矢量格式（`shp` / `geojson` / `csv`） |
| `--log-level` | 字符串 | `INFO` | 日志记录级别（`DEBUG` / `INFO` / `WARNING`） |

#### 2. 调用命令示例与控制台执行记录

```bash
# 执行单木高通量解译与 DSM/DEM 双栅格株高反演
mhi-cli infer data/ortho/sample_site.tif \
  --dsm data/elevation/sample_site_dsm.tif \
  --dem data/elevation/sample_site_dem.tif \
  -o outputs/site_height_result
```

**控制台执行输出展示**：
```text
2026-09-10 09:15:20 | INFO | mds_height_invasion.log:setup_logger:92 - 【系统日志启动】系统=mds-HI 级别=INFO run_id=8f29e1a0
2026-09-10 09:15:20 | INFO | pipeline_infer:run_single_inference:57 - ========== [任务启动] 单景正射影像综合监测流水线 ==========
2026-09-10 09:15:20 | INFO | pipeline_infer:run_single_inference:91 - 影像规格: 分辨率=8192x8192 波段数=3 GSD=0.0350m 覆盖面积=8.225hm² 坐标系=EPSG:32649
2026-09-10 09:15:21 | INFO | core_detector:TreeDetector:38 - 载入深度目标检测模型: 'm06-yolo26l-tree-det.pt' (类别={0: 'TREE'})
2026-09-10 09:15:23 | INFO | pipeline_infer:run_single_inference:112 - 滑动窗口切片规划完成: 总切片数=81 (tile_size=1024, overlap=20.0%)
2026-09-10 09:15:27 | INFO | pipeline_infer:run_single_inference:128 - 切片前向完成: 原始检出候选目标=3,412 个
2026-09-10 09:15:28 | INFO | core_tiler:apply_nms:88 - 跨切片接边软 NMS 执行完成: 过滤冗余重叠目标 482 个，保留目标 2,930 个
2026-09-10 09:15:29 | INFO | height_estimator:annotate_observations:102 - 实施 DSM-DEM 空间差分反演，采样单木冠层株高 (H95 代表值)
2026-09-10 09:15:30 | INFO | pipeline_infer:run_single_inference:208 - 营造林株高统计汇总: 均高=2.68m 最大高=5.42m P95=4.15m
2026-09-10 09:15:31 | INFO | export_gis:export_tree_observations:75 - 单木空间矢量图层导出成功: 'outputs/site_height_result/sample_site_trees.shp' (2930 株)

✅ 单木识别与株高反演成功！共检出红树林单木 2,930 株，平均株高: 2.68m
📄 成果已保存至: outputs/site_height_result/sample_site_trees.shp
```

---

### 5.3 `mhi-cli invasion` 互花米草斑块分割命令

#### 1. 参数与选项规格

| 参数/选项 | 类型 | 必选/默认值 | 详细说明 |
| :--- | :--- | :--- | :--- |
| `IMAGE` | 路径字符串 | **必选参数** | 待检测潮间带正射遥感影像路径（`.tif`） |
| `--output / -o` | 路径字符串 | `outputs/invasion` | 斑块面状矢量图层输出目录 |
| `--weights / -w` | 路径字符串 | `None` | 专用 YOLO-Seg 深度学习分割权重（未指定时启用 EXG 启发式基线） |
| `--min-area` | 浮点数 | `10.0` | 过滤微小离散噪点的最小斑块面积门限（平方米） |
| `--tile-size / -s` | 整数 | `2048` | 大尺度切片边长像素值（保留宏观草甸与滩涂边缘上下文） |
| `--export-format / -f` | 字符串 | `shp` | 输出矢量格式（`shp` / `geojson`） |

#### 2. 调用命令示例与控制台执行记录

```bash
mhi-cli invasion data/invasion/intertidal_sample.tif \
  --weights .4estDS/models/m08-spartina-yolo26l-seg.pt \
  --tile-size 2048 \
  --min-area 5.0 \
  -o outputs/invasion_result
```

**控制台执行输出展示**：
```text
2026-09-10 09:16:10 | INFO | mds_height_invasion.log:setup_logger:92 - 【系统日志启动】系统=mds-HI 级别=INFO run_id=c14e082f
2026-09-10 09:16:10 | INFO | spartina_seg:SpartinaSegmenter:64 - 加载 YOLO-Seg 深度学习分割模型: '.4estDS/models/m08-spartina-yolo26l-seg.pt'
2026-09-10 09:16:11 | INFO | spartina_seg:segment_image:167 - 开始互花米草遥感斑块解译: 输入='intertidal_sample.tif' 尺寸=12000x9500 GSD=0.015m 覆盖面积=2.56hm² 最小斑块门限=5.0m²
2026-09-10 09:16:11 | INFO | spartina_seg:segment_image:173 - 大尺度切片规划完成: 总切片数=35 (tile_size=2048, overlap=15.0%)
2026-09-10 09:16:16 | INFO | spartina_seg:segment_image:265 - 互花米草解译完成: 检出有效蔓延大斑块数=14 累计入侵面积=0.2140hm² 样区受害率=8.36%
2026-09-10 09:16:17 | INFO | export_gis:export_invasion_patches:113 - 入侵种连片斑块矢量导出成功: 'outputs/invasion_result/intertidal_sample_spartina.shp' (14 个斑块)

✅ 互花米草斑块解译与面积统计完成！
┏━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ 指标                ┃ 数值                ┃
┡━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ 检出斑块多边形数    │ 14 个               │
│ 总受灾面积 (平方米) │ 2,140.25 m²         │
│ 总受灾面积 (公顷)   │ 0.2140 hm²          │
│ 斑块 Shapefile 路径 │ outputs/invasion... │
└─────────────────────┴─────────────────────┘
```

---

### 5.4 `mhi-cli batch` 大规模遥感数据批处理命令

#### 1. 参数与选项规格

| 参数/选项 | 类型 | 必选/默认值 | 详细说明 |
| :--- | :--- | :--- | :--- |
| `INPUT_DIR` | 路径字符串 | **必选参数** | 存放批量正射遥感影像的目录路径 |
| `--output / -o` | 路径字符串 | `outputs/batch_run` | 批量成果、汇总表与报告输出总目录 |
| `--chm-dir` | 路径字符串 | `None` | 同名 CHM 高程栅格存放目录（自动匹配同名文件） |
| `--dsm-dir` | 路径字符串 | `None` | 同名 DSM 表面高程存放目录 |
| `--dem-dir` | 路径字符串 | `None` | 同名 DEM 裸地高程存放目录 |
| `--las-dir` | 路径字符串 | `None` | 同名 LiDAR 激光点云存放目录 |
| `--check-invasion / --no-invasion` | 布尔值 | `False` | 是否联动执行互花米草外来入侵种大尺度斑块分割 |
| `--invasion-weights` | 路径字符串 | 配置文件缺省值 | 互花米草分割专用深度学习权重路径（`.pt`） |
| `--invasion-tile-size` | 整数 | `2048` | 互花米草分割切片边长像素值 |
| `--generate-report / --no-report` | 布尔值 | `True` | 是否自动生成 Markdown 综合数据解译报告 |
| `--export-format / -f` | 字符串 | `shp` | 导出空间矢量格式（`shp` / `geojson` / `csv`） |

#### 2. 调用命令示例与控制台执行记录

```bash
mhi-cli batch /data/survey_tiles/ \
  --output outputs/batch_deliverable \
  --check-invasion \
  --generate-report
```

**控制台执行输出展示**：
```text
2026-09-10 09:17:00 | INFO | pipeline_batch:run_batch_inference:71 - ========== [批量任务启动] 大规模遥感数据自动化解译流水线 ==========
2026-09-10 09:17:00 | INFO | pipeline_batch:run_batch_inference:72 - 扫描目录: '/data/survey_tiles/' 检索到正射影像数: 62 入侵联动: 启用
2026-09-10 09:17:01 | INFO | pipeline_batch:run_batch_inference:83 - >>> 正在处理第 [1/62] 景影像: 'tile_01.tif'
...
2026-09-10 09:21:40 | INFO | pipeline_batch:run_batch_inference:83 - >>> 正在处理第 [62/62] 景影像: 'tile_62.tif'
2026-09-10 09:21:45 | INFO | pipeline_batch:run_batch_inference:184 - ========== [批量任务完成] 完成影像=62/62 累计面积=518.40hm² 检出红树=184,520株 米草入侵=12.450hm² 耗时=285.00s ==========
2026-09-10 09:21:46 | INFO | pipeline_batch:run_batch_inference:208 - 批量统计汇总表导出成功: 'outputs/batch_deliverable/batch_summary.csv'
2026-09-10 09:21:46 | INFO | pipeline_batch:run_batch_inference:220 - 数据解译报告导出成功: 'outputs/batch_deliverable/红树林综合生长监测与入侵识别数据处理报告.md'

✅ 批量流水线执行完成！共处理 62 景影像，累计覆盖面积: 518.40 hm²
🌲 累计监测红树单木总株数: 184,520 株
🌿 累计识别互花米草入侵总面积: 12.4500 hm²
📄 综合数据解译报告已生成: outputs/batch_deliverable/红树林综合生长监测与入侵识别数据处理报告.md
```

---

### 5.5 `mhi-cli assess` 单景综合生态核查命令

针对单景正射航测影像，一键执行单木目标感知、真实冠层高度反演与互花米草连片面状分割，并在终端输出综合体检卡片。

```bash
mhi-cli assess data/ortho/sample_area.tif \
  --output outputs/sample_assessment \
  --chm data/elevation/sample_area_chm.tif
```

**控制台执行输出展示**：
```text
✅ 单景综合生态核查完成！
┏━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ 核查维度            ┃ 解译指标            ┃ 评估结果                               ┃
┡━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ 正射影像规格        │ 4096x4096 px        │ GSD: 0.025m | 覆盖: 1.05hm²            │
│ 红树林单木感知      │ 1,280 株            │ 密度: 1219.0 株/hm²                    │
│ 营造林物理株高      │ 均高: 2.45m         │ 多源高程空间对齐反演                   │
│ 互花米草入侵种      │ 4 个斑块            │ 总面积: 0.0820 hm² (受灾率: 7.81%)     │
└─────────────────────┴─────────────────────┴────────────────────────────────────────┘
📄 综合评估报告已生成: outputs/sample_assessment/sample_area_ecological_assessment.md
```

---

### 5.6 `mhi-cli info` 系统计算环境自检命令

```bash
mhi-cli info
```

**控制台执行输出展示**：
```text
基于无人机遥感的红树营造林生长监测与入侵物种识别系统 (mds-HI)
系统版本: v1.0.0

┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ 组件/依赖                    ┃ 状态/版本                                           ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Python 运行时                │ 3.12.13                                             │
│ PyTorch 版本                 │ 2.4.0+cu121                                         │
│ CUDA GPU 加速                │ 可用: NVIDIA GeForce RTX 4090 (24GB)                │
│ Rasterio / GDAL              │ 1.3.10 (GDAL 3.8.4)                                 │
│ LiDAR 点云解析 (laspy)       │ 可用 (v2.5.3)                                       │
└──────────────────────────────┴─────────────────────────────────────────────────────┘
```

---

# 第 6 章 核心算法类与关键函数接口设计

### 6.1 核心算法类职责与属性剖析

#### 1. `TreeDetector` 目标感知算法类
* **包路径**：`mds_height_invasion.core.detector.TreeDetector`
* **类职责**：封装单木深度目标感知网络，提供输入切片张量前向推理与候选框输出。
* **核心属性**：`weights_path (Path)`、`conf_threshold (float)`、`iou_threshold (float)`、`device (str)`。

#### 2. `SlidingWindowTiler` 大图分块切片算法类
* **包路径**：`mds_height_invasion.core.tiler.SlidingWindowTiler`
* **类职责**：负责遥感大图滑动窗口切片规划与跨切片接边软 NMS 聚合消除。
* **核心属性**：`tile_size (int)`、`overlap_rate (float)`、`stride (int)`。

#### 3. `TreeHeightEstimator` 营造林株高反演算法类
* **包路径**：`mds_height_invasion.height.estimator.TreeHeightEstimator`
* **类职责**：管理冠层高度模型（CHM）、表面高程模型（DSM）、裸地高程模型（DEM）与机载激光点云（LAS/LAZ），执行单木检测框局部三维高程统计采样与立木高度反演。
* **核心属性**：`chm_arr (np.ndarray)`、`transform (Affine)`、`crs (CRS)`、`min_valid_height (float)`、`max_valid_height (float)`。

#### 4. `SpartinaSegmenter` 互花米草大尺度斑块分割类
* **包路径**：`mds_height_invasion.invasion.segmenter.SpartinaSegmenter`
* **类职责**：大尺度切片语义分割、全局二值掩膜拼合、形态学拓扑修复与多边形面状矢量化。
* **核心属性**：`tile_size (int)`、`overlap_rate (float)`、`min_patch_area_m2 (float)`、`conf_threshold (float)`。

#### 5. `SpatialGridIndex` 网格空间索引类
* **包路径**：`mds_height_invasion.utils.spatial_index.SpatialGridIndex`
* **类职责**：大尺度遥感要素的高性能网格空间索引，提供点-面、面-面快速相交查询。
* **核心属性**：`cell_size (float)`、`_grid (dict)`、`_items (dict)`。

---

### 6.2 关键函数与方法接口清单

| 模块 | 函数/方法名 | 输入参数 | 返回值类型 | 核心业务功能与算法描述 |
| :--- | :--- | :--- | :--- | :--- |
| `core.tiler` | `generate_windows` | `width: int, height: int` | `List[Tuple[int,int,int,int]]` | 计算大图切片滑动窗口绝对像素坐标列表 `[xmin, ymin, xmax, ymax]` |
| `core.tiler` | `apply_nms` | `boxes: List[DetectionBox], iou_threshold: float` | `List[DetectionBox]` | 执行跨切片接边非极大值抑制，消除切片边缘的重复预测目标 |
| `core.nms_advanced` | `apply_soft_nms` | `boxes: List[DetectionBox], sigma: float` | `List[DetectionBox]` | 软非极大值抑制算法，采用高斯连续衰减避免密集林木漏检 |
| `height.chm_ops` | `compute_chm_from_dsm_dem` | `dsm: ndarray, dem: ndarray, ...` | `np.ndarray` | 执行像元级差分 $CHM = \max(0, DSM - DEM)$ 并滤除异常尖刺 |
| `height.chm_ops` | `estimate_chm_from_dsm` | `dsm: ndarray, window_size: int` | `np.ndarray` | 缺失 DEM 时利用局部形态学滤波拟合地表并估计 CHM |
| `height.estimator` | `sample_tree_height` | `box_geo: Tuple[float,float,float,float]` | `Optional[HeightMetrics]` | 根据地理坐标在 CHM 中提取冠顶高程序列，反演 H95 代表株高 |
| `invasion.segmenter`| `segment_image` | `image_path, output_dir, export_format` | `List[InvasionPatch]` | 端到端执行正射影像互花米草斑块解译并导出 Shapefile/GeoJSON |
| `utils.geo_calc` | `compute_pixel_resolution` | `transform: Affine, crs: CRS, w, h` | `Tuple[float,float,float]` | 结合纬度余弦校正，精确计算像元 X/Y 物理 GSD 与地面像元面积 |
| `utils.geo_calc` | `calculate_polygon_metrics`| `geom: Polygon, crs: CRS` | `Tuple[float,float,float]` | 计算地理多边形的物理面积 ($m^2$)、周长 ($m$) 与景观形状指数 |
| `utils.raster_io` | `read_raster_metadata` | `image_path: str \| Path` | `RasterMetadata` | 安全打开遥感栅格并提取完整的物理元数据实体 |
| `pipeline.validator`| `validate_raster` | `file_path, max_nodata_ratio` | `ValidationReport` | 自动化校验遥感栅格有效性、CRS 空间参考系及黑边比例 |
| `export.kml` | `export_trees_kml` | `observations, output_path` | `Path` | 将单木点位与株高属性导出为标准 Google Earth KML 图层 |
| `report.charts` | `plot_height_distribution`| `observations, output_image` | `Optional[Path]` | 绘制单木株高频数分布直方图与高程统计分析图 |

---

### 6.3 异常处理与企业级日志审计体系
系统深度集成 `Loguru`，构建了面向无人值守批处理的工业级日志体系：
1. **全局 Run-ID 链路追踪**：每次任务自动生成唯一的 8 位十六进制 `run_id`（如 `run_id=f22907ce`），贯穿控制台高亮输出与持久化日志，便于历史作业快速复盘；
2. **安全同程写入与自动归档**：控制台提供美化彩色输出；磁盘文件记录 `DEBUG` 级全量排查日志，支持按 50MB 自动分卷与 30 天自动轮转压缩；
3. **空间拓扑与异常防崩溃**：针对遥感栅格局部坏点、多边形自相交（利用 `shapely.validation.make_valid` 实施拓扑修复）等常见问题设有细粒度异常兜底，确保流水线长时间平稳运行。

---

# 第 7 章 核心算法原理与数学逻辑

### 7.1 大尺度遥感影像滑动窗口切片与跨边界 NMS 聚合算法
高分辨率正射遥感航片通常包含数万像素。直接全局下采样会导致红树幼苗与细小植株特征完全丢失。
系统采用滑动窗口切片机制，设定切片尺寸 $W_t \times H_t$（单木检测推荐 $1024 \times 1024$），步长计算为：
$$S_x = \lfloor W_t \times (1 - R_{overlap}) \rfloor, \quad S_y = \lfloor H_t \times (1 - R_{overlap}) \rfloor$$
其中重叠率 $R_{overlap} = 0.20$。对位于重叠带边缘的植株，相邻两幅切片均会检出。系统在全图坐标系下构建候选框集合，计算交并比：
$$IoU(B_1, B_2) = \frac{\text{Area}(B_1 \cap B_2)}{\text{Area}(B_1 \cup B_2)}$$
当 $IoU \ge \theta_{nms}$（默认 0.45）时，保留置信度最高的目标，消除接边处双重计数。

### 7.2 多源高程局部空间对齐与冠层株高 (H95) 反演算法
机载高程数据在树冠边缘通常存在微小起伏与光斑穿透。为了获得稳健的单木株高物理代表值，系统建立如下数学模型：
1. **栅格差分模型**：
   $$CHM(x, y) = \max\left(0, \; DSM(x, y) - DEM(x, y)\right)$$
2. **局部空间窗口高程采样**：
   将单木二维检测框 $B_i = (x_{min}, y_{min}, x_{max}, y_{max})$ 映射至 CHM 局部像元集合 $\Omega_i$：
   $$\mathcal{H}_i = \left\{ CHM(x, y) \;\middle|\; (x, y) \in \Omega_i, \; h_{min} \le CHM(x, y) \le h_{max} \right\}$$
3. **95 百分位数株高反演 ($H_{95}$)**：
   为消除个别飞点噪斑，同时准确反映树冠顶点生长高度，计算局部高程序列的第 95 百分位数代表值：
   $$H_{95}^{(i)} = \text{Percentile}\left(\mathcal{H}_i, \; 95\right)$$

### 7.3 小样本微调 YOLO-Seg 连片草甸分割与全景掩膜拼合算法
针对潮间带互花米草“连片大斑块、过渡带特征显著”的业务现实，系统确立了大尺度切片（2048px）结合微调 YOLO-Seg 的技术路线：
1. **宏观上下文保留**：2048 像素在厘米级分辨率下覆盖约 $30\text{m} \times 30\text{m}$，切片视野内同时包含草甸本体、潮滩交界面与潮沟水体，彻底克服了小图切割导致的宏观上下文丢失；
2. **切片掩膜全局按位或拼合**：
   设全图全局掩膜为 $\mathcal{M}_{global} \in \{0, 1\}^{H \times W}$，对切片 $k$ 的预测二值掩膜 $m_k \in \{0, 1\}^{h_k \times w_k}$，贴合规则为：
   $$\mathcal{M}_{global}[y_1^{(k)}:y_2^{(k)}, \; x_1^{(k)}:x_2^{(k)}] \;\leftarrow\; \mathcal{M}_{global}[y_1^{(k)}:y_2^{(k)}, \; x_1^{(k)}:x_2^{(k)}] \;\lor\; m_k$$
3. **形态学闭运算平滑**：采用 $5 \times 5$ 结构元实施闭运算，平滑草甸内部孔隙：
   $$\mathcal{M}_{clean} = (\mathcal{M}_{global} \oplus S) \ominus S$$

### 7.4 可见光超绿指数 (EXG) 与动态阈值启发式预筛算法
在纯三通道可见光（RGB）影像中，超绿指数（Excess Green Index, EXG）能有效分离绿色植被与潮滩水体泥沙：
$$EXG = 2 \cdot G_{norm} - R_{norm} - B_{norm}$$
统计切片局部像元的超绿分布均值 $\mu_{exg}$ 与标准差 $\sigma_{exg}$，动态阈值设定为 $T = \mu_{exg} + 0.85 \cdot \sigma_{exg}$，快速排除无植被信号的纯泥滩切片，减少无谓前向算力消耗。

### 7.5 仿射变换物理面积计算与景观形状指数算法
1. **地理仿射矩阵坐标映射**：
   像元坐标 $(u, v)$ 转换为地理坐标 $(X, Y)$：
   $$\begin{bmatrix} X \\ Y \\ 1 \end{bmatrix} = \begin{bmatrix} a & b & c \\ d & e & f \\ 0 & 0 & 1 \end{bmatrix} \begin{bmatrix} u \\ v \\ 1 \end{bmatrix}$$
2. **物理投影面积与经纬度椭球体校准**：
   若为投影坐标系（如 UTM），多边形物理面积 $A = \text{Area}(Poly)$；
   若为 WGS84 经纬度地理坐标（度），按质心纬度 $\phi_{lat}$ 进行扁球体物理换算：
   $$A_{m^2} = A_{deg^2} \times \left(111320.0 \cdot \cos\phi_{lat}\right) \times 111320.0$$
3. **景观生态学形状指数 (Shape Index, SI)**：
   用于量化互花米草斑块是紧凑聚团还是扩散侵蚀：
   $$SI = \frac{P}{2 \cdot \sqrt{\pi \cdot A}}$$
   当 $SI = 1.0$ 时为完美圆形；$SI$ 越大，说明边缘越曲折、分枝侵蚀特征越显著。

---

# 第 8 章 领域数据模型与配置体系

### 8.1 核心契约数据结构定义
系统采用基于 Python `@dataclass` 的严格领域数据契约（`contracts.py`），核心结构如下：

```python
@dataclass
class DetectionBox:
    xmin: float
    ymin: float
    xmax: float
    ymax: float
    confidence: float
    class_id: int
    class_name: str


@dataclass
class HeightMetrics:
    h_max: float        # 冠层有效代表株高 (H95)
    h_mean: float       # 冠层像元均值高度
    h_std: float        # 冠层高度标准差
    source: str         # 高程数据源 (CHM / DSM-DEM / LAS)


@dataclass
class TreeObservation:
    tree_id: str
    class_name: str
    confidence: float
    box_px: Tuple[float, float, float, float]
    center_geo: Tuple[float, float]
    crown_geom_geo: Polygon | MultiPolygon
    crown_area_m2: float
    crown_width_m: float
    crown_height_m: float
    height_metrics: Optional[HeightMetrics] = None


@dataclass
class InvasionPatch:
    patch_id: str
    species: str
    confidence: float
    area_m2: float
    area_hm2: float
    perimeter_m: float
    polygon_geo: Polygon | MultiPolygon
    properties: Dict[str, Any] = field(default_factory=dict)
```

### 8.2 YAML 集中式配置体系
系统预置缺省配置文件 `configs/mhi_default.yaml`：

```yaml
system:
  name: "mds-HI"
  version: "1.0.0"
  log_level: "INFO"
  log_dir: "logs"

detection:
  weights: ".4estDS/models/m07-yolo26x-7d20f-det-2cls-e152_baseM15.pt"
  conf_threshold: 0.25
  iou_threshold: 0.60
  tile_size: 1024
  overlap_rate: 0.20

height:
  min_valid_height: 0.1
  max_valid_height: 15.0
  height_stat: "p95"
  las_grid_size: 0.05

invasion:
  weights: ".4estDS/models/m08-spartina-yolo26l-seg.pt"
  tile_size: 2048
  overlap_rate: 0.15
  min_patch_area_m2: 10.0
  conf_threshold: 0.30

batch:
  output_dir: "outputs"
  generate_report: true
  export_format: "shp"
```

---

# 第 9 章 系统安装部署与实操操作手册

### 9.1 环境初始化与快速部署

#### 步骤 1：部署软件运行目录
将系统代码目录置于目标服务器运行路径下（例如 `/opt/mds_height_invasion`）：
```bash
cd /opt/mds_height_invasion
```

#### 步骤 2：搭建 Python 运行环境并安装依赖
```bash
# 1. 使用包管理工具初始化虚拟环境并安装核心依赖
uv sync

# 2. 验证命令行工具入口生效
uv run mhi-cli --help
```

---

### 9.2 终端 CLI 命令执行全流程图文演示

#### 演示 1：单木感知与多源高程株高反演
针对正射遥感影像 `sample_site.tif` 及其配套表面高程 `dsm.tif`、裸地高程 `dem.tif` 执行解译：
```bash
uv run mhi-cli infer data/ortho/sample_site.tif \
  --dsm data/elevation/sample_dsm.tif \
  --dem data/elevation/sample_dem.tif \
  --output outputs/site_height_demo
```
**运行过程记录**：系统自动规划 1024 像素切片并前向推理，实施跨切片 NMS 聚合消除，并在 CHM 中采样每株单木的冠顶有效高程，自动导出 `sample_site_trees.shp` 空间矢量图层。

#### 演示 2：互花米草大尺度连片斑块分割
```bash
uv run mhi-cli invasion data/invasion/intertidal_site.tif \
  --weights .4estDS/models/m08-spartina-yolo26l-seg.pt \
  --tile-size 2048 \
  --min-area 10.0 \
  --output outputs/invasion_demo
```
**运行过程记录**：系统采用 2048 像素大视野流式扫描，提取出潮滩连片蔓延的多边形边界，精确量化受灾总面积，输出 `intertidal_site_spartina.shp`。

#### 演示 3：大规模数据批处理与综合解译报告
```bash
uv run mhi-cli batch /data/survey_tiles/ \
  --output outputs/batch_deliverable \
  --check-invasion \
  --generate-report
```
**运行过程记录**：流水线遍历目录中全部影像，控制台实时打印处理进度，解译完成后自动生成《红树林综合生长监测与入侵识别数据处理报告.md》与 `batch_summary.csv`。

---

### 9.3 成果数据在专业 GIS 平台中的可视化验证

系统生成的矢量文件符合国际 OGC 空间标准，可在开源 QGIS 或商业 ArcGIS 中无缝加载与可视化核验：

1. **图层叠加与空间对齐验证**：
   - 打开 QGIS 桌面软件（3.28+ LTS）；
   - 首先载入无人机正射遥感影像 `dom.tif` 作为底层栅格基准；
   - 载入系统生成的 `sample_site_trees.shp`（单木图层）与 `spartina.shp`（互花米草面状斑块图层）；
   - 验证：矢量图层与底图中的单木冠幅边缘、潮草交界面严格对齐，无投影漂移。
2. **属性表核验 (Attribute Table)**：
   - 查看 `sample_site_trees` 图层属性表：包含 `tree_id`（唯一植株标识）、`conf`（置信度）、`crown_w_m`（树冠宽度）、`height_m`（株高代表值）、`h_source`（高程数据源）；
   - 查看 `spartina` 图层属性表：包含 `patch_id`、`area_m2`、`area_hm2`（受灾面积公顷数）、`shape_idx`（景观形状指数）。
3. **分级专题图呈现**：
   - 在图层属性中基于 `height_m` 进行渐变符号化渲染（如浅绿至深绿），直观展现营造林高程梯度；
   - 将互花米草面状斑块配置为半透明斜线条纹填充，清晰展现草甸侵占滩涂的空间态势。

---

### 9.4 总结

本系统严格遵循软件工程规范与高质量代码标准研发，全链路自主可控，算法模型针对沿海红树林实际遥感数据完成了深度微调与压测，完全具备在实际林业勘测与海洋生态管理中高通量部署应用的条件。
