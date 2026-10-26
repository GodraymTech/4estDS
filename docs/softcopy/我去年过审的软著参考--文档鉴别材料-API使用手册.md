# 人工营造红树林智能识别分类软件

(MDS Server V1.0)

设计说明

申请人: 广东省海洋发展规划研究中心

日期: 2025.10

# 1 引言

人工营造红树林智能识别分类软件(MDS Server )是一套面向红树林生态治理与科研应用的专业后端平台，我们的目标很朴素：把复杂的“数据—算法—任务—运营”链条，变成一套可落地、可运维、可持续迭代的解决方案。它以前沿的计算机视觉算法为基础，强调可靠性、性能与扩展性，既能满足政府与科研单位的大规模数据处理与成果归档，也能服务企业的快速识别与质检需求。

在真实的红树林工作场景中，数据来源繁杂且数据量巨大。MDS Server 接住这些数据，帮你完成格式治理与资产管理；它会自动识别图像与标注的类型，用一致的命名与规则把它们配对好，让后续的训练和推理不再卡壳。你可以用 GPU 加速模型训练，也可以对大图按切片策略进行推理，检测结果不仅可视化保存，更带上速度与指标，用于评估与复盘。

我们把任务的生命周期管理做得尽可能“工程化”：创建、运行、状态、日志、结果，每一步都有清晰的接口和可追溯的记录。哪怕任务需要取消或恢复，也能平稳处理。安全层面，系统基于 JWT 与令牌黑名单，密码加密与细粒度的接口控制，天然适配本地化部署与数据合规要求；运维层面，日志、缓存、系统状态与磁盘占用都有统一出口，便于与既有的监控与审计体系打通。

从长期来看，MDS Server 不只是一个“能用”的后端，而是一个“好用、耐用”的基础工具。它把模型与数据的来源、版本、类别集与评估指标记录在案，支持横向对比、纵向迭代；它用清晰的分层架构与类型化的接口降低二次开发成本，让你的团队可以更专注在算法与业务本身。选择它，意味着选择一套在专业场景里深度打磨、工程与合规双达标的产品化方案——让红树林生态治理的每一次识别与每一份成果，都更值得被信任。

# 2 总体设计

## 2.1 系统架构

本系统以“清晰分层、内聚职责、可治理演进”为原则，采用面向服务的后端架构。对外由统一的 API 层承接调用与协议约定；内部通过 Schemas 进行强类型的参数与响应约束，确保接口一致性与可读性；Services 层承载领域编排与算法能力，将认证、资产治理、模型管理、训练与推理等核心流程拆分为可测试、可复用的服务单元；Models/Database 层以实体与关系的规范化设计落地数据持久化，保证审计与追溯的稳定边界；Core 层聚焦通用能力，如配置、数据库、认证安全与资产识别存储；Utils 层沉淀文件、图像、路径与缓存等工程工具，降低重复与耦合。

运行时以生命周期钩子完成目录与表的初始化、路由注册与健康探针，结合统一异常响应与系统治理接口（状态、日志、缓存、磁盘占用），构成可观测与可审计的闭环。算法侧基于 Ultralytics YOLO + PyTorch，并在 GPU/MPS/CPU 环境下自动择优与回退；大幅影像采用切片并行与结果合并策略，兼顾性能与稳定。整体设计强调在政企与科研场景下的长期可用性：新增功能或替换算法不破坏上层协议，横向扩容与版本升级均可在可控边界内演进。

_图 2-1 MDS系统架构图_

## 2.2 技术选型说明

我们在设计 MDS Server 的时候，更关注的是“在真实环境下长期可用、可维护、可迭代”。这意味着它不仅要跑得稳、跑得快，还要能和现有的数据流、监管要求、运维体系自然衔接。为此，我们选择以 FastAPI 为服务核心，配合类型化的 Pydantic 模型确保接口一致性与可读性；持久化层采用 SQLAlchemy 统一抽象，默认使用 SQLite 满足快速部署，也可无缝切换到 PostgreSQL 以支撑更复杂的生产需求。算法侧基于 Ultralytics YOLO 与 PyTorch，既能充分利用 GPU，也能在没有 GPU 的环境里平稳回落。图像处理上结合 OpenCV 和 Pillow，完成从基础预处理到大幅影像的切片推理链路。整个系统通过清晰的分层（API/Schemas/Services/Models/Core/Utils）组织代码，结合启动期的目录初始化、统一异常处理与可观测接口，把“工程化的可靠性”落到每一次请求和每一份结果里。

**技术栈一览:**

1. Web 与服务
    - FastAPI + Uvicorn（高性能异步 Web 框架与服务器）
    - Pydantic / pydantic-settings（数据模型与配置管理）
    - CORS 中间件、统一异常处理与健康检查端点
2. 数据与持久化
    - SQLAlchemy ORM（数据库抽象层）
    - SQLite（默认快速部署）/ PostgreSQL（生产可选）
    - 结构化数据目录：data/{images, models, cache, logs, tasks, results}
3. 算法与图像处理
    - Ultralytics YOLO + PyTorch（检测训练与推理，加速优先 CUDA/MPS，回落 CPU）
    - OpenCV + Pillow（图像读写、EXIF/尺寸解析与基础预处理）
    - 大幅影像切片策略（TIFF 分块推理与结果汇总）
4. 安全与认证
    - JWT（访问令牌与刷新策略）
    - Passlib（密码哈希）
    - 令牌黑名单与细粒度接口控制
5. 架构与工程实践
    - 分层架构：API → Schemas → Services → Models/Database → Core → Utils
    - 任务生命周期管理（创建、运行、状态、日志、结果）
    - 日志与缓存工具、系统状态/磁盘占用/健康检查等可观测接口
    - 可配置化运行：.env + 环境变量

# 3 功能模块设计

## 3.1 功能模块结构图

整个系统的功能架构由四个紧密协作的核心域构成。系统支撑与治理域作为贯穿全局的基础，通过统一的认证接入和可观测性能力，为所有其他模块提供了安全与运维保障。

数据与模型管理域承担了底层资产的管理职责，为上层任务提供数据和模型基础。

任务编排与执行域作为核心的“指挥与执行中心”，依赖前者提供的资产，对训练、推理等计算任务进行调度与执行。

最终，所有这些计算任务都由最底层的基础设施与资源域来承载，它提供了弹性的计算和稳定的存储资源，是整个系统运行的基础。

_图 3-1 MDS功能模块结构图_

## 3.2 各功能模块流程图

### 3.2.1 用户认证

系统接收注册或登录请求后，首先对凭证进行格式与合法性校验；校验通过则基于安全策略签发 JWT，并将必要的令牌信息纳入黑名单与统计管理，未通过则返回规范化的错误响应。认证通过的请求可携带令牌访问受保护接口，所有过程均有日志记录以满足审计需求。
_图 3-2 用户认证流程图_

### 3.2.2 资产上传与配对流程

上传入口接受单文件或目录批次的请求，完成基本的文件校验与持久化存储后，触发资产类型与格式识别。系统随后抽取图像元数据（EXIF/尺寸等），并依据基础文件名进行图像与标注的自动配对。最终生成资产记录与统计结果，将成功与失败明细一并返回，确保数据治理链路可追溯。
_图 3-3 资产上传与配对流程图_

### 3.2.3 训练任务流程

训练请求进入后，服务首先校验数据完整性与参数有效性，随后创建任务记录并分配唯一 task*id。数据准备阶段会执行样本拷贝与训练/验证集划分，之后加载指定基础模型与超参数启动训练。训练过程中的进度、状态与日志持续写回，完成后产出模型指标与可复现的运行信息；若中途失败或取消，系统按标准状态机进行收敛与记录。
*图 3-4 训练任务流程图\_

### 3.2.4 推理任务流程

推理入口根据请求类型选择相应路径：单图与批量走常规预测链路，大幅 TIFF 采用切片策略以兼顾性能与内存安全。系统在创建任务与绑定模型后启动推理，按需生成可视化结果与结构化检测数据，并统计推理耗时与检测数量。任务状态、进度与输出路径全程可查询，便于集成与验收。
_图 3-5 推理任务流程图_

### 3.2.5 系统状态与日志

系统状态接口对 CPU、内存、磁盘与（可选）GPU 使用情况进行采集与汇总，形成标准化的健康与资源报告；日志接口用于读取系统或用户操作日志，支持按需清理与归档；缓存与磁盘占用提供查询与清理能力，保障长期运行的稳定性与可治理性。这些接口与训练/推理任务信息共同构成可观测与审计闭环。
_图 3-6 系统状态与日志流程图_

## 3.3 各模块名称及功能剖析

下面将从两种划分方式, 详细介绍源码中各模块及其功能。

### 3.3.1 基于源码的模块划分

- API 路由与端点（app/api）

主路由负责聚合并注册 v1 版本的各功能域接口，认证、资产、模型、训练、推理与系统治理的端点在此对外统一呈现；配合依赖注入与类型化返回，确保外部调用的一致性与可读性。

- 核心能力（app/core）

配置模块加载环境参数并初始化目录结构，数据库模块管理引擎、会话与表生命周期，认证与安全模块完成令牌签发与校验、密码加密等通用安全事务；资产存储与识别模块则围绕目录保障、路径规范与类型判别，为上层数据治理提供可复用的基座。

- 持久化模型（app/models）

用户、图像资产、模型以及训练/推理任务与其多对多关联表构成数据域的主体；它们承担字段与约束的真实落地，配合必要的辅助方法（如摘要与字典化）支撑查询、审计与结果归档。

- 数据模式（app/schemas）

Pydantic 模型为各接口的请求与响应提供类型化契约，既做参数校验也承载语义说明；从基础响应与系统信息到认证、上传/资产、推理/训练、模型/任务，覆盖服务调用的关键数据结构。

- 领域服务（app/services）

认证与令牌服务衔接用户身份与安全策略；上传与资产服务将文件保存、EXIF/尺寸解析与智能配对组织为可复用流程；模型服务管理登记、更新与激活；YOLO 服务负责设备选择与推理执行；训练与推理服务编排数据准备、执行过程、结果落盘与统计；任务服务统一管理状态与生命周期；日志与切片服务分别支撑可观测与大幅影像处理。

- 工具库（app/utils）

文件与目录操作、路径规范化、图像读写与 EXIF 解析、缓存策略等工程通用能力在此沉淀，作为服务与端点的轻量依赖，减少重复与耦合。

- 应用入口（main.py）

应用创建与生命周期管理在入口完成：初始化目录与数据表、注册中间件与路由、提供根路径与健康检查，并以统一的异常响应维护服务一致性。

### 3.3.2 基于功能的模块划分

- 认证与授权功能

功能入口位于认证端点，落地于认证与令牌服务，并依赖安全/认证核心能力与用户模型及相应 Schemas；整体形成用户身份到令牌治理的闭环。

- 资产管理功能

上传与资产端点承载入口，上传与资产服务完成持久化、元数据解析与智能配对；ImageAsset 模型与上传/资产相关 Schemas 作为数据承载，核心资产识别与存储组件提供底层支撑。

- 模型管理功能

模型端点与模型服务协同完成模型生命周期管理；Model 实体与 model Schemas 描述文件与指标的完整信息，用于后续训练与推理的可追溯引用。

- 训练管理功能

训练端点与训练/任务/YOLO 服务共同编排训练流程：从数据准备到恢复、导出与指标汇总；TrainTask 与关联表承载数据关系，training/task Schemas 确保入参与出参的规范一致。

- 推理管理功能

推理端点与推理/任务/YOLO/切片服务覆盖单图、批量与大幅影像的执行路径；InferenceTask 与关联表记录过程与结果，inference/task Schemas 确保入参与出参的规范一致。

- 系统治理功能

系统端点对外提供状态、日志、缓存与磁盘占用等服务；日志服务与缓存工具作为可观测与维护的支撑，基础 Schemas 则承载统一响应格式。

# 4 数据库设计与逻辑框图

为兼顾数据一致性、可追溯性与工程可维护性，本系统的数据库设计遵循“实体清晰、边界明确、关系可控”的原则：以用户、图像资产、上传批次、模型与任务为核心实体，将训练/推理过程中的多对多关联与运行状态显式化建模，并通过时间戳与指标字段保证对历史版本与评估结果的溯源能力。在此基础上，持久化结构既支撑面向流程的任务编排，也保障面向治理的审计与统计查询。

## 4.1 数据库内各表之间的逻辑关系

在本系统的数据域中，用户（USERS）是任务与数据进入平台的源头：每个用户可发起多个训练任务（TRAIN_TASKS）与推理任务（INFERENCE_TASKS），也可创建多个上传批次（UPLOAD_BATCHES）。上传批次（UPLOAD_BATCHES）用于组织一次性导入的数据集合，与图像资产（IMAGE_ASSETS）构成一对多的聚合关系，从而保证数据来源、处理策略与批次元信息的可追溯。模型（MODELS）作为算法能力的载体，被训练任务（TRAIN_TASKS）与推理任务（INFERENCE_TASKS）引用，体现“任务基于某一模型执行”的从属关系。训练任务（TRAIN_TASKS）与推理任务（INFERENCE_TASKS）在执行维度上分别与图像资产（IMAGE_ASSETS）建立多对多关联：同一任务可处理多张资产，同一资产也可被多个任务复用；该关联通过中间表 TRAIN_TASK_IMAGES 与 INFERENCE_TASK_IMAGES 显式建模，以维持范式化与查询效率。整体上，各实体之间的基数与约束为删除、恢复与审计等运维动作提供清晰边界，满足生产环境对一致性与合规性的要求。。

_图 4-1 数据库内各表之间的逻辑关系_

## 4.2 数据表结构

下面具体介绍数据库内各数据表的具体结构。

1. 用户表格 User
2. 图像资产 ImageAsset
3. 上传批次 UploadBatch
4. 模型 Model
5. 训练任务 TrainTask
6. 推理任务 InferenceTask

# 5 接口设计

本系统内每个接口都将包含必要的请求头约定、请求参数示例与响应示例。统一版本前缀为 /api/v1；除注册与登录外，其余受保护端点需在请求头携带 Authorization: Bearer `<token>`。数据格式为 application/json（上传使用 multipart/form-data）；时间统一采用 ISO 8601。

## 5.1 认证（Authentication）

### 5.1.1 接口：`POST /api/v1/auth/register`

简介：创建用户账号，写入用户名、邮箱与密码哈希。

请求头：Content-Type: application/json（无需 Token）

请求参数示例：

```json
{
    "username": "admin",
    "email": "admin@example.com",
    "password": "123456",
    "full_name": "系统管理员"
}
```

响应示例：

```json
{
    "success": true,
    "message": "用户注册成功",
    "data": {
        "user_id": 1,
        "username": "admin",
        "email": "admin@example.com"
    }
}
```

### 5.1.2 接口：`POST /api/v1/auth/login`

简介：验证凭证并签发访问令牌（JWT），用于访问受保护资源。

请求头：Content-Type: application/json（无需 Token）

请求参数示例：

```json
{
    "username": "admin",
    "password": "123456"
}
```

响应示例：

```json
{
    "success": true,
    "message": "登录成功",
    "data": {
        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "token_type": "bearer",
        "expires_in": 1800
    }
}
```

### 5.1.3 接口：`POST /api/v1/auth/logout`

简介：注销当前令牌并加入黑名单。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "登出成功"
}
```

### 5.1.4 接口：`GET /api/v1/auth/me`

简介：获取当前认证用户的基本资料。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "id": 1,
        "username": "admin",
        "email": "admin@example.com",
        "is_active": true,
        "is_superuser": false
    }
}
```

## 5.2 资产（Assets）

### 5.2.1 接口：`POST /api/v1/assets/upload/single`

简介：上传单个图像或标注文件，完成类型识别、元数据解析与入库。

请求头：Authorization: Bearer `<token>`；Content-Type: multipart/form-data

请求参数（multipart）：

```bash
file = @image.jpg
```

响应示例：

```json
{
    "success": true,
    "message": "文件上传成功",
    "data": {
        "asset_id": "img_20251009_001",
        "filename": "image.jpg",
        "asset_type": "image",
        "file_size": 1024000,
        "width": 1920,
        "height": 1080
    }
}
```

### 5.2.2 接口：`POST /api/v1/assets/upload/directory`

简介：按给定目录批量导入资产，支持智能配对与失败清单。

请求头：Authorization: Bearer `<token>`；Content-Type: application/json

请求参数示例：

```json
{
    "directory_path": "/path/to/dataset"
}
```

响应示例：

```json
{
    "success": true,
    "message": "目录上传完成",
    "data": {
        "batch_id": "batch_20251009_001",
        "total_files": 100,
        "processed_files": 95,
        "failed_files": 5,
        "failed_list": ["file1.txt", "file2.jpg"]
    }
}
```

### 5.2.3 接口：`GET /api/v1/assets/list`

简介：分页查询资产，支持类型与关键词筛选。

请求头：Authorization: Bearer `<token>`

查询参数示例：

```json
{
    "page": 1,
    "size": 20,
    "asset_type": "image",
    "search": "mangrove"
}
```

响应示例：

```json
{
    "success": true,
    "message": "获取资产列表成功",
    "data": {
        "assets": [
            {
                "id": 1,
                "filename": "image001.jpg",
                "asset_type": "image",
                "file_size": 1024000,
                "created_at": "2025-10-09T12:00:00Z"
            }
        ],
        "pagination": {
            "page": 1,
            "size": 20,
            "total": 100,
            "pages": 5
        }
    }
}
```

### 5.2.4 接口：`GET /api/v1/assets/{asset_id}`

简介：查询单个资产的元数据与配对信息。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "获取资产详情成功",
    "data": {
        "id": 1,
        "filename": "image001.jpg",
        "original_filename": "IMG_001.jpg",
        "asset_type": "image",
        "file_size": 1024000,
        "width": 1920,
        "height": 1080,
        "pairs": [
            {
                "id": 2,
                "filename": "image001.txt",
                "asset_type": "annotation"
            }
        ]
    }
}
```

### 5.2.5 接口：`DELETE /api/v1/assets/{asset_id}`

简介：删除指定资产记录（含磁盘与数据库的一致性处理）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "资产删除成功"
}
```

## 5.3 模型（Models）

### 5.3.1 接口：`POST /api/v1/models/`

简介：登记模型文件与元数据（类别集、类型、版本等）。

请求头：Authorization: Bearer `<token>`；Content-Type: application/json

请求参数示例：

```json
{
    "name": "yolo12x-mangrove",
    "display_name": "YOLO12X 红树林检测",
    "description": "基于红树林数据集训练的检测模型",
    "model_type": "yolo",
    "framework": "pytorch",
    "num_classes": 3,
    "class_names": ["species_a", "species_b", "species_c"]
}
```

响应示例：

```json
{
    "success": true,
    "message": "模型创建成功",
    "data": {
        "id": 10,
        "name": "yolo12x-mangrove",
        "version": "1.0.0",
        "is_active": true
    }
}
```

### 5.3.2 接口：`GET /api/v1/models/list`

简介：分页查询模型与状态。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "models": [
            {
                "id": 10,
                "name": "yolo12x-mangrove",
                "model_type": "yolo",
                "num_classes": 3,
                "is_active": true
            }
        ],
        "pagination": {
            "page": 1,
            "size": 20,
            "total": 8,
            "pages": 1
        }
    }
}
```

### 5.3.3 接口：`GET /api/v1/models/{model_id}`

简介：查询指定模型的完整元数据与指标。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "id": 10,
        "name": "yolo12x-mangrove",
        "description": "基于红树林数据集训练的检测模型",
        "num_classes": 3,
        "class_names": ["species_a", "species_b", "species_c"],
        "map_50": 0.82,
        "map_50_95": 0.61,
        "precision": 0.84,
        "recall": 0.8,
        "f1_score": 0.82,
        "inference_time": 12.5
    }
}
```

### 5.3.4 接口：`POST /api/v1/models/{model_id}/activate`

简介：设置某模型为当前激活状态，用于训练/推理默认引用。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "模型激活成功"
}
```

### 5.3.5 接口：`GET /api/v1/models/active/current`

简介：查询系统当前处于激活状态的模型信息。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "id": 10,
        "name": "yolo12x-mangrove",
        "is_active": true
    }
}
```

### 5.3.6 接口：`GET /api/v1/models/{model_id}/info`

简介：查询模型文件、哈希与来源等详细信息。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "file_path": "data/models/trained/yolo12x.pt",
        "file_size": 24357689,
        "file_hash": "f31a3e...673",
        "author": "team",
        "license": "MIT"
    }
}
```

## 5.4 训练（Training）

### 5.4.1 接口：`POST /api/v1/training/start`

简介：创建训练任务并启动执行，返回 task_id 与初始状态。

请求头：Authorization: Bearer `<token>`；Content-Type: application/json

请求参数示例：

```json
{
    "dataset_path": "data/imgassets/processed",
    "model": "yolo12x.pt",
    "epochs": 100,
    "batch_size": 16,
    "img_size": 640,
    "learning_rate": 0.001,
    "class_names": ["species_a", "species_b", "species_c"],
    "async_training": true
}
```

响应示例：

```json
{
    "success": true,
    "data": {
        "task_id": "train_20251009_001",
        "status": "running",
        "progress": 0.0
    }
}
```

### 5.4.2 接口：`GET /api/v1/training/jobs`

简介：分页查询训练任务与状态。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "tasks": [
            {
                "task_id": "train_20251009_001",
                "status": "running",
                "progress": 45.5,
                "created_at": "2025-10-09T10:00:00Z"
            }
        ]
    }
}
```

### 5.4.3 接口：`GET /api/v1/training/jobs/{job_id}`

简介：查询单个训练任务的配置、状态与当前进度。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "task_id": "train_20251009_001",
        "status": "running",
        "progress": 45.5,
        "log_path": "data/tasks/train/train_20251009_001.log"
    }
}
```

### 5.4.4 接口：`GET /api/v1/training/jobs/{job_id}/status`

简介：查询训练任务的状态机信息（pending/running/completed/failed/canceled）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "status": "running",
        "progress": 45.5
    }
}
```

### 5.4.5 接口：`POST /api/v1/training/jobs/{job_id}/stop`

简介：取消运行中的训练任务并释放资源。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "训练任务已停止"
}
```

### 5.4.6 接口：`GET /api/v1/training/jobs/{job_id}/logs`

简介：获取训练过程日志（分页或片段）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "log_path": "data/tasks/train/train_20251009_001.log",
        "lines": ["[10:00] epoch=1 loss=0.45", "..."]
    }
}
```

### 5.4.7 接口：`GET /api/v1/training/jobs/{job_id}/metrics`

简介：查询训练完成后的评估指标。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "map_50": 0.82,
        "map_50_95": 0.61,
        "precision": 0.84,
        "recall": 0.8,
        "f1_score": 0.82
    }
}
```

### 5.4.8 接口：`POST /api/v1/training/prepare-data`

简介：按比例划分 train/val 并规范数据目录。

请求头：Authorization: Bearer `<token>`

请求参数示例：

```json
{
    "dataset_path": "data/imgassets/processed",
    "train_ratio": 0.7,
    "val_ratio": 0.2
}
```

响应示例：

```json
{
    "success": true,
    "data": {
        "prepared": true,
        "train_count": 700,
        "val_count": 200
    }
}
```

### 5.4.9 接口：`POST /api/v1/training/export`

简介：导出训练完成的模型（如为部署格式）。

请求头：Authorization: Bearer `<token>`

请求参数示例：

```json
{
    "model_id": 10,
    "format": "pt",
    "output_dir": "data/models/trained/export"
}
```

响应示例：

```json
{
    "success": true,
    "message": "模型导出成功",
    "data": {
        "export_path": "data/models/trained/export/yolo12x.pt"
    }
}
```

### 5.4.10 接口：`GET /api/v1/training/runs`

简介：查询历史训练运行列表。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "runs": [
            { "task_id": "train_20251009_001", "status": "completed" },
            { "task_id": "train_20250912_002", "status": "failed" }
        ]
    }
}
```

## 5.5 推理（Inference）

### 5.5.1 接口：`POST /api/v1/inference/run`

简介：创建通用推理任务（可绑定模型与资产集合）。

请求头：Authorization: Bearer `<token>`；Content-Type: application/json

请求参数示例：

```json
{
    "model_id": 10,
    "image_ids": [1, 2, 3],
    "confidence": 0.25,
    "iou": 0.45
}
```

响应示例：

```json
{
    "success": true,
    "data": {
        "task_id": "infer_20251009_001",
        "status": "running",
        "progress": 0.0
    }
}
```

### 5.5.2 接口：`GET /api/v1/inference/jobs`

简介：分页查询推理任务与状态。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "tasks": [
            {
                "task_id": "infer_20251009_001",
                "status": "running",
                "progress": 24.0
            }
        ]
    }
}
```

### 5.5.3 接口：`GET /api/v1/inference/jobs/{job_id}`

简介：查询单个推理任务的配置与输出位置。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "task_id": "infer_20251009_001",
        "status": "running",
        "result_path": "data/tasks/inference/infer_20251009_001"
    }
}
```

### 5.5.4 接口：`GET /api/v1/inference/jobs/{job_id}/status`

简介：查询推理任务的当前状态与进度。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "status": "running",
        "progress": 24.0
    }
}
```

### 5.5.5 接口：`POST /api/v1/inference/jobs/{job_id}/stop`

简介：取消运行中的推理任务并释放资源。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "推理任务已停止"
}
```

### 5.5.6 接口：`GET /api/v1/inference/jobs/{job_id}/results`

简介：查询推理结果（检测框、类别与可视化输出）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "detections": [
            {
                "image_id": 1,
                "boxes": [
                    {
                        "xyxy": [100, 120, 260, 320],
                        "score": 0.92,
                        "cls": "species_a"
                    }
                ],
                "inference_time": 12.5
            }
        ],
        "result_path": "data/tasks/inference/infer_20251009_001"
    }
}
```

### 5.5.7 接口：`POST /api/v1/inference/single`

简介：对上传的单张图像执行推理并返回检测结果。

请求头：Authorization: Bearer `<token>`；Content-Type: multipart/form-data

请求参数（multipart）：

```bash
file = @image.jpg；form-data: conf=0.25；iou=0.45
```

响应示例：

```json
{
    "success": true,
    "data": {
        "image": "image.jpg",
        "boxes": [
            { "xyxy": [100, 120, 260, 320], "score": 0.92, "cls": "species_a" }
        ],
        "inference_time": 12.5
    }
}
```

### 5.5.8 接口：`POST /api/v1/inference/batch`

简介：对多张图像执行批量推理。

请求头：Authorization: Bearer `<token>`；Content-Type: multipart/form-data

请求参数（multipart）：

```bash
files = @image1.jpg；@image2.jpg
```

响应示例：

```json
{
    "success": true,
    "data": {
        "total_images": 2,
        "successful_inferences": 2,
        "details": [
            { "image": "image1.jpg", "detections": 3 },
            { "image": "image2.jpg", "detections": 1 }
        ]
    }
}
```

### 5.5.9 接口：`POST /api/v1/inference/tiff`

简介：对超大图像进行切片推理并汇总结果。

请求头：Authorization: Bearer `<token>`；Content-Type: multipart/form-data

请求参数（multipart）：

```bash
file = @large.tiff；form-data: tile_size=1024
```

响应示例：

```json
{
    "success": true,
    "data": {
        "tiles": [
            { "index": 0, "detections": 3 },
            { "index": 1, "detections": 5 }
        ],
        "total_detections": 8
    }
}
```

### 5.5.10 接口：`POST /api/v1/inference/assets`

简介：对指定资产ID集合执行推理。

请求头：Authorization: Bearer `<token>`；Content-Type: application/json

请求参数示例：

```json
{
    "model_id": 10,
    "asset_ids": [1, 2, 3],
    "confidence": 0.25,
    "iou": 0.45
}
```

响应示例：

```json
{
    "success": true,
    "data": {
        "task_id": "infer_20251009_002",
        "status": "running"
    }
}
```

### 5.5.11 接口：`POST /api/v1/inference/upload-and-infer`

简介：上传图像后立即执行单次推理并返回结果。

请求头：Authorization: Bearer `<token>`；Content-Type: multipart/form-data

请求参数（multipart）：

```bash
file = @image.jpg
```

响应示例：

```json
{
    "success": true,
    "data": {
        "image": "image.jpg",
        "detections": [
            { "xyxy": [100, 120, 260, 320], "score": 0.92, "cls": "species_a" }
        ]
    }
}
```

## 5.6 系统（System）

### 5.6.1 接口：`GET /api/v1/system/status`

简介：采集并返回 CPU、内存、磁盘、（可选）GPU 使用率与活跃任务数。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "cpu_usage": 45.2,
        "memory_usage": 68.5,
        "disk_usage": 32.1,
        "gpu_usage": 78.9,
        "active_tasks": 3
    }
}
```

### 5.6.2 接口：`GET /api/v1/system/logs`

简介：读取系统或用户操作日志（支持分页或片段返回）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "lines": [
            "[12:00] user=admin operation=upload file=image.jpg",
            "[12:05] user=admin operation=inference task=infer_20251009_001"
        ]
    }
}
```

### 5.6.3 接口：`GET /api/v1/system/cache`

简介：查询缓存占用与策略。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "entries": 124,
        "default_ttl": 3600,
        "max_cache_size": "1GB"
    }
}
```

### 5.6.4 接口：`GET /api/v1/system/disk-usage`

简介：查询磁盘空间使用统计。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "total": "500GB",
        "used": "120GB",
        "free": "380GB"
    }
}
```

### 5.6.5 接口：`POST /api/v1/system/cleanup`

简介：执行系统级清理任务（日志归档、缓存清理等）。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "message": "系统清理完成"
}
```

### 5.6.6 接口：`GET /api/v1/system/health`

简介：返回服务健康状态，用于探针或外部监控。

请求头：Authorization: Bearer `<token>`

响应示例：

```json
{
    "success": true,
    "data": {
        "status": "healthy",
        "app_name": "MDS-Server",
        "version": "1.0.0"
    }
}
```

# 6 函数名称与功能设计

## 6.1 应用入口与全局

**1. main.py / lifespan(app)**

说明：管理应用的启动与退出生命周期。启动阶段完成目录与数据库表初始化、路由和中间件注册；退出阶段进行资源回收与句柄释放，保证服务稳定与可恢复。

**2. main.py / health_check()**

说明：提供健康检查结果，返回应用名称、版本与就绪状态，便于外部监控与探针集成。

## 6.2 核心模块（Core）

**1. app/core/config.py / Settings（类）**

说明：加载环境变量与配置项（如数据库、YOLO 参数、目录路径），在应用启动时完成数据根目录的初始化，为各模块提供统一的配置上下文。

**2. app/core/database.py / init_database()**

说明：初始化数据库引擎与会话，检查并按需创建基础数据表，确保持久化层处于可用状态。

**3. app/core/database.py / create_tables() 与 drop_tables()**

说明：根据模型元数据统一创建或删除数据库表，服务于首次部署、迁移与开发测试场景，保障结构一致性。

**4. app/core/database.py / get_db()**

说明：提供数据库会话的依赖注入入口，确保请求范围内的会话创建与关闭，避免连接泄漏。

**5. app/core/security.py / create_access_token(data, expires_delta)**

说明：依据安全策略签发 JWT 访问令牌，写入身份与过期信息；与令牌校验流程配套，保证受保护接口的鉴权可靠。

**6. app/core/security.py / verify_token(token)**

说明：校验访问令牌的有效性与签名，解析载荷并返回身份上下文，用于受保护接口的访问控制。

**7. app/core/asset_storage.py / ensure_directories()**

说明：确保数据根目录及子目录（images、models、logs、tasks、results、cache 等）存在且权限正确，防止运行期路径缺失导致的失败。

**8. app/core/asset_processor.py / detect_asset_type(file_path)**

说明：根据文件扩展名与路径上下文识别资产类型与格式（图像、标注或其他），为入库、配对与后续处理提供依据。

## 6.3 持久化模型（Models）

**1. app/models/user.py / User.to_dict()**

说明：将用户实体关键字段以字典形式输出，用于接口响应与审计展示，避免泄露敏感信息。

**2. app/models/model.py / Model.get_summary()**

说明：生成模型的概要信息（名称、版本、类别集与核心指标），用于管理界面与接口的快速展示。

**3. app/models/imgasset.py / ImageAsset.update_pair(paired_id)**

说明：为图像与标注建立配对关系或更新配对状态，维持数据治理阶段的一致性与可追溯性。

## 6.4 领域服务（Services）

**1. app/services/auth_service.py / login(username, password)**

说明：验证用户凭证并签发访问令牌，记录必要的审计日志，作为受保护接口的前置步骤。

**2. app/services/auth_service.py / register(payload)**

说明：创建新用户，完成重复性校验与密码加密，返回注册结果与基础资料。

**3. app/services/token_service.py / cleanup_expired_tokens()**

说明：清理过期或被拉黑的令牌，维持认证体系的有效性与安全性；可配置定期执行。

**4. app/services/upload_service.py / save_and_register(file, metadata)**

说明：完成上传文件的落盘、基础校验与元数据抽取，在数据库登记资产记录；对异常进行标准化返回，便于前端提示。

**5. app/services/imgasset_service.py / try_pair_assets_by_basename(asset)**

说明：以基础文件名为键尝试为图像与标注建立配对，更新双方引用与状态，降低训练与推理前的数据准备成本。

**6. app/services/imgasset_service.py / get_asset_detail(asset_id)**

说明：查询单个资产的完整元数据与配对信息，并封装统一响应结构，便于界面直接呈现。

**7. app/services/model_service.py / create_model(payload)**

说明：登记新的模型实体与元数据（类别、版本、指标占位等），完成必要的输入校验，返回模型标识用于后续引用。

**8. app/services/model_service.py / activate_model(model_id)**

说明：将指定模型设为激活态，影响训练或推理的默认引用；写入状态与时间戳，保证审计可追溯。

**9. app/services/yolo_service.py / get_device()**

说明：自动选择 CUDA、MPS 或 CPU 作为执行设备，在不可用时回落到更通用选项，保证多环境下的可运行性。

**10. app/services/yolo_service.py / load_model(model_path, force_reload=False)**

说明：加载并缓存 YOLO 模型实例，支持按需强制刷新；与设备选择协作，降低重复初始化开销。

**11. app/services/yolo_service.py / predict_single(image_path, model_path, output_dir, conf, iou)**

说明：对单张图像执行推理，返回结构化检测结果与可视化输出，并记录耗时指标，便于评估与复盘。

**12. app/services/yolo_service.py / clear_cache()**

说明：清理模型与中间结果的缓存目录，释放磁盘与显存资源，保障服务长期运行的健康度。

**13. app/services/training_service.py / start_training(config)**

说明：校验训练配置与数据完整性，准备数据集并划分训练与验证集，启动训练流程并返回任务标识，过程中持续写回进度与日志。

**14. app/services/training_service.py / resume_training(task_id)**

说明：在中断后恢复训练执行上下文（如从最新检查点），提高长时任务的可恢复性。

**15. app/services/training_service.py / export_model(task_id, format, output_dir)**

说明：将训练完成的模型导出为指定格式并落盘，返回可交付的路径，便于部署与分发。

**16. app/services/inference_service.py / run_inference(request)**

说明：根据请求类型选择单图、批量或大幅影像切片路径执行推理，统一组织结果与统计信息，返回任务标识或即时结果。

**17. app/services/inference_service.py / collect_results(task_id)**

说明：归集推理任务的检测结果与可视化产物，打包输出路径与计数信息，便于下载与审查。

**18. app/services/task_service.py / create_train_task(config) 与 create_inference_task(config)**

说明：创建标准化的训练或推理任务记录，分配唯一任务标识，初始化状态与进度，作为生命周期治理的入口。

**19. app/services/task_service.py / update_task_status(task_id, status, progress)**

说明：在执行期间持续更新状态与进度，在完成或失败时固化终态，保障状态机的单向一致性。

**20. app/services/task_service.py / cancel_task(task_id)**

说明：对待运行或运行中的任务进行取消操作，释放资源并写入取消原因，避免并发竞态与历史污染。

**21. app/services/log_service.py / read_logs(scope, range)**

说明：按范围读取系统或用户操作日志，支持分页或片段返回，满足问题定位与审计留痕。

**22. app/services/slice_service.py / slice_tiff(image_path, tile_size)**

说明：对超大幅 TIFF 影像进行切片并输出索引信息，供批量推理与结果汇总使用，兼顾性能与内存安全。

## 6.5 工具库（Utils）

**1. app/utils/file_utils.py / ensure_file(path) 与 make_dirs(path)**

说明：文件存在性校验与目录创建的通用实现，减少上层重复代码与路径错误。

**2. app/utils/image_utils.py / read_image(path) 与 extract_exif(path)**

说明：图像读写与 EXIF 元数据抽取的轻量封装，为资产解析与质量控制提供基础能力。

**3. app/utils/cache_utils.py / clear(pattern) 与 info()**

说明：按规则清理缓存并返回占用信息，提供简单可控的容量治理手段。

# 7 算法与逻辑设计

我们将概括与阐明本软件在关键环节所采用的技术路径与处理方法，包括资产类型识别与配对、超大幅影像的切片与索引合并、检测后处理（置信度与 NMS）、训练数据准备与划分、设备选择与资源调度、统一任务状态机与取消/恢复策略、缓存治理与清理、EXIF/地理信息解析，以及指标汇总与可视化输出等。

## 7.1 资产类型识别与配对算法

在多源数据场景下，项目需要准确识别图像与标注的类型和格式，并在入库阶段建立稳定的配对关系，降低训练与推理前的数据准备成本。

输入与输出：输入为待入库的文件（例如 JPG、PNG、TIFF、TXT、JSON、XML、YAML 等），输出为规范化的资产记录及其配对状态（图像↔标注）。

核心步骤：系统依据扩展名、路径与命名约定判断资产类型与格式；抽取基本元数据（尺寸、文件大小、EXIF）；以基础文件名为键查找对应标注或图像并建立双向配对；对大小写差异、后缀变体和批次随机前缀进行容错处理。

关键参数：类型与格式白名单；基础名匹配策略；批次与目录策略（original/processed）；异常文件的跳过与记录策略。

边界与异常：当文件损坏或格式不支持时，返回标准错误并记录失败清单；当存在多候选配对时采用可配置优先级（如同目录优先）。

性能取舍：识别过程为线性扫描与哈希索引的组合，在数据量大时通过批处理与目录分级降低磁盘 IO；配对操作以基础名哈希表实现近似 O(1) 查找。

## 7.2 大幅 TIFF 切片与索引合并策略

遥感或超大幅图像推理对内存与时延敏感，切片策略可以提高吞吐并保证稳定性。

输入与输出：输入为大幅 TIFF 图像与切片参数（例如 tile_size、重叠边界）；输出为切片集合及其在原图坐标系中的位置索引，以及汇总后的检测结果。

核心步骤：按指定切片尺寸进行规则分块，必要时设置重叠以避免边缘漏检；对子图推理后将检测框坐标映射回原图坐标；汇总各切片结果并去重合并。

关键参数：tile_size（如 1024）；overlap（如 32）；坐标映射与边界裁剪开关；并发度与批次大小。

边界与异常：当图像尺寸无法整除切片尺寸时，最后一块进行填充或边界裁剪；当切片推理失败时记录并跳过，保留可复现信息。

性能取舍：通过分块并行提升吞吐，同时控制单块内存占用；结果合并采用空间去重策略与置信度阈值，平衡精度与效率。

## 7.3 YOLO 推理后处理算法

在目标检测任务中，需要对模型输出进行置信度筛选与非极大值抑制（NMS），得到稳定的最终检测结果。

输入与输出：输入为模型原始检测框与分数；输出为去重后的检测框集合（含类别与分数），并提供统计与可视化产物。

核心步骤：先按置信度阈值过滤低分框；随后基于 IoU 阈值进行 NMS 去重；将类别索引映射为业务类别名，生成结构化输出与可视化图。

关键参数：confidence（如 0.25）；iou（如 0.45）；类别映射与最小框面积阈值（可选）。

边界与异常：当类别缺失或映射不一致时采用默认类别或拒绝处理；对异常输出（坐标越界）进行裁剪。

性能取舍：采用向量化或库内优化的 NMS 实现，优先使用 GPU；在批量模式下进行分组处理，减少重复计算。

## 7.4 训练数据准备与划分策略

合理的数据划分与规范化整理是获得稳健模型的前提，尤其在类别不均衡与数据质量参差的情况下。

输入与输出：输入为原始数据目录与配置（train_ratio、val_ratio、类别集）；输出为规范化的训练与验证集目录结构及统计报告。

核心步骤：根据配置比例划分 train/val；对类别分布进行简单均衡尝试（如最小过采样或过滤重复）；拷贝或重定位到任务目录；生成数据清单与指标基线。

关键参数：划分比例；类别集；质量过滤开关与阈值（如最小分辨率）。

边界与异常：对缺少标注或格式不合规的样本进行隔离与记录；在数据不足时提示并拒绝启动训练。

性能取舍：文件操作采用批处理与并行拷贝；目录结构按任务 ID 归档，兼顾复用与隔离。

## 7.5 设备选择与资源调度策略

在多种硬件环境下自动选择可用设备并进行资源管理，保证任务稳定性与吞吐。

输入与输出：输入为硬件可用性与任务参数；输出为选择的执行设备与资源配置（显存/并行度），并记录选择过程。

核心步骤：按优先级检测 CUDA → MPS → CPU；根据任务类型与批次大小设置并行参数与缓存策略；在显存不足时回退到较小批次或 CPU。

关键参数：设备优先级；最大并行度；缓存与日志开关；错误回退策略。

边界与异常：在设备不可用或驱动异常时进行回退并记录；长期任务定期清理显存与缓存。

性能取舍：在 GPU 环境优先获得高吞吐；在 CPU 环境强调稳定与可复现。

## 7.6 任务状态机与取消/恢复策略

统一的任务状态机保证训练与推理流程的确定性与可审计性，并为失败恢复与取消提供工程化边界。

输入与输出：输入为任务创建请求与执行事件；输出为任务状态（pending、running、completed、failed、canceled）及其日志与指标。

核心步骤：任务从 pending 进入 running；在成功时收敛至 completed 并固化输出；异常进入 failed 并记录错误；在 pending 或 running 阶段可取消，进入 canceled 并进行幂等清理。

关键参数：状态迁移规则；取消幂等性；失败记录粒度；恢复入口（如 checkpoint）。

边界与异常：禁止从终态回流，避免历史污染；记录时间戳与任务 ID 以保障对账与审计。

性能取舍：状态更新采用轻量写入与批量汇总，减少锁竞争与 IO 压力。

## 7.7 缓存治理与清理策略

长时间运行的服务需要对模型与结果缓存进行治理，控制容量并保证命中效率。

输入与输出：输入为缓存路径与策略配置；输出为缓存信息与清理结果。

核心步骤：按命名规则与 TTL 管理缓存文件；定期清理过期或大体积文件；提供信息接口用于占用统计与审计。

关键参数：默认 TTL；最大容量；清理模式（按模式匹配或全量）。

边界与异常：清理失败时记录并跳过；对关键文件设置保护标识。

性能取舍：清理与统计采用异步或分批执行，减少对主流程的影响。

## 7.8 EXIF 与地理信息解析

在野外采样与航拍场景下，拍摄元数据与地理坐标对后续分析具有重要意义。

输入与输出：输入为图像文件；输出为规范化的 EXIF 字段与地理坐标（如经纬度与海拔）。

核心步骤：读取图像头信息并解析 EXIF 字段；对坐标进行格式化与合法性校验；将元数据写入资产记录并参与检索。

关键参数：EXIF 字段白名单；坐标容错与单位转换；时间戳标准化。

边界与异常：当 EXIF 缺失时采用默认占位或空值；对异常坐标进行拒绝或修正。

性能取舍：解析过程轻量化，批量导入时按队列进行，降低阻塞。

## 7.9 指标汇总与可视化输出

将训练与推理的关键结果转化为可检索与可审阅的指标与图像产物。

输入与输出：输入为检测结果、日志与中间文件；输出为指标 JSON、可视化图像与汇总报告。

核心步骤：汇总检测数量、耗时、类别分布与精度指标；生成标注可视化与示意图；按任务 ID 归档并对外提供可下载路径。

关键参数：指标集合（mAP、Precision、Recall、F1、Inference Time）；可视化颜色与样式（可配置）。

边界与异常：在结果不完整或文件缺失时保留部分报告并给出提示；对异常任务进行标记。

性能取舍：汇总过程采用增量写入与延迟生成，避免阻塞主执行。

# 8 部署说明与运行设计

## 8.1 系统运行环境要求

### 8.1.1 硬件环境

计算资源：

- 最低配置：4核CPU，8GB内存，20GB可用磁盘空间
- 推荐配置：8核以上CPU，16GB以上内存，GPU（支持CUDA 11.0+ 或 MPS），100GB以上可用磁盘空间
- GPU支持：NVIDIA GPU（计算能力7.0+），配备相应CUDA驱动

存储资源：

- 需要保证 data/目录及其子目录具有读写权限
- 建议使用SSD硬盘以提升模型加载和推理性能

### 8.1.2 软件环境

- 操作系统：Linux (Ubuntu 18.04+ / CentOS 7+)，Windows 10/11，macOS 10.15+
- Python版本：Python 3.12
- 数据库：SQLite 3.32.0+（默认），PostgreSQL 12+（生产环境推荐）
- 依赖管理：pip 20.0+

## 8.2 系统部署流程

### 8.2.1 环境准备与依赖安装

- 步骤1：获取代码与创建环境

```bash
git clone <repository-url>
cd mds-server
python -m venv venv
source venv/bin/activate  # Linux/macOS
# venv\Scripts\activate  # Windows
pip install -r requirements.txt
```

- 步骤2：PyTorch与CUDA支持（如需要GPU）

```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

### 8.2.2 配置文件设置

系统支持多环境配置，通过 .env 文件或环境变量进行配置。下面给出创建配置文件（.env）的实例:

```dotenv
# 数据库配置
DATABASE_URL=sqlite:///./data/mds.db
# 或 PostgreSQL: postgresql://user:password@localhost/mds
# 安全配置
SECRET_KEY=your-secret-key-here
ACCESS_TOKEN_EXPIRE_MINUTES=30
# 运行配置
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=INFO
# 文件存储路径
DATA_DIR=./data
IMAGE_UPLOAD_DIR=./data/images
MODEL_STORAGE_DIR=./data/models
```

### 8.2.3 数据目录初始化

系统启动时会自动创建所需目录结构：

## 8.3 系统启动与运行

### 8.3.1 开发环境启动

方式一：直接启动（推荐用于开发）, 在命令行激活虚拟环境后执行

```bash
python main.py
```

方式二：使用Uvicorn服务器, 直接在命令行执行

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### 8.3.2 生产环境部署

- 使用Gunicorn（Linux环境）：

```bash
pip install gunicorn
gunicorn -w 4 -k uvicorn.workers.UvicornWorker main:app --bind 0.0.0.0:8000
```

- 使用Docker部署：

```dockerfile
# Dockerfile示例
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["python", "main.py"]
```

构建docker镜像并运行：

```bash
docker build -t mds-server .
docker run -p 8000:8000 -v ./data:/app/data mds-server
```

## 8.4 系统验证与健康检查

系统启动后，可通过以下方式在命令行验证运行状态：

- 基础健康检查

```bash
# 检查API服务状态
curl http://localhost:8000/health
# 检查系统信息
curl http://localhost:8000/api/v1/system/status
```

- 预期响应示例

```json
{
    "status": "healthy",
    "timestamp": "2024-01-20T10:30:00Z",
    "version": "1.0.0",
    "database": "connected",
    "disk_usage": "85%"
}
```

- API文档访问

系统启动后，可访问以下地址查看交互式API文档：

Swagger UI：http://localhost:8000/docs

ReDoc：http://localhost:8000/redoc

## 8.5 系统运维监控

系统提供统一的日志接口进行监控, 同时提供数据备份与恢复功能。

1. 日志文件位于 data/logs/ 目录
    - app.log：应用运行日志
    - access.log：API访问日志
2. 数据库和重要文件执行备份

```bash
sqlite3 data/mds.db ".backup backup/mds.backup.db"
tar -czf backup/models_$(date +%Y%m%d).tar.gz data/models/
tar -czf backup/images_$(date +%Y%m%d).tar.gz data/images/
```

## 8.6 任务执行可靠性设计

系统对训练任务与推理任务采用统一的状态机治理，以保证流程可控、行为可审计。任务初始进入 pending（已创建，资源与参数校验尚未完成），当资源就绪与执行开始后转为 running，并持续上报进度（progress）、阶段日志与关键指标。执行成功收敛到 completed，系统将固化输出（模型指标或推理结果）与复现信息；如遇异常则进入 failed，并记录错误原因、堆栈摘要与可恢复线索。针对运维动作，任务可在 pending 或 running 阶段被显式取消，状态转为 canceled，系统负责释放占用资源、关闭句柄并确保幂等的清理过程。所有状态迁移均遵循单向、有限的边界：从 pending 到 running、从 running 到 completed/failed/canceled，不支持从终态回流，以避免竞态与历史污染；同时通过任务ID与时间戳实现可追溯与对账。该状态机在工程层面保障了任务生命周期的确定性与一致性，也为失败恢复、结果归档与合规审计提供了稳定的基础。

# 9 结语

该设计说明系统地阐述了人工营造红树林智能识别分类软件（MDS Server V1.0）的设计理念、技术实现与未来展望。整套方案旨在将复杂的“数据—算法—任务—运营”链条，转化为一个可落地、可运维、可持续迭代的专业后端平台，以满足政府、科研单位及企业在红树林生态治理中的大规模数据处理、智能识别与成果归档需求。其核心价值在于深度融合专业业务与软件工程实践。系统采用清晰的层次化架构（API→Schemas→Services→Models/Database→Core→Utils），确保了高内聚低耦合，为长期演进奠定基础。

技术选型上，以FastAPI、SQLAlchemy、Ultralytics YOLO等成熟框架为核心，兼顾高性能、强类型安全与开发效率，并通过灵活的CUDA/MPS/CPU设备选择策略保障了不同硬件环境下的可用性。

系统功能构建了一套完整闭环。从用户认证与资产管理，到模型训练与智能推理，再到系统状态监控与运维治理，每一环节都经过精心设计。其功能架构由四个紧密协作的核心域构成，形成了稳定高效的支持体系。

在技术创新层面，系统针对性地解决了多项业务挑战：通过资产类型识别与配对算法，自动化处理多源异构数据，显著降低准备成本；采用大幅TIFF切片与索引合并策略，攻克了超大影像推理的内存与性能瓶颈；设计统一的任务状态机与可靠的取消/恢复策略，确保了训练与推理过程的确定性、可审计性及资源安全；集成从系统资源、任务日志到模型指标的全面监控，提供了强大的可观测性支持。数据库设计遵循“实体清晰、边界明确、关系可控”的原则，为所有业务操作提供了可靠的数据持久化与追溯能力。

展望未来，所设计的系统拥有可期待的演进空间，包括引入语义分割、变化检测等更多模型以应对更精细化需求，融合多光谱、SAR等多源遥感数据提升精度，适配云原生与分布式部署以处理超大规模数据，以及集成高级分析与可视化功能，提供更深入的决策支持。

MDS Server V1.0凭借其严谨的架构、完备的功能、创新的技术及清晰的演进路径，打造了一个专业、可靠、易用的智能识别后端平台。它致力于让红树林生态治理中的每一次识别与每一份成果都更加精准、高效和值得信赖，为守护宝贵的蓝碳生态系统提供了重要的技术基础设施与产品化方案。
