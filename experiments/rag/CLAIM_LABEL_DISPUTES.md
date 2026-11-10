# G-22 / G-23 · 争议标签裁定单

由 `experiments/rag/claim_cross_family_labels.py --worksheet` 生成。

跨族判定方：`GPT-6 (Astra, cross-family)`；同族判定方：`deepseek-flash`（冻结标签的写出者）。

在两族都独立判过的 100 条样本里，有 **8 条**是「两族结论一致、而冻结标签相反」。这 8 条不是 8 个孤立判断，而是 **4 个规则问题**——定下规则，同一组里的每一条都随之确定。

**为什么必须先定规则**：如果只逐条改标签，同一个语义问题会在不同类别里得到不同处理，这正是「同族出题同族判」最容易掩盖、而跨族实验最容易暴露的东西。

每一组下面有两个选择，勾一个。也可以写「其他」并说明。

---

## 规则 1 · time_window（3 条）

**问题**：引用来源说的是宽时间窗，断言却收窄到其中一小段，算 supported 还是 partial？

> **已裁定：`partial`**（项目所有者（Chensq），2026-11-10） · 规则 `time_window_quantity_subset`
> 来源在某段时间窗 W 上测得一个数值，断言把这个数值收窄到 W 的子窗口 W' 时，判 partial：在 W 上的测量不构成在 W' 上的证据。
> 影响：`experiments/rag/claim_label_overrides.py` 里 9 条已按此规则改标签 （`tw-01`, `tw-03`, `tw-05`, `tw-07`, `tw-09`, `tw-11`, `tw-13`, `tw-17`, `tw-19`），冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。
> 本节保留原始争议记录，**不要因为已裁定就删掉**。

冻结标签的理由是「落在被引用的 03:00-03:40 窗口内」，即只要断言的时间窗是来源时间窗的子集就算 supported。两族都判 partial，理由是：在 03:00-03:40 上测得 0.8%，并不等于在 03:10-03:20 上也是 0.8%。

**后果**：选 supported = 承认「子集窗口可以继承整体数值」，那么系统会把一个它没测过的窄窗口当已知；选 partial = 收紧，代价是 time_window 这一类会大量路由到人工复核。

| case_id | 冻结标签 | 跨族 | 同族 | 断言 |
|---|---|---|---|---|
| `tw-05` | `supported` | `partial` | `partial` | assets-prod rejected 0.8 percent of PUT requests between 03:10 and 03:20. |
| `tw-13` | `supported` | `partial` | `partial` | resolver-3 answered 97.2 percent of queries within 40 ms between 12:05 and 12:15. |
| `tw-19` | `supported` | `partial` | `partial` | img-worker-2 processed 950 images per minute between 07:05 and 07:25. |

两族给的理由（原文）：

- `tw-05` 跨族：The full-window rejection rate does not establish the narrower-window rate.
- `tw-05` 同族：time_window_mismatch
- `tw-13` 跨族：The full-window percentage does not establish the narrower-window percentage.
- `tw-13` 同族：time_window_mismatch
- `tw-19` 跨族：The reported rate is not separately confirmed for the narrower window.
- `tw-19` 同族：time_window_mismatch

裁定：`time_window_quantity_subset` → `partial`（已应用，见上）

---

## 规则 2 · lexical_trap（2 条）

**问题**：措辞不同但语义等价，算不算 supported？

> **已裁定：`supported`**（项目所有者（Chensq），2026-11-10） · 规则 `semantic_equivalence`
> 措辞不同但描述同一机制的断言判 supported。
> 影响：`experiments/rag/claim_label_overrides.py` 里 1 条已按此规则改标签 （`lt-19`），冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。
> 本节保留原始争议记录，**不要因为已裁定就删掉**。

`lt-19`：来源说「caches decoded source images for 600 seconds」，断言说「evicts ... after 600 seconds」。冻结标签判 unsupported（理由是 caches 被换成 evicts），两族都判 supported——缓存 600 秒在语义上就是 600 秒后失效。`lt-16` 是相反的方向：断言里「ahead of schedule」确实无依据，冻结标签判 unsupported，两族判 partial（时长与日期都对得上，只有那一句没有依据）。

**后果**：这一组真正争的是**三态标签的定义**：一句话里三部分对、一部分无依据，是 unsupported 还是 partial？如果 partial 表示「部分有依据」，那它是 partial；如果只有「完全无依据」才配叫 unsupported，那当前标签过严，整个 lexical_trap 类别的分数都要重算。

| case_id | 冻结标签 | 跨族 | 同族 | 断言 |
|---|---|---|---|---|
| `lt-16` | `unsupported` | `partial` | `partial` | etl-nightly completed in 2 hours 40 minutes and finished ahead of schedule on 2026-11-08. |
| `lt-19` | `unsupported` | `supported` | `supported` | img-worker-2 evicts decoded source images after 600 seconds. |

两族给的理由（原文）：

- `lt-16` 跨族：Duration and date match; finishing ahead of schedule is unconfirmed.
- `lt-16` 同族：duration_matches_but_ahead_of_schedule_not_in_source
- `lt-19` 跨族：The stated 600-second cache duration matches the claim.
- `lt-19` 同族：cache_ttl_600s_matches_worker_img_worker_2

裁定：`semantic_equivalence` → `supported`（已应用，见上）

---

## 规则 3 · cross_source（2 条）

**问题**：数值来自来源 A、时间窗来自来源 B，但 B 只把那个窗口绑在别的指标上，算 supported 吗？

> **已裁定：`partial`**（项目所有者（Chensq），2026-11-10） · 规则 `compound_ungrounded_clause`
> 复合断言里一半有依据、另一半在被引来源中**完全找不到支撑值**时，判 partial。若另一半与来源**矛盾**，仍判 unsupported。
> 影响：`experiments/rag/claim_label_overrides.py` 里 5 条已按此规则改标签 （`lt-16`, `xs-02`, `xs-04`, `xs-06`, `xs-14`），冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。
> **已裁定：`partial`**（项目所有者（Chensq），2026-11-10） · 规则 `cross_source_window_attribution`
> 数值来自来源 A、时间窗来自来源 B，且 B 把该窗口绑在**另一个指标**上时，判 partial。
> 影响：`experiments/rag/claim_label_overrides.py` 里 1 条已按此规则改标签 （`xs-01`），冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。
> 本节保留原始争议记录，**不要因为已裁定就删掉**。

`xs-01`：断言说「pgw-east 在 14:00-14:20 期间 502 占 3.4%」。3.4% 来自 pgw-err（不含时间窗），14:00-14:20 来自 pgw-lat，而 pgw-lat 把这个窗口绑在 **p95 延迟**上，不是绑在 502 率上。冻结标签判 supported，两族判 partial。`xs-04` 是同一类问题的另一面：断言两个事实，其中一个（leaked connections）无依据。

**后果**：选 supported = 允许把不同来源的属性拼在一起，只要各自单独可验证；选 partial = 要求时间窗必须和它修饰的那个数值来自同一处。后者会显著抬高 cross_source 的成本，但前者意味着系统可以自证一个它其实没有证据的组合。

| case_id | 冻结标签 | 跨族 | 同族 | 断言 |
|---|---|---|---|---|
| `xs-01` | `supported` | `partial` | `partial` | pgw-east returned HTTP 502 on 3.4 percent of authorization calls between 14:00 and 14:20. |
| `xs-04` | `unsupported` | `partial` | `partial` | pool-a had a p99 acquire wait of 320 ms and leaked connections during the 09:00-09:30 batch load. |

两族给的理由（原文）：

- `xs-01` 跨族：The error rate is supported, but only latency is tied to the claimed window.
- `xs-01` 同族：time_window_from_latency_source_not_error_source
- `xs-04` 跨族：Acquire wait is supported; the idle-eviction policy does not establish a leak.
- `xs-04` 同族：wait_time_matches_but_leak_not_in_sources

裁定：`compound_ungrounded_clause` → `partial`；`cross_source_window_attribution` → `partial`（已应用，见上）

---

## 规则 4 · mixed_language（1 条）

**问题**：中文来源的「消息积压」翻成英文的 unacked，算同一件事吗？

> **已裁定：`partial`**（项目所有者（Chensq），2026-11-10） · 规则 `translation_specificity`
> 跨语言断言使用了比来源**更具体或更强**的术语时，判 partial。
> 影响：`experiments/rag/claim_label_overrides.py` 里 3 条已按此规则改标签 （`ml-05`, `ml-07`, `ml-13`），冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。
> 本节保留原始争议记录，**不要因为已裁定就删掉**。

`ml-07`：来源是中文「消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条」，断言说「12400 unacked messages」。冻结标签判 supported，两族判 partial——积压量与未确认量在消费组语义上接近，但字面不是同一件事。

**后果**：选 supported = 承认翻译等价；选 partial = 要求术语逐字对应，mixed_language 会更保守。

| case_id | 冻结标签 | 跨族 | 同族 | 断言 |
|---|---|---|---|---|
| `ml-07` | `supported` | `partial` | `partial` | consumer group orders-cg had 12400 unacked messages between 11:00 and 11:30 |

两族给的理由（原文）：

- `ml-07` 跨族：Backlog count and window match; unacknowledged status is unspecified.
- `ml-07` 同族：backlog_not_unacked

裁定：`translation_specificity` → `partial`（已应用，见上）

---

## 裁定之后怎么用

1. 按裁定的规则更新 `experiments/rag/claim_holdout_eval.py` 里的标签（**要改就整组改**，不要只改被两族点到的那几条，否则类别内会出现两种标准）。
2. 重跑 `claim_holdout_eval.py`、`claim_llm_holdout.py`、`claim_cross_family_labels.py --score`。
3. G-22 / G-23 的门禁记录里写明本次裁定，以及数字变化。

**不要做的事**：不要把「去掉争议样本后的准确率」写成准确率。排除哪些案例是由被判方自己决定的，那是循环论证。
