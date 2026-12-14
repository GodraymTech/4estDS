<template>
  <div class="tasks-view">
    <!-- 活跃任务监控区 -->
    <section v-if="runningTask" class="eco-card active-card">
      <div class="active-head">
        <div>
          <el-tag type="warning" effect="dark" size="small">正在运行</el-tag>
          <strong class="active-title">{{ runningTask.title }}</strong>
          <span v-if="runningTask.operator" class="op-tag">提交人：{{ runningTask.operator }}</span>
        </div>
        <div class="active-btns">
          <el-button size="small" @click="showLogs = !showLogs">
            {{ showLogs ? "收起实时日志" : "展开实时日志" }}
          </el-button>
          <el-button size="small" type="danger" plain @click="handleCancel(runningTask.task_id)">
            取消任务
          </el-button>
        </div>
      </div>

      <el-progress
        :percentage="liveProgress"
        :stroke-width="12"
        color="#1e5c42"
        style="margin: 12px 0 8px"
      />
      <div class="stage-line">
        <span>当前阶段：{{ liveStage }}</span>
        <span class="tabular-nums">{{ runningTask.started_at || runningTask.created_at }}</span>
      </div>

      <pre v-if="showLogs" ref="logBoxRef" class="log-box">{{ liveLogs.join("\n") || "等待引擎输出..." }}</pre>
    </section>

    <section v-if="queuedTasks.length" class="eco-card queue-strip">
      <span class="queue-label">排队等待中 ({{ queuedTasks.length }})：</span>
      <el-tag
        v-for="(q, idx) in queuedTasks"
        :key="q.task_id"
        size="small"
        closable
        @close="handleCancel(q.task_id)"
      >
        #{{ idx + 1 }} {{ q.title }}
      </el-tag>
    </section>

    <!-- 历史任务表 -->
    <section class="eco-card table-card">
      <div class="filter-bar">
        <div class="filter-left">
          <el-input
            v-model="keyword"
            placeholder="搜索任务名称或操作员"
            clearable
            style="width: 230px"
          />
          <el-select v-model="filterOp" placeholder="全部类型" clearable style="width: 140px">
            <el-option label="综合评估" value="assess" />
            <el-option label="单木识别" value="infer" />
            <el-option label="米草识别" value="invasion" />
            <el-option label="批量处理" value="batch" />
          </el-select>
          <el-select v-model="filterState" placeholder="全部状态" clearable style="width: 130px">
            <el-option label="已完成" value="succeeded" />
            <el-option label="运行中" value="running" />
            <el-option label="排队中" value="queued" />
            <el-option label="失败" value="failed" />
            <el-option label="已取消" value="cancelled" />
            <el-option label="已中断" value="interrupted" />
          </el-select>
        </div>
        <div class="filter-right">
          <el-button :loading="loading" @click="loadTasks">刷新</el-button>
          <el-button type="primary" @click="router.push('/wizard')">新建监测</el-button>
        </div>
      </div>

      <el-table v-loading="loading" :data="filteredTasks" stripe empty-text="暂无任务记录">
        <el-table-column prop="title" label="任务名称" min-width="220" show-overflow-tooltip />
        <el-table-column prop="operation_label" label="类型" width="95">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.operation_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="operator" label="操作员" width="90">
          <template #default="{ row }">{{ row.operator || "-" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="105">
          <template #default="{ row }">
            <el-tag size="small" :type="stateTag(row.state)">{{ stateText(row.state) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="核心指标摘要" min-width="230">
          <template #default="{ row }">
            <span v-if="row.state === 'succeeded'" class="summary-text">{{ formatHighlights(row) }}</span>
            <span v-else-if="row.error" class="err-text" :title="row.error.reason">
              {{ row.error.title }}
            </span>
            <span v-else class="muted-text">{{ row.stage }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="提交时间" width="165" />
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.state === 'succeeded'"
              link
              type="primary"
              @click="router.push(`/results/${encodeURIComponent(row.task_id)}`)"
            >
              查看成果
            </el-button>
            <el-button
              v-if="row.state === 'succeeded'"
              link
              type="primary"
              @click="handleExportPackage(row)"
            >
              导出交付包
            </el-button>
            <el-button
              v-if="row.state === 'running' || row.state === 'queued'"
              link
              type="danger"
              @click="handleCancel(row.task_id)"
            >
              取消
            </el-button>
            <el-button
              v-if="canResume(row)"
              link
              type="warning"
              @click="handleResume(row.task_id, 'resume')"
            >
              断点续跑
            </el-button>
            <el-button
              v-if="row.state !== 'running' && row.state !== 'queued'"
              link
              type="danger"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  cancelTask,
  deleteTask,
  exportTaskArtifact,
  fetchTasks,
  resumeTask,
  subscribeTaskEvents,
} from "@/api/client";
import type { TaskItem } from "@/api/types";
import { useConnectionStore } from "@/stores/connection";

const router = useRouter();
const conn = useConnectionStore();

const tasks = ref<TaskItem[]>([]);
const loading = ref(false);
const keyword = ref("");
const filterOp = ref("");
const filterState = ref("");
const showLogs = ref(true);
const liveProgress = ref(0);
const liveStage = ref("");
const liveLogs = ref<string[]>([]);
const logBoxRef = ref<HTMLElement | null>(null);

let activeEs: EventSource | null = null;
let subscribedTaskId = "";
let refreshTimer: number | null = null;

const runningTask = computed(() => tasks.value.find((t) => t.state === "running") || null);
const queuedTasks = computed(() =>
  tasks.value
    .filter((t) => t.state === "queued")
    .sort((a, b) => (a.queue_position ?? 999) - (b.queue_position ?? 999)),
);

const filteredTasks = computed(() =>
  tasks.value.filter((item) => {
    if (filterOp.value && item.operation !== filterOp.value) return false;
    if (filterState.value && item.state !== filterState.value) return false;
    if (keyword.value.trim()) {
      const kw = keyword.value.trim().toLowerCase();
      const hitTitle = item.title.toLowerCase().includes(kw);
      const hitOp = (item.operator || "").toLowerCase().includes(kw);
      if (!hitTitle && !hitOp) return false;
    }
    return true;
  }),
);

async function loadTasks() {
  if (!conn.connected) return;
  loading.value = true;
  try {
    tasks.value = await fetchTasks();
  } catch {
    // ignore transient errors
  } finally {
    loading.value = false;
  }
}

function attachSse(task: TaskItem | null) {
  if (!task) {
    if (activeEs) {
      activeEs.close();
      activeEs = null;
    }
    subscribedTaskId = "";
    return;
  }
  if (subscribedTaskId === task.task_id) return;
  if (activeEs) activeEs.close();
  subscribedTaskId = task.task_id;
  liveProgress.value = task.progress || 0;
  liveStage.value = task.stage || "运行中";
  liveLogs.value = [];

  activeEs = subscribeTaskEvents(task.task_id, (ev) => {
    if (typeof ev._progress === "number") liveProgress.value = ev._progress;
    if (typeof ev._stage === "string" && ev._stage) liveStage.value = ev._stage;
    if (ev.type === "stage") {
      liveLogs.value.push(`[阶段] ${ev.label}`);
    } else if (ev.type === "overall") {
      liveLogs.value.push(`[进度] ${ev.done}/${ev.total} ${ev.label || ""}`);
    } else if (ev.type === "message" || ev.type === "log") {
      liveLogs.value.push(`[${ev.level || "INFO"}] ${ev.text}`);
    } else if (ev.type === "final") {
      liveLogs.value.push(`[结束] 状态: ${ev.state}`);
      void loadTasks();
      void conn.refreshHealth();
    }
    if (liveLogs.value.length > 200) {
      liveLogs.value = liveLogs.value.slice(-200);
    }
    void nextTick(() => {
      if (logBoxRef.value) {
        logBoxRef.value.scrollTop = logBoxRef.value.scrollHeight;
      }
    });
  });
}

watch(runningTask, (val) => {
  attachSse(val);
});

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

function formatHighlights(row: TaskItem): string {
  const hs = row.result?.highlights;
  if (hs && hs.length > 0) {
    return hs
      .slice(0, 3)
      .map((item) => `${item.label}: ${item.value}`)
      .join(" · ");
  }
  return "已完成";
}

function canResume(row: TaskItem): boolean {
  return (
    row.operation === "batch" &&
    (row.state === "interrupted" || row.state === "failed" || row.state === "cancelled")
  );
}

async function handleCancel(taskId: string) {
  try {
    await cancelTask(taskId);
    ElMessage.info("已发送取消指令");
    await loadTasks();
    void conn.refreshHealth();
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "取消失败");
  }
}

async function handleResume(taskId: string, mode: "resume" | "retry_failed") {
  try {
    await resumeTask(taskId, mode);
    ElMessage.success("已重新加入执行队列");
    await loadTasks();
    void conn.refreshHealth();
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "恢复任务失败");
  }
}

async function handleDelete(row: TaskItem) {
  try {
    await ElMessageBox.confirm(`确定删除任务“${row.title}”及其成果文件吗？该操作不可恢复。`, "删除任务", {
      type: "warning",
      confirmButtonText: "确定删除",
      cancelButtonText: "取消",
    });
    await deleteTask(row.task_id);
    ElMessage.success("任务已删除");
    await loadTasks();
  } catch {
    // cancelled
  }
}

async function handleExportPackage(row: TaskItem) {
  try {
    const res = await exportTaskArtifact(row.task_id, "package", `${row.title}_完整交付包.zip`);
    if (res.saved) {
      ElMessage.success(`已导出交付包：${res.fileName}`);
    }
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "导出交付包失败");
  }
}

onMounted(() => {
  void loadTasks();
  refreshTimer = window.setInterval(() => {
    if (runningTask.value || queuedTasks.value.length > 0) {
      void loadTasks();
    }
  }, 4000);
});

onBeforeUnmount(() => {
  if (activeEs) activeEs.close();
  if (refreshTimer !== null) window.clearInterval(refreshTimer);
});
</script>

<style scoped>
.tasks-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.active-card {
  padding: 18px 22px;
  border-left: 4px solid var(--eco-primary);
}

.active-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.active-title {
  margin-left: 10px;
  font-size: 16px;
}

.op-tag {
  margin-left: 10px;
  font-size: 12px;
  color: var(--eco-text-muted);
}

.active-btns {
  display: flex;
  gap: 8px;
}

.stage-line {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  color: var(--eco-text-muted);
}

.log-box {
  margin: 12px 0 0;
  padding: 12px 14px;
  background: #17241d;
  color: #d7ebe0;
  border-radius: 10px;
  font-size: 12px;
  line-height: 1.55;
  max-height: 180px;
  overflow: auto;
}

.queue-strip {
  padding: 12px 16px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.queue-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--eco-text);
}

.table-card {
  padding: 18px 20px;
}

.filter-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.filter-left,
.filter-right {
  display: flex;
  gap: 10px;
  align-items: center;
}

.summary-text {
  font-size: 12px;
  color: var(--eco-text);
}

.err-text {
  font-size: 12px;
  color: var(--eco-accent);
}

.muted-text {
  font-size: 12px;
  color: var(--eco-text-muted);
}
</style>
