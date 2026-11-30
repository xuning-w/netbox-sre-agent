"""Tool registration package."""

from pathlib import Path
from typing import Any

from netbox_sre_agent.models import RemediationProposal
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.safety.backup import BackupManager
from netbox_sre_agent.safety.policy import PathGuard, SafetyPolicy
from netbox_sre_agent.tools.analyze import register_analyze_tools, run_config_audit
from netbox_sre_agent.tools.observe import register_observe_tools
from netbox_sre_agent.tools.registry import ToolDefinition, ToolExecutionOutcome, ToolRegistry
from netbox_sre_agent.tools.remediate import register_remediate_tools


def build_default_registry(
    project_dir: Path,
    runtime: RuntimeAdapter,
    policy: SafetyPolicy,
    recorded_proposals: list[RemediationProposal] | None = None,
    recorded_backups: list[dict[str, Any]] | None = None,
    default_http_url: str = "http://localhost:8000/login/",
) -> ToolRegistry:
    """Create a ToolRegistry populated with all 14 NetBox SRE tools."""
    registry = ToolRegistry(policy=policy)
    path_guard = PathGuard(project_dir)
    backup_manager = BackupManager(project_dir)
    proposals = recorded_proposals if recorded_proposals is not None else []
    backups = recorded_backups if recorded_backups is not None else []

    register_observe_tools(registry, runtime, path_guard, default_http_url=default_http_url)
    register_analyze_tools(registry, project_dir)
    register_remediate_tools(
        registry=registry,
        runtime=runtime,
        path_guard=path_guard,
        backup_manager=backup_manager,
        policy=policy,
        recorded_proposals=proposals,
        recorded_backups=backups,
    )
    return registry


__all__ = [
    "ToolDefinition",
    "ToolExecutionOutcome",
    "ToolRegistry",
    "build_default_registry",
    "run_config_audit",
]
