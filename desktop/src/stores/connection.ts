import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { fetchHealth, setApiBaseUrl } from "@/api/client";
import type { HealthInfo } from "@/api/types";

const LS_KEY = "mds_hi_desktop_settings";

export const useConnectionStore = defineStore("connection", () => {
  const serverUrl = ref("http://127.0.0.1:8765");
  const operator = ref("");
  const connected = ref(false);
  const checking = ref(false);
  const lastError = ref("");
  const health = ref<HealthInfo | null>(null);
  const needsSetup = ref(false);
  const appVersion = ref("1.1.0");

  let pollTimer: number | null = null;

  const activeQueueCount = computed(() => {
    if (!health.value) return 0;
    return (health.value.queue.running || 0) + (health.value.queue.queued || 0);
  });

  async function loadSettings(): Promise<void> {
    if (window.mhiDesktop) {
      const saved = await window.mhiDesktop.getSettings();
      serverUrl.value = saved.serverUrl || "http://127.0.0.1:8765";
      operator.value = saved.operator || "";
      appVersion.value = await window.mhiDesktop.getAppVersion();
    } else {
      try {
        const raw = localStorage.getItem(LS_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed.serverUrl) serverUrl.value = parsed.serverUrl;
          if (parsed.operator) operator.value = parsed.operator;
        }
      } catch {
        // ignore
      }
    }
    setApiBaseUrl(serverUrl.value);
    const ok = await refreshHealth();
    if (!ok || !operator.value.trim()) {
      needsSetup.value = !ok;
    }
    startPolling();
  }

  async function saveConnection(nextUrl: string, nextOperator: string): Promise<boolean> {
    const cleanUrl = nextUrl.trim().replace(/\/+$/, "");
    const cleanOp = nextOperator.trim();
    if (window.mhiDesktop) {
      const saved = await window.mhiDesktop.saveSettings({ serverUrl: cleanUrl, operator: cleanOp });
      serverUrl.value = saved.serverUrl;
      operator.value = saved.operator;
    } else {
      serverUrl.value = cleanUrl;
      operator.value = cleanOp;
      localStorage.setItem(LS_KEY, JSON.stringify({ serverUrl: cleanUrl, operator: cleanOp }));
    }
    setApiBaseUrl(serverUrl.value);
    const ok = await refreshHealth();
    if (ok) needsSetup.value = false;
    return ok;
  }

  async function refreshHealth(): Promise<boolean> {
    checking.value = true;
    try {
      const info = await fetchHealth();
      health.value = info;
      connected.value = true;
      lastError.value = "";
      return true;
    } catch (err: any) {
      connected.value = false;
      lastError.value = err?.message || "无法连接到服务端";
      return false;
    } finally {
      checking.value = false;
    }
  }

  function startPolling(): void {
    if (pollTimer !== null) return;
    pollTimer = window.setInterval(() => {
      void refreshHealth();
    }, 15000);
  }

  return {
    serverUrl,
    operator,
    connected,
    checking,
    lastError,
    health,
    needsSetup,
    appVersion,
    activeQueueCount,
    loadSettings,
    saveConnection,
    refreshHealth,
  };
});
