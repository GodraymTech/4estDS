import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * 任务中心的客户端状态：已提交作业列表 + 表单草稿。
 *
 * 异步作业直接提交至后端的 Redis 任务队列，客户端仅记录已提交的作业以供队列追踪。
 */

/** 已提交作业：一次提交 = 一个独立的单图推理作业。 */
export interface SubmittedJob {
  jobId: string;
  filename: string;
  fullPath?: string;
  taskType?: "fast" | "fine" | "invasion";
  tractId?: string;
  phaseId?: string;
  tileSize?: number | null;
  tileSizes?: string | null;
  overlapPercent?: number | null;
  submittedAt: number;
}

/** 左侧「推理参数」表单的草稿。 */
export interface FormDraft {
  inputPath: string;
  taskType: "fast" | "fine" | "invasion";
  tractId: string;
  phaseId: string;
  tiffId?: string;
  tileSize: number | null;
  scaleMode: "levels" | "custom_sizes";
  tileLevels: number;
  tileSizes: string;
  minAreaM2: number | null;
  invasionSpecies: string;
  overlapPercent: number | null;
  exportFmt: string;
  dsmOpen: boolean;
  dsm: string;
  demOpen: boolean;
  dem: string;
  lasOpen: boolean;
  las: string;
}

function getSavedTaskType(): "fast" | "fine" | "invasion" {
  try {
    const raw = localStorage.getItem("4estds.tasks.queue.v1");
    if (raw) {
      const parsed = JSON.parse(raw);
      const saved = parsed?.state?.lastTaskType;
      if (saved === "fine" || saved === "fast" || saved === "invasion") {
        return saved;
      }
    }
  } catch {}
  return "fast";
}

const initialTaskType = typeof window !== "undefined" ? getSavedTaskType() : "fast";

export const EMPTY_DRAFT: FormDraft = {
  inputPath: "",
  taskType: initialTaskType,
  tractId: "",
  phaseId: "",
  tiffId: "",
  tileSize: null,
  scaleMode: "levels",
  tileLevels: 3,
  tileSizes: "",
  minAreaM2: 10,
  invasionSpecies: "互花米草 (Spartina alterniflora)",
  overlapPercent: null,
  exportFmt: "shp",
  dsmOpen: false,
  dsm: "",
  demOpen: false,
  dem: "",
  lasOpen: false,
  las: "",
};

interface JobsState {
  submitted: SubmittedJob[];
  draft: FormDraft;
  lastTaskType: "fast" | "fine" | "invasion";

  addJob: (job: SubmittedJob) => void;
  clearSubmitted: () => void;

  patchDraft: (patch: Partial<FormDraft>) => void;
  /** 清空输入路径，保留其余参数作为下一次输入的默认值。 */
  clearDraftInput: () => void;
  resetDraft: () => void;
}

export const useJobsStore = create<JobsState>()(
  persist(
    (set, get) => ({
      submitted: [],
      lastTaskType: initialTaskType,
      draft: { ...EMPTY_DRAFT, taskType: initialTaskType },

      addJob: (job) => set((s) => ({ submitted: [job, ...s.submitted] })),

      clearSubmitted: () => set({ submitted: [] }),

      patchDraft: (patch) =>
        set((s) => ({
          draft: { ...s.draft, ...patch },
          ...(patch.taskType ? { lastTaskType: patch.taskType } : {}),
        })),

      clearDraftInput: () => set((s) => ({ draft: { ...s.draft, inputPath: "" } })),

      resetDraft: () => {
        const remembered = get().lastTaskType || "fast";
        set({ draft: { ...EMPTY_DRAFT, taskType: remembered } });
      },
    }),
    {
      name: "4estds.tasks.queue.v1",
      // 持久化已提交作业及用户上一次选定的任务类型(速检/精检)
      partialize: (s) => ({ submitted: s.submitted, lastTaskType: s.lastTaskType }),
      onRehydrateStorage: () => (state) => {
        if (state?.lastTaskType) {
          state.draft.taskType = state.lastTaskType;
        }
      },
    },
  ),
);
