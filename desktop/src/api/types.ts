export type TaskOperation = "infer" | "invasion" | "assess" | "batch";
export type ProfileKey = "fast" | "standard" | "fine";
export type SensitivityKey = "strict" | "standard" | "loose";

export interface DataRootInfo {
  id: string;
  label: string;
  path: string;
  exists: boolean;
}

export interface HealthInfo {
  status: string;
  system_name: string;
  system_short: string;
  version: string;
  platform: string;
  cuda_available: boolean;
  gpu_name: string;
  gpu_memory_gb: number;
  cpu_cores: number;
  memory_total_gb: number;
  memory_available_gb: number;
  disk_free_gb: number;
  models: {
    detection_ready: boolean;
    invasion_ready: boolean;
    model_dir: string;
  };
  data_roots: DataRootInfo[];
  upload_warn_mb: number;
  upload_max_mb: number;
  queue: {
    running: number;
    queued: number;
  };
}

export interface TaskErrorInfo {
  title: string;
  reason: string;
  hint: string;
  detail: string;
}

export interface TaskItem {
  task_id: string;
  operation: TaskOperation;
  operation_label: string;
  title: string;
  state: "queued" | "running" | "succeeded" | "failed" | "cancelled" | "interrupted";
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  operator: string;
  params: [string, string][];
  progress: number;
  stage: string;
  queue_position?: number | null;
  result?: {
    operation: string;
    ok: boolean;
    payload: Record<string, any>;
    highlights?: { label: string; value: string }[];
    qc_status?: string | null;
  } | null;
  error?: TaskErrorInfo | null;
}

export interface OverviewInfo {
  total_tasks: number;
  succeeded_tasks: number;
  running_tasks: number;
  queued_tasks: number;
  total_area_hm2: number;
  total_trees: number;
  mean_height_m: number | null;
  total_invasion_patches: number;
  total_invasion_area_hm2: number;
  recent_tasks: TaskItem[];
}

export interface FileEntry {
  name: string;
  path: string;
  rel_path: string;
  is_dir: boolean;
  kind: "dir" | "raster" | "las" | "vector" | "other";
  size_mb: number | null;
  mtime: number;
}

export interface BrowseResponse {
  root_id: string;
  root_label: string;
  roots: DataRootInfo[];
  current_path: string;
  rel_path: string;
  parent_rel: string | null;
  entries: FileEntry[];
}

export interface PreflightIssue {
  severity: "INFO" | "WARNING" | "ERROR";
  component: string;
  message: string;
}

export interface PreflightResponse {
  ok: boolean;
  operation: TaskOperation;
  image_info?: {
    file_name: string;
    file_size_mb: number;
    width: number;
    height: number;
    bands: number;
    gsd_m: number;
    crs: string;
    coverage_area_hm2: number;
    valid_area_hm2: number;
    nodata_ratio: number;
  } | null;
  batch_preview?: {
    total_images: number;
    matched_elevation_count: number;
    samples: {
      name: string;
      dsm: string | null;
      dem: string | null;
      chm: string | null;
      las: string | null;
    }[];
  } | null;
  issues: PreflightIssue[];
}

export interface PreviewResponse {
  task: TaskItem;
  scene: string | null;
  scenes: {
    stem: string;
    name: string;
    status: string;
    qc_status?: string | null;
    elapsed_seconds?: number | null;
  }[];
  batch_summaries: Record<string, any>[];
  summary: Record<string, any>;
  qc: Record<string, any>;
  bounds: [[number, number], [number, number]] | null;
  overlay_available: boolean;
  available_layers: ("trees" | "invasion" | "extent")[];
  tables: {
    trees: Record<string, any>[];
    invasion: Record<string, any>[];
  };
  has_html_report: boolean;
}
