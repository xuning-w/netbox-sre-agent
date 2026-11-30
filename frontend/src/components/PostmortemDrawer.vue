<script setup lang="ts">
import { X, FileText } from "lucide-vue-next";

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
          <span>事故复盘报告 (Postmortem) · <code class="mono">{{ runId }}</code></span>
        </div>
        <button class="pill-btn" @click="emit('close')">
          <X :size="14" />
          <span>关闭</span>
        </button>
      </div>
      <pre class="pm-body mono">{{ loading ? "Loading postmortem..." : markdown }}</pre>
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
  margin: 0;
  padding: 16px;
  border-radius: 14px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.14);
  max-height: 70vh;
  overflow: auto;
  font-size: 12px;
  line-height: 1.6;
  color: #0f172a;
  white-space: pre-wrap;
}
</style>
