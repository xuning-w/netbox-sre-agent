<script setup lang="ts">
import { onMounted, ref } from "vue";
import { Sparkles } from "lucide-vue-next";
import {
  api,
  type HealthInfo,
  type HitlRequest,
  type RunResultPayload,
  type ScenarioInfo,
  type StackState,
  type TraceEvent,
  type WorkflowPhase,
} from "./api/client";
import AntigravityCanvas from "./components/AntigravityCanvas.vue";
import ApprovalModal from "./components/ApprovalModal.vue";
import AuditAndFilesPanel from "./components/AuditAndFilesPanel.vue";
import LiveAgentStream from "./components/LiveAgentStream.vue";
import PhaseStepper from "./components/PhaseStepper.vue";
import PostmortemDrawer from "./components/PostmortemDrawer.vue";
import ScenarioDeck from "./components/ScenarioDeck.vue";
import ServiceTopology from "./components/ServiceTopology.vue";

const health = ref<HealthInfo | null>(null);
const stack = ref<StackState | null>(null);
const scenarios = ref<ScenarioInfo[]>([]);
const selectedScenario = ref<string | null>("db-auth-drift");
const customGoal = ref("");
const runtime = ref("sandbox");
const engine = ref<"live" | "simulated">("live");
const safetyMode = ref<"hitl" | "auto" | "dry-run">("hitl");

const loadingState = ref(false);
const running = ref(false);
const phase = ref<WorkflowPhase | "IDLE">("IDLE");
const events = ref<TraceEvent[]>([]);
const runResult = ref<RunResultPayload | null>(null);
const errorMsg = ref("");
const refreshTick = ref(0);

const currentSessionId = ref<string | null>(null);
const pendingApproval = ref<HitlRequest | null>(null);

const postmortemOpen = ref(false);
const postmortemRunId = ref("");
const postmortemMarkdown = ref("");
const postmortemLoading = ref(false);

let activeStream: EventSource | null = null;

async function refreshAll() {
  loadingState.value = true;
  try {
    const [h, s, sc] = await Promise.all([
      api.getHealth(),
      api.getState(runtime.value),
      api.getScenarios(),
    ]);
    health.value = h;
    if (!h.detected_llm) {
      engine.value = "simulated";
    }
    stack.value = s;
    scenarios.value = sc;
    refreshTick.value++;
  } catch (err) {
    errorMsg.value = String(err);
  } finally {
    loadingState.value = false;
  }
}

async function handleInject(name: string) {
  selectedScenario.value = name;
  loadingState.value = true;
  errorMsg.value = "";
  try {
    const res = await api.injectScenario(name, runtime.value);
    stack.value = res.state;
    refreshTick.value++;
  } catch (err) {
    errorMsg.value = String(err);
  } finally {
    loadingState.value = false;
  }
}

async function handleReset() {
  loadingState.value = true;
  errorMsg.value = "";
  try {
    const res = await api.resetWorkspace(runtime.value);
    stack.value = res.state;
    phase.value = "IDLE";
    events.value = [];
    runResult.value = null;
    refreshTick.value++;
  } catch (err) {
    errorMsg.value = String(err);
  } finally {
    loadingState.value = false;
  }
}

async function handleLaunch() {
  if (activeStream) {
    activeStream.close();
    activeStream = null;
  }
  running.value = true;
  phase.value = "DETECT";
  events.value = [];
  runResult.value = null;
  errorMsg.value = "";
  pendingApproval.value = null;

  try {
    const { session_id } = await api.startRun({
      scenario: selectedScenario.value,
      goal: customGoal.value,
      runtime: runtime.value,
      engine: engine.value,
      auto_approve: safetyMode.value === "auto",
      dry_run: safetyMode.value === "dry-run",
    });
    currentSessionId.value = session_id;

    const es = new EventSource(`/api/runs/${session_id}/stream`);
    activeStream = es;

    es.addEventListener("state_update", (ev: MessageEvent) => {
      stack.value = JSON.parse(ev.data) as StackState;
      refreshTick.value++;
    });

    es.addEventListener("trace_event", (ev: MessageEvent) => {
      const parsed = JSON.parse(ev.data) as TraceEvent;
      events.value.push(parsed);
      phase.value = parsed.phase;
    });

    es.addEventListener("hitl_request", (ev: MessageEvent) => {
      pendingApproval.value = JSON.parse(ev.data) as HitlRequest;
    });

    es.addEventListener("hitl_resolved", () => {
      pendingApproval.value = null;
    });

    es.addEventListener("done", (ev: MessageEvent) => {
      const payload = JSON.parse(ev.data) as RunResultPayload;
      runResult.value = payload;
      phase.value = payload.final_phase;
      running.value = false;
      pendingApproval.value = null;
      es.close();
    });

    es.addEventListener("error", (ev: MessageEvent) => {
      if (ev.data) {
        const parsed = JSON.parse(ev.data) as { message?: string };
        errorMsg.value = parsed.message || "Agent run failed.";
      }
      running.value = false;
      pendingApproval.value = null;
      es.close();
    });

    es.onerror = () => {
      if (running.value) {
        running.value = false;
      }
      es.close();
    };
  } catch (err) {
    errorMsg.value = String(err);
    running.value = false;
  }
}

async function handleApprovalDecision(approved: boolean) {
  if (!currentSessionId.value || !pendingApproval.value) return;
  const req = pendingApproval.value;
  pendingApproval.value = null;
  try {
    await api.approveTool(currentSessionId.value, req.approval_id, approved);
  } catch (err) {
    errorMsg.value = String(err);
  }
}

async function handleCancel() {
  if (activeStream) {
    activeStream.close();
    activeStream = null;
  }
  pendingApproval.value = null;
  running.value = false;
  if (currentSessionId.value) {
    try {
      await api.cancelRun(currentSessionId.value);
    } catch {
      // Ignore if already finished
    }
  }
}

async function openPostmortem(runId: string) {
  postmortemRunId.value = runId;
  postmortemOpen.value = true;
  postmortemLoading.value = true;
  try {
    const res = await api.getPostmortem(runId);
    postmortemMarkdown.value = res.markdown;
  } catch (err) {
    postmortemMarkdown.value = String(err);
  } finally {
    postmortemLoading.value = false;
  }
}

onMounted(refreshAll);
</script>

<template>
  <div class="nebula-backdrop" />
  <AntigravityCanvas />

  <main class="shell">
    <!-- Hero Header -->
    <header class="hero">
      <div class="hero-left">
        <div class="brand-pill animate-float">
          <Sparkles :size="13" />
          <span>Autonomous Tool-Calling SRE Agent</span>
          <span v-if="health?.demo_mode" class="demo-tag mono">ONLINE DEMO</span>
        </div>
        <h1 class="gradient-text">NetBox Docker SRE Console</h1>
        <p class="subtitle">
          面向 <code class="mono">netbox-community/netbox-docker</code> 的闭环 AI 运维控制台：自动发现异常、脱敏查日志、先提方案再动手、支持人工审批与一键回滚。
        </p>
      </div>

      <div class="hero-pills">
        <div class="info-pill glass-card">
          <span class="label">LLM Engine</span>
          <strong class="mono">
            {{
              engine === "simulated"
                ? "simulated / demo-sre-engine"
                : health?.detected_llm
                  ? `${health.detected_llm.provider} / ${health.detected_llm.model}`
                  : "未配置 Key"
            }}
          </strong>
        </div>
        <div class="info-pill glass-card">
          <span class="label">Stack Health</span>
          <strong :style="{ color: stack?.all_healthy ? 'var(--accent-emerald)' : 'var(--accent-rose)' }">
            {{ stack ? (stack.all_healthy ? "5 / 5 HEALTHY" : "DEGRADED") : "..." }}
          </strong>
        </div>
      </div>
    </header>

    <!-- 5-Phase Live Stepper -->
    <PhaseStepper :phase="phase" :running="running" />

    <!-- Topology -->
    <ServiceTopology
      :services="stack?.services || []"
      :http-probe="stack?.http_probe || null"
      :runtime="runtime"
      :loading="loadingState"
      @refresh="refreshAll"
    />

    <!-- Scenario Control Deck -->
    <ScenarioDeck
      :scenarios="scenarios"
      :selected-scenario="selectedScenario"
      :custom-goal="customGoal"
      :runtime="runtime"
      :engine="engine"
      :demo-mode="Boolean(health?.demo_mode)"
      :has-live-key="Boolean(health?.detected_llm)"
      :safety-mode="safetyMode"
      :running="running"
      @update:selected-scenario="selectedScenario = $event"
      @update:custom-goal="customGoal = $event"
      @update:runtime="runtime = $event; refreshAll()"
      @update:engine="engine = $event"
      @update:safety-mode="safetyMode = $event"
      @inject="handleInject"
      @reset="handleReset"
      @launch="handleLaunch"
      @cancel="handleCancel"
    />

    <!-- Two-Column Workspace: Live Stream + Audit/Files -->
    <div class="split-grid">
      <LiveAgentStream
        :events="events"
        :running="running"
        :result="runResult"
        :error-msg="errorMsg"
        @open-postmortem="openPostmortem"
      />
      <AuditAndFilesPanel
        :findings="stack?.audit_findings || []"
        :backups="stack?.backups || []"
        :refresh-tick="refreshTick"
      />
    </div>
  </main>

  <ApprovalModal :request="pendingApproval" @decide="handleApprovalDecision" />
  <PostmortemDrawer
    :open="postmortemOpen"
    :run-id="postmortemRunId"
    :markdown="postmortemMarkdown"
    :loading="postmortemLoading"
    @close="postmortemOpen = false"
  />
</template>

<style scoped>
.shell {
  position: relative;
  z-index: 1;
  width: min(1320px, 94vw);
  margin: 0 auto;
  padding: 34px 0 64px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  padding: 6px 4px 10px;
}

.brand-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 14px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  background: #eff6ff;
  border: 1px solid rgba(37, 99, 235, 0.25);
  color: #1d4ed8;
  margin-bottom: 12px;
}

.demo-tag {
  font-size: 10px;
  padding: 2px 7px;
  border-radius: 999px;
  background: #ecfdf5;
  border: 1px solid rgba(5, 150, 105, 0.28);
  color: #047857;
}

h1 {
  margin: 0;
  font-size: clamp(28px, 4vw, 42px);
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.12;
}

.subtitle {
  margin: 10px 0 0;
  max-width: 720px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--text-secondary);
}

.hero-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.info-pill {
  padding: 12px 18px;
  border-radius: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.info-pill .label {
  font-size: 10.5px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--text-muted);
}

.info-pill strong {
  font-size: 13px;
}

.split-grid {
  display: grid;
  grid-template-columns: 1.15fr 0.85fr;
  gap: 20px;
  align-items: start;
}

@media (max-width: 1040px) {
  .split-grid {
    grid-template-columns: 1fr;
  }
}
</style>
