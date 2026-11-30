"""Markdown Incident Postmortem generator."""

from __future__ import annotations

from netbox_sre_agent.models import (
    AuditFinding,
    HttpProbeResult,
    RunResult,
    ServiceStatus,
    TraceEvent,
)


def generate_postmortem_markdown(
    result: RunResult,
    events: list[TraceEvent],
    final_services: list[ServiceStatus],
    final_http: HttpProbeResult,
    final_findings: list[AuditFinding],
    backups: list[dict],
) -> str:
    """Render a clean SRE Incident Postmortem report in Markdown."""
    outcome_text = "已恢复 (RESOLVED)" if result.success else "未完全恢复 / 已拦截 (UNRESOLVED)"
    lines: list[str] = [
        f"# 事故复盘报告：`{result.scenario or '自定义巡检任务'}`",
        "",
        f"- **运行编号 (Run ID)**：`{result.run_id}`",
        f"- **最终状态**：`{outcome_text}`（阶段：`{result.final_phase.value}`）",
        f"- **运行模式**：`{result.runtime}`",
        f"- **推理模型**：`{result.provider}/{result.model}`",
        f"- **推理步数 / 工具调用**：`{result.steps}` 步 / `{result.tool_calls_count}` 次",
        f"- **Token 消耗**：`{result.total_tokens}` 总计（输入 `{result.prompt_tokens}` + 输出 `{result.completion_tokens}`）",
        "",
        "## 1. 告警内容与处置目标",
        "",
        f"> {result.goal}",
        "",
        "## 2. 处理结论摘要",
        "",
        result.final_summary,
        "",
    ]

    if result.proposals:
        lines.extend(["## 3. 根因定位与修复提案", ""])
        for idx, prop in enumerate(result.proposals, start=1):
            lines.extend(
                [
                    f"### 提案 {idx}（风险等级：`{prop.risk_level}`）",
                    f"- **方案摘要**：{prop.summary}",
                    f"- **根因分析**：{prop.root_cause}",
                    f"- **受影响服务**：{', '.join(f'`{s}`' for s in prop.affected_services)}",
                    "- **计划操作**：",
                    *[f"  1. {act}" for act in prop.planned_actions],
                    f"- **回滚预案**：{prop.rollback_plan}",
                    f"- **验证标准**：{prop.verification_plan}",
                    "",
                ]
            )

    lines.extend(["## 4. 已执行的变更与备份快照", ""])
    if result.actions_taken:
        lines.append("| 步数 | 调用工具 | 风险级别 | 执行结果 / 备份 ID |")
        lines.append("|---:|---|---|---|")
        for act in result.actions_taken:
            res = act.get("result", {})
            detail = (
                res.get("backup_id")
                or res.get("status", {}).get("health")
                or ("成功" if res.get("ok") else "失败")
            )
            lines.append(
                f"| {act['step']} | `{act['tool']}` | `{act['risk']}` | `{detail}` |"
            )
        lines.append("")
    else:
        lines.append("_本次运行未执行任何写操作或重启变更。_\n")

    if backups:
        lines.append("### 备份快照列表（可用于一键回滚）")
        for b in backups:
            lines.append(
                f"- `{b['backup_id']}` -> `{b['file']}`（{b.get('reason', '')}）"
            )
        lines.append("")

    lines.extend(["## 5. 工具调用时间线", ""])
    lines.append("| 步数 | 阶段 | 事件 | 详情 |")
    lines.append("|---:|---|---|---|")
    for ev in events:
        if ev.event_type == "tool_call":
            detail = f"`{ev.data.get('tool')}`"
        elif ev.event_type == "tool_result":
            status = "成功" if ev.data.get("ok") else "拦截/失败"
            detail = f"`{ev.data.get('tool')}` -> {status}"
        elif ev.event_type in ("run_started", "run_finished"):
            detail = ev.event_type
        else:
            continue
        lines.append(f"| {ev.step} | `{ev.phase.value}` | `{ev.event_type}` | {detail} |")
    lines.append("")

    lines.extend(["## 6. 处置后验证结果", ""])
    lines.append(
        f"- **网页探活 (`{final_http.url}`)**: `{'200 OK' if final_http.ok else final_http.error}`"
    )
    lines.append("")
    lines.append("| 服务 | 运行状态 | 健康状态 | 端口映射 | 状态说明 |")
    lines.append("|---|---|---|---|---|")
    for s in final_services:
        ports_str = ", ".join(s.ports) if s.ports else "-"
        lines.append(
            f"| `{s.name}` | `{s.state}` | `{s.health}` | `{ports_str}` | {s.message} |"
        )
    lines.append("")

    lines.append("### 剩余配置体检项")
    if final_findings:
        for f in final_findings:
            lines.append(f"- **[{f.severity}] `{f.id}`** (`{f.file}`): {f.summary}")
    else:
        lines.append("- 无剩余告警（0 findings）。")
    lines.append("")
    return "\n".join(lines)
