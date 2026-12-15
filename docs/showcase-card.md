# SignalDesk · 简历成果卡

## V2 求职定稿

**可直接放进简历**　开发面向微服务值班团队的故障调查工作台，使用 FastAPI、持久化任务队列和证据哈希链串联告警、调查与审批。实现按需调用链补查，通过同一请求的父子 span 发现关联服务，支持并发查询复用和按调查链接交接。

**三分钟演示**　第一分钟打开邮件延迟告警，请面试官看值班人最初能看到的邮件和配送两个候选。第二分钟点击 **Check linked services**，展示结账服务与邮件服务在告警窗内 142 条不同请求里的直接调用，指出一对父子 span 的编号。结账原本排在指标第四位，现在进入了排查名单。第三分钟复制交接内容，在同一演示进程里重新打开调查链接，展示接班人如何继续查这条请求。[启动命令与两个案例](candidate-discovery.md)

| 面试追问 | 回答要点 |
|---|---|
| 为什么把补查做成按钮？ | 预先固定的 16 起新事故里，指标前两名已覆盖 15 起。每起多做一次调用链查询，仍覆盖 15 起。已知错例说明某些事故值得查，留出结果决定了查询时机。 |
| 为什么按请求数计算？ | 一次请求可能产生多个子 span，重试会放大调用次数。先按同一 trace 内的父子 span 判断直接调用，再按不同 trace ID 统计支持这条边的请求。 |
| 两个接班人同时点会怎样？ | 服务端按调查和事故标识复用进行中的查询，同一进程内后来的请求读取已完成结果。补查失败可以重试，跨租户读取仍需通过访问检查。 |
| 能据此自动判根因吗？ | 调用关系说明值得查谁。工程师还能沿给出的 trace 核对请求结果。线上排障用时和人工节省量尚待实测。 |

[逐案评测与查询成本](../experiments/rcaeval/candidate_discovery/RESULTS.md)

## 一句话定位

**证据优先的事故响应 Agent 平台**：用显式 FSM 编排调查，用哈希链保存证据，用人工审批控制动作，并通过持久队列、fencing 和 replay 保证过程可恢复、可审计。

## 可直接展示的结果

**面试开场可以从一次换班讲起。** “我做了一个给值班工程师用的事故调查工作台。告警发生后，它把查到的证据、仍有争议的候选和下一步检查保存在同一轮调查里。接班人打开链接就能知道上一班查到了哪一步。”

PagerDuty AI 已能根据事故记录和关联的 Slack 频道生成状态更新。介绍 SignalDesk 时，可以现场展示更具体的设计选择：什么样的证据足以进入审批，证据不足时接班人能从哪条原始记录继续，以及一轮旧调查如何在新事故出现后仍然可复核。[PagerDuty AI 产品文档](https://docs.pagerduty.com/ai-automation/advance)

现场可以用 Sock Shop 案例回答“为什么不直接给根因”：支付和订单的延迟同时变化，第一名只领先约 3%，系统把两个候选和指标交给下一班。再用 Train Ticket 对照，展示证据足够区分两个候选时如何进入审批。两例的实际命令和读数见[换班演示](demo-runbook.md)。

面试官如果问“为什么要显示指标原值”，可以讲一次具体的误报。公开故障中，支付服务一个负载指标从 0 升到 0.067。原规则用极小分母归一化，把它排到了真正发生延迟的路由服务前面。我们先写下处理规则：当参考窗口中位数和中位绝对偏差都为零，保留原始读数供人核对，自动排名使用其余指标。在另选的 16 个案例上，两种规则都回答了 13 案，正确数从 10 增至 11。这是离线对照，线上处置耗时仍待验证。[规则、逐案得失与原始数据](../experiments/rcaeval/zero_baseline/README.md)

| 结果 | 说明 | 证据 |
|---|---|---|
| Recall@5 `0.6667 → 1.0000` | A0-RRF 相对词法基线的固定检索对照 | `experiments/rag/RESULTS.md` |
| 实验 FSM 恢复 `6/6` | 实验适配器的正常路径与五个断点均到达 `COMPLETED` | `experiments/replay/FAILURE_MATRIX_RESULTS.json` |
| 产品队列故障恢复 | 入队事务失败可重新发起；worker 在发布待审建议时中断，接管后同一意图只有一条动作 | `tests/test_queue.py`、`docs/deployment.md` |
| RCAEval 外部案例 | 24 起注入故障中，直接异常排序答对 23 起；离线证据规则答对 22 起、拒答 2 起，追加观测窗口未增加命中 | `experiments/rcaeval/README.md` |
| 一次副作用 | 每个恢复场景恰好保留一次模拟副作用 | `docs/replay.md` |
| G-13 人工复核 | A 区 19 correct + 1 partial，均分 `0.9750`；B 区 `11/11 refuse_ok` | `experiments/memory/HUMAN_REVIEW_G13.md` |
| 隔离 CI | 12 月 2 日 SQLite 全套 `575 passed / 22 skipped`。另在独立 PostgreSQL 16.9 实例上实测入队回滚、worker 接管和跨调查回放 | `docs/ci.md`、`tests/test_postgres_queue_concurrency.py` |
| 门禁账本 | 35 条门禁，其中 23 passed、9 blocked、3 open | `GATES.md` |
| Sandbox/canary rehearsal | 审批前拒绝；失败后可用新 attempt 重试；旧 run/version 或 lease 不能提交；3 个场景通过 | `tests/test_action_sandbox.py` |
| Browser-free demo smoke | simulate/sandbox/canary 三种模式均通过；高风险单审批 deferred，低风险动作执行，evidence chain 和 postmortem 自校验通过 | `scripts/demo_smoke.py` |
| Simulation scenario pack | 统一重放 deferred、执行、失败重试、rollback replay、stale lease/run-version 拒绝；三种模式均输出稳定 `artifact_hash`，外部网络与生产副作用均为 0 | `scripts/simulation_scenarios.py` |
| Rollback fencing | 并发 rollback 只有一个执行器获胜；重复请求 replay，不重复副作用、timeline 或 reward | `tests/test_action_execution.py` |
| Loki staging replay | 当前事故的 3 条记录通过哈希链校验（1 条日志证据、1 条手册、1 条诊断），来源可查，token 未泄露，外网请求 0 | `experiments/connectors/loki_staging_replay.py` |
| Postgres operations smoke | migration rehearsal、8 客户端 claim/fencing、隔离 Docker server 实测通过 | `docs/postgres-operations.md` |
| Postgres backup/restore drill | 28,171-byte custom dump；恢复库 16 张表与 probe 行校验成功；临时资源已清理 | `docs/postgres-operations.md` |
| Bounded offline policy evaluation | 250 train + 250 row-disjoint same-family holdout + 100 OOD safety holdout；safe heuristic OOD unsafe action `0`；contextual UCB `1.0`，promotion gate failed，保留为 RL-lite 研究结果 | `experiments/rl/BOUNDED_POLICY_EVAL.md` |
| Family-holdout transfer/safety probe | 3 个训练族与 3 个测试族完全 disjoint；safe heuristic 对未知族 abstain `1.0000` 且 unsafe `0`；contextual UCB unsafe `0.6667`，不可晋级 | `experiments/rl/FAMILY_HOLDOUT_EVAL.md` |

## 三条简历表达

- **Agent / AI 应用**：设计五步显式 FSM，将 telemetry、runbook、evidence、synthesis 和 policy gate 编排成可暂停、可审批、可回放的事故调查流程。
- **AI 全栈**：使用 FastAPI、SSE 和无依赖前端实现事故看板，把模型输出、证据 provenance、人工审批、动作结果和 postmortem 放在同一条可审计链路中。
- **后端 / 平台**：实现持久队列、worker lease、fencing token、幂等写入、readiness probe、SQLite/Postgres 方言和 replay artifact，覆盖崩溃恢复、旧 worker 防写和审计导出。

## 研究结果怎么放

claim verifier 的误接收率从 `0.2844` 降到 `0.0092` 可以作为实验附录，但要同时写准确率 `0.8750`、同族数据、单次运行和 G-23 blocked。它不是首页主成果。

首页和面试演示优先展示：完整端到端闭环、`6/6` 恢复、证据链、审批前无副作用和可回放复盘。失败实验放在“为什么没有采用”一节，说明判断力，而不是占据项目第一屏。
