<script setup lang="ts">
import { ShieldAlert, Check, X } from "lucide-vue-next";
import type { HitlRequest } from "../api/client";

defineProps<{
  request: HitlRequest | null;
}>();

const emit = defineEmits<{
  decide: [approved: boolean];
}>();
</script>

<template>
  <div v-if="request" class="modal-backdrop">
    <div class="glass-card hitl-modal">
      <div class="hitl-head">
        <div class="hitl-badge">
          <ShieldAlert :size="18" />
          <span>人工审批门禁 · HITL Approval Required</span>
        </div>
        <span class="risk-tag mono">{{ request.risk }}</span>
      </div>

      <p class="hitl-desc">
        AI 申请执行以下变更操作，请核对参数后决定是否放行：
      </p>

      <div class="tool-box">
        <div class="tool-title mono">{{ request.tool }}</div>
        <pre class="mono">{{ JSON.stringify(request.arguments, null, 2) }}</pre>
      </div>

      <div class="hitl-actions">
        <button class="pill-btn pill-btn-danger" @click="emit('decide', false)">
          <X :size="15" />
          <span>拒绝执行</span>
        </button>
        <button class="pill-btn pill-btn-success" @click="emit('decide', true)">
          <Check :size="15" />
          <span>批准并执行</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  background: rgba(3, 5, 10, 0.78);
  backdrop-filter: blur(10px);
  display: grid;
  place-items: center;
  padding: 20px;
}

.hitl-modal {
  width: min(560px, 95vw);
  padding: 24px;
  border-color: rgba(251, 191, 36, 0.45);
  box-shadow: 0 24px 70px rgba(251, 191, 36, 0.16);
}

.hitl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.hitl-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 700;
  color: #fde68a;
}

.risk-tag {
  font-size: 11px;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(251, 113, 133, 0.18);
  color: #fda4af;
}

.hitl-desc {
  margin: 10px 0 14px;
  font-size: 13px;
  color: var(--text-secondary);
}

.tool-box {
  padding: 14px;
  border-radius: 14px;
  background: rgba(0, 0, 0, 0.5);
  border: 1px solid rgba(255, 255, 255, 0.08);
  margin-bottom: 18px;
}

.tool-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--accent-cyan);
  margin-bottom: 8px;
}

.tool-box pre {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #e2e8f0;
  white-space: pre-wrap;
  max-height: 240px;
  overflow: auto;
}

.hitl-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
