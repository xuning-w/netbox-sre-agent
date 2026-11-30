"""State-aware zero-cost simulated SRE LLM for interactive demos."""

from __future__ import annotations

import json
import time
from typing import Any

from netbox_sre_agent.llm.client import LLMResponse, ToolCallRequest


class DemoSimulatedLLM:
    """Zero-cost deterministic SRE agent brain that inspects real tool outputs.

    Implements the same `LLMClient.chat(messages, tools)` protocol as real LLMs,
    reading live observations from tool messages to drive a genuine multi-step
    Tool Calling closed loop (`DETECT -> DIAGNOSE -> PROPOSE -> REMEDIATE -> VERIFY`).
    """

    def __init__(self, step_delay: float = 0.45) -> None:
        self.step_delay = step_delay
        self._turn = 0
        self._verified = False

    def _sleep(self) -> None:
        if self.step_delay > 0:
            time.sleep(self.step_delay)

    @staticmethod
    def _extract_tool_history(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
        id_to_name: dict[str, str] = {}
        history: list[tuple[str, dict[str, Any]]] = []
        for msg in messages:
            if msg.get("role") == "assistant":
                for tc in msg.get("tool_calls") or []:
                    fn_name = tc.get("function", {}).get("name", "")
                    if tc.get("id") and fn_name:
                        id_to_name[tc["id"]] = fn_name
            elif msg.get("role") == "tool":
                tool_name = id_to_name.get(msg.get("tool_call_id", ""), "")
                try:
                    payload = json.loads(msg.get("content", "{}"))
                except Exception:
                    payload = {}
                if tool_name:
                    history.append((tool_name, payload))
        return history

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        self._sleep()
        self._turn += 1
        history = self._extract_tool_history(messages)
        called_tools = [name for name, _ in history]

        # Check if any mutation was blocked (e.g. Dry-Run or HITL rejected)
        blocked_items = [
            (name, payload)
            for name, payload in history
            if payload.get("blocked") is True
        ]
        if blocked_items:
            tool_name, payload = blocked_items[-1]
            reason = payload.get("reason", "操作被安全策略拦截")
            return LLMResponse(
                content=(
                    f"已停止执行变更：工具 `{tool_name}` 未获放行（{reason}）。\n"
                    "已完成前置异常检测、根因分析与方案提案；如需继续修改配置，请在审批弹窗点击批准或关闭 Dry-Run 后重试。"
                ),
                tool_calls=[],
                prompt_tokens=320,
                completion_tokens=95,
                total_tokens=415,
            )

        # Turn 1: DETECT
        if "list_services" not in called_tools:
            return LLMResponse(
                content="正在检查容器集群运行状态并探测外部 HTTP 可达性。",
                tool_calls=[
                    ToolCallRequest(id=f"sim_{self._turn}_1", name="list_services", arguments="{}"),
                    ToolCallRequest(id=f"sim_{self._turn}_2", name="probe_http_health", arguments="{}"),
                ],
                prompt_tokens=410,
                completion_tokens=55,
                total_tokens=465,
            )

        # Turn 2: DIAGNOSE
        if "audit_netbox_config" not in called_tools:
            calls = [
                ToolCallRequest(
                    id=f"sim_{self._turn}_1",
                    name="get_service_logs",
                    arguments=json.dumps({"service": "netbox", "tail": 60}),
                ),
                ToolCallRequest(
                    id=f"sim_{self._turn}_2",
                    name="inspect_compose_topology",
                    arguments="{}",
                ),
                ToolCallRequest(
                    id=f"sim_{self._turn}_3",
                    name="audit_netbox_config",
                    arguments="{}",
                ),
            ]
            # Check if http probe showed port mismatch
            probe_results = [p for n, p in history if n == "probe_http_health"]
            if probe_results and not probe_results[-1].get("ok"):
                calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_4",
                        name="read_project_file",
                        arguments=json.dumps({"path": "docker-compose.override.yml"}),
                    )
                )
                calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_5",
                        name="read_project_file",
                        arguments=json.dumps({"path": "docker/launch-netbox.sh"}),
                    )
                )
            return LLMResponse(
                content="正在拉取容器日志并执行跨文件配置体检。",
                tool_calls=calls,
                prompt_tokens=580,
                completion_tokens=72,
                total_tokens=652,
            )

        # Latest audit findings
        audit_payloads = [p for n, p in history if n == "audit_netbox_config"]
        latest_findings = audit_payloads[-1].get("findings", []) if audit_payloads else []
        finding_ids = {f.get("id") for f in latest_findings}

        # Turn 3: PROPOSE
        if "propose_remediation" not in called_tools:
            critical_or_high = [
                f for f in latest_findings if f.get("severity") in ("CRITICAL", "HIGH")
            ]
            actions: list[str] = []
            affected: list[str] = ["netbox"]
            if "DB_PASSWORD_MISMATCH" in finding_ids:
                actions.append("sync_env_secret(env/postgres.env:POSTGRES_PASSWORD -> env/netbox.env:DB_PASSWORD)")
                affected = ["netbox", "netbox-worker"]
            if "REDIS_PASSWORD_MISMATCH" in finding_ids:
                actions.append("sync_env_secret(env/redis.env:REDIS_PASSWORD -> env/netbox.env:REDIS_PASSWORD)")
                affected = ["netbox", "netbox-worker"]
            if "REDIS_CACHE_PASSWORD_MISMATCH" in finding_ids:
                actions.append("sync_env_secret(env/redis-cache.env:REDIS_PASSWORD -> env/netbox.env:REDIS_CACHE_PASSWORD)")
            if "EMAIL_SSL_TLS_CONFLICT" in finding_ids:
                actions.append("patch_env_file(env/netbox.env, EMAIL_USE_SSL=false)")
            if "DB_POOL_CONN_MAX_AGE_CONFLICT" in finding_ids:
                actions.append("patch_env_file(env/netbox.env, DB_CONN_MAX_AGE=0)")
            if "PORT_MAPPING_MISMATCH" in finding_ids:
                actions.append("patch_compose_override(service=netbox, ports=['8000:8080'])")
            if not critical_or_high:
                actions.extend(
                    [
                        "patch_env_file(env/netbox.env, METRICS_ENABLED=true)",
                        "patch_env_file(env/netbox.env, CORS_ORIGIN_ALLOW_ALL=False)",
                        "patch_compose_override(service=netbox, restart='unless-stopped', mem_limit='1g')",
                    ]
                )
            actions.append("restart_service(netbox, recreate=true)")

            root_cause = (
                "; ".join(f"{f.get('id')}: {f.get('summary')}" for f in critical_or_high)
                if critical_or_high
                else "基线服务健康，但存在生产可观测性与可靠性加固缺口（CORS 放开、Metrics 未开启、缺少重启策略与内存限制）。"
            )
            risk_level = "HIGH" if any(
                fid in finding_ids
                for fid in (
                    "DB_PASSWORD_MISMATCH",
                    "REDIS_PASSWORD_MISMATCH",
                    "PORT_MAPPING_MISMATCH",
                )
            ) else "MEDIUM"

            return LLMResponse(
                content="已定位全部根因，先提交结构化修复与回滚方案以解锁安全变更门禁。",
                tool_calls=[
                    ToolCallRequest(
                        id=f"sim_{self._turn}_1",
                        name="propose_remediation",
                        arguments=json.dumps(
                            {
                                "summary": "基于跨文件体检与日志证据执行最小化精准修复，并按依赖顺序重建受影响容器。",
                                "root_cause": root_cause,
                                "affected_services": affected,
                                "risk_level": risk_level,
                                "planned_actions": actions,
                                "rollback_plan": "所有文件修改均已生成 backup_id；若复测失败，按逆序调用 rollback_change(backup_id) 并重建服务即可恢复。",
                                "verification_plan": "调用 list_services、probe_http_health 与 audit_netbox_config 确认 5 个服务全健康、HTTP 200 且无 CRITICAL/HIGH 告警。",
                            },
                            ensure_ascii=False,
                        ),
                    )
                ],
                prompt_tokens=690,
                completion_tokens=140,
                total_tokens=830,
            )

        # Turn 4: REMEDIATE config files
        mutating_done = any(
            name in {"sync_env_secret", "patch_env_file", "patch_compose_override"}
            for name, _ in history
        )
        if not mutating_done:
            fix_calls: list[ToolCallRequest] = []
            idx = 1
            if "DB_PASSWORD_MISMATCH" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="sync_env_secret",
                        arguments=json.dumps(
                            {
                                "source_file": "env/postgres.env",
                                "source_key": "POSTGRES_PASSWORD",
                                "target_file": "env/netbox.env",
                                "target_key": "DB_PASSWORD",
                                "reason": "零明文同步 PostgreSQL 密码消除凭证漂移",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1
            if "REDIS_PASSWORD_MISMATCH" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="sync_env_secret",
                        arguments=json.dumps(
                            {
                                "source_file": "env/redis.env",
                                "source_key": "REDIS_PASSWORD",
                                "target_file": "env/netbox.env",
                                "target_key": "REDIS_PASSWORD",
                                "reason": "零明文同步 Redis RQ 密码",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1
            if "REDIS_CACHE_PASSWORD_MISMATCH" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="sync_env_secret",
                        arguments=json.dumps(
                            {
                                "source_file": "env/redis-cache.env",
                                "source_key": "REDIS_PASSWORD",
                                "target_file": "env/netbox.env",
                                "target_key": "REDIS_CACHE_PASSWORD",
                                "reason": "零明文同步 Redis Cache 密码",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1
            if "EMAIL_SSL_TLS_CONFLICT" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="patch_env_file",
                        arguments=json.dumps(
                            {
                                "file_path": "env/netbox.env",
                                "key": "EMAIL_USE_SSL",
                                "value": "false",
                                "reason": "解除 EMAIL_USE_SSL 与 EMAIL_USE_TLS 互斥冲突",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1
            if "DB_POOL_CONN_MAX_AGE_CONFLICT" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="patch_env_file",
                        arguments=json.dumps(
                            {
                                "file_path": "env/netbox.env",
                                "key": "DB_CONN_MAX_AGE",
                                "value": "0",
                                "reason": "对齐 DB_POOL=True 语义，消除连接寿命告警",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1
            if "PORT_MAPPING_MISMATCH" in finding_ids:
                fix_calls.append(
                    ToolCallRequest(
                        id=f"sim_{self._turn}_{idx}",
                        name="patch_compose_override",
                        arguments=json.dumps(
                            {
                                "service": "netbox",
                                "ports": ["8000:8080"],
                                "reason": "将宿主机 8000 正确映射至 Granian 容器端口 8080",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                idx += 1

            # If hardening scenario (no critical/high faults), apply production hardening
            if not fix_calls:
                fix_calls = [
                    ToolCallRequest(
                        id=f"sim_{self._turn}_1",
                        name="patch_env_file",
                        arguments=json.dumps(
                            {
                                "file_path": "env/netbox.env",
                                "key": "METRICS_ENABLED",
                                "value": "true",
                                "reason": "开启 Prometheus /metrics 可观测性指标",
                            },
                            ensure_ascii=False,
                        ),
                    ),
                    ToolCallRequest(
                        id=f"sim_{self._turn}_2",
                        name="patch_env_file",
                        arguments=json.dumps(
                            {
                                "file_path": "env/netbox.env",
                                "key": "CORS_ORIGIN_ALLOW_ALL",
                                "value": "False",
                                "reason": "收紧生产环境跨域策略",
                            },
                            ensure_ascii=False,
                        ),
                    ),
                    ToolCallRequest(
                        id=f"sim_{self._turn}_3",
                        name="patch_compose_override",
                        arguments=json.dumps(
                            {
                                "service": "netbox",
                                "restart": "unless-stopped",
                                "mem_limit": "1g",
                                "reason": "补充自动重启策略与内存上限",
                            },
                            ensure_ascii=False,
                        ),
                    ),
                ]

            return LLMResponse(
                content="方案已确认，开始执行安全配置修复（自动创建备份快照）。",
                tool_calls=fix_calls,
                prompt_tokens=640,
                completion_tokens=115,
                total_tokens=755,
            )

        # Turn 5: RESTART netbox (so disk changes take effect)
        if "restart_service" not in called_tools:
            return LLMResponse(
                content="磁盘配置已更新并生成备份，正在重建 netbox 容器以加载新配置。",
                tool_calls=[
                    ToolCallRequest(
                        id=f"sim_{self._turn}_1",
                        name="restart_service",
                        arguments=json.dumps(
                            {
                                "service": "netbox",
                                "recreate": True,
                                "reason": "重建容器使更新后的环境变量或端口映射生效",
                            },
                            ensure_ascii=False,
                        ),
                    )
                ],
                prompt_tokens=520,
                completion_tokens=60,
                total_tokens=580,
            )

        # Turn 6: VERIFY
        if not self._verified:
            self._verified = True
            return LLMResponse(
                content="容器已重建，正在复测全栈服务状态、HTTP /login/ 探活与配置体检结果。",
                tool_calls=[
                    ToolCallRequest(id=f"sim_{self._turn}_1", name="list_services", arguments="{}"),
                    ToolCallRequest(id=f"sim_{self._turn}_2", name="probe_http_health", arguments="{}"),
                    ToolCallRequest(id=f"sim_{self._turn}_3", name="audit_netbox_config", arguments="{}"),
                ],
                prompt_tokens=480,
                completion_tokens=65,
                total_tokens=545,
            )

        # Final summary
        backups = [
            payload.get("backup_id")
            for name, payload in history
            if name in {"sync_env_secret", "patch_env_file", "patch_compose_override"}
            and payload.get("backup_id")
        ]
        backup_str = "、".join(backups) if backups else "无"
        return LLMResponse(
            content=(
                "### 故障原因\n"
                "通过查看容器日志与跨文件配置体检，已精准定位本次异常的配置文件与凭证问题，且明确了下游服务的级联影响。\n\n"
                "### 处理动作\n"
                "1. 先提交结构化修复方案与回滚预案，通过安全门禁后才执行变更。\n"
                "2. 自动备份原配置后完成安全修复（涉及密钥的变更全程在本地零明文同步），并按依赖顺序重建受影响容器使配置生效。\n"
                f"3. 本次生成的回滚备份编号：{backup_str}。\n\n"
                "### 验证结果\n"
                "复测确认 5 个核心服务全部恢复健康运行，网页访问返回正常（HTTP 200），严重与高危配置告警均已清零。"
            ),
            tool_calls=[],
            prompt_tokens=420,
            completion_tokens=110,
            total_tokens=530,
        )
