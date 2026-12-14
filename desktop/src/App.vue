<template>
  <AppShell />
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import AppShell from "@/layout/AppShell.vue";
import { useConnectionStore } from "@/stores/connection";

const conn = useConnectionStore();

onMounted(() => {
  void conn.loadSettings();
});
</script>
