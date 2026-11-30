"""Read-only observation tools for inspecting services, logs, files, and HTTP health."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from netbox_sre_agent.models import ToolRisk
from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.safety.policy import PathGuard
from netbox_sre_agent.safety.redactor import redact_env_content
from netbox_sre_agent.tools.registry import ToolDefinition, ToolRegistry


class EmptyArgs(BaseModel):
    """No arguments required."""


class GetServiceLogsArgs(BaseModel):
    service: str = Field(description="Service name, e.g. 'netbox', 'netbox-worker', 'postgres'.")
    tail: int = Field(default=60, ge=1, le=300, description="Number of trailing log lines to return.")


class InspectServiceArgs(BaseModel):
    service: str = Field(description="Service name to inspect.")


class ReadProjectFileArgs(BaseModel):
    path: str = Field(
        description="Relative file path inside netbox-docker, e.g. 'env/netbox.env' or 'docker-compose.override.yml'."
    )
    start_line: int = Field(default=1, ge=1, description="1-based start line.")
    end_line: int = Field(default=150, ge=1, le=400, description="1-based inclusive end line.")


class ProbeHttpHealthArgs(BaseModel):
    url: str = Field(
        default="http://localhost:8000/login/",
        description="HTTP URL to probe for NetBox external availability.",
    )


def register_observe_tools(
    registry: ToolRegistry,
    runtime: RuntimeAdapter,
    path_guard: PathGuard,
    default_http_url: str = "http://localhost:8000/login/",
) -> None:
    """Register all read-only observation tools."""

    def _list_services(_: EmptyArgs) -> dict[str, Any]:
        services = runtime.list_services()
        unhealthy = [s.name for s in services if s.state != "running" or s.health == "unhealthy"]
        return {
            "runtime": runtime.name,
            "all_healthy": len(unhealthy) == 0,
            "unhealthy_services": unhealthy,
            "services": [s.model_dump() for s in services],
        }

    def _get_service_logs(args: GetServiceLogsArgs) -> dict[str, Any]:
        text = runtime.get_logs(args.service, tail=args.tail)
        return {"service": args.service, "tail": args.tail, "logs": text}

    def _inspect_service(args: InspectServiceArgs) -> dict[str, Any]:
        return runtime.inspect_service(args.service)

    def _read_project_file(args: ReadProjectFileArgs) -> dict[str, Any]:
        target = path_guard.resolve(args.path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: '{args.path}'")
        raw = target.read_text(encoding="utf-8")
        redacted = args.path.endswith(".env") or "/env/" in f"/{args.path}"
        content = redact_env_content(raw) if redacted else raw
        lines = content.splitlines()
        start_idx = max(0, args.start_line - 1)
        end_idx = min(len(lines), args.end_line)
        numbered = [
            f"{idx + 1}: {line}" for idx, line in enumerate(lines[start_idx:end_idx], start=start_idx)
        ]
        return {
            "path": args.path,
            "redacted": redacted,
            "total_lines": len(lines),
            "start_line": start_idx + 1,
            "end_line": end_idx,
            "content": "\n".join(numbered),
        }

    def _probe_http_health(args: ProbeHttpHealthArgs) -> dict[str, Any]:
        url = args.url or default_http_url
        return runtime.probe_http_health(url).model_dump()

    registry.register(
        ToolDefinition(
            name="list_services",
            description=(
                "List all services in the netbox-docker Compose stack with their current container "
                "state, healthcheck status, ports, restart counts, and dependencies."
            ),
            args_model=EmptyArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_list_services,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_service_logs",
            description=(
                "Fetch recent container logs (secrets redacted) for a service such as 'netbox', "
                "'netbox-worker', 'postgres', 'redis', or 'redis-cache'."
            ),
            args_model=GetServiceLogsArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_get_service_logs,
        )
    )
    registry.register(
        ToolDefinition(
            name="inspect_service",
            description=(
                "Inspect a service's runtime configuration, ports, env_files, dependencies, and "
                "redacted environment variables."
            ),
            args_model=InspectServiceArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_inspect_service,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_project_file",
            description=(
                "Read a file inside the netbox-docker workspace (e.g. 'docker-compose.override.yml', "
                "'docker/launch-netbox.sh', 'env/netbox.env'). Secret values in .env files are "
                "automatically masked with SHA-256 fingerprints."
            ),
            args_model=ReadProjectFileArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_read_project_file,
        )
    )
    registry.register(
        ToolDefinition(
            name="probe_http_health",
            description=(
                "Send an HTTP health probe to the external NetBox URL (default http://localhost:8000/login/) "
                "to verify end-to-end user accessibility."
            ),
            args_model=ProbeHttpHealthArgs,
            risk=ToolRisk.READ_ONLY,
            handler=_probe_http_health,
        )
    )
