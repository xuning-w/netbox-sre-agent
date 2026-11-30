"""Abstract runtime adapter interface for Sandbox and Docker Compose modes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from netbox_sre_agent.models import HttpProbeResult, ServiceStatus


class RuntimeAdapter(ABC):
    """Unified interface for observing and managing a netbox-docker stack."""

    name: str

    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir.resolve()

    @abstractmethod
    def list_services(self) -> list[ServiceStatus]:
        """Return status for all services in the stack."""

    @abstractmethod
    def get_logs(self, service: str, tail: int = 80) -> str:
        """Return recent logs for a service."""

    @abstractmethod
    def inspect_service(self, service: str) -> dict[str, Any]:
        """Return detailed inspection info (redacted) for a service."""

    @abstractmethod
    def restart_service(self, service: str, recreate: bool = True) -> ServiceStatus:
        """Recreate/restart a service so disk config changes take effect."""

    @abstractmethod
    def probe_http_health(self, url: str = "http://localhost:8000/login/") -> HttpProbeResult:
        """Probe the external HTTP endpoint exposed by NetBox."""

    def sync_state(self) -> None:
        """Synchronize runtime snapshot with current disk files (used after fault injection)."""
        return None
