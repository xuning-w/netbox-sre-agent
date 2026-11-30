"""Background run session manager with SSE streaming, rate limiting, and HITL approval."""

from __future__ import annotations

import os
import queue
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from netbox_sre_agent.agent.orchestrator import SREAgentOrchestrator
from netbox_sre_agent.config import load_settings, resolve_llm_config
from netbox_sre_agent.llm.client import LLMClient, OpenAICompatibleClient
from netbox_sre_agent.llm.demo_llm import DemoSimulatedLLM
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

EngineMode = Literal["live", "simulated"]


def is_demo_mode_enabled() -> bool:
    """Return True when NETBOX_DEMO_MODE is enabled for public hosted demos."""
    return os.getenv("NETBOX_DEMO_MODE", "").strip().lower() in {"1", "true", "yes", "on"}


def get_demo_rate_limit_per_hour() -> int:
    """Return max live LLM runs allowed per client IP per hour in demo mode."""
    raw = os.getenv("NETBOX_RATE_LIMIT_PER_HOUR", "15").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 15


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


class SlidingWindowRateLimiter:
    """Thread-safe sliding window rate limiter keyed by client IP."""

    def __init__(self, window_seconds: float = 3600.0) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str, limit: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False, 0
            bucket.append(now)
            return True, limit - len(bucket)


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
        engine: EngineMode = "live",
        provider: str | None = None,
        model: str | None = None,
        max_steps: int = 16,
        llm_override: LLMClient | None = None,
        demo_step_delay: float = 0.45,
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
        self.engine = engine
        self.provider = provider
        self.model = model
        self.max_steps = max_steps
        self.llm_override = llm_override
        self.demo_step_delay = demo_step_delay

        self._lock = threading.Lock()
        self._history: list[SSEMessage] = []
        self._subscribers: list[queue.Queue[SSEMessage | None]] = []
        self._pending_approvals: dict[str, PendingApproval] = {}
        self._cancelled = False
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
            if not self._subscribers and not self.finished:
                # Browser tab closed or refreshed: release any waiting HITL gate immediately
                for pending in self._pending_approvals.values():
                    if not pending.event.is_set():
                        pending.approved = False
                        pending.event.set()

    def cancel(self) -> None:
        """Cancel this session and unblock any waiting HITL approval."""
        with self._lock:
            self._cancelled = True
            for pending in self._pending_approvals.values():
                if not pending.event.is_set():
                    pending.approved = False
                    pending.event.set()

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
        with self._lock:
            if self._cancelled:
                return False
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

        # Wait up to 90s for operator decision in browser
        signaled = pending.event.wait(timeout=90.0)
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
            elif self.engine == "simulated":
                llm_client = DemoSimulatedLLM(step_delay=self.demo_step_delay)
                provider_name = "simulated"
                model_name = "demo-sre-engine"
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
        demo_mode: bool | None = None,
        rate_limit_per_hour: int | None = None,
        demo_step_delay: float = 0.45,
    ) -> None:
        settings = load_settings(workspace_dir=workspace_dir, runs_dir=runs_dir)
        self.workspace_dir = settings.workspace_dir
        self.runs_dir = settings.runs_dir
        self.http_probe_url = settings.http_probe_url
        self.llm_override = llm_override
        self.demo_mode = is_demo_mode_enabled() if demo_mode is None else demo_mode
        self.rate_limit_per_hour = (
            get_demo_rate_limit_per_hour() if rate_limit_per_hour is None else rate_limit_per_hour
        )
        self.demo_step_delay = demo_step_delay
        self.rate_limiter = SlidingWindowRateLimiter(window_seconds=3600.0)
        self._sessions: dict[str, WebRunSession] = {}
        self._lock = threading.Lock()

    def has_active_session(self) -> bool:
        with self._lock:
            return any(not s.finished for s in self._sessions.values())

    def create_session(
        self,
        runtime: str = "sandbox",
        scenario: str | None = None,
        goal: str = "",
        auto_approve: bool = False,
        dry_run: bool = False,
        engine: EngineMode = "live",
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
            engine=engine,
            provider=provider,
            model=model,
            max_steps=min(max_steps, 14) if self.demo_mode else max_steps,
            llm_override=self.llm_override,
            demo_step_delay=self.demo_step_delay,
        )
        with self._lock:
            self._sessions[session_id] = session
        session.start()
        return session

    def get_session(self, session_id: str) -> WebRunSession | None:
        with self._lock:
            return self._sessions.get(session_id)
