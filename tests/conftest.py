"""Shared pytest fixtures creating a faithful netbox-docker test workspace."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture()
def netbox_project(tmp_path: Path) -> Path:
    """Create a realistic netbox-docker directory matching upstream structure."""
    root = tmp_path / "netbox-docker"
    (root / "env").mkdir(parents=True)
    (root / "docker").mkdir(parents=True)
    (root / "configuration").mkdir(parents=True)

    (root / "VERSION").write_text("v4.7-5.1.2\n", encoding="utf-8")

    (root / "docker-compose.yml").write_text(
        """services:
  netbox: &netbox
    image: docker.io/netboxcommunity/netbox:${VERSION-v4.7-5.1.2}
    depends_on:
      - postgres
      - redis
      - redis-cache
    env_file: env/netbox.env
    healthcheck:
      test: /opt/netbox/health.sh
  netbox-worker:
    <<: *netbox
    depends_on:
      netbox:
        condition: service_healthy
    command:
      - /opt/netbox/venv/bin/python
      - /opt/netbox/netbox/manage.py
      - rqworker
  postgres:
    image: docker.io/postgres:18-alpine
    env_file: env/postgres.env
  redis:
    image: docker.io/valkey/valkey:9.1-alpine
    env_file: env/redis.env
  redis-cache:
    image: docker.io/valkey/valkey:9.1-alpine
    env_file: env/redis-cache.env
""",
        encoding="utf-8",
    )

    override_content = """services:
  netbox:
    ports:
      - "8000:8080"
"""
    (root / "docker-compose.override.yml.example").write_text(override_content, encoding="utf-8")
    (root / "docker-compose.override.yml").write_text(override_content, encoding="utf-8")

    (root / "env/netbox.env").write_text(
        """API_TOKEN_PEPPER_1='SuperSecretPepper123'
CORS_ORIGIN_ALLOW_ALL=True
DB_HOST=postgres
DB_NAME=netbox
DB_PASSWORD=J5brHrAXFLQSif0K
DB_USER=netbox
EMAIL_USE_SSL=false
EMAIL_USE_TLS=false
METRICS_ENABLED=false
REDIS_CACHE_PASSWORD=t4Ph722qJ5QHeQ1qfu36
REDIS_PASSWORD=H733Kdjndks81
SECRET_KEY='r(m)9nLGnz$(_q3N4z1k(EFsMCjjjzx08x9VhNVcfd%6RF#r!6DE@+V5Zk2X'
""",
        encoding="utf-8",
    )
    (root / "env/postgres.env").write_text(
        """POSTGRES_DB=netbox
POSTGRES_PASSWORD=J5brHrAXFLQSif0K
POSTGRES_USER=netbox
""",
        encoding="utf-8",
    )
    (root / "env/redis.env").write_text("REDIS_PASSWORD=H733Kdjndks81\n", encoding="utf-8")
    (root / "env/redis-cache.env").write_text(
        "REDIS_PASSWORD=t4Ph722qJ5QHeQ1qfu36\n", encoding="utf-8"
    )
    (root / "docker/launch-netbox.sh").write_text(
        """#!/bin/bash
export GRANIAN_PORT=${GRANIAN_PORT:-8080}
exec granian "netbox.granian:application"
""",
        encoding="utf-8",
    )
    (root / "docker/health.sh").write_text(
        """#!/bin/bash
export CHECK_PORT=${GRANIAN_PORT:-8080}
curl -sf "http://localhost:${CHECK_PORT}/login/" >/dev/null || exit 1
""",
        encoding="utf-8",
    )
    (root / "configuration/configuration.py").write_text(
        "# NetBox configuration\nALLOWED_HOSTS = ['*']\n", encoding="utf-8"
    )
    return root
