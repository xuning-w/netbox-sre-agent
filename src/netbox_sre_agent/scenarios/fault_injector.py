"""Reproducible fault scenarios on real netbox-docker configuration files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.runtime.workspace import reset_netbox_workspace


@dataclass(frozen=True, slots=True)
class ScenarioSpec:
    """Metadata and default SRE prompt for a fault scenario."""

    name: str
    title: str
    severity: str
    description: str
    default_goal: str


SCENARIOS: dict[str, ScenarioSpec] = {
    "db-auth-drift": ScenarioSpec(
        name="db-auth-drift",
        title="PostgreSQL Credential Drift (netbox & netbox-worker down)",
        severity="CRITICAL",
        description=(
            "PostgreSQL password in `env/postgres.env` was rotated without updating `DB_PASSWORD` "
            "in `env/netbox.env`, causing `netbox` DB auth failure and blocking `netbox-worker`."
        ),
        default_goal=(
            "Alert: NetBox web UI at http://localhost:8000/login/ is unreachable and containers are "
            "restarting/unhealthy. Investigate the netbox-docker stack, identify the root cause, "
            "propose a safe remediation plan, apply the fix, restart affected services in dependency "
            "order, and verify full stack recovery."
        ),
    ),
    "redis-email-misconfig": ScenarioSpec(
        name="redis-email-misconfig",
        title="Multi-Fault: Email SSL/TLS Conflict + RQ Redis Auth + DB_CONN_MAX_AGE Warning",
        severity="CRITICAL",
        description=(
            "A bad config rollout enabled both `EMAIL_USE_SSL=true` and `EMAIL_USE_TLS=true`, "
            "drifted `REDIS_PASSWORD` in `env/netbox.env` from `env/redis.env`, and set `DB_CONN_MAX_AGE=300` "
            "while `DB_POOL` is active."
        ),
        default_goal=(
            "Alert: After a recent configuration change, NetBox and netbox-worker are crash-looping "
            "and /login/ is unreachable. Diagnose all configuration faults across the stack, propose "
            "a remediation plan, fix every issue cleanly, restart affected services, and verify "
            "all 5 services are healthy and serving HTTP 200."
        ),
    ),
    "port-mapping-mismatch": ScenarioSpec(
        name="port-mapping-mismatch",
        title="Container Port Mapping Mismatch (8000:8000 vs Granian 8080)",
        severity="HIGH",
        description=(
            "`docker-compose.override.yml` maps host port 8000 to container port 8000, while "
            "`docker/launch-netbox.sh` starts Granian on container port 8080, causing external HTTP "
            "probes to fail even though internal container healthchecks pass."
        ),
        default_goal=(
            "Alert: Users report http://localhost:8000/login/ fails to connect even though containers "
            "appear healthy. Investigate why external traffic fails, inspect compose & launch configs, "
            "propose a remediation plan, fix the port mapping, recreate the service, and verify HTTP 200."
        ),
    ),
    "prod-hardening-audit": ScenarioSpec(
        name="prod-hardening-audit",
        title="Proactive SRE Production Readiness & Security Hardening",
        severity="MEDIUM",
        description=(
            "Stack is running with upstream defaults (`CORS_ORIGIN_ALLOW_ALL=True`, `METRICS_ENABLED=false`, "
            "no restart policy or memory limits). Perform a proactive SRE audit and harden observability "
            "and reliability settings."
        ),
        default_goal=(
            "Perform a proactive SRE production-readiness audit of the netbox-docker stack. Identify "
            "observability and reliability gaps (metrics, CORS, restart policy, memory limits), propose "
            "safe hardening improvements, apply non-breaking hardening (`METRICS_ENABLED=true`, "
            "`CORS_ORIGIN_ALLOW_ALL=False`, `restart: unless-stopped`, `mem_limit: 1g` on netbox), "
            "recreate netbox, and verify the stack remains healthy."
        ),
    ),
}


def upsert_env_key(path: Path, key: str, new_value: str) -> None:
    """Update or append a key in a `.env` file while preserving comments and formatting."""
    lines = path.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^(\s*(?:export\s+)?){re.escape(key)}\s*=.*$")
    updated = False
    out: list[str] = []
    for line in lines:
        m = pattern.match(line)
        if m:
            out.append(f"{m.group(1)}{key}={new_value}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"{key}={new_value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def inject_scenario(
    project_dir: Path,
    scenario_name: str,
    runtime: RuntimeAdapter | None = None,
) -> ScenarioSpec:
    """Reset the workspace cleanly and inject the specified scenario on disk."""
    if scenario_name not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario_name}'. Available: {sorted(SCENARIOS)}")

    target = reset_netbox_workspace(project_dir)

    if scenario_name == "db-auth-drift":
        upsert_env_key(target / "env/postgres.env", "POSTGRES_PASSWORD", "RotatedPgPass_2026!")

    elif scenario_name == "redis-email-misconfig":
        upsert_env_key(target / "env/netbox.env", "EMAIL_USE_SSL", "true")
        upsert_env_key(target / "env/netbox.env", "EMAIL_USE_TLS", "true")
        upsert_env_key(target / "env/netbox.env", "REDIS_PASSWORD", "StaleRedisPassword_999")
        upsert_env_key(target / "env/netbox.env", "DB_CONN_MAX_AGE", "300")

    elif scenario_name == "port-mapping-mismatch":
        override_path = target / "docker-compose.override.yml"
        data = yaml.safe_load(override_path.read_text(encoding="utf-8")) or {}
        data.setdefault("services", {}).setdefault("netbox", {})["ports"] = ["8000:8000"]
        override_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    elif scenario_name == "prod-hardening-audit":
        pass  # Clean upstream defaults serve as the audit baseline

    if runtime is not None:
        runtime.sync_state()

    return SCENARIOS[scenario_name]
