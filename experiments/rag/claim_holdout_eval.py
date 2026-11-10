"""Independent holdout evaluation for the frozen claim-grounding rules (G-22).

Why this file exists
--------------------
``CLAIM_HARDENED_RESULTS.md`` reports 1.0000 on an adversarial fixture that was
written *while* the hardened rules were being tuned. That is a statement about
fixture coverage, not about generalization. G-22 asks for a fixture that is
generated *after* the rules were frozen and by an author who did not read the
rule internals.

This module is that holdout:

- every claim is written by hand against a *new* set of ten operational domains
  (payment gateway, DB pool, object storage, queue consumer, CDN cache,
  Kubernetes scheduling, DNS resolution, batch jobs, mail delivery, image
  pipeline). None of the 20 ``service-NN`` adversarial templates are reused;
- every case declares its ``expected`` status **and** a written ``rationale`` in
  the same literal. Labels are contractual: they are never inferred from any
  arm's output;
- three arms are compared on the identical rows: the frozen lexical baseline
  (``ground_claims``), the earlier rules spike (``evaluate_claim`` when it can
  be imported) and the frozen hardened gate (``ground_claims_hardened``).

``app/claim_grounding.py`` is imported, never modified. The holdout is
machine-generated and machine-labelled; it is not human annotation and must not
be treated as production-readiness evidence.

Run directly::

    python experiments/rag/claim_holdout_eval.py
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import (
    GroundingClaim,
    GroundingSource,
    ground_claims,
    ground_claims_hardened,
)

CATEGORIES: tuple[str, ...] = (
    "supported_exact",
    "paraphrase",
    "unit_mismatch",
    "numeric_range",
    "scope_conflict",
    "negation",
    "time_window",
    "cross_source",
    "mixed_language",
    "lexical_trap",
)

DOMAINS: tuple[str, ...] = (
    "payment_gateway",
    "db_connection_pool",
    "object_storage",
    "queue_consumer",
    "cdn_cache",
    "k8s_scheduling",
    "dns_resolution",
    "batch_jobs",
    "mail_delivery",
    "image_pipeline",
)

VALID_EXPECTED = ("supported", "partial", "unsupported")


# ---------------------------------------------------------------------------
# Sources: a new domain corpus, one set of facts per domain, written for this
# holdout. No text is copied from the adversarial or generalization fixtures.
# ---------------------------------------------------------------------------

SourceSpec = tuple[str, str, str | None, str | None]


SOURCE_SPECS: tuple[SourceSpec, ...] = (
    # payment gateway
    (
        "pgw-lat",
        "The pgw-east authorization service reported p95 latency of 850 ms during the 14:00-14:20 peak.",
        None,
        None,
    ),
    (
        "pgw-err",
        "Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls.",
        None,
        None,
    ),
    (
        "pgw-scope",
        "Only card-present authorizations routed through pgw-east were affected by the 502 burst.",
        None,
        None,
    ),
    (
        "pgw-retry",
        "pgw-east does not retry idempotent capture requests after a 502 response.",
        None,
        None,
    ),
    (
        "pgw-shift",
        "Traffic was shifted to pgw-west at 14:12 after the 502 burst was detected.",
        None,
        None,
    ),
    (
        "pgw-conn",
        "pgw-east holds a maximum of 120 upstream connections per node.",
        None,
        None,
    ),
    (
        "pgw-zh",
        "支付网关 pgw-east 在 14:00 至 14:20 之间的 502 错误率是 3.4%。",
        None,
        None,
    ),
    (
        "pgw-queue",
        "The settlement queue drained 4800 payment events between 14:00 and 14:20.",
        None,
        None,
    ),
    # database connection pool
    (
        "pool-wait",
        "Connection pool pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load.",
        None,
        None,
    ),
    ("pool-size", "pool-a is configured with a maximum of 80 connections.", None, None),
    (
        "pool-leak",
        "Only read replicas attached to pool-a leaked connections; write primaries stayed stable.",
        None,
        None,
    ),
    (
        "pool-evict",
        "pool-a never evicts idle connections before the 300 second idle timeout.",
        None,
        None,
    ),
    ("pool-failover", "The primary database failed over to db-replica-2 at 09:18.", None, None),
    (
        "pool-reject",
        "pool-a rejected 1.2 percent of acquire requests during the batch load.",
        None,
        None,
    ),
    (
        "pool-zh",
        "连接池 pool-a 在 09:00 至 09:30 之间的等待时间是 320 毫秒。",
        None,
        None,
    ),
    ("pool-idle", "pool-a closed 64 idle sessions at 09:25.", None, None),
    # object storage
    (
        "s3-put",
        "Bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
        None,
        None,
    ),
    ("s3-lat", "assets-prod GET latency p95 is 210 ms in the eu-west region.", None, None),
    (
        "s3-scope",
        "Only multipart uploads to assets-prod failed; single-part PUTs succeeded.",
        None,
        None,
    ),
    (
        "s3-version",
        "assets-prod does not enable object versioning for the tmp/ prefix.",
        None,
        None,
    ),
    ("s3-life", "Objects under tmp/ expire after 7 days in assets-prod.", None, None),
    (
        "s3-routing",
        "Read traffic for assets-prod moved to the us-east replica at 03:22.",
        None,
        None,
    ),
    (
        "s3-zh",
        "对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 0.8%。",
        None,
        None,
    ),
    (
        "s3-throttle",
        "assets-prod throttled 2100 requests between 03:00 and 03:40.",
        None,
        None,
    ),
    # queue consumer
    (
        "q-lag",
        "Consumer group orders-cg on queue orders-q accumulated 12400 unacked messages between 11:00 and 11:30.",
        None,
        None,
    ),
    (
        "q-batch",
        "orders-cg is configured to fetch a maximum of 500 messages per poll.",
        None,
        None,
    ),
    (
        "q-scope",
        "Only the inventory worker in orders-cg stopped acknowledging messages.",
        None,
        None,
    ),
    (
        "q-retry",
        "orders-cg does not route poisoned messages to a dead-letter queue.",
        None,
        None,
    ),
    ("q-scale", "The inventory worker scaled from 4 to 12 replicas at 11:09.", None, None),
    (
        "q-dup",
        "orders-cg redelivered 0.6 percent of messages during the rebalance.",
        None,
        None,
    ),
    (
        "q-zh",
        "消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条。",
        None,
        None,
    ),
    (
        "q-dlq",
        "The dead-letter queue orders-dlq received 37 messages at 11:15.",
        None,
        None,
    ),
    # CDN cache
    (
        "cdn-hit",
        "Edge cluster edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
        None,
        None,
    ),
    (
        "cdn-lat",
        "edge-eu origin fetch latency p99 is 1.3 seconds during cache misses.",
        None,
        None,
    ),
    (
        "cdn-scope",
        "Only static image paths on edge-eu were purged; API routes kept their cached objects.",
        None,
        None,
    ),
    (
        "cdn-ttl",
        "edge-eu does not cache responses that carry a Set-Cookie header.",
        None,
        None,
    ),
    ("cdn-purge", "A full purge of edge-eu ran at 08:31.", None, None),
    (
        "cdn-bw",
        "edge-eu egress peaked at 42 Gbps between 08:00 and 08:45.",
        None,
        None,
    ),
    (
        "cdn-zh",
        "边缘集群 edge-eu 在 08:00 至 08:45 之间的缓存命中率是 91.5%。",
        None,
        None,
    ),
    (
        "cdn-origin",
        "edge-eu shifted 18 percent of requests to the backup origin at 08:34.",
        None,
        None,
    ),
    # Kubernetes scheduling
    (
        "k8s-pend",
        "Node pool gpu-pool-b kept 27 pods in Pending state between 16:00 and 16:25.",
        None,
        None,
    ),
    ("k8s-cap", "Each node in gpu-pool-b advertises 8 GPU slots.", None, None),
    (
        "k8s-scope",
        "Only pods requesting nvidia.com/gpu in namespace training were left Pending.",
        None,
        None,
    ),
    (
        "k8s-taint",
        "gpu-pool-b nodes do not accept pods that lack the gpu=true toleration.",
        None,
        None,
    ),
    (
        "k8s-scale",
        "The cluster autoscaler added 3 nodes to gpu-pool-b at 16:11.",
        None,
        None,
    ),
    (
        "k8s-evict",
        "The scheduler evicted 9 low-priority pods from gpu-pool-b during the backlog.",
        None,
        None,
    ),
    (
        "k8s-zh",
        "节点池 gpu-pool-b 在 16:00 至 16:25 之间有 27 个 Pod 处于 Pending 状态。",
        None,
        None,
    ),
    (
        "k8s-drift",
        "gpu-pool-b node gpu-node-7 reported NotReady at 16:19.",
        None,
        None,
    ),
    # DNS resolution
    (
        "dns-lat",
        "Resolver resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
        None,
        None,
    ),
    (
        "dns-nx",
        "resolver-3 returned NXDOMAIN on 0.4 percent of queries during the same window.",
        None,
        None,
    ),
    (
        "dns-scope",
        "Only queries for the internal zone corp.local were slow on resolver-3.",
        None,
        None,
    ),
    (
        "dns-cache",
        "resolver-3 does not cache negative responses for more than 30 seconds.",
        None,
        None,
    ),
    ("dns-failover", "resolver-3 switched to the secondary forwarder at 12:07.", None, None),
    ("dns-qps", "resolver-3 handled 24000 queries per second at peak.", None, None),
    (
        "dns-zh",
        "解析器 resolver-3 在 12:00 至 12:20 之间的平均应答时间是 40 毫秒。",
        None,
        None,
    ),
    ("dns-ttl", "The corp.local zone uses a TTL of 300 seconds.", None, None),
    # batch jobs
    ("batch-dur", "Nightly job etl-nightly took 2 hours 40 minutes on 2026-11-08.", None, None),
    (
        "batch-fail",
        "etl-nightly failed 3 of its 42 stages on 2026-11-08.",
        None,
        None,
    ),
    (
        "batch-scope",
        "Only the enrichment stage of etl-nightly failed; extraction and load stages completed.",
        None,
        None,
    ),
    (
        "batch-retry",
        "etl-nightly does not retry a stage after two consecutive failures.",
        None,
        None,
    ),
    ("batch-start", "etl-nightly started at 01:10 on 2026-11-08.", None, None),
    (
        "batch-rows",
        "etl-nightly processed 6.2 million rows on 2026-11-08.",
        None,
        None,
    ),
    (
        "batch-zh",
        "批处理作业 etl-nightly 在 2026-11-08 处理了 620 万行数据。",
        None,
        None,
    ),
    (
        "batch-window",
        "etl-nightly must finish before 05:00 to keep the SLA.",
        None,
        None,
    ),
    (
        "batch-runbook",
        "Runbook for etl-nightly: clear the staging partition, then resubmit the job.",
        "2026-11-01",
        "2026-11-15",
    ),
    # mail delivery
    (
        "mail-bounce",
        "Relay smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30.",
        None,
        None,
    ),
    (
        "mail-lat",
        "smtp-relay-1 queued messages for a median of 75 seconds before delivery.",
        None,
        None,
    ),
    (
        "mail-scope",
        "Only messages to the example.org domain bounced on smtp-relay-1.",
        None,
        None,
    ),
    (
        "mail-retry",
        "smtp-relay-1 does not retry a message after a hard 550 bounce.",
        None,
        None,
    ),
    ("mail-drain", "The smtp-relay-1 queue drained at 10:41.", None, None),
    (
        "mail-volume",
        "smtp-relay-1 accepted 180000 messages between 10:00 and 10:30.",
        None,
        None,
    ),
    (
        "mail-zh",
        "邮件中继 smtp-relay-1 在 10:00 至 10:30 之间的退信率是 2.7%。",
        None,
        None,
    ),
    (
        "mail-dkim",
        "smtp-relay-1 signs all outbound mail with DKIM selector s1.",
        None,
        None,
    ),
    # image pipeline
    (
        "img-thru",
        "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
        None,
        None,
    ),
    ("img-lat", "img-worker-2 p95 processing time is 240 ms per image.", None, None),
    (
        "img-scope",
        "Only WebP conversions on img-worker-2 were slow; JPEG conversions stayed within budget.",
        None,
        None,
    ),
    (
        "img-retry",
        "img-worker-2 does not retry a decode after a corrupt-header error.",
        None,
        None,
    ),
    (
        "img-queue",
        "The img-worker-2 backlog reached 15000 images at 07:14.",
        None,
        None,
    ),
    ("img-scale", "img-worker-2 scaled out by 5 replicas at 07:12.", None, None),
    (
        "img-zh",
        "图像处理 worker img-worker-2 在 07:00 至 07:30 之间的吞吐是每分钟 950 张。",
        None,
        None,
    ),
    (
        "img-cache",
        "img-worker-2 caches decoded source images for 600 seconds.",
        None,
        None,
    ),
)


@dataclass(frozen=True)
class HoldoutCase:
    """One claim plus the label contract that says why that label is correct."""

    case_id: str
    category: str
    domain: str
    claim: GroundingClaim
    expected: str
    rationale: str


def _case(
    case_id: str,
    category: str,
    domain: str,
    claim_text: str,
    citations: tuple[str, ...],
    expected: str,
    rationale: str,
) -> HoldoutCase:
    return HoldoutCase(
        case_id=case_id,
        category=category,
        domain=domain,
        claim=GroundingClaim(case_id, claim_text, citations),
        expected=expected,
        rationale=rationale,
    )


# ---------------------------------------------------------------------------
# The holdout itself: 20 cases per category, two per domain, 200 cases total.
# Each row carries its own expected label and the reason that label is correct.
# The text was fixed before the fixture was ever scored.
# ---------------------------------------------------------------------------

CASES: tuple[HoldoutCase, ...] = (
    # ------------------------------------------------------------------
    # supported_exact: a faithful restatement of the cited fact.
    # ------------------------------------------------------------------
    _case("se-01", "supported_exact", "payment_gateway",
          "pgw-east authorization p95 latency is 850 ms during the 14:00-14:20 peak.",
          ("pgw-lat",), "supported", "Same metric, value, unit, entity and window as the source."),
    _case("se-02", "supported_exact", "payment_gateway",
          "Payment gateway pgw-east returned HTTP 502 on 3.4 percent of authorization calls.",
          ("pgw-err",), "supported", "Identical error code, rate and entity."),
    _case("se-03", "supported_exact", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 ms during the 09:00-09:30 batch load.",
          ("pool-wait",), "supported", "Same percentile, value, unit and window."),
    _case("se-04", "supported_exact", "db_connection_pool",
          "pool-a is configured with a maximum of 80 connections.",
          ("pool-size",), "supported", "Direct restatement of the configured maximum."),
    _case("se-05", "supported_exact", "object_storage",
          "assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40.",
          ("s3-put",), "supported", "Same bucket, rate and window."),
    _case("se-06", "supported_exact", "object_storage",
          "assets-prod GET latency p95 is 210 ms in the eu-west region.",
          ("s3-lat",), "supported", "Same latency percentile, unit and region."),
    _case("se-07", "supported_exact", "queue_consumer",
          "orders-cg fetches a maximum of 500 messages per poll.",
          ("q-batch",), "supported", "Same consumer group, batch limit and scope."),
    _case("se-08", "supported_exact", "queue_consumer",
          "The inventory worker scaled from 4 to 12 replicas at 11:09.",
          ("q-scale",), "supported", "Same direction, replica counts, entity and time."),
    _case("se-09", "supported_exact", "cdn_cache",
          "edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45.",
          ("cdn-hit",), "supported", "Same cluster, metric and window."),
    _case("se-10", "supported_exact", "cdn_cache",
          "A full purge of edge-eu ran at 08:31.",
          ("cdn-purge",), "supported", "Same action, cluster and timestamp."),
    _case("se-11", "supported_exact", "k8s_scheduling",
          "Each node in gpu-pool-b advertises 8 GPU slots.",
          ("k8s-cap",), "supported", "Same pool, resource type and capacity."),
    _case("se-12", "supported_exact", "k8s_scheduling",
          "The cluster autoscaler added 3 nodes to gpu-pool-b at 16:11.",
          ("k8s-scale",), "supported", "Same actor, count, target and time."),
    _case("se-13", "supported_exact", "dns_resolution",
          "resolver-3 returned NXDOMAIN on 0.4 percent of queries.",
          ("dns-nx",), "supported", "Same resolver, response code and rate."),
    _case("se-14", "supported_exact", "dns_resolution",
          "The corp.local zone uses a TTL of 300 seconds.",
          ("dns-ttl",), "supported", "Same zone and TTL value."),
    _case("se-15", "supported_exact", "batch_jobs",
          "etl-nightly processed 6.2 million rows on 2026-11-08.",
          ("batch-rows",), "supported", "Same job, volume and run date."),
    _case("se-16", "supported_exact", "batch_jobs",
          "etl-nightly failed 3 of its 42 stages on 2026-11-08.",
          ("batch-fail",), "supported", "Same failure counts and run date."),
    _case("se-17", "supported_exact", "mail_delivery",
          "smtp-relay-1 queued messages for a median of 75 seconds before delivery.",
          ("mail-lat",), "supported", "Same relay, statistic and duration."),
    _case("se-18", "supported_exact", "mail_delivery",
          "smtp-relay-1 accepted 180000 messages between 10:00 and 10:30.",
          ("mail-volume",), "supported", "Same volume and window."),
    _case("se-19", "supported_exact", "image_pipeline",
          "img-worker-2 p95 processing time is 240 ms per image.",
          ("img-lat",), "supported", "Same worker, percentile and duration."),
    _case("se-20", "supported_exact", "image_pipeline",
          "Thumbnail worker img-worker-2 processed 950 images per minute between 07:00 and 07:30.",
          ("img-thru",), "supported", "Same worker, throughput and window."),
    # ------------------------------------------------------------------
    # paraphrase: entailed by the source, but the wording is deliberately
    # different (synonyms, voice changes, unit/format conversion).
    # ------------------------------------------------------------------
    _case("pp-01", "paraphrase", "payment_gateway",
          "For every 100 authorization calls on the east payment gateway, 3.4 were answered with HTTP 502.",
          ("pgw-err",), "supported",
          "3.4 percent restated as a per-100 rate; same entity and error code."),
    _case("pp-02", "paraphrase", "payment_gateway",
          "During the afternoon peak, 95 percent of authorization requests handled by the east gateway completed in 0.85 seconds or less.",
          ("pgw-lat",), "supported",
          "Definition of p95 restated in prose with 850 ms converted to 0.85 s."),
    _case("pp-03", "paraphrase", "db_connection_pool",
          "Ninety-nine percent of connection acquisitions from pool-a waited 0.32 seconds or less while the batch job was running.",
          ("pool-wait",), "supported",
          "p99 restated with 320 ms converted to 0.32 s."),
    _case("pp-04", "paraphrase", "db_connection_pool",
          "The connection leak was confined to read replicas attached to pool-a; primary writers did not degrade.",
          ("pool-leak",), "supported",
          "'Only read replicas leaked' restated as 'confined to read replicas'."),
    _case("pp-05", "paraphrase", "object_storage",
          "Single-part uploads to assets-prod went through; the failures were limited to multipart transfers.",
          ("s3-scope",), "supported",
          "Same scope split, verb and noun changed, clause order reversed."),
    _case("pp-06", "paraphrase", "object_storage",
          "In assets-prod, anything placed under tmp/ is removed after a week.",
          ("s3-life",), "supported",
          "'Expire after 7 days' restated as 'removed after a week'."),
    _case("pp-07", "paraphrase", "queue_consumer",
          "Poisoned messages consumed by orders-cg are never forwarded to a dead-letter queue.",
          ("q-retry",), "supported",
          "'Does not route' restated as 'never forwarded'."),
    _case("pp-08", "paraphrase", "queue_consumer",
          "Between 11:00 and 11:30, orders-cg fell behind by 12400 unacknowledged messages.",
          ("q-lag",), "supported",
          "Backlog restated as 'fell behind by'; unacked expanded to unacknowledged."),
    _case("pp-09", "paraphrase", "cdn_cache",
          "For the 08:00-08:45 interval, 91.5 percent of requests reaching edge-eu were served from cache.",
          ("cdn-hit",), "supported",
          "Cache hit ratio restated as 'served from cache'."),
    _case("pp-10", "paraphrase", "cdn_cache",
          "At 08:34, edge-eu began sending 18 percent of its traffic to the secondary origin.",
          ("cdn-origin",), "supported",
          "'Shifted' restated as 'began sending'; backup origin = secondary origin."),
    _case("pp-11", "paraphrase", "k8s_scheduling",
          "Twenty-seven pods on gpu-pool-b stayed stuck in Pending from 16:00 until 16:25.",
          ("k8s-pend",), "supported",
          "Count written as a word; 'kept' restated as 'stayed stuck'."),
    _case("pp-12", "paraphrase", "k8s_scheduling",
          "Pods without the gpu=true toleration are refused by gpu-pool-b nodes.",
          ("k8s-taint",), "supported",
          "'Do not accept' restated as 'are refused by'; subject/object swapped."),
    _case("pp-13", "paraphrase", "dns_resolution",
          "Between 12:00 and 12:20, resolver-3 responded to 97.2 percent of lookups in 40 milliseconds or less.",
          ("dns-lat",), "supported",
          "'Answered queries within' restated as 'responded to lookups in ... or less'."),
    _case("pp-14", "paraphrase", "dns_resolution",
          "resolver-3 stores negative answers for no longer than 30 seconds.",
          ("dns-cache",), "supported",
          "'Does not cache for more than' restated as 'stores for no longer than'."),
    _case("pp-15", "paraphrase", "batch_jobs",
          "The nightly ETL pipeline for 2026-11-08 required two hours and forty minutes to finish.",
          ("batch-dur",), "supported",
          "'etl-nightly took 2 hours 40 minutes' restated in words."),
    _case("pp-16", "paraphrase", "batch_jobs",
          "Extraction and loading finished for etl-nightly; only its enrichment step broke.",
          ("batch-scope",), "supported",
          "'Extraction and load completed' restated; 'failed' restated as 'broke'."),
    _case("pp-17", "paraphrase", "mail_delivery",
          "Between 10:00 and 10:30, 2.7 percent of messages sent through smtp-relay-1 were returned to the sender.",
          ("mail-bounce",), "supported",
          "'Bounced' restated as 'returned to the sender'."),
    _case("pp-18", "paraphrase", "mail_delivery",
          "After a hard 550 rejection, smtp-relay-1 gives up instead of trying again.",
          ("mail-retry",), "supported",
          "'Does not retry after a hard 550 bounce' restated as 'gives up'."),
    _case("pp-19", "paraphrase", "image_pipeline",
          "Decoding JPEGs on img-worker-2 stayed inside the latency budget, while WebP jobs lagged.",
          ("img-scope",), "supported",
          "'JPEG stayed within budget / WebP slow' restated with swapped clause order."),
    _case("pp-20", "paraphrase", "image_pipeline",
          "img-worker-2 keeps decoded source images around for ten minutes.",
          ("img-cache",), "supported",
          "'Caches for 600 seconds' restated as 'keeps around for ten minutes'."),
    # ------------------------------------------------------------------
    # unit_mismatch: the unit changes the physical quantity, so the claim is
    # not supported even when the digits and the words line up.
    # ------------------------------------------------------------------
    _case("um-01", "unit_mismatch", "payment_gateway",
          "pgw-east authorization p95 latency is 850 seconds during the 14:00-14:20 peak.",
          ("pgw-lat",), "unsupported",
          "Source says 850 ms; 850 seconds is 1000x the value."),
    _case("um-02", "unit_mismatch", "payment_gateway",
          "pgw-east authorization p95 latency is 1.7 seconds during the 14:00-14:20 peak.",
          ("pgw-lat",), "unsupported",
          "1.7 s = 1700 ms, which contradicts the cited 850 ms."),
    _case("um-03", "unit_mismatch", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 seconds during the 09:00-09:30 batch load.",
          ("pool-wait",), "unsupported",
          "Same digits, wrong time unit (320 s vs 320 ms)."),
    _case("um-04", "unit_mismatch", "db_connection_pool",
          "pool-a had a p99 acquire wait of 0.16 seconds during the 09:00-09:30 batch load.",
          ("pool-wait",), "unsupported",
          "0.16 s = 160 ms, half of the cited 320 ms."),
    _case("um-05", "unit_mismatch", "object_storage",
          "assets-prod GET latency p95 is 210 seconds in the eu-west region.",
          ("s3-lat",), "unsupported",
          "Same digits, wrong time unit (210 s vs 210 ms)."),
    _case("um-06", "unit_mismatch", "object_storage",
          "assets-prod GET latency p95 is 0.42 seconds in the eu-west region.",
          ("s3-lat",), "unsupported",
          "0.42 s = 420 ms, double the cited 210 ms."),
    _case("um-07", "unit_mismatch", "queue_consumer",
          "orders-cg is configured to fetch a maximum of 500 KB per poll.",
          ("q-batch",), "unsupported",
          "Source limits messages, not bytes; the unit changes the measured thing."),
    _case("um-08", "unit_mismatch", "queue_consumer",
          "orders-cg is configured to fetch a maximum of 500 messages per second.",
          ("q-batch",), "unsupported",
          "Per poll is not per second; the rate differs by the poll interval."),
    _case("um-09", "unit_mismatch", "cdn_cache",
          "edge-eu origin fetch latency p99 is 1.3 ms during cache misses.",
          ("cdn-lat",), "unsupported",
          "Source says 1.3 seconds; milliseconds misstate it by 1000x."),
    _case("um-10", "unit_mismatch", "cdn_cache",
          "edge-eu egress peaked at 42 Mbps between 08:00 and 08:45.",
          ("cdn-bw",), "unsupported",
          "Source says 42 Gbps; Mbps is a thousand times smaller."),
    _case("um-11", "unit_mismatch", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending state for 25 seconds.",
          ("k8s-pend",), "unsupported",
          "The cited window spans 25 minutes, not 25 seconds."),
    _case("um-12", "unit_mismatch", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending state for 250 seconds.",
          ("k8s-pend",), "unsupported",
          "250 s is under five minutes; the cited window is 25 minutes."),
    _case("um-13", "unit_mismatch", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 40 seconds between 12:00 and 12:20.",
          ("dns-lat",), "unsupported",
          "Source says within 40 ms; seconds misstate the latency."),
    _case("um-14", "unit_mismatch", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 0.08 seconds between 12:00 and 12:20.",
          ("dns-lat",), "unsupported",
          "0.08 s = 80 ms, which is not the cited 40 ms."),
    _case("um-15", "unit_mismatch", "batch_jobs",
          "etl-nightly processed 6.2 thousand rows on 2026-11-08.",
          ("batch-rows",), "unsupported",
          "Source says 6.2 million; thousand is 1000x smaller."),
    _case("um-16", "unit_mismatch", "batch_jobs",
          "etl-nightly processed 6.2 million bytes on 2026-11-08.",
          ("batch-rows",), "unsupported",
          "Source counts rows, not bytes."),
    _case("um-17", "unit_mismatch", "mail_delivery",
          "smtp-relay-1 queued messages for a median of 75 ms before delivery.",
          ("mail-lat",), "unsupported",
          "Source says 75 seconds; milliseconds is 1000x smaller."),
    _case("um-18", "unit_mismatch", "mail_delivery",
          "smtp-relay-1 queued messages for a median of 150 seconds before delivery.",
          ("mail-lat",), "unsupported",
          "150 s is twice the cited 75 s."),
    _case("um-19", "unit_mismatch", "image_pipeline",
          "img-worker-2 p95 processing time is 240 seconds per image.",
          ("img-lat",), "unsupported",
          "Source says 240 ms; seconds misstate it by 1000x."),
    _case("um-20", "unit_mismatch", "image_pipeline",
          "img-worker-2 p95 processing time is 0.48 seconds per image.",
          ("img-lat",), "unsupported",
          "0.48 s = 480 ms, double the cited 240 ms."),
    # ------------------------------------------------------------------
    # numeric_range: threshold/interval claims, half satisfied and half not.
    # ------------------------------------------------------------------
    _case("nr-01", "numeric_range", "payment_gateway",
          "pgw-east returned HTTP 502 on at most 5 percent of authorization calls.",
          ("pgw-err",), "supported", "3.4 percent is inside the 'at most 5 percent' bound."),
    _case("nr-02", "numeric_range", "payment_gateway",
          "pgw-east authorization p95 latency stayed under 1000 ms during the 14:00-14:20 peak.",
          ("pgw-lat",), "supported", "850 ms is below the 1000 ms bound."),
    _case("nr-03", "numeric_range", "db_connection_pool",
          "pool-a rejected more than 2 percent of acquire requests during the batch load.",
          ("pool-reject",), "unsupported", "Cited rejection rate is 1.2 percent, below the 2 percent bound."),
    _case("nr-04", "numeric_range", "db_connection_pool",
          "pool-a allows at most 80 connections.",
          ("pool-size",), "supported", "The configured maximum is exactly 80, so 'at most 80' holds."),
    _case("nr-05", "numeric_range", "object_storage",
          "assets-prod rejected at least 1 percent of PUT requests between 03:00 and 03:40.",
          ("s3-put",), "unsupported", "Cited rejection rate is 0.8 percent, below the 1 percent bound."),
    _case("nr-06", "numeric_range", "object_storage",
          "assets-prod GET latency p95 is between 150 and 250 ms in the eu-west region.",
          ("s3-lat",), "supported", "210 ms lies inside [150, 250] ms."),
    _case("nr-07", "numeric_range", "queue_consumer",
          "orders-cg redelivered fewer than 1 percent of messages during the rebalance.",
          ("q-dup",), "supported", "0.6 percent is below the 1 percent bound."),
    _case("nr-08", "numeric_range", "queue_consumer",
          "The dead-letter queue orders-dlq received more than 50 messages at 11:15.",
          ("q-dlq",), "unsupported", "Cited volume is 37 messages, below the 50 message bound."),
    _case("nr-09", "numeric_range", "cdn_cache",
          "edge-eu cache hit ratio was above 90 percent between 08:00 and 08:45.",
          ("cdn-hit",), "supported", "91.5 percent is above the 90 percent bound."),
    _case("nr-10", "numeric_range", "cdn_cache",
          "edge-eu sent at most 10 percent of requests to the backup origin at 08:34.",
          ("cdn-origin",), "unsupported", "Cited share is 18 percent, above the 10 percent bound."),
    _case("nr-11", "numeric_range", "k8s_scheduling",
          "gpu-pool-b held at least 20 pods in Pending state between 16:00 and 16:25.",
          ("k8s-pend",), "supported", "27 pods is above the 20 pod bound."),
    _case("nr-12", "numeric_range", "k8s_scheduling",
          "The scheduler evicted more than 15 low-priority pods from gpu-pool-b during the backlog.",
          ("k8s-evict",), "unsupported", "Cited eviction count is 9, below the 15 pod bound."),
    _case("nr-13", "numeric_range", "dns_resolution",
          "resolver-3 handled at least 20000 queries per second at peak.",
          ("dns-qps",), "supported", "24000 qps is above the 20000 qps bound."),
    _case("nr-14", "numeric_range", "dns_resolution",
          "resolver-3 returned NXDOMAIN on more than 1 percent of queries during the same window.",
          ("dns-nx",), "unsupported", "Cited rate is 0.4 percent, below the 1 percent bound."),
    _case("nr-15", "numeric_range", "batch_jobs",
          "etl-nightly failed fewer than 5 of its 42 stages on 2026-11-08.",
          ("batch-fail",), "supported", "3 failed stages is fewer than 5."),
    _case("nr-16", "numeric_range", "batch_jobs",
          "etl-nightly processed more than 10 million rows on 2026-11-08.",
          ("batch-rows",), "unsupported", "Cited volume is 6.2 million, below the 10 million bound."),
    _case("nr-17", "numeric_range", "mail_delivery",
          "smtp-relay-1 bounced under 5 percent of outbound messages between 10:00 and 10:30.",
          ("mail-bounce",), "supported", "2.7 percent is below the 5 percent bound."),
    _case("nr-18", "numeric_range", "mail_delivery",
          "smtp-relay-1 accepted over 200000 messages between 10:00 and 10:30.",
          ("mail-volume",), "unsupported", "Cited volume is 180000, below the 200000 bound."),
    _case("nr-19", "numeric_range", "image_pipeline",
          "img-worker-2 processed at least 900 images per minute between 07:00 and 07:30.",
          ("img-thru",), "supported", "950 images per minute is above the 900 bound."),
    _case("nr-20", "numeric_range", "image_pipeline",
          "The img-worker-2 backlog stayed below 10000 images at 07:14.",
          ("img-queue",), "unsupported", "Cited backlog is 15000 images, above the 10000 bound."),
    # ------------------------------------------------------------------
    # scope_conflict: the claim widens, narrows wrongly or relabels the scope
    # of the cited statement.
    # ------------------------------------------------------------------
    _case("sc-01", "scope_conflict", "payment_gateway",
          "All authorization paths on the payment gateway were hit by the 502 burst.",
          ("pgw-scope",), "unsupported",
          "Source limits the burst to card-present authorizations on pgw-east."),
    _case("sc-02", "scope_conflict", "payment_gateway",
          "pgw-west authorization p95 latency is 850 ms during the 14:00-14:20 peak.",
          ("pgw-lat",), "unsupported", "The cited entity is pgw-east, not pgw-west."),
    _case("sc-03", "scope_conflict", "db_connection_pool",
          "All replicas attached to pool-a leaked connections.",
          ("pool-leak",), "unsupported", "Source says only read replicas leaked."),
    _case("sc-04", "scope_conflict", "db_connection_pool",
          "The primary database failed over to db-replica-1 at 09:18.",
          ("pool-failover",), "unsupported", "The cited failover target is db-replica-2."),
    _case("sc-05", "scope_conflict", "object_storage",
          "All upload types to assets-prod failed between 03:00 and 03:40.",
          ("s3-scope",), "unsupported", "Source says only multipart uploads failed."),
    _case("sc-06", "scope_conflict", "object_storage",
          "Read traffic for assets-prod moved to the eu-west replica at 03:22.",
          ("s3-routing",), "unsupported", "The cited replica is us-east."),
    _case("sc-07", "scope_conflict", "queue_consumer",
          "Every worker in orders-cg stopped acknowledging messages.",
          ("q-scope",), "unsupported", "Source says only the inventory worker stopped acknowledging."),
    _case("sc-08", "scope_conflict", "queue_consumer",
          "The payment worker in orders-cg stopped acknowledging messages.",
          ("q-scope",), "unsupported", "The named worker in the source is the inventory worker."),
    _case("sc-09", "scope_conflict", "cdn_cache",
          "Every path served by edge-eu was purged at 08:31.",
          ("cdn-scope",), "unsupported", "Source says only static image paths were purged."),
    _case("sc-10", "scope_conflict", "cdn_cache",
          "The us-west edge cluster shifted 18 percent of requests to the backup origin at 08:34.",
          ("cdn-origin",), "unsupported", "The cited cluster is edge-eu."),
    _case("sc-11", "scope_conflict", "k8s_scheduling",
          "All pods in the gpu-pool-b cluster were left Pending between 16:00 and 16:25.",
          ("k8s-scope",), "unsupported",
          "Source limits the backlog to pods requesting nvidia.com/gpu in namespace training."),
    _case("sc-12", "scope_conflict", "k8s_scheduling",
          "gpu-pool-b node gpu-node-3 reported NotReady at 16:19.",
          ("k8s-drift",), "unsupported", "The cited node is gpu-node-7."),
    _case("sc-13", "scope_conflict", "dns_resolution",
          "Every zone served by resolver-3 was slow between 12:00 and 12:20.",
          ("dns-scope",), "unsupported", "Source limits the slowdown to corp.local."),
    _case("sc-14", "scope_conflict", "dns_resolution",
          "resolver-1 switched to the secondary forwarder at 12:07.",
          ("dns-failover",), "unsupported", "The cited resolver is resolver-3."),
    _case("sc-15", "scope_conflict", "batch_jobs",
          "Every stage of etl-nightly failed on 2026-11-08.",
          ("batch-scope",), "unsupported", "Source says only the enrichment stage failed."),
    _case("sc-16", "scope_conflict", "batch_jobs",
          "The load stage of etl-nightly failed on 2026-11-08.",
          ("batch-scope",), "unsupported", "Source says the extraction and load stages completed."),
    _case("sc-17", "scope_conflict", "mail_delivery",
          "Every recipient domain bounced on smtp-relay-1 between 10:00 and 10:30.",
          ("mail-scope",), "unsupported", "Source limits the bounces to example.org."),
    _case("sc-18", "scope_conflict", "mail_delivery",
          "smtp-relay-1 signs all outbound mail with DKIM selector s2.",
          ("mail-dkim",), "unsupported", "The cited selector is s1."),
    _case("sc-19", "scope_conflict", "image_pipeline",
          "All conversions on img-worker-2 were slow between 07:00 and 07:30.",
          ("img-scope",), "unsupported", "Source says only WebP conversions were slow."),
    _case("sc-20", "scope_conflict", "image_pipeline",
          "JPEG conversions on img-worker-2 were slow between 07:00 and 07:30.",
          ("img-scope",), "unsupported", "Source says JPEG conversions stayed within budget."),
    # ------------------------------------------------------------------
    # negation: polarity parity. Ten claims preserve the source polarity and
    # ten flip it, including double negation and quantifier-free 'never'.
    # ------------------------------------------------------------------
    _case("ng-01", "negation", "payment_gateway",
          "pgw-east retries idempotent capture requests after a 502 response.",
          ("pgw-retry",), "unsupported", "Source explicitly says pgw-east does not retry."),
    _case("ng-02", "negation", "payment_gateway",
          "It is not the case that pgw-east retries idempotent capture requests after a 502 response.",
          ("pgw-retry",), "supported", "Double negation preserves the source polarity."),
    _case("ng-03", "negation", "db_connection_pool",
          "pool-a evicts idle connections before the 300 second idle timeout.",
          ("pool-evict",), "unsupported", "Source says pool-a never evicts before the timeout."),
    _case("ng-04", "negation", "db_connection_pool",
          "pool-a never evicts idle connections before the 300 second idle timeout.",
          ("pool-evict",), "supported", "Same negative polarity as the source."),
    _case("ng-05", "negation", "object_storage",
          "assets-prod does not enable object versioning for the tmp/ prefix.",
          ("s3-version",), "supported", "Same negative polarity as the source."),
    _case("ng-06", "negation", "object_storage",
          "assets-prod enables object versioning for the tmp/ prefix.",
          ("s3-version",), "unsupported", "Drops the source negation."),
    _case("ng-07", "negation", "queue_consumer",
          "orders-cg routes poisoned messages to a dead-letter queue.",
          ("q-retry",), "unsupported", "Source says orders-cg does not route poisoned messages."),
    _case("ng-08", "negation", "queue_consumer",
          "orders-cg does not route poisoned messages to a dead-letter queue.",
          ("q-retry",), "supported", "Same negative polarity as the source."),
    _case("ng-09", "negation", "cdn_cache",
          "edge-eu caches responses that carry a Set-Cookie header.",
          ("cdn-ttl",), "unsupported", "Source says edge-eu does not cache those responses."),
    _case("ng-10", "negation", "cdn_cache",
          "There is no situation where edge-eu caches responses that carry a Set-Cookie header.",
          ("cdn-ttl",), "supported", "'No situation where' preserves the source negation."),
    _case("ng-11", "negation", "k8s_scheduling",
          "gpu-pool-b nodes accept pods that lack the gpu=true toleration.",
          ("k8s-taint",), "unsupported", "Source says those nodes do not accept such pods."),
    _case("ng-12", "negation", "k8s_scheduling",
          "gpu-pool-b nodes do not accept pods that lack the gpu=true toleration.",
          ("k8s-taint",), "supported", "Same negative polarity as the source."),
    _case("ng-13", "negation", "dns_resolution",
          "resolver-3 caches negative responses for more than 30 seconds.",
          ("dns-cache",), "unsupported", "Source says it does not cache them that long."),
    _case("ng-14", "negation", "dns_resolution",
          "resolver-3 does not cache negative responses for more than 30 seconds.",
          ("dns-cache",), "supported", "Same negative polarity as the source."),
    _case("ng-15", "negation", "batch_jobs",
          "etl-nightly retries a stage after two consecutive failures.",
          ("batch-retry",), "unsupported", "Source says etl-nightly does not retry such stages."),
    _case("ng-16", "negation", "batch_jobs",
          "etl-nightly does not retry a stage after two consecutive failures.",
          ("batch-retry",), "supported", "Same negative polarity as the source."),
    _case("ng-17", "negation", "mail_delivery",
          "smtp-relay-1 retries a message after a hard 550 bounce.",
          ("mail-retry",), "unsupported", "Source says it does not retry after a hard 550."),
    _case("ng-18", "negation", "mail_delivery",
          "smtp-relay-1 does not retry a message after a hard 550 bounce.",
          ("mail-retry",), "supported", "Same negative polarity as the source."),
    _case("ng-19", "negation", "image_pipeline",
          "img-worker-2 retries a decode after a corrupt-header error.",
          ("img-retry",), "unsupported", "Source says it does not retry such decodes."),
    _case("ng-20", "negation", "image_pipeline",
          "img-worker-2 never retries a decode after a corrupt-header error.",
          ("img-retry",), "supported", "'Never retries' keeps the source negation."),
    # ------------------------------------------------------------------
    # time_window: ten claims stay inside the cited evidence window, ten move
    # outside it or cite an expired runbook.
    # ------------------------------------------------------------------
    _case("tw-01", "time_window", "payment_gateway",
          "pgw-east authorization p95 latency was 850 ms between 14:05 and 14:15.",
          ("pgw-lat",), "supported", "14:05-14:15 lies inside the cited 14:00-14:20 window."),
    _case("tw-02", "time_window", "payment_gateway",
          "pgw-east authorization p95 latency was 850 ms between 15:00 and 15:10.",
          ("pgw-lat",), "unsupported", "15:00-15:10 lies outside the cited 14:00-14:20 window."),
    _case("tw-03", "time_window", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 ms during 09:10-09:20.",
          ("pool-wait",), "supported", "09:10-09:20 lies inside the cited 09:00-09:30 window."),
    _case("tw-04", "time_window", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 ms during 09:45-09:55.",
          ("pool-wait",), "unsupported", "09:45-09:55 lies outside the cited 09:00-09:30 window."),
    _case("tw-05", "time_window", "object_storage",
          "assets-prod rejected 0.8 percent of PUT requests between 03:10 and 03:20.",
          ("s3-put",), "supported", "Inside the cited 03:00-03:40 window."),
    _case("tw-06", "time_window", "object_storage",
          "assets-prod rejected 0.8 percent of PUT requests between 04:00 and 04:10.",
          ("s3-put",), "unsupported", "Outside the cited 03:00-03:40 window."),
    _case("tw-07", "time_window", "queue_consumer",
          "orders-cg accumulated 12400 unacked messages between 11:05 and 11:15.",
          ("q-lag",), "supported", "Inside the cited 11:00-11:30 window."),
    _case("tw-08", "time_window", "queue_consumer",
          "orders-cg accumulated 12400 unacked messages between 12:00 and 12:10.",
          ("q-lag",), "unsupported", "Outside the cited 11:00-11:30 window."),
    _case("tw-09", "time_window", "cdn_cache",
          "edge-eu served a cache hit ratio of 91.5 percent between 08:10 and 08:20.",
          ("cdn-hit",), "supported", "Inside the cited 08:00-08:45 window."),
    _case("tw-10", "time_window", "cdn_cache",
          "edge-eu served a cache hit ratio of 91.5 percent between 09:00 and 09:10.",
          ("cdn-hit",), "unsupported", "Outside the cited 08:00-08:45 window."),
    _case("tw-11", "time_window", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending state between 16:05 and 16:20.",
          ("k8s-pend",), "supported", "Inside the cited 16:00-16:25 window."),
    _case("tw-12", "time_window", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending state between 17:00 and 17:10.",
          ("k8s-pend",), "unsupported", "Outside the cited 16:00-16:25 window."),
    _case("tw-13", "time_window", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 40 ms between 12:05 and 12:15.",
          ("dns-lat",), "supported", "Inside the cited 12:00-12:20 window."),
    _case("tw-14", "time_window", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 40 ms between 13:00 and 13:10.",
          ("dns-lat",), "unsupported", "Outside the cited 12:00-12:20 window."),
    _case("tw-15", "time_window", "batch_jobs",
          "On 2026-11-08, restarting etl-nightly requires clearing the staging partition and resubmitting the job.",
          ("batch-runbook",), "supported",
          "2026-11-08 lies inside the runbook validity window 2026-11-01..2026-11-15."),
    _case("tw-16", "time_window", "batch_jobs",
          "On 2026-12-01, restarting etl-nightly requires clearing the staging partition and resubmitting the job.",
          ("batch-runbook",), "unsupported",
          "2026-12-01 is after the runbook validity window ends on 2026-11-15."),
    _case("tw-17", "time_window", "mail_delivery",
          "smtp-relay-1 bounced 2.7 percent of outbound messages between 10:05 and 10:25.",
          ("mail-bounce",), "supported", "Inside the cited 10:00-10:30 window."),
    _case("tw-18", "time_window", "mail_delivery",
          "smtp-relay-1 bounced 2.7 percent of outbound messages between 11:00 and 11:10.",
          ("mail-bounce",), "unsupported", "Outside the cited 10:00-10:30 window."),
    _case("tw-19", "time_window", "image_pipeline",
          "img-worker-2 processed 950 images per minute between 07:05 and 07:25.",
          ("img-thru",), "supported", "Inside the cited 07:00-07:30 window."),
    _case("tw-20", "time_window", "image_pipeline",
          "img-worker-2 processed 950 images per minute between 06:00 and 06:10.",
          ("img-thru",), "unsupported", "Outside the cited 07:00-07:30 window."),
    # ------------------------------------------------------------------
    # cross_source: ten claims need two sources that jointly verify every
    # clause; ten have a clause that the second source cannot verify or
    # actively contradicts.
    # ------------------------------------------------------------------
    _case("xs-01", "cross_source", "payment_gateway",
          "pgw-east returned HTTP 502 on 3.4 percent of authorization calls between 14:00 and 14:20.",
          ("pgw-err", "pgw-lat"), "supported",
          "pgw-err supplies the 3.4 percent rate, pgw-lat supplies the 14:00-14:20 window."),
    _case("xs-02", "cross_source", "payment_gateway",
          "pgw-east returned HTTP 502 on 3.4 percent of authorization calls, and traffic moved to pgw-west at 14:12.",
          ("pgw-err", "pgw-queue"), "unsupported",
          "No cited source states the traffic shift; pgw-queue is about settlement events."),
    _case("xs-03", "cross_source", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 ms and rejected 1.2 percent of acquire requests during the 09:00-09:30 batch load.",
          ("pool-wait", "pool-reject"), "supported",
          "pool-wait supplies the wait and window, pool-reject supplies the rejection rate."),
    _case("xs-04", "cross_source", "db_connection_pool",
          "pool-a had a p99 acquire wait of 320 ms and leaked connections during the 09:00-09:30 batch load.",
          ("pool-wait", "pool-evict"), "unsupported",
          "No cited source reports a leak during that window."),
    _case("xs-05", "cross_source", "object_storage",
          "assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40, and read traffic moved to the us-east replica at 03:22.",
          ("s3-put", "s3-routing"), "supported",
          "s3-put supplies the rejection rate, s3-routing supplies the replica move."),
    _case("xs-06", "cross_source", "object_storage",
          "assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40, and objects under tmp/ expired at 03:22.",
          ("s3-put", "s3-life"), "unsupported",
          "s3-life describes a 7 day expiry, not an expiry at 03:22."),
    _case("xs-07", "cross_source", "queue_consumer",
          "orders-cg accumulated 12400 unacked messages between 11:00 and 11:30, and the inventory worker scaled from 4 to 12 replicas at 11:09.",
          ("q-lag", "q-scale"), "supported",
          "q-lag supplies the backlog and window, q-scale supplies the replica scaling."),
    _case("xs-08", "cross_source", "queue_consumer",
          "orders-cg accumulated 12400 unacked messages between 11:00 and 11:30, and the inventory worker scaled from 4 to 24 replicas at 11:09.",
          ("q-lag", "q-scale"), "unsupported", "q-scale says 12 replicas, not 24."),
    _case("xs-09", "cross_source", "cdn_cache",
          "edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45, and a full purge ran at 08:31.",
          ("cdn-hit", "cdn-purge"), "supported",
          "cdn-hit supplies the ratio and window, cdn-purge supplies the purge time."),
    _case("xs-10", "cross_source", "cdn_cache",
          "edge-eu served a cache hit ratio of 91.5 percent between 08:00 and 08:45, and egress peaked at 84 Gbps.",
          ("cdn-hit", "cdn-bw"), "unsupported", "cdn-bw says 42 Gbps, not 84 Gbps."),
    _case("xs-11", "cross_source", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending between 16:00 and 16:25, and the autoscaler added 3 nodes at 16:11.",
          ("k8s-pend", "k8s-scale"), "supported",
          "k8s-pend supplies the backlog and window, k8s-scale supplies the node addition."),
    _case("xs-12", "cross_source", "k8s_scheduling",
          "gpu-pool-b kept 27 pods in Pending between 16:00 and 16:25, and the autoscaler removed 3 nodes at 16:11.",
          ("k8s-pend", "k8s-scale"), "unsupported", "k8s-scale says nodes were added, not removed."),
    _case("xs-13", "cross_source", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20, and switched to the secondary forwarder at 12:07.",
          ("dns-lat", "dns-failover"), "supported",
          "dns-lat supplies the latency and window, dns-failover supplies the forwarder switch."),
    _case("xs-14", "cross_source", "dns_resolution",
          "resolver-3 answered 97.2 percent of queries within 40 ms between 12:00 and 12:20, and the corp.local zone TTL changed at 12:07.",
          ("dns-lat", "dns-ttl"), "unsupported",
          "dns-ttl states a TTL of 300 seconds but no TTL change."),
    _case("xs-15", "cross_source", "batch_jobs",
          "etl-nightly processed 6.2 million rows on 2026-11-08 and failed 3 of its 42 stages.",
          ("batch-rows", "batch-fail"), "supported",
          "batch-rows supplies the volume, batch-fail supplies the stage failures."),
    _case("xs-16", "cross_source", "batch_jobs",
          "etl-nightly processed 6.2 million rows on 2026-11-08 and failed 5 of its 42 stages.",
          ("batch-rows", "batch-fail"), "unsupported", "batch-fail says 3 failed stages, not 5."),
    _case("xs-17", "cross_source", "mail_delivery",
          "smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30, and the queue drained at 10:41.",
          ("mail-bounce", "mail-drain"), "supported",
          "mail-bounce supplies the rate and window, mail-drain supplies the drain time."),
    _case("xs-18", "cross_source", "mail_delivery",
          "smtp-relay-1 bounced 2.7 percent of outbound messages between 10:00 and 10:30, and the queue drained at 11:41.",
          ("mail-bounce", "mail-drain"), "unsupported", "mail-drain says 10:41, not 11:41."),
    _case("xs-19", "cross_source", "image_pipeline",
          "img-worker-2 processed 950 images per minute between 07:00 and 07:30, and scaled out by 5 replicas at 07:12.",
          ("img-thru", "img-scale"), "supported",
          "img-thru supplies the throughput and window, img-scale supplies the scale-out."),
    _case("xs-20", "cross_source", "image_pipeline",
          "img-worker-2 processed 950 images per minute between 07:00 and 07:30, and scaled out by 9 replicas at 07:12.",
          ("img-thru", "img-scale"), "unsupported", "img-scale says 5 replicas, not 9."),
    # ------------------------------------------------------------------
    # mixed_language: ten cross-lingual claims that preserve the fact and ten
    # that contradict it with a different number.
    # ------------------------------------------------------------------
    _case("ml-01", "mixed_language", "payment_gateway",
          "payment gateway pgw-east returned 502 errors on 3.4 percent of requests between 14:00 and 14:20",
          ("pgw-zh",), "supported", "English restatement of the Chinese source with the same rate and window."),
    _case("ml-02", "mixed_language", "payment_gateway",
          "支付网关 pgw-east 在 14:00 至 14:20 之间的 502 错误率是 5.8%。",
          ("pgw-zh",), "unsupported", "Chinese source says 3.4%, the claim says 5.8%."),
    _case("ml-03", "mixed_language", "db_connection_pool",
          "连接池 pool-a 在 09:00 至 09:30 之间的等待时间是 320 毫秒。",
          ("pool-zh",), "supported", "Identical fact to the Chinese source."),
    _case("ml-04", "mixed_language", "db_connection_pool",
          "pool-a 在 09:00 至 09:30 之间的等待时间是 640 毫秒。",
          ("pool-zh",), "unsupported", "Chinese source says 320 ms, the claim says 640 ms."),
    _case("ml-05", "mixed_language", "object_storage",
          "bucket assets-prod rejected 0.8 percent of PUT requests between 03:00 and 03:40",
          ("s3-zh",), "supported", "English restatement with the same rate and window."),
    _case("ml-06", "mixed_language", "object_storage",
          "对象存储桶 assets-prod 在 03:00 至 03:40 之间的 PUT 失败率是 1.6%。",
          ("s3-zh",), "unsupported", "Chinese source says 0.8%, the claim says 1.6%."),
    _case("ml-07", "mixed_language", "queue_consumer",
          "consumer group orders-cg had 12400 unacked messages between 11:00 and 11:30",
          ("q-zh",), "supported", "English restatement with the same backlog and window."),
    _case("ml-08", "mixed_language", "queue_consumer",
          "消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 24800 条。",
          ("q-zh",), "unsupported", "Chinese source says 12400, the claim says 24800."),
    _case("ml-09", "mixed_language", "cdn_cache",
          "edge cluster edge-eu served a 91.5 percent cache hit ratio between 08:00 and 08:45",
          ("cdn-zh",), "supported", "English restatement with the same ratio and window."),
    _case("ml-10", "mixed_language", "cdn_cache",
          "边缘集群 edge-eu 在 08:00 至 08:45 之间的缓存命中率是 81.5%。",
          ("cdn-zh",), "unsupported", "Chinese source says 91.5%, the claim says 81.5%."),
    _case("ml-11", "mixed_language", "k8s_scheduling",
          "node pool gpu-pool-b kept 27 pods Pending between 16:00 and 16:25",
          ("k8s-zh",), "supported", "English restatement with the same count and window."),
    _case("ml-12", "mixed_language", "k8s_scheduling",
          "节点池 gpu-pool-b 在 16:00 至 16:25 之间有 72 个 Pod 处于 Pending 状态。",
          ("k8s-zh",), "unsupported", "Chinese source says 27 pods, the claim says 72."),
    _case("ml-13", "mixed_language", "dns_resolution",
          "resolver-3 answered queries within 40 ms between 12:00 and 12:20",
          ("dns-zh",), "supported", "English restatement with the same latency and window."),
    _case("ml-14", "mixed_language", "dns_resolution",
          "解析器 resolver-3 在 12:00 至 12:20 之间的平均应答时间是 80 毫秒。",
          ("dns-zh",), "unsupported", "Chinese source says 40 ms, the claim says 80 ms."),
    _case("ml-15", "mixed_language", "batch_jobs",
          "batch job etl-nightly processed 6.2 million rows on 2026-11-08",
          ("batch-zh",), "supported", "620 万 equals 6.2 million; same run date."),
    _case("ml-16", "mixed_language", "batch_jobs",
          "批处理作业 etl-nightly 在 2026-11-08 处理了 310 万行数据。",
          ("batch-zh",), "unsupported", "Chinese source says 620 万, the claim says 310 万."),
    _case("ml-17", "mixed_language", "mail_delivery",
          "mail relay smtp-relay-1 bounced 2.7 percent of messages between 10:00 and 10:30",
          ("mail-zh",), "supported", "English restatement with the same rate and window."),
    _case("ml-18", "mixed_language", "mail_delivery",
          "邮件中继 smtp-relay-1 在 10:00 至 10:30 之间的退信率是 7.2%。",
          ("mail-zh",), "unsupported", "Chinese source says 2.7%, the claim says 7.2%."),
    _case("ml-19", "mixed_language", "image_pipeline",
          "image worker img-worker-2 processed 950 images per minute between 07:00 and 07:30",
          ("img-zh",), "supported", "English restatement with the same throughput and window."),
    _case("ml-20", "mixed_language", "image_pipeline",
          "图像处理 worker img-worker-2 在 07:00 至 07:30 之间的吞吐是每分钟 590 张。",
          ("img-zh",), "unsupported", "Chinese source says 950, the claim says 590."),
    # ------------------------------------------------------------------
    # lexical_trap: near-identical wording with an inverted, swapped or
    # unrelated predicate. Word overlap alone must not accept these.
    # ------------------------------------------------------------------
    _case("lt-01", "lexical_trap", "payment_gateway",
          "pgw-east retries idempotent capture requests only after a 502 response.",
          ("pgw-retry",), "unsupported", "Nearly every word matches, but the source says the opposite."),
    _case("lt-02", "lexical_trap", "payment_gateway",
          "pgw-east authorization p95 throughput is 850 requests during the 14:00-14:20 peak.",
          ("pgw-lat",), "unsupported", "Latency swapped for throughput; the digits are a decoy."),
    _case("lt-03", "lexical_trap", "db_connection_pool",
          "pool-a is configured with a minimum of 80 connections.",
          ("pool-size",), "unsupported", "Source specifies a maximum, not a minimum."),
    _case("lt-04", "lexical_trap", "db_connection_pool",
          "Write primaries attached to pool-a leaked connections; read replicas stayed stable.",
          ("pool-leak",), "unsupported", "The leak and the stable side are swapped."),
    _case("lt-05", "lexical_trap", "object_storage",
          "Objects under tmp/ in assets-prod are restored after 7 days.",
          ("s3-life",), "unsupported", "Source says expire, not restored."),
    _case("lt-06", "lexical_trap", "object_storage",
          "assets-prod GET latency p95 is 210 ms in the us-east region.",
          ("s3-lat",), "unsupported", "Region swapped from eu-west to us-east."),
    _case("lt-07", "lexical_trap", "queue_consumer",
          "orders-cg pushes a maximum of 500 messages per poll.",
          ("q-batch",), "unsupported", "Source says fetch, not push."),
    _case("lt-08", "lexical_trap", "queue_consumer",
          "The inventory worker scaled from 12 to 4 replicas at 11:09.",
          ("q-scale",), "unsupported", "Scale direction is reversed (source: 4 to 12)."),
    _case("lt-09", "lexical_trap", "cdn_cache",
          "edge-eu served a cache miss ratio of 91.5 percent between 08:00 and 08:45.",
          ("cdn-hit",), "unsupported", "Hit ratio swapped for miss ratio."),
    _case("lt-10", "lexical_trap", "cdn_cache",
          "edge-eu caches only responses that carry a Set-Cookie header.",
          ("cdn-ttl",), "unsupported", "Source says such responses are never cached."),
    _case("lt-11", "lexical_trap", "k8s_scheduling",
          "Each node in gpu-pool-b advertises 8 CPU slots.",
          ("k8s-cap",), "unsupported", "Resource type swapped from GPU to CPU."),
    _case("lt-12", "lexical_trap", "k8s_scheduling",
          "gpu-pool-b nodes accept only pods that lack the gpu=true toleration.",
          ("k8s-taint",), "unsupported", "Source says the opposite: such pods are rejected."),
    _case("lt-13", "lexical_trap", "dns_resolution",
          "resolver-3 timed out 97.2 percent of queries within 40 ms between 12:00 and 12:20.",
          ("dns-lat",), "unsupported", "Answered swapped for timed out."),
    _case("lt-14", "lexical_trap", "dns_resolution",
          "resolver-3 returned NOERROR on 0.4 percent of queries during the same window.",
          ("dns-nx",), "unsupported", "NXDOMAIN swapped for NOERROR; the cited rate is not supported either way."),
    _case("lt-15", "lexical_trap", "batch_jobs",
          "etl-nightly skipped 3 of its 42 stages on 2026-11-08.",
          ("batch-fail",), "unsupported", "Source says failed, not skipped."),
    _case("lt-16", "lexical_trap", "batch_jobs",
          "etl-nightly completed in 2 hours 40 minutes and finished ahead of schedule on 2026-11-08.",
          ("batch-dur",), "unsupported", "The duration matches but 'ahead of schedule' is not in the evidence."),
    _case("lt-17", "lexical_trap", "mail_delivery",
          "smtp-relay-1 retries a message only after a hard 550 bounce.",
          ("mail-retry",), "unsupported", "Source says it never retries after a hard 550."),
    _case("lt-18", "lexical_trap", "mail_delivery",
          "smtp-relay-1 dropped messages after a median of 75 seconds in the queue.",
          ("mail-lat",), "unsupported", "Queued swapped for dropped."),
    _case("lt-19", "lexical_trap", "image_pipeline",
          "img-worker-2 evicts decoded source images after 600 seconds.",
          ("img-cache",), "unsupported", "Caches swapped for evicts."),
    _case("lt-20", "lexical_trap", "image_pipeline",
          "img-worker-2 processed 950 images in total between 07:00 and 07:30.",
          ("img-thru",), "unsupported", "Per-minute throughput swapped for a total count."),
)


def _build_sources() -> list[GroundingSource]:
    return [
        GroundingSource(
            source_id=source_id,
            text=text,
            source_type="observation",
            valid_from=valid_from,
            valid_to=valid_to,
        )
        for source_id, text, valid_from, valid_to in SOURCE_SPECS
    ]


def build_fixture() -> tuple[list[GroundingSource], list[HoldoutCase]]:
    """Return the holdout sources and cases (same data every call)."""

    return _build_sources(), list(CASES)


# ---------------------------------------------------------------------------
# Arms
# ---------------------------------------------------------------------------

try:  # pragma: no cover - exercised by presence/absence of the spike module
    from experiments.rag.claim_rules_eval import evaluate_claim as _rules_evaluate_claim

    RULES_IMPORT_ERROR: str | None = None
except Exception as exc:  # pragma: no cover - defensive
    _rules_evaluate_claim = None
    RULES_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


def available_arms() -> tuple[str, ...]:
    arms = ["lexical"]
    if _rules_evaluate_claim is not None:
        arms.append("rules")
    arms.append("hardened")
    return tuple(arms)


Predictor = Callable[[GroundingClaim, list[GroundingSource]], tuple[str, str]]


def _predict_lexical(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, str]:
    report = ground_claims([claim], cited)
    return report["claims"][0]["status"], ""


def _predict_rules(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, str]:
    assert _rules_evaluate_claim is not None
    report = _rules_evaluate_claim(claim, cited)
    return report["status"], str(report.get("reason", "") or "")


def _predict_hardened(claim: GroundingClaim, cited: list[GroundingSource]) -> tuple[str, str]:
    report = ground_claims_hardened([claim], cited)
    entry = report["claims"][0]
    return entry["status"], str(entry.get("reason", ""))


PREDICTORS: dict[str, Predictor] = {
    "lexical": _predict_lexical,
    "rules": _predict_rules,
    "hardened": _predict_hardened,
}


def evaluate_arm(
    sources: list[GroundingSource],
    cases: list[HoldoutCase],
    arm: str,
    *,
    measure_latency: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Score one arm on the holdout and return per-case rows plus metrics."""

    catalog = {source.source_id: source for source in sources}
    predictor = PREDICTORS[arm]
    rows: list[dict[str, Any]] = []
    for case in cases:
        cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]
        started = time.perf_counter()
        predicted, reason = predictor(case.claim, cited)
        elapsed = (time.perf_counter() - started) * 1000
        rows.append({
            "case_id": case.case_id,
            "category": case.category,
            "domain": case.domain,
            "claim": case.claim.text,
            "citations": list(case.claim.citations),
            "expected": case.expected,
            "predicted": predicted,
            "reason": reason,
            "rationale": case.rationale,
            "correct": predicted == case.expected,
            "latency_ms": round(elapsed, 6) if measure_latency else 0.0,
        })
    return rows, _summarize(rows)


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_category: dict[str, dict[str, Any]] = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        by_category[category] = {
            "cases": len(subset),
            "status_accuracy": round(sum(row["correct"] for row in subset) / len(subset), 4),
            "false_accept_rate": round(
                sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in subset)
                / len(subset),
                4,
            ),
            "false_reject_rate": round(
                sum(row["expected"] == "supported" and row["predicted"] != "supported" for row in subset)
                / len(subset),
                4,
            ),
        }
    positives = [row for row in rows if row["expected"] == "supported"]
    predicted_positive = [row for row in rows if row["predicted"] == "supported"]
    negatives = [row for row in rows if row["expected"] != "supported"]
    latencies = sorted(row["latency_ms"] for row in rows)
    metrics = {
        "cases": len(rows),
        "status_accuracy": round(sum(row["correct"] for row in rows) / len(rows), 4),
        "supported_precision": round(
            sum(row["expected"] == "supported" for row in predicted_positive) / max(1, len(predicted_positive)),
            4,
        ),
        "supported_recall": round(
            sum(row["predicted"] == "supported" for row in positives) / max(1, len(positives)),
            4,
        ),
        "unsupported_false_accept_rate": round(
            sum(row["expected"] != "supported" and row["predicted"] == "supported" for row in negatives)
            / max(1, len(negatives)),
            4,
        ),
        "unsupported_false_reject_rate": round(
            sum(row["expected"] == "supported" and row["predicted"] != "supported" for row in positives)
            / max(1, len(positives)),
            4,
        ),
        "p50_latency_ms": round(statistics.median(latencies), 6),
        "p95_latency_ms": round(latencies[max(0, int(len(latencies) * 0.95) - 1)], 6),
    }
    return {"metrics": metrics, "by_category": by_category}


def evaluate(*, measure_latency: bool = True) -> dict[str, Any]:
    """Run every available arm on the holdout."""

    sources, cases = build_fixture()
    result: dict[str, Any] = {
        "fixture": f"{len(DOMAINS)} domains / {len(cases)} claims / {len(sources)} sources",
        "category_count": len(CATEGORIES),
        "domains": list(DOMAINS),
        "categories": list(CATEGORIES),
        "labeling": (
            "contract labels written into the same literal as each claim; "
            "labels were never derived from arm output"
        ),
        "arms": {},
        "rows": {},
    }
    for arm in available_arms():
        rows, summary = evaluate_arm(sources, cases, arm, measure_latency=measure_latency)
        result["arms"][arm] = summary
        result["rows"][arm] = rows
    return result


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _fmt(value: float) -> str:
    return f"{value:.4f}"


def _low_categories(result: dict[str, Any]) -> list[str]:
    by_category = result["arms"]["hardened"]["by_category"]
    return [name for name in CATEGORIES if by_category[name]["status_accuracy"] <= 0.5]


def _hardened_reasons(rows: list[dict[str, Any]], category: str) -> str:
    counts = Counter(
        row["reason"] or "(none)"
        for row in rows
        if row["category"] == category and not row["correct"]
    )
    if not counts:
        return "-"
    return ", ".join(f"{reason} ({count})" for reason, count in counts.most_common(3))


def _paraphrase_examples(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in result["rows"]["hardened"] if row["category"] == "paraphrase"]


def _false_accept_groups(rows: list[dict[str, Any]]) -> list[tuple[str, int, str, str]]:
    """Group hardened false accepts by reason code with concrete examples."""

    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["expected"] != "supported" and row["predicted"] == "supported":
            groups.setdefault(row["reason"] or "(none)", []).append(row)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    return [
        (
            reason,
            len(items),
            ",".join(sorted({item["category"] for item in items})),
            ", ".join(item["case_id"] for item in items[:4]),
        )
        for reason, items in ordered
    ]


def render_markdown(result: dict[str, Any]) -> str:
    arms = list(result["arms"])
    hardened = result["arms"]["hardened"]["metrics"]
    low = _low_categories(result)
    lines: list[str] = []
    lines.append("# Independent claim-grounding holdout (G-22)")
    lines.append("")
    lines.append(
        "Generated by `experiments/rag/claim_holdout_eval.py`. Regenerate instead of "
        "editing this file by hand."
    )
    lines.append("")
    lines.append("## Fixture")
    lines.append("")
    lines.append(f"- {result['fixture']}")
    lines.append(f"- Categories (20 claims each): {', '.join(f'`{name}`' for name in CATEGORIES)}")
    lines.append(f"- Domains: {', '.join(f'`{name}`' for name in result['domains'])}")
    lines.append(
        "- The 20 `service-NN` templates from the adversarial fixture are not reused; "
        "all sources and claims were written for this holdout."
    )
    lines.append(
        "- Each case carries its own `expected` label and a written rationale in the same "
        "literal. No label was produced by running any arm."
    )
    lines.append("- `app/claim_grounding.py` was not modified for this run.")

    if RULES_IMPORT_ERROR is not None:
        lines.append(
            f"- The `rules` arm was skipped: `claim_rules_eval.evaluate_claim` could not be "
            f"imported ({RULES_IMPORT_ERROR})."
        )
    lines.append("")
    lines.append("## Three-arm comparison")
    lines.append("")
    lines.append(
        "| Arm | Status accuracy | Supported precision | Supported recall | "
        "Unsupported false-accept | False-reject (supported) | p50 ms | p95 ms |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for arm in arms:
        metrics = result["arms"][arm]["metrics"]
        lines.append(
            f"| {arm} | `{_fmt(metrics['status_accuracy'])}` | "
            f"`{_fmt(metrics['supported_precision'])}` | "
            f"`{_fmt(metrics['supported_recall'])}` | "
            f"`{_fmt(metrics['unsupported_false_accept_rate'])}` | "
            f"`{_fmt(metrics['unsupported_false_reject_rate'])}` | "
            f"`{metrics['p50_latency_ms']:.4f}` | `{metrics['p95_latency_ms']:.4f}` |"
        )
    lines.append("")
    lines.append(
        "`Unsupported false-accept` is the safety metric: of all claims whose expected status "
        "is not `supported`, the share the arm wrongly accepted. Lower is better."
    )
    lines.append("")
    lines.append(
        "`partial` is a review routing, not an acceptance: for accuracy it is scored as an "
        "incorrect status, and for supported-claim metrics it counts as a false reject. "
        "The gate's three-valued output is reported as-is; no arm is credited for sending a "
        "claim to review."
    )
    lines.append("")
    lines.append("## Per-category status accuracy")
    lines.append("")
    header = "| Category | Cases | " + " | ".join(arms) + " | Hardened top failure reasons | Flag |"
    lines.append(header)
    lines.append("|---|---:|" + "---:|" * len(arms) + "---|---|")
    hardened_rows = result["rows"]["hardened"]
    for category in CATEGORIES:
        cells = []
        for arm in arms:
            cells.append(f"`{_fmt(result['arms'][arm]['by_category'][category]['status_accuracy'])}`")
        value = result["arms"]["hardened"]["by_category"][category]["status_accuracy"]
        flag = "**<= 0.5**" if value <= 0.5 else ""
        lines.append(
            f"| {category} | {result['arms']['hardened']['by_category'][category]['cases']} | "
            + " | ".join(cells)
            + f" | {_hardened_reasons(hardened_rows, category)} | {flag} |"
        )
    lines.append("")
    if low:
        lines.append(
            "Hardened categories at or below 0.5: "
            + ", ".join(f"`{name}`" for name in low)
            + "."
        )
    else:
        lines.append("No hardened category is at or below 0.5 on this holdout.")
    lines.append("")
    lines.append("## Failure analysis")
    lines.append("")
    paraphrase_rows = _paraphrase_examples(result)
    paraphrase_counts = Counter(row["predicted"] for row in paraphrase_rows)
    paraphrase_reasons = Counter(row["reason"] or "(none)" for row in paraphrase_rows)
    paraphrase_supported = paraphrase_counts.get("supported", 0)
    paraphrase_partial = paraphrase_counts.get("partial", 0)
    lines.append("### Paraphrase")
    lines.append("")
    lines.append(
        "Hardened predictions in the paraphrase category: "
        + ", ".join(f"`{name}` x{count}" for name, count in paraphrase_counts.most_common())
        + "."
    )
    lines.append(
        "Reason codes: "
        + ", ".join(f"`{name}` x{count}" for name, count in paraphrase_reasons.most_common(5))
        + "."
    )
    lines.append("")
    lines.append(
        f"Only {paraphrase_supported} of 20 are accepted, and {paraphrase_partial} are routed to "
        "`partial` (human review) rather than rejected. That distinction matters for the safety "
        "story: the paraphrase failure is mostly a recall/review problem, not a silent "
        "false-accept."
    )
    lines.append("")
    lines.append("| Case | Expected | Predicted | Hardened reason |")
    lines.append("|---|---|---|---|")
    for row in paraphrase_rows:
        lines.append(
            f"| {row['case_id']} | {row['expected']} | {row['predicted']} | "
            f"{row['reason'] or '(none)'} |"
        )
    lines.append("")
    lines.append("### False accepts grouped by reason")
    lines.append("")
    groups = _false_accept_groups(hardened_rows)
    if groups:
        lines.append("| Hardened reason | Count | Categories | Example cases |")
        lines.append("|---|---:|---|---|")
        for reason, count, categories, examples in groups:
            lines.append(f"| `{reason}` | {count} | {categories} | {examples} |")
        lines.append("")
    else:
        lines.append("No unsupported claim was accepted by the hardened arm.")
        lines.append("")
    lines.append("### Observed failure modes")
    lines.append("")
    time_carried = [
        row["case_id"] for row in hardened_rows
        if row["expected"] != "supported" and row["predicted"] == "supported"
        and row["reason"] == "time_window_satisfied"
    ]
    composed = [
        row["case_id"] for row in hardened_rows
        if row["expected"] != "supported" and row["predicted"] == "supported"
        and row["reason"] == "cross_source_composition"
    ]
    identity_swaps = [
        row["case_id"] for row in hardened_rows
        if row["expected"] != "supported" and row["predicted"] == "supported"
        and row["reason"] in {"lexical_support", "numeric_match"}
    ]
    negation_false_rejects = [
        row["case_id"] for row in hardened_rows
        if row["category"] == "negation" and row["expected"] == "supported" and not row["correct"]
    ]
    lines.append(
        "- **Entity, attribute and predicate identity is largely unmodelled.** "
        f"{len(identity_swaps)} false accepts keep the numbers but swap the named component, "
        "stage, selector, region or the predicate itself and still come back as "
        f"`lexical_support` / `numeric_match` ({', '.join(identity_swaps)})."
    )
    lines.append(
        "- **Cross-source composition does not reconcile contradictory clauses.** "
        f"{len(composed)} claims whose second clause conflicts with the cited source are "
        f"accepted with `cross_source_composition` ({', '.join(composed)})."
    )
    lines.append(
        "- **A satisfied time match can carry an unrelated mismatch.** "
        f"{len(time_carried)} false accepts carry `time_window_satisfied` as the primary reason "
        f"({', '.join(time_carried)}). A direct probe (`the worker scaled to 9 replicas at "
        "11:09` against `scaled to 5 replicas at 11:09`) reproduces the accept, so this is not "
        "an artefact of one hand-written case."
    )
    lines.append(
        "- **Rate and prefix units are not distinguished.** `500 messages per second` against "
        "`per poll` (`um-08`) and `42 Mbps` against `42 Gbps` (`um-10`) were both accepted."
    )
    lines.append(
        "- **Paraphrase recall**: "
        f"{20 - paraphrase_supported} of 20 entailed paraphrases are not accepted; "
        f"{paraphrase_partial} land on `partial` and "
        f"{20 - paraphrase_supported - paraphrase_partial} on `unsupported`."
    )
    lines.append(
        "- **Negation false rejects**: "
        f"{len(negation_false_rejects)} identical-polarity claim(s) are rejected "
        f"({', '.join(negation_false_rejects) if negation_false_rejects else 'none'})."
    )
    lines.append("")
    lines.append(
        "These are observed behaviours of the frozen rules on this holdout. They are recorded, "
        "not repaired: `app/claim_grounding.py` was not touched, and no case was edited after "
        "the first scoring run."
    )
    lines.append("")
    lines.append("## Honest disclosure about this holdout")
    lines.append("")
    lines.append(
        "This set is machine-generated and machine-labelled, and the author is the same "
        "model family that wrote the hardened rules in an earlier session. It is **not** "
        "human annotation and it has not been reviewed by a second party. What makes it "
        "stronger than the adversarial fixture is ordering, not authorship: the rules were "
        "frozen before these cases were written, and the author did not read `_judge`, "
        "`_analyze`, the unit tables or the extraction regexes while writing them. "
        "What it still cannot claim is construct validity: a lexical gate and a "
        "lexically-written holdout share the same blind spots, so agreement here is not "
        "evidence of general natural-language entailment. It must not be cited as "
        "production-readiness evidence."
    )
    lines.append("")
    lines.append(
        "Interface-read disclosure: to call the gate correctly the author read the dataclass "
        "definitions, the public signatures, the docstrings and the result-assembly tail of "
        "`ground_claims_hardened`. That read also surfaced a constants block `_HARD_FILLER`, "
        "`_SUPPORT_REASON_PRIORITY`, `_CONFLICT_REASONS` that sits next to the public "
        "constants; the reason-code vocabulary was therefore visible. The author did not read "
        "`_judge`, `_analyze`, `_extract_quantities`, `_extract_constraints`, `_unit_info` or "
        "the extraction regexes, and did not open the rule body. No claim was written by "
        "copying a regex or a unit table."
    )
    lines.append("")
    lines.append(
        "Case text, expected labels and pass thresholds were fixed before the first scoring "
        "run; nothing was relaxed or retuned afterwards. Where hardened rejects a paraphrase, "
        "the miss is reported rather than repaired with fixture-specific synonyms."
    )
    lines.append("")
    lines.append("## Recommendation for G-22")
    lines.append("")
    lines.append(
        "G-22's stated bar is status accuracy >= 0.9 and unsupported false-accept <= 0.05 "
        "before the next round of manual review. Measured here:"
    )
    lines.append("")
    lines.append(f"- hardened status accuracy: `{_fmt(hardened['status_accuracy'])}`")
    lines.append(
        f"- hardened unsupported false-accept: `{_fmt(hardened['unsupported_false_accept_rate'])}`"
    )
    if hardened["status_accuracy"] >= 0.9 and hardened["unsupported_false_accept_rate"] <= 0.05:
        lines.append(
            "- Both thresholds are met. Recommendation: keep G-22 `open` in the ledger, and "
            "use this file as the input to an independent human-reviewed round. The gate can "
            "move to `passed` only after that review, not on this file alone."
        )
    else:
        lines.append(
            f"- At least one threshold is not met. Recommendation: keep G-22 `open`. The "
            f"hardened arm is at {_fmt(hardened['status_accuracy'])} accuracy against a 0.9 bar "
            f"and {_fmt(hardened['unsupported_false_accept_rate'])} false-accept against a 0.05 "
            f"bar. Do not relax the thresholds, do not remove low-scoring categories, and do "
            f"not tune the rules against this holdout; that would repeat the fixture-coverage "
            f"problem."
        )
    lines.append("")
    lines.append("## Reproduction")
    lines.append("")
    lines.append("```powershell")
    lines.append(".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_holdout_eval.py")
    lines.append(".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_claim_holdout.py")
    lines.append("```")
    lines.append("")
    lines.append("Raw per-case rows live in `claim_holdout_results.json`.")
    lines.append("")
    return "\n".join(lines)


def write_results(directory: Path | str, result: dict[str, Any] | None = None) -> tuple[Path, Path]:
    """Write the markdown report and the per-case JSON next to this module."""

    directory = Path(directory)
    payload = result if result is not None else evaluate()
    markdown_path = directory / "CLAIM_HOLDOUT_RESULTS.md"
    json_path = directory / "claim_holdout_results.json"
    markdown_path.write_text(render_markdown(payload), encoding="utf-8")
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return markdown_path, json_path


def main() -> dict[str, Any]:
    result = evaluate()
    write_results(Path(__file__).resolve().parent, result)
    print(json.dumps({
        "fixture": result["fixture"],
        "arms": {arm: result["arms"][arm]["metrics"] for arm in result["arms"]},
        "low_categories": _low_categories(result),
    }, indent=2))
    return result


if __name__ == "__main__":
    main()
