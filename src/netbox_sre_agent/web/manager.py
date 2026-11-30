"""Background run session manager with SSE streaming and interactive HITL approval."""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from netbox_sre_agent.agent.orchestrator import SREAgentOrchestrator
from netbox_sre_agent.config import load_settings, resolve_llm_config
from netbox_sre_agent.llm.client import LLMClient, OpenAICompatibleClient
from netbox_sre_agent.models import RemediationProposal, ToolRisk, TraceEvent
from netbox_sre_agent.runtime import (
    DockerRuntime,
    RuntimeAdapter,
    SandboxRuntime,
    ensure_netbox_workspace,
)
from netbox_sre_agent.runtime.compose_parser import detect_granian_port, parse_compose_stack
from netbox_sre_agent.safety.backup import BackupManager
from netbox_sre_agent.safety.policy import SafetyPolicy
from netbox_sre_agent.scenarios import inject_scenario
from netbox_sre_agent.tools import build_default_registry, run_config_audit


def build_runtime(runtime_name: str, workspace_dir: Path) -> RuntimeAdapter:
    """Instantiate SandboxRuntime or DockerRuntime for `workspace_dir`."""
    if runtime_name == "sandbox":
        return SandboxRuntime(workspace_dir)
    if runtime_name == "docker":
        return DockerRuntime(workspace_dir)
    raise ValueError(f"Unsupported runtime '{runtime_name}'. Choose 'sandbox' or 'docker'.")


def collect_stack_state(
    workspace_dir: Path,
    runtime_name: str = "sandbox",
    http_url: str = "http://localhost:8000/login/",
) -> dict[str, Any]:
    """Collect a unified snapshot of services, HTTP probe, audit findings, topology, and backups."""
    ws = ensure_netbox_workspace(workspace_dir)
    rt = build_runtime(runtime_name, ws)
    services = rt.list_services()
    http_probe = rt.probe_http_health(http_url)
    findings = run_config_audit(ws)
    stack = parse_compose_stack(ws)
    granian_port = detect_granian_port(ws)
    backups = BackupManager(ws).list_backups()
    all_healthy = all(s.state == "running" and s.health != "unhealthy" for s in services)

    return {
        "runtime": rt.name,
        "workspace_dir": str(ws),
        "all_healthy": all_healthy,
        "services": [s.model_dump() for s in services],
        "http_probe": http_probe.model_dump(),
        "audit_findings": [f.model_dump() for f in findings],
        "topology": {
            "granian_port": granian_port,
            "services": stack,
        },
        "backups": backups,
    }


@dataclass(slots=True)
class PendingApproval:
    """Represents a blocking HITL approval request awaiting user input via HTTP."""

    approval_id: str
    tool_name: str
    risk: ToolRisk
    arguments: dict[str, Any]
    event: threading.Event = field(default_factory=threading.Event)
    approved: bool | None = None


@dataclass(slots=True)
class SSEMessage:
    """Structured event pushed into SSE replay buffer and live subscriber queues."""

    event_type: str
    data: dict[str, Any]


class WebRunSession:
    """Runs `SREAgentOrchestrator` in a background thread and broadcasts SSE events."""

    def __init__(
        self,
        session_id: str,
        workspace_dir: Path,
        runs_dir: Path,
        http_probe_url: str,
        runtime_name: str,
        scenario: str | None,
        goal: str,
        auto_approve: bool,
        dry_run: bool,
        provider: str | None = None,
        model: str | None = None,
        max_steps: int = 16,
        llm_override: LLMClient | None = None,
    ) -> None:
        self.session_id = session_id
        self.workspace_dir = workspace_dir
        self.runs_dir = runs_dir
        self.http_probe_url = http_probe_url
        self.runtime_name = runtime_name
        self.scenario = scenario
        self.goal = goal
        self.auto_approve = auto_approve
        self.dry_run = dry_run
        self.provider = provider
        self.model = model
        self.max_steps = max_steps
        self.llm_override = llm_override

        self._lock = threading.Lock()
        self._history: list[SSEMessage] = []
        self._subscribers: list[queue.Queue[SSEMessage | None]] = []
        self._pending_approvals: dict[str, PendingApproval] = {}
        self.finished = False

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        """Broadcast an SSE message to history and all active subscriber queues."""
        msg = SSEMessage(event_type=event_type, data=data)
        with self._lock:
            self._history.append(msg)
            for q in self._subscribers:
                q.put(msg)

    def close_stream(self) -> None:
        """Mark session complete and notify subscribers with sentinel `None`."""
        with self._lock:
            self.finished = True
            for q in self._subscribers:
                q.put(None)

    def subscribe(self) -> queue.Queue[SSEMessage | None]:
        """Register an SSE subscriber and prefill with historical events."""
        q: queue.Queue[SSEMessage | None] = queue.Queue()
        with self._lock:
            for item in self._history:
                q.put(item)
            if self.finished:
                q.put(None)
            else:
                self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[SSEMessage | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def resolve_approval(self, approval_id: str, approved: bool) -> bool:
        """Resolve a waiting HITL request from the frontend."""
        with self._lock:
            pending = self._pending_approvals.get(approval_id)
        if pending is None:
            return False
        pending.approved = approved
        pending.event.set()
        return True

    def _hitl_callback(
        self, tool_name: str, risk: ToolRisk, args: dict[str, Any]
    ) -> bool:
        approval_id = uuid4().hex[:10]
        pending = PendingApproval(
            approval_id=approval_id,
            tool_name=tool_name,
            risk=risk,
            arguments=args,
        )
        with self._lock:
            self._pending_approvals[approval_id] = pending

        self.publish(
            "hitl_request",
            {
                "approval_id": approval_id,
                "tool": tool_name,
                "risk": risk.value,
                "arguments": args,
            },
        )

        # Wait up to 300s for operator decision in browser
        signaled = pending.event.wait(timeout=300.0)
        approved = bool(pending.approved) if signaled else False
        self.publish(
            "hitl_resolved",
            {
                "approval_id": approval_id,
                "tool": tool_name,
                "approved": approved,
                "timed_out": not signaled,
            },
        )
        return approved

    def start(self) -> None:
        thread = threading.Thread(target=self._run_worker, daemon=True)
        thread.start()

    def _run_worker(self) -> None:
        try:
            ws = ensure_netbox_workspace(self.workspace_dir)
            rt = build_runtime(self.runtime_name, ws)
            effective_goal = self.goal
            if self.scenario:
                spec = inject_scenario(ws, self.scenario, runtime=rt)
                if not effective_goal:
                    effective_goal = spec.default_goal

            # Emit initial workspace state after optional scenario injection
            self.publish(
                "state_update",
                collect_stack_state(ws, self.runtime_name, self.http_probe_url),
            )

            if self.llm_override is not None:
                llm_client = self.llm_override
                provider_name = self.provider or "mock"
                model_name = self.model or "mock-sre"
            else:
                llm_cfg = resolve_llm_config(provider=self.provider, model=self.model)
                llm_client = OpenAICompatibleClient(llm_cfg)
                provider_name = llm_cfg.provider
                model_name = llm_cfg.model

            proposals: list[RemediationProposal] = []
            backups: list[dict[str, Any]] = []
            policy = SafetyPolicy(
                auto_approve=self.auto_approve,
                dry_run=self.dry_run,
                approval_callback=self._hitl_callback,
            )
            registry = build_default_registry(
                project_dir=ws,
                runtime=rt,
                policy=policy,
                recorded_proposals=proposals,
                recorded_backups=backups,
                default_http_url=self.http_probe_url,
            )

            def _on_event(ev: TraceEvent) -> None:
                self.publish("trace_event", ev.model_dump())
                if ev.event_type == "tool_result" and ev.data.get("ok"):
                    tool = ev.data.get("tool")
                    if tool in {
                        "sync_env_secret",
                        "patch_env_file",
                        "patch_compose_override",
                        "restart_service",
                        "rollback_change",
                    }:
                        self.publish(
                            "state_update",
                            collect_stack_state(ws, self.runtime_name, self.http_probe_url),
                        )

            orchestrator = SREAgentOrchestrator(
                llm=llm_client,
                registry=registry,
                runtime=rt,
                project_dir=ws,
                runs_dir=self.runs_dir,
                provider_name=provider_name,
                model_name=model_name,
                recorded_proposals=proposals,
                recorded_backups=backups,
                max_steps=self.max_steps,
                http_probe_url=self.http_probe_url,
                on_event=_on_event,
            )

            result = orchestrator.run(goal=effective_goal, scenario=self.scenario)
            self.publish(
                "state_update",
                collect_stack_state(ws, self.runtime_name, self.http_probe_url),
            )
            self.publish("done", result.model_dump())
        except Exception as exc:
            self.publish("error", {"message": f"{type(exc).__name__}: {exc}"})
        finally:
            self.close_stream()


class WebSessionManager:
    """Manages active `WebRunSession` instances."""

    def __init__(
        self,
        workspace_dir: Path | None = None,
        runs_dir: Path | None = None,
        llm_override: LLMClient | None = None,
    ) -> None:
        settings = load_settings(workspace_dir=workspace_dir, runs_dir=runs_dir)
        self.workspace_dir = settings.workspace_dir
        self.runs_dir = settings.runs_dir
        self.http_probe_url = settings.http_probe_url
        self.llm_override = llm_override
        self._sessions: dict[str, WebRunSession] = {}
        self._lock = threading.Lock()

    def create_session(
        self,
        runtime: str = "sandbox",
        scenario: str | None = None,
        goal: str = "",
        auto_approve: bool = False,
        dry_run: bool = False,
        provider: str | None = None,
        model: str | None = None,
        max_steps: int = 16,
    ) -> WebRunSession:
        session_id = uuid4().hex[:12]
        session = WebRunSession(
            session_id=session_id,
            workspace_dir=self.workspace_dir,
            runs_dir=self.runs_dir,
            http_probe_url=self.http_probe_url,
            runtime_name=runtime,
            scenario=scenario,
            goal=goal,
            auto_approve=auto_approve,
            dry_run=dry_run,
            provider=provider,
            model=model,
            max_steps=max_steps,
            llm_override=self.llm_override,
        )
        with self._lock:
            self._sessions[session_id] = session
        session.start()
        return session

    def get_session(self, session_id: str) -> WebRunSession | None:
        with self._lock:
            return self._sessions.get(session_id)
