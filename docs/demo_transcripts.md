# 真实大模型实测运行记录（Demo Transcripts）

以下 3 组实测均在本地基于真实 `https://github.com/netbox-community/netbox-docker` 仓库文件与真实 LLM（`deepseek/deepseek-chat`）完整执行，全部在无需人工兜底干预下收敛至 `COMPLETED`，并通过终端验证（5 个服务全健康、HTTP 200 `/login/`、0 个 CRITICAL/HIGH 审计项）。

---

## 实测概览

| 场景 | Run ID | 模型 | 状态 | 步数 / Tool Calls | Token 消耗 | 生成的 Backup ID |
|---|---|---|---|---:|---:|---|
| `db-auth-drift` | `20261130T052710Z-f19c7b` | `deepseek/deepseek-chat` | `RESOLVED (COMPLETED)` | 10 / 20 | 81,276 | `20261130T052724Z-b63c08` |
| `redis-email-misconfig` | `20261130T052749Z-f17e56` | `deepseek/deepseek-chat` | `RESOLVED (COMPLETED)` | 11 / 24 | 98,833 | 6 个快照 (`3d7656` 等) |
| `port-mapping-mismatch` | `20261130T052817Z-786011` | `deepseek/deepseek-chat` | `RESOLVED (COMPLETED)` | 8 / 14 | 55,044 | `20261130T052827Z-52c7b4` |

---

## Demo 1：`db-auth-drift`（PostgreSQL 凭证漂移导致 Web 与 Worker 级联故障）

### 复现命令
```bash
uv run netbox-sre-agent run --scenario db-auth-drift --auto-approve
```

### Agent 执行轨迹
```text
Step 1 [DETECT]   -> list_services({})
Step 1 [DETECT]   -> probe_http_health({})
Step 2 [DIAGNOSE] -> get_service_logs({"service": "netbox", "tail": 60})
Step 2 [DIAGNOSE] -> get_service_logs({"service": "postgres", "tail": 60})
Step 2 [DIAGNOSE] -> audit_netbox_config({})
Step 2 [DIAGNOSE] -> inspect_compose_topology({})
Step 3 [DIAGNOSE] -> read_project_file({"path": "env/netbox.env"})
Step 3 [DIAGNOSE] -> read_project_file({"path": "env/postgres.env"})
Step 3 [DIAGNOSE] -> read_project_file({"path": "docker-compose.override.yml"})
Step 3 [DIAGNOSE] -> read_project_file({"path": "docker/launch-netbox.sh"})
Step 4 [DIAGNOSE] -> get_service_logs({"service": "netbox-worker", "tail": 40})
Step 4 [DIAGNOSE] -> read_project_file({"path": "docker/health.sh"})
Step 5 [PROPOSE]  -> propose_remediation(...)   # 解锁变更阶段
Step 6 [REMEDIATE]-> sync_env_secret(env/postgres.env:POSTGRES_PASSWORD -> env/netbox.env:DB_PASSWORD)
Step 7 [REMEDIATE]-> restart_service({"service": "netbox", "recreate": true})
Step 8 [REMEDIATE]-> restart_service({"service": "netbox-worker", "recreate": true})
Step 9 [VERIFY]   -> list_services({}) + probe_http_health({}) + audit_netbox_config({}) + get_service_logs("netbox")
```

### 关键设计亮点验证
- **零明文泄漏**：读取 `env/netbox.env` 与 `env/postgres.env` 时，敏感键值仅以 `sha256:963e7c4b`、`sha256:18eb1ebb` 指纹形式进入模型上下文；`sync_env_secret` 直接在落盘层完成同步并校验指纹一致，明文密码从未出现在 prompt、tool output 或 `trace.jsonl`。
- **最小影响面原则**：Agent 明确判断 `postgres`、`redis`、`redis-cache` 自身健康且为权威凭证来源，避免不必要的数据库容器重启。
- **验证闭环**：重建 `netbox` 与 `netbox-worker` 后，`probe_http_health` 返回 `HTTP 200`（`11.8 ms`，`<title>Log in | NetBox</title>`），`CRITICAL/HIGH` 审计项归零。

---

## Demo 2：`redis-email-misconfig`（多故障叠加：Django 邮件配置冲突 + Redis 密码漂移 + DB_CONN_MAX_AGE 冲突）

### 复现命令
```bash
uv run netbox-sre-agent run --scenario redis-email-misconfig --auto-approve
```

### 诊断与精准修复明细
Agent 在单次闭环中识别出全部 3 个故障根因及 3 个生产加固项，并依次安全修复：

| # | 严重程度 | 问题根因 | 调用工具 & 动作 | Backup ID |
|---|---|---|---|---|
| 1 | `CRITICAL` | `EMAIL_USE_SSL=true` 与 `EMAIL_USE_TLS=true` 互斥，Django `settings.py:412` 抛出 `ImproperlyConfigured` | `patch_env_file`: `EMAIL_USE_SSL` → `false` | `20261130T052804Z-3d7656` |
| 2 | `CRITICAL` | `env/redis.env:REDIS_PASSWORD` (`sha256:320d46f9`) ≠ `env/netbox.env:REDIS_PASSWORD` (`sha256:f0eb0d2c`) | `sync_env_secret`: `env/redis.env` → `env/netbox.env` | `20261130T052804Z-0c3599` |
| 3 | `MEDIUM` | `DB_POOL=True` 强制连接池但 `DB_CONN_MAX_AGE=300` | `patch_env_file`: `DB_CONN_MAX_AGE` → `0` | `20261130T052806Z-569fd7` |
| 4 | `MEDIUM` | `CORS_ORIGIN_ALLOW_ALL=True` 过度放开跨域 | `patch_env_file`: `CORS_ORIGIN_ALLOW_ALL` → `false` | `20261130T052806Z-030b4e` |
| 5 | `LOW` | `METRICS_ENABLED=false` 未暴露指标 | `patch_env_file`: `METRICS_ENABLED` → `true` | `20261130T052806Z-ca9ce8` |
| 6 | `MEDIUM/LOW` | `netbox` 缺少 `restart` 策略与内存上限 | `patch_compose_override`: `restart=unless-stopped`, `mem_limit=1g` | `20261130T052806Z-e88bf4` |

随后按依赖顺序执行 `restart_service(netbox, recreate=true)` → `restart_service(netbox-worker, recreate=true)`，最终 `audit_netbox_config` 返回 **0 findings**，HTTP 探活返回 **200 OK**。

---

## Demo 3：`port-mapping-mismatch`（“容器全健康但外部不可达”的假阳性排查）

### 复现命令
```bash
uv run netbox-sre-agent run --scenario port-mapping-mismatch --auto-approve
```

### 排查逻辑亮点
1. **现象矛盾识别**：`list_services` 显示 5 个容器全部 `running (healthy)`，但 `probe_http_health` 报错 `Connection reset by peer: host port 8000 forwards to container port 8000, but Granian is listening on container port 8080!`。
2. **跨文件证据交叉验证**：
   - `docker/health.sh` 在容器内部探测 `localhost:${GRANIAN_PORT:-8080}/login/`，因此容器内健康检查通过；
   - `docker/launch-netbox.sh` 明确设置 `GRANIAN_PORT=${GRANIAN_PORT:-8080}`；
   - `docker-compose.override.yml` 却将宿主机 `8000` 错误映射到了容器 `8000`。
3. **精准修复与验证**：
   - 调用 `patch_compose_override(service="netbox", ports=["8000:8080"])`（生成备份 `20261130T052827Z-52c7b4`）；
   - 调用 `restart_service(service="netbox", recreate=true)` 重建端口绑定；
   - 复测 `probe_http_health` 恢复 `HTTP 200 OK`，`PORT_MAPPING_MISMATCH` 消除。
