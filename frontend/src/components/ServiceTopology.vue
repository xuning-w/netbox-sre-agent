<script setup lang="ts">
import { ref } from "vue";
import { Activity, Globe, RefreshCw, Terminal, X } from "lucide-vue-next";
import { api, type HttpProbeResult, type ServiceStatus } from "../api/client";
import { serviceStateLabel } from "../utils/labels";

const props = defineProps<{
  services: ServiceStatus[];
  httpProbe: HttpProbeResult | null;
  runtime: string;
  loading: boolean;
}>();

const emit = defineEmits<{
  refresh: [];
}>();

const logModalService = ref<string | null>(null);
const logContent = ref("");
const logLoading = ref(false);

async function openLogs(serviceName: string) {
  logModalService.value = serviceName;
  logLoading.value = true;
  try {
    const res = await api.getServiceLogs(serviceName, props.runtime);
    logContent.value = res.logs || "(empty)";
  } catch (err) {
    logContent.value = String(err);
  } finally {
    logLoading.value = false;
  }
}
</script>

<template>
  <section class="glass-card panel">
    <div class="panel-header">
      <div>
        <div class="eyebrow">
          <Activity :size="14" />
          <span>NETBOX-DOCKER 容器集群拓扑</span>
        </div>
        <h2>容器集群实时状态</h2>
      </div>
      <div class="header-actions">
        <div
          v-if="httpProbe"
          class="http-pill"
          :class="httpProbe.ok ? 'http-ok' : 'http-fail'"
        >
          <Globe :size="14" />
          <span class="mono">{{ httpProbe.url }}</span>
          <strong>{{ httpProbe.ok ? `${httpProbe.status_code} 正常` : "外部不可达" }}</strong>
        </div>
        <button class="pill-btn" :disabled="loading" @click="emit('refresh')">
          <RefreshCw :size="14" :class="{ spin: loading }" />
          <span>刷新</span>
        </button>
      </div>
    </div>

    <div v-if="httpProbe && !httpProbe.ok && httpProbe.error" class="probe-error mono">
      {{ httpProbe.error }}
    </div>

    <div class="svc-grid">
      <article
        v-for="svc in services"
        :key="svc.name"
        class="svc-card glass-card-interactive"
        :class="svc.state === 'running' && svc.health !== 'unhealthy' ? 'svc-healthy' : 'svc-down'"
      >
        <div class="svc-top">
          <div class="svc-name-wrap">
            <span
              class="status-dot"
              :class="svc.state === 'running' && svc.health !== 'unhealthy' ? 'healthy' : 'unhealthy'"
            />
            <span class="svc-name">{{ svc.name }}</span>
          </div>
          <span class="state-chip">{{ serviceStateLabel(svc.state, svc.health) }}</span>
        </div>

        <div class="svc-image mono">{{ svc.image }}</div>

        <div class="svc-msg">{{ svc.message }}</div>

        <div class="svc-footer">
          <div class="tags">
            <span v-for="p in svc.ports" :key="p" class="tag mono">{{ p }}</span>
            <span v-if="svc.depends_on.length" class="tag mono">
              依赖: {{ svc.depends_on.join(", ") }}
            </span>
          </div>
          <button class="log-btn" @click="openLogs(svc.name)">
            <Terminal :size="13" />
            <span>日志</span>
          </button>
        </div>
      </article>
    </div>

    <!-- Service Log Drawer Modal -->
    <div v-if="logModalService" class="modal-backdrop" @click.self="logModalService = null">
      <div class="glass-card log-modal">
        <div class="log-modal-header">
          <div class="mono">
            容器日志 :: <strong>{{ logModalService }}</strong>
          </div>
          <button class="pill-btn" @click="logModalService = null">
            <X :size="14" />
            <span>关闭</span>
          </button>
        </div>
        <pre class="log-pre mono">{{ logLoading ? "Loading..." : logContent }}</pre>
      </div>
    </div>
  </section>
</template>

<style scoped>
.panel {
  padding: 22px;
}

.panel-header {
  display: flex;
  flex-wrap: wrap;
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
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent-blue);
}

h2 {
  margin: 4px 0 0;
  font-size: 18px;
  font-weight: 700;
}

.header-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.http-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 12px;
  border: 1px solid;
}

.http-ok {
  background: #ecfdf5;
  border-color: rgba(5, 150, 105, 0.32);
  color: #047857;
}

.http-fail {
  background: #fff1f2;
  border-color: rgba(225, 29, 72, 0.35);
  color: #be123c;
}

.probe-error {
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 12px;
  background: #fff1f2;
  border: 1px solid rgba(225, 29, 72, 0.25);
  font-size: 12px;
  color: #9f1239;
}

.svc-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 14px;
}

.svc-card {
  padding: 15px 16px;
  border-radius: 16px;
  background: #f8fbff;
  border: 1px solid rgba(37, 99, 235, 0.12);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.svc-down {
  border-color: rgba(225, 29, 72, 0.35);
  background: #fff5f6;
}

.svc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.svc-name-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}

.svc-name {
  font-weight: 700;
  font-size: 14px;
  color: var(--text-primary);
}

.state-chip {
  font-size: 11px;
  padding: 3px 8px;
  border-radius: 999px;
  background: #e8f0fe;
  color: #1e40af;
}

.svc-down .state-chip {
  background: #ffe4e6;
  color: #be123c;
}

.svc-image {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.svc-msg {
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.45;
  min-height: 34px;
}

.svc-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  padding-top: 6px;
  border-top: 1px solid rgba(15, 23, 42, 0.06);
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.tag {
  font-size: 10px;
  padding: 2px 7px;
  border-radius: 6px;
  background: #eff6ff;
  color: #1d4ed8;
  border: 1px solid rgba(37, 99, 235, 0.14);
}

.log-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
  flex-shrink: 0;
  border: 1px solid rgba(37, 99, 235, 0.2);
  background: #ffffff;
  color: #1d4ed8;
  font-size: 11px;
  font-weight: 600;
  padding: 4px 9px;
  border-radius: 999px;
  cursor: pointer;
}

.log-btn:hover {
  background: #eff6ff;
  border-color: var(--border-glow);
}

.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(15, 23, 42, 0.35);
  backdrop-filter: blur(8px);
  display: grid;
  place-items: center;
  padding: 20px;
}

.log-modal {
  width: min(760px, 96vw);
  padding: 20px;
  background: #ffffff;
}

.log-modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  color: var(--text-primary);
}

.log-pre {
  margin: 0;
  max-height: 55vh;
  overflow: auto;
  padding: 14px;
  border-radius: 12px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.14);
  font-size: 12px;
  line-height: 1.55;
  color: #0f172a;
  white-space: pre-wrap;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
