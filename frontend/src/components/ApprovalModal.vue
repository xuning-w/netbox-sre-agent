<script setup lang="ts">
import { ShieldAlert, Check, X } from "lucide-vue-next";
import type { HitlRequest } from "../api/client";
import { riskLabel, toolLabel } from "../utils/labels";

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
          <span>人工审批门禁 · 等待确认</span>
        </div>
        <span class="risk-tag">{{ riskLabel(request.risk) }}</span>
      </div>

      <p class="hitl-desc">
        AI 申请执行以下变更操作，请核对参数后决定是否放行：
      </p>

      <div class="tool-box">
        <div class="tool-title">{{ toolLabel(request.tool) }}</div>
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
  background: rgba(15, 23, 42, 0.38);
  backdrop-filter: blur(10px);
  display: grid;
  place-items: center;
  padding: 20px;
}

.hitl-modal {
  width: min(560px, 95vw);
  padding: 24px;
  background: #ffffff;
  border-color: rgba(217, 119, 6, 0.45);
  box-shadow: 0 24px 64px rgba(15, 23, 42, 0.18);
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
  color: #b45309;
}

.risk-tag {
  font-size: 11px;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 999px;
  background: #ffe4e6;
  color: #be123c;
}

.hitl-desc {
  margin: 10px 0 14px;
  font-size: 13px;
  color: var(--text-secondary);
}

.tool-box {
  padding: 14px;
  border-radius: 14px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.15);
  margin-bottom: 18px;
}

.tool-title {
  font-size: 13px;
  font-weight: 700;
  color: #1d4ed8;
  margin-bottom: 8px;
}

.tool-box pre {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #0f172a;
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
