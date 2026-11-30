"""Proposal, remediation, service lifecycle, and rollback tools."""

from __future__ import annotations

from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from netbox_sre_agent.models import RemediationProposal, ToolRisk
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.runtime.compose_parser import parse_env_file
from netbox_sre_agent.safety.backup import BackupManager
from netbox_sre_agent.safety.policy import PathGuard, SafetyPolicy
from netbox_sre_agent.safety.redactor import is_sensitive_key, secret_fingerprint
from netbox_sre_agent.scenarios.fault_injector import upsert_env_key
from netbox_sre_agent.tools.registry import ToolDefinition, ToolRegistry


class ProposeRemediationArgs(BaseModel):
    summary: str = Field(description="Concise 1-2 sentence summary of the remediation plan.")
    root_cause: str = Field(description="Verified root cause backed by observed logs/audit evidence.")
    affected_services: list[str] = Field(description="List of impacted services.")
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] = Field(description="Overall operational risk level.")
    planned_actions: list[str] = Field(description="Ordered step-by-step actions to apply.")
    rollback_plan: str = Field(description="How to roll back if verification fails.")
    verification_plan: str = Field(description="Exact checks to verify full stack recovery.")


class SyncEnvSecretArgs(BaseModel):
    source_file: str = Field(description="Relative path of authoritative .env file, e.g. 'env/postgres.env'.")
    source_key: str = Field(description="Authoritative key name, e.g. 'POSTGRES_PASSWORD'.")
    target_file: str = Field(description="Relative path of target .env file, e.g. 'env/netbox.env'.")
    target_key: str = Field(description="Target key name to update, e.g. 'DB_PASSWORD'.")
    reason: str = Field(description="Why this secret synchronization is required.")


class PatchEnvFileArgs(BaseModel):
    file_path: str = Field(description="Relative path of .env file, e.g. 'env/netbox.env'.")
    key: str = Field(description="Environment variable key to update or add.")
    value: str = Field(description="New non-secret value to set.")
    reason: str = Field(description="Why this configuration change is needed.")


class PatchComposeOverrideArgs(BaseModel):
    service: str = Field(description="Compose service name to update, e.g. 'netbox'.")
    ports: list[str] | None = Field(default=None, description="Optional replacement port mappings, e.g. ['8000:8080'].")
    restart: str | None = Field(default=None, description="Optional restart policy, e.g. 'unless-stopped'.")
    mem_limit: str | None = Field(default=None, description="Optional memory limit, e.g. '1g'.")
    cpus: float | None = Field(default=None, gt=0, description="Optional CPU limit, e.g. 2.0.")
    reason: str = Field(description="Why this compose override edit is required.")


class RestartServiceArgs(BaseModel):
    service: str = Field(description="Service name to recreate/restart, e.g. 'netbox' or 'netbox-worker'.")
    recreate: bool = Field(default=True, description="Recreate container so env/compose changes take effect.")
    reason: str = Field(description="Reason for restarting this service.")


class RollbackChangeArgs(BaseModel):
    backup_id: str = Field(description="Backup ID returned by a previous file mutation tool.")
    reason: str = Field(description="Why rolling back this change is necessary.")


def register_remediate_tools(
    registry: ToolRegistry,
    runtime: RuntimeAdapter,
    path_guard: PathGuard,
    backup_manager: BackupManager,
    policy: SafetyPolicy,
    recorded_proposals: list[RemediationProposal],
    recorded_backups: list[dict[str, Any]],
) -> None:
    """Register proposal, config mutation, service restart, and rollback tools."""

    def _propose_remediation(args: ProposeRemediationArgs) -> dict[str, Any]:
        proposal = RemediationProposal(
            summary=args.summary,
            root_cause=args.root_cause,
            affected_services=args.affected_services,
            risk_level=args.risk_level,
            planned_actions=args.planned_actions,
            rollback_plan=args.rollback_plan,
            verification_plan=args.verification_plan,
        )
        recorded_proposals.append(proposal)
        policy.mark_proposal_submitted()
        return {
            "proposal_recorded": True,
            "mutation_phase_unlocked": True,
            "proposal": proposal.model_dump(),
        }

    def _sync_env_secret(args: SyncEnvSecretArgs) -> dict[str, Any]:
        src_path = path_guard.resolve(args.source_file)
        dst_path = path_guard.resolve(args.target_file)
        if not src_path.is_file():
            raise FileNotFoundError(f"Source env file not found: '{args.source_file}'")
        if not dst_path.is_file():
            raise FileNotFoundError(f"Target env file not found: '{args.target_file}'")

        src_env = parse_env_file(src_path)
        if args.source_key not in src_env:
            raise KeyError(f"Key '{args.source_key}' not found in '{args.source_file}'")

        secret_value = src_env[args.source_key]
        dst_before = parse_env_file(dst_path).get(args.target_key, "")

        backup_id = backup_manager.create_backup(dst_path, reason=args.reason)
        upsert_env_key(dst_path, args.target_key, secret_value)

        recorded_backups.append(
            {
                "backup_id": backup_id,
                "tool": "sync_env_secret",
                "file": args.target_file,
                "reason": args.reason,
            }
        )
        return {
            "synced": True,
            "backup_id": backup_id,
            "source": f"{args.source_file}:{args.source_key}",
            "target": f"{args.target_file}:{args.target_key}",
            "target_fingerprint_before": secret_fingerprint(dst_before),
            "target_fingerprint_after": secret_fingerprint(secret_value),
            "note": "Secret synchronized directly on disk; plaintext never exposed. Recreate affected service(s) for change to take effect.",
        }

    def _patch_env_file(args: PatchEnvFileArgs) -> dict[str, Any]:
        target_path = path_guard.resolve(args.file_path)
        if not target_path.is_file():
            raise FileNotFoundError(f"Env file not found: '{args.file_path}'")

        before_map = parse_env_file(target_path)
        old_val = before_map.get(args.key)
        backup_id = backup_manager.create_backup(target_path, reason=args.reason)
        upsert_env_key(target_path, args.key, args.value)

        recorded_backups.append(
            {
                "backup_id": backup_id,
                "tool": "patch_env_file",
                "file": args.file_path,
                "key": args.key,
                "reason": args.reason,
            }
        )
        masked_old = secret_fingerprint(old_val) if (old_val and is_sensitive_key(args.key)) else old_val
        masked_new = secret_fingerprint(args.value) if is_sensitive_key(args.key) else args.value
        return {
            "patched": True,
            "backup_id": backup_id,
            "file": args.file_path,
            "key": args.key,
            "value_before": masked_old,
            "value_after": masked_new,
            "note": "File updated on disk. Recreate/restart dependent containers to apply.",
        }

    def _patch_compose_override(args: PatchComposeOverrideArgs) -> dict[str, Any]:
        override_path = path_guard.resolve("docker-compose.override.yml")
        if override_path.exists():
            data = yaml.safe_load(override_path.read_text(encoding="utf-8")) or {}
        else:
            data = {}
        if not isinstance(data, dict):
            raise ValueError("docker-compose.override.yml must parse to a YAML mapping.")

        backup_id = backup_manager.create_backup(override_path, reason=args.reason)
        services = data.setdefault("services", {})
        svc = services.setdefault(args.service, {})

        updated_fields: list[str] = []
        if args.ports is not None:
            svc["ports"] = args.ports
            updated_fields.append("ports")
        if args.restart is not None:
            svc["restart"] = args.restart
            updated_fields.append("restart")
        if args.mem_limit is not None:
            svc["mem_limit"] = args.mem_limit
            updated_fields.append("mem_limit")
        if args.cpus is not None:
            svc["cpus"] = args.cpus
            updated_fields.append("cpus")

        if not updated_fields:
            raise ValueError("Specify at least one field to update (ports, restart, mem_limit, cpus).")

        override_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        recorded_backups.append(
            {
                "backup_id": backup_id,
                "tool": "patch_compose_override",
                "file": "docker-compose.override.yml",
                "service": args.service,
                "fields": updated_fields,
                "reason": args.reason,
            }
        )
        return {
            "patched": True,
            "backup_id": backup_id,
            "file": "docker-compose.override.yml",
            "service": args.service,
            "updated_fields": updated_fields,
            "service_config": svc,
        }

    def _restart_service(args: RestartServiceArgs) -> dict[str, Any]:
        status = runtime.restart_service(args.service, recreate=args.recreate)
        return {
            "restarted": True,
            "service": args.service,
            "recreated": args.recreate,
            "status": status.model_dump(),
        }

    def _rollback_change(args: RollbackChangeArgs) -> dict[str, Any]:
        result = backup_manager.rollback(args.backup_id)
        return {"rolled_back": True, **result}

    def _patch_env_risk(parsed_args: dict[str, Any]) -> ToolRisk:
        key = str(parsed_args.get("key", ""))
        return ToolRisk.HIGH_RISK_MUTATION if is_sensitive_key(key) else ToolRisk.LOW_RISK_MUTATION

    registry.register(
        ToolDefinition(
            name="propose_remediation",
            description=(
                "Record a structured root-cause diagnosis, risk assessment, planned actions, "
                "rollback plan, and verification plan. MUST be called before any mutating tool."
            ),
            args_model=ProposeRemediationArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_propose_remediation,
        )
    )
    registry.register(
        ToolDefinition(
            name="sync_env_secret",
            description=(
                "Securely synchronize a secret value from an authoritative .env file to a target "
                ".env file on disk with automatic backup and SHA-256 fingerprint verification, "
                "without exposing plaintext secrets to the LLM."
            ),
            args_model=SyncEnvSecretArgs,
            risk=ToolRisk.HIGH_RISK_MUTATION,
            handler=_sync_env_secret,
        )
    )
    registry.register(
        ToolDefinition(
            name="patch_env_file",
            description=(
                "Safely update or add a key=value entry in an env/*.env file with automatic backup. "
                "Prefer `sync_env_secret` when synchronizing passwords or tokens between env files."
            ),
            args_model=PatchEnvFileArgs,
            risk=_patch_env_risk,
            handler=_patch_env_file,
        )
    )
    registry.register(
        ToolDefinition(
            name="patch_compose_override",
            description=(
                "Safely update a service's configuration (ports, restart policy, mem_limit, cpus) "
                "in docker-compose.override.yml with automatic backup."
            ),
            args_model=PatchComposeOverrideArgs,
            risk=ToolRisk.HIGH_RISK_MUTATION,
            handler=_patch_compose_override,
        )
    )
    registry.register(
        ToolDefinition(
            name="restart_service",
            description=(
                "Recreate and restart a service in the netbox-docker stack so configuration changes "
                "take effect, returning the updated container health status."
            ),
            args_model=RestartServiceArgs,
            risk=ToolRisk.HIGH_RISK_MUTATION,
            handler=_restart_service,
        )
    )
    registry.register(
        ToolDefinition(
            name="rollback_change",
            description=(
                "Restore a file to its pre-change snapshot using a backup_id returned by a previous "
                "patch or sync tool."
            ),
            args_model=RollbackChangeArgs,
            risk=ToolRisk.LOW_RISK_MUTATION,
            handler=_rollback_change,
        )
    )
