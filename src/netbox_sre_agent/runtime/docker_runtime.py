"""Real Docker Compose runtime adapter for netbox-docker."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from netbox_sre_agent.models import HttpProbeResult, ServiceStatus
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.runtime.compose_parser import parse_compose_stack
from netbox_sre_agent.safety.redactor import redact_dict, redact_text


class DockerRuntime(RuntimeAdapter):
    """Executes real `docker compose` commands against a live netbox-docker stack."""

    name = "docker"

    def __init__(self, project_dir: Path) -> None:
        super().__init__(project_dir)

    def _run_compose(self, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", "compose", *args],
            cwd=str(self.project_dir),
            check=check,
            capture_output=True,
            text=True,
        )

    @staticmethod
    def _parse_ps_json(stdout: str) -> list[dict[str, Any]]:
        text = stdout.strip()
        if not text:
            return []
        if text.startswith("["):
            loaded = json.loads(text)
            return loaded if isinstance(loaded, list) else []
        rows: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def list_services(self) -> list[ServiceStatus]:
        stack = parse_compose_stack(self.project_dir)
        proc = self._run_compose(["ps", "-a", "--format", "json"], check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"docker compose ps failed: {proc.stderr.strip()}")

        rows = self._parse_ps_json(proc.stdout)
        by_service: dict[str, dict[str, Any]] = {}
        for row in rows:
            svc_name = str(row.get("Service") or row.get("Name") or "")
            if svc_name:
                by_service[svc_name] = row

        result: list[ServiceStatus] = []
        for svc_name, cfg in stack.items():
            row = by_service.get(svc_name)
            if row is None:
                result.append(
                    ServiceStatus(
                        name=svc_name,
                        state="not_created",
                        health="none",
                        image=cfg["image"],
                        ports=cfg["ports"],
                        depends_on=cfg["depends_on"],
                        message="Container has not been created",
                    )
                )
                continue

            state = str(row.get("State") or "unknown").lower()
            health = str(row.get("Health") or "none").lower() or "none"
            publishers = row.get("Publishers") or []
            ports: list[str] = []
            if isinstance(publishers, list):
                for p in publishers:
                    if isinstance(p, dict) and p.get("PublishedPort") and p.get("TargetPort"):
                        ports.append(f"{p['PublishedPort']}:{p['TargetPort']}")
            result.append(
                ServiceStatus(
                    name=svc_name,
                    state=state,
                    health=health,
                    image=str(row.get("Image") or cfg["image"]),
                    ports=ports or cfg["ports"],
                    restart_count=0,
                    depends_on=cfg["depends_on"],
                    message=str(row.get("Status") or ""),
                )
            )
        return result

    def get_logs(self, service: str, tail: int = 80) -> str:
        proc = self._run_compose(["logs", "--no-color", "--tail", str(tail), service], check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"docker compose logs failed for '{service}': {proc.stderr.strip()}")
        return redact_text(proc.stdout)

    def inspect_service(self, service: str) -> dict[str, Any]:
        cid_proc = self._run_compose(["ps", "-aq", service], check=False)
        container_id = cid_proc.stdout.strip().splitlines()[0] if cid_proc.stdout.strip() else ""
        if not container_id:
            raise RuntimeError(f"No container found for service '{service}'")

        inspect_proc = subprocess.run(
            ["docker", "inspect", container_id],
            check=True,
            capture_output=True,
            text=True,
        )
        data = json.loads(inspect_proc.stdout)[0]
        env_list = data.get("Config", {}).get("Env", [])
        env_dict: dict[str, str] = {}
        for item in env_list:
            if "=" in item:
                k, v = item.split("=", 1)
                env_dict[k] = v

        return redact_dict(
            {
                "service": service,
                "container_id": container_id[:12],
                "state": data.get("State", {}),
                "restart_count": data.get("RestartCount", 0),
                "image": data.get("Config", {}).get("Image", ""),
                "ports": data.get("NetworkSettings", {}).get("Ports", {}),
                "environment": env_dict,
            }
        )

    def restart_service(self, service: str, recreate: bool = True) -> ServiceStatus:
        cmd = ["up", "-d"]
        if recreate:
            cmd.append("--force-recreate")
        cmd.extend(["--no-deps", service])
        proc = self._run_compose(cmd, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to recreate/restart '{service}': {proc.stderr.strip()}")

        # Poll briefly for healthcheck update
        deadline = time.monotonic() + 30.0
        latest: ServiceStatus | None = None
        while time.monotonic() < deadline:
            statuses = self.list_services()
            latest = next((s for s in statuses if s.name == service), None)
            if latest and latest.health in ("healthy", "none") and latest.state == "running":
                return latest
            time.sleep(2.0)

        if latest is None:
            raise RuntimeError(f"Service '{service}' disappeared after restart")
        return latest

    def probe_http_health(self, url: str = "http://localhost:8000/login/") -> HttpProbeResult:
        start = time.monotonic()
        try:
            resp = httpx.get(url, timeout=5.0, follow_redirects=True)
            latency_ms = round((time.monotonic() - start) * 1000.0, 2)
            snippet = resp.text[:200].replace("\n", " ")
            return HttpProbeResult(
                url=url,
                ok=200 <= resp.status_code < 400,
                status_code=resp.status_code,
                latency_ms=latency_ms,
                body_snippet=snippet,
            )
        except httpx.HTTPError as exc:
            latency_ms = round((time.monotonic() - start) * 1000.0, 2)
            return HttpProbeResult(
                url=url,
                ok=False,
                status_code=None,
                latency_ms=latency_ms,
                error=str(exc),
            )
