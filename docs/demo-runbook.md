# 90 秒主场景 Demo

这个演示展示的是 SignalDesk 的完整控制闭环：告警进入、调查、证据、人工审批、受控动作、回放和复盘。默认使用确定性 mock，不需要外部模型或外网。

## 从一次换班讲起

在已经安装项目依赖的环境中，从仓库根目录运行：

```powershell
python -m scripts.handoff_demo
```

终端会打印两条带事故和调查编号的链接。用第一条打开 Sock Shop 的交接页。设想同事刚来接班，请他看页面回答三个问题：哪些服务有异常，为什么现在还不能确定根因，接下来应查什么。

| 在页面做什么 | 可以指给接班人看的证据 |
| --- | --- |
| 打开 Sock Shop 的本次调查 | `payment_latency-90` 和 `orders_latency-90` 的归一化变化分数分别为 482.09 和 468.22。前者只领先约 1.03 倍，低于该演示规则要求的 1.25 倍。系统保留分歧，调查停在 `ABSTAINED`。 |
| 复制交接内容，再用其中的链接打开页面 | 对照事故和调查编号，检查两个候选、证据来源、待办事项。接班人可以从同一轮调查继续核对。 |
| 打开 Train Ticket 的链接 | `ts-order-service` 和 `ts-inside-payment-service` 的变化分数分别为 395.95 和 275.70，相差约 1.44 倍。系统给出领先候选，进入 `AWAITING_APPROVAL`，实际执行关闭。 |

两条例子重放的是公开 RCAEval RE1 记录中该窗口排名前二的指标摘要。演示沿用试验中的规则，分数表示相对参考窗口的变化幅度。页面里的后续检查是给接班人的建议。每次启动都会新建临时数据库，链接仅在这次本地服务运行期间可用。在持久化部署中，收件人需要能访问同一服务并拥有对应权限。

![Sock Shop 换班实屏，显示两项指标、拒答理由和接班人的下一步检查](assets/handoff-sock-shop.png)

## 演示动作审批与执行

```powershell
$env:SIGNALDESK_DB_PATH = "data/demo-showcase.db"
$env:SIGNALDESK_ACTION_EXECUTION = "simulate"
.venv-lg\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/`，选择已经 seed 的 `notification-api` error storm。

如果只想验证整条链路，不启动浏览器，可以运行隔离 smoke：

```powershell
.venv-lg\Scripts\python.exe scripts/demo_smoke.py
.venv-lg\Scripts\python.exe scripts/demo_smoke.py --mode sandbox
.venv-lg\Scripts\python.exe scripts/demo_smoke.py --mode canary
```

它会临时创建 SQLite 数据库，确认高风险动作在一次审批后仍被延后，确认低风险动作在所选演练模式执行，并验证 evidence chain 与 postmortem。三个模式都不访问外部网络。

如果要一次检查动作安全边界，可运行场景包：

```powershell
.venv-lg\Scripts\python.exe scripts/simulation_scenarios.py
.venv-lg\Scripts\python.exe scripts/simulation_scenarios.py --mode sandbox
```

场景包还会覆盖失败重试、rollback replay 和 stale lease/run-version 拒绝，并输出可复核的 `artifact_hash`。它使用临时 SQLite，摘要中的外部网络请求和生产副作用都必须为 `0`。

## 演示顺序

1. 点击 **Start investigation**。先展示 API 返回后状态进入 `QUEUED/RUNNING`，说明调查不是一次同步函数调用。
2. 观察五步 FSM：`triage → telemetry → runbook → synthesis → policy_gate`。
3. 打开 evidence review，展示每条证据的 connector/access、内容哈希和链链接状态。
4. 展示建议动作仍处于人工审批之前，审批前没有执行副作用。
5. 对 `notification-api` 点击 **Approve**。它是高风险 `pause_rollout`，一次本地审批会显示“还需要另一位审批人”；这是双人规则的演示，不是失败。
6. 如果需要展示一次完整的模拟执行，切换到 seed 的 `search-index` 事故并点击 **Start investigation**，完成后批准低风险 `schedule_followup`。在 `simulate` 模式下只生成模拟执行记录，不碰真实基础设施。
7. 打开 run replay，展示带 `artifact_hash` 的完整快照。
8. 打开 postmortem，展示它由已落库的 timeline 和 evidence 生成，并经过自校验后才能导出。

## 讲解重点

- Agent 负责提出调查结论和动作建议；FSM、证据链和 policy gate 负责限制它能做什么。
- 每个决策都有 timeline、evidence 和 approval 记录，所以一次事故可以重放和复核。
- 动作执行是显式 opt-in，默认路径仍然安全；演示只使用模拟 executor。
- 如果需要展示恢复能力，补充打开 `experiments/replay/FAILURE_MATRIX_RESULTS.json`：正常路径和 5 个 checkpoint 故障点共 6/6 恢复到 `COMPLETED`，每例只有一次模拟副作用。

## Demo 结束时的一句话

> 这是一个证据优先的事故响应 Agent：它能调查和提出动作，但只有在证据完整、策略允许和人批准后才会进入执行阶段；所有过程都能回放和复盘。

## 明确边界

本演示不声称真实生产动作、真实 connector 鉴权或 claim entailment 已经通过生产门禁。相关实验和未完成项见 `GATES.md` 与 `docs/experiment-risk-audit.md`。
