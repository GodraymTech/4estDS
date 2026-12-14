import axios from "axios";
import type {
  BrowseResponse,
  HealthInfo,
  OverviewInfo,
  PreflightResponse,
  PreviewResponse,
  TaskItem,
} from "./types";

let activeBaseUrl = "http://127.0.0.1:8765";

export function setApiBaseUrl(url: string): void {
  activeBaseUrl = url.trim().replace(/\/+$/, "");
}

export function getApiBaseUrl(): string {
  return activeBaseUrl;
}

const http = axios.create({
  timeout: 60000,
});

http.interceptors.request.use((config) => {
  config.baseURL = activeBaseUrl;
  return config;
});

export async function fetchHealth(overrideUrl?: string): Promise<HealthInfo> {
  const url = overrideUrl ? `${overrideUrl.trim().replace(/\/+$/, "")}/api/health` : "/api/health";
  const { data } = await http.get<HealthInfo>(url, { timeout: 6000 });
  return data;
}

export async function fetchOverview(): Promise<OverviewInfo> {
  const { data } = await http.get<OverviewInfo>("/api/overview");
  return data;
}

export async function browseServerFiles(params: {
  root_id?: string;
  rel_path?: string;
  kind?: string;
}): Promise<BrowseResponse> {
  const { data } = await http.get<BrowseResponse>("/api/files/browse", { params });
  return data;
}

export async function uploadLocalFile(
  file: File,
  folder = "",
  onProgress?: (percent: number) => void,
): Promise<{ filename: string; path: string; size_mb: number; kind: string }> {
  const form = new FormData();
  form.append("file", file);
  form.append("folder", folder);
  const { data } = await http.post("/api/files/upload", form, {
    timeout: 0,
    headers: { "Content-Type": "multipart/form-data" },
    onUploadProgress: (evt) => {
      if (evt.total && onProgress) {
        onProgress(Math.round((evt.loaded / evt.total) * 100));
      }
    },
  });
  return data;
}

export async function runPreflight(payload: Record<string, any>): Promise<PreflightResponse> {
  const { data } = await http.post<PreflightResponse>("/api/preflight", payload, { timeout: 90000 });
  return data;
}

export async function fetchTasks(): Promise<TaskItem[]> {
  const { data } = await http.get<{ tasks: TaskItem[] }>("/api/tasks");
  return data.tasks;
}

export async function createTask(payload: Record<string, any>): Promise<TaskItem> {
  const { data } = await http.post<TaskItem>("/api/tasks", payload);
  return data;
}

export async function cancelTask(taskId: string): Promise<TaskItem> {
  const { data } = await http.post<TaskItem>(`/api/tasks/${encodeURIComponent(taskId)}/cancel`);
  return data;
}

export async function resumeTask(taskId: string, mode: "resume" | "retry_failed"): Promise<TaskItem> {
  const { data } = await http.post<TaskItem>(`/api/tasks/${encodeURIComponent(taskId)}/resume`, { mode });
  return data;
}

export async function deleteTask(taskId: string): Promise<void> {
  await http.delete(`/api/tasks/${encodeURIComponent(taskId)}`);
}

export async function fetchTaskPreview(taskId: string, scene?: string | null): Promise<PreviewResponse> {
  const { data } = await http.get<PreviewResponse>(`/api/tasks/${encodeURIComponent(taskId)}/preview`, {
    params: scene ? { scene } : undefined,
  });
  return data;
}

export async function fetchLayerGeoJson(
  taskId: string,
  layer: "trees" | "invasion" | "extent",
  scene?: string | null,
): Promise<Record<string, any>> {
  const { data } = await http.get(`/api/tasks/${encodeURIComponent(taskId)}/geojson/${layer}`, {
    params: scene ? { scene } : undefined,
    timeout: 90000,
  });
  return data;
}

export async function fetchReportHtml(taskId: string, scene?: string | null): Promise<string> {
  const { data } = await http.get<string>(`/api/tasks/${encodeURIComponent(taskId)}/report-html`, {
    params: scene ? { scene } : undefined,
    responseType: "text",
  });
  return data;
}

export function getOverlayUrl(taskId: string, scene?: string | null): string {
  const base = `${activeBaseUrl}/api/tasks/${encodeURIComponent(taskId)}/overlay.png`;
  return scene ? `${base}?scene=${encodeURIComponent(scene)}` : base;
}

export function subscribeTaskEvents(
  taskId: string,
  onEvent: (ev: Record<string, any>) => void,
  onError?: () => void,
): EventSource {
  const source = new EventSource(`${activeBaseUrl}/api/tasks/${encodeURIComponent(taskId)}/events`);
  source.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data);
      onEvent(parsed);
    } catch {
      // ignore malformed frames
    }
  };
  source.onerror = () => {
    if (onError) onError();
  };
  return source;
}

function parseFilenameFromHeader(disposition?: string): string | null {
  if (!disposition) return null;
  const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (utf8Match && utf8Match[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return utf8Match[1];
    }
  }
  const plainMatch = /filename="?([^";]+)"?/i.exec(disposition);
  return plainMatch?.[1] || null;
}

export async function exportTaskArtifact(
  taskId: string,
  fmt: "shp" | "geojson" | "csv" | "html" | "markdown" | "gpkg" | "package",
  fallbackName: string,
  scene?: string | null,
): Promise<{ saved: boolean; filePath?: string; fileName: string }> {
  const resp = await http.get<ArrayBuffer>(`/api/tasks/${encodeURIComponent(taskId)}/export/${fmt}`, {
    params: scene ? { scene } : undefined,
    responseType: "arraybuffer",
    timeout: 0,
  });
  const headerName = parseFilenameFromHeader(resp.headers["content-disposition"]);
  const fileName = headerName || fallbackName;
  const bytes = new Uint8Array(resp.data);

  if (window.mhiDesktop?.saveFile) {
    const res = await window.mhiDesktop.saveFile(fileName, bytes);
    return { ...res, fileName };
  }

  const blob = new Blob([bytes]);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
  return { saved: true, fileName };
}
