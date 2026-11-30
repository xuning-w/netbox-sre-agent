"""Path traversal protection and Human-in-the-Loop (HITL) safety policies."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from netbox_sre_agent.models import ToolRisk

ApprovalCallback = Callable[[str, ToolRisk, dict[str, Any]], bool]


class PathGuard:
    """Restricts all file reads and writes to the NetBox project root."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()

    def resolve(self, relative_or_subpath: str) -> Path:
        """Resolve a relative path inside `root_dir`, rejecting escapes and `.git` mutations."""
        if not relative_or_subpath or relative_or_subpath.startswith("/"):
            raise ValueError(f"Path must be relative to workspace root: '{relative_or_subpath}'")
        candidate = (self.root_dir / relative_or_subpath).resolve()
        if not candidate.is_relative_to(self.root_dir):
            raise ValueError(f"Path traversal blocked: '{relative_or_subpath}'")
        rel_parts = candidate.relative_to(self.root_dir).parts
        if rel_parts and rel_parts[0] == ".git":
            raise ValueError("Direct access to .git internals is blocked.")
        return candidate


@dataclass(slots=True)
class PolicyDecision:
    """Outcome of evaluating a tool invocation against safety rules."""

    allowed: bool
    reason: str = ""
    dry_run_blocked: bool = False


class SafetyPolicy:
    """Enforces closed-loop ordering (proposal before mutation), dry-run, and HITL approval."""

    def __init__(
        self,
        auto_approve: bool = False,
        dry_run: bool = False,
        require_proposal_before_mutation: bool = True,
        approval_callback: ApprovalCallback | None = None,
    ) -> None:
        self.auto_approve = auto_approve
        self.dry_run = dry_run
        self.require_proposal_before_mutation = require_proposal_before_mutation
        self.approval_callback = approval_callback
        self.proposal_submitted = False

    def mark_proposal_submitted(self) -> None:
        """Record that a remediation proposal has been submitted."""
        self.proposal_submitted = True

    def authorize(
        self, tool_name: str, risk: ToolRisk, args: dict[str, Any]
    ) -> PolicyDecision:
        """Check whether a tool call may execute."""
        if risk == ToolRisk.READ_ONLY:
            return PolicyDecision(allowed=True)

        if self.require_proposal_before_mutation and not self.proposal_submitted:
            return PolicyDecision(
                allowed=False,
                reason=(
                    "Closed-loop policy violation: call `propose_remediation` with root cause, "
                    "risk level, rollback plan, and verification plan before executing any "
                    f"mutating tool (`{tool_name}`)."
                ),
            )

        if self.dry_run:
            return PolicyDecision(
                allowed=False,
                dry_run_blocked=True,
                reason=(
                    f"[DRY-RUN] Blocked mutating tool `{tool_name}` (risk={risk.value}). "
                    "Re-run without `--dry-run` to apply changes."
                ),
            )

        if self.auto_approve:
            return PolicyDecision(allowed=True, reason="auto-approved")

        if self.approval_callback is None:
            return PolicyDecision(
                allowed=False,
                reason=(
                    f"Tool `{tool_name}` requires human approval, but no approval handler is "
                    "configured and `--auto-approve` is disabled."
                ),
            )

        approved = self.approval_callback(tool_name, risk, args)
        if not approved:
            return PolicyDecision(
                allowed=False,
                reason=f"Operator rejected execution of `{tool_name}`.",
            )
        return PolicyDecision(allowed=True, reason="operator-approved")
