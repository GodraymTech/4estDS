import { apiDelete, apiGet, apiGetText, apiPatchJson, apiPostForm, apiPostJson, apiPutJson, apiUpload, apiUrl } from "./client";
import type {
  FeatureCollection,
  AssetCogCancelOut,
  AssetCogConvertResult,
  AssetCogStatusOut,
  AssetDiskUsageResult,
  AssetTaskCreateRequest,
  AssetTaskStateResult,
  AssetInspectRequest,
  AssetInspectResult,
  AssetDeletePreview,
  AssetPatch,
  AssetRow,
  AssetTiffCreate,
  VectorInspectOut,
  VectorImportOut,
  VectorImportParams,
  ParsedVectorLayerOut,
  CustomVectorLayerItem,
  CustomVectorLayerDetailOut,
  AdminDistrictResult,
  GeoReverseResult,
  GeoSearchResult,
  GeometryKind,
  DatabaseItem,
  DatabaseListOut,
  DatabaseCreateRequest,
  DatabaseRenameRequest,
  DatabaseImportServerRequest,
  InputInspectRequest,
  InputInspectResult,
  BatchInferSubmit,
  CancelJobResult,
  CancelAllJobsResult,
  WorkerStopResult,
  ArtifactExportResult,
  ArtifactTree,
  JobHistoryItem,
  JobHistoryQuery,
  JobLogs,
  JobRef,
  JobStatus,
  Tract,
  TractImagery,
  TractSummary,
  TiffAsset,
  TilePreheatRequest,
  TilePreheatResult,
  UploadResponse,
  EffectiveAreaImportResponse,
  EffectiveAreaImportSource,
  EffectiveAreaPutRequest,
  EffectiveAreaResponse,
  ReviewMergeMode,
  ReviewMode,
  ReviewPatch,
  ReviewPublishResult,
  ReviewScope,
  ReviewSession,
  ReviewWorkspace,
  ReviewAttempt,
  ReviewCapabilities,
  ReviewMapContext,
  ServerFileBrowseOut,
  TreeObservationListParams,
  TreeObservationListResponse,
  InvasionTractItem,
  InvasionPatchCollectionResponse,
  InvasionManagementStatus,
} from "./types";

// 端点定义集中一处(DRY)。承接 v1.0 api.ts 的契约, 重构为 FSD shared 层。
export const endpoints = {
  listTracts: (): Promise<Tract[]> => apiGet("/tracts"),

  listTiffs: (): Promise<TiffAsset[]> => apiGet("/tracts/tiffs"),

  getEffectiveArea: (tractPk: string): Promise<EffectiveAreaResponse> =>
    apiGet(`/tracts/${encodeURIComponent(tractPk)}/effective-area`),

  putEffectiveArea: (tractPk: string, body: EffectiveAreaPutRequest): Promise<EffectiveAreaResponse> =>
    apiPutJson(`/tracts/${encodeURIComponent(tractPk)}/effective-area`, body),

  inspectEffectiveAreaImport: (
    tractPk: string,
    source: EffectiveAreaImportSource,
  ): Promise<EffectiveAreaImportResponse> => {
    const body = new FormData();
    for (const file of source.files ?? []) body.append("files", file);
    if (source.localPath) body.append("local_path", source.localPath);
    if (source.layer) body.append("layer", source.layer);
    return apiPostForm(`/tracts/${encodeURIComponent(tractPk)}/effective-area/imports/inspect`, body);
  },

  listReviews: (status?: string): Promise<ReviewSession[]> =>
    apiGet(`/reviews${status ? `?status=${encodeURIComponent(status)}` : ""}`),

  createReview: (body: { phase_id: string; tiff_id: string; mode: ReviewMode; base_run_id?: string }): Promise<ReviewSession> =>
    apiPostJson("/reviews", body),

  getReview: (sessionId: string): Promise<ReviewSession> =>
    apiGet(`/reviews/${encodeURIComponent(sessionId)}`),

  getReviewWorkspace: (sessionId: string): Promise<ReviewWorkspace> =>
    apiGet(`/reviews/${encodeURIComponent(sessionId)}/workspace`),

  getReviewMapContext: (sessionId: string): Promise<ReviewMapContext> =>
    apiGet(`/reviews/${encodeURIComponent(sessionId)}/map-context`),

  reviewTileUrl: (phaseId: string, tiffId: string): string =>
    apiUrl(`/tiles/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}/{z}/{x}/{y}`),

  reviewPreviewUrl: (sessionId: string): string =>
    apiUrl(`/reviews/${encodeURIComponent(sessionId)}/preview`),

  getReviewCapabilities: (): Promise<ReviewCapabilities> => apiGet("/reviews/capabilities"),

  createReviewAttempt: (
    sessionId: string,
    body: {
      revision: number;
      prompt_type: "text" | "visual" | "direct";
      prompts: Array<Record<string, unknown>>;
      visual_exemplars: Array<Record<string, unknown>>;
      scope: ReviewScope;
      merge_mode: ReviewMergeMode;
      threshold: number;
    },
  ): Promise<ReviewAttempt> => apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/attempts`, body),

  getReviewAttempt: (sessionId: string, attemptId: string): Promise<ReviewAttempt> =>
    apiGet(`/reviews/${encodeURIComponent(sessionId)}/attempts/${encodeURIComponent(attemptId)}`),

  cancelReviewAttempt: (sessionId: string, attemptId: string): Promise<ReviewAttempt> =>
    apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/attempts/${encodeURIComponent(attemptId)}/cancel`, {}),

  applyReviewAttempt: (
    sessionId: string,
    attemptId: string,
    revision: number,
    mergeMode: ReviewMergeMode,
    threshold?: number,
  ): Promise<ReviewPatch> => apiPostJson(
    `/reviews/${encodeURIComponent(sessionId)}/attempts/${encodeURIComponent(attemptId)}/apply`,
    { revision, merge_mode: mergeMode, threshold },
  ),

  expandReviewAttempt: (sessionId: string, attemptId: string, revision: number): Promise<ReviewAttempt> =>
    apiPostJson(
      `/reviews/${encodeURIComponent(sessionId)}/attempts/${encodeURIComponent(attemptId)}/expand`,
      { revision },
    ),

  applyReviewOperations: (
    sessionId: string,
    body: { revision: number; operation_id: string; operations: Array<Record<string, unknown>> },
  ): Promise<ReviewPatch> => apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/operations`, body),


  undoReview: (sessionId: string, revision: number, operationId: string): Promise<ReviewPatch> =>
    apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/undo`, { revision, operation_id: operationId }),

  redoReview: (sessionId: string, revision: number, operationId: string): Promise<ReviewPatch> =>
    apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/redo`, { revision, operation_id: operationId }),

  publishReview: (sessionId: string): Promise<ReviewPublishResult> =>
    apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/publish`, {}),

  cancelReview: (sessionId: string, revision: number): Promise<ReviewSession> =>
    apiPostJson(`/reviews/${encodeURIComponent(sessionId)}/cancel`, { revision }),

  deleteReview: (sessionId: string): Promise<{ session_id: string; status: string }> =>
    apiDelete(`/reviews/${encodeURIComponent(sessionId)}`),

  checkHealth: (): Promise<{ status: string; port?: number | string; env?: string }> => apiGet("/healthz"),

  checkReadiness: (): Promise<{ status: string; checks?: { storage?: string; database?: string } }> =>
    apiGet("/health"),

  listAssets: (): Promise<AssetRow[]> => apiGet("/assets"),

  browseServerFiles: (path?: string, extensions?: string): Promise<ServerFileBrowseOut> => {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (extensions) params.set("extensions", extensions);
    const qs = params.toString();
    return apiGet(qs ? `/assets/browse-files?${qs}` : "/assets/browse-files");
  },

  inspectAssetImage: (body: AssetInspectRequest): Promise<AssetInspectResult> =>
    apiPostJson("/assets/inspect-image", body),

  getAssetDiskUsage: (targetDir?: string): Promise<AssetDiskUsageResult> =>
    apiGet(`/assets/disk-usage${targetDir ? `?target_dir=${encodeURIComponent(targetDir)}` : ""}`),

  createAssetTask: (body: AssetTaskCreateRequest): Promise<AssetTaskStateResult> =>
    apiPostJson("/assets/tasks", body),

  listActiveAssetTasks: (): Promise<AssetTaskStateResult[]> =>
    apiGet("/assets/tasks/active"),

  getAssetTask: (taskId: string): Promise<AssetTaskStateResult> =>
    apiGet(`/assets/tasks/${encodeURIComponent(taskId)}`),

  cancelAssetTask: (taskId: string): Promise<{ task_id: string; cancelled: boolean; message: string }> =>
    apiPostJson(`/assets/tasks/${encodeURIComponent(taskId)}/cancel`, {}),

  convertAssetCog: (inputPath: string): Promise<AssetCogConvertResult> =>
    apiPostJson("/assets/convert-cog", { input_path: inputPath }),

  cancelAssetCog: (inputPath: string): Promise<AssetCogCancelOut> =>
    apiPostJson("/assets/cancel-cog", { input_path: inputPath }),

  getCogStatus: (inputPath: string): Promise<AssetCogStatusOut> =>
    apiGet(`/assets/cog-status?path=${encodeURIComponent(inputPath)}`),

  preheatTiffTiles: (
    phaseId: string,
    tiffRef: string,
    body: TilePreheatRequest,
  ): Promise<TilePreheatResult> =>
    apiPostJson(
      `/tiles/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffRef)}/preheat`,
      body,
    ),

  searchGeo: (q: string, city = "广东", limit = 10): Promise<GeoSearchResult> =>
    apiGet(`/geo/search?q=${encodeURIComponent(q)}&city=${encodeURIComponent(city)}&limit=${limit}`),

  reverseGeo: (lng: number, lat: number): Promise<GeoReverseResult> =>
    apiGet(`/geo/reverse?lng=${encodeURIComponent(lng)}&lat=${encodeURIComponent(lat)}`),

  listAdminDistricts: (region = "广东", subdistrict = 3): Promise<AdminDistrictResult> =>
    apiGet(`/geo/admin-districts?region=${encodeURIComponent(region)}&subdistrict=${subdistrict}`),

  createAssetTiff: (body: AssetTiffCreate): Promise<AssetRow[]> =>
    apiPostJson("/assets/tiffs", body),

  inspectVector: (vectorPath: string, layer?: string): Promise<VectorInspectOut> =>
    apiPostJson("/assets/tiffs/inspect-vector", { vector_path: vectorPath, layer }),

  uploadAndInspectVector: async (file: File, layer?: string): Promise<VectorInspectOut> => {
    const fd = new FormData();
    fd.append("file", file);
    if (layer) fd.append("layer", layer);
    const res = await fetch(apiUrl("/assets/tiffs/upload-inspect-vector"), {
      method: "POST",
      body: fd,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "上传预检失败" }));
      throw new Error(err.detail || "上传预检失败");
    }
    return res.json();
  },

  parseVector: (vectorPath: string, layer?: string): Promise<ParsedVectorLayerOut> =>
    apiPostJson("/assets/vector/parse", { vector_path: vectorPath, layer }),

  uploadAndParseVector: async (file: File, layer?: string): Promise<ParsedVectorLayerOut> => {
    const fd = new FormData();
    fd.append("file", file);
    if (layer) fd.append("layer", layer);
    const res = await fetch(apiUrl("/assets/vector/upload-parse"), {
      method: "POST",
      body: fd,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "上传解析失败" }));
      throw new Error(err.detail || "上传解析失败");
    }
    return res.json();
  },

  listCustomVectorLayers: (): Promise<CustomVectorLayerItem[]> =>
    apiGet("/assets/custom-vectors"),

  createCustomVectorLayer: (body: {
    name: string;
    category?: string;
    tract_id?: string | null;
    geojson: any;
    style_config?: any;
    source_crs?: string | null;
  }): Promise<CustomVectorLayerItem> =>
    apiPostJson("/assets/custom-vectors", body),

  getCustomVectorLayer: (layerId: string): Promise<CustomVectorLayerDetailOut> =>
    apiGet(`/assets/custom-vectors/${encodeURIComponent(layerId)}`),

  updateCustomVectorLayer: (
    layerId: string,
    body: { name?: string; category?: string; tract_id?: string | null; style_config?: any },
  ): Promise<CustomVectorLayerItem> =>
    apiPatchJson(`/assets/custom-vectors/${encodeURIComponent(layerId)}`, body),

  deleteCustomVectorLayer: (layerId: string): Promise<{ status: string }> =>
    apiDelete(`/assets/custom-vectors/${encodeURIComponent(layerId)}`),

  exportShapefileZip: async (name: string, geojson: any): Promise<Blob> => {
    const res = await fetch(apiUrl("/assets/vector/export-shapefile"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, geojson }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "导出 Shapefile 失败" }));
      throw new Error(err.detail || "导出 Shapefile 失败");
    }
    return res.blob();
  },

  importVector: (
    phaseId: string,
    tiffId: string,
    params: VectorImportParams,
  ): Promise<VectorImportOut> =>
    apiPostJson(
      `/assets/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}/import-vector`,
      params,
    ),

  uploadAndImportVector: async (
    phaseId: string,
    tiffId: string,
    file: File,
    params?: Omit<VectorImportParams, "vector_path">,
  ): Promise<VectorImportOut> => {
    const fd = new FormData();
    fd.append("file", file);
    if (params?.layer) fd.append("layer", params.layer);
    if (params?.default_crown_diameter_m != null)
      fd.append("default_crown_diameter_m", String(params.default_crown_diameter_m));
    if (params?.default_species) fd.append("default_species", params.default_species);
    if (params?.default_confidence != null)
      fd.append("default_confidence", String(params.default_confidence));
    if (params?.force) fd.append("force", "true");

    const res = await fetch(
      apiUrl(`/assets/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}/upload-vector`),
      {
        method: "POST",
        body: fd,
      },
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "上传导入失败" }));
      throw new Error(err.detail || "上传导入失败");
    }
    return res.json();
  },

  patchAssetTract: (tractPk: string, body: AssetPatch): Promise<AssetRow[]> =>
    apiPatchJson(`/assets/tracts/${encodeURIComponent(tractPk)}`, body),

  patchAssetTiff: (phaseId: string, tiffId: string, body: AssetPatch): Promise<AssetRow[]> =>
    apiPatchJson(`/assets/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}`, body),

  deleteAssetTiff: (phaseId: string, tiffId: string, force = false): Promise<AssetRow[]> =>
    apiDelete(`/assets/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}?force=${force ? "true" : "false"}`),

  previewAssetTiffDelete: (phaseId: string, tiffId: string): Promise<AssetDeletePreview> =>
    apiGet(`/assets/tiffs/${encodeURIComponent(phaseId)}/${encodeURIComponent(tiffId)}/delete-preview`),

  getObservations: (
    tractId: string,
    geometry: GeometryKind = "point",
    options?: { tiffId?: string; phaseId?: string; tiffName?: string },
  ): Promise<FeatureCollection> => {
    const params = new URLSearchParams({ geometry });
    if (options?.tiffId) params.set("tiff_id", options.tiffId);
    if (options?.phaseId) params.set("phase_id", options.phaseId);
    if (options?.tiffName) params.set("tiff_name", options.tiffName);
    return apiGet(
      `/tracts/${encodeURIComponent(tractId)}/observations?${params.toString()}`,
    );
  },

  getJob: (jobId: string): Promise<JobStatus> =>
    apiGet(`/jobs/${encodeURIComponent(jobId)}`),

  listJobs: ({ taskType = "infer", phaseId, tiffId, limit = 50 }: JobHistoryQuery = {}): Promise<JobHistoryItem[]> => {
    const query = new URLSearchParams({ limit: String(limit) });
    if (taskType) query.set("task_type", taskType);
    if (phaseId) query.set("phase_id", phaseId);
    if (tiffId) query.set("tiff_id", tiffId);
    return apiGet(`/jobs?${query.toString()}`);
  },

  getJobLogs: (jobId: string, cursor = 0): Promise<JobLogs> =>
    apiGet(`/jobs/${encodeURIComponent(jobId)}/logs?cursor=${cursor}`),

  inspectInput: (body: InputInspectRequest): Promise<InputInspectResult> =>
    apiPostJson("/jobs/inspect-input", body),

  // 地块多时相真影像瓦片(时相卷帘刷开真影像)。
  getImagery: (
    tractId: string,
    params?: { phaseId?: string; tiffName?: string },
  ): Promise<TractImagery> => {
    const query = new URLSearchParams();
    if (params?.phaseId) query.set("phase_id", params.phaseId);
    if (params?.tiffName) query.set("tiff_name", params.tiffName);
    const suffix = query.toString() ? "?" + query.toString() : "";
    return apiGet(`/tracts/${encodeURIComponent(tractId)}/imagery${suffix}`);
  },

  getTractSummary: (tractId: string): Promise<TractSummary> =>
    apiGet(`/tracts/${encodeURIComponent(tractId)}/summary`),

  listTractSummaries: (): Promise<TractSummary[]> =>
    apiGet("/tracts/summaries"),

  // 上传影像(multipart, 带进度) -> 存储 key。
  uploadImage: (
    file: File,
    onProgress?: (percent: number) => void,
  ): Promise<UploadResponse> => apiUpload("/uploads", file, onProgress),

  // 提交异步推理作业(1~N 张影像串行执行) -> 202 + job_id。
  submitBatch: (body: BatchInferSubmit): Promise<JobRef> =>
    apiPostJson("/jobs/batch", body),

  cancelJob: (jobId: string): Promise<CancelJobResult> =>
    apiPostJson(`/jobs/${encodeURIComponent(jobId)}/cancel`, {}),

  cancelAllJobs: (): Promise<CancelAllJobsResult> =>
    apiPostJson("/jobs/cancel-all", {}),

  stopWorker: (): Promise<WorkerStopResult> =>
    apiPostJson("/jobs/stop-worker", {}),

  getArtifacts: (jobId: string): Promise<ArtifactTree> =>
    apiGet(`/jobs/${encodeURIComponent(jobId)}/artifacts`),

  previewArtifactUrl: (jobId: string, path: string): string =>
    apiUrl(`/jobs/${encodeURIComponent(jobId)}/artifacts/file?path=${encodeURIComponent(path)}`),

  getArtifactText: (jobId: string, path: string): Promise<string> =>
    apiGetText(`/jobs/${encodeURIComponent(jobId)}/artifacts/file?path=${encodeURIComponent(path)}`),

  downloadArtifactPathUrl: (jobId: string, path: string): string =>
    apiUrl(`/jobs/${encodeURIComponent(jobId)}/artifacts/download?path=${encodeURIComponent(path)}`),

  exportArtifacts: (jobId: string, paths: string[]): Promise<ArtifactExportResult> =>
    apiPostJson(`/jobs/${encodeURIComponent(jobId)}/artifacts/export`, { paths }),

  downloadArtifactUrl: (url: string): string => apiUrl(url.replace(/^\/api\/v1/, "")),

  // 报告/导出为文件下载, 直接用链接打开。
  reportUrl: (tractId: string, fmt = "pdf"): string =>
    apiUrl(`/tracts/${encodeURIComponent(tractId)}/report?fmt=${fmt}`),

  exportUrl: (tractId: string, fmt = "geojson"): string =>
    apiUrl(`/tracts/${encodeURIComponent(tractId)}/export?fmt=${fmt}`),

  listTreeObservations: (params: TreeObservationListParams): Promise<TreeObservationListResponse> => {
    const sp = new URLSearchParams();
    if (params.tiff_id) sp.set("tiff_id", params.tiff_id);
    if (params.run_id) sp.set("run_id", params.run_id);
    if (params.phase_id) sp.set("phase_id", params.phase_id);
    if (params.tract_phase_pk) sp.set("tract_phase_pk", params.tract_phase_pk);
    if (params.tract_id) sp.set("tract_id", params.tract_id);
    if (params.species) sp.set("species", params.species);
    if (params.min_confidence != null) sp.set("min_confidence", String(params.min_confidence));
    if (params.max_confidence != null) sp.set("max_confidence", String(params.max_confidence));
    if (params.keyword) sp.set("keyword", params.keyword);
    if (params.page != null) sp.set("page", String(params.page));
    if (params.page_size != null) sp.set("page_size", String(params.page_size));
    if (params.sort_by) sp.set("sort_by", params.sort_by);
    if (params.sort_order) sp.set("sort_order", params.sort_order);
    const qs = sp.toString();
    return apiGet(qs ? `/observations?${qs}` : "/observations");
  },

  getBlackboardNote: (noteId = "default"): Promise<import("./types").BlackboardNote> =>
    apiGet(`/blackboard/${encodeURIComponent(noteId)}`),

  updateBlackboardNote: (
    noteId = "default",
    data: import("./types").BlackboardNoteUpdate,
  ): Promise<import("./types").BlackboardNote> =>
    apiPutJson(`/blackboard/${encodeURIComponent(noteId)}`, data),

  resetBlackboardNote: (noteId = "default"): Promise<{ ok: boolean; message: string }> =>
    apiDelete(`/blackboard/${encodeURIComponent(noteId)}`),

  // 数据库管理 (多 SQLite 工程库切换与管理)
  listDatabases: (): Promise<DatabaseListOut> => apiGet("/database/list"),
  createDatabase: (data: DatabaseCreateRequest): Promise<DatabaseItem> => apiPostJson("/database/create", data),
  switchDatabase: (name: string): Promise<{ status: string; active_db: string; message: string }> =>
    apiPostJson("/database/switch", { name }),
  renameDatabase: (data: DatabaseRenameRequest): Promise<{ status: string; old_name: string; new_name: string; active_db: string }> =>
    apiPostJson("/database/rename", data),
  deleteDatabase: (name: string): Promise<{ status: string; deleted: string }> =>
    apiDelete(`/database/${encodeURIComponent(name)}`),
  downloadDatabaseUrl: (name: string): string => apiUrl(`/database/download/${encodeURIComponent(name)}`),
  importDatabaseUpload: (formData: FormData): Promise<{ status: string; name: string; is_active: boolean; message: string }> =>
    apiPostForm("/database/import/upload", formData),
  importDatabaseServerPath: (data: DatabaseImportServerRequest): Promise<{ status: string; name: string; is_active: boolean; message: string }> =>
    apiPostJson("/database/import/server-path", data),

  // 外来入侵种检测工作台 API
  listInvasionTracts: (includeAll = false): Promise<InvasionTractItem[]> =>
    apiGet(`/invasion/tracts${includeAll ? "?include_all=true" : ""}`),

  getInvasionPatches: (params: {
    tractPhasePk?: string;
    tractId?: string;
    phaseId?: string;
    runId?: string;
    tiffId?: string;
  }): Promise<InvasionPatchCollectionResponse> => {
    const sp = new URLSearchParams();
    if (params.tractPhasePk) sp.set("tract_phase_pk", params.tractPhasePk);
    if (params.tractId) sp.set("tract_id", params.tractId);
    if (params.phaseId) sp.set("phase_id", params.phaseId);
    if (params.runId) sp.set("run_id", params.runId);
    if (params.tiffId) sp.set("tiff_id", params.tiffId);
    const qs = sp.toString();
    return apiGet(`/invasion/patches${qs ? `?${qs}` : ""}`);
  },

  updateInvasionPatchStatus: (
    patchUid: string,
    body: { management_status?: InvasionManagementStatus; species?: string; notes?: string },
  ): Promise<Record<string, any>> =>
    apiPatchJson(`/invasion/patches/${encodeURIComponent(patchUid)}`, body),

  saveInvasionPatches: (body: {
    tract_phase_pk: string;
    run_id?: string | null;
    tiff_id?: string | null;
    default_species?: string;
    mode?: "replace" | "append";
    geojson: any;
  }): Promise<{
    tract_phase_pk: string;
    run_id: string;
    saved_count: number;
    total_area_hm2: number;
    collection: InvasionPatchCollectionResponse;
  }> => apiPostJson("/invasion/patches/save", body),

  ingestInvasionLayer: (body: {
    tract_id: string;
    phase_id: string;
    tiff_id?: string | null;
    city?: string | null;
    county?: string | null;
    town?: string | null;
    species?: string;
    mode?: "replace" | "append";
    geojson: any;
  }): Promise<{
    tract_id: string;
    phase_id: string;
    tract_phase_pk: string;
    run_id: string;
    saved_count: number;
    total_area_hm2: number;
    collection: InvasionPatchCollectionResponse;
  }> => apiPostJson("/invasion/ingest", body),

  exportInvasionUrl: (params: {
    tractPhasePk?: string;
    tractId?: string;
    phaseId?: string;
    runId?: string;
    fmt?: "geojson" | "shp" | "csv";
  }): string => {
    const sp = new URLSearchParams();
    if (params.tractPhasePk) sp.set("tract_phase_pk", params.tractPhasePk);
    if (params.tractId) sp.set("tract_id", params.tractId);
    if (params.phaseId) sp.set("phase_id", params.phaseId);
    if (params.runId) sp.set("run_id", params.runId);
    if (params.fmt) sp.set("fmt", params.fmt);
    return apiUrl(`/invasion/export?${sp.toString()}`);
  },
} as const;
