# 门禁账本 / Gates ledger

这个文件是 SignalDesk 的**唯一晋升凭证**。代码能不能进默认路径，不取决于它写得多完整，而取决于这里有没有一条 `passed` 的门禁，以及那条门禁的证据文件是否还在仓库里。

`python scripts/check_gates.py` 会校验下面所有约束；`pytest -q` 里的 `tests/test_gates.py` 也会跑它。所以账本漂移会让测试变红，而不是等到复盘时才被发现。

## 规则

1. 默认路径里的模块（见下节映射表），必须指向至少一条 `passed` 门禁，且证据文件存在。
2. 门禁状态只能由**实验结果**改变，不能由代码量、能跑通、或"看起来合理"改变。
3. `blocked` 的能力可以继续写代码，但不能接进默认路径；接之前必须先把门禁改成 `passed`，而那需要证据文件更新。
4. 禁止面永不自动晋升：模型权重、工具 schema、权限模型、评测器自身、审计与回滚记录。任何涉及这些的提案只能人工批准。
5. 新增/修改门禁时，同一次提交里必须更新 `证据` 和 `复现`，否则视为无效记录。
6. `app/` 下的每个模块必须被声明：要么在默认路径映射里，要么在非默认能力表里。新模块既不声明也无法默认通过。

## 门禁表

状态取值：`passed`（已通过，可进默认路径）/ `blocked`（有实验，但没通过，禁止晋升）/ `open`（还没做）。

| ID | 能力 | 通过条件 | 状态 | 证据 | 复现 |
|---|---|---|---|---|---|
| G-01 | A0-RRF 混合检索作为默认检索 | 固定语料上 Recall@5 与 MRR 同时高于词法基线，p50 < 5ms | passed | experiments/rag/RESULTS.md | `python experiments/rag/run_experiment.py` |
| G-02 | 来源版本/状态过滤常开 | 过期、撤销、OOD 来源误召回为 0 | passed | experiments/rag/NOISY_EMBEDDING_RESULTS.md | `python experiments/rag/noisy_embedding_gate.py` |
| G-03 | 引用门拒绝未知/过期/撤销来源 | 未知 ID 与 superseded 一律拒绝，拒绝理由落库 | passed | tests/test_citation_gate.py | `python -m pytest -q tests/test_citation_gate.py` |
| G-04 | 记忆生命周期 B0 的删除与替代语义 | 删除残留 0、过期使用 0、OOD 误召回 0 | passed | experiments/memory/OOD_RESULTS.md | `python experiments/memory/ood_stress.py` |
| G-05 | 记忆安全门对冲突一律 abstain | 歧义冲突全部 abstain，tombstone 全部拒绝 | passed | experiments/memory/SAFETY_REPLAY_RESULTS.md | `python experiments/memory/safety_replay.py` |
| G-06 | 证据哈希链不可静默改写 | 逐条 prev_hash 衔接，篡改可被检出 | passed | tests/test_core.py | `python -m pytest -q tests/test_core.py` |
| G-07 | 审批门之前不存在副作用 | 风险动作落 PENDING，审批后才产生人工决策 | passed | tests/test_core.py | `python -m pytest -q tests/test_core.py` |
| G-08 | 只读 connector 边界与 provenance | 外部只读证据带 connector/access 标记；默认 demo fixture 也显式标注来源；默认不联网 | passed | experiments/connectors/CONNECTOR_E2E_REPLAY.md, tests/test_telemetry.py | `python experiments/connectors/connector_e2e_replay.py` |
| G-09 | 崩溃恢复与重复副作用 | 6 个故障点全部恢复 COMPLETED，副作用恰好 1 次 | passed | experiments/durability/RESULTS.md | `python experiments/durability/durable_spike.py` |
| G-10 | 并行 multi-agent 进默认路径 | 隐藏集质量 ≥ 5pp 且成本 ≤ 2×，且无引用注入 | blocked | experiments/model_ablation/LARGER_HIDDEN_RESULTS.md | `python experiments/model_ablation/larger_hidden_ablation.py` |
| G-11 | 语义检索替换 TF-IDF 默认 | 质量门通过且 p50 不劣于 0.25ms 的 20 倍 | blocked | experiments/rag/LIVE_EMBEDDING_RESULTS.md | `python experiments/rag/run_experiment.py --embedding fastembed` |
| G-12 | claim-to-span 判定接入实时拒绝 | 在**独立于夹具反推**且人工核对过的集合上状态准确率 ≥ 0.9、不支持误接收为 0，并真正接入实时拒绝路径 | blocked | experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md, experiments/rag/CLAIM_HARDENED_RESULTS.md | `python experiments/rag/claim_hardened_eval.py` |
| G-13 | 长期记忆进入诊断上下文 | 未知事故 abstain ≥ 0.9，且 stale/删除使用为 0 | blocked | experiments/memory/HIDDEN_MEMORY_CONSUMPTION_RESULTS.md | `python experiments/memory/hidden_memory_consumption.py` |
| G-14 | LangGraph 替换显式 FSM 控制平面 | 同条件故障注入下恢复代码或缺陷减少 | blocked | experiments/orchestration/DURABLE_COMPARE_RESULTS.md | `python experiments/orchestration/durable_compare.py` |
| G-15 | Temporal 成为默认工作流后端 | 多 worker、负载、迁移演练全部通过 | blocked | experiments/durability/TEMPORAL_RESULTS.md | `python experiments/durability/temporal_spike.py` |
| G-16 | 学习型策略影响观察选择 | 离线评估显著优于手写启发式，且倾向分覆盖完整 | blocked | experiments/rl/OFFLINE_BANDIT_RESULTS.md | `python experiments/rl/offline_bandit.py` |
| G-17 | RSI 提案自动晋升 | 真实轨迹（非合成）+ 人工审核 + 回滚记录 | blocked | experiments/rsi/RESULTS.md | `python experiments/rsi/bounded_rsi.py` |
| G-18 | Loki 风格只读 connector | Mock 传输下 provenance 正确，默认关闭，零网络 | passed | experiments/connectors/LOKI_E2E_REPLAY.md | `python experiments/connectors/loki_e2e_replay.py` |
| G-19 | 逐条证据 provenance 与哈希可审计 | 每条证据独立给出 connector/access、内容哈希与链链接判定，坏元数据不抛异常 | passed | tests/test_evidence_review.py | `python -m pytest -q tests/test_evidence_review.py` |

## 默认路径映射

只有 `passed` 门禁可以作为默认路径模块的依据；`blocked` 与 `open` 不允许出现在这里。

| 模块 | 依赖门禁 |
|---|---|
| app/investigator.py | G-01, G-06, G-07 |
| app/db.py | G-06, G-07, G-09 |
| app/main.py | G-03, G-07, G-08 |
| app/config.py | G-08 |
| app/demo.py | G-06, G-07 |
| app/retrieval.py | G-01, G-02 |
| app/citation_gate.py | G-03 |
| app/memory.py | G-04 |
| app/memory_safety.py | G-05 |
| app/evidence_review.py | G-03, G-05, G-19 |
| app/telemetry.py | G-08 |
| app/agentops.py | G-08 |
| app/decision_log.py | G-07 |
| app/model_provider.py | G-07 |

## 不在默认路径、但仓库里已有的能力

这些模块存在是为了被实验和测试引用，`app/` 里的主链路不许直接 import 它们把行为改掉。

| 模块 / 能力 | 相关门禁 | 为什么现在不能进默认路径 |
|---|---|---|
| app/multiagent.py | G-10 | 隐藏集无质量增益，延迟接近翻倍 |
| app/claim_grounding.py（`ground_claims_hardened`） | G-12 | 对抗夹具 1.0 属夹具覆盖度；释义类别仍 0/20，且未接入实时拒绝 |
| app/telemetry_http.py（Prometheus） | G-08 | 需要显式 URL + enable，且真机未测 |
| app/telemetry_loki.py | G-18 | 门禁已通过，但仍是默认关闭的 opt-in connector，只有显式配置才联网 |
| app/workflow_adapter.py（Temporal） | G-15 | 缺多 worker、负载与迁移证据 |
| 语义检索 provider（FastEmbed / SentenceTransformer） | G-11 | 延迟换质量，还没到能当默认的程度 |

## 复现命令的执行条件

上面每条 `passed` 门禁的复现命令都在 2026-11-10 于本机实际跑过（离线、确定性、无网络）。下列条目需要外部资源，不能当作"随手就能复现"：

| 门禁 | 额外条件 |
|---|---|
| G-10 | `larger_hidden_ablation.py` 需要 `SIGNALDESK_LLM_*` 指向真实 provider，会产生付费调用 |
| G-11 | `--embedding fastembed` 需要先装 `.[embeddings]` 可选依赖，并会下载模型 |
| G-13 | `hidden_memory_consumption.py` 需要真实 provider，会产生付费调用 |
| G-14 | `durable_compare.py` 需要 `langgraph` 所在的隔离环境，缺依赖会直接报错而不是伪造数字 |
| G-15 | `temporal_spike.py` 需要固定版本 Temporal server 与 `.[temporal]` 依赖 |

## 变更记录

- 2026-11-10：建立账本。把 11-08 的"七个工作日序列"和 11-09 的产品化改动折算成 18 条门禁，其中 9 条 passed、8 条 blocked、1 条 open。
- 2026-11-10：G-18 由 `open` 改为 `passed`（Loki 只读 connector 的 Mock 回放已落盘）；新增 G-19（逐条证据 provenance/哈希可审计）；G-12 的通过条件收紧为"独立且人工核对的集合"，因为加固门在对抗夹具上的 1.0 是夹具覆盖度而不是泛化能力。
- 2026-11-10：校验器新增"模块必须被声明"检查：`app/` 下每个模块要么在默认路径映射里、要么在非默认能力表里，新增模块不声明就会让 `pytest` 变红。
