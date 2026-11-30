<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { FileCode2, Lock, ShieldCheck } from "lucide-vue-next";
import { api, type AuditFinding, type BackupEntry } from "../api/client";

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
          <span>ZERO-LEAK AUDIT & CONFIG INSPECTOR</span>
        </div>
        <h2>配置体检与脱敏文件视图</h2>
      </div>
      <div class="tabs">
        <button
          :class="{ active: activeTab === 'audit' }"
          @click="activeTab = 'audit'"
        >
          审计项 ({{ findings.length }})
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
        全部检查项通过，无任何配置隐患（0 findings）。
      </div>
      <div v-else class="findings-list">
        <div v-for="f in findings" :key="f.id" class="finding-card">
          <div class="finding-head">
            <span class="sev" :class="f.severity.toLowerCase()">{{ f.severity }}</span>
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
  font-weight: 600;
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
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.08);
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
  background: rgba(66, 133, 244, 0.25);
  color: #fff;
}

.all-clean {
  padding: 20px;
  border-radius: 14px;
  background: rgba(52, 211, 153, 0.07);
  border: 1px solid rgba(52, 211, 153, 0.25);
  color: #a7f3d0;
  font-size: 13px;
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
  background: rgba(255, 255, 255, 0.025);
  border: 1px solid rgba(255, 255, 255, 0.07);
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
  background: rgba(251, 113, 133, 0.2);
  color: #fda4af;
}

.sev.high {
  background: rgba(251, 191, 36, 0.2);
  color: #fde68a;
}

.sev.medium {
  background: rgba(56, 189, 248, 0.2);
  color: #bae6fd;
}

.sev.low {
  background: rgba(148, 163, 184, 0.2);
  color: #cbd5e1;
}

.fid {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.ffile {
  font-size: 11px;
  color: var(--accent-cyan);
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
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.03);
  color: var(--text-secondary);
  cursor: pointer;
}

.fpill.active {
  border-color: rgba(56, 189, 248, 0.5);
  color: #fff;
  background: rgba(56, 189, 248, 0.14);
}

.redact-note {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #6ee7b7;
  margin-bottom: 8px;
}

.file-pre {
  margin: 0;
  padding: 14px;
  border-radius: 14px;
  background: rgba(0, 0, 0, 0.52);
  border: 1px solid rgba(255, 255, 255, 0.08);
  max-height: 320px;
  overflow: auto;
  font-size: 11.5px;
  line-height: 1.55;
  color: #cbd5e1;
}
</style>
