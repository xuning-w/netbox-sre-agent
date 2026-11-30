"""File-driven state-machine digital twin runtime for netbox-docker."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from netbox_sre_agent.models import HttpProbeResult, ServiceStatus
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.runtime.compose_parser import (
    detect_granian_port,
    parse_compose_stack,
    parse_env_file,
    parse_port_mapping,
)
from netbox_sre_agent.runtime.workspace import SANDBOX_STATE_FILENAME
from netbox_sre_agent.safety.redactor import redact_dict


class SandboxRuntime(RuntimeAdapter):
    """Simulates Docker Compose lifecycle backed by real `netbox-docker` files on disk.

    Each container retains its own applied config snapshot in `.sre-sandbox-state.json`,
    so editing `.env` or `docker-compose.override.yml` does not affect running containers
    until `restart_service()` recreates them.
    """

    name = "sandbox"

    def __init__(self, project_dir: Path) -> None:
        super().__init__(project_dir)
        self.state_path = self.project_dir / SANDBOX_STATE_FILENAME
        if not self.state_path.exists():
            self.sync_state()

    def _capture_live_service_snapshot(self, service: str) -> dict[str, Any]:
        stack = parse_compose_stack(self.project_dir)
        svc = stack.get(service)
        if svc is None:
            raise ValueError(f"Unknown service '{service}'. Available: {sorted(stack)}")

        merged_env: dict[str, str] = {}
        for rel_env in svc["env_files"]:
            merged_env.update(parse_env_file(self.project_dir / rel_env))
        merged_env.update(svc["environment"])

        return {
            "name": service,
            "image": svc["image"],
            "depends_on": svc["depends_on"],
            "ports": svc["ports"],
            "env_files": svc["env_files"],
            "env": merged_env,
            "granian_port": detect_granian_port(self.project_dir),
            "restarted_at": datetime.now(UTC).isoformat(),
        }

    def sync_state(self) -> None:
        """Capture fresh runtime snapshots for all services from current disk files."""
        stack = parse_compose_stack(self.project_dir)
        previous = self._read_raw_state() if self.state_path.exists() else {}
        prev_services = previous.get("services", {})
        services_snapshot: dict[str, Any] = {}
        for name in stack:
            snap = self._capture_live_service_snapshot(name)
            snap["restart_count"] = int(prev_services.get(name, {}).get("restart_count", 0))
            services_snapshot[name] = snap
        self._write_raw_state({"services": services_snapshot})

    def _read_raw_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            self.sync_state()
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _write_raw_state(self, state: dict[str, Any]) -> None:
        self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def _evaluate(self) -> tuple[list[ServiceStatus], dict[str, list[str]], dict[str, dict[str, Any]]]:
        raw = self._read_raw_state()
        snapshots: dict[str, dict[str, Any]] = raw.get("services", {})

        statuses: dict[str, ServiceStatus] = {}
        logs: dict[str, list[str]] = {}

        # 1. Evaluate postgres
        pg = snapshots.get("postgres", {})
        pg_env = pg.get("env", {})
        pg_db = pg_env.get("POSTGRES_DB", "")
        pg_user = pg_env.get("POSTGRES_USER", "")
        pg_pw = pg_env.get("POSTGRES_PASSWORD", "")
        if pg_db and pg_user and pg_pw:
            statuses["postgres"] = ServiceStatus(
                name="postgres",
                state="running",
                health="healthy",
                image=pg.get("image", ""),
                ports=pg.get("ports", []),
                restart_count=pg.get("restart_count", 0),
                depends_on=pg.get("depends_on", []),
                message="accepting connections on port 5432",
            )
            logs["postgres"] = [
                "PostgreSQL init process complete; ready for start up.",
                "LOG:  database system is ready to accept connections",
            ]
        else:
            statuses["postgres"] = ServiceStatus(
                name="postgres",
                state="restarting",
                health="unhealthy",
                image=pg.get("image", ""),
                ports=pg.get("ports", []),
                restart_count=pg.get("restart_count", 0) + 1,
                depends_on=pg.get("depends_on", []),
                message="POSTGRES_PASSWORD/POSTGRES_USER/POSTGRES_DB missing",
            )
            logs["postgres"] = [
                "Error: Database is uninitialized and superuser password is not specified."
            ]

        # 2. Evaluate redis (RQ tasks)
        rd = snapshots.get("redis", {})
        rd_pw = rd.get("env", {}).get("REDIS_PASSWORD", "")
        if rd_pw:
            statuses["redis"] = ServiceStatus(
                name="redis",
                state="running",
                health="healthy",
                image=rd.get("image", ""),
                ports=rd.get("ports", []),
                restart_count=rd.get("restart_count", 0),
                depends_on=rd.get("depends_on", []),
                message="Ready to accept connections tcp (Valkey)",
            )
            logs["redis"] = ["* Ready to accept connections tcp"]
        else:
            statuses["redis"] = ServiceStatus(
                name="redis",
                state="restarting",
                health="unhealthy",
                image=rd.get("image", ""),
                ports=rd.get("ports", []),
                restart_count=rd.get("restart_count", 0) + 1,
                depends_on=rd.get("depends_on", []),
                message="REDIS_PASSWORD is empty",
            )
            logs["redis"] = ["FATAL: REDIS_PASSWORD is empty; valkey-server cannot start"]

        # 3. Evaluate redis-cache
        rc = snapshots.get("redis-cache", {})
        rc_pw = rc.get("env", {}).get("REDIS_PASSWORD", "")
        if rc_pw:
            statuses["redis-cache"] = ServiceStatus(
                name="redis-cache",
                state="running",
                health="healthy",
                image=rc.get("image", ""),
                ports=rc.get("ports", []),
                restart_count=rc.get("restart_count", 0),
                depends_on=rc.get("depends_on", []),
                message="Ready to accept connections tcp (Valkey cache)",
            )
            logs["redis-cache"] = ["* Ready to accept connections tcp"]
        else:
            statuses["redis-cache"] = ServiceStatus(
                name="redis-cache",
                state="restarting",
                health="unhealthy",
                image=rc.get("image", ""),
                ports=rc.get("ports", []),
                restart_count=rc.get("restart_count", 0) + 1,
                depends_on=rc.get("depends_on", []),
                message="REDIS_PASSWORD is empty",
            )
            logs["redis-cache"] = ["FATAL: REDIS_PASSWORD is empty; valkey-server cannot start"]

        # 4. Evaluate netbox
        nb = snapshots.get("netbox", {})
        nb_env = nb.get("env", {})
        nb_logs: list[str] = ["🧬 loaded config '/etc/netbox/config/configuration.py'"]
        nb_errors: list[str] = []

        if nb_env.get("DB_POOL", "True").lower() == "true" and nb_env.get("DB_CONN_MAX_AGE", "0") != "0":
            nb_logs.append("⚠️ DB_POOL is enabled, forcing DB_CONN_MAX_AGE to 0.")

        # Check DB connectivity & auth
        if statuses["postgres"].health != "healthy":
            nb_errors.append("PostgreSQL container is unhealthy")
            nb_logs.extend(
                [
                    "psycopg.OperationalError: connection failed: connection refused",
                    "⏳ Waiting on DB... (0s / 30s)",
                    "❌ Waited 30s or more for the DB to become ready.",
                ]
            )
        elif (
            nb_env.get("DB_HOST", "postgres") != "postgres"
            or nb_env.get("DB_NAME") != pg_db
            or nb_env.get("DB_USER") != pg_user
            or nb_env.get("DB_PASSWORD") != pg_pw
        ):
            db_user = nb_env.get("DB_USER", "netbox")
            nb_errors.append(f'PostgreSQL password authentication failed for user "{db_user}"')
            nb_logs.extend(
                [
                    f'psycopg.OperationalError: connection failed: FATAL:  password authentication failed for user "{db_user}"',
                    "[ Use DB_WAIT_DEBUG=1 in netbox.env to print full traceback for errors here ]",
                    "⏳ Waiting on DB... (0s / 30s)",
                    "⏳ Waiting on DB... (3s / 30s)",
                    "❌ Waited 30s or more for the DB to become ready.",
                ]
            )
            logs["postgres"].append(
                f'FATAL:  password authentication failed for user "{db_user}"'
            )

        # Check EMAIL_USE_SSL / EMAIL_USE_TLS mutual exclusion
        email_ssl = nb_env.get("EMAIL_USE_SSL", "false").lower() == "true"
        email_tls = nb_env.get("EMAIL_USE_TLS", "false").lower() == "true"
        if email_ssl and email_tls:
            nb_errors.append("EMAIL_USE_TLS/EMAIL_USE_SSL are mutually exclusive")
            nb_logs.extend(
                [
                    "Traceback (most recent call last):",
                    '  File "/opt/netbox/netbox/netbox/settings.py", line 412, in <module>',
                    "django.core.exceptions.ImproperlyConfigured: EMAIL_USE_TLS/EMAIL_USE_SSL are mutually exclusive, so only set one of those settings to True.",
                ]
            )

        # Check redis-cache auth
        if statuses["redis-cache"].health != "healthy" or (
            nb_env.get("REDIS_CACHE_PASSWORD") != rc_pw
        ):
            nb_errors.append("Valkey cache authentication failed (WRONGPASS)")
            nb_logs.extend(
                [
                    "django_redis.exceptions.ConnectionInterrupted: WRONGPASS invalid username-password pair or user is disabled.",
                    "ERROR: Failed to connect to redis-cache:6379",
                ]
            )

        granian_port = int(nb.get("granian_port", 8080))
        if not nb_errors:
            nb_logs.extend(
                [
                    "✅ Initialisation is done.",
                    f"[INFO] Starting granian (WSGI) listening on 0.0.0.0:{granian_port} (workers=4)",
                    f'[INFO] Healthcheck curl -sf "http://localhost:{granian_port}/login/" -> 200 OK',
                ]
            )
            statuses["netbox"] = ServiceStatus(
                name="netbox",
                state="running",
                health="healthy",
                image=nb.get("image", ""),
                ports=nb.get("ports", []),
                restart_count=nb.get("restart_count", 0),
                depends_on=nb.get("depends_on", []),
                message=f"Granian WSGI serving on container port {granian_port}",
            )
        else:
            statuses["netbox"] = ServiceStatus(
                name="netbox",
                state="restarting",
                health="unhealthy",
                image=nb.get("image", ""),
                ports=nb.get("ports", []),
                restart_count=nb.get("restart_count", 0) + 1,
                depends_on=nb.get("depends_on", []),
                message="; ".join(nb_errors),
            )
        logs["netbox"] = nb_logs

        # 5. Evaluate netbox-worker
        wk = snapshots.get("netbox-worker", {})
        wk_env = wk.get("env", {})
        if statuses["netbox"].health != "healthy":
            statuses["netbox-worker"] = ServiceStatus(
                name="netbox-worker",
                state="created",
                health="unhealthy",
                image=wk.get("image", ""),
                ports=wk.get("ports", []),
                restart_count=wk.get("restart_count", 0),
                depends_on=wk.get("depends_on", []),
                message="Waiting for dependency 'netbox' to become healthy",
            )
            logs["netbox-worker"] = [
                "dependency failed to start: container netbox is unhealthy (condition: service_healthy)"
            ]
        elif statuses["redis"].health != "healthy" or wk_env.get("REDIS_PASSWORD") != rd_pw:
            statuses["netbox-worker"] = ServiceStatus(
                name="netbox-worker",
                state="restarting",
                health="unhealthy",
                image=wk.get("image", ""),
                ports=wk.get("ports", []),
                restart_count=wk.get("restart_count", 0) + 1,
                depends_on=wk.get("depends_on", []),
                message="RQ worker Redis authentication failed (WRONGPASS)",
            )
            logs["netbox-worker"] = [
                "🧬 loaded config '/etc/netbox/config/configuration.py'",
                "Running: /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py rqworker",
                "redis.exceptions.AuthenticationError: WRONGPASS invalid username-password pair or user is disabled.",
            ]
        else:
            statuses["netbox-worker"] = ServiceStatus(
                name="netbox-worker",
                state="running",
                health="healthy",
                image=wk.get("image", ""),
                ports=wk.get("ports", []),
                restart_count=wk.get("restart_count", 0),
                depends_on=wk.get("depends_on", []),
                message="rqworker listening on high, default, low",
            )
            logs["netbox-worker"] = [
                "🧬 loaded config '/etc/netbox/config/configuration.py'",
                "INFO:rq.worker:Worker rq:worker:netbox-worker started, version 1.16.2",
                "INFO:rq.worker:Listening on high, default, low...",
            ]

        ordered_names = [n for n in ("netbox", "netbox-worker", "postgres", "redis", "redis-cache") if n in statuses]
        for extra in statuses:
            if extra not in ordered_names:
                ordered_names.append(extra)
        return [statuses[n] for n in ordered_names], logs, snapshots

    def list_services(self) -> list[ServiceStatus]:
        statuses, _, _ = self._evaluate()
        return statuses

    def get_logs(self, service: str, tail: int = 80) -> str:
        _, logs, snapshots = self._evaluate()
        if service not in snapshots:
            raise ValueError(f"Unknown service '{service}'. Available: {sorted(snapshots)}")
        lines = logs.get(service, [])
        return "\n".join(lines[-tail:])

    def inspect_service(self, service: str) -> dict[str, Any]:
        statuses, _, snapshots = self._evaluate()
        if service not in snapshots:
            raise ValueError(f"Unknown service '{service}'. Available: {sorted(snapshots)}")
        status = next(s for s in statuses if s.name == service)
        snap = snapshots[service]
        return redact_dict(
            {
                "service": service,
                "status": status.model_dump(),
                "image": snap.get("image"),
                "ports": snap.get("ports"),
                "depends_on": snap.get("depends_on"),
                "env_files": snap.get("env_files"),
                "granian_port": snap.get("granian_port"),
                "restarted_at": snap.get("restarted_at"),
                "environment": snap.get("env", {}),
            }
        )

    def restart_service(self, service: str, recreate: bool = True) -> ServiceStatus:
        raw = self._read_raw_state()
        snapshots = raw.get("services", {})
        if service not in snapshots:
            raise ValueError(f"Unknown service '{service}'. Available: {sorted(snapshots)}")

        prev_count = int(snapshots[service].get("restart_count", 0))
        fresh = self._capture_live_service_snapshot(service)
        fresh["restart_count"] = prev_count + 1
        snapshots[service] = fresh

        # If netbox is recreated and netbox-worker depends on it, refresh worker snapshot when netbox recovers
        if service == "netbox" and "netbox-worker" in snapshots:
            wk_fresh = self._capture_live_service_snapshot("netbox-worker")
            wk_fresh["restart_count"] = int(snapshots["netbox-worker"].get("restart_count", 0))
            snapshots["netbox-worker"] = wk_fresh

        raw["services"] = snapshots
        self._write_raw_state(raw)

        statuses, _, _ = self._evaluate()
        return next(s for s in statuses if s.name == service)

    def probe_http_health(self, url: str = "http://localhost:8000/login/") -> HttpProbeResult:
        statuses, _, snapshots = self._evaluate()
        parsed = urlparse(url)
        requested_port = parsed.port or (443 if parsed.scheme == "https" else 80)

        nb_status = next((s for s in statuses if s.name == "netbox"), None)
        nb_snap = snapshots.get("netbox", {})
        granian_port = int(nb_snap.get("granian_port", 8080))
        ports = nb_snap.get("ports", [])

        if nb_status is None or nb_status.health != "healthy":
            return HttpProbeResult(
                url=url,
                ok=False,
                status_code=None,
                latency_ms=4.2,
                error=f"Connection refused: netbox container is {nb_status.state if nb_status else 'missing'} ({nb_status.message if nb_status else ''})",
            )

        matched_target: int | None = None
        for spec in ports:
            parsed_map = parse_port_mapping(spec)
            if parsed_map and parsed_map[0] == requested_port:
                matched_target = parsed_map[1]
                break

        if matched_target is None:
            return HttpProbeResult(
                url=url,
                ok=False,
                status_code=None,
                latency_ms=2.1,
                error=f"No published host port {requested_port} found on netbox service (configured ports={ports})",
            )

        if matched_target != granian_port:
            return HttpProbeResult(
                url=url,
                ok=False,
                status_code=None,
                latency_ms=3.4,
                error=(
                    f"Connection reset by peer: host port {requested_port} forwards to container port "
                    f"{matched_target}, but Granian is listening on container port {granian_port}!"
                ),
            )

        return HttpProbeResult(
            url=url,
            ok=True,
            status_code=200,
            latency_ms=11.8,
            body_snippet="<title>Log in | NetBox</title>",
        )
