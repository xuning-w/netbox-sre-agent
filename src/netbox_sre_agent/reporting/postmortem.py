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
    lines: list[str] = [
        f"# Incident Postmortem: `{result.scenario or 'custom-run'}`",
        "",
        f"- **Run ID**: `{result.run_id}`",
        f"- **Outcome**: `{'RESOLVED' if result.success else 'UNRESOLVED / BLOCKED'}` (`{result.final_phase.value}`)",
        f"- **Runtime**: `{result.runtime}`",
        f"- **Model**: `{result.provider}/{result.model}`",
        f"- **Steps / Tool Calls**: `{result.steps}` steps / `{result.tool_calls_count}` tool calls",
        f"- **Token Usage**: `{result.total_tokens}` total (`{result.prompt_tokens}` prompt + `{result.completion_tokens}` completion)",
        "",
        "## 1. Alert / Goal",
        "",
        f"> {result.goal}",
        "",
        "## 2. Executive Summary",
        "",
        result.final_summary,
        "",
    ]

    if result.proposals:
        lines.extend(["## 3. Root Cause & Remediation Proposals", ""])
        for idx, prop in enumerate(result.proposals, start=1):
            lines.extend(
                [
                    f"### Proposal {idx} (Risk: `{prop.risk_level}`)",
                    f"- **Summary**: {prop.summary}",
                    f"- **Root Cause**: {prop.root_cause}",
                    f"- **Affected Services**: {', '.join(f'`{s}`' for s in prop.affected_services)}",
                    "- **Planned Actions**:",
                    *[f"  1. {act}" for act in prop.planned_actions],
                    f"- **Rollback Plan**: {prop.rollback_plan}",
                    f"- **Verification Plan**: {prop.verification_plan}",
                    "",
                ]
            )

    lines.extend(["## 4. Actions & Backups Applied", ""])
    if result.actions_taken:
        lines.append("| Step | Tool | Risk | Outcome Summary |")
        lines.append("|---:|---|---|---|")
        for act in result.actions_taken:
            res = act.get("result", {})
            detail = (
                res.get("backup_id")
                or res.get("status", {}).get("health")
                or ("ok" if res.get("ok") else "failed")
            )
            lines.append(
                f"| {act['step']} | `{act['tool']}` | `{act['risk']}` | `{detail}` |"
            )
        lines.append("")
    else:
        lines.append("_No mutating actions were executed._\n")

    if backups:
        lines.append("### Backup Snapshots")
        for b in backups:
            lines.append(
                f"- `{b['backup_id']}` -> `{b['file']}` ({b.get('reason', '')})"
            )
        lines.append("")

    lines.extend(["## 5. Execution Timeline", ""])
    lines.append("| Step | Phase | Event | Detail |")
    lines.append("|---:|---|---|---|")
    for ev in events:
        if ev.event_type == "tool_call":
            detail = f"`{ev.data.get('tool')}`"
        elif ev.event_type == "tool_result":
            status = "OK" if ev.data.get("ok") else "BLOCKED/ERR"
            detail = f"`{ev.data.get('tool')}` -> {status}"
        elif ev.event_type in ("run_started", "run_finished"):
            detail = ev.event_type
        else:
            continue
        lines.append(f"| {ev.step} | `{ev.phase.value}` | `{ev.event_type}` | {detail} |")
    lines.append("")

    lines.extend(["## 6. Post-Remediation Verification", ""])
    lines.append(
        f"- **HTTP Probe (`{final_http.url}`)**: `{'200 OK' if final_http.ok else final_http.error}`"
    )
    lines.append("")
    lines.append("| Service | State | Health | Ports | Message |")
    lines.append("|---|---|---|---|---|")
    for s in final_services:
        ports_str = ", ".join(s.ports) if s.ports else "-"
        lines.append(
            f"| `{s.name}` | `{s.state}` | `{s.health}` | `{ports_str}` | {s.message} |"
        )
    lines.append("")

    lines.append("### Remaining Config Audit Findings")
    if final_findings:
        for f in final_findings:
            lines.append(f"- **[{f.severity}] `{f.id}`** (`{f.file}`): {f.summary}")
    else:
        lines.append("- None (0 findings).")
    lines.append("")
    return "\n".join(lines)
