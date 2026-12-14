<template>
  <div class="home-view">
    <section class="hero eco-card">
      <div class="hero-left">
        <div class="hero-tag">mds-HI · 生态业务桌面工作台</div>
        <h2>红树林监测与互花米草识别系统</h2>
        <p>
          支持无人机正射影像红树林单木识别、多源高程株高提取（DSM / DEM / CHM / 点云）与互花米草连片斑块多尺度分割，成果一键导出标准 GIS 矢量与可视化报告。
        </p>
        <div class="hero-actions">
          <el-button type="primary" size="large" @click="router.push('/wizard')">
            <el-icon><Plus /></el-icon>
            <span>新建监测任务</span>
          </el-button>
          <el-button size="large" @click="router.push('/tasks')">查看任务队列</el-button>
        </div>
      </div>

      <div class="hero-status">
        <div class="status-item">
          <span class="s-label">计算服务器</span>
          <span class="s-val">{{ conn.connected ? (conn.health?.gpu_name || "已连接") : "未连接" }}</span>
        </div>
        <div class="status-item">
          <span class="s-label">模型准备度</span>
          <span class="s-val">
            单木 {{ conn.health?.models.detection_ready ? "已就绪" : "未检查" }} · 米草
            {{ conn.health?.models.invasion_ready ? "已就绪" : "未检查" }}
          </span>
        </div>
        <div class="status-item">
          <span class="s-label">队列状态</span>
          <span class="s-val tabular-nums">
            运行中 {{ conn.health?.queue.running ?? 0 }} · 排队中 {{ conn.health?.queue.queued ?? 0 }}
          </span>
        </div>
        <div class="status-item">
          <span class="s-label">磁盘剩余</span>
          <span class="s-val tabular-nums">{{ conn.health?.disk_free_gb ?? "-" }} GB</span>
        </div>
      </div>
    </section>

    <section class="kpi-grid">
      <div class="kpi-card eco-card">
        <div class="kpi-label">累计有效监测面积</div>
        <div class="kpi-val tabular-nums">{{ overview.total_area_hm2.toFixed(3) }} <small>hm²</small></div>
        <div class="kpi-sub">已完成 {{ overview.succeeded_tasks }} 项监测任务</div>
      </div>
      <div class="kpi-card eco-card">
        <div class="kpi-label">累计识别红树单木</div>
        <div class="kpi-val tabular-nums">{{ overview.total_trees.toLocaleString() }} <small>株</small></div>
        <div class="kpi-sub">含单木位置、冠幅面积与密度</div>
      </div>
      <div class="kpi-card eco-card">
        <div class="kpi-label">红树林加权平均株高</div>
        <div class="kpi-val tabular-nums">
          {{ overview.mean_height_m !== null ? overview.mean_height_m.toFixed(2) : "-" }}
          <small v-if="overview.mean_height_m !== null">m</small>
        </div>
        <div class="kpi-sub">{{ overview.mean_height_m !== null ? "基于接入高程数据估算" : "提交高程数据即可测高" }}</div>
      </div>
      <div class="kpi-card eco-card warn">
        <div class="kpi-label">累计互花米草面积</div>
        <div class="kpi-val tabular-nums">{{ overview.total_invasion_area_hm2.toFixed(3) }} <small>hm²</small></div>
        <div class="kpi-sub">共检出 {{ overview.total_invasion_patches }} 个入侵斑块</div>
      </div>
    </section>

    <div class="bottom-grid">
      <section class="eco-card panel">
        <div class="panel-head">
          <h3 class="eco-section-title" style="margin:0">最近监测任务</h3>
          <el-button link type="primary" @click="router.push('/tasks')">全部任务</el-button>
        </div>

        <el-table :data="overview.recent_tasks" size="small" empty-text="暂无任务记录，点击上方“新建监测任务”开始">
          <el-table-column prop="title" label="任务名称" min-width="200" show-overflow-tooltip />
          <el-table-column prop="operator" label="操作员" width="90">
            <template #default="{ row }">{{ row.operator || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag size="small" :type="stateTag(row.state)">{{ stateText(row.state) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" label="提交时间" width="160" />
          <el-table-column label="操作" width="90" align="center">
            <template #default="{ row }">
              <el-button
                v-if="row.state === 'succeeded'"
                link
                type="primary"
                @click="router.push(`/results/${encodeURIComponent(row.task_id)}`)"
              >
                看成果
              </el-button>
              <el-button v-else link @click="router.push('/tasks')">跟踪</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>

      <section class="eco-card panel">
        <h3 class="eco-section-title">业务操作贴士</h3>
        <ol class="tips-list">
          <li>
            <strong>大影像推荐直接放入服务器目录：</strong>
            整幅无人机 DOM / DSM / LAS 文件较大时，建议直接用 U 盘拷贝进服务器共享目录，再在向导中直接勾选，零等待即可开跑。
          </li>
          <li>
            <strong>株高识别按数据自动适配：</strong>
            支持「单独 DSM」、「DSM+DEM」、「现成 CHM」与「LAS/LAZ 点云」；未传高程时自动输出单木位置与冠幅指标。
          </li>
          <li>
            <strong>排队防卡死：</strong>
            内网多人同时提交任务时，服务端会自动依次排队使用 GPU 显卡，无需担心显存冲突。
          </li>
        </ol>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { Plus } from "@element-plus/icons-vue";
import { fetchOverview } from "@/api/client";
import type { OverviewInfo } from "@/api/types";
import { useConnectionStore } from "@/stores/connection";

const router = useRouter();
const conn = useConnectionStore();

const overview = ref<OverviewInfo>({
  total_tasks: 0,
  succeeded_tasks: 0,
  running_tasks: 0,
  queued_tasks: 0,
  total_area_hm2: 0,
  total_trees: 0,
  mean_height_m: null,
  total_invasion_patches: 0,
  total_invasion_area_hm2: 0,
  recent_tasks: [],
});

async function loadOverview() {
  if (!conn.connected) return;
  try {
    overview.value = await fetchOverview();
  } catch {
    // ignore transient offline
  }
}

function stateTag(state: string) {
  if (state === "succeeded") return "success";
  if (state === "running" || state === "queued") return "warning";
  if (state === "failed") return "danger";
  return "info";
}

function stateText(state: string) {
  const map: Record<string, string> = {
    queued: "排队中",
    running: "运行中",
    succeeded: "已完成",
    failed: "失败",
    cancelled: "已取消",
    interrupted: "已中断",
  };
  return map[state] || state;
}

watch(() => conn.connected, (val) => {
  if (val) void loadOverview();
});

onMounted(() => {
  void loadOverview();
});
</script>

<style scoped>
.home-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.hero {
  display: grid;
  grid-template-columns: 1.6fr 1fr;
  gap: 20px;
  padding: 24px 26px;
  background: linear-gradient(125deg, #ffffff 0%, #f2f8f4 100%);
}

.hero-tag {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--eco-primary-soft);
  color: var(--eco-primary);
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 8px;
}

.hero-left h2 {
  margin: 0 0 8px;
  font-size: 22px;
  color: var(--eco-text);
}

.hero-left p {
  margin: 0 0 18px;
  color: var(--eco-text-muted);
  font-size: 14px;
  line-height: 1.65;
}

.hero-actions {
  display: flex;
  gap: 12px;
}

.hero-status {
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid var(--eco-border);
  border-radius: 10px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 9px;
}

.status-item {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}

.s-label {
  color: var(--eco-text-muted);
}

.s-val {
  font-weight: 600;
  color: var(--eco-text);
  text-align: right;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.kpi-card {
  padding: 18px 20px;
}

.kpi-label {
  font-size: 13px;
  color: var(--eco-text-muted);
}

.kpi-val {
  font-size: 28px;
  font-weight: 700;
  color: var(--eco-primary);
  margin: 6px 0 4px;
}

.kpi-card.warn .kpi-val {
  color: var(--eco-accent);
}

.kpi-val small {
  font-size: 14px;
  font-weight: 500;
}

.kpi-sub {
  font-size: 12px;
  color: var(--eco-text-muted);
}

.bottom-grid {
  display: grid;
  grid-template-columns: 1.5fr 1fr;
  gap: 16px;
}

.panel {
  padding: 18px 20px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.tips-list {
  margin: 0;
  padding-left: 18px;
  color: var(--eco-text-muted);
  font-size: 13px;
  line-height: 1.75;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tips-list strong {
  color: var(--eco-text);
}
</style>
