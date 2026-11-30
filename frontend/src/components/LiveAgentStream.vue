<script setup lang="ts">
import { computed } from "vue";
import { Cpu, FileText, Wrench } from "lucide-vue-next";
import type { RunResultPayload, TraceEvent } from "../api/client";

const props = defineProps<{
  events: TraceEvent[];
  running: boolean;
  result: RunResultPayload | null;
  errorMsg: string;
}>();

const emit = defineEmits<{
  openPostmortem: [runId: string];
}>();

const timelineItems = computed(() =>
  props.events.filter((e) => e.event_type === "tool_call" || e.event_type === "tool_result")
);

function prettyPayload(raw: unknown): string {
  if (typeof raw === "string") {
    try {
      return JSON.stringify(JSON.parse(raw), null, 2);
    } catch {
      return raw;
    }
  }
  return JSON.stringify(raw, null, 2);
}
</script>

<template>
  <section class="glass-card panel">
    <div class="panel-header">
      <div>
        <div class="eyebrow">
          <Cpu :size="14" />
          <span>LIVE TOOL CALLING STREAM</span>
        </div>
        <h2>AI 思考与工具调用实时轨迹</h2>
      </div>
      <div v-if="result" class="result-meta">
        <span class="meta-pill mono">
          {{ result.steps }} steps · {{ result.tool_calls_count }} calls · {{ result.total_tokens }} tokens
        </span>
        <button class="pill-btn pill-btn-success" @click="emit('openPostmortem', result.run_id)">
          <FileText :size="14" />
          <span>查看复盘报告</span>
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="err-banner mono">{{ errorMsg }}</div>

    <div v-if="!timelineItems.length && !running" class="empty-state">
      选择上方故障场景或输入指令，点击「启动 AI 闭环排障」，即可实时看到大模型每次调用的工具、参数、脱敏返回值与验证结果。
    </div>

    <div class="timeline">
      <div
        v-for="(ev, idx) in timelineItems"
        :key="idx"
        class="tl-item"
        :class="ev.event_type === 'tool_result' ? (ev.data.ok ? 'res-ok' : 'res-err') : 'call'"
      >
        <div class="tl-head">
          <span class="step-pill mono">Step {{ ev.step }}</span>
          <span class="phase-pill mono">{{ ev.phase }}</span>
          <span class="tool-name mono">
            <Wrench :size="12" />
            {{ ev.data.tool }}
          </span>
          <span v-if="ev.data.risk" class="risk-pill mono">{{ ev.data.risk }}</span>
          <span v-if="ev.event_type === 'tool_result'" class="outcome-pill">
            {{ ev.data.ok ? "OK" : ev.data.blocked ? "BLOCKED" : "ERROR" }}
          </span>
        </div>

        <details v-if="ev.event_type === 'tool_call'" class="payload">
          <summary>调用参数</summary>
          <pre class="mono">{{ prettyPayload(ev.data.arguments) }}</pre>
        </details>
        <details v-else class="payload">
          <summary>工具返回（敏感字段已自动脱敏）</summary>
          <pre class="mono">{{ prettyPayload(ev.data.output) }}</pre>
        </details>
      </div>
    </div>

    <div v-if="result" class="summary-box">
      <div class="summary-head">
        <strong>最终处置总结</strong>
        <span class="outcome-badge" :class="result.success ? 'ok' : 'fail'">
          {{ result.success ? "RESOLVED · 全栈恢复" : result.final_phase }}
        </span>
      </div>
      <pre class="summary-text">{{ result.final_summary }}</pre>
    </div>
  </section>
</template>

<style scoped>
.panel {
  padding: 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--accent-indigo);
}

h2 {
  margin: 4px 0 0;
  font-size: 18px;
  font-weight: 700;
}

.result-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.meta-pill {
  font-size: 11.5px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.05);
  color: var(--text-secondary);
}

.empty-state {
  padding: 28px 18px;
  border-radius: 16px;
  border: 1px dashed rgba(255, 255, 255, 0.12);
  color: var(--text-secondary);
  font-size: 13px;
  text-align: center;
}

.err-banner {
  padding: 12px;
  border-radius: 12px;
  background: rgba(251, 113, 133, 0.14);
  border: 1px solid rgba(251, 113, 133, 0.35);
  color: #fecdd3;
  font-size: 12px;
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 460px;
  overflow-y: auto;
  padding-right: 4px;
}

.tl-item {
  padding: 11px 14px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(255, 255, 255, 0.07);
}

.tl-item.res-ok {
  border-left: 3px solid var(--accent-emerald);
}

.tl-item.res-err {
  border-left: 3px solid var(--accent-rose);
}

.tl-item.call {
  border-left: 3px solid var(--accent-blue);
}

.tl-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.step-pill,
.phase-pill,
.risk-pill,
.outcome-pill {
  font-size: 10.5px;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  color: var(--text-secondary);
}

.phase-pill {
  background: rgba(99, 102, 241, 0.2);
  color: #c7d2fe;
}

.tool-name {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.res-ok .outcome-pill {
  background: rgba(52, 211, 153, 0.16);
  color: #6ee7b7;
}

.res-err .outcome-pill {
  background: rgba(251, 113, 133, 0.18);
  color: #fda4af;
}

.payload {
  margin-top: 7px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.payload summary {
  cursor: pointer;
  user-select: none;
}

.payload pre {
  margin: 8px 0 0;
  padding: 10px;
  border-radius: 10px;
  background: rgba(0, 0, 0, 0.45);
  color: #cbd5e1;
  font-size: 11px;
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
}

.summary-box {
  padding: 16px;
  border-radius: 16px;
  background: rgba(52, 211, 153, 0.06);
  border: 1px solid rgba(52, 211, 153, 0.25);
}

.summary-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.outcome-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
}

.outcome-badge.ok {
  background: rgba(52, 211, 153, 0.2);
  color: #6ee7b7;
}

.outcome-badge.fail {
  background: rgba(251, 113, 133, 0.2);
  color: #fda4af;
}

.summary-text {
  margin: 0;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-primary);
  white-space: pre-wrap;
}
</style>
