export const PHASE_LABELS: Record<string, string> = {
  IDLE: "待命",
  DETECT: "发现异常",
  DIAGNOSE: "排查找根因",
  PROPOSE: "提交方案",
  REMEDIATE: "安全处置",
  VERIFY: "复测确认",
  COMPLETED: "已恢复",
  FAILED: "未恢复",
};

export const TOOL_LABELS: Record<string, string> = {
  list_services: "查看容器状态",
  get_service_logs: "查看容器日志",
  inspect_service: "查看容器详情",
  read_project_file: "读取脱敏文件",
  probe_http_health: "网页健康探活",
  inspect_compose_topology: "分析拓扑依赖",
  audit_netbox_config: "跨文件配置体检",
  fetch_upstream_netbox_info: "查询上游版本",
  propose_remediation: "提交修复提案",
  sync_env_secret: "零明文同步密钥",
  patch_env_file: "修改环境配置",
  patch_compose_override: "修改编排配置",
  restart_service: "重建重启容器",
  rollback_change: "回滚配置快照",
};

export const RISK_LABELS: Record<string, string> = {
  READ_ONLY: "只读",
  LOW_RISK_MUTATION: "低危变更",
  HIGH_RISK_MUTATION: "高危变更",
};

export const SEVERITY_LABELS: Record<string, string> = {
  CRITICAL: "严重",
  HIGH: "高危",
  MEDIUM: "中危",
  LOW: "低危",
};

export function phaseLabel(phase: string): string {
  return PHASE_LABELS[phase] || phase;
}

export function toolLabel(tool: string): string {
  return TOOL_LABELS[tool] ? `${TOOL_LABELS[tool]} (${tool})` : tool;
}

export function riskLabel(risk: string): string {
  return RISK_LABELS[risk] || risk;
}

export function severityLabel(severity: string): string {
  return SEVERITY_LABELS[severity.toUpperCase()] || severity;
}

export function serviceStateLabel(state: string, health: string): string {
  if (state === "running" && health === "healthy") return "运行中 · 健康";
  if (state === "restarting") return "重启中 · 异常";
  if (state === "created") return "已创建 · 依赖阻塞";
  if (state === "running") return `运行中 · ${health}`;
  return `${state} · ${health}`;
}
