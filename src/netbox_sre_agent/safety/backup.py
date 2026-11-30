"""Atomic file backup and rollback manager."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class BackupManager:
    """Manages per-change backups inside `<project_dir>/.sre-backups/`."""

    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir.resolve()
        self.backups_root = self.project_dir / ".sre-backups"

    def create_backup(self, target_path: Path, reason: str = "") -> str:
        """Create a timestamped backup of `target_path` and return its `backup_id`."""
        resolved = target_path.resolve()
        rel_path = resolved.relative_to(self.project_dir).as_posix()
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_id = f"{stamp}-{uuid4().hex[:6]}"
        backup_dir = self.backups_root / backup_id
        backup_dir.mkdir(parents=True, exist_ok=True)

        existed = resolved.exists()
        backup_file = backup_dir / "original.bak"
        sha_before: str | None = None
        if existed:
            shutil.copy2(resolved, backup_file)
            sha_before = _file_sha256(resolved)

        manifest: dict[str, Any] = {
            "backup_id": backup_id,
            "relative_path": rel_path,
            "existed": existed,
            "sha256_before": sha_before,
            "reason": reason,
            "created_at": datetime.now(UTC).isoformat(),
            "rolled_back": False,
        }
        (backup_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        return backup_id

    def rollback(self, backup_id: str) -> dict[str, Any]:
        """Restore the file captured under `backup_id`."""
        backup_dir = self.backups_root / backup_id
        manifest_path = backup_dir / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Backup '{backup_id}' does not exist.")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        target_path = (self.project_dir / manifest["relative_path"]).resolve()
        if not target_path.is_relative_to(self.project_dir):
            raise ValueError("Invalid backup target outside project directory.")

        if manifest["existed"]:
            backup_file = backup_dir / "original.bak"
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, target_path)
            sha_restored = _file_sha256(target_path)
        else:
            if target_path.exists():
                target_path.unlink()
            sha_restored = None

        manifest["rolled_back"] = True
        manifest["rolled_back_at"] = datetime.now(UTC).isoformat()
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        return {
            "backup_id": backup_id,
            "restored_file": manifest["relative_path"],
            "existed_originally": manifest["existed"],
            "sha256_restored": sha_restored,
        }

    def list_backups(self) -> list[dict[str, Any]]:
        """List all backups sorted newest first."""
        if not self.backups_root.exists():
            return []
        items: list[dict[str, Any]] = []
        for manifest_path in sorted(self.backups_root.glob("*/manifest.json"), reverse=True):
            items.append(json.loads(manifest_path.read_text(encoding="utf-8")))
        return items
