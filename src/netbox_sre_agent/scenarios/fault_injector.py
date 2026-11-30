"""Reproducible fault scenarios on real netbox-docker configuration files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from netbox_sre_agent.runtime.base import RuntimeAdapter
from netbox_sre_agent.runtime.workspace import reset_netbox_workspace


@dataclass(frozen=True, slots=True)
class ScenarioSpec:
    """Metadata and default SRE prompt for a fault scenario."""

    name: str
    title: str
    severity: str
    description: str
    default_goal: str


SCENARIOS: dict[str, ScenarioSpec] = {
    "db-auth-drift": ScenarioSpec(
        name="db-auth-drift",
        title="数据库密码漂移（Web 与后台任务全挂）",
        severity="CRITICAL",
        description=(
            "运维轮转了 env/postgres.env 中的数据库密码，但忘了同步更新 env/netbox.env 里的 DB_PASSWORD，"
            "导致 netbox 连接数据库认证失败不停重启，netbox-worker 也因依赖卡住。"
        ),
        default_goal=(
            "告警：NetBox 页面 http://localhost:8000/login/ 无法访问，多个容器处于重启或异常状态。"
            "请排查 netbox-docker 栈定位根因，先提交修复方案，安全同步密钥并按依赖顺序重建受影响容器，"
            "最后验证全栈恢复且请用简洁清晰的简体中文汇报结果。"
        ),
    ),
    "redis-email-misconfig": ScenarioSpec(
        name="redis-email-misconfig",
        title="多故障叠加（邮件 SSL/TLS 冲突 + Redis 密码漂移）",
        severity="CRITICAL",
        description=(
            "一次错误变更同时开启了互斥的 EMAIL_USE_SSL=true 和 EMAIL_USE_TLS=true，还导致 "
            "env/netbox.env 的 REDIS_PASSWORD 与 env/redis.env 不一致，并设了冲突的 DB_CONN_MAX_AGE=300。"
        ),
        default_goal=(
            "告警：最近一次配置发布后 NetBox 与 netbox-worker 持续崩溃重启，/login/ 不可达。"
            "请排查并找出全部配置隐患（不要漏掉隐藏的多重故障），提交完整修复方案后一次性修干净，"
            "重建服务并验证 5 个容器全部健康且网页返回 HTTP 200，请使用简体中文汇报。"
        ),
    ),
    "port-mapping-mismatch": ScenarioSpec(
        name="port-mapping-mismatch",
        title="端口映射错配（容器全绿但网页打不开）",
        severity="HIGH",
        description=(
            "docker-compose.override.yml 把宿主机 8000 错映射到了容器 8000 端口，但 docker/launch-netbox.sh "
            "实际在容器 8080 端口启动 Granian，导致容器内健康检查通过而外部用户连接重置。"
        ),
        default_goal=(
            "告警：容器状态看似全部健康，但用户访问 http://localhost:8000/login/ 一直失败。"
            "请交叉排查编排配置与启动脚本定位根因，提交修复方案后修正端口映射并重建容器，"
            "验证外部网页恢复 HTTP 200，请使用简体中文汇报。"
        ),
    ),
    "prod-hardening-audit": ScenarioSpec(
        name="prod-hardening-audit",
        title="主动运维体检与生产安全加固",
        severity="MEDIUM",
        description=(
            "当前服务虽能正常访问，但仍沿用默认宽松配置（允许全域名跨域 CORS、未开启 Prometheus 监控指标、"
            "缺少自动重启策略与容器内存上限），适合做一次生产上线前体检与安全加固。"
        ),
        default_goal=(
            "请对当前 netbox-docker 栈执行主动式生产就绪度体检，识别可观测性与可靠性缺口，"
            "提交安全加固提案后开启 METRICS_ENABLED=true、收紧 CORS_ORIGIN_ALLOW_ALL=False、"
            "补充 netbox 的 restart: unless-stopped 与 mem_limit: 1g，重建容器并验证服务仍健康。"
        ),
    ),
}


def upsert_env_key(path: Path, key: str, new_value: str) -> None:
    """Update or append a key in a `.env` file while preserving comments and formatting."""
    lines = path.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^(\s*(?:export\s+)?){re.escape(key)}\s*=.*$")
    updated = False
    out: list[str] = []
    for line in lines:
        m = pattern.match(line)
        if m:
            out.append(f"{m.group(1)}{key}={new_value}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"{key}={new_value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def inject_scenario(
    project_dir: Path,
    scenario_name: str,
    runtime: RuntimeAdapter | None = None,
) -> ScenarioSpec:
    """Reset the workspace cleanly and inject the specified scenario on disk."""
    if scenario_name not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{scenario_name}'. Available: {sorted(SCENARIOS)}")

    target = reset_netbox_workspace(project_dir)

    if scenario_name == "db-auth-drift":
        upsert_env_key(target / "env/postgres.env", "POSTGRES_PASSWORD", "RotatedPgPass_2026!")

    elif scenario_name == "redis-email-misconfig":
        upsert_env_key(target / "env/netbox.env", "EMAIL_USE_SSL", "true")
        upsert_env_key(target / "env/netbox.env", "EMAIL_USE_TLS", "true")
        upsert_env_key(target / "env/netbox.env", "REDIS_PASSWORD", "StaleRedisPassword_999")
        upsert_env_key(target / "env/netbox.env", "DB_CONN_MAX_AGE", "300")

    elif scenario_name == "port-mapping-mismatch":
        override_path = target / "docker-compose.override.yml"
        data = yaml.safe_load(override_path.read_text(encoding="utf-8")) or {}
        data.setdefault("services", {}).setdefault("netbox", {})["ports"] = ["8000:8000"]
        override_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    elif scenario_name == "prod-hardening-audit":
        pass  # Clean upstream defaults serve as the audit baseline

    if runtime is not None:
        runtime.sync_state()

    return SCENARIOS[scenario_name]
