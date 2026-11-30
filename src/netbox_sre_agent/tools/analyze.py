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
                summary="env/netbox.env 中的 DB_PASSWORD 与 env/postgres.env 中的 POSTGRES_PASSWORD 不一致",
                evidence=(
                    f"env/postgres.env:POSTGRES_PASSWORD ({secret_fingerprint(pg_pw)}) != "
                    f"env/netbox.env:DB_PASSWORD ({secret_fingerprint(nb_db_pw)})"
                ),
                recommendation=(
                    "使用 `sync_env_secret` 将 env/postgres.env:POSTGRES_PASSWORD 零明文同步到 "
                    "env/netbox.env:DB_PASSWORD，然后重建 `netbox` 容器。"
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
                    summary=f"env/netbox.env 中的 {nb_key} 与 env/postgres.env 中的 {pg_key} 不一致",
                    evidence=f"{pg_key}='{postgres_env.get(pg_key)}' vs {nb_key}='{netbox_env.get(nb_key)}'",
                    recommendation=f"将 env/netbox.env 中的 {nb_key} 对齐为 env/postgres.env 的 {pg_key}。",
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
                summary="env/netbox.env 中的 REDIS_PASSWORD 与 env/redis.env 不一致",
                evidence=(
                    f"env/redis.env:REDIS_PASSWORD ({secret_fingerprint(rd_pw)}) != "
                    f"env/netbox.env:REDIS_PASSWORD ({secret_fingerprint(nb_rd_pw)})"
                ),
                recommendation=(
                    "使用 `sync_env_secret` 将 env/redis.env:REDIS_PASSWORD 同步到 "
                    "env/netbox.env:REDIS_PASSWORD，然后重建 `netbox` 和 `netbox-worker`。"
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
                summary="env/netbox.env 中的 REDIS_CACHE_PASSWORD 与 env/redis-cache.env 不一致",
                evidence=(
                    f"env/redis-cache.env:REDIS_PASSWORD ({secret_fingerprint(rc_pw)}) != "
                    f"env/netbox.env:REDIS_CACHE_PASSWORD ({secret_fingerprint(nb_rc_pw)})"
                ),
                recommendation=(
                    "使用 `sync_env_secret` 将 env/redis-cache.env:REDIS_PASSWORD 同步到 "
                    "env/netbox.env:REDIS_CACHE_PASSWORD，然后重建 `netbox`。"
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
                summary="EMAIL_USE_SSL 与 EMAIL_USE_TLS 同时设为 true（Django 互斥配置，会导致启动崩溃）",
                evidence="env/netbox.env 中同时设置了 EMAIL_USE_SSL=true 与 EMAIL_USE_TLS=true",
                recommendation="将 EMAIL_USE_SSL=false 或二者仅保留一个为 true。",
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
                summary="已开启 DB_POOL 连接池，但 DB_CONN_MAX_AGE 不为 0",
                evidence=f"DB_POOL=True 会强制覆盖 DB_CONN_MAX_AGE=0（当前误设为 '{db_conn_max_age}'）",
                recommendation="将 env/netbox.env 中的 DB_CONN_MAX_AGE 设为 0。",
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
                    summary=f"端口映射 '{spec}' 指向容器 {parsed[1]} 端口，但 Granian 实际监听在 {granian_port} 端口",
                    evidence=f"docker-compose.override.yml 映射为 {spec}，而 docker/launch-netbox.sh 设置 GRANIAN_PORT={granian_port}",
                    recommendation=f"将 services.netbox.ports 更新为 ['{parsed[0]}:{granian_port}'] 并重建 `netbox`。",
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
                summary="netbox 服务未向宿主机暴露任何访问端口",
                evidence="Compose 配置中 services.netbox.ports 为空",
                recommendation=f"在 docker-compose.override.yml 中暴露端口 '8000:{granian_port}'。",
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
                summary="CORS_ORIGIN_ALLOW_ALL=True 允许任意来源跨域请求，存在安全风险",
                evidence="env/netbox.env 中设置了 CORS_ORIGIN_ALLOW_ALL=True",
                recommendation="生产环境建议关闭通配符跨域，将 CORS_ORIGIN_ALLOW_ALL 设为 False。",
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
                summary="Prometheus 监控指标端点 (/metrics) 未开启",
                evidence="env/netbox.env 中设置了 METRICS_ENABLED=false",
                recommendation="建议设置 METRICS_ENABLED=true 以便监控采集 NetBox 指标。",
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
                summary="netbox 服务未配置容器自动重启策略",
                evidence="services.netbox.restart 未设置",
                recommendation="在 docker-compose.override.yml 中补充 `restart: unless-stopped`。",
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
                summary="netbox 服务未限制最大内存使用量",
                evidence="未设置 mem_limit 或 deploy.resources.limits.memory",
                recommendation="在 docker-compose.override.yml 中设置 `mem_limit: 1g` 防止内存溢出影响宿主机。",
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
