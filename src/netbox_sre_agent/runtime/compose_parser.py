"""Shared parsing helpers for netbox-docker Compose and env files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from netbox_sre_agent.safety.redactor import strip_env_quotes

_ENV_KV_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_GRANIAN_PORT_RE = re.compile(r"GRANIAN_PORT=\$\{GRANIAN_PORT:-(\d+)\}")


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse a `.env` file into a key-value dict."""
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_KV_RE.match(line)
        if match:
            key, raw_val = match.groups()
            result[key] = strip_env_quotes(raw_val)
    return result


def load_yaml_file(path: Path) -> dict[str, Any]:
    """Load a YAML file safely, returning `{}` if missing or empty."""
    if not path.is_file():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def _extract_depends_on(raw_dep: Any) -> list[str]:
    if isinstance(raw_dep, list):
        return [str(x) for x in raw_dep]
    if isinstance(raw_dep, dict):
        return [str(k) for k in raw_dep.keys()]
    return []


def _extract_ports(raw_ports: Any) -> list[str]:
    if not isinstance(raw_ports, list):
        return []
    ports: list[str] = []
    for item in raw_ports:
        if isinstance(item, str):
            ports.append(item)
        elif isinstance(item, dict):
            published = item.get("published")
            target = item.get("target")
            if published and target:
                ports.append(f"{published}:{target}")
    return ports


def _extract_env_files(raw_env_file: Any) -> list[str]:
    if isinstance(raw_env_file, str):
        return [raw_env_file]
    if isinstance(raw_env_file, list):
        paths: list[str] = []
        for item in raw_env_file:
            if isinstance(item, str):
                paths.append(item)
            elif isinstance(item, dict) and item.get("path"):
                paths.append(str(item["path"]))
        return paths
    return []


def parse_compose_stack(project_dir: Path) -> dict[str, dict[str, Any]]:
    """Merge `docker-compose.yml` and `docker-compose.override.yml` service definitions."""
    base_data = load_yaml_file(project_dir / "docker-compose.yml")
    override_data = load_yaml_file(project_dir / "docker-compose.override.yml")

    base_services = base_data.get("services") or {}
    override_services = override_data.get("services") or {}

    merged: dict[str, dict[str, Any]] = {}
    all_names = list(dict.fromkeys([*base_services.keys(), *override_services.keys()]))
    for name in all_names:
        base_svc = dict(base_services.get(name) or {})
        ov_svc = dict(override_services.get(name) or {})

        # Resolve ports (override replaces or extends cleanly)
        ports = _extract_ports(ov_svc.get("ports")) or _extract_ports(base_svc.get("ports"))
        env_files = _extract_env_files(ov_svc.get("env_file")) or _extract_env_files(
            base_svc.get("env_file")
        )
        environment: dict[str, str] = {}
        for source in (base_svc.get("environment"), ov_svc.get("environment")):
            if isinstance(source, dict):
                for k, v in source.items():
                    environment[str(k)] = "" if v is None else str(v)
            elif isinstance(source, list):
                for item in source:
                    if isinstance(item, str) and "=" in item:
                        k, v = item.split("=", 1)
                        environment[k] = v

        healthcheck = ov_svc.get("healthcheck") or base_svc.get("healthcheck") or {}
        deploy = ov_svc.get("deploy") or base_svc.get("deploy") or {}
        restart = ov_svc.get("restart") or base_svc.get("restart")
        mem_limit = ov_svc.get("mem_limit") or base_svc.get("mem_limit")

        merged[name] = {
            "name": name,
            "image": str(ov_svc.get("image") or base_svc.get("image") or ""),
            "depends_on": _extract_depends_on(ov_svc.get("depends_on") or base_svc.get("depends_on")),
            "ports": ports,
            "env_files": env_files,
            "environment": environment,
            "healthcheck": healthcheck,
            "restart": restart,
            "mem_limit": mem_limit,
            "deploy": deploy,
        }
    return merged


def detect_granian_port(project_dir: Path) -> int:
    """Detect the internal NetBox HTTP port from `docker/launch-netbox.sh` or `docker/health.sh`."""
    for rel in ("docker/launch-netbox.sh", "docker/health.sh"):
        script = project_dir / rel
        if script.is_file():
            match = _GRANIAN_PORT_RE.search(script.read_text(encoding="utf-8"))
            if match:
                return int(match.group(1))
    return 8080


def parse_port_mapping(port_spec: str) -> tuple[int, int] | None:
    """Parse `<host_port>:<container_port>` or `<ip>:<host_port>:<container_port>`."""
    cleaned = port_spec.split("/", 1)[0].strip()
    parts = cleaned.split(":")
    if len(parts) == 2:
        try:
            return int(parts[0]), int(parts[1])
        except ValueError:
            return None
    if len(parts) == 3:
        try:
            return int(parts[1]), int(parts[2])
        except ValueError:
            return None
    return None
