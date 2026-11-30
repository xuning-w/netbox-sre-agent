"""Closed-loop SRE Agent orchestrator with state tracking and JSONL tracing."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from netbox_sre_agent.agent.prompts import SYSTEM_PROMPT
from netbox_sre_agent.llm.client import LLMClient
from netbox_sre_agent.models import (
    RemediationProposal,
    RunResult,
    TraceEvent,
    WorkflowPhase,
)
from netbox_sre_agent.reporting.postmortem import generate_postmortem_markdown
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.tools.analyze import run_config_audit
from netbox_sre_agent.tools.registry import ToolExecutionOutcome, ToolRegistry

EventCallback = Callable[[TraceEvent], None]

DIAGNOSE_TOOLS = {
    "get_service_logs",
    "inspect_service",
    "read_project_file",
    "inspect_compose_topology",
    "audit_netbox_config",
    "fetch_upstream_netbox_info",
}
MUTATE_TOOLS = {
    "sync_env_secret",
    "patch_env_file",
    "patch_compose_override",
    "restart_service",
    "rollback_change",
}
VERIFY_TOOLS = {"list_services", "probe_http_health", "audit_netbox_config"}


class SREAgentOrchestrator:
    """Drives the closed-loop DETECT -> DIAGNOSE -> PROPOSE -> REMEDIATE -> VERIFY cycle."""

    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        runtime: RuntimeAdapter,
        project_dir: Path,
        runs_dir: Path,
        provider_name: str,
        model_name: str,
        recorded_proposals: list[RemediationProposal],
        recorded_backups: list[dict[str, Any]],
        max_steps: int = 16,
        http_probe_url: str = "http://localhost:8000/login/",
        on_event: EventCallback | None = None,
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.runtime = runtime
        self.project_dir = project_dir
        self.runs_dir = runs_dir
        self.provider_name = provider_name
        self.model_name = model_name
        self.recorded_proposals = recorded_proposals
        self.recorded_backups = recorded_backups
        self.max_steps = max_steps
        self.http_probe_url = http_probe_url
        self.on_event = on_event

    def _emit(
        self,
        events: list[TraceEvent],
        trace_file: Path,
        step: int,
        phase: WorkflowPhase,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        ev = TraceEvent(step=step, phase=phase, event_type=event_type, data=data)
        events.append(ev)
        with trace_file.open("a", encoding="utf-8") as fh:
            fh.write(ev.model_dump_json() + "\n")
        if self.on_event is not None:
            self.on_event(ev)

    @staticmethod
    def _next_phase(
        current: WorkflowPhase,
        tool_name: str,
        outcome: ToolExecutionOutcome,
        has_mutated: bool,
    ) -> WorkflowPhase:
        if tool_name == "propose_remediation" and outcome.ok:
            return WorkflowPhase.PROPOSE
        if tool_name in MUTATE_TOOLS and outcome.ok:
            return WorkflowPhase.REMEDIATE
        if has_mutated and tool_name in VERIFY_TOOLS:
            return WorkflowPhase.VERIFY
        if current == WorkflowPhase.DETECT and tool_name in DIAGNOSE_TOOLS:
            return WorkflowPhase.DIAGNOSE
        return current

    def run(self, goal: str, scenario: str | None = None) -> RunResult:
        """Execute a full closed-loop run for `goal` and return a `RunResult`."""
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_id = f"{stamp}-{uuid4().hex[:6]}"
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        trace_file = run_dir / "trace.jsonl"
        postmortem_file = run_dir / "postmortem.md"

        phase = WorkflowPhase.DETECT
        events: list[TraceEvent] = []
        actions_taken: list[dict[str, Any]] = []
        has_mutated = False
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        tool_calls_count = 0
        final_summary = ""
        recent_signatures: dict[tuple[str, str], int] = {}

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Runtime: {self.runtime.name}\n"
                    f"HTTP Probe Target: {self.http_probe_url}\n"
                    f"Scenario: {scenario or 'custom'}\n"
                    f"Goal: {goal}"
                ),
            },
        ]

        self._emit(
            events,
            trace_file,
            step=0,
            phase=phase,
            event_type="run_started",
            data={
                "run_id": run_id,
                "scenario": scenario,
                "runtime": self.runtime.name,
                "provider": self.provider_name,
                "model": self.model_name,
                "goal": goal,
            },
        )

        openai_tools = self.registry.openai_tools()
        steps_used = 0
        completed_naturally = False

        for step in range(1, self.max_steps + 1):
            steps_used = step
            response = self.llm.chat(messages=messages, tools=openai_tools)
            prompt_tokens += response.prompt_tokens
            completion_tokens += response.completion_tokens
            total_tokens += response.total_tokens

            self._emit(
                events,
                trace_file,
                step=step,
                phase=phase,
                event_type="llm_response",
                data={
                    "content": response.content,
                    "tool_calls": [tc.name for tc in response.tool_calls],
                    "tokens": response.total_tokens,
                },
            )

            messages.append(response.to_assistant_message())

            if not response.tool_calls:
                final_summary = response.content.strip()
                completed_naturally = True
                break

            repeated_loop = False
            for tc in response.tool_calls:
                tool_calls_count += 1
                sig = (tc.name, tc.arguments)
                recent_signatures[sig] = recent_signatures.get(sig, 0) + 1

                self._emit(
                    events,
                    trace_file,
                    step=step,
                    phase=phase,
                    event_type="tool_call",
                    data={"tool": tc.name, "arguments": tc.arguments},
                )

                if recent_signatures[sig] > 3:
                    repeated_loop = True
                    result_json = json.dumps(
                        {
                            "ok": False,
                            "error": (
                                f"Loop guard triggered: `{tc.name}` was called with identical "
                                "arguments more than 3 times. Choose a different action or conclude."
                            ),
                        }
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": result_json,
                        }
                    )
                    continue

                outcome = self.registry.execute(tc.name, tc.arguments)
                if outcome.mutated and outcome.ok:
                    has_mutated = True
                    actions_taken.append(
                        {
                            "step": step,
                            "tool": tc.name,
                            "risk": outcome.risk.value,
                            "arguments": tc.arguments,
                            "result": json.loads(outcome.output_json),
                        }
                    )

                phase = self._next_phase(phase, tc.name, outcome, has_mutated)
                self._emit(
                    events,
                    trace_file,
                    step=step,
                    phase=phase,
                    event_type="tool_result",
                    data={
                        "tool": tc.name,
                        "ok": outcome.ok,
                        "risk": outcome.risk.value,
                        "blocked": outcome.blocked_by_policy,
                        "output": json.loads(outcome.output_json),
                    },
                )

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": outcome.output_json,
                    }
                )

            if repeated_loop:
                messages.append(
                    {
                        "role": "user",
                        "content": "Avoid repeating the same tool call. Summarize current findings and conclude.",
                    }
                )

        # Post-run ground-truth verification
        final_services = self.runtime.list_services()
        final_http = self.runtime.probe_http_health(self.http_probe_url)
        final_findings = run_config_audit(self.project_dir)
        critical_or_high = [f for f in final_findings if f.severity in ("CRITICAL", "HIGH")]
        all_services_healthy = all(
            s.state == "running" and s.health != "unhealthy" for s in final_services
        )

        success = (
            completed_naturally
            and all_services_healthy
            and final_http.ok
            and len(critical_or_high) == 0
        )
        final_phase = WorkflowPhase.COMPLETED if success else WorkflowPhase.FAILED

        if not final_summary:
            final_summary = (
                "Agent reached max steps before finalizing."
                if not completed_naturally
                else "Agent completed without final narrative."
            )

        self._emit(
            events,
            trace_file,
            step=steps_used,
            phase=final_phase,
            event_type="run_finished",
            data={
                "success": success,
                "all_services_healthy": all_services_healthy,
                "http_ok": final_http.ok,
                "remaining_critical_or_high": len(critical_or_high),
            },
        )

        result = RunResult(
            run_id=run_id,
            scenario=scenario,
            runtime=self.runtime.name,
            provider=self.provider_name,
            model=self.model_name,
            goal=goal,
            success=success,
            final_phase=final_phase,
            steps=steps_used,
            total_tokens=total_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            tool_calls_count=tool_calls_count,
            proposals=self.recorded_proposals,
            actions_taken=actions_taken,
            final_summary=final_summary,
            trace_path=str(trace_file),
            postmortem_path=str(postmortem_file),
        )

        postmortem_md = generate_postmortem_markdown(
            result=result,
            events=events,
            final_services=final_services,
            final_http=final_http,
            final_findings=final_findings,
            backups=self.recorded_backups,
        )
        postmortem_file.write_text(postmortem_md, encoding="utf-8")
        return result
