"""FastAPI web console backend for NetBox SRE Agent."""

from netbox_sre_agent.web.app import create_app

__all__ = ["create_app"]
