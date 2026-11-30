"""Workspace provisioning and reset for netbox-community/netbox-docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

NETBOX_DOCKER_REPO_URL = "https://github.com/netbox-community/netbox-docker.git"
SANDBOX_STATE_FILENAME = ".sre-sandbox-state.json"


def _run_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        check=True,
        capture_output=True,
        text=True,
    )


def ensure_netbox_workspace(
    workspace_dir: Path,
    repo_url: str = NETBOX_DOCKER_REPO_URL,
) -> Path:
    """Clone `netbox-community/netbox-docker` if missing and ensure `docker-compose.override.yml` exists."""
    target = workspace_dir.resolve()
    if not (target / "docker-compose.yml").is_file():
        if target.exists() and any(target.iterdir()):
            raise RuntimeError(
                f"Workspace directory '{target}' exists and is non-empty without docker-compose.yml."
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        _run_git(["clone", "--depth", "1", repo_url, str(target)])

    override_path = target / "docker-compose.override.yml"
    example_path = target / "docker-compose.override.yml.example"
    if not override_path.exists() and example_path.is_file():
        shutil.copy2(example_path, override_path)

    return target


def reset_netbox_workspace(workspace_dir: Path) -> Path:
    """Reset workspace files back to clean upstream defaults."""
    target = workspace_dir.resolve()
    if not (target / "docker-compose.yml").is_file():
        return ensure_netbox_workspace(target)

    if (target / ".git").exists():
        _run_git(["checkout", "--", "."], cwd=target)

    override_path = target / "docker-compose.override.yml"
    example_path = target / "docker-compose.override.yml.example"
    if example_path.is_file():
        shutil.copy2(example_path, override_path)

    backups_dir = target / ".sre-backups"
    if backups_dir.exists():
        shutil.rmtree(backups_dir)

    state_file = target / SANDBOX_STATE_FILENAME
    if state_file.exists():
        state_file.unlink()

    return target
