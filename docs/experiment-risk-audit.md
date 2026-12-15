# Pre-RL experiment and module risk audit

核查日期：2026-11-15（Asia/Shanghai）。本审计只依据仓库中的 `GATES.md`、实验结果、复现脚本和当前默认路径；不把“测试通过”误当成“研究结论成立”。

## 必须返工或补证据后才能进入默认路径

| 项目 | 当前判断 | 原因 | 下一步验收 |
|---|---|---|---|
| G-22 独立 claim holdout | 必须补实验 | 200 条留出集存在跨族标签争议，且 19 条标签由裁定覆盖；冻结标签与裁定后标签不能混成一次独立测试。 | 重新冻结标签/覆盖层，保留未被判定方看过的子集，报告三态标签、选择效应和人工裁定覆盖率。 |
| G-23 LLM verifier | 必须补实验 | 0.8750 低于门槛；跨族结果缺少真实延迟、成本和人工复核路由比例；同族/跨族样本仍有限。 | 用带时间戳、token 账单、partial→人工路由的真实记录重跑，并保留“全答 unsupported”平衡基线。 |
| G-13 memory + abstention | 必须补评估 | 82-case 机器运行与 31-case 人工冻结快照不是同一批；线上 boundary 已实现但未覆盖“应自信回答”的 case mix。 | 对 82-case 输出做盲评；增加 confident-known 集，测 false abstention、延迟和动作抑制率。 |
| G-10 multi-agent | 必须降级解读 | 20 个 hidden 样本由 6 个基础事故族派生，root hit 三臂均为 1.0，无法证明质量增益。 | 先增加独立事故族和真实/人工复核样本，再比较成本、延迟、引用噪声和失败传播。 |
| Queue side effects | 必须补工程边界 | fencing token 保护队列终态写入，但不能取消已开始的外部副作用。 | 为每个可执行副作用增加 run/version 或 connector-side idempotency key；在进程杀死后验证旧 worker 不能提交副作用。 |

## 应补实验，但不阻塞当前默认路径

| 项目 | 风险 | 建议 |
|---|---|---|
| G-11 FastEmbed | 真实 embedding p50 约 113ms，远高于 TF-IDF；当前语料仍是合成。 | 只做 opt-in；在真实 runbook 语料上测质量/延迟/内存，再决定是否保留。 |
| G-14 / G-15 workflow backend | LangGraph/Temporal 只有同 SQLite 或 smoke 证据，没有多 worker、负载、迁移数据。 | 只有产品确实需要长等待/跨进程 signal 时再做生产化演练。 |
| G-17 RSI | 28 条合成轨迹证明的是控制面约束，不是模型自我改进。 | 收集真实轨迹、人工审核和回滚记录；禁止自动晋升。 |
| Connector real-world paths | Loki/GitHub/Prometheus 主要使用 MockTransport；真实 auth、租户、非 200、限流仍未知。 | 先做受控 staging replay，不把外网连接器打开到默认路径。 |
| Postgres concurrency | 默认本地测试跳过真 Postgres。 | 发布前在隔离 Postgres 上跑 schema、idempotency、queue 多连接并发套件。 |

## 可以暂缓

- RL policy training、GRPO simulator、图增强记忆：bounded offline policy evaluation 已完成，但 contextual UCB 在同族行级留出集命中率为 `0.7800`、OOD unsafe action rate 为 `1.0000`，因此 `learned_policy_promotable=false`。当前 replay artifact 和 outcome closure 先稳定，尚无必要继续训练。
- Temporal 默认化、LangGraph 替换 FSM、真实动作执行器：现有显式 FSM、simulate executor 和 queue 已满足简历级产品闭环；迁移会增加运维面而没有当前质量证据。
- claim verifier 接入实时拒绝：G-12/G-22 尚未满足独立泛化门，不应因为离线对抗集分数高就接入生产拒绝。

## 已确认的低风险修正

`experiments/SUMMARY.md` 曾写成“人工只审了一条 diagnosis”，这与仓库已冻结的 20/20 diagnosis + 11/11 abstention review 不一致。现已改成：人工覆盖的是独立的 31-case 冻结快照，不能与新的 82-case 机器运行合并。该修正只恢复证据口径，不改变任何实验数字或门禁状态。

本审计的结论是：replay 驱动的固定评测集和故障注入矩阵已经落地并通过；下一步应把真实/人工确认轨迹接入同一 artifact 合约，并补齐业务副作用 fencing。最不值得现在投入的是 RL 训练本身。任何 blocked/open 能力仍需通过对应门禁后才能进入默认路径。

本轮 bounded RL-lite 与 family-holdout probe 只证明评测合同可运行，并明确拒绝晋升在未知族上产生不安全动作的学习臂；安全启发式的未知族 abstention 是手工规则，不是学习到的泛化。它们不证明学习策略泛化、真实恢复质量或生产收益。项目主线可在此冻结。
