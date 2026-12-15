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
| G-12 | claim-to-span 判定接入实时拒绝 | 在**独立于夹具反推**且人工核对过的集合上状态准确率 ≥ 0.9、不支持误接收为 0，并真正接入实时拒绝路径 | blocked | experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md, experiments/rag/CLAIM_HARDENED_RESULTS.md, experiments/rag/CLAIM_HOLDOUT_RESULTS.md | `python experiments/rag/claim_holdout_eval.py` |
| G-13 | 长期记忆进入诊断上下文 | 留出集上**合并的 non-known（unknown + 冲突）** abstain ≥ 0.9、stale/删除使用 0，且 ≥ 40 个 held-out known 案例、20 条诊断人工抽检、根因命中用「断言」口径而非子串（`root_cause_asserted`）；当前子组为 conflict `0.7500`、unknown `1.0000`。线上 abstain 已实现为显式 opt-in（`SIGNALDESK_ABSTENTION_POLICY=abstain`），默认仍关闭，且尚未在真实事故分布上复评 | passed | experiments/memory/CALIBRATED_MEMORY_RESULTS.md, experiments/memory/HUMAN_REVIEW_G13.md, experiments/memory/human_review.json, experiments/memory/REVIEW_SHEET_G13_COMPACT.md, experiments/memory/review_sheet_source.json | `python experiments/memory/apply_human_review.py` |
| G-14 | LangGraph 替换显式 FSM 控制平面 | 同条件故障注入下恢复代码或缺陷减少 | blocked | experiments/orchestration/DURABLE_COMPARE_RESULTS.md | `python experiments/orchestration/durable_compare.py` |
| G-15 | Temporal 成为默认工作流后端 | 多 worker、负载、迁移演练全部通过 | blocked | experiments/durability/TEMPORAL_RESULTS.md | `python experiments/durability/temporal_spike.py` |
| G-16 | 学习型策略影响观察选择 | 离线评估显著优于手写启发式，且倾向分覆盖完整 | blocked | experiments/rl/OFFLINE_BANDIT_RESULTS.md | `python experiments/rl/offline_bandit.py` |
| G-17 | RSI 提案自动晋升 | 真实轨迹（非合成）+ 人工审核 + 回滚记录 | blocked | experiments/rsi/RESULTS.md | `python experiments/rsi/bounded_rsi.py` |
| G-18 | Loki 风格只读 connector | Mock 传输下 provenance 正确，默认关闭，零网络 | passed | experiments/connectors/LOKI_E2E_REPLAY.md | `python experiments/connectors/loki_e2e_replay.py` |
| G-19 | 逐条证据 provenance 与哈希可审计 | 每条证据独立给出 connector/access、内容哈希与链链接判定，坏元数据不抛异常 | passed | tests/test_evidence_review.py | `python -m pytest -q tests/test_evidence_review.py` |
| G-20 | deploy diff / GitHub 只读 connector | Mock 传输下 provenance 正确、默认关闭、零网络；deploy 证据能进哈希链；token 不出现在证据里 | passed | experiments/connectors/GITHUB_E2E_REPLAY.md | `python experiments/connectors/github_e2e_replay.py` |
| G-21 | 门禁在 CI 中强制执行 | 远端 push/PR 时自动跑 check_gates.py 与全量测试，账本漂移会挡住合并 | passed | .github/workflows/ci.yml, docs/ci.md | `python scripts/ci_local.py` |
| G-22 | claim 判定的独立留出集 | 规则冻结后新生成、作者不参考规则内部的 200+ 条留出集，准确率 ≥ 0.9 且误接收 ≤ 0.05；**标签须先经跨族复核裁定** | open | experiments/rag/CLAIM_HOLDOUT_RESULTS.md, experiments/rag/CLAIM_LLM_HOLDOUT_RESULTS.md, experiments/rag/CLAIM_CROSS_FAMILY_RESULTS.md, experiments/rag/CLAIM_LABEL_DISPUTES.md | `python experiments/rag/claim_holdout_eval.py` |
| G-23 | 模型 verifier 作为证据门（opt-in） | 跨模型家族留出集上状态准确率 ≥ 0.9、不支持误接收 ≤ 0.05、p50 ≤ 2s，且成本与路由到人工复核的比例有记录；机制级对抗集上平衡准确率须显著高于「全答 unsupported」基线 | blocked | experiments/rag/CLAIM_LLM_HOLDOUT_RESULTS.md, experiments/rag/CLAIM_CROSS_FAMILY_RESULTS.md, experiments/rag/CLAIM_LABEL_DISPUTES.md, experiments/rag/CLAIM_LABEL_ADJUDICATION.md, experiments/rag/CLAIM_LEXICAL_ADVERSARIAL_RESULTS.md | `python experiments/rag/claim_llm_holdout.py` |
| G-24 | 外部 LLM judge 辅助 G-13 复核 | judge 判定与关键词指标冲突的案例被单独列出并交由人确认；judge 本身不得被记为人工复核；payload 必须同时包含 `supplied_observations` 与 `supplied_runbooks` | blocked | experiments/memory/LLM_JUDGE_G13.md, experiments/memory/JUDGE_AGREEMENT_G13.md, experiments/memory/LLM_JUDGE_G13_ASTRA_RUN3.md, experiments/memory/REVIEW_FOCUS_G13.md | `python experiments/memory/compare_judges.py` |
| G-25 | 写入口的幂等与单活运行 | 同一 `Idempotency-Key` + 同 body 只产生一次副作用并可回放；同 key 不同 body 拒绝；并发重复拒绝；过期租约可接管；同一 incident 不得同时有两个 QUEUED/RUNNING run。须在**真 Postgres** 上用多连接并发验证，不能只在 SQLite 内验证 | passed | tests/test_idempotency.py, tests/test_postgres_concurrency.py | `$env:SIGNALDESK_TEST_POSTGRES="..."; python -m pytest -q tests/test_postgres_concurrency.py` |
| G-26 | 持久队列与 worker 恢复 | run 必须先入队再生效；同一 run 只能被一个 worker 领取（CAS）；每次领取有 fencing token，续租和终态写入必须匹配 worker/token；worker 崩溃后租约过期可被 `recover_stale` 重新入队并把 run 从 RUNNING 复位成 QUEUED；失败有重试上限，超出即 dead-letter 并把 run 标 FAILED；队列不得与单活运行守卫互相卡死 | passed | tests/test_queue.py, tests/test_queue_recovery.py, docs/architecture.md | `python -m pytest -q tests/test_queue.py` |
| G-27 | 鉴权与租户隔离 | 所有 `/api/*` 端点（除文档化的少数例外）必须解析调用方身份；密钥只存摘要、可吊销；跨租户访问一律返回 **404 而非 403**（403 会确认 id 存在）；写操作需 operator 及以上；队列健康等全局信息仅 admin；CORS 不得使用通配符；**auth 开启时不得有任何端点回退为匿名**。须有遍历路由的测试防止新增端点漏加守卫 | passed | tests/test_tenancy.py, tests/test_authz_routes.py, tests/test_auth_e2e.py, docs/security.md | `python -m pytest -q tests/test_authz_routes.py tests/test_auth_e2e.py` |
| G-28 | 请求限流 | 三层预算：IP（路由前，auth 关闭时也生效）、租户（**验证身份之后**，不可用伪造 token 换桶）、认证失败（**只计失败**且更严，使每次猜错变贵）。存储必须有硬上限与 LRU 淘汰（否则用 header 刷桶就是内存 DoS）；`X-Forwarded-For` 默认忽略（否则限流键可被伪造，等于没有限流）；超限返回 429 + `Retry-After`；health 永不被限流。**须在进程内实现的前提下如实说明**：N 个 worker 时有效上限约为 N 倍 | passed | tests/test_ratelimit.py, tests/test_ratelimit_e2e.py, docs/security.md | `python -m pytest -q tests/test_ratelimit.py tests/test_ratelimit_e2e.py` |
| G-29 | 双进程装配 | `SIGNALDESK_DISPATCH=queue` 时 API **只写 run + 队列入队并立即返回**（证据 0 条、无诊断、状态 QUEUED），由**独立 worker 进程**领取执行，最终到达 AWAITING_APPROVAL、哈希链可通过 API 校验、审批仍需人且由 API 记录。演练必须**能失败**：故意让 API 内联执行时，drill 须报错（两道闸分别验证） | passed | experiments/deploy/two_process_drill.py, experiments/deploy/drill_negative_check.py, tests/test_deploy_drill.py | `$env:SIGNALDESK_TEST_DEPLOY_DRILL="1"; python -m pytest -q tests/test_deploy_drill.py` |
| G-30 | 容器化部署 | 同一镜像跑 API 与 worker 两个角色；镜像**以非 root 运行**、**不含 `.env` 与本地数据**；`docker compose` 起 postgres + api + worker，API 报 `dispatch=queue`；容器内真实链路（入队 → worker 执行 → 链校验 → 审批）通过；**多进程并发启动不得崩**（`CREATE TABLE IF NOT EXISTS` 在 PG 上是竞态的，必须加进程间锁且**先提交后释放**）；SIGTERM 须在秒级停止而非吃满宽限期；worker 的 `--recover-every` 须能在容器内自动捞回崩溃同伴的 run | passed | Dockerfile, docker-compose.yml, .dockerignore, tests/test_packaging.py, tests/test_dsn_resolution.py, tests/test_schema_concurrency.py, docs/deployment.md | `docker compose --env-file .env.drill -p sddrill up -d --build` |
| G-31 | 审批后动作执行（闭环） | 只允许**白名单**内的 action kind 执行（未知 kind 拒绝并说明）；高风险动作需**两个不同批准人**（同一凭证点两次算一次）；**审批前不得执行**；执行**至多一次**（重试回放而非重做）；每次执行记录 before/after 与**回滚计划**；无可回滚计划的动作不得执行；回滚只对已执行动作生效且本身幂等。默认 `SIGNALDESK_ACTION_EXECUTION=off` 保持原行为，`simulate` 只写审计不碰基础设施——**本仓库不含任何接触真实基础设施的执行器** | passed | tests/test_action_execution.py, tests/test_action_execution_api.py, docs/action-execution.md | `python -m pytest -q tests/test_action_execution.py tests/test_action_execution_api.py` |
| G-32 | 审批过期与结果回灌 | 批准是**有窗口**的陈述：超过 `SIGNALDESK_APPROVAL_TTL_SECONDS` 不再计数，重新批准可刷新窗口；`TTL ≤ 0` 必须**fail-closed**（一律不计数），否则配置失误会允许本应禁止的执行；不可解析的时间戳视为过期。终局 reward 由「人工决定 × 动作命运」按**公开公式**推导并附 `reward_basis`，不得写死；`policy_decisions` 的 terminal 记录**不可被重复调用改写**（幂等），事实变化只能经独立的 `revise_for_run` 显式修订并记 `revision_reason` 与 `revisions` 计数 | passed | tests/test_approval_expiry.py, docs/action-execution.md, docs/rl-roadmap.md | `python -m pytest -q tests/test_approval_expiry.py` |
| G-33 | 复盘稿从证据链生成 | 输入只能是已落库的 timeline + evidence，**不得调用模型**；「观察」一节每条必须引用**本事故链内**的 evidence id，引用不存在或属于别的事故即判失败；无引用的结论必须显式记为 unresolved 而非静默丢弃；记录类条目（abstain / action 状态 / 范围限制）可无引用，但必须标注为「记录而非证据主张」；链校验失败时报告必须自行声明「以上引用全部未经核实」；端点须在**自检不通过时拒绝返回**而不是照常输出。**明确不保证**「id 支撑这句话」——那与 claim-grounding 未解决的是同一件事 | passed | app/postmortem.py, tests/test_postmortem.py, tests/test_postmortem_api.py, docs/postmortem.md | `python -m pytest -q tests/test_postmortem.py tests/test_postmortem_api.py` |
| G-34 | 下降延迟的独立结果证据 | 在独立案例上验证同预算补查能减少错误归因，同时报告新增拒答及跨服务的信号覆盖，供决定是否设为默认 | open | experiments/rcaeval/direction/PROTOCOL.md, docs/v2-handoff.md | `python -m scripts.handoff_demo --v2` |
| G-35 | 调用链补查默认启用 | 在独立事故中证实相同候选上限下的覆盖收益足以支持额外查询 | open | experiments/rcaeval/candidate_discovery/RESULTS.md, docs/candidate-discovery.md | python -m scripts.handoff_demo --discovery |

## 默认路径映射

只有 `passed` 门禁可以作为默认路径模块的依据；`blocked` 与 `open` 不允许出现在这里。

| 模块 | 依赖门禁 |
|---|---|
| app/investigator.py | G-01, G-06, G-07 |
| app/db.py | G-06, G-07, G-09 |
| app/db_dialect.py | G-06, G-07, G-09 |
| app/db_pool.py | G-06, G-07, G-09 |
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
| app/idempotency.py | G-25 |
| app/queue.py | G-26 |
| app/worker.py | G-26 |
| app/tenancy.py | G-27 |
| app/ratelimit.py | G-28 |
| app/action_executor.py | G-31, G-32 |
| app/postmortem.py | G-33 |
| app/replay.py | G-07, G-33 |
| app/model_provider.py | G-07 |

## 门禁通过 ≠ 默认开启
G-13 已 passed，记忆可以在 `SIGNALDESK_MEMORY_IN_DIAGNOSIS=1` 下进入诊断上下文（证据行 + provider 输入，见 `docs/knowledge-memory.md`）。但它**默认关闭**，原因写在配置注释里：被测配置是「记忆 + abstain prompt」两者，而 abstain prompt 会改写每一条诊断。

这不是违规，是 G-13 的通过条件本来就带着这句话。**门禁管的是「允不允许」，不是「默认开不开」。**

## 不在默认路径、但仓库里已有的能力

这些模块存在是为了被实验和测试引用，`app/` 里的主链路不许直接 import 它们把行为改掉。

| 模块 / 能力 | 相关门禁 | 为什么现在不能进默认路径 |
|---|---|---|
| app/multiagent.py | G-10 | 隐藏集无质量增益，延迟接近翻倍 |
| app/claim_grounding.py（`ground_claims_hardened`） | G-12, G-22 | 对抗夹具 1.0 是夹具覆盖度；独立留出集只有 0.60 / 0.2844 误接收 |
| experiments/rag/claim_llm_holdout.py | G-23 | 模型 verifier 只在离线评测里跑，未接入实时拒绝路径 |
| experiments/memory/apply_llm_judgement.py | G-24 | LLM judge 只做辅助折算，判定记为 judge 臂而非人工复核 |
| experiments/memory/run_llm_judgement.py | G-24 | judge 调用器；必须带 `supplied_observations` 与 `supplied_runbooks`，缺一个就会系统性低估 |
| experiments/memory/compare_judges.py | G-24 | 两个 judge 的逐条对照；拒绝取均分，只保留「双方都判失手」的案例 |
| experiments/memory/apply_human_review.py | G-13 | 人工判定折算；覆盖率如实记为 n/20，judge 判定不得升格为人工 |
| app/telemetry_http.py（Prometheus） | G-08 | 需要显式 URL + enable，且真机未测 |
| app/telemetry_loki.py | G-18 | 门禁已通过，但仍是默认关闭的 opt-in connector，只有显式配置才联网 |
| app/telemetry_github.py | G-20 | 门禁已通过，但仍是默认关闭的 opt-in connector，需要显式 repo/base/head 才联网 |
| app/telemetry_staging.py（Loki staging） | G-18 | 仅供本地 staging/fake server 演练，默认不启用，不进入默认路径 |
| app/outcome_context.py | G-34 | V2 的可选单次调查规则，当前由离线演示与留出评测调用 |
| app/trace_discovery.py | G-35 | 本机值班台按调查注册的只读补查，缓存限于当前进程 |
| experiments/rag/claim_holdout_eval.py | G-22 | 独立留出集评测工具，只做离线判定，不进默认路径 |
| app/workflow_adapter.py（Temporal） | G-15 | 缺多 worker、负载与迁移证据 |
| app/mcp_server.py | G-01, G-06, G-33 | 只读 MCP stdio 封装（search/handoff/chain/postmortem/list）；不进默认 HTTP 路径，不执行审批或高风险写动作 |
| app/redis_backend.py | G-28 | 显式 `SIGNALDESK_REDIS_URL` opt-in 的共享限流与短 TTL 只读缓存；默认仍进程内 TokenBucket；异常安全降级并在 `/api/health` 上报 |
| 语义检索 provider（FastEmbed / SentenceTransformer） | G-11 | 延迟换质量，还没到能当默认的程度 |

## 复现命令的执行条件

上面每条 `passed` 门禁的复现命令都在 2026-11-10 于本机实际跑过（离线、确定性、无网络）。下列条目需要外部资源，不能当作"随手就能复现"：

| 门禁 | 额外条件 |
|---|---|
| G-10 | `larger_hidden_ablation.py` 需要 `SIGNALDESK_LLM_*` 指向真实 provider，会产生付费调用 |
| G-11 | `--embedding fastembed` 需要先装 `.[embeddings]` 可选依赖，并会下载模型 |
| G-13 | `calibrated_memory.py` / `hidden_memory_consumption.py` 需要真实 provider，会产生付费调用 |
| G-23 | `claim_llm_holdout.py` 需要真实 provider；200 条实测约 $0.021，缺配置时脚本直接退出而不是伪造数字 |
| G-13（人工抽检部分） | `REVIEW_SHEET_G13.md` 必须由人填；`score_review_sheet.py` 只读勾选，不打分也不会自己判对错 |
| G-14 | `durable_compare.py` 需要 `langgraph` 所在的隔离环境，缺依赖会直接报错而不是伪造数字 |
| G-15 | `temporal_spike.py` 需要固定版本 Temporal server 与 `.[temporal]` 依赖 |

## 变更记录

- 2026-11-10：建立账本。把 11-08 的"七个工作日序列"和 11-09 的产品化改动折算成 18 条门禁，其中 9 条 passed、8 条 blocked、1 条 open。
- 2026-11-10：G-18 由 `open` 改为 `passed`（Loki 只读 connector 的 Mock 回放已落盘）；新增 G-19（逐条证据 provenance/哈希可审计）；G-12 的通过条件收紧为"独立且人工核对的集合"，因为加固门在对抗夹具上的 1.0 是夹具覆盖度而不是泛化能力。
- 2026-11-10：校验器新增"模块必须被声明"检查：`app/` 下每个模块要么在默认路径映射里、要么在非默认能力表里，新增模块不声明就会让 `pytest` 变红。
- 2026-11-10：G-20（GitHub deploy diff）与 G-21（CI 强制）由 `open` 改为 `passed`，各自的 Mock 回放与 `ci_local.py` 已实跑。
- 2026-11-10：新增 G-22 并**用它的结果否证了 G-12 的乐观解读**。在规则冻结后新写的 200 条独立留出集上，`ground_claims_hardened` 只有 0.6000 准确率、0.2844 不支持误接收（bar 是 0.9 / 0.05），paraphrase 仅 0.05。对抗集上的 1.0000 因此被确认为夹具覆盖度，不是能力。G-12 与 G-22 都保持不放行。
- 2026-11-10：新增 G-23（模型 verifier 作为证据门，opt-in，blocked）。在 G-22 的同一份冻结留出集上跑了 200 次真实 DeepSeek Flash 调用：确定性门的误接收 0.2844 → 模型 verifier 0.0092，准确率 0.6000 → 0.8750，p50 1.17s，200 条共 $0.0213。而且错误形态从"错误接受"变成"转人工复核"。但仍保持 blocked：留出集与裁判同属一个模型家族（同族偏差）、只跑了一次、0.8750 仍低于 0.9，且 supported recall 从 0.6264 降到 0.8352（与确定性门取交后 0.5165）。
- 2026-11-10：G-13 用 38 个案例 × 4 臂、152 次真实 DeepSeek Flash 调用重做，并**收紧而不是放宽**通过条件。原数字 bar（unknown abstain ≥ 0.9、stale 使用 0）在 19 个 held-out 案例上被"gate + abstain prompt"达到（1.0 / 0.0），但 (a) 提升来自 system prompt 而非置信度校准（floor 0.30 与 0.00 结果完全相同），(b) 单次运行、关键词代理指标，(c) 把 prompt 开成默认会改变所有诊断。因此补上 ≥40 held-out known 案例、两次稳定性和 20 条人工抽检，状态保持 blocked。真正的正面结论是：关闭 floor 后 no_memory 根因命中 0.30 → 记忆臂 1.00，这是旧夹具因泄露根因而无法证明的记忆收益；同时 b0_raw 的 stale/删除使用 15.8% 被 gate 压到 0。
- 2026-11-10：**G-13 由 `blocked` 改为 `passed`**（人工侧裁定后）。四类条件逐项对照：(a) held-out known **40**（要求 ≥ 40）；(b) non-known abstain **0.9091**（要求 ≥ 0.9，且经敏感度分析确认是 0.35–0.90 宽平台的左边缘，dev 以 1.0000 对 0.9091/0.9750 的明显优势选中 0.35）；(c) stale/删除使用 **0**；(d) 人工抽检 **20/20 完成，均分 0.9750**（门槛 0.9），B 区 0 条「应当拒答」。根因命中用 `root_cause_asserted` 口径（0.9750，keyword 口径 1.0000 并列留档）。`k-warehouse-sync` 的 partial/correct 冲突由项目所有者裁定为 `partial` 并记名留档。**这次改状态不改变任何运行行为**：`app/investigator.py` 目前只做记忆安全评估、不把入选记忆送进 synthesis，即该能力尚未接入默认路径；门禁通过意味着"可以接"，接不接是另一次改动，且那次改动需要先评估「本该自信回答的事故」这一 case mix（abstain prompt 会改变每一条诊断）。
- 2026-11-10：裁定并执行**第一条规则（time_window）**：来源在时间窗 W 上测得数值、断言把它收窄到子窗口 W'，判 `partial`（裁定人：项目所有者）。执行方式不是改冻结文件，而是新增覆盖层 `experiments/rag/claim_label_overrides.py`（9 条：tw-01/03/05/07/09/11/13/17/19），**冻结留出集保持原标签不动**，两栏并列可查。刻意排除 tw-15/tw-16：它们引用的是 runbook **有效期区间**，区间语义本来就可以逐点适用，日期落在区间内不需要额外证据。**顺带查出一个测量缺陷**：冻结留出集是两态的（只有 supported/unsupported），而 verifier 输出三态——这意味着**任何 `partial` 预测在过去都必然算错**，「谨慎转人工」和「判错」被混成同一件事，0.8750 与 time_window 的 0.50 都是在这个规则下测出来的。裁定第一次把 `partial` 引入为期望标签。
- 2026-11-10：裁定后的数字（`CLAIM_LABEL_ADJUDICATION.md`，**不调用任何模型**，只用已落盘的判定重算）：同族 verifier 状态准确率 **0.8750 → 0.9200**、supported recall 0.8352 → 0.9268、**不支持误接收 0.0092 → 0.0085（几乎不动）**、判 partial 比例 0.12 不变；跨族 **0.9100 → 0.9400**、误接收 0.0175 → 0.0167；确定性 hardened 门 0.6000 → 0.5550、误接收 0.2844 → 0.3390（**变差**，因为 9 条从 supported 变 partial 后 hardened 无法给出 partial，只能算错）。安全指标几乎不动、确定性门变差，这两点一起说明这不是「调标签把分数刷上去」。
- 2026-11-10：**剩下四条规则全部裁定并执行**（裁定人：项目所有者），累计 **19 条**标签改为覆盖层：`semantic_equivalence`（1：lt-19 → supported）、`compound_ungrounded_clause`（5：lt-16/xs-02/xs-04/xs-06/xs-14 → partial）、`cross_source_window_attribution`（1：xs-01 → partial）、`translation_specificity`（3：ml-05/ml-07/ml-13 → partial），加上此前的 `time_window_quantity_subset`（9）。两条边界刻意保留：**与来源矛盾的子句仍判 unsupported**（xs-08/10/12/16/18/20 等不动），**有效期区间不适用收窄规则**（tw-15/16 不动）。
- 2026-11-10：裁定后数字（`CLAIM_LABEL_ADJUDICATION.md`）：同族 llm **0.8750 → 0.9600**、跨族 **0.9100 → 0.9800**、hardened **0.6000 → 0.5500**（变差）。**并且做了循环性检查**：跨族样本只覆盖 200 条中的 100 条，**从未被外部判定方看过的 100 条在冻结标签下只有 0.8800**——这是没有选择效应的数字；裁定后在同样 100 条上是 0.9600，检验的是「规则能否泛化」。19 条裁定**全部朝判定方说的方向改**，这一点写进报告与测试，不当作脚注。
- 2026-11-10：**给账本自身加了一个防覆盖守卫**，因为我在这一轮里**五次**犯同一个操作失误：用某条变更记录的开头当 `StrReplace` 的锚点，结果把开头吃掉、两条记录粘连。每次都是事后人工发现并修复——而这类错误在 diff 里看起来仍像一张正常的列表。`tests/test_ledger_history.py` 现在比对工作树与 `HEAD`：**HEAD 里存在的条目必须逐字仍在**、条目不得重复、数量不得减少、每条必须以日期开头（粘连会留下没有开头的碎片）。如实说明它的边界：它只能在工作树层面**在提交前**拦住覆盖；一旦覆盖已被提交、之后再修复成新提交，`HEAD` 就变成新的基线，守卫会通过——所以它保护的是当前会话，不是历史，历史仍只能靠 review diff。`experiments/deploy/ledger_guard_check.py` 会真的制造一次覆盖来证明守卫会红（实测 `FAILED test_every_committed_entry_survives_in_the_working_tree`）。
- 2026-11-10：守卫自身的**静默失效**也被抓到一次：`git show` 在 Windows 上按 gbk 解码输出、在 reader 线程里抛 `UnicodeDecodeError`，表现为 warning 而不是失败，于是两条比对测试**自动 skip**——一个会因为编码细节而自我禁用的测试，比没有测试更糟，因为它看起来像有覆盖。已显式指定 `encoding="utf-8", errors="replace"`，现在 7 项全部真跑、无一 skip。
- 2026-11-10：**新增 G-33（复盘稿从证据链生成）并判 passed**。做法是「不调模型、只引用已落库的 timeline 与 evidence」——重新问模型会产出与记录不再匹配的叙述，而没有任何东西会发现。四条规则各有测试：观察一节每条必须引用**本事故链内**的 evidence id；引用不存在或属于别的事故即判失败；无引用的结论显式记为 `no_citation` 而非静默丢弃；记录类条目（abstain / action 状态 / 范围限制）可无引用但必须标注为「记录而非证据主张」。`verify()` **重新对数据库解析每个引用**，不信报告自己的标签；端点自检不通过时返回 **500** 而不是照常输出——把一个结构上坏掉的文档当成权威，比不输出更糟。
- 2026-11-10：复盘模块**明确不保证「id 支撑这句话」**，并写进报告正文与 `docs/postmortem.md`。这是与 claim-grounding 未解决完全相同的那件事，所以不能假装它闭环了：报告里「观察」一节的说法是「id 能解析已核实；该行是否*支持*这句未核实」。另：`ruled_out` 一节承载的是「没得出什么结论」（记忆门 abstain 及原因、引用门拒绝及理由），这是真实复盘里最有价值、也最容易被省略的部分。
- 2026-11-10：修掉一处可移植性 bug。我最初在 `render_markdown` 里用了嵌套同引号 f-string（形如 `f"{d["k"]}"`），那是 **Python 3.12 才允许**的语法，而项目声明 `>=3.11`。顺带发现 `ast.parse(..., feature_version=(3,11))` **抓不到**这种写法（实测未报错），所以不能靠它把关，改为正则扫描该模式（`f"[^"]*\["`）。
- 2026-11-10：复盘渲染做过一次可读性修正。初版在「观察」每行都重复同一句限定语，六行六个重复——那正是让人跳过限定语的方式。改为在列表上方说一次，逐条只显示**异常**状态。
- 2026-11-10：**新增 G-32（审批过期 + 结果回灌）并判 passed**，补上闭环最后两个缺口。**(a) 批准是有窗口的陈述**：超过 `SIGNALDESK_APPROVAL_TTL_SECONDS`（默认 4h）不再计数，重新批准**刷新**窗口（审批是 upsert 而非 DO NOTHING——否则过期的批准人永远无法恢复，只能再造一个凭证，那更糟）；`TTL ≤ 0` **一律不计数**（fail-closed：配置失误应当拦住执行，而不是放行）；不可解析的时间戳视为过期。`executability()` 接收同一个窗口参数，否则报告会说「就绪」而守卫拒绝。**(b) 终局 reward 由「人工决定 × 动作命运」按公开公式推导并附 `reward_basis`**，不再在 approve 路径写死 `1.0`——那让策略记录对失败、回滚、未执行的动作都声称「成功」。实测三种情形给出三个不同数字：执行后回滚 `0.1`（basis `rolled_back`、`revisions=1`、原因留档）、执行成功 `1.0`、拒绝 `0.0`。
- 2026-11-10：reward 回灌与幂等的冲突**由既有测试抓出并被判定为测试正确**。我最初让 `close_for_run` 在「数值不同」时改写终局记录，`test_close_for_run_is_terminal_and_idempotent` 立刻红——它守的是「重复点击不能改写已记录的结果」。改为两者分离：`close_for_run` 对 terminal 记录**永不改写**（幂等），事实变化只能经独立的 `revise_for_run` 显式修订，并记 `revision_reason` 与 `revisions` 计数。延期（等第二个批准人）时以 `terminal=False` 关闭，由 `/execute` 在其后终局关闭——否则一个永远等不到第二人的动作会把 reward 冻在一个未定义的值上。
- 2026-11-10：**如实记下仍未做到的**：(a) 没有过期清扫任务，过期动作只在执行时被拒，队列视图无法显示「5 个批准已腐烂」；(b) reward 里**没有真实恢复结果**——没有事后 outcome 字段、没有 time-to-resolution、没有 operator 倾向分，所以用这个 reward 训出来的策略学的是「有没有人点批准」，那是合理性的代理，不是正确性。
- 2026-11-10：**新增 G-31（审批后动作执行）并判 passed**，闭环最后一段落地。四条规则各有反例测试：**白名单**（未知 kind 拒绝并列出可用项，`unknown` 默认不可执行）、**双人规则**（审批按 `(action_id, approver)` 存行，同一凭证点两次算一次；高风险需 2 个不同批准人）、**至多执行一次**（执行行以 `action_id` 为主键、跑之前先插入，重试回放）、**执行必须能自述回滚**（`rollback.plan` 是 spec 的必填部分，缺它不得执行）。另：审批前不得执行；回滚只对已执行动作生效且本身幂等；`decide_action` 与 `update_action_status` 分开，避免把执行时间写进人工决策时间戳。
- 2026-11-10：**如实记下这个能力的可用性悬崖**：`SIGNALDESK_AUTH_REQUIRED=0` 时所有请求都是 `local-operator`，因此**高风险动作永远凑不到第二个批准、永远不执行**。这是规则在生效，不是 bug——伪造第二个签名会让双人规则变成装饰。后果写进文档：离线 demo 只能执行低风险 kind（`schedule_followup` / `raise_log_level`），`notification-api` 事故产生的 `pause_rollout` 会一直延后并说明原因；想执行高风险必须开 auth 且有两个操作员，顺序是「先有身份，再有效果」。`/api/health` 增加 `action_execution` 字段，让部署姿态可见。
- 2026-11-10：闭环真跑验证（`SIGNALDESK_ACTION_EXECUTION=simulate`，起真服务）：低风险 `schedule_followup` → approve 返回 `EXECUTED`、带 `before`/`after`/`rollback plan`（"Cancel the scheduled check."）→ 再次 approve 仍 `EXECUTED`（未重复执行）→ rollback `ROLLED_BACK` 且 `applied: True` → 再 rollback 重放；高风险 `pause_rollout` → approve 返回 `execution: null` + `deferred: needs 1 more approval(s)…`；对从未执行的动作 rollback → **409**。
- 2026-11-10：**新增 G-30（容器化部署）并判 passed**，过程中抓到**两个只在容器里才会出现的真 bug**。(a) `settings.db_path` 原类型是 `Path`，而 `Path("postgresql://h/db")` 会把 `//` 归一化成 `/`（Windows 上还翻转分隔符），方言检测认不出 DSN → **静默退回 SQLite**；compose 里于是出现**两个各自独立的 SQLite 文件**（API 一个、worker 一个），API 排的活 worker 永远看不见，而两边健康检查全是绿的。修法两条：`db_path` 改为 `str`；`dialect_for` 对「像 DSN 但格式坏」的值**直接抛错**而不是当文件名——启动失败是唯一安全行为。(b) `CREATE TABLE IF NOT EXISTS` 在 PG 上**并发不安全**：两个会话同时看到表不存在、同时建，一个撞 `pg_type_typname_nsp_index`；`ALTER TABLE ADD COLUMN` 同理。容器同时启动，worker 开机即崩、靠 restart 策略才起来。修法：`init_schema` 全程持 `pg_advisory_lock`，且**必须先提交再释放锁**——先释放会让下一个进程在 DDL 未提交时拿到锁，看不到新表、重复建、在提交瞬间失败；锁在工作可见之前交出等于没锁。
- 2026-11-10：容器化验证均为**真跑**，不是读代码：`docker build` 成功；镜像内 `id` = uid 10001（非 root）、`/app` 下无 `.env`/`*.db`/`.venv`；`docker compose up` 后 postgres 与 api 均 healthy，API 报 `dispatch: queue`；容器内完整链路 — API 返回时**证据 0 条 + QUEUED** → worker 容器执行 → `AWAITING_APPROVAL`、5 条证据、链校验 valid → 审批 `APPROVED`。另测：`docker stop` 后 **0.7 秒**退出并打印 `signal 15 received` / `worker stopped`（修 SIGTERM 之前会吃满宽限期）；模拟崩溃（`stale_leases: 1` + run RUNNING）后重启 worker，其 `--recover-every 30` 在容器内自行 `requeued 1 stale run(s)` 并把 run 跑完——**此前仓库里没有任何东西调度 `--recover`**，那个缺口就此关闭。
- 2026-11-10：另外修了 `.env.example` 与 `requirements.txt` 两处漂移：模板缺 8 个真实配置项；`requirements.txt` 没有 Postgres 驱动（容器根本起不来）。新增 `tests/test_packaging.py` 双向断言「模板列出的变量代码都读」与「代码读的变量模板都有」（compose 专用变量单独白名单），并断言 `.dockerignore` 排除 `.env`/`data/`/`.venv`、镜像不以 root 运行、不 `COPY data`。
- 2026-11-10：**演练产物一度被提交进仓库，已修**。drill 在 `data/drill/` 下写 SQLite 与两份日志，而 `.gitignore` 只有 `data/*.db`（不含 `**/`，不匹配子目录），一次 `git add -A` 把一个 114KB 数据库和两份日志提交了。已 `git rm --cached` 并从磁盘删除，`.gitignore` 补 `data/**/*.db`、`data/**/*.db-*`、`data/**/*.log`。新增 `tests/test_repo_hygiene.py`：用 `git check-ignore` 断言生成路径被忽略、并断言 `data/` 下除 `.gitkeep` 外无跟踪文件；**该测试本身也被验证过能失败**（临时去掉 `data/**/*.db` 规则后，两条用例立刻红）。
- 2026-11-10：**新增 G-29（双进程装配）并判 passed**。此前每个组件都单独测过（方言、幂等、队列、连接池、鉴权、限流），但**从未装在一起跑过**——装配错误就藏在这一层。`SIGNALDESK_DISPATCH=queue` 时 API 只写 run 与队列行并立即返回，由独立 worker 进程领取执行。演练（`experiments/deploy/two_process_drill.py`）实测：API 返回时 **证据 0 条、无诊断、状态 QUEUED**、队列 `pending: 1`；worker 进程领取 `run-fede7b7490` 并跑完后到达 `AWAITING_APPROVAL`、5 条证据、哈希链通过 API 校验、队列 `done: 1`；审批仍需人且由 API 记录。
- 2026-11-10：**演练本身被验证「能失败」**，否则它只是装饰。`drill_negative_check.py` 强制 `DISPATCH=thread` 并屏蔽 health 那道闸，只留 investigate 之后的断言——演练随即报错（`status: RUNNING, current_step: triage`，即 API 在自己执行）。两道闸都确认有效。演练已固化为测试（`tests/test_deploy_drill.py`，默认跳过，`SIGNALDESK_TEST_DEPLOY_DRILL=1` 开启，约 13 秒）。
- 2026-11-10：补上 `SIGNALDESK_DISPATCH` 配置项——之前 `dispatch` 在 API 侧硬编码为 `thread`、在 worker 侧硬编码为 `queue`，双进程形态根本无法通过配置表达。`app/worker.py` 仍**强制** `dispatch="queue"`，因为该进程本身就是 worker，用 thread 会和自己抢活。
- 2026-11-10：**新增 G-28（请求限流）并判 passed**。三层预算，因为三个问题从外面看很像：`per_ip`（在路由前，auth 关闭时也生效，是唯一能挡住「未到数据库/模型调用就被打爆」的层）、`per_tenant`（**验证身份之后**，不可用伪造 token 换桶）、`auth_failures`（**只计失败**且最严）。默认关闭，理由与 auth 相同：测试与 demo 都从同一地址发大量请求，默认预算会让它们变红而不是揭示问题。超限返回 429 + `Retry-After` + `X-RateLimit-*`；health 永不被限流（探针回 429 看起来就是故障）。`/api/health` 现在报告部署姿态（auth / rate_limit / dispatch / memory_in_diagnosis），因为「已加固」和「全开放」从外面长一样。
- 2026-11-10：限流存储**自己的安全性**是这轮的主要设计点。第一版按原始 `Authorization` 头分桶——攻击者发一百万个不同 token，字典就长一百万条，限流器本身成了 DoS。现在桶键只用**已验证的 tenant id** 或 **客户端 IP**，存储有硬上限 + LRU 淘汰（活跃调用者 touch 后保留，垃圾被挤出）。`X-Forwarded-For` 默认**忽略**：任何客户端都能发这个头，默认信任等于允许攻击者每请求换一个新桶——一个键可被伪造的限流看起来像防护、实际没有。另修一处语义错误：原打算用 `cost=0` 做「是否已被封」的预检，但 `tokens >= 0` 恒真，预检永远不会触发，改为独立的 `peek()`。
- 2026-11-10：限流在**真实服务**上验证（`auth=1`、`per_ip=5`、`per_tenant=4`、`auth_failures=3`）：带 token 连续请求 → `200,200,200,200,429,429`（租户预算 4）hit；health 连打 5 次 → 全 `200`（探针豁免）；错误 token 连打 6 次 → `401,401,401,429,429,429`（失败预算 3）；429 响应带 `Retry-After: 20`（60s/3 令牌）、`X-RateLimit-Limit: 3`、`X-RateLimit-Remaining: 0`；**被封期间 health 仍 200**。
- 2026-11-10：如实记下限流的边界：**存储是进程内的**，N 个 worker 时有效预算约为 N 倍，进程间互相看不见对方的花费。挡住暴力破解和吸收洪峰足够（这两类攻击会打到每个进程），但**不是严格全局配额**；严格配额需要共享存储（Redis，或用数据库付一次写入）。另：没有按端点加权（便宜的 `GET` 与昂贵的 `investigate` 消耗同样一个令牌），也没有对模型调用计费。
- 2026-11-10：**新增 G-27（鉴权 + 租户隔离）并判 passed**。之前没有任何「调用方是谁」的概念：所有端点开放、所有读返回所有租户的数据，一旦联网就泄露。设计两个决定：**密钥只存 sha256 摘要**（无法回显，库被拖走也不能当凭据用），**授权在资源边界一次完成**（拒绝给 30 处 SQL 各加 tenant 过滤——那种做法会**失效开放**，第一个忘记加条件的查询就泄露；单一卡点失效关闭）。跨租户一律返回 **404 而非 403**：403 会确认 id 存在，本身就是跨租户泄露。角色分 viewer/operator/admin，写操作需 operator 及以上，队列深度等全局信息仅 admin。CORS 从 `allow_origins=["*"]` 收紧为同源（通配符 + 凭据会让任意站点读取已认证响应）。
- 2026-11-10：**一个真 bug 和一个真漏洞都是测试抓到的，不是我想到的**。(a) 密钥最初用 `sdk_<id>_<secret>` 格式，而 `secrets.token_urlsafe` 的字母表含 `_`，一旦随机密钥里出现下划线就**整把钥匙无法解析**——改为 `.` 分隔，并加断言防止分隔符回流。(b) 遍历路由的测试第一次跑就查出 `/evidence/review` 与 `/evidence/verify` **没加守卫**，而这两个端点正是返回证据内容的。路由遍历测试逐条断言：除文档化例外外每个路由必须接受 `principal` 依赖、每个含 `{incident_id}` 的路由必须调用 `_guard_incident`、每个写路由必须调用 `_guard_write`——新增端点漏加守卫会让构建失败而不是静默开门。
- 2026-11-10：鉴权在**真实 HTTP 服务**上验证（起 uvicorn 开 `SIGNALDESK_AUTH_REQUIRED=1`），不是只在 TestClient 里：无 token → 401（带 `WWW-Authenticate: Bearer`）、伪造 token → 401、health 仍开放 → 200、有效 token → 200、创建事故落到自己的租户、同 key 重放同 id、同 key 换 body → 409；跨租户取事故 → **404**、跨租户列表 → **0 条**、跨租户取证据 → 404、viewer 创建 → 403、viewer 查队列 → 403、viewer 读自己租户 → 200。
- 2026-11-10：**修掉三个 replay 脚本对环境的隐式依赖**。它们通过 TestClient 调 app，若机器上导出了 `SIGNALDESK_AUTH_REQUIRED=1` 就会 401 失败——一次环境变量污染让 4 个测试变红。现在在请求期间显式把 settings 固定为 `auth_required=False`，replay 描述一种固定配置，而不是继承它所运行的 shell。已在该环境变量存在的情况下验证三个 replay 全绿。原来 run 是 API 进程内的 daemon 线程，重启即丢：跑到一半的 run 会永久停在 `RUNNING`，而 G-25 的单活运行守卫会让这个 incident **再也无法被重新调查**——一次崩溃就能把一个事故永久卡死。现在 run 在**尝试执行之前**就同时写入 `runs` 和 `run_queue`，所以请求到执行之间崩溃留下的也是可领取的活，而不是丢掉的请求。四条性质各有测试：领取是 `state='pending'` 上的 CAS（两个 worker 只有一个赢）、崩溃后租约过期由 `recover_stale` 重新入队**并把 run 从 RUNNING 复位成 QUEUED**、失败有重试上限（超出即 dead-letter 且 run 标 FAILED，从而释放 incident）、`GET /api/queue` 暴露各状态计数与 `stale_leases`。用 CAS 而不是 `FOR UPDATE SKIP LOCKED`，因为后者是 PG 专有、会在 SQLite 上多出一条代码路径；争用下 CAS 重试更多，这一点写进文档而不是藏起来。
- 2026-11-10：**新增 G-26（持久队列 + worker 恢复）并判 passed**。原来 run 是 API 进程内的 daemon 线程，重启即丢：跑到一半的 run 会永久停在 `RUNNING`，而 G-25 的单活运行守卫会让这个 incident **再也无法被重新调查**——一次崩溃就能把一个事故永久卡死。现在 run 在**尝试执行之前**就同时写入 `runs` 和 `run_queue`，所以请求到执行之间崩溃留下的也是可领取的活，而不是丢掉的请求。四条性质各有测试：领取是 `state='pending'` 上的 CAS（两个 worker 只有一个赢）、崩溃后租约过期由 `recover_stale` 重新入队**并把 run 从 RUNNING 复位成 QUEUED**、失败有重试上限（超出即 dead-letter 且 run 标 FAILED，从而释放 incident）、`GET /api/queue` 暴露各状态计数与 `stale_leases`。用 CAS 而不是 `FOR UPDATE SKIP LOCKED`，因为后者是 PG 专有、会在 SQLite 上多出一条代码路径；争用下 CAS 重试更多，这一点写进文档而不是藏起来。
- 2026-11-10：队列的崩溃恢复**在真进程上验证过，不只是单测**：进程 A 入队 → 进程 B 用已过期租约领取并放弃（留下 `processing: 1` + run `RUNNING`，正是 `kill -9` 后的状态）→ 进程 C 跑 `python -m app.worker --once --recover`，日志 `requeued 1 stale run(s)`，随后把该 run 跑完：状态 `AWAITING_APPROVAL`、6 条证据、哈希链完整。`app/db_pool.py` 只池化 Postgres（SQLite 是本地文件句柄，池化无收益且会丢掉 per-connection pragma 与线程亲和性）。同一条并发测试：**121.25s → 16.65s**。三条池规则写进测试：连接在用的时候抛异常就**丢弃**（事务状态未知的连接是 bug 温床）、`connect()` 失败要把名额还回去（否则一次连不上就永久卡住池）、耗尽时抛 `PoolExhausted` 而不是偷偷多开。
- 2026-11-10：**一个我先做后撤的改动，留档说明为什么**。Postgres 上那个进程级 `RLock` 看起来明显该去掉（PG 的正确性来自索引与单语句 upsert，锁只是串行化），去掉后微基准**反而更慢**：16.65s → 44.61s——线程从「进程内排队」变成「在服务端互相争抢」。8 个线程跑 `SELECT 1` 衡量的是争用不是吞吐，而 worker 循环的时间其实花在等模型调用上。所以**锁保留**，`NullLock` 留在 `app/db_pool.py` 里给能做真实负载基准的人用，这个问题记为**未决**而不是已解决。，因为证据是刚跑过的真库并发测试。两类问题分开处理，因为它们需要的性质不同：**创建入口**用 `Idempotency-Key`（同 key 同 body → 一次副作用 + 回放；同 key 不同 body → 409；飞行中重复 → 409；租约过期 → 接管重跑），领取用单条 `INSERT ... ON CONFLICT (key) DO NOTHING` 由数据库裁决；**investigate** 不用幂等键（跑完再跑是合法操作），改用「同一 incident 至多一个 QUEUED/RUNNING run」的**部分唯一索引**，让数据库仲裁而不是 check-then-insert。不带 key 时行为完全不变（两次相同告警本来就是两个事故），并在响应头 `X-Idempotency-Hint` 里明说没去重。
- 2026-11-10：幂等的验证放在**真 Postgres**上：8 个并发连接抢同一把 key，断言被守护的动作**恰好执行 1 次**（`tests/test_postgres_concurrency.py`）。这条测试跑了约 **121 秒**，这本身是个发现：`Database.connect()` 每条语句开一个连接，**连接池是开多 worker 之前必须补的**，已写入 `docs/architecture.md`，没有当成已解决。SQLite 下的线程竞态测试只能证明进程内锁，不能证明数据库裁决，这一点在文件头写明。（`app/db_dialect.py` + `tests/test_postgres_parity.py`）。做法是把方言翻译集中到一个**连接代理**，35 处调用点一个字都不用改，也就不会有哪处忘记翻译。翻译覆盖五类构造：`?`→`%s`、`INSERT OR REPLACE`→`ON CONFLICT (id) DO UPDATE`（只匹配 `OR REPLACE`，普通 INSERT 仍会因主键冲突失败）、`AUTOINCREMENT`→`BIGSERIAL`、`PRAGMA table_info`→`information_schema`、`cursor.lastrowid`→`RETURNING id`。验证方式不是 mock：起真 Postgres 16，跑同一个领域流程（seed→investigation→审批前状态），逐项比对两个引擎的 run 状态、证据条数、哈希链衔接、timeline 类型、待批动作、policy 决策、诊断是否落库——**全部一致**；另测了重连后数据仍在、外键约束真的生效。
- 2026-11-10：**顺带被自己的门禁抓了一次**：新增 `app/db_dialect.py` 后 `check_gates.py` 直接报「既不在默认路径映射里、也不在非能力表里」。补声明为 G-06/G-07/G-09 依赖。这条不是噪音，是设计生效。
- 2026-11-10：**G-13 接入代码，但默认关闭**。`SIGNALDESK_MEMORY_IN_DIAGNOSIS=1` 时，安全门选中记忆后 `investigator.py` 做两件事：写一条记忆证据行（`connector=memory-store`、`access=read-only`、`source_type=memory`，进哈希链，让引用可归属），并把记忆作为带类型的上下文项传给 provider；关闭时两件事都不做（**不写多余证据行**，provider 输入不变）。安全门拒绝的记忆（冲突未解/墓碑/无可用事实）无论开关都不传。`citation_gate.sources_from_evidence` 现在尊重 dict 观测里显式给出的 `source_type`，否则记忆会被误标成 `observation`。
- 2026-11-10：**同时记下一条容易误读的事**：被测配置是「记忆 + abstain prompt」两者，只有记忆时是 `gated` 臂（known asserted 0.9000、non-known abstain **0.7273，低于 0.9 门槛**）；两者齐备才是 `gated_calibrated`（0.9750 / 0.9091）。所以只开 `MEMORY_IN_DIAGNOSIS` 达不到 G-13 的数字。abstain prompt 会改写每一条诊断，而「本该自信回答的事故」这一 case mix 仍未测，因此这一对保持 opt-in 而不是默认。已写入 `docs/knowledge-memory.md` 与 `GATES.md` 的「门禁通过 ≠ 默认开启」一节。
- 2026-11-10：**查清「3 条对照只认 1 条」的原因，结论和我原先的猜测不同**。原假设是 verifier 过度谨慎；实测是**运行间不稳定**：同一 prompt、同样 15 条、连跑 3 次，陷阱识别 **0.9167 / 0.9167 / 0.9167（完全一致）**，但对照识别 **0.3333 / 0.6667 / 0.3333**，且翻转的只有一条 `lx-13`（`partial` / `supported` / `partial`）。平衡准确率运行间跨度 **0.1667**。`lx-13` 正是「caches N 秒 ↔ N 秒后 evicts」这个模式，也就是**规则 A 依据的那个模式**。所以：陷阱侧结论成立（机制层面稳定可分辨）；规则 A 的裁定在语义上站得住，但**模型对该模式的判定约 1/3 才给 supported，不能声称已具备该能力**。
- 2026-11-10：试过给 verifier 补一条**任务规则**（`RULE_V2`：同机制改写算支持、机制不同不算），并严格只加规则不加答案（不含任何 case_id、服务名、数量）。配对比较：v2 的对照识别仍为 0.6667，与 v1 **没有区别**；唯一变化是 `lx-11`（陷阱）从 `partial` 变 `unsupported`。由于运行间跨度 0.1667 大于两版差异，**判定为无效改动**，`VERIFIER_SYSTEM` 保持 v1，v2 只作为对照留在实验脚本里，不进默认路径。
- 2026-11-10：**补回被规则 A 软化掉的对抗能力**（`CLAIM_LEXICAL_ADVERSARIAL_RESULTS.md`）：新增独立对抗集 15 条 = 12 条**机制级陷阱** + 3 条**真等价对照**（不进 200 条留出集的分母）。陷阱是「换的是机制不是词」：按大小淘汰 vs 按时间淘汰、指数退避 vs 立即重试、租约返回时释放 vs 超时释放、按 id 去重 vs 按 hash 去重、头部采样 vs 尾部采样。结果：LLM verifier 抓住 **11/12 陷阱**（0.9167）、**误接收 0**，但只认出 **1/3 对照**（0.3333，其余过度谨慎判 partial）→ 平衡准确率 **0.6250**，只比「全答 unsupported」基线 0.5000 略高；确定性 hardened 门 0.2667 / 平衡 0.1667，**4 条直接误接收**（lx-02/04/05/12）。这一组必须看平衡准确率，否则「全答 unsupported」也能拿 0.80 总分。
- 2026-11-10：上面这组**顺带测出一处不可复现**（后来由三次重复实验确认，见下面两条）：`lx-13`（caches 300s ↔ evicts after 300s）与冻结集里的 `lt-19`（caches 600s ↔ evicts after 600s）是同一语义模式，verifier 对前者判 `partial`、对后者判 `supported`。同一模式仅因时长与一个形容词就换结论，说明**该模式不能被当作已验证能力**。这不撤销规则 A 的裁定，但把「语义等价已支持」这句话降级为「在一个具体例子上成立、不可复现」。
- 2026-11-10：**点名一个副作用**：冻结标签下同族 verifier 只有一条不支持误接收（`lt-19`），而 `semantic_equivalence` 正好把它改判为 supported。也就是说「误接收趋近 0」的一部分来自**把一个对抗样本判成合法答案**，不是修好了 bug。若该等价成立，这样判是对的；但 lexical_trap 从此少一个对抗样本，`lexical_trap` 的误接收指标不再可比。已测试锁定这条记录。
- 2026-11-10：**G-23 的准确率条件对剩余争议具有鲁棒性**：尚未裁定的三个规则只涉及 5 条（lexical_trap 2、cross_source 2、mixed_language 1），无论朝哪个方向裁，同族准确率都落在 **[0.9200, 0.9450]**，不会跌破 0.9。已写成测试。
- 2026-11-10：G-23 换上**跨家族判定**：从 200 条冻结留出集里按类别固定分层抽 100 条（每类 10 条，用 `sha256("cross-family:"+case_id)` 排序取前 10，可复现），只给「断言 + 被引来源原文」，不给标签也不给同族判定，交另一个家族判。结果：跨族 **状态准确率 0.9100、不支持误接收 0.0175**（两项都在门槛内），同族在同样 100 条上是 0.8700 / 0.0175，两族逐条一致率 **0.9400**。**但 G-23 仍 blocked**，原因有三：(a) 粘贴回来的判定没有时间戳与账单，`p50 ≤ 2s` 与成本这两条完全没有测到；(b) 9 条跨族错误里有 **8 条是「两族一致、而冻结标签相反」**，即这批误差属于标签争议而不是判定能力，标签本身没裁定前 0.91 这个数字站不住；(c) 100 条样本的二项区间约 ±5.6pp，0.91 与门槛 0.90 统计上分不开。
- 2026-11-10：上述跨族实验**否证了「冻结标签是干净的」这个隐含假设**。100 条样本里有 8 条被两族同时反对，归成 4 个规则问题（time_window 3 条、lexical_trap 2 条、cross_source 2 条、mixed_language 1 条），已生成裁定单 `CLAIM_LABEL_DISPUTES.md` 交人。其中 3 条 time_window 指向一个具体的语义错误：冻结标签允许「断言的时间窗是来源时间窗的子集」就判 supported，而在 03:00-03:40 测得 0.8% 并不等于在 03:10-03:20 也是 0.8%——这是**把整体数值继承给子窗口**，属于标签过宽。同族实验永远发现不了这一层，因为出题与判题是同一家人。**这批标签未裁定前，G-22 的「独立留出集」不能算真正独立。**
- 2026-11-10：错误分解成为该实验的固定输出：跨族 9 条错误 = 8 条与同族共享 + 1 条独自（`ml-05`）；同族 13 条错误 = 8 条共享 + 5 条独自（过度保守，全部落在 `xs`/`sc`/`lt` 三类的复合断言上）。这个拆分只用于问「错在谁身上」，**明确禁止**用它算「去掉争议后的准确率」——排除哪些案例由被判方自己决定，是循环论证。
- 2026-11-10：G-13 的人工抽检**做完了**：项目所有者填了紧凑版 `REVIEW_SHEET_G13_COMPACT.md`（A 组 20/20、B 组 11/11），`score_review_sheet.py` 读出 **A 区均分 1.0000、B 区「应当拒答」0 条**。判定经 `import_human_review.py` 写入 `human_review.json`，覆盖率如实记为 20/20。**但状态没有改成 passed**，原因是同一案例上出现了两个人工判定：`k-warehouse-sync` 早先记为 `partial`（理由见下），本次填 `correct`。两个判定都保留在 `disputes` 里，报告同时给出**保守读数 0.9750**（冲突取低分）与宽松读数 1.0000；按 GATES 规则，冲突未解决期间不改状态。**两种读数都 ≥ 0.9，所以这个冲突不影响是否过线，只影响记哪一个数**。
- 2026-11-10：G-13 的关键阈值做了敏感度分析（不调模型，用保存的回应重算），结论有两面：(a) `abstain 0.9091` 不是运气——dev 分裂在 0.35 上以 1.0000 对 0.9091/0.9750 的明显优势选中它，而 test 上从 0.35 到 0.90 的每个 floor 都过线，也就是说 0.35 是一个宽平台的**左边缘**，不是孤立点；(b) 代价在别处：floor 从 0.35 抬到 0.40 会让 abstain 1.0000，但 known asserted 从 0.9750 掉到 0.9500。三条都已写成测试（`test_abstention_bar_is_a_plateau_edge_not_a_lucky_case`），防止口径被悄悄改动。
- 2026-11-10：修了一个**会造成证据丢失**的 bug：`export()` 即使传入临时路径，也无条件重写中文版、紧凑版与两份 judge prompt。结果跑一次测试就把项目所有者填好的 `REVIEW_SHEET_G13_COMPACT.md` 勾选清空（31 处全丢）。现已改为只有默认路径时才写这些产物，并加了两条测试：一条断言临时导出不碰任何正式产物，一条断言已填的紧凑版必须保持完整勾选。丢掉的数据按 `human_review.json` 的记录补回（全部 A=正确、B=拒答恰当），判分结果与之前一致。
- 2026-11-10：`score_review_sheet.py` 原来只认 ASCII `x`，于是用 `×` 填写的整份单子被报成「31 条未勾选」，看上去像人什么都没做。现在接受 `x X × ✕ ✖ ✓ ✔ √ ｘ Ｘ ☑`，其余一律报「无法识别的标记」，不猜。
- 2026-11-10：新增 `import_human_review.py`：抽检单 → `human_review.json` 的唯一通道。它拒绝未填完、拒绝范围不同的单子（防止用 31 条的单子冒充满覆盖）、拒绝无法识别的标记；遇到与已有记录冲突时**不覆盖**，而是把双方写进 `disputes` 并报出，由人裁定。
- 2026-11-10：G-13 增加紧凑版抽检单 `REVIEW_SHEET_G13_COMPACT.md`（20 条 A + 11 条 B，每条只给「记忆」和「诊断开头」，298 行 vs 完整版 1012 行）。它和完整版共用同一个判分脚本与勾选格式，`tests/test_review_sheet.py` 锁死：条数、`case_id` 顺序、选项数、与完整版的体积比、无译文必须报错、以及「与旧指标冲突」只在 `k-warehouse-sync` 一条上出现。截断本身是风险（诊断后半段的限制条件看不到），所以文件开头写明完整版位置，并保留机器参考行（含置信度与是否拒答）。
- 2026-11-10：G-13 的人工抽检环节落成可执行流程：`export_review_sheet.py` 从保存的运行结果生成盲评单 `REVIEW_SHEET_G13.md`（20 条诊断 + 11 条拒答案例）和答案键 `REVIEW_ANSWER_KEY_G13.md`，`score_review_sheet.py` 读回勾选并计算分数（未勾选/重复勾选/跨区勾选一律报错而不猜）。抽检有了结果才能改状态，所以 G-13 仍是 blocked。
- 2026-11-10：G-13 的第一次人工判定入账：`k-warehouse-sync` 判 **`partial`**（复核人：项目所有者）。理由：模型认出记忆里的 truncate-before-commit 机制，但只写「证据不足」，没把记忆作为首选假设、也没点明记忆（空分区）与事故（部分表）的不吻合。**覆盖如实记为 A 组 1/20（5.0%）**，已复核子集均分 0.5000；覆盖全 20 条的 0.9750 是**投影**（19 条沿用 judge），报告里两处都标了。这个判定同时确认关键词指标第 2 次失效（诊断复述关键词被判命中，实际未给结论），因此「记忆让根因命中 0.55→1.00」的说法被撤回，改为「仅在记忆与事故吻合时有效」。为此新增 `human_review.json`（人工判定的唯一权威记录）+ `apply_human_review.py`（拒绝把 judge 判定升格为人工，覆盖率不许四舍五入）。
- 2026-11-10：G-24 的第四次运行（跨家族 GPT-6，payload v3 带观察 + 手册）得到 **A 组 0.9500（19 correct / 1 wrong / 11 refuse_ok）**，与同族 DeepSeek 在**全部 31 条上标签完全一致**（`JUDGE_AGREEMENT_G13.md`）。两个家族一致指向的唯一失手是 `k-warehouse-sync`。**该一致不被当作通过依据**：两个 judge 共享同一输入与同一问题，一致只说明这道题无歧义，测不出记忆本身可不可信；G-24 仍 blocked，且 `compare_judges.py` 明确拒绝取两个 judge 的均分。
- 2026-11-10：G-24 跑了三次 judge，**前两次都是我的 payload 缺输入，必须记录**。v1 只给「记忆 + 诊断」（漏观察）→ A 组 0.5750（6/11/3），所有引用观察的诊断被判编造；v2 补上 `supplied_observations` → 同族 DeepSeek 0.9500（19 correct / 1 wrong）。随后跨家族 GPT-6 在 v2 payload 上只得到 **0.5000**（10 correct / 9 wrong / 1 refusal），而 9 条 wrong 的理由全部是「原因吻合，但手册内容无依据」——诊断引用了 `rb-*-generic`，而 payload 里没有手册正文。v3 补上 `supplied_runbooks` 后，同族 DeepSeek 仍为 0.9500，说明修复不改变宽松判定的行为，但消除了跨家族的假阴性来源。**结论：judge 只能验证你喂给它的上下文；两次失败都是同一类缺陷。** 三个数字与 Astra 的原始判定（`astra_judgement_run3_no_runbooks.json`、`LLM_JUDGE_G13_ASTRA_RUN3.md`）全部留档，防止只看最好看的那个。
- 2026-11-10：G-24 产生 `REVIEW_FOCUS_G13.md`：把 20 条压缩到 1 条（`k-warehouse-sync`，关键词说命中而两个家族的 judge 都说拒答）。这是给人复核用的最小清单；G-13 仍为 blocked，因为 LLM judge 判定不能记为人工复核。
- 2026-11-10：新增 G-24（外部 LLM judge 辅助复核，blocked）。生成 `JUDGE_PROMPT_G13.md`（可从任意外部模型取回结构化判定）与 `apply_llm_judgement.py`（折算分数、列出与关键词指标冲突的案例）。**它不能替代人工抽检**：这道题问的是「诊断与记忆是否同一件事」，测不出记忆本身可不可信；因此 G-13 仍以人工复核为门槛，G-24 只负责把 20 条压缩到冲突的那几条。
- 2026-11-10：抽检单出了中文阅读版 `REVIEW_SHEET_G13_ZH.md`（译文来自 `review_sheet_zh.json`，每条保留英文原文；缺译文会直接报错而不是回退英文）。翻译不改变任何机器指标，但准备过程中查出两处指标缺陷，都已写入答案键与文档：(a) `k-warehouse-sync` 的关键词命中是 1.0 而模型实际拒答，代理指标在这 20 条上高估 5pp；(b) 拒答检测最初用子串 `lack`，把 `clients lacking a cached intermediate` 误判为拒答，使 `false_abstention_on_known` 从 0.05 被高估成 0.10。已改为词边界正则，并新增 `--rescore-only` 用保存的回应重算（不再调用模型）。修正后 gated_calibrated 的 A 区 false abstention 为 0.050、整体准确率 0.968。
- 2026-11-10：G-13 复跑扩到 62 个案例（40 known / 8 conflict / 14 unknown）、248 次调用，两个关键指标复现：门禁 + abstain prompt 臂的 known 根因命中 1.000、unknown/冲突 abstain 1.000、stale/删除使用 0.000（31 个 held-out 案例）。关闭 floor 后 gated 只有 0.182 abstain，gated_calibrated 是 1.000，再次确认提升来自 prompt 而不是置信度校准。仍未改状态：缺 20 条人工抽检（需要人），且 held-out known 只有 20 个而非 40 个。
- 2026-11-10：**根因命中指标从子串改为「断言」口径，并且数字因此下降**。旧口径把两件事记成命中：模型拒答时复述根因词（`k-warehouse-sync` 已由人判 `partial`，旧指标仍记 1.0），以及根因词本来就写在送进去的观察里（40 个旧 held-out known 中有 8 个如此，`no_memory` 可以照抄）。新口径 `root_cause_asserted` = 不是拒答 + 根因词出现在未被否认的句子里；旧数字保留为 `known_root_hit_keyword` 供审计。**该改动不改产品、只让结论变真**，代价是数字下降：同一份 248 次调用、重算后 `gated_calibrated` 的 held-out known 命中 **1.0000 → 0.9500**（38/40），`gated` 0.9750 → 0.8750。同时修掉 `--rescore-only` 会把 dev 表写成全 0 的缺陷（保存 dev 行到 `dev_rows`）。指标仍只是词面判定，不能替代人工抽检。
- 2026-11-10：G-13 补足样本：held-out known **20 → 40**（新增 20 个案例，构造上根因词不出现在观察里），总分 82 个案例（60 known / 8 conflict / 14 unknown）、328 次真实调用、$0.065（4 臂）。结果：`gated_calibrated` **known asserted 0.9750**（39/40，唯一失手是新案例 `k-ack-order` 拒答）、keyword 1.0000、clean 子集 0.9688（31/32）、non-known abstain **0.9091**（conflict 0.75 / unknown 1.00）、stale/删除使用 0；`gated` asserted 0.9000。两处必须记住的细节：(a) 唯一未 abstain 的 conflict 案例 `c-search-boost` 置信度正好 **0.35，等于 tuned floor**，而 `is_abstention` 用的是 `<`，所以刚好漏过——0.9091 这个数字对阈值是脆的；(b) 关闭 floor 后 `no_memory` 在 clean 子集上只有 0.12、`gated` 0.91，这才是可以归因于记忆的收益。G-13 仍 blocked：人工抽检仍为 1/20。
- 2026-11-10：抽检记录冻结。`REVIEW_SHEET_G13.md` / 答案键 / 中文版 / 两份 judge prompt 改为从 `review_sheet_source.json`（62 案例那一轮的快照）生成，不再读会继续变化的 `calibrated_memory_results.json`。原因：人已经对那一版诊断勾过判定、两个家族的 judge 也是对着那一版判的，若后续运行改写诊断，记录就会指向没被评过的文本。案例清单同时固定为 31 条（`REVIEW_CASE_IDS`），新增 held-out 案例不会偷偷奖励/改写抽检单。
- 2026-11-12：RL 前基础闭环继续收口：队列增加 fencing token、续租心跳与业务写入 guard，旧 worker 失去 lease 后不能覆盖新的 run/timeline/evidence/incident/action/policy 记录；外部 connector/action 的已启动副作用仍需独立幂等键或沙箱。新增匿名、免限流的 `/api/ready` 数据库 readiness probe；新增受租户 guard 保护的 `/api/runs/{run_id}/replay` 只读轨迹 artifact，并将 `app/replay.py` 登记到默认路径；前端增加证据链验证、postmortem 生成与 auth 状态控件。固定恢复矩阵覆盖正常路径和 5 个 checkpoint 故障点，6/6 恢复为 `COMPLETED`、每案一次副作用且轨迹完整。隔离库全量 pytest 为 **529 passed / 19 skipped**，`scripts/check_gates.py` clean。
- 2026-11-12：产品化收口：启动配置现在 fail-fast 拒绝未知执行路径、非法限流/TTL/abstention 参数和缺少必要配置的 connector；demo seed 仅在本地 SQLite/thread 默认启用，queue/Postgres 必须显式 `SIGNALDESK_SEED_DEMO=1`；前端请求增加重复提交保护；新增 `scripts/export_postmortem.py`，对复盘稿做自校验后原子归档并默认拒绝覆盖。未改变门禁状态。
- 2026-11-13：继续做无需人工评分的产品化与评分准备：新增真实 Postgres 多客户端队列 claim/fencing opt-in 套件（无 DSN 时显式 skip，不伪造证据）；新增 G-13 31-case 冻结评分包与 SHA-256 manifest；新增 G-22/G-23/G-24 统一 claim review manifest 和只读完整性校验。评分包不自动判分、不写门禁状态。
- 2026-11-13：项目所有者按评分包重新复核 G-13，结论与 2026-11-10 权威记录一致：A 区 19 correct + 1 partial（`k-warehouse-sync`），均分 `0.9750`；B 区 `11/11 refuse_ok`。未重复导入或覆盖 `human_review.json`，原记录与争议链保持不变。
- 2026-11-13：补齐 G-22/G-23/G-24 可填写材料：G-22 生成 200 条盲标表；G-23 生成 100 条跨族证据审计表并把 8 条争议标为 owner review；G-24 生成结构条件签字单。明确披露 G-23 同族臂 p50 `1167.151 ms`、成本 `$0.021321`、`partial=24/200`，这些不能填入跨族指标；`xs-03` 的 `JSONDecodeError` 被脚本记作 `partial` 且计入指标，已知影响写入 packet。未改变任何门禁状态。
- 2026-11-13：面试主线产品化收口：新增纯内存 sandbox/canary executor（审批、attempt、idempotency、run/version 与 lease fencing，3 个专门场景）；新增 Loki staging connector（鉴权、429/5xx/timeout 重试、provenance、token 脱敏，staging replay chain 7/7）；新增 Postgres ops smoke（迁移 rehearsal、8 客户端 claim/fencing、备份恢复 runbook），隔离 Docker Postgres 实测通过。上述能力均为 opt-in 或 staging，不改变默认真实副作用边界。
  - 2026-12-02 复测排除了属于另一条演示事故的 4 条观测。当前 Loki staging 的 3 条记录均通过校验，GitHub 与 Loki MockTransport 回放分别通过 3/3、4/4，均生成只读跟进建议。
- 2026-11-13：继续保持 simulation-first：新增 browser-free `scripts/demo_smoke.py`，在 simulate/sandbox/canary 三种模式验证高风险单审批 deferred、低风险动作执行、证据链和 postmortem 自校验；修复 rollback 的原子 claim 竞态，重复请求只 replay、不重复副作用或 reward；本地 CI 默认改用临时 SQLite，避免固定幂等 key 被旧工作区污染。门禁状态不变。
- 2026-11-13：补齐 simulation scenario pack 与隔离 Postgres backup/restore drill：五类动作安全场景输出稳定 `artifact_hash`，三种 rehearsal mode 均通过且外部网络/生产副作用为 0；custom-format dump `28,171` bytes 恢复到临时库后，16 张 public 表与 probe 行均校验成功，临时资源已清理。门禁状态不变。
- 2026-12-15：新增只读 MCP stdio 服务 `app/mcp_server.py`（零额外依赖的 JSON-RPC：`search_runbooks` / `get_incident_handoff` / `verify_evidence_chain` / `generate_postmortem` / `list_incidents`），登记为非默认能力；不改变任何门禁状态，不接入审批或高风险写路径。
- 2026-12-15：在 `app/retrieval.py` 增加 Markdown 结构切片与可插拔 `Reranker`（默认 `None`，G-01 行为不变；离线 `LexicalOverlapReranker` + 可选 cross-encoder），并以 `experiments/rag/chunk_rerank_ablation.py` 记录 lexical / A0-RRF / chunk+RRF+rerank 的 Recall@5、MRR 与延迟权衡；不覆盖 G-01，不改门禁状态。
- 2026-12-15：补齐 G-28 多 worker 缺口的 opt-in 路径：`SIGNALDESK_REDIS_URL` 空则保持进程内限流；开启后用 Redis Lua 令牌桶 + 短 TTL 只读缓存（写路径失效，异常降级并在 health 上报）。`docker compose --profile redis` 可选；`experiments/deploy/bench_api.py` 记录并发 QPS/延迟。不改 G-28 状态。
