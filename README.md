# NetBox SRE Agent

> **一个给 [`netbox-community/netbox-docker`](https://github.com/netbox-community/netbox-docker) 当“AI 运维值班员”的 Tool-Calling Agent（含 FastAPI + Vue 3 实时交互控制台）。**  
> 它不是只会聊天的机器人，而是能自己**看容器 → 翻日志 → 查配置 → 写修复方案 → 改文件 → 重启服务 → 复测网页 → 写复盘报告**的实战型运维助手。

[![Online Demo](https://img.shields.io/badge/Online%20Demo-sre.wxncloud.com-10b981?logo=google-chrome&logoColor=white)](https://sre.wxncloud.com)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![FastAPI + Vue 3](https://img.shields.io/badge/UI-FastAPI%20%2B%20Vue%203-indigo.svg)](#6-web-%E6%8E%A7%E5%88%B6%E5%8F%B0fastApi--vue-3)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> **在线体验地址**：**https://sre.wxncloud.com**  
> 支持直接切换 **「真实大模型 (DeepSeek)」**（每小时按 IP 限流 15 次）与 **「零成本仿真演示」** 两种引擎，并锁定在安全的 `Sandbox` 沙盒模式运行，随时可点击故障注入、人工审批放行或一键恢复基线。

---

## 1. 这个项目是干什么的？

平时用 Docker Compose 跑 NetBox（一共 5 个服务：`netbox`、`netbox-worker`、`postgres`、`redis`、`redis-cache`），最头疼的就是配置分散在好几个 `.env` 和 `docker-compose*.yml` 文件里。一旦出故障，SRE 工程师的标准排查动作通常是：

> 看看哪个容器挂了 → 翻报错日志 → 对比几个配置文件找原因 → 备份并改配置 → 重建容器 → 刷一下 `/login/` 页面确认恢复 → 写一份事故复盘。

**`netbox-sre-agent` 就是用大模型 + 原生 Tool Calling 把上面整套动作自动化，并配上了一套可实时观察和审批的 Web 控制台。**  
它直接把官方的 [`netbox-community/netbox-docker`](https://github.com/netbox-community/netbox-docker) 仓库克隆到本地作为真实操作对象，出了问题会自己调用 14 个工具一步步查明原因、改好配置、重启验证，并在每次跑完后留下一份完整的执行轨迹（`trace.jsonl`）和 Markdown 事故复盘（`postmortem.md`）。

---

## 2. AI 怎么一步步修好故障？（工作流程）

```mermaid
flowchart LR
    A["1. 发现异常<br/>查容器状态 + 探活网页"] --> B["2. 排查找根因<br/>翻日志 + 读文件 + 配置体检"]
    B --> C["3. 先写修复方案<br/>说明根因/风险/回滚办法"]
    C --> D{"4. 安全门禁<br/>人工确认 / Dry-Run"}
    D -->|同意执行| E["改配置(自动备份) + 重建容器"]
    D -->|拒绝或仅演练| G["停止修改，输出诊断报告"]
    E --> F["5. 复测验证<br/>5个容器全健康 + HTTP 200"]
    F --> H["6. 自动生成<br/>trace.jsonl + postmortem.md"]
```

核心原则很朴素：**不靠猜、不瞎改、改完必须自己测通才算完。**

---

## 3. 大家最关心的安全问题：怎么防止 AI 乱改、把密码发给大模型？

在运维场景给 AI 写权限，最怕两件事：一是“没搞清楚就乱改配置/乱重启”，二是“把数据库密码直接喂给大模型”。这个项目在代码层卡死了 4 道保险：

1. **没写修复方案，代码直接不让改**
   - AI 必须先调用 `propose_remediation` 把根因、影响范围、风险等级、回滚方案写清楚，工具注册中心（`SafetyPolicy`）才会解锁写操作权限；跳过这一步直接调改文件或重启工具会被硬拦截。
2. **高危操作默认问人（HITL 人工审批）**
   - 改 Compose 文件、同步密钥、重启容器前，CLI 终端和 Web 控制台都会弹出审批窗口给你看参数，点同意才真正执行。
   - 也支持 `--dry-run`（只查原因、出方案，绝不改任何文件）和 `--auto-approve`（全自动模式）。
3. **密码绝不传给大模型（零明文设计）**
   - 读 `.env` 或看容器环境变量时，所有 `PASSWORD` / `SECRET` / `TOKEN` / `PEPPER` 字段都会自动打码成 8 位哈希指纹，例如 `<REDACTED:sha256:963e7c4b>`。
   - 发现两处密码对不上时，AI 调用 `sync_env_secret` 直接在本地磁盘把正确密码同步过去，只把“同步前后的指纹”返回给模型——**明文密码全程不进 Prompt、不进日志、不出本地**。
4. **改之前自动备份，改坏一键撤回**
   - 每次修改配置前，都会把原文件备份到 `.sre-backups/<backup_id>/`，出问题随时调用 `rollback_change(backup_id)` 恢复原样；同时 `PathGuard` 会拦截 `../` 或 `.git` 等越权路径访问。

---

## 4. 两种运行模式：开箱即用，也能连真容器

为了方便在没有启动 Docker、或者不想拉取几个 G 镜像的环境下也能完整跑通排查闭环，项目把“操作对象”抽成了一个统一接口（`RuntimeAdapter`），提供两种模式：

| 模式 | 参数 | 背后是怎么跑的？ | 适用场景 |
|---|---|---|---|
| **Sandbox 沙盒模式（默认）** | `--runtime sandbox` | 直接使用克隆下来的真实 `netbox-docker` 文件，用状态机模拟 5 个容器的启停和健康检查。**而且严格遵守 Docker 的真实规律：只改 `.env` 不执行重建容器（`restart_service`），容器里读到的还是旧配置，不会自愈！** | 本地快速体验、离线回归测试、故障演练，几秒钟就能跑完一次真实大模型闭环。 |
| **Docker 真实模式** | `--runtime docker` | 直接调用本地的 `docker compose ps` / `logs` / `up --force-recreate` 和真实 HTTP 请求。 | 本地已启动 Docker Desktop 和 `netbox-docker` 容器，让 AI 直接接管真实容器（Agent 与 14 个工具代码一行不用改）。 |

---

## 5. AI 手里有哪些“真工具”？（14 个原生 Tool Calling 工具）

所有工具都用 Pydantic 定义参数，自动转成 OpenAI 标准 Function Calling Schema 给大模型调用：

| 分类 | 工具名 | 风险级别 | 大白话解释 |
|---|---|---|---|
| **看现场** | `list_services` | 只读 | 看 5 个容器谁在运行、谁不健康、端口映射了啥 |
| **看现场** | `get_service_logs` | 只读 | 拉取某个容器最近的日志（内联密码自动打码） |
| **看现场** | `inspect_service` | 只读 | 看某个容器的镜像、启动命令和脱敏后的环境变量 |
| **看现场** | `read_project_file` | 只读 | 读工作区里的文件（`.env` 会自动打码成指纹） |
| **看现场** | `probe_http_health` | 只读 | 模拟用户访问 `http://localhost:8000/login/`，看网页通不通 |
| **做体检** | `inspect_compose_topology` | 只读 | 把 `docker-compose.yml` 和 `override.yml` 合并起来看依赖关系和端口 |
| **做体检** | `audit_netbox_config` | 只读 | 一键做跨文件配置体检：查密码指纹不一致、邮箱冲突、端口错配和生产加固项 |
| **做体检** | `fetch_upstream_netbox_info` | 只读 | 对比本地 `VERSION` 和 GitHub 上游仓库最新版本 |
| **出方案** | `propose_remediation` | 只读 | 提交结构化排障方案与回滚计划，提交后才解锁写操作 |
| **动手修** | `sync_env_secret` | 高危变更 | 在本地磁盘直接同步两个 `.env` 里的密钥并备份，不漏明文 |
| **动手修** | `patch_env_file` | 低/高危变更 | 保留原注释地修改 `.env` 里的非敏感开关（例如关掉多余的 SSL） |
| **动手修** | `patch_compose_override` | 高危变更 | 安全修改 `docker-compose.override.yml` 的端口、重启策略或内存限制 |
| **动手修** | `restart_service` | 高危变更 | 重建/重启指定容器（`--force-recreate`），让新配置真正生效 |
| **动手修** | `rollback_change` | 低危变更 | 拿着 `backup_id` 把改过的文件秒级恢复原样 |

---

## 6. Web 控制台（FastAPI + Vue 3）

除了命令行工具，项目还内置了一套 **FastAPI + Vue 3** 交互式 Web 控制台：

- **视觉与交互**：参考 Antigravity 蓝白通透玻璃拟态风格，内置 60fps 粒子物理背景、动态 5 阶段进度条（`发现异常 → 排查找根因 → 写修复方案 → 安全处置 → 复测确认`）。
- **实时 SSE 推流**：后端通过 Server-Sent Events（`/api/runs/{session_id}/stream`）实时推送容器拓扑变化与 AI 每一步 Tool Calling 的参数和脱敏返回值。
- **浏览器内人工审批（HITL）**：开启人工审批模式后，AI 每次改文件或重启容器前都会在页面弹出确认框，点击「批准」或「拒绝」直接控制后端线程继续或拦截。
- **零泄密文件与审计视图**：可直接在页面查看 5 个服务的实时日志、`audit_netbox_config` 体检项、自动打码后的 `.env` 文件和自动生成的 `postmortem.md` 复盘报告。

### 启动 Web 控制台（推荐单端口构建模式）

```bash
# 1. 构建 Vue 3 前端静态资源
cd frontend
npm install && npm run build
cd ..

# 2. 启动 FastAPI 服务（自动托管前端页面与全部 /api 接口）
uv run netbox-sre-agent serve --port 8088
```

浏览器打开 **http://127.0.0.1:8088** 即可使用。

> **前后端热更新开发模式**：一个终端运行 `uv run netbox-sre-agent serve --port 8088`，另一个终端运行 `cd frontend && npm run dev`，访问 http://localhost:5173 。

---

## 7. 内置的 4 个真实故障场景

项目内置了 4 个一键注入的典型事故（直接修改真实的 `netbox-docker` 配置文件）：

1. **`db-auth-drift`（数据库密码改了一半，网站和后台全挂）**
   - 有人把 `env/postgres.env` 里的数据库密码改了，忘了同步改 `env/netbox.env` 的 `DB_PASSWORD`，导致 `netbox` 认证失败一直重启，`netbox-worker` 也被健康检查依赖卡住。
2. **`redis-email-misconfig`（一次上线带出 3 个配置雷区）**
   - 同时打开了互斥的 `EMAIL_USE_SSL=true` 和 `EMAIL_USE_TLS=true`（Django 直接报错退出）、把 `REDIS_PASSWORD` 改漂移了、还把 `DB_CONN_MAX_AGE` 设成了和连接池冲突的 `300`。
3. **`port-mapping-mismatch`（“容器全绿但网页打不开”的经典假阳性）**
   - 5 个容器全显示 `running (healthy)`，但访问 `http://localhost:8000/login/` 连接重置。原因是容器内健康检查打的是 `8080` 端口，而 `docker-compose.override.yml` 错配成了 `"8000:8000"`。
4. **`prod-hardening-audit`（主动体检与生产加固）**
   - 服务能跑但全是默认配置（开着全域名 CORS、Prometheus 指标没开、缺少重启策略和内存上限），让 AI 做一次主动体检并安全加固。

---

## 8. 3 步快速上手（CLI 与测试）

### 第 1 步：装依赖 & 配一个大模型 Key

**方式 A：使用 `uv`（推荐）**
```bash
git clone https://github.com/xuning-w/netbox-sre-agent.git
cd netbox-sre-agent
uv sync --all-extras
```

**方式 B：使用 `conda` 或服务器原生 Python + `requirements.txt`**
```bash
git clone https://github.com/xuning-w/netbox-sre-agent.git
cd netbox-sre-agent
conda create -n netbox-sre python=3.12 -y && conda activate netbox-sre
pip install -r requirements.txt
pip install -e . --no-deps
```

项目会自动按顺序检测环境变量或 `.env` 文件里的 `DEEPSEEK_API_KEY` → `DASHSCOPE_API_KEY`（通义千问）→ `OPENAI_API_KEY`，配置任意一个即可：

```bash
cp .env.example .env
# 在 .env 或终端里 export 你的 API Key，例如：
# export DEEPSEEK_API_KEY="sk-..."
```

### 第 2 步：拉取官方 `netbox-docker` 并做环境自检

```bash
uv run netbox-sre-agent init-workspace   # 把官方 netbox-docker 克隆到 ./workspace/netbox-docker
uv run netbox-sre-agent doctor           # 检查工作区和检测到的模型
uv run netbox-sre-agent scenarios        # 查看内置的 4 个故障场景
```

### 第 3 步：运行 CLI 闭环排障

```bash
# 1）带人工审批的完整闭环
uv run netbox-sre-agent run --scenario db-auth-drift

# 2）全自动跑完（3 个核心故障场景）
uv run netbox-sre-agent run --scenario db-auth-drift --auto-approve
uv run netbox-sre-agent run --scenario redis-email-misconfig --auto-approve
uv run netbox-sre-agent run --scenario port-mapping-mismatch --auto-approve

# 3）只排查不动手（安全演练模式）
uv run netbox-sre-agent run --scenario db-auth-drift --dry-run

# 4）自然语言派活
uv run netbox-sre-agent chat "检查一下当前 netbox-docker 有没有端口或 Redis 隐患，给出修复建议" --dry-run
```

如果本地已经启动真实 Docker 容器（在 `workspace/netbox-docker` 里运行了 `docker compose up -d`），加上 `--runtime docker` 即可：

```bash
uv run netbox-sre-agent audit --runtime docker
uv run netbox-sre-agent run --scenario db-auth-drift --runtime docker
```

---

## 9. 真实大模型实测成绩单

使用真实 `deepseek/deepseek-chat` 模型在真实克隆的 `netbox-docker` 工作区上连续实测了 3 个故障场景，全部一次性自动修好并通过验证（完整调用轨迹与报告见 [`docs/demo_transcripts.md`](docs/demo_transcripts.md)）：

| 实测场景 | Run ID | 耗时步数 / 工具调用 | Token 消耗 | 实际做了什么 & 验证结果 |
|---|---|---:|---:|---|
| `db-auth-drift` | `20261130T052710Z-f19c7b` | 10 步 / 20 次 | 81,276 | 零明文同步 `DB_PASSWORD`（`sha256:18eb1ebb` → `sha256:963e7c4b`），备份 ID `20261130T052724Z-b63c08`，重建 `netbox` & `netbox-worker`，5 服务全健康，HTTP `200 OK` |
| `redis-email-misconfig` | `20261130T052749Z-f17e56` | 11 步 / 24 次 | 98,833 | 一次性修掉 Email SSL/TLS 互斥、Redis 密码漂移、`DB_CONN_MAX_AGE` 冲突与加固项（共 6 个备份快照），重建后审计告警归 `0`，HTTP `200 OK` |
| `port-mapping-mismatch` | `20261130T052817Z-786011` | 8 步 / 14 次 | 55,044 | 揪出 `8000:8000` 与 Granian `8080` 端口错配，备份 `20261130T052827Z-52c7b4` 并改成 `8000:8080` 重建 `netbox`，外部 HTTP 恢复 `200 OK` |

---

## 10. 自动化测试与扩展能力

```bash
uv run ruff check src tests
uv run pytest -v
```

测试套件覆盖：`.env` 指纹脱敏与路径防穿越、备份与原子回滚、未提案拦截与 Dry-Run / HITL 门禁、状态机容器隔离、14 个工具 Schema 与零明文同步、MockLLM 端到端闭环，以及 FastAPI + SSE + 浏览器 HITL 审批桥接接口。

### 扩展方向
- **加新工具**：在 `src/netbox_sre_agent/tools/` 下定义 Pydantic 参数模型并注册到 `ToolRegistry`，自动生成 OpenAI Schema 并纳入 `SafetyPolicy` 风险门禁。
- **换运行环境（如 Kubernetes）**：继承 `RuntimeAdapter` 实现 5 个标准接口即可平滑接入，上层 Agent 逻辑与 Web 控制台无需改动。
- **接告警源**：将 Prometheus Alertmanager / 飞书 / Slack 告警内容直接传入 `SREAgentOrchestrator.run(goal=...)`，实现告警触发的自动初诊与复盘。
