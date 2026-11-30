<script setup lang="ts">
import { computed } from "vue";
import { Check, Loader2, ShieldAlert } from "lucide-vue-next";
import type { WorkflowPhase } from "../api/client";

const props = defineProps<{
  phase: WorkflowPhase | "IDLE";
  running: boolean;
}>();

const STAGES: Array<{ key: WorkflowPhase; label: string; desc: string }> = [
  { key: "DETECT", label: "发现异常", desc: "探测服务与 HTTP" },
  { key: "DIAGNOSE", label: "排查找根因", desc: "查日志与配置体检" },
  { key: "PROPOSE", label: "写修复方案", desc: "提交风险与回滚计划" },
  { key: "REMEDIATE", label: "安全处置", desc: "备份改配置 + 重建" },
  { key: "VERIFY", label: "复测确认", desc: "校验全栈恢复 200" },
];

const stageIndex = computed(() => {
  if (props.phase === "IDLE") return -1;
  if (props.phase === "COMPLETED") return STAGES.length;
  const idx = STAGES.findIndex((s) => s.key === props.phase);
  return idx === -1 ? 0 : idx;
});
</script>

<template>
  <div class="glass-card phase-bar">
    <div class="phase-list">
      <div
        v-for="(st, idx) in STAGES"
        :key="st.key"
        class="phase-item"
        :class="{
          done: stageIndex > idx,
          active: stageIndex === idx && phase !== 'FAILED',
          failed: stageIndex === idx && phase === 'FAILED',
        }"
      >
        <div class="phase-badge">
          <Check v-if="stageIndex > idx" :size="14" />
          <Loader2
            v-else-if="stageIndex === idx && running"
            :size="14"
            class="spin"
          />
          <ShieldAlert v-else-if="stageIndex === idx && phase === 'FAILED'" :size="14" />
          <span v-else>{{ idx + 1 }}</span>
        </div>
        <div class="phase-meta">
          <div class="phase-title">{{ st.label }}</div>
          <div class="phase-desc">{{ st.desc }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.phase-bar {
  padding: 16px 22px;
}

.phase-list {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.phase-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 9px 11px;
  border-radius: 14px;
  background: #f8fbff;
  border: 1px solid rgba(37, 99, 235, 0.08);
  transition: all 0.4s var(--ease-antigravity);
}

.phase-item.active {
  background: #eff6ff;
  border-color: rgba(37, 99, 235, 0.42);
  box-shadow: 0 6px 20px rgba(37, 99, 235, 0.14);
}

.phase-item.done {
  background: #ecfdf5;
  border-color: rgba(5, 150, 105, 0.28);
}

.phase-item.failed {
  background: #fff1f2;
  border-color: rgba(225, 29, 72, 0.35);
}

.phase-badge {
  width: 28px;
  height: 28px;
  border-radius: 999px;
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 700;
  background: #e2e8f0;
  color: var(--text-secondary);
  flex-shrink: 0;
}

.phase-item.active .phase-badge {
  background: linear-gradient(135deg, #1a73e8, #2563eb);
  color: #ffffff;
}

.phase-item.done .phase-badge {
  background: #d1fae5;
  color: #047857;
}

.phase-item.failed .phase-badge {
  background: #ffe4e6;
  color: #be123c;
}

.phase-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.phase-desc {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 2px;
}

.spin {
  animation: spin 1.1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 960px) {
  .phase-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
