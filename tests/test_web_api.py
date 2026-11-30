"""Tests for the FastAPI web backend, SSE stream, and interactive HITL approval bridge."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from netbox_sre_agent.llm import LLMResponse, ToolCallRequest
from netbox_sre_agent.web import create_app


class ScriptedWebMockLLM:
    """Deterministic LLM stub triggering a full closed loop including HITL approval."""

    def __init__(self, turns: list[LLMResponse]) -> None:
        self._turns = list(turns)
        self._idx = 0

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        if self._idx >= len(self._turns):
            return LLMResponse(content="Done.", tool_calls=[])
        resp = self._turns[self._idx]
        self._idx += 1
        return resp


def test_web_api_state_inject_redaction_and_traversal_guard(
    netbox_project: Path, tmp_path: Path
) -> None:
    subprocess.run(["git", "init"], cwd=netbox_project, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=netbox_project, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@test.local", "commit", "-m", "init"],
        cwd=netbox_project,
        check=True,
        capture_output=True,
    )

    app = create_app(workspace_dir=netbox_project, runs_dir=tmp_path / "runs")
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["workspace_ready"] is True

    scenarios = client.get("/api/scenarios")
    assert scenarios.status_code == 200
    assert len(scenarios.json()) == 4

    # Baseline healthy
    state = client.get("/api/state").json()
    assert state["all_healthy"] is True
    assert state["http_probe"]["ok"] is True

    # Inject fault
    injected = client.post("/api/scenarios/db-auth-drift/inject").json()
    assert injected["injected"] == "db-auth-drift"
    assert injected["state"]["all_healthy"] is False

    # Redacted file read never leaks rotated plaintext password
    file_resp = client.get("/api/files", params={"path": "env/postgres.env"})
    assert file_resp.status_code == 200
    body = file_resp.json()
    assert body["redacted"] is True
    assert "RotatedPgPass_2026!" not in body["content"]
    assert "<REDACTED:sha256:" in body["content"]

    # Path traversal blocked with 400
    bad_file = client.get("/api/files", params={"path": "../outside.txt"})
    assert bad_file.status_code == 400

    # Reset restores clean baseline
    reset_resp = client.post("/api/workspace/reset").json()
    assert reset_resp["state"]["all_healthy"] is True


def test_web_run_sse_stream_and_hitl_approval(
    netbox_project: Path, tmp_path: Path
) -> None:
    turns = [
        LLMResponse(
            content="Detecting and diagnosing.",
            tool_calls=[
                ToolCallRequest(id="1", name="list_services", arguments="{}"),
                ToolCallRequest(id="2", name="audit_netbox_config", arguments="{}"),
            ],
        ),
        LLMResponse(
            content="Proposing fix.",
            tool_calls=[
                ToolCallRequest(
                    id="3",
                    name="propose_remediation",
                    arguments=json.dumps(
                        {
                            "summary": "Sync DB_PASSWORD and recreate netbox",
                            "root_cause": "DB_PASSWORD mismatch",
                            "affected_services": ["netbox", "netbox-worker"],
                            "risk_level": "MEDIUM",
                            "planned_actions": ["sync_env_secret", "restart_service(netbox)"],
                            "rollback_plan": "rollback_change",
                            "verification_plan": "list_services + probe_http_health",
                        }
                    ),
                )
            ],
        ),
        LLMResponse(
            content="Syncing secret.",
            tool_calls=[
                ToolCallRequest(
                    id="4",
                    name="sync_env_secret",
                    arguments=json.dumps(
                        {
                            "source_file": "env/postgres.env",
                            "source_key": "POSTGRES_PASSWORD",
                            "target_file": "env/netbox.env",
                            "target_key": "DB_PASSWORD",
                            "reason": "Sync rotated password",
                        }
                    ),
                )
            ],
        ),
        LLMResponse(
            content="Recreating netbox.",
            tool_calls=[
                ToolCallRequest(
                    id="5",
                    name="restart_service",
                    arguments=json.dumps(
                        {"service": "netbox", "recreate": True, "reason": "Apply DB_PASSWORD"}
                    ),
                )
            ],
        ),
        LLMResponse(
            content="Verifying recovery.",
            tool_calls=[
                ToolCallRequest(id="6", name="list_services", arguments="{}"),
                ToolCallRequest(id="7", name="probe_http_health", arguments="{}"),
            ],
        ),
        LLMResponse(content="Resolved db-auth-drift via HITL approval.", tool_calls=[]),
    ]

    app = create_app(
        workspace_dir=netbox_project,
        runs_dir=tmp_path / "runs",
        llm_override=ScriptedWebMockLLM(turns),
    )
    client = TestClient(app)

    start_resp = client.post(
        "/api/runs",
        json={
            "scenario": "db-auth-drift",
            "runtime": "sandbox",
            "auto_approve": False,
            "dry_run": False,
        },
    )
    assert start_resp.status_code == 200
    session_id = start_resp.json()["session_id"]

    seen_events: list[str] = []
    done_payload: dict[str, Any] = {}

    with client.stream("GET", f"/api/runs/{session_id}/stream") as stream:
        assert "no-transform" in stream.headers.get("cache-control", "")
        current_event = ""
        for raw_line in stream.iter_lines():
            if not raw_line:
                continue
            if raw_line.startswith("event: "):
                current_event = raw_line[len("event: ") :]
                seen_events.append(current_event)
            elif raw_line.startswith("data: "):
                payload = json.loads(raw_line[len("data: ") :])
                if current_event == "hitl_request":
                    approve_resp = client.post(
                        f"/api/runs/{session_id}/approve/{payload['approval_id']}",
                        json={"approved": True},
                    )
                    assert approve_resp.status_code == 200
                elif current_event == "done":
                    done_payload = payload

    assert "hitl_request" in seen_events
    assert "done" in seen_events
    assert done_payload["success"] is True
    assert done_payload["final_phase"] == "COMPLETED"

    pm_resp = client.get(f"/api/runs/{done_payload['run_id']}/postmortem")
    assert pm_resp.status_code == 200
    assert "RESOLVED" in pm_resp.json()["markdown"]


def test_simulated_engine_and_demo_mode_guards(
    netbox_project: Path, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        "netbox_sre_agent.web.manager.resolve_llm_config",
        lambda **_: type("Cfg", (), {"provider": "mock", "model": "mock-live"})(),
    )
    monkeypatch.setattr(
        "netbox_sre_agent.web.manager.OpenAICompatibleClient",
        lambda *_: ScriptedWebMockLLM([LLMResponse(content="Dry run done", tool_calls=[])]),
    )
    app = create_app(
        workspace_dir=netbox_project,
        runs_dir=tmp_path / "runs",
        demo_mode=True,
        rate_limit_per_hour=1,
        demo_step_delay=0.0,
    )
    client = TestClient(app)

    health = client.get("/api/health").json()
    assert health["demo_mode"] is True
    assert health["rate_limit_per_hour"] == 1

    # Demo mode locks runtime to sandbox
    blocked_docker = client.get("/api/state", params={"runtime": "docker"})
    assert blocked_docker.status_code == 403

    # Simulated engine completes multi-fault scenario end-to-end without API key
    start_resp = client.post(
        "/api/runs",
        json={
            "scenario": "redis-email-misconfig",
            "runtime": "sandbox",
            "engine": "simulated",
            "auto_approve": True,
            "dry_run": False,
        },
    )
    assert start_resp.status_code == 200
    session_id = start_resp.json()["session_id"]

    done_payload: dict[str, Any] = {}
    with client.stream("GET", f"/api/runs/{session_id}/stream") as stream:
        assert "no-transform" in stream.headers.get("cache-control", "")
        current_event = ""
        for raw_line in stream.iter_lines():
            if not raw_line:
                continue
            if raw_line.startswith("event: "):
                current_event = raw_line[len("event: ") :]
            elif raw_line.startswith("data: ") and current_event == "done":
                done_payload = json.loads(raw_line[len("data: ") :])

    assert done_payload["success"] is True
    assert done_payload["provider"] == "simulated"
    assert done_payload["final_phase"] == "COMPLETED"

    # Rate limit enforced for live engine (limit=1)
    first_live = client.post(
        "/api/runs",
        json={
            "scenario": "db-auth-drift",
            "runtime": "sandbox",
            "engine": "live",
            "auto_approve": True,
        },
    )
    assert first_live.status_code == 200
    # Wait for first live stream to finish before testing rate limit
    with client.stream("GET", f"/api/runs/{first_live.json()['session_id']}/stream") as s:
        for _ in s.iter_lines():
            pass

    second_live = client.post(
        "/api/runs",
        json={
            "scenario": "db-auth-drift",
            "runtime": "sandbox",
            "engine": "live",
            "auto_approve": True,
        },
    )
    assert second_live.status_code == 429


def test_cancel_run_unblocks_waiting_hitl_session(
    netbox_project: Path, tmp_path: Path
) -> None:
    app = create_app(
        workspace_dir=netbox_project,
        runs_dir=tmp_path / "runs",
        demo_mode=True,
        demo_step_delay=0.0,
    )
    client = TestClient(app)

    start_resp = client.post(
        "/api/runs",
        json={
            "scenario": "db-auth-drift",
            "runtime": "sandbox",
            "engine": "simulated",
            "auto_approve": False,
        },
    )
    assert start_resp.status_code == 200
    session_id = start_resp.json()["session_id"]

    events_seen: list[str] = []
    with client.stream("GET", f"/api/runs/{session_id}/stream") as stream:
        current_event = ""
        for raw_line in stream.iter_lines():
            if not raw_line:
                continue
            if raw_line.startswith("event: "):
                current_event = raw_line[len("event: ") :]
                events_seen.append(current_event)
            elif raw_line.startswith("data: ") and current_event == "hitl_request":
                cancel_resp = client.post(f"/api/runs/{session_id}/cancel")
                assert cancel_resp.status_code == 200

    assert "hitl_request" in events_seen
    assert "done" in events_seen
