"""Read-only SRE analysis and cross-file configuration auditing tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from netbox_sre_agent.models import AuditFinding, ToolRisk
from netbox_sre_agent.runtime.compose_parser import (
    detect_granian_port,
    parse_compose_stack,
    parse_env_file,
    parse_port_mapping,
)
from netbox_sre_agent.safety.redactor import secret_fingerprint
from netbox_sre_agent.tools.registry import ToolDefinition, ToolRegistry


class EmptyAnalyzeArgs(BaseModel):
    """No arguments required."""


def run_config_audit(project_dir: Path) -> list[AuditFinding]:
    """Perform deterministic cross-file SRE auditing on a netbox-docker project."""
    findings: list[AuditFinding] = []
    stack = parse_compose_stack(project_dir)

    netbox_env = parse_env_file(project_dir / "env/netbox.env")
    postgres_env = parse_env_file(project_dir / "env/postgres.env")
    redis_env = parse_env_file(project_dir / "env/redis.env")
    redis_cache_env = parse_env_file(project_dir / "env/redis-cache.env")

    # 1. PostgreSQL credential / DB drift
    pg_pw = postgres_env.get("POSTGRES_PASSWORD", "")
    nb_db_pw = netbox_env.get("DB_PASSWORD", "")
    if pg_pw != nb_db_pw:
        findings.append(
            AuditFinding(
                id="DB_PASSWORD_MISMATCH",
                severity="CRITICAL",
                category="database-auth",
                file="env/netbox.env",
                key="DB_PASSWORD",
                summary="DB_PASSWORD in env/netbox.env does not match POSTGRES_PASSWORD in env/postgres.env",
                evidence=(
                    f"env/postgres.env:POSTGRES_PASSWORD ({secret_fingerprint(pg_pw)}) != "
                    f"env/netbox.env:DB_PASSWORD ({secret_fingerprint(nb_db_pw)})"
                ),
                recommendation=(
                    "Use `sync_env_secret` to sync env/postgres.env:POSTGRES_PASSWORD -> "
                    "env/netbox.env:DB_PASSWORD without exposing plaintext secrets, then recreate `netbox`."
                ),
            )
        )

    for pg_key, nb_key in (("POSTGRES_DB", "DB_NAME"), ("POSTGRES_USER", "DB_USER")):
        if postgres_env.get(pg_key) != netbox_env.get(nb_key):
            findings.append(
                AuditFinding(
                    id=f"{nb_key}_MISMATCH",
                    severity="CRITICAL",
                    category="database-config",
                    file="env/netbox.env",
                    key=nb_key,
                    summary=f"{nb_key} in env/netbox.env differs from {pg_key} in env/postgres.env",
                    evidence=f"{pg_key}='{postgres_env.get(pg_key)}' vs {nb_key}='{netbox_env.get(nb_key)}'",
                    recommendation=f"Align {nb_key} in env/netbox.env with {pg_key} in env/postgres.env.",
                )
            )

    # 2. Redis RQ tasks password drift
    rd_pw = redis_env.get("REDIS_PASSWORD", "")
    nb_rd_pw = netbox_env.get("REDIS_PASSWORD", "")
    if rd_pw != nb_rd_pw:
        findings.append(
            AuditFinding(
                id="REDIS_PASSWORD_MISMATCH",
                severity="CRITICAL",
                category="redis-auth",
                file="env/netbox.env",
                key="REDIS_PASSWORD",
                summary="REDIS_PASSWORD in env/netbox.env does not match env/redis.env",
                evidence=(
                    f"env/redis.env:REDIS_PASSWORD ({secret_fingerprint(rd_pw)}) != "
                    f"env/netbox.env:REDIS_PASSWORD ({secret_fingerprint(nb_rd_pw)})"
                ),
                recommendation=(
                    "Use `sync_env_secret` to sync env/redis.env:REDIS_PASSWORD -> "
                    "env/netbox.env:REDIS_PASSWORD, then recreate `netbox` and `netbox-worker`."
                ),
            )
        )

    # 3. Redis cache password drift
    rc_pw = redis_cache_env.get("REDIS_PASSWORD", "")
    nb_rc_pw = netbox_env.get("REDIS_CACHE_PASSWORD", "")
    if rc_pw != nb_rc_pw:
        findings.append(
            AuditFinding(
                id="REDIS_CACHE_PASSWORD_MISMATCH",
                severity="CRITICAL",
                category="redis-cache-auth",
                file="env/netbox.env",
                key="REDIS_CACHE_PASSWORD",
                summary="REDIS_CACHE_PASSWORD in env/netbox.env does not match env/redis-cache.env",
                evidence=(
                    f"env/redis-cache.env:REDIS_PASSWORD ({secret_fingerprint(rc_pw)}) != "
                    f"env/netbox.env:REDIS_CACHE_PASSWORD ({secret_fingerprint(nb_rc_pw)})"
                ),
                recommendation=(
                    "Use `sync_env_secret` to sync env/redis-cache.env:REDIS_PASSWORD -> "
                    "env/netbox.env:REDIS_CACHE_PASSWORD, then recreate `netbox`."
                ),
            )
        )

    # 4. Email SSL/TLS mutual exclusion
    email_ssl = netbox_env.get("EMAIL_USE_SSL", "false").lower() == "true"
    email_tls = netbox_env.get("EMAIL_USE_TLS", "false").lower() == "true"
    if email_ssl and email_tls:
        findings.append(
            AuditFinding(
                id="EMAIL_SSL_TLS_CONFLICT",
                severity="CRITICAL",
                category="django-config",
                file="env/netbox.env",
                key="EMAIL_USE_SSL",
                summary="Both EMAIL_USE_SSL and EMAIL_USE_TLS are set to true (mutually exclusive)",
                evidence="EMAIL_USE_SSL=true and EMAIL_USE_TLS=true in env/netbox.env",
                recommendation="Set EMAIL_USE_SSL=false and EMAIL_USE_TLS=false (or enable only one).",
            )
        )

    # 5. DB_POOL vs DB_CONN_MAX_AGE conflict
    db_pool = netbox_env.get("DB_POOL", "True").lower() == "true"
    db_conn_max_age = netbox_env.get("DB_CONN_MAX_AGE", "0")
    if db_pool and db_conn_max_age != "0":
        findings.append(
            AuditFinding(
                id="DB_POOL_CONN_MAX_AGE_CONFLICT",
                severity="MEDIUM",
                category="database-config",
                file="env/netbox.env",
                key="DB_CONN_MAX_AGE",
                summary="DB_CONN_MAX_AGE is non-zero while DB_POOL is enabled",
                evidence=f"DB_POOL=True forces DB_CONN_MAX_AGE=0 (currently set to '{db_conn_max_age}')",
                recommendation="Set DB_CONN_MAX_AGE=0 in env/netbox.env to match connection pooling semantics.",
            )
        )

    # 6. Port mapping mismatch against GRANIAN_PORT
    granian_port = detect_granian_port(project_dir)
    netbox_ports = stack.get("netbox", {}).get("ports", [])
    for spec in netbox_ports:
        parsed = parse_port_mapping(spec)
        if parsed and parsed[1] != granian_port:
            findings.append(
                AuditFinding(
                    id="PORT_MAPPING_MISMATCH",
                    severity="HIGH",
                    category="networking",
                    file="docker-compose.override.yml",
                    key="services.netbox.ports",
                    summary=f"Published port '{spec}' targets container port {parsed[1]}, but Granian listens on {granian_port}",
                    evidence=f"docker-compose.override.yml maps {spec} while docker/launch-netbox.sh sets GRANIAN_PORT={granian_port}",
                    recommendation=f"Update services.netbox.ports to ['{parsed[0]}:{granian_port}'] and recreate `netbox`.",
                )
            )
    if not netbox_ports:
        findings.append(
            AuditFinding(
                id="NO_PUBLISHED_PORT",
                severity="HIGH",
                category="networking",
                file="docker-compose.override.yml",
                key="services.netbox.ports",
                summary="No external port published for netbox service",
                evidence="services.netbox.ports is empty in compose configuration",
                recommendation=f"Publish port '8000:{granian_port}' in docker-compose.override.yml.",
            )
        )

    # 7. Production hardening checks
    if netbox_env.get("CORS_ORIGIN_ALLOW_ALL", "False").lower() == "true":
        findings.append(
            AuditFinding(
                id="CORS_ALLOW_ALL_ENABLED",
                severity="MEDIUM",
                category="security-hardening",
                file="env/netbox.env",
                key="CORS_ORIGIN_ALLOW_ALL",
                summary="CORS_ORIGIN_ALLOW_ALL=True permits cross-origin requests from any origin",
                evidence="CORS_ORIGIN_ALLOW_ALL=True in env/netbox.env",
                recommendation="Set CORS_ORIGIN_ALLOW_ALL=False in production unless wildcard CORS is intentionally required.",
            )
        )

    if netbox_env.get("METRICS_ENABLED", "false").lower() != "true":
        findings.append(
            AuditFinding(
                id="METRICS_DISABLED",
                severity="LOW",
                category="observability",
                file="env/netbox.env",
                key="METRICS_ENABLED",
                summary="Prometheus metrics endpoint (/metrics) is disabled",
                evidence="METRICS_ENABLED=false in env/netbox.env",
                recommendation="Enable METRICS_ENABLED=true so Prometheus/observability scrapers can monitor NetBox.",
            )
        )

    nb_svc = stack.get("netbox", {})
    if not nb_svc.get("restart"):
        findings.append(
            AuditFinding(
                id="MISSING_RESTART_POLICY",
                severity="MEDIUM",
                category="reliability",
                file="docker-compose.override.yml",
                key="services.netbox.restart",
                summary="No explicit restart policy configured on netbox service",
                evidence="services.netbox.restart is unset",
                recommendation="Configure `restart: unless-stopped` in docker-compose.override.yml.",
            )
        )

    has_mem_limit = bool(
        nb_svc.get("mem_limit")
        or (nb_svc.get("deploy") or {}).get("resources", {}).get("limits", {}).get("memory")
    )
    if not has_mem_limit:
        findings.append(
            AuditFinding(
                id="MISSING_MEMORY_LIMIT",
                severity="LOW",
                category="reliability",
                file="docker-compose.override.yml",
                key="services.netbox.mem_limit",
                summary="No container memory limit configured on netbox service",
                evidence="Neither mem_limit nor deploy.resources.limits.memory is set on netbox",
                recommendation="Set `mem_limit: 1g` (or appropriate ceiling) in docker-compose.override.yml.",
            )
        )

    return findings


def register_analyze_tools(registry: ToolRegistry, project_dir: Path) -> None:
    """Register SRE topology, config audit, and upstream metadata tools."""

    def _inspect_compose_topology(_: EmptyAnalyzeArgs) -> dict[str, Any]:
        stack = parse_compose_stack(project_dir)
        granian_port = detect_granian_port(project_dir)
        return {
            "granian_port": granian_port,
            "services": stack,
        }

    def _audit_netbox_config(_: EmptyAnalyzeArgs) -> dict[str, Any]:
        findings = run_config_audit(project_dir)
        severity_counts: dict[str, int] = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
        for f in findings:
            severity_counts[f.severity] = severity_counts.get(f.severity, 0) + 1
        return {
            "total_findings": len(findings),
            "severity_counts": severity_counts,
            "findings": [f.model_dump() for f in findings],
        }

    def _fetch_upstream_netbox_info(_: EmptyAnalyzeArgs) -> dict[str, Any]:
        version_file = project_dir / "VERSION"
        local_version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else "unknown"
        try:
            with httpx.Client(timeout=5.0) as client:
                rel_resp = client.get(
                    "https://api.github.com/repos/netbox-community/netbox-docker/releases/latest",
                    headers={"Accept": "application/vnd.github+json"},
                )
                release_tag = rel_resp.json().get("tag_name") if rel_resp.status_code == 200 else None
                commits_resp = client.get(
                    "https://api.github.com/repos/netbox-community/netbox-docker/commits?per_page=3",
                    headers={"Accept": "application/vnd.github+json"},
                )
                commits = []
                if commits_resp.status_code == 200:
                    for item in commits_resp.json():
                        commits.append(
                            {
                                "sha": str(item.get("sha", ""))[:7],
                                "message": str(item.get("commit", {}).get("message", "")).splitlines()[0],
                            }
                        )
            return {
                "repo": "netbox-community/netbox-docker",
                "local_version": local_version,
                "latest_release": release_tag,
                "recent_commits": commits,
            }
        except Exception as exc:
            return {
                "repo": "netbox-community/netbox-docker",
                "local_version": local_version,
                "upstream_fetch_error": str(exc),
            }

    registry.register(
        ToolDefinition(
            name="inspect_compose_topology",
            description=(
                "Parse docker-compose.yml, docker-compose.override.yml, and docker/launch-netbox.sh "
                "to return the merged service topology, dependency DAG, env_file bindings, ports, "
                "restart policies, and Granian listening port."
            ),
            args_model=EmptyAnalyzeArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_inspect_compose_topology,
        )
    )
    registry.register(
        ToolDefinition(
            name="audit_netbox_config",
            description=(
                "Run a deterministic cross-file SRE audit across env/*.env, docker-compose*.yml, and "
                "Granian launch config to detect credential drift (via SHA-256 fingerprints), Django "
                "conflicts, port mismatches, and production hardening gaps."
            ),
            args_model=EmptyAnalyzeArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_audit_netbox_config,
        )
    )
    registry.register(
        ToolDefinition(
            name="fetch_upstream_netbox_info",
            description=(
                "Check local netbox-docker VERSION and query GitHub API for latest upstream release "
                "and recent commits of netbox-community/netbox-docker."
            ),
            args_model=EmptyAnalyzeArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_fetch_upstream_netbox_info,
        )
    )
