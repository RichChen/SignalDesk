# SignalDesk（中文说明）

[English](README.md) · **中文** · [![CI](https://github.com/RichChen/SignalDesk/actions/workflows/ci.yml/badge.svg)](https://github.com/RichChen/SignalDesk/actions/workflows/ci.yml)

面向微服务告警与 Agent 运行异常的 **证据优先型 AI 调查与审批后端系统**（**FastAPI + PostgreSQL / SQLite + Redis**）。

SignalDesk 将服务告警或 Agent 轨迹异常（`POST /api/traces/ingest`）转化为可调查、可审批、可追溯的工单：通过 5 步显式状态机完成分诊、只读观测、手册检索、诊断综合与策略门禁，经 SSE 向前端流式推送进度，提供只读 MCP Server 供 IDE/Agent 客户端调用，并对高风险处置强制双人审批与 SHA-256 哈希链存证。默认演示模式完全离线、确定性可复现，无需 LLM API Key。

## 系统架构

```mermaid
flowchart LR
  Alert["告警 Webhook / Agent 轨迹"] --> API["FastAPI 接口 + Idempotency-Key 去重"]
  API --> Redis["可选 Redis Lua 共享限流 & 短 TTL 缓存"]
  API --> DB[("PostgreSQL / SQLite 持久队列")]
  DB -->|"CAS 领单 + 心跳租约"| Worker["调查 Worker"]
  Worker --> FSM["5 步显式状态机"]
  FSM --> Telemetry["只读遥测适配器"]
  FSM --> RAG["Runbook 手册检索"]
  FSM --> Hash["SHA-256 证据与审计哈希链"]
  FSM --> Gate["策略门禁 + 双人审批"]
  Hash --> SSE["Web 看板 + SSE 进度推流"]
  DB --> MCP["只读 MCP Server (stdio JSON-RPC)"]
```

## 核心能力

| 模块 | 实现要点 | 代码入口 |
| --- | --- | --- |
| 5 步显式状态机 | 编排 `triage → telemetry → runbook retrieval → synthesis → policy gate`；与 LangGraph 做过 6 故障点崩溃恢复对比，恢复效果持平，选用显式实现以减少框架依赖并便于调试。 | [`app/investigator.py`](app/investigator.py)、[`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md) |
| 端到端 SSE 推流 | 向前端流式推送调查进度事件，兼容 Bearer 鉴权，断流自动降级为轮询。 | [`app/main.py`](app/main.py)、[`frontend/app.js`](frontend/app.js) |
| 只读 MCP Server | 无额外第三方 MCP SDK 依赖，基于 stdio JSON-RPC 暴露 5 个只读工具（`search_runbooks`、`get_incident_handoff`、`verify_evidence_chain`、`generate_postmortem`、`list_incidents`），供 Cursor / Claude Code 调用。 | [`app/mcp_server.py`](app/mcp_server.py) |
| 持久队列与幂等写入 | 基于 SQLite / PostgreSQL 实现持久任务队列，采用 CAS 领单、心跳租约与旧租约 fencing 防多 worker 重复执行；写入接口按 `Idempotency-Key` 去重；Postgres 使用连接池。 | [`app/queue.py`](app/queue.py)、[`app/worker.py`](app/worker.py)、[`app/idempotency.py`](app/idempotency.py)、[`app/db_pool.py`](app/db_pool.py) |
| 可选 Redis 限流与缓存 | 支持通过 Redis Lua 令牌桶实现多 worker 共享限流与短 TTL 读缓存，Redis 异常或未配置时自动降级回进程内内存实现。 | [`app/redis_backend.py`](app/redis_backend.py)、[`app/ratelimit.py`](app/ratelimit.py) |
| 双人审批与哈希链审计 | 高风险操作必须由两名不同审批人批准后方可执行；无有效证据引用时自动拒答（`ABSTAINED`）；证据与审计日志用 SHA-256 哈希链防篡改。 | [`app/evidence_review.py`](app/evidence_review.py)、[`app/citation_gate.py`](app/citation_gate.py)、[`app/action_executor.py`](app/action_executor.py) |
| AgentOps 异常接入 | 通过 `POST /api/traces/ingest` 接收 Agent 执行轨迹，针对 Prompt 注入、重复失败工具循环、策略拒绝和费用/延迟突增自动建单。 | [`app/agentops.py`](app/agentops.py) |
| 门禁账本与 CI 检查 | [`GATES.md`](GATES.md) + `scripts/check_gates.py` + 完整 pytest 套件接入 GitHub Actions，确保未经验证的实验能力不会误入默认主链路。 | [`GATES.md`](GATES.md)、[`scripts/ci_local.py`](scripts/ci_local.py) |

## 快速开始

### 1. 本地运行（默认离线演示，无需 API Key）

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
uvicorn app.main:app --reload
```

启动后访问 [http://127.0.0.1:8000](http://127.0.0.1:8000)（OpenAPI 文档在 `/docs`）。

运行完整本地检查（门禁校验 + 独立临时 SQLite 跑全套测试 + 前端语法检查）：

```bash
python scripts/ci_local.py
```

### 2. 演示与演练脚本

- **交接与关联服务发现演示**：`python -m scripts.handoff_demo --discovery` / `python -m scripts.handoff_demo --v2`
- **无浏览器冒烟与安全演练**：`python scripts/demo_smoke.py`、`python scripts/simulation_scenarios.py`
- 详细中文演练步骤见 [`docs/demo-runbook.md`](docs/demo-runbook.md)。

### 3. 接入 Cursor / Claude Code（只读 MCP Server）

```json
{
  "mcpServers": {
    "signaldesk": {
      "command": "/path/to/SignalDesk/.venv/bin/python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/path/to/SignalDesk",
      "env": {
        "SIGNALDESK_DB_PATH": "./data/signaldsk.db"
      }
    }
  }
}
```

## 文档与实验索引

- 门禁账本：[`GATES.md`](GATES.md)
- 实验总览：[`experiments/SUMMARY.md`](experiments/SUMMARY.md)
- 状态机 vs LangGraph 崩溃恢复对比：[`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md)
- Postgres 运维与恢复演练：[`docs/postgres-operations.md`](docs/postgres-operations.md) · [`docs/replay.md`](docs/replay.md)
