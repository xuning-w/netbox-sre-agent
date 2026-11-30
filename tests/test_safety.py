"""Tests for redaction, path guards, backups, rollback, and HITL safety policy."""

from __future__ import annotations

from pathlib import Path

import pytest

from netbox_sre_agent.models import ToolRisk
from netbox_sre_agent.safety import (
    BackupManager,
    PathGuard,
    SafetyPolicy,
    redact_env_content,
    secret_fingerprint,
)


def test_redact_env_content_masks_secrets_with_fingerprints() -> None:
    raw = (
        "# comment\n"
        "DB_HOST=postgres\n"
        "DB_PASSWORD=MyUltraSecretPassword!\n"
        "SECRET_KEY='quoted-secret'\n"
    )
    redacted = redact_env_content(raw)
    assert "MyUltraSecretPassword!" not in redacted
    assert "quoted-secret" not in redacted
    assert "DB_HOST=postgres" in redacted
    assert f"<REDACTED:{secret_fingerprint('MyUltraSecretPassword!')}>" in redacted
    assert f"<REDACTED:{secret_fingerprint('quoted-secret')}>" in redacted


def test_path_guard_blocks_traversal_and_git_internals(netbox_project: Path) -> None:
    guard = PathGuard(netbox_project)
    assert guard.resolve("env/netbox.env").is_file()
    with pytest.raises(ValueError):
        guard.resolve("../outside.txt")
    with pytest.raises(ValueError):
        guard.resolve("/etc/passwd")
    with pytest.raises(ValueError):
        guard.resolve(".git/config")


def test_backup_and_rollback_restores_exact_content(netbox_project: Path) -> None:
    manager = BackupManager(netbox_project)
    env_file = netbox_project / "env/netbox.env"
    original = env_file.read_text(encoding="utf-8")

    backup_id = manager.create_backup(env_file, reason="unit test")
    env_file.write_text("CORRUPTED=1\n", encoding="utf-8")
    assert env_file.read_text(encoding="utf-8") == "CORRUPTED=1\n"

    restored = manager.rollback(backup_id)
    assert restored["restored_file"] == "env/netbox.env"
    assert env_file.read_text(encoding="utf-8") == original


def test_safety_policy_enforces_proposal_dry_run_and_hitl() -> None:
    policy = SafetyPolicy(auto_approve=False, dry_run=False, approval_callback=lambda *_: False)
    # 1. Read-only always allowed
    assert policy.authorize("list_services", ToolRisk.READ_ONLY, {}).allowed

    # 2. Mutation blocked before proposal
    decision = policy.authorize("patch_env_file", ToolRisk.LOW_RISK_MUTATION, {})
    assert not decision.allowed
    assert "propose_remediation" in decision.reason

    # 3. After proposal, HITL callback rejecting blocks execution
    policy.mark_proposal_submitted()
    rejected = policy.authorize("patch_env_file", ToolRisk.LOW_RISK_MUTATION, {})
    assert not rejected.allowed
    assert "rejected" in rejected.reason.lower()

    # 4. Dry-run blocks mutations even if auto_approve=True
    dry_policy = SafetyPolicy(auto_approve=True, dry_run=True)
    dry_policy.mark_proposal_submitted()
    dry_decision = dry_policy.authorize("restart_service", ToolRisk.HIGH_RISK_MUTATION, {})
    assert not dry_decision.allowed
    assert dry_decision.dry_run_blocked
