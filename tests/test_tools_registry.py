"""Tests for ToolRegistry, schema generation, and zero-leak secret sync."""

from __future__ import annotations

import json
from pathlib import Path

from netbox_sre_agent.models import RemediationProposal
from netbox_sre_agent.runtime import SandboxRuntime
from netbox_sre_agent.safety import SafetyPolicy
from netbox_sre_agent.scenarios import inject_scenario
from netbox_sre_agent.tools import build_default_registry


def test_registry_exposes_14_openai_tools(netbox_project: Path) -> None:
    rt = SandboxRuntime(netbox_project)
    policy = SafetyPolicy(auto_approve=True)
    registry = build_default_registry(netbox_project, rt, policy)

    schemas = registry.openai_tools()
    assert len(schemas) == 14
    names = {s["function"]["name"] for s in schemas}
    assert {
        "list_services",
        "get_service_logs",
        "inspect_service",
        "read_project_file",
        "probe_http_health",
        "inspect_compose_topology",
        "audit_netbox_config",
        "fetch_upstream_netbox_info",
        "propose_remediation",
        "sync_env_secret",
        "patch_env_file",
        "patch_compose_override",
        "restart_service",
        "rollback_change",
    } == names


def test_sync_env_secret_does_not_leak_plaintext_secret(netbox_project: Path) -> None:
    rt = SandboxRuntime(netbox_project)
    inject_scenario(netbox_project, "db-auth-drift", runtime=rt)

    proposals: list[RemediationProposal] = []
    backups: list[dict] = []
    policy = SafetyPolicy(auto_approve=True)
    registry = build_default_registry(
        netbox_project, rt, policy, recorded_proposals=proposals, recorded_backups=backups
    )

    # Attempting sync before propose_remediation is blocked
    blocked = registry.execute(
        "sync_env_secret",
        json.dumps(
            {
                "source_file": "env/postgres.env",
                "source_key": "POSTGRES_PASSWORD",
                "target_file": "env/netbox.env",
                "target_key": "DB_PASSWORD",
                "reason": "Sync password",
            }
        ),
    )
    assert blocked.blocked_by_policy

    # Submit proposal
    prop_outcome = registry.execute(
        "propose_remediation",
        json.dumps(
            {
                "summary": "Sync DB_PASSWORD with POSTGRES_PASSWORD",
                "root_cause": "Credential drift",
                "affected_services": ["netbox", "netbox-worker"],
                "risk_level": "MEDIUM",
                "planned_actions": ["sync_env_secret", "restart_service(netbox)"],
                "rollback_plan": "rollback_change",
                "verification_plan": "list_services + probe_http_health",
            }
        ),
    )
    assert prop_outcome.ok

    # Execute sync_env_secret and assert plaintext never appears in tool output
    sync_outcome = registry.execute(
        "sync_env_secret",
        json.dumps(
            {
                "source_file": "env/postgres.env",
                "source_key": "POSTGRES_PASSWORD",
                "target_file": "env/netbox.env",
                "target_key": "DB_PASSWORD",
                "reason": "Sync rotated PostgreSQL password",
            }
        ),
    )
    assert sync_outcome.ok
    assert "RotatedPgPass_2026!" not in sync_outcome.output_json
    assert "sha256:" in sync_outcome.output_json
    assert len(backups) == 1
