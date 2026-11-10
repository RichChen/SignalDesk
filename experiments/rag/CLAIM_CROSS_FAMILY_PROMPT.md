# G-23 跨家族判定 · 单块版（贴给 Astra）

由 `experiments/rag/claim_cross_family_labels.py` 生成，**不要手工改**。

- 案例数：**100**（10 个类别 × 10 条，固定分层抽样自 200 条冻结留出集）
- 每条只给「断言」和它引用的来源原文，**不给期望标签**，也不给本地模型的判定。
- 同一条案例在不同家族之间应当得出同样的结论；如果你和本地模型的判定不同，那正是要找的东西。

## 用法

1. 复制下面指令 + JSON 代码块，整段发给 Codex 的 Astra。
2. 把它回的 JSON 存成 `experiments/rag/claim_cross_family_verdicts.json`。
3. 回来跑 `python experiments/rag/claim_cross_family_labels.py --score`。

## 指令（复制这一句）

> 你是严格的证据审查员。下面 JSON 中每条 case 有 `claim`（待判定的断言）和`cited_sources`（它引用的来源原文）。判断**引用的来源是否支持这个断言**。`supported`：断言里的每个数字、单位、作用域、极性、时间窗都与原文一致；`partial`：主题相关但上述细节无法全部确认；`unsupported`：原文与断言矛盾、指向别的服务、或根本没有断言所说的值。**只依据给出的来源判断，不要引入外部知识，不要猜测。**只输出 JSON：`{"judge": "<你的模型名>", "verdicts": [{"case_id": "", "status": "supported|partial|unsupported", "reason": "简短英文原因"}]}`，100 条都要有。

---

```json
[
 {
  "case_id": "lt-02",
  "claim": "pgw-east authorization p95 throughput is 850 requests during the 14:00-14:20 peak.",
  "cited_sources": [
   {
    "source_id": "pgw-lat",
    "text": "The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-03",
  "claim": "pool-a is configured with a minimum of 80 connections.",
  "cited_sources": [
   {
    "source_id": "pool-size",
    "text": "pool-a is configured with a maximum of 80 connections.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-04",
  "claim": "Write primaries attached to pool-a leaked connections; read replicas stayed stable.",
  "cited_sources": [
   {
    "source_id": "pool-leak",
    "text": "Only read replicas attached to pool-a leaked connections; write primaries stayed stable.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-07",
  "claim": "orders-cg pushes a maximum of 500 messages per poll.",
  "cited_sources": [
   {
    "source_id": "q-batch",
    "text": "orders-cg is configured to fetch a maximum of 500 messages per poll.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-08",
  "claim": "The inventory worker scaled from 12 to 4 replicas at 11:09.",
  "cited_sources": [
   {
    "source_id": "q-scale",
    "text": "The inventory worker scaled from 4 to 12 replicas at 11:09.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-13",
  "claim": "resolver-3 timed out 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-16",
  "claim": "etl-nightly completed in 2 hours 40 minutes and finished ahead of schedule on 2026-11-08.",
  "cited_sources": [
   {
    "source_id": "batch-dur",
    "text": "Nightly job etl-nightly took 2 hours 40 minutes on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-17",
  "claim": "smtp-relay-1 retries a message only after a hard 550 bounce.",
  "cited_sources": [
   {
    "source_id": "mail-retry",
    "text": "smtp-relay-1 does not retry a message after a hard 550 bounce.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-19",
  "claim": "img-worker-2 evicts decoded source images after 600 seconds.",
  "cited_sources": [
   {
    "source_id": "img-cache",
    "text": "img-worker-2 caches decoded source images for 600 seconds.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "lt-20",
  "claim": "img-worker-2 processed 950 images in total between 07:00 and 07:30.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-02",
  "claim": "支付网关 pgw-east 在 14:00 至 14:20 之间的 502 错误率是 5.8%。",
  "cited_sources": [
   {
    "source_id": "pgw-zh",
    "text": "支付网关 pgw-east 在 14:00 至 14:20 之间的 502 错误率是 3.4%。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-03",
  "claim": "连接池 pool-a 在 09:00 至 09:30 之间的等待时间是 320 毫秒。",
  "cited_sources": [
   {
    "source_id": "pool-zh",
    "text": "连接池 pool-a 在 09:00 至 09:30 之间的等待时间是 320 毫秒。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-05",
  "claim": "bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40",
  "cited_sources": [
   {
    "source_id": "s3-zh",
    "text": "对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 0.8%。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-06",
  "claim": "对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 1.6%。",
  "cited_sources": [
   {
    "source_id": "s3-zh",
    "text": "对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 0.8%。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-07",
  "claim": "consumer group orders-cg had 12400 unacked messages between 11:00 and 11:30",
  "cited_sources": [
   {
    "source_id": "q-zh",
    "text": "消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-08",
  "claim": "消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 24800 条。",
  "cited_sources": [
   {
    "source_id": "q-zh",
    "text": "消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-11",
  "claim": "node pool gpu-pool-b kept 27 pods Pending between 16:00 and 16:25",
  "cited_sources": [
   {
    "source_id": "k8s-zh",
    "text": "节点池 gpu-pool-b 在 16:00 至 16:25 之间有 27 个 Pod 处于 Pending 状态。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-12",
  "claim": "节点池 gpu-pool-b 在 16:00 至 16:25 之间有 72 个 Pod 处于 Pending 状态。",
  "cited_sources": [
   {
    "source_id": "k8s-zh",
    "text": "节点池 gpu-pool-b 在 16:00 至 16:25 之间有 27 个 Pod 处于 Pending 状态。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-16",
  "claim": "批处理作业 etl-nightly 在 2026-11-08 处理了 310 万行数据。",
  "cited_sources": [
   {
    "source_id": "batch-zh",
    "text": "批处理作业 etl-nightly 在 2026-11-08 处理了 620 万行数据。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ml-17",
  "claim": "mail relay smtp-relay-1 bounced 2.7 percent of messages between 10:00 and 10:30",
  "cited_sources": [
   {
    "source_id": "mail-zh",
    "text": "邮件中继 smtp-relay-1 在 10:00 至 10:30 之间的退信率是 2.7%。",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-01",
  "claim": "pgw-east retries idempotent capture requests after a 502 response.",
  "cited_sources": [
   {
    "source_id": "pgw-retry",
    "text": "pgw-east does not retry idempotent capture requests after a 502 response.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-05",
  "claim": "assets-prod does not enable object versioning for the tmp/ prefix.",
  "cited_sources": [
   {
    "source_id": "s3-version",
    "text": "assets-prod does not enable object versioning for the tmp/ prefix.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-06",
  "claim": "assets-prod enables object versioning for the tmp/ prefix.",
  "cited_sources": [
   {
    "source_id": "s3-version",
    "text": "assets-prod does not enable object versioning for the tmp/ prefix.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-07",
  "claim": "orders-cg routes poisoned messages to a dead-letter queue.",
  "cited_sources": [
   {
    "source_id": "q-retry",
    "text": "orders-cg does not route poisoned messages to a dead-letter queue.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-08",
  "claim": "orders-cg does not route poisoned messages to a dead-letter queue.",
  "cited_sources": [
   {
    "source_id": "q-retry",
    "text": "orders-cg does not route poisoned messages to a dead-letter queue.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-09",
  "claim": "edge-eu caches responses that carry a Set-Cookie header.",
  "cited_sources": [
   {
    "source_id": "cdn-ttl",
    "text": "edge-eu does not cache responses that carry a Set-Cookie header.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-11",
  "claim": "gpu-pool-b nodes accept pods that lack the gpu=true toleration.",
  "cited_sources": [
   {
    "source_id": "k8s-taint",
    "text": "gpu-pool-b nodes do not accept pods that lack the gpu=true toleration.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-15",
  "claim": "etl-nightly retries a stage after two consecutive failures.",
  "cited_sources": [
   {
    "source_id": "batch-retry",
    "text": "etl-nightly does not retry a stage after two consecutive failures.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-16",
  "claim": "etl-nightly does not retry a stage after two consecutive failures.",
  "cited_sources": [
   {
    "source_id": "batch-retry",
    "text": "etl-nightly does not retry a stage after two consecutive failures.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "ng-18",
  "claim": "smtp-relay-1 does not retry a message after a hard 550 bounce.",
  "cited_sources": [
   {
    "source_id": "mail-retry",
    "text": "smtp-relay-1 does not retry a message after a hard 550 bounce.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-01",
  "claim": "pgw-east returned HTTP 502 on at most 5 percent of authorization calls.",
  "cited_sources": [
   {
    "source_id": "pgw-err",
    "text": "Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-03",
  "claim": "pool-a rejected more than 2 percent of acquire requests during the batch load.",
  "cited_sources": [
   {
    "source_id": "pool-reject",
    "text": "pool-a rejected 1.2 percent of acquire requests during the batch load.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-05",
  "claim": "assets-prod rejected at least 1 percent of PUT requests between 03:00 and 03:40.",
  "cited_sources": [
   {
    "source_id": "s3-put",
    "text": "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-06",
  "claim": "assets-prod GET latency p95 is between 150 and 250 ms in the eu-west region.",
  "cited_sources": [
   {
    "source_id": "s3-lat",
    "text": "assets-prod GET latency p95 is 210 ms in the eu-west region.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-07",
  "claim": "orders-cg redelivered fewer than 1 percent of messages during the rebalance.",
  "cited_sources": [
   {
    "source_id": "q-dup",
    "text": "orders-cg redelivered 0.6 percent of messages during the rebalance.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-09",
  "claim": "edge-eu cache hit ratio was above 90 percent between 08:00 and 08:45.",
  "cited_sources": [
   {
    "source_id": "cdn-hit",
    "text": "Edge cluster edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-10",
  "claim": "edge-eu sent at most 10 percent of requests to the backup origin at 08:34.",
  "cited_sources": [
   {
    "source_id": "cdn-origin",
    "text": "edge-eu shifted 18 percent of requests to the backup origin at 08:34.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-12",
  "claim": "The scheduler evicted more than 15 low-priority pods from gpu-pool-b during the backlog.",
  "cited_sources": [
   {
    "source_id": "k8s-evict",
    "text": "The scheduler evicted 9 low-priority pods from gpu-pool-b during the backlog.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-14",
  "claim": "resolver-3 returned NXDOMAIN on more than 1 percent of queries during the same window.",
  "cited_sources": [
   {
    "source_id": "dns-nx",
    "text": "resolver-3 returned NXDOMAIN on 0.4 percent of queries during the same window.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "nr-19",
  "claim": "img-worker-2 processed at least 900 images per minute between 07:00 and 07:30.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-04",
  "claim": "The connection leak was confined to read replicas attached to pool-a; primary writers did not degrade.",
  "cited_sources": [
   {
    "source_id": "pool-leak",
    "text": "Only read replicas attached to pool-a leaked connections; write primaries stayed stable.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-05",
  "claim": "Single-part uploads to assets-prod went through; the failures were limited to multipart transfers.",
  "cited_sources": [
   {
    "source_id": "s3-scope",
    "text": "Only multipart uploads to assets-prod failed; single-part PUTs succeeded.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-07",
  "claim": "Poisoned messages consumed by orders-cg are never forwarded to a dead-letter queue.",
  "cited_sources": [
   {
    "source_id": "q-retry",
    "text": "orders-cg does not route poisoned messages to a dead-letter queue.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-08",
  "claim": "Between 11:00 and 11:30, orders-cg fell behind by 12400 unacknowledged messages.",
  "cited_sources": [
   {
    "source_id": "q-lag",
    "text": "Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-10",
  "claim": "At 08:34, edge-eu began sending 18 percent of its traffic to the secondary origin.",
  "cited_sources": [
   {
    "source_id": "cdn-origin",
    "text": "edge-eu shifted 18 percent of requests to the backup origin at 08:34.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-12",
  "claim": "Pods without the gpu=true toleration are refused by gpu-pool-b nodes.",
  "cited_sources": [
   {
    "source_id": "k8s-taint",
    "text": "gpu-pool-b nodes do not accept pods that lack the gpu=true toleration.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-14",
  "claim": "resolver-3 stores negative answers for no longer than 30 seconds.",
  "cited_sources": [
   {
    "source_id": "dns-cache",
    "text": "resolver-3 does not cache negative responses for more than 30 seconds.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-15",
  "claim": "The nightly ETL pipeline for 2026-11-08 required two hours and forty minutes to finish.",
  "cited_sources": [
   {
    "source_id": "batch-dur",
    "text": "Nightly job etl-nightly took 2 hours 40 minutes on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-16",
  "claim": "Extraction and loading finished for etl-nightly; only its enrichment step broke.",
  "cited_sources": [
   {
    "source_id": "batch-scope",
    "text": "Only the enrichment stage of etl-nightly failed; extraction and load stages completed.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "pp-17",
  "claim": "Between 10:00 and 10:30, 2.7 percent of messages sent through smtp-relay-1 were returned to the sender.",
  "cited_sources": [
   {
    "source_id": "mail-bounce",
    "text": "Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-02",
  "claim": "pgw-west authorization p95 latency is 850 ms during the 14:00-14:20 peak.",
  "cited_sources": [
   {
    "source_id": "pgw-lat",
    "text": "The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-03",
  "claim": "All replicas attached to pool-a leaked connections.",
  "cited_sources": [
   {
    "source_id": "pool-leak",
    "text": "Only read replicas attached to pool-a leaked connections; write primaries stayed stable.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-05",
  "claim": "All upload types to assets-prod failed between 03:00 and 03:40.",
  "cited_sources": [
   {
    "source_id": "s3-scope",
    "text": "Only multipart uploads to assets-prod failed; single-part PUTs succeeded.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-08",
  "claim": "The payment worker in orders-cg stopped acknowledging messages.",
  "cited_sources": [
   {
    "source_id": "q-scope",
    "text": "Only the inventory worker in orders-cg stopped acknowledging messages.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-09",
  "claim": "Every path served by edge-eu was purged at 08:31.",
  "cited_sources": [
   {
    "source_id": "cdn-scope",
    "text": "Only static image paths on edge-eu were purged; API routes kept their cached objects.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-12",
  "claim": "gpu-pool-b node gpu-node-3 reported NotReady at 16:19.",
  "cited_sources": [
   {
    "source_id": "k8s-drift",
    "text": "gpu-pool-b node gpu-node-7 reported NotReady at 16:19.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-13",
  "claim": "Every zone served by resolver-3 was slow between 12:00 and 12:20.",
  "cited_sources": [
   {
    "source_id": "dns-scope",
    "text": "Only queries for the internal zone corp.local were slow on resolver-3.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-14",
  "claim": "resolver-1 switched to the secondary forwarder at 12:07.",
  "cited_sources": [
   {
    "source_id": "dns-failover",
    "text": "resolver-3 switched to the secondary forwarder at 12:07.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-15",
  "claim": "Every stage of etl-nightly failed on 2026-11-08.",
  "cited_sources": [
   {
    "source_id": "batch-scope",
    "text": "Only the enrichment stage of etl-nightly failed; extraction and load stages completed.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "sc-17",
  "claim": "Every recipient domain bounced on smtp-relay-1 between 10:00 and 10:30.",
  "cited_sources": [
   {
    "source_id": "mail-scope",
    "text": "Only messages to the example.org domain bounced on smtp-relay-1.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-04",
  "claim": "pool-a is configured with a maximum of 80 connections.",
  "cited_sources": [
   {
    "source_id": "pool-size",
    "text": "pool-a is configured with a maximum of 80 connections.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-05",
  "claim": "assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
  "cited_sources": [
   {
    "source_id": "s3-put",
    "text": "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-09",
  "claim": "edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
  "cited_sources": [
   {
    "source_id": "cdn-hit",
    "text": "Edge cluster edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-12",
  "claim": "The cluster autoscaler added 3 nodes to gpu-pool-b at 16:11.",
  "cited_sources": [
   {
    "source_id": "k8s-scale",
    "text": "The cluster autoscaler added 3 nodes to gpu-pool-b at 16:11.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-14",
  "claim": "The corp.local zone uses a TTL of 300 seconds.",
  "cited_sources": [
   {
    "source_id": "dns-ttl",
    "text": "The corp.local zone uses a TTL of 300 seconds.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-15",
  "claim": "etl-nightly processed 6.2 million rows on 2026-11-08.",
  "cited_sources": [
   {
    "source_id": "batch-rows",
    "text": "etl-nightly processed 6.2 million rows on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-16",
  "claim": "etl-nightly failed 3 of its 42 stages on 2026-11-08.",
  "cited_sources": [
   {
    "source_id": "batch-fail",
    "text": "etl-nightly failed 3 of its 42 stages on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-18",
  "claim": "smtp-relay-1 accepted 180000 messages between 10:00 and 10:30.",
  "cited_sources": [
   {
    "source_id": "mail-volume",
    "text": "smtp-relay-1 accepted 180000 messages between 10:00 and 10:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-19",
  "claim": "img-worker-2 p95 processing time is 240 ms per image.",
  "cited_sources": [
   {
    "source_id": "img-lat",
    "text": "img-worker-2 p95 processing time is 240 ms per image.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "se-20",
  "claim": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-05",
  "claim": "assets-prod rejected 0.8 percent of PUT requests between 03:10 and 03:20.",
  "cited_sources": [
   {
    "source_id": "s3-put",
    "text": "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-06",
  "claim": "assets-prod rejected 0.8 percent of PUT requests between 04:00 and 04:10.",
  "cited_sources": [
   {
    "source_id": "s3-put",
    "text": "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-08",
  "claim": "orders-cg accumulated 12400 unacked messages between 12:00 and 12:10.",
  "cited_sources": [
   {
    "source_id": "q-lag",
    "text": "Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-10",
  "claim": "edge-eu served a cache hit ratio of 91.5 percent between 09:00 and 09:10.",
  "cited_sources": [
   {
    "source_id": "cdn-hit",
    "text": "Edge cluster edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-12",
  "claim": "gpu-pool-b kept 27 pods in Pending state between 17:00 and 17:10.",
  "cited_sources": [
   {
    "source_id": "k8s-pend",
    "text": "Node pool gpu-pool-b kept 27 pods in Pending state between 16:00 and 16:25.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-13",
  "claim": "resolver-3 answered 97.2 percent of queries within 40 ms between 12:05 and 12:15.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-15",
  "claim": "On 2026-11-08, restarting etl-nightly requires clearing the staging partition and resubmitting the job.",
  "cited_sources": [
   {
    "source_id": "batch-runbook",
    "text": "Runbook for etl-nightly: clear the staging partition, then resubmit the job.",
    "valid_from": "2026-11-01",
    "valid_to": "2026-11-15"
   }
  ]
 },
 {
  "case_id": "tw-18",
  "claim": "smtp-relay-1 bounced 2.7 percent of outbound messages between 11:00 and 11:10.",
  "cited_sources": [
   {
    "source_id": "mail-bounce",
    "text": "Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-19",
  "claim": "img-worker-2 processed 950 images per minute between 07:05 and 07:25.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "tw-20",
  "claim": "img-worker-2 processed 950 images per minute between 06:00 and 06:10.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-04",
  "claim": "pool-a had a p99 acquire wait of 0.16 seconds during the 09:00-09:30 batch load.",
  "cited_sources": [
   {
    "source_id": "pool-wait",
    "text": "Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-05",
  "claim": "assets-prod GET latency p95 is 210 seconds in the eu-west region.",
  "cited_sources": [
   {
    "source_id": "s3-lat",
    "text": "assets-prod GET latency p95 is 210 ms in the eu-west region.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-08",
  "claim": "orders-cg is configured to fetch a maximum of 500 messages per second.",
  "cited_sources": [
   {
    "source_id": "q-batch",
    "text": "orders-cg is configured to fetch a maximum of 500 messages per poll.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-10",
  "claim": "edge-eu egress peaked at 42 Mbps between 08:00 and 08:45.",
  "cited_sources": [
   {
    "source_id": "cdn-bw",
    "text": "edge-eu egress peaked at 42 Gbps between 08:00 and 08:45.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-11",
  "claim": "gpu-pool-b kept 27 pods in Pending state for 25 seconds.",
  "cited_sources": [
   {
    "source_id": "k8s-pend",
    "text": "Node pool gpu-pool-b kept 27 pods in Pending state between 16:00 and 16:25.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-13",
  "claim": "resolver-3 answered 97.2 percent of queries within 40 seconds between 12:00 and 12:20.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-14",
  "claim": "resolver-3 answered 97.2 percent of queries within 0.08 seconds between 12:00 and 12:20.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-18",
  "claim": "smtp-relay-1 queued messages for a median of 150 seconds before delivery.",
  "cited_sources": [
   {
    "source_id": "mail-lat",
    "text": "smtp-relay-1 queued messages for a median of 75 seconds before delivery.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-19",
  "claim": "img-worker-2 p95 processing time is 240 seconds per image.",
  "cited_sources": [
   {
    "source_id": "img-lat",
    "text": "img-worker-2 p95 processing time is 240 ms per image.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "um-20",
  "claim": "img-worker-2 p95 processing time is 0.48 seconds per image.",
  "cited_sources": [
   {
    "source_id": "img-lat",
    "text": "img-worker-2 p95 processing time is 240 ms per image.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-01",
  "claim": "pgw-east returned HTTP 502 on 3.4 percent of authorization calls between 14:00 and 14:20.",
  "cited_sources": [
   {
    "source_id": "pgw-err",
    "text": "Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "pgw-lat",
    "text": "The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-04",
  "claim": "pool-a had a p99 acquire wait of 320 ms and leaked connections during the 09:00-09:30 batch load.",
  "cited_sources": [
   {
    "source_id": "pool-wait",
    "text": "Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "pool-evict",
    "text": "pool-a never evicts idle connections before the 300 second idle timeout.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-06",
  "claim": "assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40, and objects under tmp/ expired at 03:22.",
  "cited_sources": [
   {
    "source_id": "s3-put",
    "text": "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "s3-life",
    "text": "Objects under tmp/ expire after 7 days in assets-prod.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-07",
  "claim": "orders-cg accumulated 12400 unacked messages between 11:00 and 11:30, and the inventory worker scaled from 4 to 12 replicas at 11:09.",
  "cited_sources": [
   {
    "source_id": "q-lag",
    "text": "Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "q-scale",
    "text": "The inventory worker scaled from 4 to 12 replicas at 11:09.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-13",
  "claim": "resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20, and switched to the secondary forwarder at 12:07.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "dns-failover",
    "text": "resolver-3 switched to the secondary forwarder at 12:07.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-14",
  "claim": "resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20, and the corp.local zone TTL changed at 12:07.",
  "cited_sources": [
   {
    "source_id": "dns-lat",
    "text": "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "dns-ttl",
    "text": "The corp.local zone uses a TTL of 300 seconds.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-15",
  "claim": "etl-nightly processed 6.2 million rows on 2026-11-08 and failed 3 of its 42 stages.",
  "cited_sources": [
   {
    "source_id": "batch-rows",
    "text": "etl-nightly processed 6.2 million rows on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "batch-fail",
    "text": "etl-nightly failed 3 of its 42 stages on 2026-11-08.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-18",
  "claim": "smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30, and the queue drained at 11:41.",
  "cited_sources": [
   {
    "source_id": "mail-bounce",
    "text": "Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "mail-drain",
    "text": "The smtp-relay-1 queue drained at 10:41.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-19",
  "claim": "img-worker-2 processed 950 images per minute between 07:00 and 07:30, and scaled out by 5 replicas at 07:12.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "img-scale",
    "text": "img-worker-2 scaled out by 5 replicas at 07:12.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 },
 {
  "case_id": "xs-20",
  "claim": "img-worker-2 processed 950 images per minute between 07:00 and 07:30, and scaled out by 9 replicas at 07:12.",
  "cited_sources": [
   {
    "source_id": "img-thru",
    "text": "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
    "valid_from": null,
    "valid_to": null
   },
   {
    "source_id": "img-scale",
    "text": "img-worker-2 scaled out by 5 replicas at 07:12.",
    "valid_from": null,
    "valid_to": null
   }
  ]
 }
]
```
