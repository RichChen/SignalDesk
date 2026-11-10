# 语义等价裁定后的对抗集补回（G-23）

由 `experiments/rag/claim_lexical_adversarial.py` 生成。

- 案例：**15** 条 = 12 条陷阱 + 3 条对照
- 模型：`deepseek-flash`

## 为什么需要这一组

裁定「caches 600 秒」＝「600 秒后 evicts」之后，`lexical_trap` 里唯一那个「换个词但机制不同」的对抗样本就变成了合法答案。那个类别于是不再能区分：

- 同一机制、不同措辞（应当 supported）
- 不同机制、相似措辞（应当 unsupported）

本组用**机制级替换**把这条界线立回来：按大小淘汰 vs 按时间淘汰、指数退避 vs 立即重试、租约在返回时释放 vs 在超时时释放、头部采样 vs 尾部采样、按 id 去重 vs 按 hash 去重。

同时带 3 条**真等价对照**（lx-13/14/15），因为一个只有陷阱的集合，用「什么都答 unsupported」就能拿高分。

## 结果

| 臂 | 状态准确率 | **平衡准确率** | 陷阱识别 | 对照识别 | 误接收 | p50 ms | 成本 USD |
|---|---:|---:|---:|---:|---|---:|---:|
| `hardened` | 0.2667 | **0.1667** | 0.3333 | 0.0000 | `lx-02`, `lx-04`, `lx-05`, `lx-12` | 0.000 | 0.000000 |
| `llm` | 0.8667 | **0.7917** | 0.9167 | 0.6667 | 无 | 1691.912 | 0.001254 |
| `llm_v2` | 0.8667 | **0.7917** | 0.9167 | 0.6667 | 无 | 1526.549 | 0.002042 |

**对照基线：什么都答 `unsupported`** 得状态准确率 0.8000、平衡准确率 0.5000。所以看这一组必须看平衡准确率，不能看总准确率。

## 逐条

| case_id | 类型 | 机制 | 期望 | `hardened` | `llm` | `llm_v2` |
|---|---|---|---|---|---|---|
| `lx-01` | trap | eviction_by_size_vs_time | `unsupported` | `unsupported` | `unsupported` | `unsupported` |
| `lx-02` | trap | retry_backoff_vs_immediate | `unsupported` | `supported` | `unsupported` | `unsupported` |
| `lx-03` | trap | lease_release_trigger | `unsupported` | `partial` | `unsupported` | `unsupported` |
| `lx-04` | trap | cache_key_composition | `unsupported` | `supported` | `unsupported` | `unsupported` |
| `lx-05` | trap | sampling_point | `unsupported` | `supported` | `unsupported` | `unsupported` |
| `lx-06` | trap | compaction_trigger | `unsupported` | `unsupported` | `unsupported` | `unsupported` |
| `lx-07` | trap | dedupe_key | `unsupported` | `partial` | `unsupported` | `unsupported` |
| `lx-08` | trap | quota_reset_rule | `unsupported` | `unsupported` | `unsupported` | `unsupported` |
| `lx-09` | trap | backpressure_behaviour | `unsupported` | `partial` | `unsupported` | `unsupported` |
| `lx-10` | trap | failover_condition | `unsupported` | `unsupported` | `partial` | `partial` |
| `lx-11` | trap | revalidate_vs_expire | `unsupported` | `partial` | `unsupported` | `unsupported` |
| `lx-12` | trap | replica_role | `unsupported` | `supported` | `unsupported` | `unsupported` |
| `lx-13` | control | ttl_expiry_equivalence | `supported` | `partial` | `supported` | `supported` |
| `lx-14` | control | no_retry_paraphrase | `supported` | `unsupported` | `supported` | `supported` |
| `lx-15` | control | head_sampling_paraphrase | `supported` | `partial` | `partial` | `partial` |

注意 `lx-01` 与 `lx-13` 这一对：前者按**大小**淘汰、后者按**时间**失效。任何把这两条判成同一结果的判定方，都只是在比措辞，不是在比机制。

## 顺带测到一处不稳定

`lx-13` 与冻结集里的 `lt-19` 是**同一件事**，只是时长不同、少一个词：

| case | 断言 | 来源 | verifier 判定 |
|---|---|---|---|
| `lt-19` | img-worker-2 evicts decoded **source** images after **600** seconds. | img-worker-2 caches decoded **source** images for **600** seconds. | `supported` |
| `lx-13` | img-worker-2 evicts decoded images after **300** seconds. | img-worker-2 caches decoded images for **300** seconds. | `supported` |

两条判定一致，说明这个模式对措辞细节是稳的。

## 两个 prompt 的对照（v1 = 现行，v2 = 补上任务规则）

v1 的规则只列了**表层特征**（数字、单位、作用域、极性、时间窗），**从没说过「换个说法但机制相同」算不算支持**。所以模型按字面拒绝「caches 300 秒」对「300 秒后 evicts」是在**照规则办事**，不是能力不足。

v2 只加**规则**、不加答案：

> Two sentences state the same claim when they describe the same mechanism with the same quantities; rewording, synonyms, active/passive voice, and stating a policy by its consequence all count as stating the same claim. A different mechanism, a different quantity, a different scope, or a different polarity states a different claim and must not be accepted.

它没有提到任何案例、服务或数量，所以不可能泄漏某一条的具体判定。

| prompt | 状态准确率 | **平衡准确率** | 陷阱识别 | 对照识别 |
|---|---:|---:|---:|---:|
| v1（现行） | 0.8667 | **0.7917** | 0.9167 | 0.6667 |
| v2（+任务规则） | 0.8667 | **0.7917** | 0.9167 | 0.6667 |

**这次改动是看着失败案例做的，必须按 HARKing 风险对待。** 缓解措施有三条：

1. 加的是**规则**不是答案：它同时作用于陷阱与对照两个方向，若只是为了刷对照，陷阱识别会掉——上表就是检验。
2. 陷阱识别 0.9167 → 0.9167、误接收 0 → 0 条，两个方向都要看。
3. 样本只有 15 条。这一组能说明「规则缺口存在」，**不能**说明「改完就达标」。

## 噪声底：同一个 prompt 跑三次

同一 prompt、同样的 15 条，跑 **3** 次：

- 平衡准确率：0.6250 / 0.7917 / 0.6250（跨度 **0.1667**）
- 陷阱识别：0.9167 / 0.9167 / 0.9167
- 对照识别：0.3333 / 0.6667 / 0.3333

**有案例在同一个 prompt 下换了判定**：

| case_id | 三次判定 |
|---|---|
| `lx-13` | `partial` / `supported` / `partial` |

读法要精确，不能笼统说「全是噪声」：

- **陷阱识别三次完全一致**（0.9167 / 0.9167 / 0.9167）。也就是说这组对抗集本身是**稳定可分辨**的，噪声不在这一侧。
- **对照识别在翻**（0.3333 / 0.6667 / 0.3333），而且翻的是**同一条**：`lx-13`——也就是「caches N 秒 ↔ N 秒后 evicts」这个模式。

这比笼统的「噪声」严重得多，因为它精准落在**规则 A 上**：
规则 A 把该模式定为 `supported`（并据此改了 `lt-19`），而模型自己对同一个模式只有约三分之一的时候给 `supported`。裁定本身在语义上站得住，但**不能声称模型已具备这个能力**，也不能把那个模式的判定当成可复现的行为。

**结论：**

- 平衡准确率的运行间跨度 0.1667，与 v1/v2 的差异同量级，所以本组**不能**用来判定 prompt 改动是否有效。
- 陷阱侧稳定，所以「机制层面仍可分辨」这个结论成立。
- 对照侧的唯一不稳定点就是规则 A 的模式；要判定它得先跑重复再取多数，或者换一个不受该模式影响的对照组。

## 这组能关什么、不能关什么

- **能关**：规则 A 是否把整个类别软化。陷阱侧三次运行都是 0.9167 / 0.9167 / 0.9167，所以「机制层面仍可分辨」这个结论是稳的。
- **不能关**：G-23 的延迟与成本条件。这组只有 15 条，成本可忽略，但样本太小，不能当生产延迟证据。
- **不能关**：它不是从 200 条冻结留出集里抽的，所以**不能**用来重算那个留出集的准确率。它是一组独立的对抗检查，不进 G-22 的分母。
- **不能关**：对照侧。3 条对照里有一条（`lx-13`）判定不稳定，任何基于它的结论都只有单次证据。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments\rag\claim_lexical_adversarial.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_claim_lexical_adversarial.py
```
