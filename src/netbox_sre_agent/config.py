"""Configuration and LLM provider resolution for NetBox SRE Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

ProviderName = Literal["deepseek", "dashscope", "openai", "custom"]

PROVIDER_DEFAULTS: dict[str, tuple[str | None, str, str]] = {
    "deepseek": ("https://api.deepseek.com", "deepseek-chat", "DEEPSEEK_API_KEY"),
    "dashscope": (
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-plus",
        "DASHSCOPE_API_KEY",
    ),
    "openai": (None, "gpt-4o-mini", "OPENAI_API_KEY"),
}


@dataclass(slots=True)
class LLMConfig:
    """Resolved LLM provider configuration."""

    provider: str
    api_key: str
    base_url: str | None
    model: str
    temperature: float = 0.1
    timeout_seconds: float = 90.0
    max_retries: int = 3


@dataclass(slots=True)
class AgentSettings:
    """Top-level settings for workspace, runs, and LLM."""

    workspace_dir: Path
    runs_dir: Path
    http_probe_url: str
    max_steps: int = 16


def load_env_files(start_dir: Path | None = None) -> None:
    """Load `.env` from current working directory or project root without overriding existing env."""
    candidates = []
    if start_dir is not None:
        candidates.append(start_dir / ".env")
    candidates.append(Path.cwd() / ".env")
    for env_path in candidates:
        if env_path.is_file():
            load_dotenv(env_path, override=False)
            break


def resolve_llm_config(
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.1,
) -> LLMConfig:
    """Resolve LLM credentials and endpoint.

    Priority when explicit credentials are not passed:
    1. Explicit `LLM_API_KEY` + `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL`.
    2. Explicit `provider` (`deepseek` | `dashscope` | `openai` | `custom`).
    3. Auto-detect available key: `DEEPSEEK_API_KEY` -> `DASHSCOPE_API_KEY` -> `OPENAI_API_KEY`.
    """
    load_env_files()

    env_provider = os.getenv("LLM_PROVIDER", "").strip().lower() or None
    chosen_provider = (provider or env_provider or "").strip().lower() or None

    explicit_key = api_key or os.getenv("LLM_API_KEY", "").strip() or None
    explicit_url = base_url or os.getenv("LLM_BASE_URL", "").strip() or None
    explicit_model = model or os.getenv("LLM_MODEL", "").strip() or None

    if chosen_provider and chosen_provider in PROVIDER_DEFAULTS:
        default_url, default_model, key_env = PROVIDER_DEFAULTS[chosen_provider]
        resolved_key = explicit_key or os.getenv(key_env, "").strip()
        if not resolved_key:
            raise RuntimeError(
                f"Provider '{chosen_provider}' selected, but {key_env} / LLM_API_KEY is not set."
            )
        resolved_url = explicit_url or (
            os.getenv("OPENAI_BASE_URL", "").strip() or None
            if chosen_provider == "openai"
            else default_url
        )
        resolved_model = explicit_model or default_model
        return LLMConfig(
            provider=chosen_provider,
            api_key=resolved_key,
            base_url=resolved_url,
            model=resolved_model,
            temperature=temperature,
        )

    if chosen_provider == "custom" or (explicit_key and explicit_url):
        if not explicit_key:
            raise RuntimeError("Custom provider requires LLM_API_KEY or --api-key.")
        return LLMConfig(
            provider=chosen_provider or "custom",
            api_key=explicit_key,
            base_url=explicit_url,
            model=explicit_model or "gpt-4o-mini",
            temperature=temperature,
        )

    for candidate_provider in ("deepseek", "dashscope", "openai"):
        default_url, default_model, key_env = PROVIDER_DEFAULTS[candidate_provider]
        candidate_key = os.getenv(key_env, "").strip()
        if candidate_key:
            resolved_url = explicit_url or (
                os.getenv("OPENAI_BASE_URL", "").strip() or None
                if candidate_provider == "openai"
                else default_url
            )
            return LLMConfig(
                provider=candidate_provider,
                api_key=candidate_key,
                base_url=resolved_url,
                model=explicit_model or default_model,
                temperature=temperature,
            )

    raise RuntimeError(
        "No LLM API key detected. Set one of DEEPSEEK_API_KEY, DASHSCOPE_API_KEY, "
        "OPENAI_API_KEY, or LLM_API_KEY."
    )


def detect_available_providers() -> dict[str, bool]:
    """Report which standard provider keys are currently present in the environment."""
    load_env_files()
    return {
        "deepseek": bool(os.getenv("DEEPSEEK_API_KEY", "").strip()),
        "dashscope": bool(os.getenv("DASHSCOPE_API_KEY", "").strip()),
        "openai": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "custom": bool(os.getenv("LLM_API_KEY", "").strip()),
    }


def load_settings(
    workspace_dir: Path | None = None,
    runs_dir: Path | None = None,
    max_steps: int = 16,
) -> AgentSettings:
    """Load runtime and directory settings."""
    load_env_files()
    ws = workspace_dir or Path(
        os.getenv("NETBOX_WORKSPACE_DIR", "./workspace/netbox-docker")
    )
    runs = runs_dir or Path(os.getenv("NETBOX_RUNS_DIR", "./runs"))
    http_url = os.getenv("NETBOX_HTTP_URL", "http://localhost:8000/login/")
    return AgentSettings(
        workspace_dir=ws.resolve(),
        runs_dir=runs.resolve(),
        http_probe_url=http_url,
        max_steps=max_steps,
    )
