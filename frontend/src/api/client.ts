export type WorkflowPhase =
  | "DETECT"
  | "DIAGNOSE"
  | "PROPOSE"
  | "REMEDIATE"
  | "VERIFY"
  | "COMPLETED"
  | "FAILED";

export interface ServiceStatus {
  name: string;
  state: string;
  health: string;
  image: string;
  ports: string[];
  restart_count: number;
  depends_on: string[];
  message: string;
}

export interface HttpProbeResult {
  url: string;
  ok: boolean;
  status_code: number | null;
  latency_ms: number;
  error: string | null;
  body_snippet: string;
}

export interface AuditFinding {
  id: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  category: string;
  file: string;
  key: string | null;
  summary: string;
  evidence: string;
  recommendation: string;
}

export interface BackupEntry {
  backup_id: string;
  relative_path: string;
  reason: string;
  created_at: string;
  rolled_back: boolean;
}

export interface StackState {
  runtime: string;
  workspace_dir: string;
  all_healthy: boolean;
  services: ServiceStatus[];
  http_probe: HttpProbeResult;
  audit_findings: AuditFinding[];
  topology: {
    granian_port: number;
    services: Record<string, unknown>;
  };
  backups: BackupEntry[];
}

export interface ScenarioInfo {
  name: string;
  title: string;
  severity: string;
  description: string;
  default_goal: string;
}

export interface HealthInfo {
  ok: boolean;
  workspace_dir: string;
  workspace_ready: boolean;
  providers: Record<string, boolean>;
  detected_llm: { provider: string; model: string } | null;
  llm_error: string | null;
  frontend_built: boolean;
  demo_mode: boolean;
  rate_limit_per_hour: number;
}

export interface TraceEvent {
  timestamp: string;
  step: number;
  phase: WorkflowPhase;
  event_type: string;
  data: Record<string, unknown>;
}

export interface HitlRequest {
  approval_id: string;
  tool: string;
  risk: string;
  arguments: Record<string, unknown>;
}

export interface RunResultPayload {
  run_id: string;
  scenario: string | null;
  runtime: string;
  provider: string;
  model: string;
  goal: string;
  success: boolean;
  final_phase: WorkflowPhase;
  steps: number;
  total_tokens: number;
  tool_calls_count: number;
  actions_taken: Array<Record<string, unknown>>;
  final_summary: string;
  trace_path: string;
  postmortem_path: string;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    try {
      const parsed = JSON.parse(text) as { detail?: string };
      if (parsed.detail) {
        throw new Error(parsed.detail);
      }
    } catch (e) {
      if (e instanceof Error && e.message && !e.message.startsWith("Unexpected")) {
        throw e;
      }
    }
    throw new Error(text || `HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const api = {
  getHealth: () => requestJson<HealthInfo>("/api/health"),
  getState: (runtime = "sandbox") =>
    requestJson<StackState>(`/api/state?runtime=${encodeURIComponent(runtime)}`),
  getScenarios: () => requestJson<ScenarioInfo[]>("/api/scenarios"),
  injectScenario: (name: string, runtime = "sandbox") =>
    requestJson<{ injected: string; title: string; state: StackState }>(
      `/api/scenarios/${encodeURIComponent(name)}/inject?runtime=${encodeURIComponent(runtime)}`,
      { method: "POST" }
    ),
  resetWorkspace: (runtime = "sandbox") =>
    requestJson<{ reset: boolean; state: StackState }>(
      `/api/workspace/reset?runtime=${encodeURIComponent(runtime)}`,
      { method: "POST" }
    ),
  getServiceLogs: (service: string, runtime = "sandbox", tail = 80) =>
    requestJson<{ service: string; logs: string }>(
      `/api/services/${encodeURIComponent(service)}/logs?runtime=${encodeURIComponent(runtime)}&tail=${tail}`
    ),
  readFile: (path: string) =>
    requestJson<{ path: string; redacted: boolean; content: string }>(
      `/api/files?path=${encodeURIComponent(path)}`
    ),
  startRun: (payload: {
    scenario?: string | null;
    goal?: string;
    runtime: string;
    engine: "live" | "simulated";
    auto_approve: boolean;
    dry_run: boolean;
    max_steps?: number;
  }) =>
    requestJson<{ session_id: string }>("/api/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  approveTool: (sessionId: string, approvalId: string, approved: boolean) =>
    requestJson<{ ok: boolean }>(`/api/runs/${sessionId}/approve/${approvalId}`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    }),
  cancelRun: (sessionId: string) =>
    requestJson<{ ok: boolean; session_id: string }>(`/api/runs/${sessionId}/cancel`, {
      method: "POST",
    }),
  getPostmortem: (runId: string) =>
    requestJson<{ run_id: string; markdown: string }>(
      `/api/runs/${encodeURIComponent(runId)}/postmortem`
    ),
};
