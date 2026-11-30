# NetBox SRE Agent

> **一个给 [`netbox-community/netbox-docker`](https://github.com/netbox-community/netbox-docker) 当“AI 运维值班员”的 Tool-Calling Agent。**  
> 它不是只会聊天的机器人，而是能自己**看容器 → 翻日志 → 查配置 → 写修复方案 → 改文件 → 重启服务 → 复测网页 → 写复盘报告**的实战型运维助手。

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## 1. 一分钟看懂：这个项目是干什么的？

平时在公司用 Docker Compose 跑 NetBox（一共 5 个服务：`netbox`、`netbox-worker`、`postgres`、`redis`、`redis-cache`），最头疼的就是配置分散在好几个 `.env` 和 `docker-compose*.yml` 文件里。一旦出故障，SRE 工程师的标准动作通常是：

> 看看哪个容器挂了 → 翻报错日志 → 对比几个配置文件找原因 → 备份并改配置 → 重建容器 → 刷一下 `/login/` 页面确认恢复 → 写一份事故复盘。

**`netbox-sre-agent` 就是用大模型 + 原生 Tool Calling 把上面整套动作自动化。**  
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

核心讲究一句话：**不靠猜、不瞎改、改完必须自己测通才算完。**

---

## 3. 大家最关心的安全问题：怎么防止 AI 乱改、把密码发给大模型？

在生产环境给 AI 写权限，最怕两件事：一是“没搞清楚就乱改配置/乱重启”，二是“把数据库密码直接喂给大模型”。这个项目在代码层卡死了 4 道保险：

1. **没写修复方案，代码直接不让改**
   - AI 必须先调用 `propose_remediation` 把根因、影响范围、风险等级、回滚方案写清楚，工具注册中心（`SafetyPolicy`）才会解锁写操作权限；跳过这一步直接调改文件或重启工具会被硬拦截。
2. **高危操作默认问人（HITL）**
   - 改 Compose 文件、同步密钥、重启容器前，终端默认会弹出确认框给你看参数，你敲 `y` 才真正执行。
   - 也支持 `--dry-run`（只查原因、出方案，绝不改任何文件）和 `--auto-approve`（全自动演示）。
3. **密码绝不传给大模型（零明文设计）**
   - 用 `read_project_file` 读 `.env` 或 `inspect_service` 看环境变量时，所有 `PASSWORD` / `SECRET` / `TOKEN` / `PEPPER` 字段都会自动打码成 8 位哈希指纹，例如 `<REDACTED:sha256:963e7c4b>`。
   - 发现两处密码对不上时，AI 调用 `sync_env_secret` 直接在本地磁盘把正确密码同步过去，只把“同步前后的指纹”返回给模型——**明文密码全程不进 Prompt、不进日志、不出本地**。
4. **改之前自动备份，改坏一键撤回**
   - 每次修改配置前，都会把原文件备份到 `.sre-backups/<backup_id>/`，出问题随时调用 `rollback_change(backup_id)` 恢复原样；同时 `PathGuard` 会拦截 `../` 或 `.git` 等越权路径访问。

---

## 4. 为什么面试官 1 分钟就能跑起来？（两种运行模式）

为了方便在没有启动 Docker、或者不想拉取几个 G 镜像的电脑上快速验证效果，项目把“操作对象”抽成了一个统一接口（`RuntimeAdapter`），提供两种模式：

| 模式 | 命令参数 | 背后是怎么跑的？ | 适合谁 / 什么时候用 |
|---|---|---|---|
| **Sandbox 沙盒模式（默认）** | `--runtime sandbox` | 直接使用克隆下来的真实 `netbox-docker` 文件，用状态机模拟 5 个容器的启停和健康检查。**而且严格遵守 Docker 的真实规律：只改 `.env` 不执行重建容器（`restart_service`），容器里读到的还是旧配置，不会自愈！** | **面试官体验 / 日常调试 / 自动化测试**：不用装大镜像、不用等 90 秒初始化数据库，几秒钟就能跑完真实大模型闭环。 |
| **Docker 真实模式** | `--runtime docker` | 直接调用本地的 `docker compose ps` / `logs` / `up --force-recreate` 和真实 HTTP 请求。 | 本地已经起好 Docker Desktop 和 `netbox-docker` 容器，想让 AI 直接操作真实容器时使用（Agent 和 14 个工具代码一行不用改）。 |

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

## 6. 内置的 4 个真实“值班翻车”场景

你不需要自己手动造故障，项目内置了 4 个一键注入的典型事故（直接改在真实的 `netbox-docker` 文件上）：

1. **`db-auth-drift`（数据库密码改了一半，网站和后台全挂）**
   - **事故现场**：有人把 `env/postgres.env` 里的数据库密码改了，忘了同步改 `env/netbox.env` 的 `DB_PASSWORD`。结果 `netbox` 登录数据库失败一直重启，`netbox-worker` 也因为等不到 `netbox` 变健康而被卡住。
   - **看点**：AI 要区分“谁是真凶（`netbox` 认证失败）、谁是躺枪的（`netbox-worker` 被依赖卡住）、谁不用乱动（`postgres` 本身好好的别瞎重启）”，还要用 `sync_env_secret` 零明文把密码对齐。
2. **`redis-email-misconfig`（一次上线带出 3 个配置雷区）**
   - **事故现场**：一次错误配置同时打开了互斥的 `EMAIL_USE_SSL=true` 和 `EMAIL_USE_TLS=true`（Django 直接报错退出）、把 `REDIS_PASSWORD` 改漂移了、还把 `DB_CONN_MAX_AGE` 设成了和连接池冲突的 `300`。
   - **看点**：AI 不能只看到第一个报错就草草了事，而是要把几个文件中的隐患全部翻出来，一次制定方案全部修干净。
3. **`port-mapping-mismatch`（“容器全绿但网页打不开”的经典假阳性）**
   - **事故现场**：5 个容器全显示 `running (healthy)`，但用户访问 `http://localhost:8000/login/` 一直连接重置。原因是容器内部健康检查访问的是容器内 `8080` 端口，而 `docker-compose.override.yml` 错配成了 `"8000:8000"`。
   - **看点**：AI 需要交叉对比 `docker/health.sh`、`docker/launch-netbox.sh`（Granian 默认监听 `8080`）和 `docker-compose.override.yml`，找出这个“容器看似健康但外部不通”的隐蔽 bug。
4. **`prod-hardening-audit`（主动体检与生产加固）**
   - **事故现场**：系统目前能跑，但全是默认配置（开着全域名 CORS、Prometheus 指标没开、没有重启策略和内存上限）。
   - **看点**：让 AI 主动给线上环境做一次体检，并在不弄挂服务的前提下把加固项落盘生效。

---

## 7. 3 步快速上手（复制就能跑）

### 第 1 步：装依赖 & 配一个大模型 Key

```bash
git clone https://github.com/xuning-w/netbox-sre-agent.git
cd netbox-sre-agent
uv sync --all-extras
```

项目会自动按顺序检测环境变量或 `.env` 文件里的 `DEEPSEEK_API_KEY` → `DASHSCOPE_API_KEY`（通义千问）→ `OPENAI_API_KEY`，你只需配置任意一个即可：

```bash
cp .env.example .env
# 在 .env 或当前终端里 export 你的 API Key，例如：
# export DEEPSEEK_API_KEY="sk-..."
```

### 第 2 步：一键拉取官方 `netbox-docker` 并做环境自检

```bash
uv run netbox-sre-agent init-workspace   # 把官方 netbox-docker 克隆到 ./workspace/netbox-docker
uv run netbox-sre-agent doctor           # 检查工作区和检测到的模型
uv run netbox-sre-agent scenarios        # 查看内置的 4 个故障场景
```

### 第 3 步：跑起来看看效果！

```bash
# 1）带人工审批的完整闭环（每一步修改/重启前都会让你确认 y/N）
uv run netbox-sre-agent run --scenario db-auth-drift

# 2）全自动跑完（适合快速看演示）
uv run netbox-sre-agent run --scenario db-auth-drift --auto-approve
uv run netbox-sre-agent run --scenario redis-email-misconfig --auto-approve
uv run netbox-sre-agent run --scenario port-mapping-mismatch --auto-approve

# 3）只排查不动手（安全演练模式）
uv run netbox-sre-agent run --scenario db-auth-drift --dry-run

# 4）像聊天一样给它派活
uv run netbox-sre-agent chat "检查一下当前 netbox-docker 有没有端口或 Redis 隐患，给出修复建议" --dry-run
```

如果你本地已经启动了真实 Docker 容器（在 `workspace/netbox-docker` 里执行过 `docker compose up -d`），只需加一个 `--runtime docker`：

```bash
uv run netbox-sre-agent audit --runtime docker
uv run netbox-sre-agent run --scenario db-auth-drift --runtime docker
```

---

## 8. 真实大模型实测成绩单

我们用真实的 `deepseek/deepseek-chat` 模型在真实克隆的 `netbox-docker` 工作区上连续实测了 3 个故障场景，全部一次性自动修好并通过终端复测（详细的每步工具调用记录、根因分析与生成的报告请见 [`docs/demo_transcripts.md`](docs/demo_transcripts.md)）：

| 实测场景 | Run ID | 耗时步数 / 工具调用 | Token 消耗 | 实际做了什么 & 验证结果 |
|---|---|---:|---:|---|
| `db-auth-drift` | `20261130T052710Z-f19c7b` | 10 步 / 20 次 | 81,276 | 零明文同步 `DB_PASSWORD`（`sha256:18eb1ebb` → `sha256:963e7c4b`），备份 ID `20261130T052724Z-b63c08`，重建 `netbox` & `netbox-worker`，5 服务全健康，HTTP `200 OK` |
| `redis-email-misconfig` | `20261130T052749Z-f17e56` | 11 步 / 24 次 | 98,833 | 一次性修掉 Email SSL/TLS 互斥、Redis 密码漂移、`DB_CONN_MAX_AGE` 冲突与加固项（共 6 个备份快照），重建后审计告警归 `0`，HTTP `200 OK` |
| `port-mapping-mismatch` | `20261130T052817Z-786011` | 8 步 / 14 次 | 55,044 | 揪出 `8000:8000` 与 Granian `8080` 端口错配，备份 `20261130T052827Z-52c7b4` 并改成 `8000:8080` 重建 `netbox`，外部 HTTP 恢复 `200 OK` |

---

## 9. 工程结构与测试验证

跑一下本地检查和自动化测试（不花任何大模型 Token）：

```bash
uv run ruff check src tests
uv run pytest -v
```

测试覆盖了：脱敏指纹与路径防穿越、备份与回滚、未提案拦截与 Dry-Run / HITL 门禁、只改文件不重启不生效的状态机验证、14 个工具 Schema 与零明文同步，以及用 `MockLLM` 跑通整套闭环和报告生成。

### 以后想扩展新能力怎么加？
- **加新工具**：在 `src/netbox_sre_agent/tools/` 下写一个 Pydantic 参数类并注册到 `ToolRegistry`，框架会自动生成 OpenAI Schema 并套上安全门禁。
- **换运行环境（比如 Kubernetes）**：继承 `RuntimeAdapter` 实现那 5 个标准方法（查服务、查日志、查详情、重启、HTTP 探活），上面的 Agent 和安全策略完全不用动。
- **接告警机器人**：直接把 Prometheus Alertmanager 或飞书/Slack 告警文本传给 `SREAgentOrchestrator.run(goal=...)`，就能在收到告警时自动做初诊、出提案并生成复盘文档。
