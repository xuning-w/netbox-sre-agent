"""Tests for SandboxRuntime container lifecycle, audit findings, and fault scenarios."""

from __future__ import annotations

from pathlib import Path

from netbox_sre_agent.runtime import SandboxRuntime
from netbox_sre_agent.scenarios import inject_scenario, upsert_env_key
from netbox_sre_agent.tools import run_config_audit


def test_baseline_stack_is_healthy(netbox_project: Path) -> None:
    rt = SandboxRuntime(netbox_project)
    services = {s.name: s for s in rt.list_services()}
    assert set(services) == {"netbox", "netbox-worker", "postgres", "redis", "redis-cache"}
    assert all(s.state == "running" and s.health == "healthy" for s in services.values())
    probe = rt.probe_http_health("http://localhost:8000/login/")
    assert probe.ok
    assert probe.status_code == 200


def test_disk_edit_does_not_apply_until_service_restarted(netbox_project: Path) -> None:
    rt = SandboxRuntime(netbox_project)
    inject_scenario(netbox_project, "db-auth-drift", runtime=rt)

    # Confirm netbox and netbox-worker are unhealthy
    statuses = {s.name: s for s in rt.list_services()}
    assert statuses["netbox"].health == "unhealthy"
    assert statuses["netbox-worker"].state == "created"
    assert "password authentication failed" in rt.get_logs("netbox")

    # Fix disk file without restarting -> container must STILL be unhealthy!
    upsert_env_key(netbox_project / "env/netbox.env", "DB_PASSWORD", "RotatedPgPass_2026!")
    still_broken = {s.name: s for s in rt.list_services()}
    assert still_broken["netbox"].health == "unhealthy"

    # Restart/recreate netbox -> both netbox and dependent netbox-worker recover!
    restarted = rt.restart_service("netbox", recreate=True)
    assert restarted.health == "healthy"
    recovered = {s.name: s for s in rt.list_services()}
    assert recovered["netbox-worker"].health == "healthy"
    assert rt.probe_http_health().ok


def test_redis_email_misconfig_detected_by_logs_and_audit(netbox_project: Path) -> None:
    rt = SandboxRuntime(netbox_project)
    inject_scenario(netbox_project, "redis-email-misconfig", runtime=rt)

    findings = {f.id: f for f in run_config_audit(netbox_project)}
    assert "EMAIL_SSL_TLS_CONFLICT" in findings
    assert "REDIS_PASSWORD_MISMATCH" in findings
    assert "DB_POOL_CONN_MAX_AGE_CONFLICT" in findings

    logs = rt.get_logs("netbox")
    assert "EMAIL_USE_TLS/EMAIL_USE_SSL are mutually exclusive" in logs


def test_port_mapping_mismatch_fails_http_probe_even_when_containers_healthy(
    netbox_project: Path,
) -> None:
    rt = SandboxRuntime(netbox_project)
    inject_scenario(netbox_project, "port-mapping-mismatch", runtime=rt)

    statuses = {s.name: s for s in rt.list_services()}
    assert statuses["netbox"].health == "healthy"

    probe = rt.probe_http_health("http://localhost:8000/login/")
    assert not probe.ok
    assert "8080" in (probe.error or "")

    findings = {f.id: f for f in run_config_audit(netbox_project)}
    assert "PORT_MAPPING_MISMATCH" in findings
