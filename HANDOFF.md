# HANDOFF.md · 交接给后续会话

**2026-12-10 求职版已冻结。** 当前版本从[恢复与验收说明](releases/README.md)进入，[简历成果卡](docs/showcase-card.md)用于面试。调用链补查由接班人按需触发。RL 暂缓，重启条件见发布说明。以下为 11 月 10 日的历史交接，文中的测试数量和待办对应当时的快照。

> 这份文件是**事实交接**：项目现在是什么状态、哪些决定已经做了、哪些还没做、下一个人该从哪里接手。
> 目标读者是接手本项目的另一个 AI 会话。写它的原则和项目里其余文档一致：**只写有证据的东西，没验证的必须标出来。**

**交接时间**：2026-11-10
**接手方**：会话 `9049fe08-77f0-477b-96da-93a7014dc743`
**交出方**：会话 `7d39ef76-72a7-49ef-a9ac-e2294c36edd7`（本会话负责了 11-07 立项目录之外的后续推进）

---

## 0. 三十秒版本

SignalDesk 是一个"证据优先"的事故响应 copilot：告警 → 五步状态机 → 哈希链证据 → 三道门（引用 / 记忆 / 审查）→ 人工审批 → 数据回流。

**当前所有推进的判定权在 `GATES.md`**：33 条门禁，23 passed / 9 blocked / 1 open。测试 511 passed。默认路径只允许引用 `passed` 门禁。

**最需要知道的一件事**：这个项目里"能跑"和"能上线"是两回事，而区分它们的唯一依据是 `GATES.md` 里的证据文件。任何"我觉得这个方法更好"的改动，必须先有实验，不能先有代码。

---

## 1. 仓库与运行环境

| 项 | 值 |
|---|---|
| 仓库根 | `<repo-root>` |
| Python | 一律用 `.venv-lg\Scripts\python.exe`（不要用系统 python） |
| 测试 | `.venv-lg\Scripts\python.exe -m pytest -q` → 当前 **511 passed** |
| 门禁 | `.venv-lg\Scripts\python.exe scripts\check_gates.py` → `gates ok: 33 条` |
| 本地 CI | `.venv-lg\Scripts\python.exe scripts\ci_local.py`（gate → pytest → node --check） |
| 前端语法 | `node --check frontend/app.js` |
| 提交数 | 99 |

**机器注意**：这台机器的 PowerShell 冷启动经常要 40 秒到 3 分钟（`echo hi` 实测 213 秒）。跑长命令请放后台再轮询，不要误判为死循环。

---

## 2. 目录在讲什么

| 路径 | 内容 | 谁维护 |
|---|---|---|
| `GATES.md` | **唯一晋升凭证**。门禁状态 + 证据 + 复现命令 + 变更记录 | 拿到判定权的人 |
| `README.md` | 对外说明，已与门禁一致 | 改功能时同步 |
| `app/` | 业务代码，18 个模块 | 改功能时 |
| `tests/` | 208 项回归 | 每次改动必须全绿 |
| `frontend/` | 无构建步骤的 Dashboard（原生 JS） | 改 UI 时 |
| `experiments/` | 47 个可复跑实验脚本 + 结果报告 | 做实验时 |
| `research/` | 论文全文 + 选型与复核报告（约 35 万字） | 只读，历史资产 |
| `docs/` | 11+ 篇边界与决策说明 | 改语义时同步 |
| `scripts/` | `check_gates.py` / `ci_local.py` | 改流程时 |
| `.github/workflows/ci.yml` | 远端强制：**check_gates 先于 pytest** | 不要动顺序 |

---

## 3. 架构一句话，以及为什么这么分

**领域契约写在普通 Python 里，框架只当适配层。** 这样换数据库、换编排引擎、换模型都不改产品语义。

五步状态机（`app/investigator.py`）：`triage → telemetry → runbook → synthesis → policy_gate`，每步写一条 timeline 事件，前端用 SSE 追。

三道门，按顺序：

1. `app/citation_gate.py` — 来源类型/版本/状态，未知与过期一律拒绝
2. `app/memory_safety.py` — 冲突/低置信一律 `abstain`
3. `app/evidence_review.py` — 只读投影，逐条给出 connector/access、内容哈希、链链接

**硬不变量**：证据只能追加；模型只能"提出"引用；审批之前无副作用；所有决策留可回放轨迹。

---

## 4. 已经做完的（附证据）

全量见 `experiments/SUMMARY.md`。这里只列你接手后最可能用到的：

| 能力 | 证据 | 门禁 |
|---|---|---|
| A0-RRF 检索（词法 + TF-IDF + RRF） | `experiments/rag/RESULTS.md` | G-01 passed |
| 版本/噪声过滤常开 | `NOISY_EMBEDDING_RESULTS.md` | G-02 passed |
| 引用门 | `tests/test_citation_gate.py` | G-03 passed |
| 记忆生命周期 + 删除语义 | `OOD_RESULTS.md` | G-04 passed |
| 记忆冲突门（100 例回放） | `SAFETY_REPLAY_RESULTS.md` | G-05 passed |
| 哈希链 + 篡改检测 | `tests/test_core.py` | G-06 passed |
| 审批门无副作用 | `tests/test_core.py` | G-07 passed |
| 只读 connector（demo/Prometheus/Loki/GitHub） | 三份 replay 报告 | G-08, G-18, G-20 passed |
| 崩溃恢复幂等 | `durability/RESULTS.md` | G-09 passed |
| 逐条证据 provenance | `tests/test_evidence_review.py` | G-19 passed |
| CI 强制门禁 | `.github/workflows/ci.yml` | G-21 passed |

---

## 5. 被实验否掉的东西（**别重新引入**）

这是这个项目最有价值的资产，也是新会话最容易踩的坑。以下结论都有实验支撑：

| 想法 | 实测结果 | 门禁 |
|---|---|---|
| 并行 multi-agent 提升质量 | 20 个隐藏事故根因命中都是 1.0；unsupported 引用未降；延迟近 2× | G-10 blocked |
| LangGraph 替换显式 FSM | 同条件 6 故障点：两者恢复 1.0、重复副作用 0，**打平** | G-14 blocked |
| Temporal 立刻上生产 | 冒烟过了（重试 2 次、重复 signal 安全），但缺多 worker/负载/迁移 | G-15 blocked |
| 语义检索替换 TF-IDF | Recall 1.0 但 p50 113ms vs 0.25ms | G-11 blocked |
| 手写规则做 claim 判定 | 对抗夹具 1.0，**独立留出集只有 0.60 / 误接收 0.2844** | G-12 blocked |
| LLM verifier 单独做证据门 | 误接收 0.2844 → 0.0092，但准确率 0.875 < 0.9，同族数据 | G-23 blocked |
| 离线 contextual bandit | UCB 0.836 vs 手写启发式 1.0 | G-16 blocked |
| 有界 RSI 自动晋升 | 合成轨迹上可行，真实轨迹与人工审核没有 | G-17 blocked |

---

## 6. 本次交接的核心决定（2026-11-10）

### 决定零：G-13 已由 blocked 改为 passed

四类条件逐项达成：held-out known **40/40**、non-known abstain **0.9091**、stale/删除使用 **0**、人工抽检 **20/20 均分 0.9750**（B 区 0 条「应当拒答」）。根因命中用 `root_cause_asserted` 口径。

**改状态不改变任何运行行为**：`app/investigator.py` 目前只做记忆安全评估，不把入选记忆送进 synthesis。门禁通过意味着「可以接」，接进去是另一次改动，且需要先评估「本该自信回答的事故」这一 case mix。

### 决定一：`k-warehouse-sync` 判 `partial`（冲突已裁决）

- **人**：项目所有者
- **记录位置**：`experiments/memory/human_review.json`（**人工判定的唯一权威记录**）+ `HUMAN_REVIEW_G13.md`
- **理由**：模型认出了记忆里的 `truncate-before-commit` 机制，但只写"证据不足"，没把记忆作为首选假设提出，也没点明记忆（空分区）与事故（部分表）的不吻合。
- **覆盖率**：20/20 全覆盖。全组均分 **0.9750**（19 条 correct + 这 1 条 partial），门槛 0.9。
- **冲突**：紧凑版抽检单上这条被勾成 `correct`。两条判定都保留在 `human_review.json` 的 `disputes` 里，`resolved: true`、`standing: partial`、裁决人记名。原因：紧凑版只显示诊断开头，而开头正是那句拒答，勾「正确」很可能在答另一个命题（拒答这个行为对不对）。

### 决定二：撤回一句此前的结论

原结论"记忆让根因命中从 0.55 提升到 1.00"**已撤回**。正确说法：

> 在记忆与事故吻合的案例上有效；不吻合时模型会拒答，而现有关键词指标会把这种拒答误记为命中。

依据：`k-warehouse-sync` 上空模型明确拒答（置信度 0.25），但 `root_cause_hit` 判 1.0，因为诊断在解释"记忆不适用"时复述了根因词。

### 决定三：人工判定不得由模型代劳

`apply_human_review.py` 有三条硬规则，测试锁死：

1. judge 判定不得升格为人工判定（`test_missing_human_verdict_is_never_filled_from_the_judge`）
2. 覆盖率如实记为 `n/20`，不许四舍五入成全覆盖
3. 投影数字必须与实测数字同时出现，并明确标注

### 决定四：两个 judge 的一致不算通过

`compare_judges.py` 拒绝取均分，只保留"双方都判失手"的案例作为信号。理由：两个 judge 共享同一输入与同一问题，一致只说明这道题在给定输入下无歧义。

### 决定五：指标改为「断言」口径，数字因此下降（2026-11-10 追加）

- `root_cause_hit` 从纯子串改为 `root_cause_asserted`：不是拒答 + 根因词出现在**未被否认**的句子里。旧数字保留为 `known_root_hit_keyword`，不删。
- 同一份 248 次调用重算，`gated_calibrated` 的 held-out known 命中 **1.0000 → 0.9500**。
- 另发现 40 个旧 held-out known 里有 8 个把根因词写在观察里，`no_memory` 可以照抄；报告因此增加 `known asserted (clean)` 子集列。
- 样本从 40 known（20 held-out）补到 60 known（**40 held-out**），其中新增的 20 个构造上不含泄漏。新结果：asserted **0.9750**、non-known abstain **0.9091**、stale 0。

### 决定六：抽检记录冻结，不再跟随新运行

`REVIEW_SHEET_G13.md`、答案键、中文版、两份 judge prompt 改为从 `review_sheet_source.json` 生成。原因：人已经对着那一版诊断勾过判定，两个 judge 也是对着那一版判的；如果新运行覆盖诊断，记录就会指向没人评过的文本。案例清单同时固定为 31 条。

---

## 7. 方法论教训（三次踩坑，请勿重犯）

**judge 只能验证你喂给它的上下文。** 同一件事我错了两次：

| 运行 | payload 缺什么 | 分数 | 假阴性原因 |
|---|---|---:|---|
| v1 | 缺 `supplied_observations` | 0.5750 | 引用真实观察被判"编造"（11 条） |
| v3 | 缺 `supplied_runbooks` | 0.5000 | 引用真实手册被判"无依据"（9 条） |
| v4 | 补齐两者 | 0.9500 | — |

现在 `tests/test_llm_judgement.py` 会在这两个字段缺失时直接失败。**任何跨家族 judge 都必须带全 `supplied_*`。**

另有一处指标缺陷：拒答检测最初用子串 `lack`，把 `clients lacking a cached intermediate` 误判成拒答，导致 `false_abstention_on_known` 从 0.05 被高估成 0.10。已改为词边界正则，并新增 `--rescore-only` 用保存的回应重算（不重新调模型，省钱）。

**还有两条工具缺陷，都是我自己造成的，写下来防重犯：**

1. **判分脚本只认 ASCII `x`**：用 `×` 填的整份单子被报成「31 条未勾选」，看起来像人什么都没做。现在接受 `x X × ✕ ✖ ✓ ✔ √ ｘ Ｘ ☑`。
2. **跑测试会清空已填的抽检单**：`export()` 即使传入临时路径也重写所有正式产物，结果覆盖了复核人 31 处勾选。已恢复数据，并加两条测试守住（临时导出不碰正式产物；已填的单子必须保持完整勾选）。

---

## 8. 现在的门禁状态

```
gates ok: 33 条 (passed=23, blocked=9, open=1), 默认路径模块 23 个
```

**唯一 open 的 G-22**：claim 判定的独立留出集，需要 ≥ 200 条人工核对。

**最紧要的 blocked**：

| 门禁 | 缺口 | 谁能补 |
|---|---|---|
| G-22 | 200 条人工核对 | 人 |
| G-12 | 指标需能识别"是否给出结论"（指标已改，还差接入实时拒绝） | 任何会话 |
| G-23 | ① 跨族延迟/成本未测（粘贴的判定没有时间戳与账单）② 语义等价模式不可复现（lx-13 与 lt-19 判定不一致） | 需要另一个家族的 API 凭据 |
| 队列 + 多 worker | **队列与 worker 已就位（G-26 passed）**；多 worker 仍需先决定是否移除进程锁（见 `docs/architecture.md` 里「我做了又撤掉的那个改动」） | 任何会话 |
| 多租户 + 鉴权 | **已就位（G-27 passed）**，默认关闭；`docs/security.md` 列了 6 条残余风险（尤其 `db.py` 本身不带 tenant 过滤，隔离依赖卡点 + 路由遍历测试） | —— |
| 限流 | **已就位（G-28 passed）**，默认关闭；存储是进程内的，N worker 时有效上限约 N 倍 | —— |
| 双进程部署 | **已演练（G-29 passed）**；`SIGNALDESK_DISPATCH=queue` + 独立 worker | —— |
| 容器化 | **已落地并真跑验证（G-30 passed）**：postgres + api + worker，容器内完整链路通过。**未做**：反向代理/TLS、备份与迁移 | 任何会话 |
| 审批后动作执行 | **已落地（G-31/G-32 passed）**，默认 `off`；`simulate` 只写审计不碰基础设施。审批有 4h 窗口、reward 按公开公式回灌。**未做**：真实执行器（需沙箱+金丝雀）、过期清扫任务、真实恢复结果作为 reward | 需要基建 |
| 复盘稿生成 | **已落地（G-33 passed）**：`GET /api/incidents/{id}/postmortem?format=md`，不调模型、每条引用本链 evidence id、自检失败拒绝返回。**未做**：entailment 校验（与 claim-grounding 同一个未解问题）、人工评分、归档存储 | 任何会话 |
| G-15 | 多 worker / 负载 / 迁移演练 | 需要基建 |

---

## 9. 接手后建议的顺序

按"能不能独立完成"排序：

**会话能独立做（不需要人）**

1. ~~改 `root_cause_hit` 指标~~ **已完成**：`root_cause_asserted`（不是拒答 + 未被否认），旧数字保留为 `known_root_hit_keyword`。held-out known 也从 20 补到 40（新增 20 个不含根因词泄漏的案例）。代价是数字下降：`gated_calibrated` 的 held-out known **1.0000 → 0.9750**。
2. **跨家族 claim 留出集**：G-23 的唯一缺口，用不同模型家族出题 + 判题。
3. **deploy diff / runbook 正文进证据链的完整性检查**：现有 connector 都只到 `passed` 的 Mock 层，真机未测。
4. **`c-search-boost` 的阈值边界**：它的置信度正好等于 tuned floor（0.35），而 `is_abstention` 用 `<`，所以刚好漏过 abstain。要么把判定改成 `<=`，要么承认 0.9091 对阈值敏感——先写测试再改。

**需要人参与**

5. **A 组人工复核已经做完**（20/20，A 区 1.0000、B 区 0 条「应当拒答」），只剩一处判定冲突要人裁定：`k-warehouse-sync` 早先记 `partial`、本次填 `correct`。两种读数 0.9750 / 1.0000 都过 0.9，见 `HUMAN_REVIEW_G13.md`。
6. **G-22 的 200 条人工核对**。

**不要做**

- 不要为了让分数好看放宽阈值、删类别、改 case。这是本项目的禁忌，`GATES.md` 规则第 2 条写死了。
- 不要把 judge 判定写成人工判定。
- **不要在测试里调用 `export()` 而不带 `aux=False`**：它曾无条件重写中文版、紧凑版与两份 judge prompt，跑一次测试就清空了已填好的抽检单。现在只有默认路径才写这些产物，并有测试守着。
- 不要在没有门禁的情况下把任何 blocked 能力接进默认路径——`tests/test_gates.py` 会红。

---

## 10. 当前在跑的东西

- 画布：`docs/canvas/reference/signalsdesk-project-map.canvas.tsx`（项目全景图，含交接入口）
- 关键文件速查：

| 想看什么 | 打开哪个 |
|---|---|
| 项目现状与路线 | 上面那个 canvas |
| 为什么某个能力没上 | `GATES.md` 的变更记录 |
| 实验总表 | `experiments/SUMMARY.md` |
| 记忆实验细节 | `docs/memory-calibration.md` |
| 人工判定记录 | `experiments/memory/HUMAN_REVIEW_G13.md` |
| 存储方言 / 连接池 | `app/db_dialect.py`、`app/db_pool.py`、`docs/architecture.md` |
| 幂等与单活运行 | `app/idempotency.py`、`docs/architecture.md` |
| 持久队列 / worker | `app/queue.py`、`app/worker.py`、`docs/architecture.md` |
| 鉴权 / 租户隔离 | `app/tenancy.py`、`docs/security.md` |
| 限流 | `app/ratelimit.py`、`docs/security.md`（含「进程内存储」的边界） |
| 双进程部署演练 | `experiments/deploy/two_process_drill.py`、`drill_negative_check.py`、`docs/architecture.md` |
| 容器化部署 | `Dockerfile`、`docker-compose.yml`、`.dockerignore`、`docs/deployment.md` |
| 审批后动作执行 | `app/action_executor.py`、`docs/action-execution.md` |
| 复盘稿生成 | `app/postmortem.py`、`docs/postmortem.md` |
| 仓库卫生 | `tests/test_repo_hygiene.py`（运行产物不得入库） |
| 抽检单（已填） | `experiments/memory/REVIEW_SHEET_G13_COMPACT.md` |
| 抽检单 → 记录 | `experiments/memory/import_human_review.py` |
| claim 标签裁定 | `experiments/rag/CLAIM_LABEL_ADJUDICATION.md` + `experiments/rag/claim_label_overrides.py` |
| claim 对抗集（规则 A 之后） | `experiments/rag/CLAIM_LEXICAL_ADVERSARIAL_RESULTS.md` |
| 两个 judge 对照 | `experiments/memory/JUDGE_AGREEMENT_G13.md` |
| CI 做什么 | `docs/ci.md` |

---

## 11. 一句话给接手方

**这个项目的价值不在功能列表，在于它记录了哪些想法被实验否掉了，以及为什么。** 你接手后最重要的工作不是加功能，是别让已经否掉的东西悄悄回到默认路径——`check_gates.py` 只能挡住代码，挡不住人。













