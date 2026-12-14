<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 36 36" width="32" height="32">
            <rect x="2" y="2" width="32" height="32" rx="9" fill="#eaf3ee" fill-opacity="0.16" />
            <circle cx="18" cy="13" r="6" fill="#eaf3ee" />
            <circle cx="13" cy="16" r="4.5" fill="#cbe5d6" />
            <circle cx="23" cy="16" r="4.5" fill="#cbe5d6" />
            <path d="M18 16v10M18 21l-4 5M18 21l4 5" stroke="#1e5c42" stroke-width="2.2" stroke-linecap="round" />
            <path d="M8 29c5-2.2 15-2.2 20 0" stroke="#f09a7e" stroke-width="2" stroke-linecap="round" />
          </svg>
        </div>
        <div class="brand-text">
          <div class="brand-title">红树林监测与互花米草识别系统</div>
          <div class="brand-sub">mds-HI 业务工作台</div>
        </div>
      </div>

      <nav class="nav-list">
        <button
          v-for="item in navItems"
          :key="item.path"
          class="nav-item"
          :class="{ active: isActive(item.path) }"
          @click="router.push(item.path)"
        >
          <el-icon class="nav-icon"><component :is="item.icon" /></el-icon>
          <span class="nav-label">{{ item.label }}</span>
          <span
            v-if="item.path === '/tasks' && conn.activeQueueCount > 0"
            class="nav-badge tabular-nums"
          >
            {{ conn.activeQueueCount }}
          </span>
        </button>
      </nav>

      <div class="sidebar-footer">
        <div class="server-card" @click="showConnectDialog = true">
          <div class="server-row">
            <span class="status-dot" :class="conn.connected ? 'online' : 'offline'" />
            <span class="server-state">{{ conn.connected ? "服务器已连接" : "未连接服务器" }}</span>
          </div>
          <div class="server-url" :title="conn.serverUrl">{{ conn.serverUrl }}</div>
          <div v-if="conn.health?.cuda_available" class="gpu-tag">
            GPU: {{ conn.health.gpu_name }}
          </div>
          <div class="server-action">点击配置连接</div>
        </div>
      </div>
    </aside>

    <div class="main-area">
      <header class="topbar">
        <div class="topbar-left">
          <h1 class="page-title">{{ currentTitle }}</h1>
        </div>
        <div class="topbar-right">
          <div class="pill" v-if="conn.operator">
            <el-icon><User /></el-icon>
            <span>操作员：{{ conn.operator }}</span>
          </div>
          <div class="pill" :class="conn.connected ? 'ok' : 'err'">
            <span class="status-dot" :class="conn.connected ? 'online' : 'offline'" />
            <span>{{ conn.connected ? (conn.health?.cuda_available ? "算力就绪" : "CPU 模式") : "离线" }}</span>
          </div>
          <el-button size="small" plain @click="showConnectDialog = true">
            <el-icon><Setting /></el-icon>
            <span>服务器设置</span>
          </el-button>
        </div>
      </header>

      <main class="content-scroll">
        <router-view />
      </main>
    </div>

    <ServerConnectDialog v-model="showConnectDialog" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { DataAnalysis, Files, HomeFilled, Plus, Setting, User } from "@element-plus/icons-vue";
import ServerConnectDialog from "@/components/ServerConnectDialog.vue";
import { useConnectionStore } from "@/stores/connection";

const route = useRoute();
const router = useRouter();
const conn = useConnectionStore();
const showConnectDialog = ref(false);

watch(
  () => conn.needsSetup,
  (val) => {
    if (val) showConnectDialog.value = true;
  },
  { immediate: true },
);

const navItems = [
  { path: "/", label: "工作台首页", icon: HomeFilled },
  { path: "/wizard", label: "新建监测", icon: Plus },
  { path: "/tasks", label: "任务队列", icon: Files },
  { path: "/results", label: "成果查看", icon: DataAnalysis },
];

const currentTitle = computed(() => (route.meta.title as string) || "工作台");

function isActive(targetPath: string): boolean {
  if (targetPath === "/") return route.path === "/";
  return route.path.startsWith(targetPath);
}
</script>

<style scoped>
.app-shell {
  display: flex;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: var(--eco-bg);
}

.sidebar {
  width: 228px;
  flex-shrink: 0;
  background: linear-gradient(180deg, #1b523b 0%, #15402e 100%);
  color: #f2f7f3;
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 18px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}

.brand-mark {
  flex-shrink: 0;
}

.brand-title {
  font-size: 13px;
  font-weight: 700;
  line-height: 1.35;
  color: #ffffff;
}

.brand-sub {
  font-size: 11px;
  color: rgba(234, 243, 238, 0.72);
  margin-top: 2px;
}

.nav-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
  flex: 1;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 11px 12px;
  border: none;
  border-radius: 10px;
  background: transparent;
  color: rgba(239, 246, 241, 0.85);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
  text-align: left;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.1);
  color: #ffffff;
}

.nav-item.active {
  background: #ffffff;
  color: var(--eco-primary);
  font-weight: 600;
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.12);
}

.nav-icon {
  font-size: 17px;
}

.nav-label {
  flex: 1;
}

.nav-badge {
  background: var(--eco-accent);
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 999px;
}

.sidebar-footer {
  margin-top: auto;
  padding-top: 12px;
}

.server-card {
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  padding: 11px 12px;
  cursor: pointer;
  transition: background 0.15s ease;
}

.server-card:hover {
  background: rgba(255, 255, 255, 0.16);
}

.server-row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 600;
}

.server-url {
  margin-top: 4px;
  font-size: 11px;
  color: rgba(234, 243, 238, 0.78);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.gpu-tag {
  margin-top: 5px;
  font-size: 11px;
  color: #b8e3ca;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.server-action {
  margin-top: 6px;
  font-size: 11px;
  color: rgba(255, 255, 255, 0.65);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
  flex-shrink: 0;
}

.status-dot.online {
  background: #48d18b;
  box-shadow: 0 0 0 3px rgba(72, 209, 139, 0.25);
}

.status-dot.offline {
  background: #f06e4d;
  box-shadow: 0 0 0 3px rgba(240, 110, 77, 0.25);
}

.main-area {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  height: 56px;
  flex-shrink: 0;
  background: var(--eco-surface);
  border-bottom: 1px solid var(--eco-border);
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.page-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  color: var(--eco-text);
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: var(--eco-surface-soft);
  font-size: 12px;
  color: var(--eco-text-muted);
}

.pill.ok {
  background: var(--eco-primary-soft);
  color: var(--eco-primary);
}

.pill.err {
  background: var(--eco-accent-soft);
  color: var(--eco-accent);
}

.content-scroll {
  flex: 1;
  overflow: auto;
  padding: 20px 24px;
}
</style>
