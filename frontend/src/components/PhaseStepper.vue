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
        <div v-if="idx < STAGES.length - 1" class="phase-connector" />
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
  padding: 8px 10px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.02);
  border: 1px solid transparent;
  transition: all 0.4s var(--ease-antigravity);
}

.phase-item.active {
  background: rgba(66, 133, 244, 0.14);
  border-color: rgba(96, 165, 250, 0.4);
  box-shadow: 0 0 24px rgba(66, 133, 244, 0.22);
}

.phase-item.done {
  background: rgba(52, 211, 153, 0.08);
  border-color: rgba(52, 211, 153, 0.25);
}

.phase-item.failed {
  background: rgba(251, 113, 133, 0.12);
  border-color: rgba(251, 113, 133, 0.35);
}

.phase-badge {
  width: 28px;
  height: 28px;
  border-radius: 999px;
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 700;
  background: rgba(255, 255, 255, 0.06);
  color: var(--text-secondary);
  flex-shrink: 0;
}

.phase-item.active .phase-badge {
  background: linear-gradient(135deg, #4285f4, #6366f1);
  color: #fff;
}

.phase-item.done .phase-badge {
  background: rgba(52, 211, 153, 0.22);
  color: var(--accent-emerald);
}

.phase-item.failed .phase-badge {
  background: rgba(251, 113, 133, 0.25);
  color: var(--accent-rose);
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
