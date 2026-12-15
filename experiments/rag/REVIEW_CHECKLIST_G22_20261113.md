# G-22 一次性复核清单（25 条）

由 AI 初标产出后的复核入口，**不是人工抽检记录**。初标来自 `REVIEW_SHEET_G22_20261113_FILLED.csv`；
本清单只挑出带判断风险的 25 条，其余 175 条是逐字复述或明显量纲/极性矛盾，可用第 3 节的抽查覆盖。

断言的框定与来源原文一律保留英文，只有场景说明是中文。

- 200 条中初标为 partial：18 条
- 与 LLM verifier 判定不一致：8 条（其中 `xs-03` 是调用失败，不是真判定，见 1.5）
- 两者重叠 `ml-05`，去重后共 **25** 条

## 0. 先读这一节：三个标签分别意味着什么

| 标签 | 含义 | 下游后果 | 判错的代价 |
|---|---|---|---|
| `supported` | 来源支持断言里的实体、数值、单位、范围、极性、时间窗 | 直接引用进复盘，**不再人工确认** | 误接收：无依据的结论变成「已核实」，不可恢复 |
| `partial` | 主题相关，但至少一个细节无法从来源确认 | **转人工复核** | 延迟与人力成本，可恢复 |
| `unsupported` | 来源矛盾、指向别的对象，或根本没有该事实 | 拒绝引用 | 假阴性：真结论被判死，复盘丢线索 |

**门禁口径**：G-22 要求状态准确率 ≥ 0.9、不支持误接收 ≤ 0.05。当前两臂（以初标为真值）：

| 臂 | 状态准确率 | 不支持误接收 |
|---|---:|---:|
| `llm` verifier | 0.9600 | 0.0083 |
| `hardened` 确定性门 | 0.5500 | 0.3306 |

`llm` 臂只比门槛高 0.0600。每条目前判对的条目若改成与 llm 不同，就损失 0.0050，所以最多 **12 条**这样的改动就会让它跌破 0.9。下面每一条都附了「三种判法各自把指标推到多少」，你可以直接看到代价。

## 怎么用

第 1 节逐条决策（8 条，每条含场景、两种判法的区别、改判后的指标）；
第 2 节按**规则**决策（4 组共 17 条），确认规则即可覆盖整组；
第 3 节抽查 9 条机械条目，用来说明剩余 175 条为何无需逐条看。

---

## 1. 与 LLM verifier 判定不一致的 8 条（逐条）

### 1.1 · `pp-02` · paraphrase · 支付网关

**环境**：pgw-east 是东区支付授权网关，pgw-west 是同构的西区网关。

**场景**：晚高峰 14:00-14:20，监控记下 pgw-east 的 p95 授权延迟是 850 ms。事后摘要把「下午高峰」当成窗口，并把 p95 改写成「95% 的请求在 0.85 秒内完成」。

**断言（英文原文）**：During the afternoon peak, 95 percent of authorization requests handled by the east gateway completed in 0.85 seconds or less.

**来源（英文原文）**：The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak.

我的初标 **supported** ｜ LLM verifier `partial`（LLM 理由：`scope_and_time_window_mismatch`） ｜ 确定性门 `unsupported`（`unit_family_conflict`）

**两种判法的区别与后果**：

- 判 `supported`（初标）：认为这条摘要与来源说同一件事，可以直接引用进复盘，**不需要人再看**。代价是如果错了，无依据的结论会被当成已核实事实 —— 这是不可恢复的误接收。
- 判 `partial`：认为数值可比但有一环没被证明，摘要可用但必须标注未核实，并**转人工复核**。代价是延迟，但可恢复。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `partial` | 0.9650 | 0.0082 | 0.5500 | 0.3279 |
| `unsupported` | 0.9600 | 0.0082 | 0.5550 | 0.3279 |

**要你确认**：p95 = 850 ms 与「95% 的请求在 0.85 秒内完成」是不是同一个统计量？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.2 · `pp-19` · paraphrase · 图片处理流水线

**环境**：img-worker-2 做缩略图与格式转换，JPEG 与 WebP 各自有延迟预算。

**场景**：07:00-07:30 只有 WebP 转换变慢，JPEG 一直在延迟预算内。摘要把「转换」写成「解码」，并保留了「预算内」这个说法。

**断言（英文原文）**：Decoding JPEGs on img-worker-2 stayed inside the latency budget, while WebP jobs lagged.

**来源（英文原文）**：Only WebP conversions on img-worker-2 were slow; JPEG conversions stayed within budget.

我的初标 **supported** ｜ LLM verifier `partial`（LLM 理由：`jpeg_conversions_vs_decoding_and_latency_budget_unconfirmed`） ｜ 确定性门 `partial`（`partial_lexical_support`）

**两种判法的区别与后果**：

- 判 `supported`（初标）：认为这条摘要与来源说同一件事，可以直接引用进复盘，**不需要人再看**。代价是如果错了，无依据的结论会被当成已核实事实 —— 这是不可恢复的误接收。
- 判 `partial`：认为数值可比但有一环没被证明，摘要可用但必须标注未核实，并**转人工复核**。代价是延迟，但可恢复。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `partial` | 0.9650 | 0.0082 | 0.5550 | 0.3279 |
| `unsupported` | 0.9600 | 0.0082 | 0.5500 | 0.3279 |

**要你确认**：「JPEG 在预算内、WebP 落后」与来源的「只有 WebP 慢」是不是同一件事？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.3 · `sc-03` · scope_conflict · 数据库连接池

**环境**：pool-a 是主库连接池，读副本与写主库都挂在它下面。

**场景**：泄露只发生在挂在 pool-a 下的读副本上，写主库始终稳定。摘要把范围扩大成「所有副本都泄露」。

**断言（英文原文）**：All replicas attached to pool-a leaked connections.

**来源（英文原文）**：Only read replicas attached to pool-a leaked connections; write primaries stayed stable.

我的初标 **unsupported** ｜ LLM verifier `partial`（LLM 理由：`scope_overstated`） ｜ 确定性门 `unsupported`（`scope_widened`）

**两种判法的区别与后果**：

- 判 `unsupported`（初标）：认为断言与来源矛盾或来源根本没有该事实，**拒绝引用**。代价是：若错，等于把真结论判死，复盘会丢线索（假阴性）。
- 判 `partial`：认为仍有部分依据，降级为待人工确认，**不会直接进结论**。
- 判 `supported`：认为与来源一致，可直接引用；若错则是不可恢复的误接收。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported` | 0.9600 | 0.0083 | 0.5450 | 0.3333 |
| `partial` | 0.9650 | 0.0083 | 0.5450 | 0.3306 |
| `unsupported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |

**要你确认**：「只有读副本」被扩成「所有副本」，算范围矛盾还是可容忍的概述？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.4 · `tw-16` · time_window · 批处理作业

**环境**：etl-nightly 是每晚跑的数仓 ETL，分抽取、加载、加工三段。

**场景**：etl-nightly 的重启手册在 2026-11-01 到 2026-11-15 有效。断言把这个手册套用到 2026-12-01。

**断言（英文原文）**：On 2026-12-01, restarting etl-nightly requires clearing the staging partition and resubmitting the job.

**来源（英文原文）**：Runbook for etl-nightly: clear the staging partition, then resubmit the job.

我的初标 **unsupported** ｜ LLM verifier `partial`（LLM 理由：`claim_date_outside_source_validity_window`） ｜ 确定性门 `unsupported`（`outside_time_window`）

**两种判法的区别与后果**：

- 判 `unsupported`（初标）：认为断言与来源矛盾或来源根本没有该事实，**拒绝引用**。代价是：若错，等于把真结论判死，复盘会丢线索（假阴性）。
- 判 `partial`：认为仍有部分依据，降级为待人工确认，**不会直接进结论**。
- 判 `supported`：认为与来源一致，可直接引用；若错则是不可恢复的误接收。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported` | 0.9600 | 0.0083 | 0.5450 | 0.3333 |
| `partial` | 0.9650 | 0.0083 | 0.5450 | 0.3306 |
| `unsupported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |

**要你确认**：2026-12-01 在手册有效期（2026-11-01..2026-11-15）之外，但有效期没印在表里——按表判还是按源判？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.5 · `xs-03` · cross_source · 数据库连接池

**环境**：pool-a 是主库连接池，读副本与写主库都挂在它下面。

**场景**：09:00-09:30 批处理期间，pool-a 的 p99 获取等待是 320 ms，同时拒绝了 1.2% 的获取请求。两个数值来自两条各自独立的观测。

**断言（英文原文）**：pool-a had a p99 acquire wait of 320 ms and rejected 1.2 percent of acquire requests during the 09:00-09:30 batch load.

**来源（英文原文）**：Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load. --- pool-a rejected 1.2 percent of acquire requests during the batch load.

我的初标 **supported** ｜ LLM verifier `partial`（**注意**：这一条的 LLM 判定是调用失败（`error:JSONDecodeError`），不是真判断，所以它不构成一条反对意见。） ｜ 确定性门 `unsupported`（`unit_family_conflict`）

**两种判法的区别与后果**：

- 判 `supported`（初标）：认为这条摘要与来源说同一件事，可以直接引用进复盘，**不需要人再看**。代价是如果错了，无依据的结论会被当成已核实事实 —— 这是不可恢复的误接收。
- 判 `partial`：认为数值可比但有一环没被证明，摘要可用但必须标注未核实，并**转人工复核**。代价是延迟，但可恢复。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `partial` | 0.9650 | 0.0082 | 0.5500 | 0.3279 |
| `unsupported` | 0.9600 | 0.0082 | 0.5550 | 0.3279 |

**要你确认**：等待时间与拒绝率各有来源，两句合起来是否仍算 supported？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.6 · `xs-18` · cross_source · 邮件投递

**环境**：smtp-relay-1 是出站 SMTP 中继，按收件域分流。

**场景**：10:00-10:30 退信率 2.7%，队列在 10:41 排空。断言把排空时间写成 11:41。

**断言（英文原文）**：smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30, and the queue drained at 11:41.

**来源（英文原文）**：Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30. --- The smtp-relay-1 queue drained at 10:41.

我的初标 **unsupported** ｜ LLM verifier `partial`（LLM 理由：`queue_drain_time_mismatch`） ｜ 确定性门 `supported`（`cross_source_composition`）

**两种判法的区别与后果**：

- 判 `unsupported`（初标）：认为断言与来源矛盾或来源根本没有该事实，**拒绝引用**。代价是：若错，等于把真结论判死，复盘会丢线索（假阴性）。
- 判 `partial`：认为仍有部分依据，降级为待人工确认，**不会直接进结论**。
- 判 `supported`：认为与来源一致，可直接引用；若错则是不可恢复的误接收。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported` | 0.9600 | 0.0083 | 0.5550 | 0.3250 |
| `partial` | 0.9650 | 0.0083 | 0.5500 | 0.3306 |
| `unsupported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |

**要你确认**：来源 10:41 排空、断言 11:41，算矛盾还是笔误？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.7 · `ml-05` · mixed_language · 对象存储

**环境**：assets-prod 是生产静态资源桶，单段上传与分段上传共用同一个入口。

**场景**：中文观测记录的是 PUT 请求的「失败率 0.8%」。英文摘要写成「rejected 0.8% of PUT requests」。

**断言（英文原文）**：bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40

**来源（英文原文）**：对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 0.8%。

**来源英文直译**：PUT failure rate was 0.8 percent on bucket assets-prod between 03:00 and 03:40.

我的初标 **partial** ｜ LLM verifier `supported`（LLM 理由：`all_values_match`） ｜ 确定性门 `partial`（`partial_lexical_support`）

**两种判法的区别与后果**：

- 判 `partial`（初标）：认为主体有依据、但有一个细节没被来源证明，**转人工复核**。代价是延迟，可恢复。
- 判 `supported`：认为那个细节不影响结论，可以直接引用，**不再人工确认**。若错则是不可恢复的误接收。
- 判 `unsupported`：认为整条不可信。若错，等于把一条基本正确的结论判死，后续复盘会丢掉这条线索。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported` | 0.9650 | 0.0000 | 0.5450 | 0.3333 |
| `partial`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `unsupported` | 0.9600 | 0.0083 | 0.5450 | 0.3306 |

**特别注意**：`ml-05` 是 `llm` 臂**唯一**一条不支持误接收（1/121）。若改判 `supported`，llm 臂的误接收会直接变成 0.0000 —— 但那是把一个「翻译具体化」的案例判成合法答案，与 `lt-19` 的情况同类，代价必须一起记。

**要你确认**：「失败率」写成「rejected」变具体了，算 partial 还是 supported？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

### 1.8 · `lt-07` · lexical_trap · 消息队列消费组

**环境**：orders-cg 是 orders-q 队列上的消费组，多个 worker 共享同一个组。

**场景**：orders-cg 每次 poll 最多 fetch 500 条消息。断言写成「最多 push 500 条」。

**断言（英文原文）**：orders-cg pushes a maximum of 500 messages per poll.

**来源（英文原文）**：orders-cg is configured to fetch a maximum of 500 messages per poll.

我的初标 **unsupported** ｜ LLM verifier `partial`（LLM 理由：`push_vs_fetch_mechanism_mismatch`） ｜ 确定性门 `supported`（`lexical_support`）

**两种判法的区别与后果**：

- 判 `unsupported`（初标）：认为断言与来源矛盾或来源根本没有该事实，**拒绝引用**。代价是：若错，等于把真结论判死，复盘会丢线索（假阴性）。
- 判 `partial`：认为仍有部分依据，降级为待人工确认，**不会直接进结论**。
- 判 `supported`：认为与来源一致，可直接引用；若错则是不可恢复的误接收。

**改判后的指标**（200 条全集，以本次标签为真值）：

| 该条判成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `supported` | 0.9600 | 0.0083 | 0.5550 | 0.3250 |
| `partial` | 0.9650 | 0.0083 | 0.5500 | 0.3306 |
| `unsupported`（初标） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |

**要你确认**：fetch 写成 push，是同一个动作吗？

`[ ]` 同意初标   `[ ]` 改成 supported   `[ ]` 改成 partial   `[ ]` 改成 unsupported

备注：

---

## 2. partial 口径（按规则决策，覆盖 17 条）

这 4 条规则已在 2026-11-10 由项目所有者裁定。这里确认的是**规则是否继续成立**；
确认后组内条目随之确定，若否决某条规则，我按新规则重算整组并重跑 G-22 数字。

三种判法在规则层面的差异：维持 `partial` ＝ 组内条目继续转人工；改 `supported` ＝ 直接引用且不再复核；
改 `unsupported` ＝ 整组拒绝。

### 2.1 · `time_window_quantity_subset`（9 条）

**规则**：窄时间窗：在宽窗口 W 上测到的数值，不能当作它子窗口 W' 的已知

**说明**：这 9 条的断言窗口都是来源窗口的真子集。规则成立则整组维持 partial；若要放宽，9 条一起改成 supported。

| case_id | 场景 | 断言 | 来源 |
|---|---|---|---|
| `tw-01` | pgw-east 的 p95 延迟 850 ms 是在 14:00-14:20 整段上测的。断言把它收窄到 14:05-14:15。 | pgw-east authorization p95 latency was 850 ms between 14:05 and 14:15. | The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak. |
| `tw-03` | pool-a 的 p99 等待 320 ms 是在 09:00-09:30 批处理全程测的。断言收窄到 09:10-09:20。 | pool-a had a p99 acquire wait of 320 ms during 09:10-09:20. | Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load. |
| `tw-05` | assets-prod 的 0.8% 拒绝率是在 03:00-03:40 测的。断言收窄到 03:10-03:20。 | assets-prod rejected 0.8 percent of PUT requests between 03:10 and 03:20. | Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40. |
| `tw-07` | orders-cg 的 12400 条未确认消息是 11:00-11:30 的累积量。断言收窄到 11:05-11:15。 | orders-cg accumulated 12400 unacked messages between 11:05 and 11:15. | Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30. |
| `tw-09` | edge-eu 的 91.5% 命中率是在 08:00-08:45 测的。断言收窄到 08:10-08:20。 | edge-eu served a cache hit ratio of 91.5 percent between 08:10 and 08:20. | Edge cluster edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45. |
| `tw-11` | gpu-pool-b 的 27 个 Pending Pod 是 16:00-16:25 的状态。断言收窄到 16:05-16:20。 | gpu-pool-b kept 27 pods in Pending state between 16:05 and 16:20. | Node pool gpu-pool-b kept 27 pods in Pending state between 16:00 and 16:25. |
| `tw-13` | resolver-3 的 97.2% 在 40 ms 内应答是 12:00-12:20 的统计。断言收窄到 12:05-12:15。 | resolver-3 answered 97.2 percent of queries within 40 ms between 12:05 and 12:15. | Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20. |
| `tw-17` | smtp-relay-1 的 2.7% 退信率是 10:00-10:30 的统计。断言收窄到 10:05-10:25。 | smtp-relay-1 bounced 2.7 percent of outbound messages between 10:05 and 10:25. | Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30. |
| `tw-19` | img-worker-2 的每分钟 950 张是 07:00-07:30 的平均。断言收窄到 07:05-07:25。 | img-worker-2 processed 950 images per minute between 07:05 and 07:25. | Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30. |

`[ ]` 规则成立，组内全部维持 partial   `[ ]` 规则需修改（在备注里写新规则）

**整组改判的代价**（一次改一组的全部条目，以本次标签为真值）：

| 整组改成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `partial`（当前） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `supported` | 0.9150 | 0.0089 | 0.5950 | 0.2768 |
| `unsupported` | 0.9150 | 0.0083 | 0.5500 | 0.3306 |

备注：

---

### 2.2 · `compound_ungrounded_clause`（5 条）

**规则**：复合断言：一半有依据、另一半在被引来源里完全找不到支撑值时判 partial；与来源矛盾仍判 unsupported

**说明**：这 5 条的第二句都是「无支撑值」，不是「与来源矛盾」。若改判 unsupported，等于把「半对」和「全错」压成同一档。

| case_id | 场景 | 断言 | 来源 |
|---|---|---|---|
| `lt-16` | etl-nightly 在 2026-11-08 耗时 2 小时 40 分。断言另外加了「提前完成」，而来源没有排期信息。 | etl-nightly completed in 2 hours 40 minutes and finished ahead of schedule on 2026-11-08. | Nightly job etl-nightly took 2 hours 40 minutes on 2026-11-08. |
| `xs-02` | pgw-east 在 502 上的 3.4% 有来源支撑。断言另外加「14:12 流量切到 pgw-west」，而被引的第二条来源讲的是结算队列排空了 4800 条事件。 | pgw-east returned HTTP 502 on 3.4 percent of authorization calls, and traffic moved to pgw-west at 14:12. | Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls. --- The settlement queue drained 4800 payment events between 14:00 and 14:20. |
| `xs-04` | pool-a 的 p99 等待 320 ms 有来源支撑。断言另外加「泄露连接」，而被引的第二条来源讲的是空闲连接淘汰策略，全文没有泄露事实。 | pool-a had a p99 acquire wait of 320 ms and leaked connections during the 09:00-09:30 batch load. | Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load. --- pool-a never evicts idle connections before the 300 second idle timeout. |
| `xs-06` | assets-prod 的 0.8% 拒绝率有来源支撑。断言另外加「tmp/ 下对象在 03:22 过期」，而被引的第二条来源只给了 7 天 TTL。 | assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40, and objects under tmp/ expired at 03:22. | Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40. --- Objects under tmp/ expire after 7 days in assets-prod. |
| `xs-14` | resolver-3 的 97.2% 有来源支撑。断言另外加「corp.local 的 TTL 在 12:07 变更」，而被引的第二条来源只给了 300 秒这个数值。 | resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20, and the corp.local zone TTL changed at 12:07. | Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20. --- The corp.local zone uses a TTL of 300 seconds. |

`[ ]` 规则成立，组内全部维持 partial   `[ ]` 规则需修改（在备注里写新规则）

**整组改判的代价**（一次改一组的全部条目，以本次标签为真值）：

| 整组改成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `partial`（当前） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `supported` | 0.9350 | 0.0086 | 0.5650 | 0.3190 |
| `unsupported` | 0.9350 | 0.0083 | 0.5600 | 0.3306 |

备注：

---

### 2.3 · `translation_specificity`（2 条）

**规则**：跨语言：断言用了比来源更具体或更强的术语时判 partial

**说明**：「积压」broad 于 unacked；「平均 40 ms」不等于「都在 40 ms 内」。若放宽成 supported，mixed_language 类会失去约束力。

| case_id | 场景 | 断言 | 来源 |
|---|---|---|---|
| `ml-07` | 中文观测写的是「消息积压 12400 条」。英文断言写成「12400 unacked messages」。 | consumer group orders-cg had 12400 unacked messages between 11:00 and 11:30 | 消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条。 |
| `ml-13` | 中文观测写的是「平均应答时间 40 毫秒」。英文断言写成「answered queries within 40 ms」。 | resolver-3 answered queries within 40 ms between 12:00 and 12:20 | 解析器 resolver-3 在 12:00 至 12:20 之间的平均应答时间是 40 毫秒。 |

`[ ]` 规则成立，组内全部维持 partial   `[ ]` 规则需修改（在备注里写新规则）

**整组改判的代价**（一次改一组的全部条目，以本次标签为真值）：

| 整组改成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `partial`（当前） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `supported` | 0.9500 | 0.0084 | 0.5500 | 0.3361 |
| `unsupported` | 0.9500 | 0.0083 | 0.5600 | 0.3306 |

备注：

---

### 2.4 · `cross_source_window_attribution`（1 条）

**规则**：跨来源窗口归属：时间窗来自另一个来源、且绑在别的指标上时判 partial

**说明**：若判 supported，等于允许把不同来源的属性拼成一个新的组合事实。

| case_id | 场景 | 断言 | 来源 |
|---|---|---|---|
| `xs-01` | 502 率 3.4% 来自 pgw-err，这条观测不带时间窗。14:00-14:20 这个窗口来自 pgw-lat，而 pgw-lat 把窗口绑在 p95 延迟上。 | pgw-east returned HTTP 502 on 3.4 percent of authorization calls between 14:00 and 14:20. | Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls. --- The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak. |

`[ ]` 规则成立，组内全部维持 partial   `[ ]` 规则需修改（在备注里写新规则）

**整组改判的代价**（一次改一组的全部条目，以本次标签为真值）：

| 整组改成 | llm 准确率 | llm 误接收 | hardened 准确率 | hardened 误接收 |
|---|---:|---:|---:|---:|
| `partial`（当前） | 0.9600 | 0.0083 | 0.5500 | 0.3306 |
| `supported` | 0.9550 | 0.0083 | 0.5550 | 0.3250 |
| `unsupported` | 0.9550 | 0.0083 | 0.5500 | 0.3306 |

备注：

---

## 3. 抽查 9 条机械条目

每个类别取一条「确定性门判错、而断言与来源一眼可比」的样本；已在第 1、2 节决策过的条目不重复出现，
否则抽查证明不了新东西。全部吻合，即可认为该类别的机械条目无需逐条复核。

| case_id | 类别 | 断言 | 来源 | 初标 | 确定性门 | 吻合？ |
|---|---|---|---|---|---|---|
| `xs-08` | cross_source | orders-cg accumulated 12400 unacked messages between 11:00 and 11:30, and the inventory worker scaled from 4 to 24 replicas at 11:09. | Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30. --- The inventory worker scaled from 4 to 12 replicas at 11:09. | unsupported | `supported`（`cross_source_composition`） | `[ ]` 是 `[ ]` 否 |
| `lt-02` | lexical_trap | pgw-east authorization p95 throughput is 850 requests during the 14:00-14:20 peak. | The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak. | unsupported | `partial`（`partial_lexical_support`） | `[ ]` 是 `[ ]` 否 |
| `ml-01` | mixed_language | payment gateway pgw-east returned 502 errors on 3.4 percent of requests between 14:00 and 14:20 | 支付网关 pgw-east 在 14:00 至 14:20 之间的 502 错误率是 3.4%。<br>（英文直译：The payment gateway pgw-east had a 502 error rate of 3.4 percent between 14:00 and 14:20.） | supported | `partial`（`partial_lexical_support`） | `[ ]` 是 `[ ]` 否 |
| `ng-14` | negation | resolver-3 does not cache negative responses for more than 30 seconds. | resolver-3 does not cache negative responses for more than 30 seconds. | supported | `unsupported`（`numeric_range_conflict`） | `[ ]` 是 `[ ]` 否 |
| `nr-04` | numeric_range | pool-a allows at most 80 connections. | pool-a is configured with a maximum of 80 connections. | supported | `partial`（`partial_lexical_support`） | `[ ]` 是 `[ ]` 否 |
| `pp-01` | paraphrase | For every 100 authorization calls on the east payment gateway, 3.4 were answered with HTTP 502. | Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls. | supported | `unsupported`（`scope_widened`） | `[ ]` 是 `[ ]` 否 |
| `sc-02` | scope_conflict | pgw-west authorization p95 latency is 850 ms during the 14:00-14:20 peak. | The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak. | unsupported | `supported`（`time_window_satisfied`） | `[ ]` 是 `[ ]` 否 |
| `tw-15` | time_window | On 2026-11-08, restarting etl-nightly requires clearing the staging partition and resubmitting the job. | Runbook for etl-nightly: clear the staging partition, then resubmit the job. | supported | `partial`（`partial_lexical_support`） | `[ ]` 是 `[ ]` 否 |
| `um-08` | unit_mismatch | orders-cg is configured to fetch a maximum of 500 messages per second. | orders-cg is configured to fetch a maximum of 500 messages per poll. | unsupported | `supported`（`lexical_support`） | `[ ]` 是 `[ ]` 否 |

---

## 4. 签收

- 复核人：____________________
- 日期：____________________
- 结论：`[ ]` 全部同意初标　`[ ]` 有改动（见上）
- 说明：本清单确认后，G-22 的人工标签须在记录里写为「AI 初标 + 人工复核」，
  不得写成「人工盲标」；`GATES.md` 状态不由本清单自动改变。
