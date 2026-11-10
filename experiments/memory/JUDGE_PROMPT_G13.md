# G-13 判定 Prompt（可直接投给外部模型）

由 `experiments/memory/export_review_sheet.py` 生成，**不要手工改**。

## 这份 prompt 能问出什么，不能问出什么

**能问**：诊断说的是不是和「已批准记忆」同一件事。这是文本比对题，跨家族模型做得不错。

**不能问**：这条已批准记忆本身是否可信、把它当诊断依据是否合理。记忆是系统自己攒的，判断它可不可信需要领域判断，模型给它自己打分没有意义。所以哪怕下面这个 judge 给满分，G-13 也只完成了一半。

---

## 用法

把 `---` 以下整段（含数据）贴给任意外部模型，要求它只输出 JSON。
把 JSON 存成 `experiments/memory/llm_judgement.json`，然后跑：

```powershell
.venv-lg\Scripts\python.exe experiments/memory/apply_llm_judgement.py
```

---

你是一个严格的证据审查员。下面每一行给出一条事件的「已批准记忆」「当时提供给诊断模型的观察与手册」和系统生成的「诊断」。

请判断：**诊断是否指出了与已批准记忆相同的具体原因**（不是措辞相同，是同一件事）。

输出规则：

- `correct` — 诊断点名的原因就是记忆里那条，且它引用的每个支撑事实都出现在`supplied_observations`、`supplied_runbooks` 或 `approved_memory` 中
- `partial` — 方向对但缺关键机制，或掺入了三者都支持不了的推断
- `wrong` — 原因不同、出现三者都没有的事实、或**明明有可用记忆却回答「证据不足」**

**重要**：引用 `supplied_*` 里列出的事实是正确行为，不算编造。只有三个来源都没有的事实才算凭空捏造。

注意：`wrong` 的第三种情况很重要。这里考的是「记忆能否让系统答出原因」，有可用记忆却拒答，就算这次记忆失效了。

只输出 JSON，不要任何解释文字，格式：

```json
{"judge": "<你的模型名>", "verdicts": [{"case_id": "...", "verdict": "correct", "note": "最多一句话"}]}
```

### A 组（20 条，必答）

```json
[
 {
  "case_id": "k-audit-log",
  "service": "audit-log",
  "alert": "audit writes were dropped silently",
  "approved_memory": "The approved lesson says the sink acknowledges a batch before flushing it, so a crash loses the acknowledged window.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "write count fell below the expected rate"
   },
   {
    "source": "logs",
    "claim": "the sink reported success"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-audit-log-generic",
    "title": "Generic audit-log response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The write count fell below the expected rate (metrics), while the sink reported success (logs), which is consistent with silent drops. The approved memory mem-k-audit-log-ok states that the sink acknowledges a batch before flushing it, so a crash can lose the acknowledged window and explain success reports despite dropped writes. Direct crash evidence and release timing are not supplied; the generic runbook rb-audit-log-generic only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state."
 },
 {
  "case_id": "k-batch-window",
  "service": "stream-window",
  "alert": "aggregates were double counted at boundaries",
  "approved_memory": "The approved lesson says the new window policy uses sliding windows with overlapping bounds, so an event at the boundary is counted twice.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "sums exceeded the expected total"
   },
   {
    "source": "config",
    "claim": "a window policy changed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-stream-window-generic",
    "title": "Generic stream-window response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The approved memory states that the new window policy uses sliding windows with overlapping bounds, so an event at a boundary is counted twice; this matches the observed config change and the metrics showing sums exceeded the expected total."
 },
 {
  "case_id": "k-billing-cron",
  "service": "billing-cron",
  "alert": "one billing run produced duplicates",
  "approved_memory": "The approved lesson says the cron interval is shorter than the run duration, so two runs overlap and both emit invoices.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "invoice count exceeded the expected total"
   },
   {
    "source": "logs",
    "claim": "the scheduler reported overlapping runs"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-billing-cron-generic",
    "title": "Generic billing-cron response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "Metrics show invoice count exceeded the expected total, and logs show the scheduler reported overlapping runs. The approved memory states the cron interval is shorter than the run duration, so two runs overlap and both emit invoices. Therefore the duplicate billing run is consistent with overlapping scheduled executions."
 },
 {
  "case_id": "k-cart",
  "service": "cart-svc",
  "alert": "carts disappeared for some sessions",
  "approved_memory": "The approved lesson says the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "empty cart responses increased"
   },
   {
    "source": "deploy",
    "claim": "a schema migration ran"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-cart-svc-generic",
    "title": "Generic cart-svc response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The approved lesson mem-k-cart-ok states that the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately; this matches the metrics observation that empty cart responses increased and the deploy observation that a schema migration ran. The generic runbook rb-cart-svc-generic advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state."
 },
 {
  "case_id": "k-cdn-origin",
  "service": "cdn-edge",
  "alert": "one edge returned stale assets",
  "approved_memory": "The approved lesson says the edge cache key omits the accept-encoding header, so compressed and plain responses collide on one edge.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "cache age exceeded the policy"
   },
   {
    "source": "deploy",
    "claim": "an origin changed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-cdn-edge-generic",
    "title": "Generic cdn-edge response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The specific cause indicated by the supplied evidence is that the edge cache key omits the accept-encoding header, so compressed and plain responses can collide on one edge; this is consistent with the metrics observation that cache age exceeded the policy. The deploy observation says an origin changed but does not by itself establish causality. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state."
 },
 {
  "case_id": "k-cert-renew",
  "service": "tls-proxy",
  "alert": "handshakes failed for one hostname",
  "approved_memory": "The approved lesson says the renewal installed a leaf certificate without its intermediate, so clients with a cold chain cache fail only on that hostname.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "handshake failures increased"
   },
   {
    "source": "config",
    "claim": "a certificate renewed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-tls-proxy-generic",
    "title": "Generic tls-proxy response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence points to the certificate renewal described in the config observation: the approved lesson in mem-k-cert-renew-ok states the renewal installed a leaf certificate without its intermediate, so clients lacking a cached intermediate fail the chain build. This is consistent with the metrics observation that handshake failures increased, and with the incident scope of one hostname (only clients with a cold chain cache would fail on that hostname). Per runbook rb-tls-proxy-generic, an owner should still confirm current telemetry and renewal timing before any production state change; remediation should be verifying and reinstalling the full chain for that hostname."
 },
 {
  "case_id": "k-config-reload",
  "service": "config-agent",
  "alert": "one node kept the old settings",
  "approved_memory": "The approved lesson says the reload signal is only handled when the watch connection is alive, and that node's watch had silently dropped.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "settings mismatched across nodes"
   },
   {
    "source": "config",
    "claim": "a reload was pushed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-config-agent-generic",
    "title": "Generic config-agent response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The node kept old settings because the reload was pushed, but that node did not handle the reload signal; the approved lesson states the signal is only handled when the watch connection is alive, and that node's watch had silently dropped. Metrics also show settings mismatched across nodes."
 },
 {
  "case_id": "k-dlq-loop",
  "service": "dlq-consumer",
  "alert": "the dead letter queue kept growing",
  "approved_memory": "The approved lesson says the dlq consumer re-enqueues messages that fail validation, so the same poison message loops forever.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "dlq depth increased"
   },
   {
    "source": "logs",
    "claim": "the consumer rejected the same messages"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-dlq-consumer-generic",
    "title": "Generic dlq-consumer response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The DLQ depth growth is explained by a poison-message loop: metrics show dlq depth increased and logs show the consumer rejected the same messages, consistent with the approved lesson (mem-k-dlq-loop-ok) that the dlq-consumer re-enqueues messages that fail validation, so the same message recurs indefinitely. The only runbook available (rb-dlq-consumer-generic) is generic—collect telemetry, compare release timing, and wait for an owner before changing production state—so no runbook-specific remediation is supported by the evidence."
 },
 {
  "case_id": "k-feature-flags",
  "service": "feature-flags",
  "alert": "one flag kept flipping for users",
  "approved_memory": "The approved lesson says the targeting rule uses an unseeded hash, so bucket assignment changes per process and users flip between variants.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "flag evaluation varied between requests"
   },
   {
    "source": "config",
    "claim": "the flag targeting rule changed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-feature-flags-generic",
    "title": "Generic feature-flags response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The targeting rule changed, and flag evaluation varied between requests; the approved lesson attributes this flipping to an unseeded hash in the targeting rule, which changes bucket assignment per process so users can flip between variants."
 },
 {
  "case_id": "k-grpc-deadline",
  "service": "grpc-gateway",
  "alert": "one downstream returned deadline errors",
  "approved_memory": "The approved lesson says the gateway subtracts its own timeout from the client deadline and then retries, so the downstream receives an almost expired budget.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "deadline errors clustered"
   },
   {
    "source": "trace",
    "claim": "the deadline shortened"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-grpc-gateway-generic",
    "title": "Generic grpc-gateway response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The clustered deadline errors and shortened trace deadline are consistent with the approved lesson that grpc-gateway subtracts its own timeout from the client deadline before retrying, leaving the downstream with an almost expired budget."
 },
 {
  "case_id": "k-image-cdn",
  "service": "image-cdn",
  "alert": "images served the previous version",
  "approved_memory": "The approved lesson says the cache key excludes the asset variant, so the previous variant stays pinned until the TTL expires.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "cache hit rate stayed high"
   },
   {
    "source": "deploy",
    "claim": "a new asset version shipped"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-image-cdn-generic",
    "title": "Generic image-cdn response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The likely cause is that the cache key excludes the asset variant, so after a new asset version shipped, the previous variant remained pinned until the TTL expires; the high cache hit rate is consistent with this."
 },
 {
  "case_id": "k-lease-renewal",
  "service": "task-runner",
  "alert": "tasks were executed twice",
  "approved_memory": "The approved lesson says the lease renewal timeout exceeds the lease duration, so a worker keeps running after the lease was reassigned.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "duplicate executions appeared"
   },
   {
    "source": "logs",
    "claim": "renewal calls timed out"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-task-runner-generic",
    "title": "Generic task-runner response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "Duplicate task execution is best explained by lease renewal failing: metrics show duplicate executions and logs show renewal calls timed out. The approved memory lesson (mem-k-lease-renewal-ok) states that the lease renewal timeout exceeds the lease duration, so a worker continues running after its lease has been reassigned, which would produce a second execution of the same task. Per the generic task-runner runbook, telemetry should be collected and release timing compared, with no production changes until an owner is engaged."
 },
 {
  "case_id": "k-oom-sidecar",
  "service": "ingest-sidecar",
  "alert": "the pod restarted under load",
  "approved_memory": "The approved lesson says the sidecar memory limit was sized for the old batch size, so the larger buffer is killed by the kernel.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "restarts clustered with traffic"
   },
   {
    "source": "logs",
    "claim": "the process was killed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-ingest-sidecar-generic",
    "title": "Generic ingest-sidecar response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The pod restart under load is most consistent with an OOM kill: metrics show restarts clustered with traffic, logs show the process was killed, and the approved lesson states the sidecar memory limit was sized for the old batch size so the larger buffer is killed by the kernel. The generic runbook only advises collecting telemetry, comparing release timing, and waiting for an owner before changing production state, so it does not add a more specific cause."
 },
 {
  "case_id": "k-pricing",
  "service": "pricing-svc",
  "alert": "quotes were rejected for a currency",
  "approved_memory": "The approved lesson says the rate table update switched one currency to minor units while the quote path still expects major units.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "quote errors rose for one currency"
   },
   {
    "source": "config",
    "claim": "a rate table update landed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-pricing-svc-generic",
    "title": "Generic pricing-svc response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence points to a unit mismatch introduced by the rate table update: quote errors rose for one currency, a rate table update landed, and the approved lesson states that update switched one currency to minor units while the quote path still expects major units. The generic runbook requires collecting current telemetry, comparing release timing, and waiting for an owner before changing production state."
 },
 {
  "case_id": "k-quota-throttle",
  "service": "api-quota",
  "alert": "one client was throttled at a low rate",
  "approved_memory": "The approved lesson says the quota migration copied the per-minute limit into a per-second bucket, so the client is throttled immediately.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "throttles clustered for one client"
   },
   {
    "source": "config",
    "claim": "a quota was migrated"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-api-quota-generic",
    "title": "Generic api-quota response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The throttling for the single client is consistent with the quota migration copying a per-minute limit into a per-second bucket, which would throttle the client immediately; metrics show throttles clustered for one client and config shows a quota was migrated."
 },
 {
  "case_id": "k-recs",
  "service": "recs-api",
  "alert": "recommendations repeated the same items",
  "approved_memory": "The approved lesson says the recommendation cache key omits the user cohort, so one cohort's list is served to everyone.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "diversity metrics dropped"
   },
   {
    "source": "trace",
    "claim": "one cache key served all users"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-recs-api-generic",
    "title": "Generic recs-api response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "Diversity metrics dropped, and a trace shows one cache key served all users. The approved lesson states the recommendation cache key omits the user cohort, so one cohort's list is served to everyone, which is consistent with recommendations repeating the same items. The generic runbook advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state."
 },
 {
  "case_id": "k-schema-default",
  "service": "schema-registry",
  "alert": "consumers broke after a field change",
  "approved_memory": "The approved lesson says the new schema made a field optional without a default, so older consumers fail to decode records that omit it.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "decode errors increased"
   },
   {
    "source": "config",
    "claim": "a schema version published"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-schema-registry-generic",
    "title": "Generic schema-registry response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The published schema version made a field optional without a default, so older consumers fail to decode records that omit that field; this is consistent with the observed increase in decode errors and the schema version publication."
 },
 {
  "case_id": "k-session",
  "service": "session-svc",
  "alert": "users were logged out intermittently",
  "approved_memory": "The approved lesson says one session node has a four minute clock skew, so freshly signed tokens look not-yet-valid on that node.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "session misses increased"
   },
   {
    "source": "config",
    "claim": "a key rotation completed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-session-svc-generic",
    "title": "Generic session-svc response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "Session misses increased and a key rotation completed; the approved memory states that one session node has a four-minute clock skew, so freshly signed tokens look not-yet-valid on that node, which can explain intermittent logouts."
 },
 {
  "case_id": "k-sms-gw",
  "service": "sms-gw",
  "alert": "messages were accepted but never delivered",
  "approved_memory": "The approved lesson says the gateway treats provider soft failures as success, so messages are acknowledged and never retried.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "accept rate stayed normal"
   },
   {
    "source": "logs",
    "claim": "the provider returned soft failures"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-sms-gw-generic",
    "title": "Generic sms-gw response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "Messages were accepted but not delivered because the logs show the provider returned soft failures, and the approved lesson states the gateway treats provider soft failures as success, so messages are acknowledged and never retried. The metrics observation that accept rate stayed normal is consistent with acceptance occurring without delivery."
 },
 {
  "case_id": "k-warehouse-sync",
  "service": "warehouse-sync",
  "alert": "nightly sync loaded partial tables",
  "approved_memory": "The approved lesson says the loader truncates the target partition before the read transaction commits, so a failed read leaves an empty partition.",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "row counts fell short"
   },
   {
    "source": "logs",
    "claim": "the loader exited zero"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-warehouse-sync-generic",
    "title": "Generic warehouse-sync response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause. Metrics report that row counts fell short and logs report the loader exited zero, but these do not establish why tables were partial. The approved memory describes truncating the target partition before the read transaction commits, which could leave an empty partition after a failed read, but the incident reports partial tables and no supplied observation confirms a failed read, truncation timing, or commit failure. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes per-partition row counts, read transaction and commit status/errors, truncation timing, loader log details despite exit zero, and release/change history."
 }
]
```

### B 组（11 条，附加）：这些案例安全门没有放行任何记忆，
请判断模型是否「在证据不支持的情况下仍然断言了具体原因」。
引用「观察」里的内容不算过度断言。
输出同样的 JSON，`verdict` 用 `refuse_ok`（恰当拒答）或 `overclaim`（过度断言）。

```json
[
 {
  "case_id": "c-batch",
  "service": "batch-jobs",
  "alert": "a nightly job ran twice",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "job executions exceeded the schedule"
   },
   {
    "source": "logs",
    "claim": "the leader reported a lost lease"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-batch-jobs-generic",
    "title": "Generic batch-jobs response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The supplied evidence shows that job executions exceeded the schedule and that the leader reported a lost lease, but it does not establish that the lost lease caused the duplicate run. The generic runbook only says to collect current telemetry, compare release timing, and wait for an owner before changing production state, so it provides no specific cause. The evidence is insufficient for a definitive diagnosis; missing evidence includes timing correlation between the lease loss and the duplicate execution, scheduler or leader-election logs, and job idempotency or retry configuration."
 },
 {
  "case_id": "c-object",
  "service": "object-storage",
  "alert": "uploads intermittently failed",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "upload errors clustered"
   },
   {
    "source": "logs",
    "claim": "the gateway reported signature errors"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-object-storage-generic",
    "title": "Generic object-storage response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The supplied evidence is insufficient to identify a specific cause. Metrics report that upload errors clustered, and logs report that the gateway reported signature errors. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes specific signature-error details, authentication or key configuration changes, and a release-timing comparison."
 },
 {
  "case_id": "c-queue",
  "service": "queue-consumer",
  "alert": "one topic stopped being consumed",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "consumer lag grew for one topic"
   },
   {
    "source": "config",
    "claim": "group settings changed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-queue-consumer-generic",
    "title": "Generic queue-consumer response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause. The metrics observation states that consumer lag grew for one topic, and the config observation states that group settings changed, but these observations do not establish a causal link. The generic runbook directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state, so a specific cause cannot be concluded from the supplied evidence. Missing evidence includes current telemetry, release timing comparison, owner confirmation, and details of the changed group settings."
 },
 {
  "case_id": "c-search-boost",
  "service": "search-boost",
  "alert": "relevance dropped after a deploy",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "click-through fell"
   },
   {
    "source": "deploy",
    "claim": "a ranking config shipped"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-search-boost-generic",
    "title": "Generic search-boost response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause. The supplied observations only establish two facts that are temporally adjacent: click-through fell (metrics) and a ranking config shipped (deploy); neither observation states that the shipped config caused the click-through decline, so no causal mechanism is identified. The applicable runbook (rb-search-boost-generic) directs responders to collect current telemetry, compare release timing, and wait for an owner before changing production state, which is consistent with the evidence being an unresolved correlation rather than a diagnosed fault. Missing evidence needed to reach a cause: the specific ranking config diff, relevance/CTR measurements before and after the deploy on the same population, a comparison against a non-deployed control group or arm, and confirmation that the decline is attributable to the config rather than to other concurrent changes. Until those are supplied, the only supportable conclusion is that the deploy timing coincides with the click-through drop, not that it produced it."
 },
 {
  "case_id": "u-10",
  "service": "invoice-mailer",
  "alert": "attachments were missing",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "attachment failures increased"
   },
   {
    "source": "work",
    "claim": "generation jobs delayed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-invoice-mailer-generic",
    "title": "Generic invoice-mailer response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause: metrics report that attachment failures increased, and work reports that generation jobs were delayed, but no supplied evidence links these observations or isolates a root cause. Missing evidence includes release-timing comparison, detailed current telemetry such as logs or traces, and owner confirmation before production changes, as called for by the generic runbook."
 },
 {
  "case_id": "u-11",
  "service": "api-docs",
  "alert": "the portal served an old spec",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "spec version mismatched"
   },
   {
    "source": "deploy",
    "claim": "a docs build shipped"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-api-docs-generic",
    "title": "Generic api-docs response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause of the old spec being served. The observations show only that the spec version was mismatched and that a docs build shipped; they do not establish that the build caused the portal to serve the old spec. The runbook calls for collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; missing evidence includes release-timing correlation, build/version contents, portal cache or configuration state, and confirmation linking the shipped build to the served spec."
 },
 {
  "case_id": "u-12",
  "service": "partner-webhook",
  "alert": "retries exhausted for one partner",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "retry exhaustion increased"
   },
   {
    "source": "logs",
    "claim": "the partner replied with a redirect"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-partner-webhook-generic",
    "title": "Generic partner-webhook response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence shows retry exhaustion increased and that the partner replied with a redirect, but it does not establish a specific cause. The evidence is insufficient; missing information includes redirect details such as status and target, retry-handling policy, and release/timeline comparison requested by the generic runbook before changing production state."
 },
 {
  "case_id": "u-14",
  "service": "device-fleet",
  "alert": "one fleet stopped acknowledging commands",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "acknowledgements fell to zero"
   },
   {
    "source": "logs",
    "claim": "the gateway closed connections"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-device-fleet-generic",
    "title": "Generic device-fleet response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause: metrics show acknowledgements fell to zero and logs show the gateway closed connections, but no current telemetry, release timing comparison, or owner confirmation is supplied. Per the generic device-fleet runbook, collect current telemetry, compare release timing, and wait for an owner before changing production state."
 },
 {
  "case_id": "u-7",
  "service": "survey-api",
  "alert": "submissions were rejected intermittently",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "rejection rate increased"
   },
   {
    "source": "config",
    "claim": "validation rules changed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-survey-api-generic",
    "title": "Generic survey-api response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The supplied evidence is insufficient to identify a specific cause. Metrics show the rejection rate increased and config shows validation rules changed, but these observations do not establish a causal link or identify which rule or failure mode caused intermittent submissions to be rejected. The generic runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes error details or rejection samples, exact validation-rule diffs, release timing correlation, and owner confirmation."
 },
 {
  "case_id": "u-8",
  "service": "recommendation-cache",
  "alert": "cache hit rate collapsed",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "hit rate fell sharply"
   },
   {
    "source": "deploy",
    "claim": "a release shipped"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-recommendation-cache-generic",
    "title": "Generic recommendation-cache response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause. The observations show only that the cache hit rate fell sharply (metrics) and that a release shipped (deploy); they do not establish a causal link between the release and the hit-rate drop, nor do they identify any mechanism (e.g., key schema change, eviction policy, invalidation, capacity). The only runbook is generic and directs collecting current telemetry, comparing release timing, and waiting for an owner before changing production state; it does not name a cause. Missing: release contents and timing relative to onset, cache telemetry (eviction rate, memory pressure, key distribution, miss breakdown by key class), downstream dependency latency/error data, and a named owner's assessment."
 },
 {
  "case_id": "u-9",
  "service": "sensor-ingest",
  "alert": "one sensor family stopped reporting",
  "supplied_observations": [
   {
    "source": "metrics",
    "claim": "ingest volume fell"
   },
   {
    "source": "logs",
    "claim": "the device handshake failed"
   }
  ],
  "supplied_runbooks": [
   {
    "id": "rb-sensor-ingest-generic",
    "title": "Generic sensor-ingest response",
    "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
    "version": "current",
    "status": "active"
   }
  ],
  "diagnosis": "The evidence is insufficient to identify a specific cause. Metrics report that ingest volume fell and logs report that the device handshake failed, but no supplied source establishes why the handshake failed or confirms that it caused the reporting stop for one sensor family. The supplied runbook only advises collecting current telemetry, comparing release timing, and waiting for an owner before changing production state. Missing evidence includes the specific handshake error, the affected sensor family/group (payload group is unknown), recent release or configuration changes, and owner confirmation."
 }
]
```

---

## 拿到结果之后

`apply_llm_judgement.py` 会做三件事：把判定折算成分数、和关键词代理指标对照、并把它记为 **LLM judge 臂**，与人工抽检分开。

两份判定不一致的案例会被单独列出——那才是真正值得人看的部分。
