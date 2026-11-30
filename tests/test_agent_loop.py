"""End-to-end closed-loop Agent test with a scripted MockLLMClient."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from netbox_sre_agent.agent import SREAgentOrchestrator
from netbox_sre_agent.llm import LLMResponse, ToolCallRequest
from netbox_sre_agent.models import RemediationProposal, WorkflowPhase
from netbox_sre_agent.runtime import SandboxRuntime
from netbox_sre_agent.safety import SafetyPolicy
from netbox_sre_agent.scenarios import inject_scenario
from netbox_sre_agent.tools import build_default_registry


class ScriptedMockLLM:
    """Deterministic LLM stub driving a complete SRE closed loop."""

    def __init__(self, turns: list[LLMResponse]) -> None:
        self._turns = list(turns)
        self._idx = 0

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        if self._idx >= len(self._turns):
            return LLMResponse(content="Done.", tool_calls=[])
        resp = self._turns[self._idx]
        self._idx += 1
        return resp


def test_agent_completes_full_closed_loop_with_trace_and_postmortem(
    netbox_project: Path, tmp_path: Path
) -> None:
    rt = SandboxRuntime(netbox_project)
    spec = inject_scenario(netbox_project, "db-auth-drift", runtime=rt)

    turns = [
        # Step 1: DETECT
        LLMResponse(
            content="Checking service health and HTTP probe.",
            tool_calls=[
                ToolCallRequest(id="tc_1", name="list_services", arguments="{}"),
                ToolCallRequest(id="tc_2", name="probe_http_health", arguments="{}"),
            ],
            total_tokens=120,
        ),
        # Step 2: DIAGNOSE
        LLMResponse(
            content="Inspecting netbox logs and running config audit.",
            tool_calls=[
                ToolCallRequest(
                    id="tc_3",
                    name="get_service_logs",
                    arguments=json.dumps({"service": "netbox", "tail": 40}),
                ),
                ToolCallRequest(id="tc_4", name="audit_netbox_config", arguments="{}"),
            ],
            total_tokens=150,
        ),
        # Step 3: PROPOSE
        LLMResponse(
            content="Submitting structured remediation proposal.",
            tool_calls=[
                ToolCallRequest(
                    id="tc_5",
                    name="propose_remediation",
                    arguments=json.dumps(
                        {
                            "summary": "Sync DB_PASSWORD with POSTGRES_PASSWORD and recreate netbox",
                            "root_cause": "DB_PASSWORD in env/netbox.env drifted from env/postgres.env:POSTGRES_PASSWORD",
                            "affected_services": ["netbox", "netbox-worker"],
                            "risk_level": "MEDIUM",
                            "planned_actions": [
                                "sync_env_secret(env/postgres.env:POSTGRES_PASSWORD -> env/netbox.env:DB_PASSWORD)",
                                "restart_service(netbox, recreate=true)",
                            ],
                            "rollback_plan": "Use rollback_change with the generated backup_id.",
                            "verification_plan": "Confirm all 5 services healthy, HTTP 200, and 0 CRITICAL/HIGH findings.",
                        }
                    ),
                )
            ],
            total_tokens=180,
        ),
        # Step 4: REMEDIATE
        LLMResponse(
            content="Synchronizing DB password without exposing plaintext.",
            tool_calls=[
                ToolCallRequest(
                    id="tc_6",
                    name="sync_env_secret",
                    arguments=json.dumps(
                        {
                            "source_file": "env/postgres.env",
                            "source_key": "POSTGRES_PASSWORD",
                            "target_file": "env/netbox.env",
                            "target_key": "DB_PASSWORD",
                            "reason": "Resolve PostgreSQL authentication drift",
                        }
                    ),
                )
            ],
            total_tokens=140,
        ),
        # Step 5: RECREATE SERVICE
        LLMResponse(
            content="Recreating netbox container so new DB_PASSWORD takes effect.",
            tool_calls=[
                ToolCallRequest(
                    id="tc_7",
                    name="restart_service",
                    arguments=json.dumps(
                        {
                            "service": "netbox",
                            "recreate": True,
                            "reason": "Apply synced DB_PASSWORD",
                        }
                    ),
                )
            ],
            total_tokens=110,
        ),
        # Step 6: VERIFY
        LLMResponse(
            content="Verifying service health, HTTP probe, and config audit.",
            tool_calls=[
                ToolCallRequest(id="tc_8", name="list_services", arguments="{}"),
                ToolCallRequest(id="tc_9", name="probe_http_health", arguments="{}"),
                ToolCallRequest(id="tc_10", name="audit_netbox_config", arguments="{}"),
            ],
            total_tokens=130,
        ),
        # Step 7: FINAL REPORT
        LLMResponse(
            content=(
                "Resolved `db-auth-drift`: synced `env/postgres.env:POSTGRES_PASSWORD` to "
                "`env/netbox.env:DB_PASSWORD`, recreated `netbox`, and verified all 5 services "
                "healthy with HTTP 200 on `/login/`."
            ),
            tool_calls=[],
            total_tokens=90,
        ),
    ]

    proposals: list[RemediationProposal] = []
    backups: list[dict[str, Any]] = []
    policy = SafetyPolicy(auto_approve=True)
    registry = build_default_registry(
        netbox_project, rt, policy, recorded_proposals=proposals, recorded_backups=backups
    )
    runs_dir = tmp_path / "runs"

    orchestrator = SREAgentOrchestrator(
        llm=ScriptedMockLLM(turns),
        registry=registry,
        runtime=rt,
        project_dir=netbox_project,
        runs_dir=runs_dir,
        provider_name="mock",
        model_name="mock-sre",
        recorded_proposals=proposals,
        recorded_backups=backups,
    )
    result = orchestrator.run(goal=spec.default_goal, scenario=spec.name)

    assert result.success
    assert result.final_phase == WorkflowPhase.COMPLETED
    assert result.tool_calls_count == 10
    assert result.total_tokens == 920
    assert len(result.proposals) == 1
    assert len(result.actions_taken) == 2

    trace_path = Path(result.trace_path)
    postmortem_path = Path(result.postmortem_path)
    assert trace_path.is_file()
    assert postmortem_path.is_file()
    assert "RESOLVED" in postmortem_path.read_text(encoding="utf-8")
    assert "RotatedPgPass_2026!" not in trace_path.read_text(encoding="utf-8")
