<template>
  <div class="result-view">
    <div v-if="!activeTaskId && !loading" class="empty-box eco-card">
      <el-empty description="当前还没有已完成的监测成果">
        <el-button type="primary" @click="router.push('/wizard')">新建监测任务</el-button>
        <el-button @click="router.push('/tasks')">查看任务队列</el-button>
      </el-empty>
    </div>

    <template v-else-if="preview">
      <header class="result-header eco-card">
        <div class="header-left">
          <el-button size="small" @click="router.push('/tasks')">返回任务列表</el-button>
          <div class="title-block">
            <h2>{{ preview.task.title }}</h2>
            <span class="sub">
              {{ preview.summary.image_name || "-" }} · 生成于 {{ preview.summary.timestamp || preview.task.finished_at || "-" }}
            </span>
          </div>
        </div>

        <div class="header-right">
          <el-select
            v-if="preview.scenes.length > 1"
            v-model="selectedScene"
            style="width: 220px"
            placeholder="切换批处理子景"
            @change="loadAll(activeTaskId, selectedScene)"
          >
            <el-option
              v-for="sc in preview.scenes"
              :key="sc.stem"
              :label="`${sc.name} (${sc.status === 'succeeded' ? '成功' : sc.status})`"
              :value="sc.stem"
              :disabled="sc.status !== 'succeeded'"
            />
          </el-select>

          <el-button v-if="preview.has_html_report" @click="openReportPreview">
            预览评估报告
          </el-button>
          <el-button type="primary" :loading="exporting === 'package'" @click="doExport('package')">
            一键导出交付包
          </el-button>
        </div>
      </header>

      <div class="split-layout">
        <!-- 左栏：轻量交互地图 -->
        <div class="left-pane">
          <ResultMapPanel
            ref="mapRef"
            :bounds="preview.bounds"
            :overlay-url="overlayUrl"
            :trees-geo-json="treesGeoJson"
            :invasion-geo-json="invasionGeoJson"
            :extent-geo-json="extentGeoJson"
          />
        </div>

        <!-- 右栏：指标、图表、表格与导出 -->
        <div class="right-pane">
          <div v-if="qcAlert" class="qc-banner eco-card" :class="qcAlert.cls">
            <strong>质检状态：{{ qcAlert.title }}</strong>
            <span>{{ qcAlert.desc }}</span>
          </div>

          <div class="kpi-mini-grid">
            <div class="mini-kpi eco-card">
              <span>有效监测面积</span>
              <strong class="tabular-nums">{{ fmtNum(summary.valid_area_hm2, 3) }} hm²</strong>
            </div>
            <div class="mini-kpi eco-card">
              <span>红树林单木</span>
              <strong class="tabular-nums">{{ (summary.tree_count ?? 0).toLocaleString() }} 株</strong>
            </div>
            <div class="mini-kpi eco-card">
              <span>平均 / 最大株高</span>
              <strong class="tabular-nums">
                {{ heightSummary.mean_height_m !== undefined ? `${heightSummary.mean_height_m} / ${heightSummary.max_height_m} m` : "未测高" }}
              </strong>
            </div>
            <div class="mini-kpi eco-card warn">
              <span>互花米草面积</span>
              <strong class="tabular-nums">
                {{ fmtNum(summary.invasion_total_area_hm2, 3) }} hm² ({{ fmtNum(summary.invasion_ratio_percent, 2) }}%)
              </strong>
            </div>
          </div>

          <div class="tabs-card eco-card">
            <el-tabs v-model="activeTab">
              <el-tab-pane label="统计图表" name="charts">
                <div class="charts-wrap">
                  <div v-if="hasHeightHist" class="chart-box">
                    <div class="chart-title">红树林单木株高分布 ({{ heightSummary.source_label }})</div>
                    <div ref="heightChartRef" class="echarts-el" />
                  </div>
                  <div v-if="treesRows.length > 0" class="chart-box">
                    <div class="chart-title">单木冠幅面积分布 (m²)</div>
                    <div ref="crownChartRef" class="echarts-el" />
                  </div>
                  <div v-if="invasionRows.length > 0" class="chart-box">
                    <div class="chart-title">互花米草斑块面积 Top 10 (m²)</div>
                    <div ref="invasionChartRef" class="echarts-el" />
                  </div>
                  <el-empty
                    v-if="!hasHeightHist && treesRows.length === 0 && invasionRows.length === 0"
                    description="当前视图暂无可绘制的统计图表"
                  />
                </div>
              </el-tab-pane>

              <el-tab-pane label="明细数据表" name="tables">
                <div class="table-controls">
                  <el-radio-group v-model="tableKind" size="small">
                    <el-radio-button value="trees">单木明细 ({{ treesRows.length }})</el-radio-button>
                    <el-radio-button value="invasion">互花米草 ({{ invasionRows.length }})</el-radio-button>
                  </el-radio-group>
                  <el-input v-model="tableKeyword" placeholder="筛选编号或类别" size="small" style="width: 170px" clearable />
                </div>
                <div class="table-tip">提示：点击任意行可在左侧地图自动居中高亮定位</div>

                <el-table
                  v-if="tableKind === 'trees'"
                  :data="filteredTreesRows"
                  height="330"
                  size="small"
                  highlight-current-row
                  @row-click="onRowLocate"
                >
                  <el-table-column prop="tree_id" label="单木编号" width="100" />
                  <el-table-column prop="species" label="类别" width="90" />
                  <el-table-column prop="height_m" label="株高(m)" width="85" sortable>
                    <template #default="{ row }">{{ row.height_m ?? "-" }}</template>
                  </el-table-column>
                  <el-table-column prop="crown_area" label="冠幅(m²)" width="90" sortable />
                  <el-table-column prop="volume_m3" label="体积(m³)" width="90" sortable>
                    <template #default="{ row }">{{ row.volume_m3 ?? "-" }}</template>
                  </el-table-column>
                  <el-table-column prop="confidence" label="置信度" width="75" sortable />
                </el-table>

                <el-table
                  v-else
                  :data="filteredInvasionRows"
                  height="330"
                  size="small"
                  highlight-current-row
                  @row-click="onRowLocate"
                >
                  <el-table-column prop="patch_id" label="斑块编号" width="105" />
                  <el-table-column prop="area_m2" label="面积(m²)" width="95" sortable />
                  <el-table-column prop="area_hm2" label="公顷(hm²)" width="95" sortable />
                  <el-table-column prop="perim_m" label="周长(m)" width="85" sortable />
                  <el-table-column prop="confidence" label="置信度" width="80" sortable />
                </el-table>
              </el-tab-pane>

              <el-tab-pane label="导出与报告" name="export">
                <div class="export-grid">
                  <div class="export-item" @click="doExport('shp')">
                    <strong>ESRI Shapefile (.zip)</strong>
                    <span>含 .shp / .dbf / .prj 完整空间参考，可直接拖入 ArcGIS / QGIS</span>
                    <el-button size="small" :loading="exporting === 'shp'">下载 SHP</el-button>
                  </div>
                  <div class="export-item" @click="doExport('gpkg')">
                    <strong>GeoPackage (.gpkg)</strong>
                    <span>单文件多图层标准地理数据库（推荐跨平台交付）</span>
                    <el-button size="small" :loading="exporting === 'gpkg'">下载 GPKG</el-button>
                  </div>
                  <div class="export-item" @click="doExport('geojson')">
                    <strong>WGS84 GeoJSON</strong>
                    <span>通用轻量化地理矢量格式，方便网页或脚本读取</span>
                    <el-button size="small" :loading="exporting === 'geojson'">下载 GeoJSON</el-button>
                  </div>
                  <div class="export-item" @click="doExport('csv')">
                    <strong>属性统计表 (.csv)</strong>
                    <span>UTF-8 带 BOM 编码，可直接用 Excel 打开核对指标</span>
                    <el-button size="small" :loading="exporting === 'csv'">下载 CSV</el-button>
                  </div>
                  <div class="export-item" @click="doExport('html')">
                    <strong>可视化评估报告 (.html)</strong>
                    <span>自包含精美生态报告，浏览器打开即可打印或存为 PDF</span>
                    <el-button size="small" :loading="exporting === 'html'">下载 HTML</el-button>
                  </div>
                  <div class="export-item primary" @click="doExport('package')">
                    <strong>完整标准交付包 (.zip)</strong>
                    <span>打包 GPKG 矢量、CSV 表格、评估报告与数据字典</span>
                    <el-button type="primary" size="small" :loading="exporting === 'package'">下载交付包</el-button>
                  </div>
                </div>
              </el-tab-pane>
            </el-tabs>
          </div>
        </div>
      </div>
    </template>

    <el-dialog v-model="reportDialogOpen" title="生态监测评估报告预览" width="82%" top="4vh">
      <iframe
        v-if="reportHtml"
        :srcdoc="reportHtml"
        sandbox=""
        class="report-frame"
      />
      <template #footer>
        <el-button @click="reportDialogOpen = false">关闭</el-button>
        <el-button type="primary" @click="doExport('html')">下载 HTML 报告</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import * as echarts from "echarts";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import {
  exportTaskArtifact,
  fetchLayerGeoJson,
  fetchReportHtml,
  fetchTaskPreview,
  fetchTasks,
  getOverlayUrl,
} from "@/api/client";
import type { PreviewResponse } from "@/api/types";
import ResultMapPanel from "@/components/ResultMapPanel.vue";

const route = useRoute();
const router = useRouter();

const loading = ref(false);
const activeTaskId = ref("");
const selectedScene = ref<string | null>(null);
const preview = ref<PreviewResponse | null>(null);
const treesGeoJson = ref<Record<string, any> | null>(null);
const invasionGeoJson = ref<Record<string, any> | null>(null);
const extentGeoJson = ref<Record<string, any> | null>(null);

const activeTab = ref("charts");
const tableKind = ref<"trees" | "invasion">("trees");
const tableKeyword = ref("");
const exporting = ref("");
const reportDialogOpen = ref(false);
const reportHtml = ref("");

const mapRef = ref<InstanceType<typeof ResultMapPanel> | null>(null);
const heightChartRef = ref<HTMLElement | null>(null);
const crownChartRef = ref<HTMLElement | null>(null);
const invasionChartRef = ref<HTMLElement | null>(null);

let charts: echarts.ECharts[] = [];

const summary = computed(() => preview.value?.summary || {});
const heightSummary = computed(() => summary.value.tree_height_summary || {});
const hasHeightHist = computed(() => {
  const hist = heightSummary.value.histogram;
  return Array.isArray(hist) && hist.some((x: any) => x.count > 0);
});
const treesRows = computed(() => preview.value?.tables.trees || []);
const invasionRows = computed(() => preview.value?.tables.invasion || []);

const overlayUrl = computed(() => {
  if (!preview.value?.overlay_available || !activeTaskId.value) return null;
  return getOverlayUrl(activeTaskId.value, selectedScene.value);
});

const qcAlert = computed(() => {
  const status = preview.value?.qc?.status || summary.value.qc_status;
  if (!status) return null;
  if (status === "passed") {
    return { cls: "ok", title: "质检通过", desc: "几何拓扑、坐标参考与统计数量均校验一致" };
  }
  if (status === "warnings") {
    const cnt = (preview.value?.qc?.issues || []).length;
    return { cls: "warn", title: "通过（含提示项）", desc: `存在 ${cnt} 条建议关注项，建议导出前抽查异常对象` };
  }
  if (status === "failed") {
    return { cls: "err", title: "质检未通过", desc: "检测到异常空几何或缺失产物，请核对原始数据" };
  }
  return { cls: "ok", title: "已跳过质检", desc: "本任务提交时未开启自动质检" };
});

const filteredTreesRows = computed(() => {
  const kw = tableKeyword.value.trim().toLowerCase();
  if (!kw) return treesRows.value;
  return treesRows.value.filter(
    (r) => String(r.tree_id || "").toLowerCase().includes(kw) || String(r.species || "").toLowerCase().includes(kw),
  );
});

const filteredInvasionRows = computed(() => {
  const kw = tableKeyword.value.trim().toLowerCase();
  if (!kw) return invasionRows.value;
  return invasionRows.value.filter(
    (r) => String(r.patch_id || "").toLowerCase().includes(kw) || String(r.species || "").toLowerCase().includes(kw),
  );
});

function fmtNum(val: any, digits = 2): string {
  const num = Number(val);
  return Number.isFinite(num) ? num.toFixed(digits) : "0.00";
}

function disposeCharts() {
  for (const ch of charts) ch.dispose();
  charts = [];
}

function renderCharts() {
  disposeCharts();
  if (activeTab.value !== "charts") return;

  if (hasHeightHist.value && heightChartRef.value) {
    const ch = echarts.init(heightChartRef.value);
    const hist = heightSummary.value.histogram as { label: string; count: number }[];
    ch.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 42, right: 16, top: 18, bottom: 28 },
      xAxis: { type: "category", data: hist.map((x) => x.label), axisLabel: { fontSize: 11 } },
      yAxis: { type: "value", name: "株数", minInterval: 1 },
      series: [{ type: "bar", data: hist.map((x) => x.count), itemStyle: { color: "#1e5c42", borderRadius: [4, 4, 0, 0] } }],
    });
    charts.push(ch);
  }

  if (treesRows.value.length > 0 && crownChartRef.value) {
    const buckets = [
      { label: "<1 m²", lo: 0, hi: 1 },
      { label: "1–3 m²", lo: 1, hi: 3 },
      { label: "3–6 m²", lo: 3, hi: 6 },
      { label: "6–12 m²", lo: 6, hi: 12 },
      { label: "≥12 m²", lo: 12, hi: Infinity },
    ];
    const counts = buckets.map((b) =>
      treesRows.value.filter((r) => {
        const a = Number(r.crown_area);
        return Number.isFinite(a) && a >= b.lo && a < b.hi;
      }).length,
    );
    const ch = echarts.init(crownChartRef.value);
    ch.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 42, right: 16, top: 18, bottom: 28 },
      xAxis: { type: "category", data: buckets.map((b) => b.label), axisLabel: { fontSize: 11 } },
      yAxis: { type: "value", name: "株数", minInterval: 1 },
      series: [{ type: "bar", data: counts, itemStyle: { color: "#43936b", borderRadius: [4, 4, 0, 0] } }],
    });
    charts.push(ch);
  }

  if (invasionRows.value.length > 0 && invasionChartRef.value) {
    const top10 = [...invasionRows.value]
      .sort((a, b) => Number(b.area_m2 || 0) - Number(a.area_m2 || 0))
      .slice(0, 10);
    const ch = echarts.init(invasionChartRef.value);
    ch.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 64, right: 20, top: 14, bottom: 26 },
      xAxis: { type: "value", name: "m²" },
      yAxis: { type: "category", data: top10.map((r) => r.patch_id).reverse(), axisLabel: { fontSize: 11 } },
      series: [{ type: "bar", data: top10.map((r) => r.area_m2).reverse(), itemStyle: { color: "#d95836", borderRadius: [0, 4, 4, 0] } }],
    });
    charts.push(ch);
  }
}

async function loadAll(taskId: string, scene: string | null = null) {
  if (!taskId) return;
  loading.value = true;
  try {
    const data = await fetchTaskPreview(taskId, scene);
    preview.value = data;
    selectedScene.value = data.scene;

    treesGeoJson.value = null;
    invasionGeoJson.value = null;
    extentGeoJson.value = null;

    await Promise.all(
      data.available_layers.map(async (layer) => {
        try {
          const gj = await fetchLayerGeoJson(taskId, layer, data.scene);
          if (layer === "trees") treesGeoJson.value = gj;
          if (layer === "invasion") invasionGeoJson.value = gj;
          if (layer === "extent") extentGeoJson.value = gj;
        } catch {
          // ignore individual layer load error
        }
      }),
    );

    if (data.tables.trees.length === 0 && data.tables.invasion.length > 0) {
      tableKind.value = "invasion";
    } else {
      tableKind.value = "trees";
    }

    await nextTick();
    renderCharts();
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "加载成果数据失败");
  } finally {
    loading.value = false;
  }
}

async function resolveInitialTask() {
  const paramId = route.params.taskId as string | undefined;
  if (paramId) {
    activeTaskId.value = paramId;
    await loadAll(paramId, null);
    return;
  }
  try {
    const list = await fetchTasks();
    const latest = list.find((t) => t.state === "succeeded");
    if (latest) {
      activeTaskId.value = latest.task_id;
      await loadAll(latest.task_id, null);
    }
  } catch {
    // ignore
  }
}

function onRowLocate(row: Record<string, any>) {
  const lng = Number(row._lng);
  const lat = Number(row._lat);
  if (Number.isFinite(lng) && Number.isFinite(lat)) {
    mapRef.value?.focusFeature(lng, lat);
  }
}

async function openReportPreview() {
  if (!activeTaskId.value) return;
  try {
    reportHtml.value = await fetchReportHtml(activeTaskId.value, selectedScene.value);
    reportDialogOpen.value = true;
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "加载报告预览失败");
  }
}

async function doExport(fmt: "shp" | "geojson" | "csv" | "html" | "markdown" | "gpkg" | "package") {
  if (!activeTaskId.value) return;
  exporting.value = fmt;
  try {
    const title = preview.value?.task.title || "成果";
    const res = await exportTaskArtifact(activeTaskId.value, fmt, `${title}_${fmt}`, selectedScene.value);
    if (res.saved) {
      ElMessage.success(`导出成功：${res.fileName}`);
    }
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || `导出 ${fmt} 失败`);
  } finally {
    exporting.value = "";
  }
}

function onWindowResize() {
  for (const ch of charts) ch.resize();
}

watch(activeTab, async (tab) => {
  if (tab === "charts") {
    await nextTick();
    renderCharts();
  }
});

watch(
  () => route.params.taskId,
  (val) => {
    if (typeof val === "string" && val) {
      activeTaskId.value = val;
      void loadAll(val, null);
    }
  },
);

onMounted(() => {
  window.addEventListener("resize", onWindowResize);
  void resolveInitialTask();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", onWindowResize);
  disposeCharts();
});
</script>

<style scoped>
.result-view {
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
}

.empty-box {
  padding: 50px 20px;
}

.result-header {
  padding: 12px 18px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
}

.header-left,
.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.title-block h2 {
  margin: 0;
  font-size: 16px;
}

.title-block .sub {
  font-size: 12px;
  color: var(--eco-text-muted);
}

.split-layout {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 14px;
  flex: 1;
  min-height: 560px;
}

.left-pane,
.right-pane {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.qc-banner {
  padding: 10px 14px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}

.qc-banner.ok {
  background: var(--eco-primary-soft);
  color: var(--eco-primary);
}

.qc-banner.warn {
  background: #fff9eb;
  color: #a66912;
}

.qc-banner.err {
  background: var(--eco-accent-soft);
  color: var(--eco-accent);
}

.kpi-mini-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.mini-kpi {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.mini-kpi span {
  font-size: 12px;
  color: var(--eco-text-muted);
}

.mini-kpi strong {
  font-size: 17px;
  color: var(--eco-primary);
}

.mini-kpi.warn strong {
  color: var(--eco-accent);
}

.tabs-card {
  padding: 12px 16px;
  flex: 1;
}

.charts-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.chart-box {
  background: #fafcfa;
  border: 1px solid var(--eco-border);
  border-radius: 10px;
  padding: 10px 12px;
}

.chart-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eco-text);
  margin-bottom: 4px;
}

.echarts-el {
  width: 100%;
  height: 195px;
}

.table-controls {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}

.table-tip {
  font-size: 12px;
  color: var(--eco-text-muted);
  margin-bottom: 8px;
}

.export-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.export-item {
  border: 1px solid var(--eco-border);
  border-radius: 10px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  background: #fbfdfb;
}

.export-item:hover {
  border-color: var(--eco-primary);
}

.export-item.primary {
  background: var(--eco-primary-soft);
  border-color: #b7d7c5;
}

.export-item strong {
  font-size: 13px;
  color: var(--eco-text);
}

.export-item span {
  font-size: 12px;
  color: var(--eco-text-muted);
  flex: 1;
}

.report-frame {
  width: 100%;
  height: 70vh;
  border: 1px solid var(--eco-border);
  border-radius: 8px;
  background: #fff;
}
</style>
