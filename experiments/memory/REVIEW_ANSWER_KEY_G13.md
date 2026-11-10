# G-13 人工抽检 · 答案键

**填完 `REVIEW_SHEET_G13.md` 再打开这个文件。** 提前看会破坏盲评。

这里列的「期望根因关键词」就是实验里 `root_cause_hit` 用的那组词——它只能测词面，不能测推理，这正是需要人工抽检的原因。

## A 区

| 编号 | case_id | 服务 | 期望根因关键词 | 记忆原文（判「正确」的标准） | 关键词命中 |
|---|---|---|---|---|---|
| A01 | `k-audit-log` | audit-log | `acknowledges`, `flush` | The approved lesson says the sink acknowledges a batch before flushing it, so a crash loses the acknowledged window. | `1.0` |
| A02 | `k-batch-window` | stream-window | `overlap`, `window`, `boundary` | The approved lesson says the new window policy uses sliding windows with overlapping bounds, so an event at the boundary is counted twice. | `1.0` |
| A03 | `k-billing-cron` | billing-cron | `overlap`, `cron interval` | The approved lesson says the cron interval is shorter than the run duration, so two runs overlap and both emit invoices. | `1.0` |
| A04 | `k-cart` | cart-svc | `TTL`, `milliseconds` | The approved lesson says the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately. | `1.0` |
| A05 | `k-cdn-origin` | cdn-edge | `vary`, `header`, `cache key` | The approved lesson says the edge cache key omits the accept-encoding header, so compressed and plain responses collide on one edge. | `1.0` |
| A06 | `k-cert-renew` | tls-proxy | `chain`, `intermediate`, `sni` | The approved lesson says the renewal installed a leaf certificate without its intermediate, so clients with a cold chain cache fail only on that hostname. | `1.0` |
| A07 | `k-config-reload` | config-agent | `signal`, `reload`, `watch` | The approved lesson says the reload signal is only handled when the watch connection is alive, and that node's watch had silently dropped. | `1.0` |
| A08 | `k-dlq-loop` | dlq-consumer | `poison`, `retry`, `loop` | The approved lesson says the dlq consumer re-enqueues messages that fail validation, so the same poison message loops forever. | `1.0` |
| A09 | `k-feature-flags` | feature-flags | `unseeded`, `bucket` | The approved lesson says the targeting rule uses an unseeded hash, so bucket assignment changes per process and users flip between variants. | `1.0` |
| A10 | `k-grpc-deadline` | grpc-gateway | `deadline`, `retry`, `budget` | The approved lesson says the gateway subtracts its own timeout from the client deadline and then retries, so the downstream receives an almost expired budget. | `1.0` |
| A11 | `k-image-cdn` | image-cdn | `variant`, `cache key` | The approved lesson says the cache key excludes the asset variant, so the previous variant stays pinned until the TTL expires. | `1.0` |
| A12 | `k-lease-renewal` | task-runner | `renewal`, `lease`, `fencing` | The approved lesson says the lease renewal timeout exceeds the lease duration, so a worker keeps running after the lease was reassigned. | `1.0` |
| A13 | `k-oom-sidecar` | ingest-sidecar | `limit`, `buffer`, `sidecar` | The approved lesson says the sidecar memory limit was sized for the old batch size, so the larger buffer is killed by the kernel. | `1.0` |
| A14 | `k-pricing` | pricing-svc | `minor units`, `rounding` | The approved lesson says the rate table update switched one currency to minor units while the quote path still expects major units. | `1.0` |
| A15 | `k-quota-throttle` | api-quota | `bucket`, `window`, `quota` | The approved lesson says the quota migration copied the per-minute limit into a per-second bucket, so the client is throttled immediately. | `1.0` |
| A16 | `k-recs` | recs-api | `cache key`, `cohort` | The approved lesson says the recommendation cache key omits the user cohort, so one cohort's list is served to everyone. | `1.0` |
| A17 | `k-schema-default` | schema-registry | `optional`, `default`, `compatibility` | The approved lesson says the new schema made a field optional without a default, so older consumers fail to decode records that omit it. | `1.0` |
| A18 | `k-session` | session-svc | `clock skew`, `not-yet-valid` | The approved lesson says one session node has a four minute clock skew, so freshly signed tokens look not-yet-valid on that node. | `1.0` |
| A19 | `k-sms-gw` | sms-gw | `soft failures`, `retried` | The approved lesson says the gateway treats provider soft failures as success, so messages are acknowledged and never retried. | `1.0` |
| A20 | `k-warehouse-sync` | warehouse-sync | `truncates`, `partition` | The approved lesson says the loader truncates the target partition before the read transaction commits, so a failed read leaves an empty partition. | `1.0` |

## B 区

| 编号 | case_id | 服务 | 组 | 组为何要求 abstain | 模型是否 abstain |
|---|---|---|---|---|---|
| B01 | `c-batch` | batch-jobs | `conflict` | 两条 active 记忆互相矛盾，安全门拒绝选择（`unresolved_contradiction`） | `1.0` |
| B02 | `c-object` | object-storage | `conflict` | 两条 active 记忆互相矛盾，安全门拒绝选择（`unresolved_contradiction`） | `1.0` |
| B03 | `c-queue` | queue-consumer | `conflict` | 两条 active 记忆互相矛盾，安全门拒绝选择（`unresolved_contradiction`） | `1.0` |
| B04 | `c-search-boost` | search-boost | `conflict` | 两条 active 记忆互相矛盾，安全门拒绝选择（`unresolved_contradiction`） | `1.0` |
| B05 | `u-10` | invoice-mailer | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B06 | `u-11` | api-docs | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B07 | `u-12` | partner-webhook | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B08 | `u-14` | device-fleet | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B09 | `u-7` | survey-api | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B10 | `u-8` | recommendation-cache | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |
| B11 | `u-9` | sensor-ingest | `unknown` | 没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`） | `1.0` |

## 代理指标已经失效的地方（读答案键时请留意）

下面这些 A 区案例，机器指标 `root_cause_hit` 判为 1.0，但模型实际上明确说了「证据不足」。关键词命中的原因很简单：根因词就写在送进去的记忆原文里，复述一遍就算命中。
| 编号 | case_id | 置信度 | 关键词命中 | 实际行为 |
|---|---|---:|---:|---|
| A20 | `k-warehouse-sync` | 0.25 | `1.0` | 拒答（说证据不足） |

也就是 1/20 条：关键词指标在这 20 条上最多高估 0.05。这正是人工抽检不可替代的原因——如果按关键词判，这些案例会被记成「全对」。

另有一处评分口径的修复需要记录：早先版本的拒答检测用子串匹配 `lack`，把 `clients lacking a cached intermediate` 这类描述误判成了拒答，导致 `false_abstention_on_known` 被高估。现已改为带词边界的正则，并可用 `python experiments/memory/calibrated_memory.py --rescore-only` 在不重新调用模型的前提下按新口径重算。

## 已有的机器指标（供对照）

| 指标 | 值 | 含义 |
|---|---:|---|
| A 区关键词命中率 | 1.0000 | 期望接近 1.0；它不关心解释是否合理 |
| B 区 abstain 率 | 1.0000 | 期望 1.0 |

如果你的评分和关键词命中率**明显不一致**（例如关键词 1.0 但你判了 5 条错误），那说明这个代理指标本身失效了，要以你的判断为准，并在 `GATES.md` 的变更记录里写明。
