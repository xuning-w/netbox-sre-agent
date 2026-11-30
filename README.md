# NetBox SRE Agent

> **面向 [`netbox-community/netbox-docker`](https://github.com/netbox-community/netbox-docker) 的生产级闭环 SRE / DevOps Tool-Calling AI Agent**  
> 完整实现 **异常发现（Detect）→ 根因诊断（Diagnose）→ 方案提案（Propose）→ 安全处置（Remediate）→ 复测验证（Verify）→ 事故复盘（Postmortem）** 工程闭环。

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## 1. 设计理念与核心亮点

在真实的 Docker Compose 运维中，NetBox 技术栈（`netbox` + `netbox-worker` + `postgres` + `redis` + `redis-cache`）存在典型的**多文件耦合**、**容器状态滞后于磁盘配置**、**内部健康检查与外部端口映射割裂**以及**凭证安全边界**问题。

本项目不依赖简陋的关键词脚本，而是构建了一个真正具备原生 **Function / Tool Calling** 能力、强安全护栏与可观测轨迹的 SRE Agent：

1. **真实目标仓库驱动（Real `netbox-docker` Target）**
   - 直接克隆官方 [`netbox-community/netbox-docker`](https://github.com/netbox-community/netbox-docker) 作为工作区与分析对象，解析真实 `docker-compose.yml`、`docker-compose.override.yml`、`env/*.env`、`docker/launch-netbox.sh` 与 `docker/health.sh`。
2. **双运行时抽象（`SandboxRuntime` + `DockerRuntime`）**
   - **Sandbox 数字孪生运行时（默认）**：基于真实磁盘配置文件的状态机仿真，容器独立持有“上次启动/重建时加载的配置快照”（`.sre-sandbox-state.json`）——**只改 `.env` 不执行 `restart_service(recreate=True)` 容器不会自愈**，忠实还原 Docker 生命周期，无需拉取数 GB 镜像即可秒级复现与实测。
   - **Docker Compose 真实运行时（`--runtime docker`）**：直接驱动本地 `docker compose ps/logs/up --force-recreate`、容器检查与真实 HTTP 探活，Agent 核心与 14 个工具代码零修改无缝切换。
3. **零明文密钥泄漏设计（Zero-Leak Secret Handling）**
   - 读取 `.env` 与容器环境变量时自动将 `PASSWORD` / `SECRET` / `TOKEN` / `PEPPER` 等字段脱敏为 `<REDACTED:sha256:xxxxxxxx>` 指纹；
   - 跨文件凭证漂移通过专用工具 `sync_env_secret` 在本地磁盘直接同步并校验 SHA-256 指纹，**明文密钥永不进入 LLM Prompt、Tool Output 或 JSONL 轨迹**。
4. **强闭环状态机与 HITL 安全护栏**
   - **先提案后变更**：`SafetyPolicy` 硬性拦截未提交 `propose_remediation` 前的任何写操作与重启操作；
   - **三级风险分级 + 人工确认（HITL）**：支持交互式逐项确认、`--dry-run` 只查不改与 `--auto-approve` 自动演示；
   - **原子备份与回滚**：每次文件修改自动写入 `.sre-backups/<backup_id>/manifest.json`，支持 `rollback_change` 随时一键回退；
   - **路径防穿越**：`PathGuard` 严格限制文件读写范围在工作区目录内，禁止访问 `.git` 与宿主机越权路径。
5. **全链路可观测与自动复盘**
   - 每次运行自动产出结构化 `runs/<run_id>/trace.jsonl` 与 Markdown 事故复盘报告 `runs/<run_id>/postmortem.md`。

---

## 2. 系统架构与闭环流程

### 2.1 模块架构图

```mermaid
flowchart LR
    CLI["Typer + Rich CLI<br/>run / chat / audit / inject"] --> Orch["SREAgentOrchestrator<br/>5-Phase State Machine + Loop Guard"]
    Orch <--> LLM["OpenAICompatibleClient<br/>DeepSeek / DashScope Qwen / OpenAI"]
    Orch --> Reg["ToolRegistry (14 Native Tools)<br/>Pydantic Schema -> OpenAI Tool Spec"]
    Reg --> Policy["SafetyPolicy & PathGuard<br/>Proposal Gate / HITL / Dry-Run"]
    Policy --> Tools["Observe / Analyze / Remediate Tools"]
    Tools --> Redact["Redactor & BackupManager<br/>SHA-256 Masking + .sre-backups"]
    Tools --> Runtime{"RuntimeAdapter"}
    Runtime -->|sandbox| Sandbox["SandboxRuntime<br/>Real netbox-docker Files + State Twin"]
    Runtime -->|docker| Docker["DockerRuntime<br/>docker compose + httpx"]
    Orch --> Report["JSONL Trace & Postmortem.md"]
```

### 2.2 SRE 闭环时序图

```mermaid
sequenceDiagram
    autonumber
    participant User as SRE / CLI
    participant Agent as SREAgentOrchestrator
    participant Policy as SafetyPolicy
    participant Tools as ToolRegistry
    participant RT as RuntimeAdapter

    User->>Agent: 触发告警 / 注入故障场景
    rect rgb(235, 245, 255)
        Note over Agent,RT: Phase 1: DETECT
        Agent->>Tools: list_services(), probe_http_health()
        Tools->>RT: 查询 5 个容器状态与外部 HTTP
        RT-->>Agent: 返回异常容器与探测失败原因
    end
    rect rgb(245, 240, 255)
        Note over Agent,RT: Phase 2: DIAGNOSE
        Agent->>Tools: get_service_logs(), audit_netbox_config(), read_project_file()
        Tools-->>Agent: 返回脱敏配置、SHA-256 指纹与日志堆栈
    end
    rect rgb(255, 248, 230)
        Note over Agent,Policy: Phase 3: PROPOSE
        Agent->>Policy: propose_remediation(root_cause, risk, actions, rollback, verify)
        Policy-->>Agent: 解锁变更阶段 (mutation_phase_unlocked=true)
    end
    rect rgb(255, 238, 238)
        Note over Agent,RT: Phase 4: REMEDIATE (HITL / Backup)
        Agent->>Policy: 申请执行 sync_env_secret / patch_* / restart_service
        Policy-->>Agent: 校验通过并记录 Backup ID
        Tools->>RT: 修改磁盘文件 + 重建受影响容器
    end
    rect rgb(235, 255, 240)
        Note over Agent,RT: Phase 5: VERIFY & POSTMORTEM
        Agent->>Tools: list_services(), probe_http_health(), audit_netbox_config()
        RT-->>Agent: 5/5 容器 healthy, HTTP 200, 0 CRITICAL/HIGH
        Agent-->>User: 输出总结 + trace.jsonl + postmortem.md
    end
```

---

## 3. 原生 Tool Calling 工具清单（14 个）

所有工具通过 Pydantic v2 模型自动生成 OpenAI `tools` JSON Schema，并按风险分级管控：

| 阶段 | 工具名称 | 风险级别 | 核心职责 |
|---|---|---|---|
| **Observe** | `list_services` | `READ_ONLY` | 获取 5 个服务的运行状态、健康检查、端口映射、重启次数与依赖关系 |
| **Observe** | `get_service_logs` | `READ_ONLY` | 拉取指定容器最近日志（内联密钥自动脱敏） |
| **Observe** | `inspect_service` | `READ_ONLY` | 查看容器镜像、端口、env_file、Granian 端口与脱敏环境变量 |
| **Observe** | `read_project_file` | `READ_ONLY` | 安全读取工作区内文件；`.env` 自动进行 SHA-256 指纹脱敏 |
| **Observe** | `probe_http_health` | `READ_ONLY` | 对 `http://localhost:8000/login/` 发起外部可用性 HTTP 探测 |
| **Analyze** | `inspect_compose_topology` | `READ_ONLY` | 合并解析 `docker-compose.yml` 与 `docker-compose.override.yml` 拓扑与 DAG |
| **Analyze** | `audit_netbox_config` | `READ_ONLY` | 跨文件确定性审计（密码指纹漂移、Django 互斥配置、端口错配、加固项） |
| **Analyze** | `fetch_upstream_netbox_info` | `READ_ONLY` | 对比本地 `VERSION` 与 GitHub 上游 `netbox-docker` 最新版本及提交 |
| **Propose** | `propose_remediation` | `READ_ONLY` | 提交结构化根因、风险等级、回滚与验证方案，并解锁写操作权限 |
| **Remediate** | `sync_env_secret` | `HIGH_RISK_MUTATION` | 跨 `.env` 文件直接同步密钥并自动备份，仅向模型返回 SHA-256 指纹 |
| **Remediate** | `patch_env_file` | `LOW` / `HIGH_RISK_MUTATION` | 保注释更新/新增 `.env` 配置项并自动备份（按是否涉密动态分级） |
| **Remediate** | `patch_compose_override` | `HIGH_RISK_MUTATION` | 安全更新 `docker-compose.override.yml`（`ports`/`restart`/`mem_limit`/`cpus`） |
| **Remediate** | `restart_service` | `HIGH_RISK_MUTATION` | 重建/重启服务（`--force-recreate`）使磁盘配置生效并返回最新健康状态 |
| **Remediate** | `rollback_change` | `LOW_RISK_MUTATION` | 根据 `backup_id` 将修改文件原子恢复至变更前快照 |

---

## 4. 内置 4 个真实故障与运维场景

| 场景名 | 严重程度 | 注入的真实配置缺陷 | 考察的 Agent 能力 |
|---|---|---|---|
| `db-auth-drift` | `CRITICAL` | 轮转了 `env/postgres.env:POSTGRES_PASSWORD`，未同步 `env/netbox.env:DB_PASSWORD`，导致 `netbox` 认证失败并阻塞 `netbox-worker` | 区分直接故障与级联故障、零明文同步密钥、按依赖顺序重建容器 |
| `redis-email-misconfig` | `CRITICAL` | 同时开启互斥的 `EMAIL_USE_SSL=true` 与 `EMAIL_USE_TLS=true`、漂移 `REDIS_PASSWORD`、设置冲突的 `DB_CONN_MAX_AGE=300` | 多故障并发定位（不被首个堆栈遮蔽）、一次性制定完整修复方案并全部清零 |
| `port-mapping-mismatch` | `HIGH` | `docker-compose.override.yml` 映射 `8000:8000`，而 `docker/launch-netbox.sh` 在容器 `8080` 启动 Granian | 识破“容器健康但外部连接重置”的假阳性状态，交叉比对脚本与 Compose 配置 |
| `prod-hardening-audit` | `MEDIUM` | 基线服务虽健康，但存在 `CORS_ORIGIN_ALLOW_ALL=True`、`METRICS_ENABLED=false`、缺少 `restart` 与 `mem_limit` | 主动式 SRE 生产就绪度审计与非破坏性配置加固 |

---

## 5. 快速开始

### 5.1 环境准备（使用 `uv`）

```bash
git clone https://github.com/xuning-w/netbox-sre-agent.git
cd netbox-sre-agent
uv sync --all-extras
```

配置至少一个 OpenAI 兼容模型密钥（支持自动检测 `DEEPSEEK_API_KEY` → `DASHSCOPE_API_KEY` → `OPENAI_API_KEY`，也可通过 `--provider` 指定）：

```bash
cp .env.example .env
# 在环境变量或 .env 中设置 DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY
```

### 5.2 初始化目标工作区并自检

```bash
uv run netbox-sre-agent init-workspace   # 自动克隆 netbox-community/netbox-docker 到 ./workspace/netbox-docker
uv run netbox-sre-agent doctor           # 检查工作区与可用大模型
uv run netbox-sre-agent scenarios        # 查看全部内置场景
```

### 5.3 一键运行闭环 SRE Agent（Sandbox 模式）

```bash
# 交互式人工审批（默认开启 HITL 确认）
uv run netbox-sre-agent run --scenario db-auth-drift

# 自动审批模式（适合自动化验证与演示）
uv run netbox-sre-agent run --scenario db-auth-drift --auto-approve
uv run netbox-sre-agent run --scenario redis-email-misconfig --auto-approve
uv run netbox-sre-agent run --scenario port-mapping-mismatch --auto-approve

# 只读演练模式（观察 + 诊断 + 生成提案，拦截一切真实变更）
uv run netbox-sre-agent run --scenario db-auth-drift --dry-run

# 自然语言自由排查
uv run netbox-sre-agent chat "检查 netbox-docker 当前是否存在端口或 Redis 配置风险，并给出加固建议" --dry-run
```

### 5.4 切换至真实 Docker Compose 运行时（可选）

如果本地已启动 Docker Daemon 并在 `./workspace/netbox-docker` 启动了真实容器（`docker compose up -d`），只需加上 `--runtime docker`：

```bash
uv run netbox-sre-agent audit --runtime docker
uv run netbox-sre-agent run --scenario db-auth-drift --runtime docker
```

---

## 6. 真实大模型运行效果摘要

以下为使用真实 `deepseek/deepseek-chat` 在真实 `netbox-docker` 仓库上的实测结果（完整执行轨迹与细节见 [`docs/demo_transcripts.md`](docs/demo_transcripts.md)）：

| 实测场景 | Run ID | 步数 / Tool Calls | Token 消耗 | 修复与验证结论 |
|---|---|---:|---:|---|
| `db-auth-drift` | `20261130T052710Z-f19c7b` | 10 步 / 20 次 | 81,276 | 零明文同步 `DB_PASSWORD`（`sha256:18eb1ebb` → `sha256:963e7c4b`），重建 `netbox` & `netbox-worker`，5 服务全健康，HTTP 200 OK |
| `redis-email-misconfig` | `20261130T052749Z-f17e56` | 11 步 / 24 次 | 98,833 | 一次性清零 Email SSL/TLS 冲突、Redis 密码漂移、`DB_CONN_MAX_AGE` 冲突及加固项，0 审计告警，HTTP 200 OK |
| `port-mapping-mismatch` | `20261130T052817Z-786011` | 8 步 / 14 次 | 55,044 | 定位 `8000:8000` 与 `GRANIAN_PORT=8080` 错配并修复重建，外部探测恢复 HTTP 200 OK |

---

## 7. 工程质量保障与扩展能力

### 7.1 单元测试与代码检查

```bash
uv run ruff check src tests
uv run pytest -v
```

测试套件覆盖：
- `tests/test_safety.py`：`.env` 指纹脱敏、路径防穿越、备份与原子回滚、提案门禁与 Dry-Run / HITL 策略；
- `tests/test_sandbox_and_audit.py`：容器未重建不生效的状态机隔离、多故障交叉审计与 4 个场景验证；
- `tests/test_tools_registry.py`：14 个工具 OpenAI Schema 校验、`sync_env_secret` 零明文泄漏验证；
- `tests/test_agent_loop.py`：使用 `ScriptedMockLLM` 端到端验证 `DETECT -> DIAGNOSE -> PROPOSE -> REMEDIATE -> VERIFY -> COMPLETED` 全闭环、`trace.jsonl` 与 `postmortem.md` 生成。

### 7.2 扩展能力设计

- **扩展新工具**：在 `src/netbox_sre_agent/tools/` 中定义一个 Pydantic 参数模型 + `ToolDefinition`，注册到 `ToolRegistry` 即可自动生成 OpenAI Function Schema 并受 `SafetyPolicy` 风险门禁保护。
- **扩展新运行时（如 Kubernetes / Nomad）**：实现 `RuntimeAdapter` 抽象基类（`list_services` / `get_logs` / `inspect_service` / `restart_service` / `probe_http_health`），即可复用全套诊断与编排逻辑。
- **接入监控告警 / Webhook**：通过 `SREAgentOrchestrator.run(goal=alert_payload)` 可直接对接 Prometheus Alertmanager、PagerDuty 或飞书/Slack 告警机器人，实现告警触发的自动初诊与工单复盘。
