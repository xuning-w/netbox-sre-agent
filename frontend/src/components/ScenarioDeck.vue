<script setup lang="ts">
import { Cpu, Flame, Play, RotateCcw, Shield, Sparkles } from "lucide-vue-next";
import type { ScenarioInfo } from "../api/client";

defineProps<{
  scenarios: ScenarioInfo[];
  selectedScenario: string | null;
  customGoal: string;
  runtime: string;
  engine: "live" | "simulated";
  demoMode: boolean;
  hasLiveKey: boolean;
  safetyMode: "hitl" | "auto" | "dry-run";
  running: boolean;
}>();

const emit = defineEmits<{
  "update:selectedScenario": [value: string | null];
  "update:customGoal": [value: string];
  "update:runtime": [value: string];
  "update:engine": [value: "live" | "simulated"];
  "update:safetyMode": [value: "hitl" | "auto" | "dry-run"];
  inject: [name: string];
  reset: [];
  launch: [];
}>();
</script>

<template>
  <section class="glass-card panel">
    <div class="panel-header">
      <div>
        <div class="eyebrow">
          <Sparkles :size="14" />
          <span>SCENARIO & MISSION CONTROL</span>
        </div>
        <h2>故障演练与 AI 调度台</h2>
      </div>
      <button class="pill-btn" :disabled="running" @click="emit('reset')">
        <RotateCcw :size="14" />
        <span>恢复健康基线</span>
      </button>
    </div>

    <!-- Scenarios -->
    <div class="scenario-grid">
      <button
        v-for="sc in scenarios"
        :key="sc.name"
        type="button"
        class="scenario-card"
        :class="{ active: selectedScenario === sc.name }"
        @click="emit('update:selectedScenario', sc.name)"
      >
        <div class="sc-top">
          <span class="sc-name mono">{{ sc.name }}</span>
          <span class="sev-badge" :class="sc.severity.toLowerCase()">{{ sc.severity }}</span>
        </div>
        <div class="sc-title">{{ sc.title }}</div>
        <div class="sc-desc">{{ sc.description }}</div>
        <div class="sc-actions">
          <span
            class="inject-chip"
            @click.stop="emit('inject', sc.name)"
          >
            <Flame :size="12" /> 仅注入故障查看状态
          </span>
        </div>
      </button>
    </div>

    <!-- Controls row -->
    <div class="controls-row">
      <div class="control-group">
        <label><Cpu :size="12" /> AI 推理引擎</label>
        <div class="seg">
          <button
            type="button"
            :disabled="!hasLiveKey"
            :class="{ on: engine === 'live' }"
            @click="emit('update:engine', 'live')"
          >
            真实大模型 (DeepSeek)
          </button>
          <button
            type="button"
            :class="{ on: engine === 'simulated' }"
            @click="emit('update:engine', 'simulated')"
          >
            零成本仿真演示
          </button>
        </div>
      </div>

      <div class="control-group">
        <label>运行环境 <span v-if="demoMode" class="mono">(Demo 锁定沙盒)</span></label>
        <div class="seg">
          <button
            type="button"
            :class="{ on: runtime === 'sandbox' }"
            @click="emit('update:runtime', 'sandbox')"
          >
            Sandbox 沙盒
          </button>
          <button
            type="button"
            :disabled="demoMode"
            :class="{ on: runtime === 'docker' }"
            @click="emit('update:runtime', 'docker')"
          >
            Docker 真实容器
          </button>
        </div>
      </div>

      <div class="control-group">
        <label><Shield :size="12" /> 安全策略</label>
        <div class="seg">
          <button
            type="button"
            :class="{ on: safetyMode === 'hitl' }"
            @click="emit('update:safetyMode', 'hitl')"
          >
            人工审批 (HITL)
          </button>
          <button
            type="button"
            :class="{ on: safetyMode === 'auto' }"
            @click="emit('update:safetyMode', 'auto')"
          >
            全自动修复
          </button>
          <button
            type="button"
            :class="{ on: safetyMode === 'dry-run' }"
            @click="emit('update:safetyMode', 'dry-run')"
          >
            Dry-Run 只读
          </button>
        </div>
      </div>
    </div>

    <div class="goal-row">
      <input
        :value="customGoal"
        type="text"
        class="goal-input"
        placeholder="可选：输入自定义排障/加固指令（留空则自动使用选中场景的默认告警）..."
        @input="emit('update:customGoal', ($event.target as HTMLInputElement).value)"
      />
      <button
        type="button"
        class="pill-btn pill-btn-primary launch-btn"
        :disabled="running || (!selectedScenario && !customGoal.trim())"
        @click="emit('launch')"
      >
        <Play :size="15" />
        <span>{{ running ? "Agent 运行中..." : "启动 AI 闭环排障" }}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.panel {
  padding: 22px;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--accent-blue);
}

h2 {
  margin: 4px 0 0;
  font-size: 18px;
  font-weight: 700;
}

.scenario-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}

.scenario-card {
  text-align: left;
  padding: 14px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(255, 255, 255, 0.07);
  color: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: all 0.35s var(--ease-antigravity);
}

.scenario-card:hover {
  transform: translateY(-2px);
  border-color: rgba(96, 165, 250, 0.35);
  background: rgba(255, 255, 255, 0.045);
}

.scenario-card.active {
  border-color: rgba(96, 165, 250, 0.65);
  background: rgba(66, 133, 244, 0.12);
  box-shadow: 0 0 28px rgba(66, 133, 244, 0.18);
}

.sc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.sc-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--accent-cyan);
}

.sev-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
}

.sev-badge.critical {
  background: rgba(251, 113, 133, 0.18);
  color: #fda4af;
}

.sev-badge.high {
  background: rgba(251, 191, 36, 0.18);
  color: #fde68a;
}

.sev-badge.medium {
  background: rgba(56, 189, 248, 0.18);
  color: #bae6fd;
}

.sc-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.sc-desc {
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--text-secondary);
}

.sc-actions {
  margin-top: auto;
  padding-top: 6px;
}

.inject-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: #fcd34d;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(251, 191, 36, 0.1);
  border: 1px solid rgba(251, 191, 36, 0.25);
}

.inject-chip:hover {
  background: rgba(251, 191, 36, 0.2);
}

.controls-row {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin-bottom: 14px;
}

.control-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.control-group label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
}

.seg {
  display: inline-flex;
  padding: 3px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.08);
}

.seg button {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  padding: 6px 13px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.25s ease;
}

.seg button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.seg button.on {
  background: rgba(99, 102, 241, 0.28);
  color: #fff;
}

.goal-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.goal-input {
  flex: 1;
  min-width: 240px;
  padding: 11px 16px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.1);
  color: var(--text-primary);
  font-size: 13px;
  outline: none;
}

.goal-input:focus {
  border-color: rgba(96, 165, 250, 0.55);
}

.launch-btn {
  padding: 11px 22px;
  font-size: 13.5px;
}
</style>
