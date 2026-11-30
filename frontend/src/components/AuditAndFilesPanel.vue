<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { FileCode2, Lock, ShieldCheck } from "lucide-vue-next";
import { api, type AuditFinding, type BackupEntry } from "../api/client";
import { severityLabel } from "../utils/labels";

const props = defineProps<{
  findings: AuditFinding[];
  backups: BackupEntry[];
  refreshTick: number;
}>();

const activeTab = ref<"audit" | "files" | "backups">("audit");
const selectedFile = ref("env/netbox.env");
const fileContent = ref("");
const fileRedacted = ref(true);
const fileLoading = ref(false);

const FILE_OPTIONS = [
  "env/netbox.env",
  "env/postgres.env",
  "env/redis.env",
  "env/redis-cache.env",
  "docker-compose.override.yml",
  "docker/launch-netbox.sh",
  "docker/health.sh",
];

async function loadFile(path: string) {
  selectedFile.value = path;
  fileLoading.value = true;
  try {
    const res = await api.readFile(path);
    fileContent.value = res.content;
    fileRedacted.value = res.redacted;
  } catch (err) {
    fileContent.value = String(err);
  } finally {
    fileLoading.value = false;
  }
}

onMounted(() => loadFile(selectedFile.value));
watch(
  () => props.refreshTick,
  () => {
    if (activeTab.value === "files") {
      loadFile(selectedFile.value);
    }
  }
);
</script>

<template>
  <section class="glass-card panel">
    <div class="panel-header">
      <div>
        <div class="eyebrow">
          <ShieldCheck :size="14" />
          <span>零泄密配置体检与文件视图</span>
        </div>
        <h2>配置体检与脱敏文件视图</h2>
      </div>
      <div class="tabs">
        <button
          :class="{ active: activeTab === 'audit' }"
          @click="activeTab = 'audit'"
        >
          体检告警 ({{ findings.length }})
        </button>
        <button
          :class="{ active: activeTab === 'files' }"
          @click="activeTab = 'files'; loadFile(selectedFile)"
        >
          配置文件
        </button>
        <button
          :class="{ active: activeTab === 'backups' }"
          @click="activeTab = 'backups'"
        >
          回滚备份 ({{ backups.length }})
        </button>
      </div>
    </div>

    <!-- Tab 1: Audit Findings -->
    <div v-if="activeTab === 'audit'" class="tab-body">
      <div v-if="!findings.length" class="all-clean">
        全部检查项通过，未发现任何配置隐患。
      </div>
      <div v-else class="findings-list">
        <div v-for="f in findings" :key="f.id" class="finding-card">
          <div class="finding-head">
            <span class="sev" :class="f.severity.toLowerCase()">{{ severityLabel(f.severity) }}</span>
            <span class="fid mono">{{ f.id }}</span>
            <span class="ffile mono">{{ f.file }}</span>
          </div>
          <div class="fsum">{{ f.summary }}</div>
          <div class="fevid mono">{{ f.evidence }}</div>
        </div>
      </div>
    </div>

    <!-- Tab 2: Redacted File Viewer -->
    <div v-if="activeTab === 'files'" class="tab-body">
      <div class="file-pills">
        <button
          v-for="fp in FILE_OPTIONS"
          :key="fp"
          class="fpill mono"
          :class="{ active: selectedFile === fp }"
          @click="loadFile(fp)"
        >
          <FileCode2 :size="12" />
          {{ fp }}
        </button>
      </div>
      <div v-if="fileRedacted" class="redact-note">
        <Lock :size="12" />
        <span>安全脱敏已开启：明文密码已被替换为 SHA-256 指纹，绝不泄露给前端或大模型</span>
      </div>
      <pre class="file-pre mono">{{ fileLoading ? "Loading..." : fileContent }}</pre>
    </div>

    <!-- Tab 3: Backups -->
    <div v-if="activeTab === 'backups'" class="tab-body">
      <div v-if="!backups.length" class="all-clean">
        当前工作区尚未产生文件修改备份。每次 AI 改配置前会自动生成快照。
      </div>
      <div v-else class="findings-list">
        <div v-for="b in backups" :key="b.backup_id" class="finding-card">
          <div class="finding-head">
            <span class="fid mono">{{ b.backup_id }}</span>
            <span class="ffile mono">{{ b.relative_path }}</span>
          </div>
          <div class="fsum">{{ b.reason }}</div>
        </div>
      </div>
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
  color: var(--accent-emerald);
}

h2 {
  margin: 4px 0 0;
  font-size: 18px;
  font-weight: 700;
}

.tabs {
  display: inline-flex;
  padding: 3px;
  border-radius: 999px;
  background: #eef4ff;
  border: 1px solid rgba(37, 99, 235, 0.14);
}

.tabs button {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 600;
  padding: 6px 13px;
  border-radius: 999px;
  cursor: pointer;
}

.tabs button.active {
  background: #1a73e8;
  color: #ffffff;
  box-shadow: 0 2px 8px rgba(26, 115, 232, 0.25);
}

.all-clean {
  padding: 20px;
  border-radius: 14px;
  background: #ecfdf5;
  border: 1px solid rgba(5, 150, 105, 0.28);
  color: #047857;
  font-size: 13px;
  font-weight: 500;
  text-align: center;
}

.findings-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 390px;
  overflow-y: auto;
}

.finding-card {
  padding: 12px 14px;
  border-radius: 14px;
  background: #f8fbff;
  border: 1px solid rgba(37, 99, 235, 0.12);
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.finding-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.sev {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
}

.sev.critical {
  background: #ffe4e6;
  color: #be123c;
}

.sev.high {
  background: #fef3c7;
  color: #b45309;
}

.sev.medium {
  background: #e0f2fe;
  color: #0369a1;
}

.sev.low {
  background: #e2e8f0;
  color: #475569;
}

.fid {
  font-size: 12px;
  font-weight: 700;
  color: var(--text-primary);
}

.ffile {
  font-size: 11px;
  font-weight: 600;
  color: #1d4ed8;
}

.fsum {
  font-size: 12.5px;
  color: var(--text-secondary);
}

.fevid {
  font-size: 11px;
  color: var(--text-muted);
}

.file-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}

.fpill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 500;
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid rgba(37, 99, 235, 0.14);
  background: #f8fbff;
  color: var(--text-secondary);
  cursor: pointer;
}

.fpill.active {
  border-color: #1a73e8;
  color: #ffffff;
  background: #1a73e8;
}

.redact-note {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  font-weight: 600;
  color: #047857;
  margin-bottom: 8px;
}

.file-pre {
  margin: 0;
  padding: 14px;
  border-radius: 14px;
  background: #f1f5fb;
  border: 1px solid rgba(37, 99, 235, 0.14);
  max-height: 320px;
  overflow: auto;
  font-size: 11.5px;
  line-height: 1.55;
  color: #0f172a;
}
</style>
