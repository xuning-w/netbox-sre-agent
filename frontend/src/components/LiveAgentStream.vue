<script setup lang="ts">
import { computed } from "vue";
import { Cpu, FileText, Wrench } from "lucide-vue-next";
import type { RunResultPayload, TraceEvent } from "../api/client";
import { phaseLabel, riskLabel, toolLabel } from "../utils/labels";
import MarkdownView from "./MarkdownView.vue";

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
          <span>实时工具调用轨迹</span>
        </div>
        <h2>AI 思考与工具调用实时轨迹</h2>
      </div>
      <div v-if="result" class="result-meta">
        <span class="meta-pill">
          {{ result.steps }} 步推理 · {{ result.tool_calls_count }} 次工具调用 · {{ result.total_tokens }} Tokens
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
          <span class="step-pill">第 {{ ev.step }} 步</span>
          <span class="phase-pill">{{ phaseLabel(ev.phase) }}</span>
          <span class="tool-name">
            <Wrench :size="12" />
            {{ toolLabel(String(ev.data.tool || "")) }}
          </span>
          <span v-if="ev.data.risk" class="risk-pill">{{ riskLabel(String(ev.data.risk)) }}</span>
          <span v-if="ev.event_type === 'tool_result'" class="outcome-pill">
            {{ ev.data.ok ? "成功" : ev.data.blocked ? "已拦截" : "失败" }}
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
          {{ result.success ? "已恢复 · 全栈健康" : phaseLabel(result.final_phase) }}
        </span>
      </div>
      <MarkdownView :source="result.final_summary" />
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
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent-blue);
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
  background: #eff6ff;
  border: 1px solid rgba(37, 99, 235, 0.14);
  color: #1e40af;
}

.empty-state {
  padding: 28px 18px;
  border-radius: 16px;
  border: 1px dashed rgba(37, 99, 235, 0.24);
  background: #f8fbff;
  color: var(--text-secondary);
  font-size: 13px;
  text-align: center;
}

.err-banner {
  padding: 12px;
  border-radius: 12px;
  background: #fff1f2;
  border: 1px solid rgba(225, 29, 72, 0.3);
  color: #9f1239;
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
  background: #f8fbff;
  border: 1px solid rgba(37, 99, 235, 0.1);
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
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #334155;
}

.phase-pill {
  background: #dbeafe;
  color: #1d4ed8;
}

.tool-name {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-primary);
}

.res-ok .outcome-pill {
  background: #d1fae5;
  color: #047857;
}

.res-err .outcome-pill {
  background: #ffe4e6;
  color: #be123c;
}

.payload {
  margin-top: 7px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.payload summary {
  cursor: pointer;
  user-select: none;
  font-weight: 500;
}

.payload pre {
  margin: 8px 0 0;
  padding: 10px;
  border-radius: 10px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.12);
  color: #1e293b;
  font-size: 11px;
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
}

.summary-box {
  padding: 16px;
  border-radius: 16px;
  background: #ecfdf5;
  border: 1px solid rgba(5, 150, 105, 0.28);
}

.summary-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
  color: #064e3b;
}

.outcome-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
}

.outcome-badge.ok {
  background: #d1fae5;
  color: #047857;
}

.outcome-badge.fail {
  background: #ffe4e6;
  color: #be123c;
}

.summary-text {
  margin: 0;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  color: #0f172a;
  white-space: pre-wrap;
}
</style>
