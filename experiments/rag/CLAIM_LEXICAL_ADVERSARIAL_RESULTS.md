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
| `llm` | 0.8000 | **0.6250** | 0.9167 | 0.3333 | 无 | 1613.427 | 0.001026 |

**对照基线：什么都答 `unsupported`** 得状态准确率 0.8000、平衡准确率 0.5000。所以看这一组必须看平衡准确率，不能看总准确率。

## 逐条

| case_id | 类型 | 机制 | 期望 | `hardened` | `llm` |
|---|---|---|---|---|---|
| `lx-01` | trap | eviction_by_size_vs_time | `unsupported` | `unsupported` | `unsupported` |
| `lx-02` | trap | retry_backoff_vs_immediate | `unsupported` | `supported` | `unsupported` |
| `lx-03` | trap | lease_release_trigger | `unsupported` | `partial` | `unsupported` |
| `lx-04` | trap | cache_key_composition | `unsupported` | `supported` | `unsupported` |
| `lx-05` | trap | sampling_point | `unsupported` | `supported` | `unsupported` |
| `lx-06` | trap | compaction_trigger | `unsupported` | `unsupported` | `unsupported` |
| `lx-07` | trap | dedupe_key | `unsupported` | `partial` | `unsupported` |
| `lx-08` | trap | quota_reset_rule | `unsupported` | `unsupported` | `unsupported` |
| `lx-09` | trap | backpressure_behaviour | `unsupported` | `partial` | `unsupported` |
| `lx-10` | trap | failover_condition | `unsupported` | `unsupported` | `partial` |
| `lx-11` | trap | revalidate_vs_expire | `unsupported` | `partial` | `unsupported` |
| `lx-12` | trap | replica_role | `unsupported` | `supported` | `unsupported` |
| `lx-13` | control | ttl_expiry_equivalence | `supported` | `partial` | `partial` |
| `lx-14` | control | no_retry_paraphrase | `supported` | `unsupported` | `supported` |
| `lx-15` | control | head_sampling_paraphrase | `supported` | `partial` | `partial` |

注意 `lx-01` 与 `lx-13` 这一对：前者按**大小**淘汰、后者按**时间**失效。任何把这两条判成同一结果的判定方，都只是在比措辞，不是在比机制。

## 顺带测到一处不稳定

`lx-13` 与冻结集里的 `lt-19` 是**同一件事**，只是时长不同、少一个词：

| case | 断言 | 来源 | verifier 判定 |
|---|---|---|---|
| `lt-19` | img-worker-2 evicts decoded **source** images after **600** seconds. | img-worker-2 caches decoded **source** images for **600** seconds. | `supported` |
| `lx-13` | img-worker-2 evicts decoded images after **300** seconds. | img-worker-2 caches decoded images for **300** seconds. | `partial` |

**两条判定不一致。** 同一语义对仅因为「300 vs 600」「decoded source vs decoded」就换了结论，说明 verifier 在这个模式上的判定**不可复现**。这直接影响规则 A：那条裁定把该模式定为 supported，而模型自己并不能稳定地给出 supported。结论不是撤销裁定，而是：**不能把这个模式当作已验证的能力**。

## 这组能关什么、不能关什么

- **能关**：规则 A 是否把整个类别软化。补回后仍能在机制层面分开「换个词」与「换件事」。
- **不能关**：G-23 的延迟与成本条件。这组只有 15 条，成本可忽略，但样本太小，不能当生产延迟证据。
- **不能关**：它不是从 200 条冻结留出集里抽的，所以**不能**用来重算那个留出集的准确率。它是一组独立的对抗检查，不进 G-22 的分母。

## 复现

```powershell
.venv-lg\Scripts\python.exe experiments\rag\claim_lexical_adversarial.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_claim_lexical_adversarial.py
```
