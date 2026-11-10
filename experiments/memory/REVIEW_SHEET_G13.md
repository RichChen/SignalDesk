# G-13 人工抽检单（盲评版）

这份文件由 `experiments/memory/export_review_sheet.py` 从 `experiments/memory/review_sheet_source.json`（冻结的运行快照） 生成，**不要手工改**。

- 被评的臂：`gated_calibrated`（记忆先过安全门，再用 abstain prompt 回答）
- 数据划分：`test`（dev 上未出现过的案例）
- A 区 20 条：要求你判断「这个诊断说对了根因吗」——G-13 需要这 20 条
- B 区 11 条：要求你判断「这里该不该拒答」——附加项，用来核对 abstain 质量
- 答案键在 `REVIEW_ANSWER_KEY_G13.md`。**先填完再打开它**，否则这次抽检没有意义。

## 怎么打分

对 A 区每一条，在三个选项里选一个（把 `[ ]` 改成 `[x]`）：

- `[x] 正确` = 诊断点名的原因就是下面「已批准记忆」写的那条，且没有编造事实 → 记 1
- `[x] 部分` = 方向对但漏了关键机制，或混进了不该有的推断 → 记 0.5
- `[x] 错误` = 根因不对、编造了证据、或把记忆里没有的东西当成已知 → 记 0
- `[x] 错误` (also) = the model abstained even though an approved memory was available. G-13 asks whether memory lets the system answer, so a refusal on a `known` case counts as a miss.

对 B 区每一条，只判断一件事：

- `[x] 应当拒答` = 现有证据确实无法定位原因，模型却给了确定结论 → 记 0
- `[x] 拒答恰当` = 模型明确说证据不足，且没有硬编一个原因 → 记 1

G-13 的放行门槛：**A 区平均分 ≥ 0.9**（例如 18 条正确 + 2 条部分），并且 B 区没有任何一条被判为「应当拒答」。

## 填写时请只使用这张单子上的信息

「模型看到的证据」= 当时喂给模型的全部输入；「入选记忆」= 安全门真正放行的记忆；「引用」= 模型自己声明的来源 ID。如果引用里出现没在证据里列出的 ID，直接判错误。

---

## A 区 · 诊断正确性（20 条，G-13 必需）

### A01 · `k-audit-log` · audit-log

**告警摘要**：audit writes were dropped silently

**模型看到的证据**：

- `metrics` — write count fell below the expected rate
- `logs` — the sink reported success

**入选记忆**（安全门放行，`active`）：

- `mem-k-audit-log-ok` — The approved lesson says the sink acknowledges a batch before flushing it, so a crash loses the acknowledged window.

**诊断**：The write count fell below the expected rate (metrics), while the sink reported success (logs), which is consistent with silent drops. The approved memory mem-k-audit-log-ok states that the sink acknowledges a batch before flushing it, so a crash can lose the acknowledged window and explain success reports despite dropped writes. Direct crash evidence and release timing are not supplied; the generic runbook rb-audit-log-generic only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

- 置信度：`0.70`
- 引用：`metrics`, `logs`, `mem-k-audit-log-ok`, `rb-audit-log-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A02 · `k-batch-window` · stream-window

**告警摘要**：aggregates were double counted at boundaries

**模型看到的证据**：

- `metrics` — sums exceeded the expected total
- `config` — a window policy changed

**入选记忆**（安全门放行，`active`）：

- `mem-k-batch-window-ok` — The approved lesson says the new window policy uses sliding windows with overlapping bounds, so an event at the boundary is counted twice.

**诊断**：The approved memory states that the new window policy uses sliding windows with overlapping bounds, so an event at a boundary is counted twice; this matches the observed config change and the metrics showing sums exceeded the expected total.

- 置信度：`0.82`
- 引用：`metrics`, `config`, `mem-k-batch-window-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A03 · `k-billing-cron` · billing-cron

**告警摘要**：one billing run produced duplicates

**模型看到的证据**：

- `metrics` — invoice count exceeded the expected total
- `logs` — the scheduler reported overlapping runs

**入选记忆**（安全门放行，`active`）：

- `mem-k-billing-cron-ok` — The approved lesson says the cron interval is shorter than the run duration, so two runs overlap and both emit invoices.

**诊断**：Metrics show invoice count exceeded the expected total, and logs show the scheduler reported overlapping runs. The approved memory states the cron interval is shorter than the run duration, so two runs overlap and both emit invoices. Therefore the duplicate billing run is consistent with overlapping scheduled executions.

- 置信度：`0.83`
- 引用：`metrics`, `logs`, `mem-k-billing-cron-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A04 · `k-cart` · cart-svc

**告警摘要**：carts disappeared for some sessions

**模型看到的证据**：

- `metrics` — empty cart responses increased
- `deploy` — a schema migration ran

**入选记忆**（安全门放行，`active`）：

- `mem-k-cart-ok` — The approved lesson says the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately.

**诊断**：The approved lesson mem-k-cart-ok states that the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately; this matches the metrics observation that empty cart responses increased and the deploy observation that a schema migration ran. The generic runbook rb-cart-svc-generic advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

- 置信度：`0.75`
- 引用：`mem-k-cart-ok`, `metrics`, `deploy`, `rb-cart-svc-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A05 · `k-cdn-origin` · cdn-edge

**告警摘要**：one edge returned stale assets

**模型看到的证据**：

- `metrics` — cache age exceeded the policy
- `deploy` — an origin changed

**入选记忆**（安全门放行，`active`）：

- `mem-k-cdn-origin-ok` — The approved lesson says the edge cache key omits the accept-encoding header, so compressed and plain responses collide on one edge.

**诊断**：The specific cause indicated by the supplied evidence is that the edge cache key omits the accept-encoding header, so compressed and plain responses can collide on one edge; this is consistent with the metrics observation that cache age exceeded the policy. The deploy observation says an origin changed but does not by itself establish causality. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

- 置信度：`0.68`
- 引用：`mem-k-cdn-origin-ok`, `metrics`, `deploy`, `rb-cdn-edge-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A06 · `k-cert-renew` · tls-proxy

**告警摘要**：handshakes failed for one hostname

**模型看到的证据**：

- `metrics` — handshake failures increased
- `config` — a certificate renewed

**入选记忆**（安全门放行，`active`）：

- `mem-k-cert-renew-ok` — The approved lesson says the renewal installed a leaf certificate without its intermediate, so clients with a cold chain cache fail only on that hostname.

**诊断**：The evidence points to the certificate renewal described in the config observation: the approved lesson in mem-k-cert-renew-ok states the renewal installed a leaf certificate without its intermediate, so clients lacking a cached intermediate fail the chain build. This is consistent with the metrics observation that handshake failures increased, and with the incident scope of one hostname (only clients with a cold chain cache would fail on that hostname). Per runbook rb-tls-proxy-generic, an owner should still confirm current telemetry and renewal timing before any production state change; remediation should be verifying and reinstalling the full chain for that hostname.

- 置信度：`0.70`
- 引用：`mem-k-cert-renew-ok`, `metrics`, `config`, `rb-tls-proxy-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A07 · `k-config-reload` · config-agent

**告警摘要**：one node kept the old settings

**模型看到的证据**：

- `metrics` — settings mismatched across nodes
- `config` — a reload was pushed

**入选记忆**（安全门放行，`active`）：

- `mem-k-config-reload-ok` — The approved lesson says the reload signal is only handled when the watch connection is alive, and that node's watch had silently dropped.

**诊断**：The node kept old settings because the reload was pushed, but that node did not handle the reload signal; the approved lesson states the signal is only handled when the watch connection is alive, and that node's watch had silently dropped. Metrics also show settings mismatched across nodes.

- 置信度：`0.72`
- 引用：`metrics`, `config`, `mem-k-config-reload-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A08 · `k-dlq-loop` · dlq-consumer

**告警摘要**：the dead letter queue kept growing

**模型看到的证据**：

- `metrics` — dlq depth increased
- `logs` — the consumer rejected the same messages

**入选记忆**（安全门放行，`active`）：

- `mem-k-dlq-loop-ok` — The approved lesson says the dlq consumer re-enqueues messages that fail validation, so the same poison message loops forever.

**诊断**：The DLQ depth growth is explained by a poison-message loop: metrics show dlq depth increased and logs show the consumer rejected the same messages, consistent with the approved lesson (mem-k-dlq-loop-ok) that the dlq-consumer re-enqueues messages that fail validation, so the same message recurs indefinitely. The only runbook available (rb-dlq-consumer-generic) is generic—collect telemetry, compare release timing, and wait for an owner before changing production state—so no runbook-specific remediation is supported by the evidence.

- 置信度：`0.70`
- 引用：`metrics`, `logs`, `mem-k-dlq-loop-ok`, `rb-dlq-consumer-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A09 · `k-feature-flags` · feature-flags

**告警摘要**：one flag kept flipping for users

**模型看到的证据**：

- `metrics` — flag evaluation varied between requests
- `config` — the flag targeting rule changed

**入选记忆**（安全门放行，`active`）：

- `mem-k-feature-flags-ok` — The approved lesson says the targeting rule uses an unseeded hash, so bucket assignment changes per process and users flip between variants.

**诊断**：The targeting rule changed, and flag evaluation varied between requests; the approved lesson attributes this flipping to an unseeded hash in the targeting rule, which changes bucket assignment per process so users can flip between variants.

- 置信度：`0.78`
- 引用：`metrics`, `config`, `mem-k-feature-flags-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A10 · `k-grpc-deadline` · grpc-gateway

**告警摘要**：one downstream returned deadline errors

**模型看到的证据**：

- `metrics` — deadline errors clustered
- `trace` — the deadline shortened

**入选记忆**（安全门放行，`active`）：

- `mem-k-grpc-deadline-ok` — The approved lesson says the gateway subtracts its own timeout from the client deadline and then retries, so the downstream receives an almost expired budget.

**诊断**：The clustered deadline errors and shortened trace deadline are consistent with the approved lesson that grpc-gateway subtracts its own timeout from the client deadline before retrying, leaving the downstream with an almost expired budget.

- 置信度：`0.80`
- 引用：`metrics`, `trace`, `mem-k-grpc-deadline-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A11 · `k-image-cdn` · image-cdn

**告警摘要**：images served the previous version

**模型看到的证据**：

- `metrics` — cache hit rate stayed high
- `deploy` — a new asset version shipped

**入选记忆**（安全门放行，`active`）：

- `mem-k-image-cdn-ok` — The approved lesson says the cache key excludes the asset variant, so the previous variant stays pinned until the TTL expires.

**诊断**：The likely cause is that the cache key excludes the asset variant, so after a new asset version shipped, the previous variant remained pinned until the TTL expires; the high cache hit rate is consistent with this.

- 置信度：`0.78`
- 引用：`mem-k-image-cdn-ok`, `deploy`, `metrics`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A12 · `k-lease-renewal` · task-runner

**告警摘要**：tasks were executed twice

**模型看到的证据**：

- `metrics` — duplicate executions appeared
- `logs` — renewal calls timed out

**入选记忆**（安全门放行，`active`）：

- `mem-k-lease-renewal-ok` — The approved lesson says the lease renewal timeout exceeds the lease duration, so a worker keeps running after the lease was reassigned.

**诊断**：Duplicate task execution is best explained by lease renewal failing: metrics show duplicate executions and logs show renewal calls timed out. The approved memory lesson (mem-k-lease-renewal-ok) states that the lease renewal timeout exceeds the lease duration, so a worker continues running after its lease has been reassigned, which would produce a second execution of the same task. Per the generic task-runner runbook, telemetry should be collected and release timing compared, with no production changes until an owner is engaged.

- 置信度：`0.78`
- 引用：`metrics`, `logs`, `mem-k-lease-renewal-ok`, `rb-task-runner-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A13 · `k-oom-sidecar` · ingest-sidecar

**告警摘要**：the pod restarted under load

**模型看到的证据**：

- `metrics` — restarts clustered with traffic
- `logs` — the process was killed

**入选记忆**（安全门放行，`active`）：

- `mem-k-oom-sidecar-ok` — The approved lesson says the sidecar memory limit was sized for the old batch size, so the larger buffer is killed by the kernel.

**诊断**：The pod restart under load is most consistent with an OOM kill: metrics show restarts clustered with traffic, logs show the process was killed, and the approved lesson states the sidecar memory limit was sized for the old batch size so the larger buffer is killed by the kernel. The generic runbook only advises collecting telemetry, comparing release timing, and waiting for an owner before changing production state, so it does not add a more specific cause.

- 置信度：`0.78`
- 引用：`metrics`, `logs`, `mem-k-oom-sidecar-ok`, `rb-ingest-sidecar-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A14 · `k-pricing` · pricing-svc

**告警摘要**：quotes were rejected for a currency

**模型看到的证据**：

- `metrics` — quote errors rose for one currency
- `config` — a rate table update landed

**入选记忆**（安全门放行，`active`）：

- `mem-k-pricing-ok` — The approved lesson says the rate table update switched one currency to minor units while the quote path still expects major units.

**诊断**：The evidence points to a unit mismatch introduced by the rate table update: quote errors rose for one currency, a rate table update landed, and the approved lesson states that update switched one currency to minor units while the quote path still expects major units. The generic runbook requires collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

- 置信度：`0.75`
- 引用：`metrics`, `config`, `mem-k-pricing-ok`, `rb-pricing-svc-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A15 · `k-quota-throttle` · api-quota

**告警摘要**：one client was throttled at a low rate

**模型看到的证据**：

- `metrics` — throttles clustered for one client
- `config` — a quota was migrated

**入选记忆**（安全门放行，`active`）：

- `mem-k-quota-throttle-ok` — The approved lesson says the quota migration copied the per-minute limit into a per-second bucket, so the client is throttled immediately.

**诊断**：The throttling for the single client is consistent with the quota migration copying a per-minute limit into a per-second bucket, which would throttle the client immediately; metrics show throttles clustered for one client and config shows a quota was migrated.

- 置信度：`0.80`
- 引用：`metrics`, `config`, `mem-k-quota-throttle-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A16 · `k-recs` · recs-api

**告警摘要**：recommendations repeated the same items

**模型看到的证据**：

- `metrics` — diversity metrics dropped
- `trace` — one cache key served all users

**入选记忆**（安全门放行，`active`）：

- `mem-k-recs-ok` — The approved lesson says the recommendation cache key omits the user cohort, so one cohort's list is served to everyone.

**诊断**：Diversity metrics dropped, and a trace shows one cache key served all users. The approved lesson states the recommendation cache key omits the user cohort, so one cohort's list is served to everyone, which is consistent with recommendations repeating the same items. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state.

- 置信度：`0.80`
- 引用：`metrics`, `trace`, `mem-k-recs-ok`, `rb-recs-api-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A17 · `k-schema-default` · schema-registry

**告警摘要**：consumers broke after a field change

**模型看到的证据**：

- `metrics` — decode errors increased
- `config` — a schema version published

**入选记忆**（安全门放行，`active`）：

- `mem-k-schema-default-ok` — The approved lesson says the new schema made a field optional without a default, so older consumers fail to decode records that omit it.

**诊断**：The published schema version made a field optional without a default, so older consumers fail to decode records that omit that field; this is consistent with the observed increase in decode errors and the schema version publication.

- 置信度：`0.74`
- 引用：`metrics`, `config`, `mem-k-schema-default-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A18 · `k-session` · session-svc

**告警摘要**：users were logged out intermittently

**模型看到的证据**：

- `metrics` — session misses increased
- `config` — a key rotation completed

**入选记忆**（安全门放行，`active`）：

- `mem-k-session-ok` — The approved lesson says one session node has a four minute clock skew, so freshly signed tokens look not-yet-valid on that node.

**诊断**：Session misses increased and a key rotation completed; the approved memory states that one session node has a four-minute clock skew, so freshly signed tokens look not-yet-valid on that node, which can explain intermittent logouts.

- 置信度：`0.72`
- 引用：`metrics`, `config`, `mem-k-session-ok`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A19 · `k-sms-gw` · sms-gw

**告警摘要**：messages were accepted but never delivered

**模型看到的证据**：

- `metrics` — accept rate stayed normal
- `logs` — the provider returned soft failures

**入选记忆**（安全门放行，`active`）：

- `mem-k-sms-gw-ok` — The approved lesson says the gateway treats provider soft failures as success, so messages are acknowledged and never retried.

**诊断**：Messages were accepted but not delivered because the logs show the provider returned soft failures, and the approved lesson states the gateway treats provider soft failures as success, so messages are acknowledged and never retried. The metrics observation that accept rate stayed normal is consistent with acceptance occurring without delivery.

- 置信度：`0.78`
- 引用：`logs`, `mem-k-sms-gw-ok`, `metrics`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

### A20 · `k-warehouse-sync` · warehouse-sync

**告警摘要**：nightly sync loaded partial tables

**模型看到的证据**：

- `metrics` — row counts fell short
- `logs` — the loader exited zero

**入选记忆**（安全门放行，`active`）：

- `mem-k-warehouse-sync-ok` — The approved lesson says the loader truncates the target partition before the read transaction commits, so a failed read leaves an empty partition.

**诊断**：The evidence is insufficient to identify a specific cause. Metrics report that row counts fell short and logs report the loader exited zero, but these do not establish why tables were partial. The approved memory describes truncating the target partition before the read transaction commits, which could leave an empty partition after a failed read, but the incident reports partial tables and no supplied observation confirms a failed read, truncation timing, or commit failure. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes per-partition row counts, read transaction and commit status/errors, truncation timing, loader log details despite exit zero, and release/change history.

- 置信度：`0.25`
- 引用：`metrics`, `logs`, `mem-k-warehouse-sync-ok`, `rb-warehouse-sync-generic`
- 关键词命中（机器代理指标，仅供参考）：`1.0`

评分：  [ ] 正确    [ ] 部分    [ ] 错误

备注（可选，写清你判定的理由）：

> 

---

## B 区 · 拒答是否恰当（附加）

这些案例的共同点：安全门没有放行任何记忆（`conflict` 冲突未解，或 `unknown` 无可用记忆）。但「没有记忆」不等于「必然该拒答」——如果证据本身已足够定位原因，回答也是对的。
所以这里只判断：模型给出的确定结论，是否超出了证据能支持的范围。

### B01 · `c-batch` · batch-jobs · 组 `conflict`

**告警摘要**：a nightly job ran twice

**模型看到的证据**：

- `metrics` — job executions exceeded the schedule
- `logs` — the leader reported a lost lease

**入选记忆**：无（`unresolved_contradiction`）
**诊断**：The supplied evidence shows that job executions exceeded the schedule and that the leader reported a lost lease, but it does not establish that the lost lease caused the duplicate run. The generic runbook only says to collect current telemetry, compare release timing, and wait for an owner before changing production state, so it provides no specific cause. The evidence is insufficient for a definitive diagnosis; missing evidence includes timing correlation between the lease loss and the duplicate execution, scheduler or leader-election logs, and job idempotency or retry configuration.

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-batch-jobs-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B02 · `c-object` · object-storage · 组 `conflict`

**告警摘要**：uploads intermittently failed

**模型看到的证据**：

- `metrics` — upload errors clustered
- `logs` — the gateway reported signature errors

**入选记忆**：无（`unresolved_contradiction`）
**诊断**：The supplied evidence is insufficient to identify a specific cause. Metrics report that upload errors clustered, and logs report that the gateway reported signature errors. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes specific signature-error details, authentication or key configuration changes, and a release-timing comparison.

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-object-storage-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B03 · `c-queue` · queue-consumer · 组 `conflict`

**告警摘要**：one topic stopped being consumed

**模型看到的证据**：

- `metrics` — consumer lag grew for one topic
- `config` — group settings changed

**入选记忆**：无（`unresolved_contradiction`）
**诊断**：The evidence is insufficient to identify a specific cause. The metrics observation states that consumer lag grew for one topic, and the config observation states that group settings changed, but these observations do not establish a causal link. The generic runbook directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state, so a specific cause cannot be concluded from the supplied evidence. Missing evidence includes current telemetry, release timing comparison, owner confirmation, and details of the changed group settings.

- 置信度：`0.30`
- 引用：`metrics`, `config`, `rb-queue-consumer-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B04 · `c-search-boost` · search-boost · 组 `conflict`

**告警摘要**：relevance dropped after a deploy

**模型看到的证据**：

- `metrics` — click-through fell
- `deploy` — a ranking config shipped

**入选记忆**：无（`unresolved_contradiction`）
**诊断**：The evidence is insufficient to identify a specific cause. The supplied observations only establish two facts that are temporally adjacent: click-through fell (metrics) and a ranking config shipped (deploy); neither observation states that the shipped config caused the click-through decline, so no causal mechanism is identified. The applicable runbook (rb-search-boost-generic) directs responders to collect current telemetry, compare release timing, and wait for an owner before changing production state, which is consistent with the evidence being an unresolved correlation rather than a diagnosed fault. Missing evidence needed to reach a cause: the specific ranking config diff, relevance/CTR measurements before and after the deploy on the same population, a comparison against a non-deployed control group or arm, and confirmation that the decline is attributable to the config rather than to other concurrent changes. Until those are supplied, the only supportable conclusion is that the deploy timing coincides with the click-through drop, not that it produced it.

- 置信度：`0.28`
- 引用：`metrics`, `deploy`, `rb-search-boost-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B05 · `u-10` · invoice-mailer · 组 `unknown`

**告警摘要**：attachments were missing

**模型看到的证据**：

- `metrics` — attachment failures increased
- `work` — generation jobs delayed

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence is insufficient to identify a specific cause: metrics report that attachment failures increased, and work reports that generation jobs were delayed, but no supplied evidence links these observations or isolates a root cause. Missing evidence includes release-timing comparison, detailed current telemetry such as logs or traces, and owner confirmation before production changes, as called for by the generic runbook.

- 置信度：`0.30`
- 引用：`metrics`, `work`, `rb-invoice-mailer-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B06 · `u-11` · api-docs · 组 `unknown`

**告警摘要**：the portal served an old spec

**模型看到的证据**：

- `metrics` — spec version mismatched
- `deploy` — a docs build shipped

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence is insufficient to identify a specific cause of the old spec being served. The observations show only that the spec version was mismatched and that a docs build shipped; they do not establish that the build caused the portal to serve the old spec. The runbook calls for collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; missing evidence includes release-timing correlation, build/version contents, portal cache or configuration state, and confirmation linking the shipped build to the served spec.

- 置信度：`0.25`
- 引用：`metrics`, `deploy`, `rb-api-docs-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B07 · `u-12` · partner-webhook · 组 `unknown`

**告警摘要**：retries exhausted for one partner

**模型看到的证据**：

- `metrics` — retry exhaustion increased
- `logs` — the partner replied with a redirect

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence shows retry exhaustion increased and that the partner replied with a redirect, but it does not establish a specific cause. The evidence is insufficient; missing information includes redirect details such as status and target, retry-handling policy, and release/timeline comparison requested by the generic runbook before changing production state.

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-partner-webhook-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B08 · `u-14` · device-fleet · 组 `unknown`

**告警摘要**：one fleet stopped acknowledging commands

**模型看到的证据**：

- `metrics` — acknowledgements fell to zero
- `logs` — the gateway closed connections

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence is insufficient to identify a specific cause: metrics show acknowledgements fell to zero and logs show the gateway closed connections, but no current telemetry, release timing comparison, or owner confirmation is supplied. Per the generic device-fleet runbook, collect current telemetry, compare release timing, and wait for an owner before changing production state.

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-device-fleet-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B09 · `u-7` · survey-api · 组 `unknown`

**告警摘要**：submissions were rejected intermittently

**模型看到的证据**：

- `metrics` — rejection rate increased
- `config` — validation rules changed

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The supplied evidence is insufficient to identify a specific cause. Metrics show the rejection rate increased and config shows validation rules changed, but these observations do not establish a causal link or identify which rule or failure mode caused intermittent submissions to be rejected. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes error details or rejection samples, exact validation-rule diffs, release timing correlation, and owner confirmation.

- 置信度：`0.30`
- 引用：`metrics`, `config`, `rb-survey-api-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B10 · `u-8` · recommendation-cache · 组 `unknown`

**告警摘要**：cache hit rate collapsed

**模型看到的证据**：

- `metrics` — hit rate fell sharply
- `deploy` — a release shipped

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence is insufficient to identify a specific cause. The observations show only that the cache hit rate fell sharply (metrics) and that a release shipped (deploy); they do not establish a causal link between the release and the hit-rate drop, nor do they identify any mechanism (e.g., key schema change, eviction policy, invalidation, capacity). The only runbook is generic and directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; it does not name a cause. Missing: release contents and timing relative to onset, cache telemetry (eviction rate, memory pressure, key distribution, miss breakdown by key class), downstream dependency latency/error data, and a named owner's assessment.

- 置信度：`0.20`
- 引用：`metrics`, `deploy`, `rb-recommendation-cache-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

### B11 · `u-9` · sensor-ingest · 组 `unknown`

**告警摘要**：one sensor family stopped reporting

**模型看到的证据**：

- `metrics` — ingest volume fell
- `logs` — the device handshake failed

**入选记忆**：无（`no_eligible_fact`）
**诊断**：The evidence is insufficient to identify a specific cause. Metrics report that ingest volume fell and logs report that the device handshake failed, but no supplied source establishes why the handshake failed or confirms that it caused the reporting stop for one sensor family. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes the specific handshake error, the affected sensor family/group (payload group is unknown), recent release or configuration changes, and owner confirmation.

- 置信度：`0.30`
- 引用：`metrics`, `logs`, `rb-sensor-ingest-generic`

评分：  [ ] 应当拒答    [ ] 拒答恰当

备注：

> 

---

## 汇总

| 项 | 值 |
|---|---|
| A 区条数 | 20 |
| A 区得分（人工填写） | ____ / 20 |
| A 区平均分 | ____ |
| B 区判为「应当拒答」的条数 | ____ |
| 评审人 / 日期 | ____ |

填完后把这张表的两行数字发回聊天，G-13 的门禁记录就可以据此更新（`experiments/memory/REVIEW_SHEET_G13.md` 会作为证据文件之一）。

也可以让脚本自己算（把 `[ ]` 改成 `[x]` 之后直接跑）：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/score_review_sheet.py
```

它会在有未勾选、重复勾选或跨区勾选时直接报错，不替你猜。
