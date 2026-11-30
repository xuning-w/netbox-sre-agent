"""Secret redaction and SHA-256 fingerprinting utilities."""

from __future__ import annotations

import hashlib
import re
from typing import Any

SENSITIVE_KEY_TOKENS = (
    "PASSWORD",
    "SECRET",
    "TOKEN",
    "PEPPER",
    "API_KEY",
    "PRIVATE_KEY",
    "CREDENTIAL",
)

_ENV_LINE_RE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_INLINE_SECRET_RE = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|PEPPER|API_KEY|PRIVATE_KEY)[A-Z0-9_]*)=([^\s]+)"
)


def is_sensitive_key(key: str) -> bool:
    """Return True if an environment or config key likely holds a secret."""
    upper = key.upper()
    return any(token in upper for token in SENSITIVE_KEY_TOKENS)


def strip_env_quotes(raw_value: str) -> str:
    """Strip surrounding single or double quotes from an env value."""
    val = raw_value.strip()
    if len(val) >= 2 and ((val[0] == "'" and val[-1] == "'") or (val[0] == '"' and val[-1] == '"')):
        return val[1:-1]
    return val


def secret_fingerprint(value: str) -> str:
    """Return a short deterministic SHA-256 fingerprint without exposing plaintext."""
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return f"sha256:{digest}"


def mask_secret_value(value: str) -> str:
    """Mask a secret string with its SHA-256 fingerprint."""
    if not value:
        return "<EMPTY>"
    return f"<REDACTED:{secret_fingerprint(value)}>"


def redact_env_content(content: str) -> str:
    """Mask sensitive values in `.env` content while preserving comments and non-secret values."""
    out_lines: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue
        match = _ENV_LINE_RE.match(line)
        if not match:
            out_lines.append(line)
            continue
        prefix, key, raw_val = match.groups()
        if is_sensitive_key(key):
            unquoted = strip_env_quotes(raw_val)
            out_lines.append(f"{prefix}{key}={mask_secret_value(unquoted)}")
        else:
            out_lines.append(line)
    return "\n".join(out_lines) + ("\n" if content.endswith("\n") else "")


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys inside a dictionary."""
    redacted: dict[str, Any] = {}
    for key, val in data.items():
        if isinstance(val, dict):
            redacted[key] = redact_dict(val)
        elif isinstance(val, list):
            redacted[key] = [
                redact_dict(item) if isinstance(item, dict) else item for item in val
            ]
        elif is_sensitive_key(str(key)) and isinstance(val, str):
            redacted[key] = mask_secret_value(val)
        else:
            redacted[key] = val
    return redacted


def redact_text(text: str) -> str:
    """Mask inline KEY=VALUE secret pairs inside arbitrary text or logs."""
    def _replace(match: re.Match[str]) -> str:
        key, val = match.groups()
        return f"{key}={mask_secret_value(strip_env_quotes(val))}"

    return _INLINE_SECRET_RE.sub(_replace, text)
