<template>
  <el-dialog
    :model-value="modelValue"
    title="连接监测计算服务器"
    width="520px"
    :close-on-click-modal="false"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <el-form label-position="top" @submit.prevent>
      <el-form-item label="服务器地址（运行 mhi-server 的内网主机）" required>
        <el-input
          v-model="formUrl"
          placeholder="例如 http://192.168.1.100:8765"
          clearable
        />
        <div class="hint">若本机同时运行服务端与客户端，保持 http://127.0.0.1:8765 即可。</div>
      </el-form-item>

      <el-form-item label="操作员姓名（用于标识提交任务）">
        <el-input
          v-model="formOperator"
          placeholder="例如：李工 / 生态监测组"
          clearable
        />
      </el-form-item>
    </el-form>

    <div v-if="testResult" class="probe-box" :class="testResult.ok ? 'ok' : 'err'">
      <div class="probe-title">{{ testResult.ok ? "连接成功，服务端运行正常" : "连接失败" }}</div>
      <div v-if="testResult.info" class="probe-meta">
        <div>系统：{{ testResult.info.system_name }} ({{ testResult.info.system_short }} v{{ testResult.info.version }})</div>
        <div>算力：{{ testResult.info.gpu_name }} · 内存 {{ testResult.info.memory_total_gb }} GB</div>
        <div>
          模型状态：单木 {{ testResult.info.models.detection_ready ? "已就绪" : "缺失" }} / 米草
          {{ testResult.info.models.invasion_ready ? "已就绪" : "缺失" }}
        </div>
      </div>
      <div v-else class="probe-meta">{{ testResult.error }}</div>
    </div>

    <template #footer>
      <div class="dialog-footer">
        <el-button :loading="testing" @click="handleTest">测试连接</el-button>
        <div>
          <el-button @click="$emit('update:modelValue', false)">取消</el-button>
          <el-button type="primary" :loading="saving" @click="handleSave">保存并应用</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { fetchHealth } from "@/api/client";
import type { HealthInfo } from "@/api/types";
import { useConnectionStore } from "@/stores/connection";

const props = defineProps<{ modelValue: boolean }>();
const emit = defineEmits<{ (e: "update:modelValue", value: boolean): void }>();

const conn = useConnectionStore();
const formUrl = ref(conn.serverUrl);
const formOperator = ref(conn.operator);
const testing = ref(false);
const saving = ref(false);
const testResult = ref<{ ok: boolean; info?: HealthInfo; error?: string } | null>(null);

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      formUrl.value = conn.serverUrl;
      formOperator.value = conn.operator;
      testResult.value = null;
    }
  },
);

async function handleTest() {
  if (!formUrl.value.trim()) {
    ElMessage.warning("请填写服务器地址");
    return;
  }
  testing.value = true;
  testResult.value = null;
  try {
    const info = await fetchHealth(formUrl.value);
    testResult.value = { ok: true, info };
  } catch (err: any) {
    testResult.value = {
      ok: false,
      error: err?.message || "无法连接到该地址，请确认服务端已启动且端口已放行",
    };
  } finally {
    testing.value = false;
  }
}

async function handleSave() {
  if (!formUrl.value.trim()) {
    ElMessage.warning("请填写服务器地址");
    return;
  }
  saving.value = true;
  try {
    const ok = await conn.saveConnection(formUrl.value, formOperator.value);
    if (ok) {
      ElMessage.success("服务器连接已更新");
      emit("update:modelValue", false);
    } else {
      ElMessage.warning("已保存设置，但当前无法连接到服务器");
    }
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped>
.hint {
  font-size: 12px;
  color: var(--eco-text-muted);
  margin-top: 4px;
}

.probe-box {
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
}

.probe-box.ok {
  background: var(--eco-primary-soft);
  border: 1px solid #b8d8c7;
  color: var(--eco-primary);
}

.probe-box.err {
  background: var(--eco-accent-soft);
  border: 1px solid #efc0b3;
  color: var(--eco-accent);
}

.probe-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.probe-meta {
  line-height: 1.65;
}

.dialog-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: 100%;
}
</style>
