<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="760px"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <el-tabs v-model="activeTab">
      <el-tab-pane label="服务器共享目录（推荐大影像）" name="browse">
        <div class="browse-bar">
          <el-select v-model="selectedRoot" style="width: 210px" @change="loadBrowse('')">
            <el-option
              v-for="r in roots"
              :key="r.id"
              :label="r.label"
              :value="r.id"
            />
          </el-select>
          <div class="path-crumb" :title="currentPath">
            当前位置：{{ relPath ? `${selectedRootLabel} / ${relPath}` : selectedRootLabel }}
          </div>
          <el-button v-if="parentRel !== null" size="small" @click="loadBrowse(parentRel)">
            返回上级
          </el-button>
          <el-button
            v-if="mode === 'dir' && currentPath"
            type="primary"
            size="small"
            @click="confirmSelection(currentPath)"
          >
            选择当前目录
          </el-button>
        </div>

        <el-table
          v-loading="loading"
          :data="entries"
          height="340"
          highlight-current-row
          @row-dblclick="onRowDblClick"
          @current-change="selectedEntry = $event"
        >
          <el-table-column label="名称" min-width="260">
            <template #default="{ row }">
              <div class="entry-name">
                <el-icon v-if="row.is_dir" color="#1e5c42"><Folder /></el-icon>
                <el-icon v-else color="#5a6b62"><Document /></el-icon>
                <span>{{ row.name }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="类型" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_dir ? 'success' : 'info'">
                {{ kindText(row.kind) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="110" align="right">
            <template #default="{ row }">
              <span class="tabular-nums">{{ row.size_mb !== null ? `${row.size_mb} MB` : "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="100" align="center">
            <template #default="{ row }">
              <el-button
                v-if="row.is_dir"
                link
                type="primary"
                @click.stop="loadBrowse(row.rel_path)"
              >
                打开
              </el-button>
              <el-button
                v-if="canPickEntry(row)"
                link
                type="primary"
                @click.stop="confirmSelection(row.path)"
              >
                选用
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane v-if="mode === 'file'" label="从本机上传文件" name="upload">
        <div class="upload-tip">
          <el-alert
            type="info"
            :closable="false"
            show-icon
            title="大影像温馨提示"
            :description="`单文件超过 ${warnMb} MB 时，建议直接用 U 盘或共享目录拷贝到服务器主机目录中再从左侧“服务器共享目录”选用，无需等待网络传输。`"
          />
        </div>

        <div class="upload-area">
          <input
            ref="fileInputRef"
            type="file"
            :accept="acceptExts"
            style="display: none"
            @change="onFileChosen"
          />
          <el-button type="primary" :loading="uploading" @click="fileInputRef?.click()">
            选择本机文件并上传到服务器
          </el-button>
          <div v-if="chosenName" class="chosen-info">
            已选择：{{ chosenName }} ({{ chosenSizeMb }} MB)
          </div>
          <el-progress v-if="uploading" :percentage="uploadPercent" style="width: 360px; margin-top: 12px" />
        </div>
      </el-tab-pane>
    </el-tabs>

    <template #footer>
      <el-button @click="$emit('update:modelValue', false)">关闭</el-button>
      <el-button
        v-if="activeTab === 'browse' && selectedEntry && canPickEntry(selectedEntry)"
        type="primary"
        @click="confirmSelection(selectedEntry.path)"
      >
        确认选用
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Document, Folder } from "@element-plus/icons-vue";
import { browseServerFiles, uploadLocalFile } from "@/api/client";
import type { DataRootInfo, FileEntry } from "@/api/types";
import { useConnectionStore } from "@/stores/connection";

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    mode?: "file" | "dir";
    fileKind?: "raster" | "las" | "vector" | "all";
    title?: string;
  }>(),
  {
    mode: "file",
    fileKind: "raster",
    title: "选择遥感数据",
  },
);

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "select", path: string): void;
}>();

const conn = useConnectionStore();
const activeTab = ref("browse");
const loading = ref(false);
const roots = ref<DataRootInfo[]>([]);
const selectedRoot = ref("");
const currentPath = ref("");
const relPath = ref("");
const parentRel = ref<string | null>(null);
const entries = ref<FileEntry[]>([]);
const selectedEntry = ref<FileEntry | null>(null);

const fileInputRef = ref<HTMLInputElement | null>(null);
const uploading = ref(false);
const uploadPercent = ref(0);
const chosenName = ref("");
const chosenSizeMb = ref(0);

const warnMb = computed(() => conn.health?.upload_warn_mb || 500);
const dialogTitle = computed(() => props.title || (props.mode === "dir" ? "选择服务器数据文件夹" : "选择数据文件"));
const selectedRootLabel = computed(() => roots.value.find((r) => r.id === selectedRoot.value)?.label || "根目录");
const acceptExts = computed(() => {
  if (props.fileKind === "las") return ".las,.laz";
  if (props.fileKind === "vector") return ".geojson,.json,.shp,.gpkg";
  return ".tif,.tiff,.las,.laz";
});

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      activeTab.value = "browse";
      selectedEntry.value = null;
      void loadBrowse("");
    }
  },
);

async function loadBrowse(rel: string) {
  loading.value = true;
  try {
    const res = await browseServerFiles({
      root_id: selectedRoot.value || undefined,
      rel_path: rel,
      kind: props.mode === "dir" ? "all" : props.fileKind,
    });
    roots.value = res.roots;
    selectedRoot.value = res.root_id;
    currentPath.value = res.current_path;
    relPath.value = res.rel_path;
    parentRel.value = res.parent_rel;
    entries.value = props.mode === "dir" ? res.entries.filter((item) => item.is_dir) : res.entries;
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "读取服务器目录失败，请确认服务器已连接");
  } finally {
    loading.value = false;
  }
}

function canPickEntry(row: FileEntry): boolean {
  if (props.mode === "dir") return row.is_dir;
  return !row.is_dir;
}

function onRowDblClick(row: FileEntry) {
  if (row.is_dir) {
    void loadBrowse(row.rel_path);
  } else if (canPickEntry(row)) {
    confirmSelection(row.path);
  }
}

function confirmSelection(path: string) {
  emit("select", path);
  emit("update:modelValue", false);
}

function kindText(kind: FileEntry["kind"]): string {
  const map: Record<FileEntry["kind"], string> = {
    dir: "文件夹",
    raster: "GeoTIFF",
    las: "点云 LAS/LAZ",
    vector: "矢量",
    other: "文件",
  };
  return map[kind] || "文件";
}

async function onFileChosen(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;

  const sizeMb = Math.round((file.size / (1024 * 1024)) * 10) / 10;
  chosenName.value = file.name;
  chosenSizeMb.value = sizeMb;

  if (sizeMb > warnMb.value) {
    try {
      await ElMessageBox.confirm(
        `您选择的文件体积为 ${sizeMb} MB（超过 ${warnMb.value} MB）。通过网络上传耗时较长，建议直接用 U 盘拷贝进服务器主机共享目录，再在“服务器共享目录”标签页中零等待选用。是否仍要继续上传？`,
        "大文件上传提示",
        {
          confirmButtonText: "仍要上传",
          cancelButtonText: "改用服务器共享目录",
          type: "warning",
        },
      );
    } catch {
      activeTab.value = "browse";
      return;
    }
  }

  uploading.value = true;
  uploadPercent.value = 0;
  try {
    const res = await uploadLocalFile(file, "", (pct) => {
      uploadPercent.value = pct;
    });
    ElMessage.success(`文件 ${res.filename} 上传成功`);
    confirmSelection(res.path);
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || "上传失败");
  } finally {
    uploading.value = false;
  }
}
</script>

<style scoped>
.browse-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.path-crumb {
  flex: 1;
  font-size: 12px;
  color: var(--eco-text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.entry-name {
  display: flex;
  align-items: center;
  gap: 8px;
}

.upload-tip {
  margin-bottom: 18px;
}

.upload-area {
  border: 1px dashed var(--eco-border);
  border-radius: 12px;
  background: var(--eco-surface-soft);
  padding: 38px 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}

.chosen-info {
  margin-top: 10px;
  font-size: 13px;
  color: var(--eco-text-muted);
}
</style>
