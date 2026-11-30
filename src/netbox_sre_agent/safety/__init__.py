"""Safety utilities: redaction, backups, path guards, and HITL policy."""

from netbox_sre_agent.safety.backup import BackupManager
from netbox_sre_agent.safety.policy import PathGuard, PolicyDecision, SafetyPolicy
from netbox_sre_agent.safety.redactor import (
    is_sensitive_key,
    mask_secret_value,
    redact_dict,
    redact_env_content,
    redact_text,
    secret_fingerprint,
)

__all__ = [
    "BackupManager",
    "PathGuard",
    "PolicyDecision",
    "SafetyPolicy",
    "is_sensitive_key",
    "mask_secret_value",
    "redact_dict",
    "redact_env_content",
    "redact_text",
    "secret_fingerprint",
]
