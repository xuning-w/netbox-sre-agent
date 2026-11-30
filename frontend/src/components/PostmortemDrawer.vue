<script setup lang="ts">
import { X, FileText } from "lucide-vue-next";
import MarkdownView from "./MarkdownView.vue";

defineProps<{
  open: boolean;
  runId: string;
  markdown: string;
  loading: boolean;
}>();

const emit = defineEmits<{
  close: [];
}>();
</script>

<template>
  <div v-if="open" class="modal-backdrop" @click.self="emit('close')">
    <div class="glass-card pm-modal">
      <div class="pm-head">
        <div class="pm-title">
          <FileText :size="16" />
          <span>事故复盘报告 · <code class="mono">{{ runId }}</code></span>
        </div>
        <button class="pill-btn" @click="emit('close')">
          <X :size="14" />
          <span>关闭</span>
        </button>
      </div>
      <div class="pm-body">
        <div v-if="loading" class="pm-loading">正在加载复盘报告...</div>
        <MarkdownView v-else :source="markdown" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 75;
  background: rgba(15, 23, 42, 0.36);
  backdrop-filter: blur(8px);
  display: grid;
  place-items: center;
  padding: 20px;
}

.pm-modal {
  width: min(840px, 96vw);
  padding: 22px;
  background: #ffffff;
}

.pm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  color: var(--text-primary);
}

.pm-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 700;
}

.pm-body {
  padding: 18px 20px;
  border-radius: 14px;
  background: #f8fbff;
  border: 1px solid rgba(37, 99, 235, 0.14);
  max-height: 70vh;
  overflow: auto;
}

.pm-loading {
  font-size: 13px;
  color: var(--text-secondary);
}
</style>
