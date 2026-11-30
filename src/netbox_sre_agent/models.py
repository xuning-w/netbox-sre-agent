"""Core Pydantic v2 data models for NetBox SRE Agent."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolRisk(StrEnum):
    """Risk classification for tool execution and HITL gating."""

    READ_ONLY = "READ_ONLY"
    LOW_RISK_MUTATION = "LOW_RISK_MUTATION"
    HIGH_RISK_MUTATION = "HIGH_RISK_MUTATION"


class WorkflowPhase(StrEnum):
    """Closed-loop SRE workflow phases."""

    DETECT = "DETECT"
    DIAGNOSE = "DIAGNOSE"
    PROPOSE = "PROPOSE"
    REMEDIATE = "REMEDIATE"
    VERIFY = "VERIFY"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ServiceStatus(BaseModel):
    """Runtime status of a single docker-compose service."""

    name: str
    state: str  # running, restarting, created, exited, stopped
    health: str  # healthy, unhealthy, starting, none
    image: str
    ports: list[str] = Field(default_factory=list)
    restart_count: int = 0
    depends_on: list[str] = Field(default_factory=list)
    message: str = ""


class HttpProbeResult(BaseModel):
    """Result of probing the NetBox HTTP endpoint."""

    url: str
    ok: bool
    status_code: int | None = None
    latency_ms: float = 0.0
    error: str | None = None
    body_snippet: str = ""


class AuditFinding(BaseModel):
    """Structured finding produced by cross-file NetBox config auditing."""

    id: str
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    category: str
    file: str
    key: str | None = None
    summary: str
    evidence: str
    recommendation: str


class RemediationProposal(BaseModel):
    """Structured remediation plan proposed before mutating infrastructure."""

    summary: str
    root_cause: str
    affected_services: list[str]
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    planned_actions: list[str]
    rollback_plan: str
    verification_plan: str
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class TraceEvent(BaseModel):
    """Single JSONL trace event recorded during an agent run."""

    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    step: int
    phase: WorkflowPhase
    event_type: str
    data: dict[str, Any] = Field(default_factory=dict)


class RunResult(BaseModel):
    """Final outcome of an autonomous closed-loop SRE run."""

    run_id: str
    scenario: str | None = None
    runtime: str
    provider: str
    model: str
    goal: str
    success: bool
    final_phase: WorkflowPhase
    steps: int
    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    tool_calls_count: int = 0
    proposals: list[RemediationProposal] = Field(default_factory=list)
    actions_taken: list[dict[str, Any]] = Field(default_factory=list)
    final_summary: str
    trace_path: str
    postmortem_path: str
