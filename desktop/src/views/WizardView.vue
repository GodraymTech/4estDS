<template>
  <div class="wizard-view">
    <div class="eco-card wizard-steps">
      <el-steps :active="step" finish-status="success" align-center>
        <el-step title="选择监测类型" description="单木株高 / 互花米草 / 综合 / 批处理" />
        <el-step title="选取数据与参数" description="正射影像、可选高程与算法档位" />
        <el-step title="预检确认并启动" description="核验空间对齐与算力准备度" />
      </el-steps>
    </div>

    <!-- Step 1: 任务类型 -->
    <section v-if="step === 0" class="step-panel eco-card">
      <h3 class="eco-section-title">第 1 步：请选择要执行的监测业务</h3>
      <div class="op-grid">
        <div
          v-for="item in operations"
          :key="item.key"
          class="op-card"
          :class="{ selected: form.operation === item.key }"
          @click="form.operation = item.key"
        >
          <div class="op-badge">{{ item.tag }}</div>
          <div class="op-title">{{ item.title }}</div>
          <div class="op-desc">{{ item.desc }}</div>
        </div>
      </div>

      <div class="step-actions">
        <div />
        <el-button type="primary" size="large" @click="step = 1">下一步：配置数据</el-button>
      </div>
    </section>

    <!-- Step 2: 数据与参数 -->
    <section v-if="step === 1" class="step-panel eco-card">
      <h3 class="eco-section-title">第 2 步：选取影像、高程数据与解译参数</h3>

      <el-form label-position="top" class="wiz-form">
        <!-- 单景输入 -->
        <template v-if="form.operation !== 'batch'">
          <el-form-item label="正射遥感影像 (DOM GeoTIFF)" required>
            <div class="path-picker">
              <el-input v-model="form.image" placeholder="请选择服务器上的影像或上传本地文件" readonly />
              <el-button type="primary" plain @click="openPicker('image', 'file', 'raster', '选择正射影像')">
                浏览 / 上传影像
              </el-button>
            </div>
          </el-form-item>

          <el-form-item v-if="form.operation === 'infer' || form.operation === 'assess'" label="高程数据来源（用于提取单木株高与冠体体积）">
            <el-radio-group v-model="elevMode" class="elev-radios">
              <el-radio-button value="none">不测株高（仅冠幅）</el-radio-button>
              <el-radio-button value="dsm_only">单独 DSM</el-radio-button>
              <el-radio-button value="dsm_dem">DSM + DEM</el-radio-button>
              <el-radio-button value="chm">现成 CHM</el-radio-button>
              <el-radio-button value="las">LAS/LAZ 点云</el-radio-button>
            </el-radio-group>

            <div v-if="elevMode !== 'none'" class="elev-files">
              <div v-if="elevMode === 'dsm_only' || elevMode === 'dsm_dem'" class="path-picker">
                <el-input v-model="form.dsm_path" placeholder="选择 DSM 数字表面模型 (.tif)" readonly />
                <el-button @click="openPicker('dsm_path', 'file', 'raster', '选择 DSM 栅格')">选择 DSM</el-button>
              </div>
              <div v-if="elevMode === 'dsm_dem'" class="path-picker">
                <el-input v-model="form.dem_path" placeholder="选择 DEM 数字高程模型 (.tif)" readonly />
                <el-button @click="openPicker('dem_path', 'file', 'raster', '选择 DEM 栅格')">选择 DEM</el-button>
              </div>
              <div v-if="elevMode === 'chm'" class="path-picker">
                <el-input v-model="form.chm_path" placeholder="选择 CHM 冠层高度模型 (.tif)" readonly />
                <el-button @click="openPicker('chm_path', 'file', 'raster', '选择 CHM 栅格')">选择 CHM</el-button>
              </div>
              <div v-if="elevMode === 'las'" class="path-picker">
                <el-input v-model="form.las_path" placeholder="选择激光雷达点云 (.las / .laz)" readonly />
                <el-button @click="openPicker('las_path', 'file', 'las', '选择点云文件')">选择点云</el-button>
              </div>
            </div>
          </el-form-item>
        </template>

        <!-- 批处理输入 -->
        <template v-else>
          <el-form-item label="待处理正射影像文件夹" required>
            <div class="path-picker">
              <el-input v-model="form.input_dir" placeholder="请选择存放多景 GeoTIFF 的服务器目录" readonly />
              <el-button type="primary" plain @click="openPicker('input_dir', 'dir', 'all', '选择影像目录')">
                选择文件夹
              </el-button>
            </div>
          </el-form-item>

          <div class="two-col">
            <el-form-item label="批量联动模式">
              <el-switch v-model="form.check_invasion" active-text="单木 + 互花米草同步解译" inactive-text="仅红树林单木解译" />
            </el-form-item>
            <el-form-item label="文件匹配通配符">
              <el-input v-model="form.file_glob" placeholder="*.tif" />
            </el-form-item>
          </div>

          <el-form-item label="可选高程文件夹（按文件名自动匹配每景株高）">
            <div class="two-col">
              <div class="path-picker">
                <el-input v-model="form.dsm_dir" placeholder="可选：DSM 文件夹" readonly clearable />
                <el-button @click="openPicker('dsm_dir', 'dir', 'all', '选择 DSM 文件夹')">选 DSM 目录</el-button>
                <el-button v-if="form.dsm_dir" link @click="form.dsm_dir = ''">清空</el-button>
              </div>
              <div class="path-picker">
                <el-input v-model="form.dem_dir" placeholder="可选：DEM 文件夹（配合 DSM）" readonly />
                <el-button @click="openPicker('dem_dir', 'dir', 'all', '选择 DEM 文件夹')">选 DEM 目录</el-button>
                <el-button v-if="form.dem_dir" link @click="form.dem_dir = ''">清空</el-button>
              </div>
              <div class="path-picker">
                <el-input v-model="form.chm_dir" placeholder="可选：CHM 文件夹" readonly />
                <el-button @click="openPicker('chm_dir', 'dir', 'all', '选择 CHM 文件夹')">选 CHM 目录</el-button>
                <el-button v-if="form.chm_dir" link @click="form.chm_dir = ''">清空</el-button>
              </div>
              <div class="path-picker">
                <el-input v-model="form.las_dir" placeholder="可选：LAS/LAZ 点云文件夹" readonly />
                <el-button @click="openPicker('las_dir', 'dir', 'all', '选择点云文件夹')">选点云目录</el-button>
                <el-button v-if="form.las_dir" link @click="form.las_dir = ''">清空</el-button>
              </div>
            </div>
          </el-form-item>
        </template>

        <div class="two-col">
          <el-form-item label="处理速度档位">
            <el-radio-group v-model="form.profile">
              <el-radio-button value="fast">快速</el-radio-button>
              <el-radio-button value="standard">标准（推荐）</el-radio-button>
              <el-radio-button value="fine">精细</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <el-form-item label="识别灵敏度">
            <el-radio-group v-model="form.sensitivity">
              <el-radio-button value="strict">严格（少误检）</el-radio-button>
              <el-radio-button value="standard">均衡（推荐）</el-radio-button>
              <el-radio-button value="loose">宽松（多检出）</el-radio-button>
            </el-radio-group>
          </el-form-item>
        </div>

        <div class="two-col">
          <el-form-item
            v-if="form.operation === 'invasion' || form.operation === 'assess' || (form.operation === 'batch' && form.check_invasion)"
            label="互花米草多尺度层级（1 级最快，2~3 级兼顾大小斑块，4 级覆盖超大连片）"
          >
            <el-select v-model="form.invasion_tile_levels" style="width: 100%">
              <el-option :value="1" label="1 级尺度 (2048px) — 快速常规" />
              <el-option :value="2" label="2 级尺度 (2048 + 4096px) — 推荐均衡" />
              <el-option :value="3" label="3 级尺度 (2048 + 4096 + 8192px) — 精细多尺度" />
              <el-option :value="4" label="4 级尺度 (含 16384px) — 超大潮滩连片" />
            </el-select>
          </el-form-item>

          <el-form-item label="任务备注名称（可选）">
            <el-input v-model="form.title" placeholder="留空则按影像文件名自动命名" />
          </el-form-item>
        </div>
      </el-form>

      <div class="step-actions">
        <el-button @click="step = 0">上一步</el-button>
        <el-button type="primary" size="large" :loading="preflighting" @click="goPreflight">
          下一步：提交前预检
        </el-button>
      </div>
    </section>

    <!-- Step 3: 预检与启动 -->
    <section v-if="step === 2" class="step-panel eco-card">
      <h3 class="eco-section-title">第 3 步：空间与算力预检确认</h3>

      <div v-if="preflightResult" class="preflight-box">
        <el-alert
          :type="preflightResult.ok ? 'success' : 'error'"
          :closable="false"
          show-icon
          :title="preflightResult.ok ? '预检通过，可以安全提交解译任务' : '预检发现阻塞问题，请返回修改数据或配置'"
        />

        <div v-if="preflightResult.image_info" class="meta-grid">
          <div class="meta-item"><span>影像名称</span><strong>{{ preflightResult.image_info.file_name }}</strong></div>
          <div class="meta-item"><span>像素分辨率</span><strong class="tabular-nums">{{ preflightResult.image_info.width }} × {{ preflightResult.image_info.height }}</strong></div>
          <div class="meta-item"><span>地面分辨率</span><strong class="tabular-nums">{{ preflightResult.image_info.gsd_m }} m</strong></div>
          <div class="meta-item"><span>有效面积估算</span><strong class="tabular-nums">{{ preflightResult.image_info.valid_area_hm2 }} hm²</strong></div>
          <div class="meta-item"><span>文件大小</span><strong class="tabular-nums">{{ preflightResult.image_info.file_size_mb }} MB</strong></div>
          <div class="meta-item"><span>无数据占比</span><strong class="tabular-nums">{{ (preflightResult.image_info.nodata_ratio * 100).toFixed(1) }}%</strong></div>
        </div>

        <div v-if="preflightResult.batch_preview" class="batch-preview">
          <div class="meta-grid">
            <div class="meta-item"><span>待处理影像总数</span><strong class="tabular-nums">{{ preflightResult.batch_preview.total_images }} 景</strong></div>
            <div class="meta-item"><span>匹配高程影像</span><strong class="tabular-nums">{{ preflightResult.batch_preview.matched_elevation_count }} 景</strong></div>
          </div>
          <el-table :data="preflightResult.batch_preview.samples" size="small" style="margin-top:12px">
            <el-table-column prop="name" label="影像名称" />
            <el-table-column prop="dsm" label="DSM"><template #default="{ row }">{{ row.dsm || "-" }}</template></el-table-column>
            <el-table-column prop="dem" label="DEM"><template #default="{ row }">{{ row.dem || "-" }}</template></el-table-column>
            <el-table-column prop="chm" label="CHM"><template #default="{ row }">{{ row.chm || "-" }}</template></el-table-column>
            <el-table-column prop="las" label="点云"><template #default="{ row }">{{ row.las || "-" }}</template></el-table-column>
          </el-table>
        </div>

        <div v-if="preflightResult.issues.length" class="issues-list">
          <div v-for="(item, idx) in preflightResult.issues" :key="idx" class="issue-row" :class="item.severity.toLowerCase()">
            <el-tag size="small" :type="item.severity === 'ERROR' ? 'danger' : 'warning'">{{ item.severity }}</el-tag>
            <span>[{{ item.component }}] {{ item.message }}</span>
          </div>
        </div>
      </div>

      <div class="step-actions">
        <el-button @click="step = 1">返回修改</el-button>
        <el-button
          type="primary"
          size="large"
          :disabled="!preflightResult?.ok"
          :loading="submitting"
          @click="submitJob"
        >
          立即提交到服务器队列
        </el-button>
      </div>
    </section>

    <FileSelectorModal
      v-model="picker.open"
      :mode="picker.mode"
      :file-kind="picker.kind"
      :title="picker.title"
      @select="onPicked"
    />
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { createTask, runPreflight } from "@/api/client";
import type { PreflightResponse, ProfileKey, SensitivityKey, TaskOperation } from "@/api/types";
import FileSelectorModal from "@/components/FileSelectorModal.vue";
import { useConnectionStore } from "@/stores/connection";

const router = useRouter();
const conn = useConnectionStore();

const step = ref(0);
const elevMode = ref<"none" | "dsm_only" | "dsm_dem" | "chm" | "las">("dsm_only");
const preflighting = ref(false);
const submitting = ref(false);
const preflightResult = ref<PreflightResponse | null>(null);

const operations: { key: TaskOperation; tag: string; title: string; desc: string }[] = [
  {
    key: "assess",
    tag: "综合生态评估",
    title: "单木 + 株高 + 互花米草",
    desc: "一站式识别红树林单木、提取株高冠幅、分割互花米草斑块，并自动生成图文评估报告。",
  },
  {
    key: "infer",
    tag: "红树林专项",
    title: "红树林单木与株高识别",
    desc: "精准识别红树营造林单木数量与冠幅分布，接入 DSM/DEM/CHM/点云即可测算单木株高。",
  },
  {
    key: "invasion",
    tag: "入侵物种专项",
    title: "互花米草多尺度识别",
    desc: "支持 1~4 级上下文尺度自动扫描潮滩互花米草连片斑块，量化入侵面积与占比。",
  },
  {
    key: "batch",
    tag: "多景批量",
    title: "批量影像自动解译",
    desc: "对整个文件夹中的多景影像顺序处理并自动匹配高程文件，支持断点续跑与汇总报告。",
  },
];

const form = reactive({
  operation: "assess" as TaskOperation,
  title: "",
  image: "",
  input_dir: "",
  file_glob: "*.tif",
  check_invasion: true,
  dsm_path: "",
  dem_path: "",
  chm_path: "",
  las_path: "",
  dsm_dir: "",
  dem_dir: "",
  chm_dir: "",
  las_dir: "",
  profile: "standard" as ProfileKey,
  sensitivity: "standard" as SensitivityKey,
  invasion_tile_levels: 2,
});

const picker = reactive<{
  open: boolean;
  targetField: keyof typeof form;
  mode: "file" | "dir";
  kind: "raster" | "las" | "vector" | "all";
  title: string;
}>({
  open: false,
  targetField: "image",
  mode: "file",
  kind: "raster",
  title: "选择数据",
});

function openPicker(
  field: keyof typeof form,
  mode: "file" | "dir",
  kind: "raster" | "las" | "vector" | "all",
  title: string,
) {
  picker.targetField = field;
  picker.mode = mode;
  picker.kind = kind;
  picker.title = title;
  picker.open = true;
}

function onPicked(path: string) {
  (form as any)[picker.targetField] = path;
}

function elevationPayload() {
  if (form.operation === "batch") {
    return {
      dsm_dir: form.dsm_dir || null,
      dem_dir: form.dem_dir || null,
      chm_dir: form.chm_dir || null,
      las_dir: form.las_dir || null,
    };
  }
  if (form.operation === "invasion" || elevMode.value === "none") {
    return {};
  }
  if (elevMode.value === "dsm_only") return { dsm_path: form.dsm_path || null };
  if (elevMode.value === "dsm_dem") return { dsm_path: form.dsm_path || null, dem_path: form.dem_path || null };
  if (elevMode.value === "chm") return { chm_path: form.chm_path || null };
  if (elevMode.value === "las") return { las_path: form.las_path || null };
  return {};
}

async function goPreflight() {
  if (form.operation === "batch") {
    if (!form.input_dir) {
      ElMessage.warning("请先选择影像文件夹");
      return;
    }
  } else if (!form.image) {
    ElMessage.warning("请先选择正射影像文件");
    return;
  }

  if ((form.operation === "infer" || form.operation === "assess") && elevMode.value === "dsm_dem" && (!form.dsm_path || !form.dem_path)) {
    ElMessage.warning("DSM + DEM 模式下请同时选择 DSM 和 DEM 文件");
    return;
  }
  if ((form.operation === "infer" || form.operation === "assess") && elevMode.value === "dsm_only" && !form.dsm_path) {
    ElMessage.warning("请选择 DSM 文件，或切换为“不测株高”");
    return;
  }
  if ((form.operation === "infer" || form.operation === "assess") && elevMode.value === "chm" && !form.chm_path) {
    ElMessage.warning("请选择 CHM 文件，或切换为“不测株高”");
    return;
  }
  if ((form.operation === "infer" || form.operation === "assess") && elevMode.value === "las" && !form.las_path) {
    ElMessage.warning("请选择 LAS/LAZ 点云文件，或切换为“不测株高”");
    return;
  }

  preflighting.value = true;
  try {
    const payload = {
      operation: form.operation,
      image: form.operation === "batch" ? null : form.image,
      input_dir: form.operation === "batch" ? form.input_dir : null,
      file_glob: form.file_glob,
      check_invasion: form.check_invasion,
      ...elevationPayload(),
    };
    preflightResult.value = await runPreflight(payload);
    step.value = 2;
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "预检请求失败，请检查服务器连接");
  } finally {
    preflighting.value = false;
  }
}

async function submitJob() {
  submitting.value = true;
  try {
    const payload: Record<string, any> = {
      operation: form.operation,
      operator: conn.operator || "",
      title: form.title.trim() || null,
      profile: form.profile,
      sensitivity: form.sensitivity,
      export_format: "shp",
      run_qc: true,
      ...elevationPayload(),
    };
    if (form.operation === "batch") {
      payload.input_dir = form.input_dir;
      payload.file_glob = form.file_glob || "*.tif";
      payload.check_invasion = form.check_invasion;
      if (form.check_invasion) payload.invasion_tile_levels = form.invasion_tile_levels;
    } else {
      payload.image = form.image;
      if (form.operation === "invasion" || form.operation === "assess") {
        payload.invasion_tile_levels = form.invasion_tile_levels;
      }
    }

    await createTask(payload);
    ElMessage.success("任务已提交至服务器队列");
    void conn.refreshHealth();
    void router.push("/tasks");
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "提交任务失败");
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.wizard-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 1080px;
  margin: 0 auto;
}

.wizard-steps {
  padding: 20px 24px;
}

.step-panel {
  padding: 22px 26px;
}

.op-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 8px;
}

.op-card {
  border: 2px solid var(--eco-border);
  border-radius: 12px;
  padding: 18px 20px;
  cursor: pointer;
  transition: all 0.15s ease;
  background: #fbfdfb;
}

.op-card:hover {
  border-color: #7aa090;
}

.op-card.selected {
  border-color: var(--eco-primary);
  background: var(--eco-primary-soft);
}

.op-badge {
  display: inline-block;
  font-size: 11px;
  font-weight: 600;
  color: var(--eco-primary);
  background: #ffffff;
  border: 1px solid #c6ddd1;
  padding: 2px 9px;
  border-radius: 999px;
  margin-bottom: 8px;
}

.op-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--eco-text);
  margin-bottom: 6px;
}

.op-desc {
  font-size: 13px;
  color: var(--eco-text-muted);
  line-height: 1.6;
}

.wiz-form {
  margin-top: 10px;
}

.path-picker {
  display: flex;
  gap: 8px;
  width: 100%;
  align-items: center;
}

.elev-radios {
  margin-bottom: 10px;
}

.elev-files {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
  padding: 12px;
  border-radius: 10px;
  background: var(--eco-surface-soft);
}

.two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.step-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid var(--eco-border);
}

.preflight-box {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.meta-item {
  background: var(--eco-surface-soft);
  border-radius: 9px;
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--eco-text-muted);
}

.meta-item strong {
  font-size: 14px;
  color: var(--eco-text);
}

.issues-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.issue-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: 8px;
  font-size: 13px;
  background: #fff9ef;
  border: 1px solid #f2dfb7;
}

.issue-row.error {
  background: var(--eco-accent-soft);
  border-color: #f0c2b5;
}
</style>
