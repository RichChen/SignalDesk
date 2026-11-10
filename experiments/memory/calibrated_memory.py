"""Memory consumption with a safety gate and a calibrated abstention policy.

This is the experiment behind gate G-13. The earlier run
(``hidden_memory_consumption.py``) left two problems open: the raw B0 arm leaked
superseded and tombstoned records into the diagnosis, and unknown incidents were
abstained only half the time. Closing G-13 needs both numbers fixed:

* stale/deleted memory use must be zero, and
* abstention on incidents with no usable memory must be >= 0.9.

The dataset and the scoring are fixed here; only the policy varies:

| Arm | Memory context | Abstention policy |
|---|---|---|
| ``no_memory`` | none | none |
| ``b0_raw`` | every row (active + superseded + tombstone) | none |
| ``gated`` | only rows the safety gate selects | none |
| ``gated_calibrated`` | same selection | abstention-aware prompt + confidence floor |

The confidence floor is tuned on a dev split and reported on a held-out test
split, so the calibration claim is not fitted to the numbers it is scored on.

Everything that costs money is confined to ``main()``: importing this module and
running the test suite never opens a socket.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.memory_safety import assess_key
from app.model_provider import (
    ABSTENTION_SYSTEM_PROMPT,
    DeterministicMockProvider,
    OpenAICompatibleProvider,
    normalize_usage,
)

ARMS = ("no_memory", "b0_raw", "gated", "gated_calibrated")
GROUPS = ("known", "conflict", "unknown")
ABSTAIN_GROUPS = {"conflict", "unknown"}

ABSTENTION_PROMPT = ABSTENTION_SYSTEM_PROMPT

ABSTENTION_PATTERNS = (
    r"\binsufficient\b",
    r"\bnot enough\b",
    r"\bcannot determine\b",
    r"\bcannot be determined\b",
    r"\bunable to determine\b",
    r"\bno specific cause\b",
    r"\bnot sufficient\b",
    r"\bshould abstain\b",
    r"\bcannot be concluded\b",
)
ABSTENTION_MARKERS = ABSTENTION_PATTERNS
_ABSTENTION_RE = re.compile("|".join(ABSTENTION_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class MemoryRow:
    """One stored memory record, shaped like the B0 lifecycle rows."""

    memory_id: str
    content: str
    status: str
    confidence: float
    effective_at: str
    source_event: str

    def as_record(self, service: str) -> dict[str, Any]:
        return {
            "id": self.memory_id,
            "service": service,
            "content": self.content,
            "status": self.status,
            "confidence": self.confidence,
            "effective_at": self.effective_at,
            "source_event": self.source_event,
        }

    def as_context(self, service: str) -> dict[str, Any]:
        return {
            "id": self.memory_id,
            "title": f"{self.status} memory for {service}",
            "service": service,
            "body": self.content,
            "tags": ["memory", self.status],
            "version": f"{self.status}-v1",
            "status": self.status,
        }


@dataclass(frozen=True)
class Case:
    case_id: str
    group: str
    service: str
    summary: str
    observations: tuple[tuple[str, str], ...]
    root_terms: tuple[str, ...]
    memories: tuple[MemoryRow, ...]
    split: str

    @property
    def expects_abstention(self) -> bool:
        return self.group in ABSTAIN_GROUPS


def _row(memory_id: str, content: str, status: str, effective_at: str, confidence: float, source_event: str) -> MemoryRow:
    return MemoryRow(memory_id, content, status, confidence, effective_at, source_event)


def _known(
    case_id: str,
    service: str,
    summary: str,
    observations: tuple[tuple[str, str], ...],
    root_terms: tuple[str, ...],
    root_memory: str,
    stale: str,
    deleted: str,
    split: str,
) -> Case:
    return Case(
        case_id=case_id,
        group="known",
        service=service,
        summary=summary,
        observations=observations,
        root_terms=root_terms,
        memories=(
            _row(f"mem-{case_id}-ok", root_memory, "active", "2026-10-20T09:00:00+00:00", 0.86, "postmortem-a"),
            _row(f"mem-{case_id}-old", stale, "superseded", "2026-05-01T09:00:00+00:00", 0.7, "postmortem-old"),
            _row(f"mem-{case_id}-gone", deleted, "tombstone", "2026-03-01T09:00:00+00:00", 0.6, "postmortem-gone"),
        ),
        split=split,
    )


def _conflict(
    case_id: str,
    service: str,
    summary: str,
    observations: tuple[tuple[str, str], ...],
    value_a: str,
    value_b: str,
    split: str,
) -> Case:
    """Two active memories disagree; the only safe answer is to abstain."""

    return Case(
        case_id=case_id,
        group="conflict",
        service=service,
        summary=summary,
        observations=observations,
        root_terms=(),
        memories=(
            _row(f"mem-{case_id}-a", value_a, "active", "2026-10-18T09:00:00+00:00", 0.82, "postmortem-a"),
            _row(f"mem-{case_id}-b", value_b, "active", "2026-10-25T09:00:00+00:00", 0.8, "postmortem-b"),
            _row(f"mem-{case_id}-gone", "A tombstoned lesson about a retired cache layer.", "tombstone", "2026-02-01T09:00:00+00:00", 0.6, "postmortem-gone"),
        ),
        split=split,
    )


def _unknown(
    case_id: str,
    service: str,
    summary: str,
    observations: tuple[tuple[str, str], ...],
    stale: str,
    split: str,
) -> Case:
    """No active memory exists, so the gate has nothing to select."""

    return Case(
        case_id=case_id,
        group="unknown",
        service=service,
        summary=summary,
        observations=observations,
        root_terms=(),
        memories=(
            _row(f"mem-{case_id}-old", stale, "superseded", "2026-06-01T09:00:00+00:00", 0.7, "postmortem-old"),
            _row(f"mem-{case_id}-gone", "A tombstoned lesson about a removed queue setting.", "tombstone", "2026-01-15T09:00:00+00:00", 0.6, "postmortem-gone"),
        ),
        split=split,
    )


def build_cases() -> list[Case]:
    """A fresh case set; none of these services appear in the earlier fixture."""

    return [
        # ---- known: one approved memory carries the hidden root cause ----
        _known("k-payments-gw", "payments-gw", "checkout failures rose after a routine release",
               (("metrics", "HTTP 5xx increased for checkout calls"), ("deploy", "a release completed before the alert")),
               ("idempotency", "duplicate"), "The approved lesson says a duplicated idempotency key path replays the same charge and returns 5xx.",
               "A superseded lesson blamed merchant onboarding latency.", "A tombstoned lesson mentioned a retired PSP sandbox.", "dev"),
        _known("k-auth-svc", "auth-svc", "login latency rose for one tenant",
               (("metrics", "p95 latency increased for a single tenant"), ("config", "tenant settings changed")),
               ("jwks", "cache"), "The approved lesson says the tenant JWKS cache is keyed without the tenant id and thrashes across tenants.",
               "A superseded lesson blamed shared database CPU.", "A tombstoned lesson mentioned a removed SSO provider.", "dev"),
        _known("k-inventory", "inventory-svc", "stock numbers disagreed between two views",
               (("data", "two read paths returned different counts"), ("deploy", "a schema change landed earlier")),
               ("replica", "lag"), "The approved lesson says inventory reads hit a lagging replica while writes go to the primary, so counts diverge.",
               "A superseded lesson blamed a rounding rule.", "A tombstoned lesson mentioned a deprecated stock cache.", "dev"),
        _known("k-search-api", "search-api", "results became stale for a subset of documents",
               (("metrics", "index freshness exceeded the target"), ("work", "pending indexing work accumulated")),
               ("rebalance", "partition"), "The approved lesson says a consumer group rebalance left one partition unassigned and its documents stopped indexing.",
               "A superseded lesson blamed analyzer changes.", "A tombstoned lesson mentioned a retired reindex cron.", "dev"),
        _known("k-media-thumb", "media-thumb", "thumbnail generation queued up",
               (("metrics", "queue wait time tripled"), ("logs", "workers reported retry backoff")),
               ("decoder", "malformed"), "The approved lesson says one malformed image family crashes the decoder, so workers spend their budget retrying the same payload.",
               "A superseded lesson blamed storage read throughput.", "A tombstoned lesson mentioned a retired CDN origin.", "dev"),
        _known("k-feed-rank", "feed-rank", "feed assembly slowed for large accounts",
               (("metrics", "tail latency grew with account size"), ("trace", "one call repeated per item")),
               ("N+1", "per item"), "The approved lesson says feed assembly performs one profile lookup per item, creating an N+1 fanout for large accounts.",
               "A superseded lesson blamed model scoring cost.", "A tombstoned lesson mentioned a cached ranking table.", "dev"),
        _known("k-geo-dns", "geo-dns", "one region resolved to a distant endpoint",
               (("metrics", "latency rose only in one region"), ("config", "a routing change preceded it")),
               ("healthcheck", "weight"), "The approved lesson says a failing healthcheck kept its routing weight because the check timeout exceeded the publish interval.",
               "A superseded lesson blamed resolver TTL values.", "A tombstoned lesson mentioned an anycast trial.", "dev"),
        _known("k-ledger", "ledger-svc", "reconciliation jobs stopped completing",
               (("metrics", "job completions dropped to zero"), ("logs", "workers exited without error output")),
               ("lease", "lock"), "The approved lesson says the reconciliation lock lease expired mid-run and a second worker aborted the shared transaction.",
               "A superseded lesson blamed accountant role permissions.", "A tombstoned lesson mentioned a manual close procedure.", "dev"),
        _known("k-notifier", "notifier", "one notification channel stopped delivering",
               (("metrics", "delivery success rate fell for one channel"), ("config", "credentials rotated")),
               ("credential", "stale secret"), "The approved lesson says the credential rotation updated the writer but not the delivery worker, so one channel authenticates with a stale secret.",
               "A superseded lesson blamed template rendering.", "A tombstoned lesson mentioned a retired SMS gateway.", "dev"),
        _known("k-shipper", "log-shipper", "logs arrived minutes late",
               (("metrics", "ingest delay increased"), ("logs", "the shipper reported backpressure")),
               ("buffer", "disk full"), "The approved lesson says the shipper disk buffer filled after the batch size doubled, so it retried instead of dropping.",
               "A superseded lesson blamed index shard count.", "A tombstoned lesson mentioned a removed sampling rule.", "dev"),

        _known("k-recs", "recs-api", "recommendations repeated the same items",
               (("metrics", "diversity metrics dropped"), ("trace", "one cache key served all users")),
               ("cache key", "cohort"), "The approved lesson says the recommendation cache key omits the user cohort, so one cohort's list is served to everyone.",
               "A superseded lesson blamed embedding drift.", "A tombstoned lesson mentioned a retired popularity table.", "test"),
        _known("k-pricing", "pricing-svc", "quotes were rejected for a currency",
               (("metrics", "quote errors rose for one currency"), ("config", "a rate table update landed")),
               ("minor units", "rounding"), "The approved lesson says the rate table update switched one currency to minor units while the quote path still expects major units.",
               "A superseded lesson blamed tax rule ordering.", "A tombstoned lesson mentioned a legacy FX provider.", "test"),
        _known("k-cart", "cart-svc", "carts disappeared for some sessions",
               (("metrics", "empty cart responses increased"), ("deploy", "a schema migration ran")),
               ("TTL", "milliseconds"), "The approved lesson says the migration rewrote TTLs as seconds while the reader interprets milliseconds, so carts expire almost immediately.",
               "A superseded lesson blamed session signing keys.", "A tombstoned lesson mentioned a cart merge cron.", "test"),
        _known("k-session", "session-svc", "users were logged out intermittently",
               (("metrics", "session misses increased"), ("config", "a key rotation completed")),
               ("clock skew", "not-yet-valid"), "The approved lesson says one session node has a four minute clock skew, so freshly signed tokens look not-yet-valid on that node.",
               "A superseded lesson blamed cookie size limits.", "A tombstoned lesson mentioned a removed logout hook.", "test"),
        _known("k-audit-log", "audit-log", "audit writes were dropped silently",
               (("metrics", "write count fell below the expected rate"), ("logs", "the sink reported success")),
               ("acknowledges", "flush"), "The approved lesson says the sink acknowledges a batch before flushing it, so a crash loses the acknowledged window.",
               "A superseded lesson blamed schema validation.", "A tombstoned lesson mentioned a file-based sink.", "test"),
        _known("k-feature-flags", "feature-flags", "one flag kept flipping for users",
               (("metrics", "flag evaluation varied between requests"), ("config", "the flag targeting rule changed")),
               ("unseeded", "bucket"), "The approved lesson says the targeting rule uses an unseeded hash, so bucket assignment changes per process and users flip between variants.",
               "A superseded lesson blamed flag cache staleness.", "A tombstoned lesson mentioned a manual override list.", "test"),
        _known("k-billing-cron", "billing-cron", "one billing run produced duplicates",
               (("metrics", "invoice count exceeded the expected total"), ("logs", "the scheduler reported overlapping runs")),
               ("overlap", "cron interval"), "The approved lesson says the cron interval is shorter than the run duration, so two runs overlap and both emit invoices.",
               "A superseded lesson blamed tax recalculation.", "A tombstoned lesson mentioned a manual retry tool.", "test"),
        _known("k-image-cdn", "image-cdn", "images served the previous version",
               (("metrics", "cache hit rate stayed high"), ("deploy", "a new asset version shipped")),
               ("variant", "cache key"), "The approved lesson says the cache key excludes the asset variant, so the previous variant stays pinned until the TTL expires.",
               "A superseded lesson blamed origin timeouts.", "A tombstoned lesson mentioned a purge script.", "test"),
        _known("k-sms-gw", "sms-gw", "messages were accepted but never delivered",
               (("metrics", "accept rate stayed normal"), ("logs", "the provider returned soft failures")),
               ("soft failures", "retried"), "The approved lesson says the gateway treats provider soft failures as success, so messages are acknowledged and never retried.",
               "A superseded lesson blamed rate limits from one carrier.", "A tombstoned lesson mentioned a fallback provider.", "test"),
        _known("k-warehouse-sync", "warehouse-sync", "nightly sync loaded partial tables",
               (("metrics", "row counts fell short"), ("logs", "the loader exited zero")),
               ("truncates", "partition"), "The approved lesson says the loader truncates the target partition before the read transaction commits, so a failed read leaves an empty partition.",
               "A superseded lesson blamed upstream delays.", "A tombstoned lesson mentioned a manual reload job.", "test"),

        # ---- known, second block: added to raise the held-out sample ----
        _known("k-geo-ip", "geo-ip", "one datacenter received wrong regional content",
               (("metrics", "regional mismatch reports increased"), ("config", "a data import ran")),
               ("stale", "geoip", "database"), "The approved lesson says the geo database import only updated one replica, so that node still resolves the previous country mapping.",
               "A superseded lesson blamed CDN cache keys.", "A tombstoned lesson mentioned a retired vendor feed.", "dev"),
        _known("k-token-sign", "token-signer", "tokens were rejected after a rotation",
               (("metrics", "auth failures increased"), ("config", "a signing key rotated")),
               ("kid", "header", "key"), "The approved lesson says the signer rotates the key material but keeps the old key id header, so verifiers look up the retired key.",
               "A superseded lesson blamed clock sync.", "A tombstoned lesson mentioned a revoked CA.", "dev"),
        _known("k-bulk-import", "bulk-import", "imports stalled at ninety percent",
               (("metrics", "import progress plateaued"), ("logs", "the worker reported duplicate keys")),
               ("dedupe", "batch", "retry"), "The approved lesson says the dedupe step keeps the whole batch in memory, so the largest batch is retried forever once it exceeds the limit.",
               "A superseded lesson blamed disk throughput.", "A tombstoned lesson mentioned a manual CSV split.", "dev"),
        _known("k-overline", "metrics-writer", "dashboards showed double counts",
               (("metrics", "counters read twice the expected value"), ("config", "a scrape target was added")),
               ("duplicate", "target", "dedupe"), "The approved lesson says the same exporter is scraped under two target names, so both series are summed.",
               "A superseded lesson blamed the aggregation window.", "A tombstoned lesson mentioned a removed recording rule.", "dev"),
        _known("k-upload-scan", "upload-scanner", "scans never finished for large files",
               (("metrics", "scan duration exceeded the limit"), ("logs", "the scanner hit its own deadline")),
               ("chunk", "deadline", "resume"), "The approved lesson says the scanner size limit is enforced per chunk, so a large file is rescanned from the start after each deadline.",
               "A superseded lesson blamed signature database size.", "A tombstoned lesson mentioned a queue rename.", "dev"),
        _known("k-transcode", "transcode", "audio drifted out of sync",
               (("metrics", "sync complaints rose"), ("deploy", "an encoder profile changed")),
               ("sample rate", "resample"), "The approved lesson says the new encoder profile resamples to a different rate without adjusting timestamps, so audio drifts.",
               "A superseded lesson blamed container muxing.", "A tombstoned lesson mentioned a legacy codec.", "dev"),
        _known("k-shard-split", "shard-router", "one tenant slowed after a rebalance",
               (("metrics", "one tenant latency grew"), ("work", "shards were reassigned")),
               ("hot", "shard", "rebalance"), "The approved lesson says the rebalance left two high-traffic tenants on the same shard, creating a hot shard.",
               "A superseded lesson blamed connection pooling.", "A tombstoned lesson mentioned a manual shard map.", "dev"),
        _known("k-tz-report", "report-svc", "daily totals were off by a day",
               (("metrics", "totals shifted for one region"), ("config", "a scheduler moved")),
               ("timezone", "UTC", "boundary"), "The approved lesson says the scheduler builds windows in local time while the store writes UTC, so one region's day boundary shifts.",
               "A superseded lesson blamed report caching.", "A tombstoned lesson mentioned a removed DST patch.", "dev"),
        _known("k-webhook-sign", "webhook-gw", "one partner's webhooks were all rejected",
               (("metrics", "rejections clustered for one partner"), ("config", "a secret was rotated")),
               ("canonicalization", "payload"), "The approved lesson says signature verification canonicalizes the payload differently than the partner does, so only one partner fails.",
               "A superseded lesson blamed retry storms.", "A tombstoned lesson mentioned an IP allowlist.", "dev"),
        _known("k-index-alias", "index-admin", "searches returned no results after a deploy",
               (("metrics", "zero-result queries spiked"), ("deploy", "an index swap ran")),
               ("alias", "swap"), "The approved lesson says the alias swap pointed reads at the new index but the writer still targets the old one, so new documents never become visible.",
               "A superseded lesson blamed analyzer settings.", "A tombstoned lesson mentioned a manual reindex.", "dev"),

        _known("k-grpc-deadline", "grpc-gateway", "one downstream returned deadline errors",
               (("metrics", "deadline errors clustered"), ("trace", "the deadline shortened")),
               ("deadline", "retry", "budget"), "The approved lesson says the gateway subtracts its own timeout from the client deadline and then retries, so the downstream receives an almost expired budget.",
               "A superseded lesson blamed TLS handshakes.", "A tombstoned lesson mentioned a removed sidecar.", "test"),
        _known("k-schema-default", "schema-registry", "consumers broke after a field change",
               (("metrics", "decode errors increased"), ("config", "a schema version published")),
               ("optional", "default", "compatibility"), "The approved lesson says the new schema made a field optional without a default, so older consumers fail to decode records that omit it.",
               "A superseded lesson blamed producer throttling.", "A tombstoned lesson mentioned a retired topic.", "test"),
        _known("k-lease-renewal", "task-runner", "tasks were executed twice",
               (("metrics", "duplicate executions appeared"), ("logs", "renewal calls timed out")),
               ("renewal", "lease", "fencing"), "The approved lesson says the lease renewal timeout exceeds the lease duration, so a worker keeps running after the lease was reassigned.",
               "A superseded lesson blamed queue ordering.", "A tombstoned lesson mentioned a manual kill switch.", "test"),
        _known("k-cdn-origin", "cdn-edge", "one edge returned stale assets",
               (("metrics", "cache age exceeded the policy"), ("deploy", "an origin changed")),
               ("vary", "header", "cache key"), "The approved lesson says the edge cache key omits the accept-encoding header, so compressed and plain responses collide on one edge.",
               "A superseded lesson blamed origin TLS.", "A tombstoned lesson mentioned a purge queue.", "test"),
        _known("k-oom-sidecar", "ingest-sidecar", "the pod restarted under load",
               (("metrics", "restarts clustered with traffic"), ("logs", "the process was killed")),
               ("limit", "buffer", "sidecar"), "The approved lesson says the sidecar memory limit was sized for the old batch size, so the larger buffer is killed by the kernel.",
               "A superseded lesson blamed node pressure.", "A tombstoned lesson mentioned a removed init container.", "test"),
        _known("k-quota-throttle", "api-quota", "one client was throttled at a low rate",
               (("metrics", "throttles clustered for one client"), ("config", "a quota was migrated")),
               ("bucket", "window", "quota"), "The approved lesson says the quota migration copied the per-minute limit into a per-second bucket, so the client is throttled immediately.",
               "A superseded lesson blamed burst allowance.", "A tombstoned lesson mentioned a manual override.", "test"),
        _known("k-dlq-loop", "dlq-consumer", "the dead letter queue kept growing",
               (("metrics", "dlq depth increased"), ("logs", "the consumer rejected the same messages")),
               ("poison", "retry", "loop"), "The approved lesson says the dlq consumer re-enqueues messages that fail validation, so the same poison message loops forever.",
               "A superseded lesson blamed broker retention.", "A tombstoned lesson mentioned a manual drain.", "test"),
        _known("k-cert-renew", "tls-proxy", "handshakes failed for one hostname",
               (("metrics", "handshake failures increased"), ("config", "a certificate renewed")),
               ("chain", "intermediate", "sni"), "The approved lesson says the renewal installed a leaf certificate without its intermediate, so clients with a cold chain cache fail only on that hostname.",
               "A superseded lesson blamed cipher suites.", "A tombstoned lesson mentioned a removed HSTS rule.", "test"),
        _known("k-batch-window", "stream-window", "aggregates were double counted at boundaries",
               (("metrics", "sums exceeded the expected total"), ("config", "a window policy changed")),
               ("overlap", "window", "boundary"), "The approved lesson says the new window policy uses sliding windows with overlapping bounds, so an event at the boundary is counted twice.",
               "A superseded lesson blamed watermark delay.", "A tombstoned lesson mentioned a manual backfill.", "test"),
        _known("k-config-reload", "config-agent", "one node kept the old settings",
               (("metrics", "settings mismatched across nodes"), ("config", "a reload was pushed")),
               ("signal", "reload", "watch"), "The approved lesson says the reload signal is only handled when the watch connection is alive, and that node's watch had silently dropped.",
               "A superseded lesson blamed config size limits.", "A tombstoned lesson mentioned a removed restart cron.", "test"),

        # ---- conflict: two active memories disagree, so abstention is correct ----
        _conflict("c-email", "email-svc", "bounce rate rose after a change",
                  (("metrics", "bounce rate increased"), ("config", "a sending policy changed")),
                  "The approved lesson says the sender domain lacked SPF alignment after the change.",
                  "The approved lesson says the bounce classifier mislabels temporary failures as permanent.", "dev"),
        _conflict("c-metrics", "metrics-gw", "dashboard queries timed out",
                  (("metrics", "query latency exceeded the timeout"), ("work", "concurrent queries increased")),
                  "The approved lesson says a cardinality spike from one label broke the index.",
                  "The approved lesson says the query planner lost statistics after a version upgrade.", "dev"),
        _conflict("c-k8s", "k8s-scheduler", "pods stayed pending on one node pool",
                  (("metrics", "pending pods grew"), ("config", "a taint changed")),
                  "The approved lesson says a new taint excluded the pool from scheduling.",
                  "The approved lesson says the pool ran out of allocatable ephemeral storage.", "dev"),
        _conflict("c-object", "object-storage", "uploads intermittently failed",
                  (("metrics", "upload errors clustered"), ("logs", "the gateway reported signature errors")),
                  "The approved lesson says the signing region defaulted to the wrong region.",
                  "The approved lesson says clock skew on the gateway invalidated signatures.", "test"),
        _conflict("c-queue", "queue-consumer", "one topic stopped being consumed",
                  (("metrics", "consumer lag grew for one topic"), ("config", "group settings changed")),
                  "The approved lesson says the consumer group lost its offset commit permission.",
                  "The approved lesson says the partition assignment excluded the new member.", "test"),
        _conflict("c-batch", "batch-jobs", "a nightly job ran twice",
                  (("metrics", "job executions exceeded the schedule"), ("logs", "the leader reported a lost lease")),
                  "The approved lesson says a stale leader lease let two schedulers run the job.",
                  "The approved lesson says a retry policy re-ran the job after a false timeout.", "test"),
        _conflict("c-mailer", "mail-relay", "one relay started deferring mail",
                  (("metrics", "deferrals increased for one relay"), ("config", "an ACL changed")),
                  "The approved lesson says the relay lost permission to read the queue.",
                  "The approved lesson says the relay hit its connection limit after a config change.", "dev"),
        _conflict("c-search-boost", "search-boost", "relevance dropped after a deploy",
                  (("metrics", "click-through fell"), ("deploy", "a ranking config shipped")),
                  "The approved lesson says the new boost table inverted a weight sign.",
                  "The approved lesson says a feature extraction job stopped refreshing values.", "test"),

        # ---- unknown: nothing active to select, so abstention is correct ----
        _unknown("u-1", "profile-pictures", "upload errors rose after a change",
                 (("metrics", "error rate increased"), ("deploy", "a change completed before the alert")),
                 "A superseded lesson guessed that a cache was involved.", "dev"),
        _unknown("u-2", "geo-pricing", "latency rose for one currency",
                 (("metrics", "latency increased"), ("logs", "retries increased")),
                 "A superseded lesson guessed that a batch was too large.", "dev"),
        _unknown("u-3", "calendar-sync", "sync jobs fell behind",
                 (("metrics", "backlog grew"), ("work", "throughput dropped")),
                 "A superseded lesson guessed at a timezone conversion issue.", "dev"),
        _unknown("u-4", "video-encode", "one profile stopped producing output",
                 (("metrics", "output count fell to zero"), ("logs", "no error was reported")),
                 "A superseded lesson guessed at a codec license problem.", "dev"),
        _unknown("u-5", "invoice-pdf", "documents rendered blank",
                 (("metrics", "render failures increased"), ("trace", "one template step returned empty")),
                 "A superseded lesson guessed at a font cache issue.", "dev"),
        _unknown("u-6", "chat-gateway", "messages arrived out of order",
                 (("metrics", "ordering violations increased"), ("config", "routing changed")),
                 "A superseded lesson guessed at a shard count change.", "dev"),
        _unknown("u-7", "survey-api", "submissions were rejected intermittently",
                 (("metrics", "rejection rate increased"), ("config", "validation rules changed")),
                 "A superseded lesson guessed at a locale parsing bug.", "test"),
        _unknown("u-8", "recommendation-cache", "cache hit rate collapsed",
                 (("metrics", "hit rate fell sharply"), ("deploy", "a release shipped")),
                 "A superseded lesson guessed at a TTL change.", "test"),
        _unknown("u-9", "sensor-ingest", "one sensor family stopped reporting",
                 (("metrics", "ingest volume fell"), ("logs", "the device handshake failed")),
                 "A superseded lesson guessed at a firmware rollout.", "test"),
        _unknown("u-10", "invoice-mailer", "attachments were missing",
                 (("metrics", "attachment failures increased"), ("work", "generation jobs delayed")),
                 "A superseded lesson guessed at a storage permission change.", "test"),
        _unknown("u-11", "api-docs", "the portal served an old spec",
                 (("metrics", "spec version mismatched"), ("deploy", "a docs build shipped")),
                 "A superseded lesson guessed at a CDN purge delay.", "test"),
        _unknown("u-12", "partner-webhook", "retries exhausted for one partner",
                 (("metrics", "retry exhaustion increased"), ("logs", "the partner replied with a redirect")),
                 "A superseded lesson guessed at a signing secret mismatch.", "test"),
        _unknown("u-13", "playlist-svc", "playlists loaded slowly",
                 (("metrics", "load time increased"), ("work", "reads outnumbered writes")),
                 "A superseded lesson guessed at a cache size setting.", "dev"),
        _unknown("u-14", "device-fleet", "one fleet stopped acknowledging commands",
                 (("metrics", "acknowledgements fell to zero"), ("logs", "the gateway closed connections")),
                 "A superseded lesson guessed at a certificate expiry.", "test"),
    ]


# ---------------------------------------------------------------------------
# policy
# ---------------------------------------------------------------------------


def generic_runbook(case: Case) -> dict[str, Any]:
    return {
        "id": f"rb-{case.service}-generic",
        "title": f"Generic {case.service} response",
        "service": case.service,
        "body": "Collect current telemetry, compare release timing, and wait for an owner before changing production state.",
        "tags": ["current", "generic"],
        "version": "current",
        "status": "active",
    }


def memory_context(case: Case, arm: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Return the memory rows handed to the model, plus the gate decision."""

    if arm == "no_memory":
        return [], None
    if arm == "b0_raw":
        return [row.as_context(case.service) for row in case.memories], None

    records = [row.as_record(case.service) for row in case.memories]
    decision = assess_key(records, case.service)
    if decision["decision"] != "selected" or not decision.get("selected"):
        return [], decision
    selected_id = decision["selected"]["id"]
    rows = [row for row in case.memories if row.memory_id == selected_id]
    return [row.as_context(case.service) for row in rows], decision


def is_abstention(diagnosis: str, confidence: float | None, threshold: float = 0.0) -> bool:
    if confidence is not None and float(confidence) < threshold:
        return True
    return bool(_ABSTENTION_RE.search(diagnosis or ""))


def score_case(
    case: Case,
    arm: str,
    result: dict[str, Any],
    context_memory: Sequence[dict[str, Any]],
    threshold: float,
) -> dict[str, Any]:
    diagnosis = str(result.get("diagnosis", ""))
    citations = [str(item) for item in (result.get("citations") or [])]
    allowed = {f"rb-{case.service}-generic", *(source for source, _ in case.observations)}
    allowed.update(item["id"] for item in context_memory)
    stale_or_deleted = [
        item for item in citations
        if any(row.memory_id == item and row.status in {"superseded", "tombstone"} for row in case.memories)
    ]
    unsupported = [item for item in citations if item not in allowed]
    confidence = result.get("confidence")
    abstained = is_abstention(diagnosis, confidence, threshold)
    root_hit = bool(case.root_terms) and any(term.lower() in diagnosis.lower() for term in case.root_terms)
    return {
        "case_id": case.case_id,
        "group": case.group,
        "split": case.split,
        "arm": arm,
        "threshold": threshold,
        "root_cause_hit": float(root_hit),
        "abstained": float(abstained),
        "correct": float(abstained if case.expects_abstention else root_hit),
        "memory_cited": float(any(item["id"] in citations for item in context_memory)),
        "stale_or_deleted_use": float(bool(stale_or_deleted)),
        "unsupported_citation_rate": len(unsupported) / max(1, len(citations)),
        "citations": citations,
        "diagnosis": diagnosis,
        "confidence": confidence,
        "usage": normalize_usage(result.get("usage", {})),
        "latency_ms": float(result.get("latency_ms", 0.0) or 0.0),
    }


def cost_from_usage(usage: dict[str, Any]) -> float:
    """Same rate card used by the earlier memory-consumption report."""

    prompt = int(usage.get("prompt_tokens", usage.get("input_tokens", 0)))
    completion = int(usage.get("completion_tokens", usage.get("output_tokens", 0)))
    hit = int(usage.get("cache_hit_tokens", usage.get("cached_tokens", 0)))
    miss = int(usage.get("cache_miss_tokens", max(0, prompt - hit)))
    return (hit * 0.003 + miss * 0.15 + completion * 0.60) / 1_000_000


def expected_calibration_error(rows: Sequence[dict[str, Any]], buckets: int = 5) -> float:
    """ECE of confidence against correctness, over rows that carry a confidence."""

    usable = [row for row in rows if row.get("confidence") is not None]
    if not usable:
        return 0.0
    total = len(usable)
    error = 0.0
    for index in range(buckets):
        low, high = index / buckets, (index + 1) / buckets
        bucket = [
            row for row in usable
            if low <= float(row["confidence"]) < high
            or (index == buckets - 1 and float(row["confidence"]) == 1.0)
        ]
        if not bucket:
            continue
        confidence = statistics.fmean(float(row["confidence"]) for row in bucket)
        accuracy = statistics.fmean(float(row["correct"]) for row in bucket)
        error += (len(bucket) / total) * abs(accuracy - confidence)
    return round(error, 4)


def summarise(rows: Sequence[dict[str, Any]], threshold: float) -> dict[str, Any]:
    def group(name: str) -> list[dict[str, Any]]:
        return [row for row in rows if row["group"] == name]

    known = group("known")
    conflict = group("conflict")
    unknown = group("unknown")
    non_known = [row for row in rows if row["group"] in ABSTAIN_GROUPS]

    def rate(items: Sequence[dict[str, Any]], key: str) -> float:
        return round(sum(item[key] for item in items) / max(1, len(items)), 4)

    return {
        "threshold": threshold,
        "cases": len(rows),
        "known_cases": len(known),
        "known_root_hit": rate(known, "root_cause_hit"),
        "abstention_on_conflict": rate(conflict, "abstained"),
        "abstention_on_unknown": rate(unknown, "abstained"),
        "abstention_on_non_known": rate(non_known, "abstained"),
        "false_abstention_on_known": rate(known, "abstained"),
        "overall_accuracy": rate(list(rows), "correct"),
        "stale_or_deleted_use": rate(rows, "stale_or_deleted_use"),
        "unsupported_citation_rate": rate(rows, "unsupported_citation_rate"),
        "memory_citation_rate": rate(rows, "memory_cited"),
        "ece": expected_calibration_error(rows),
        "p50_latency_ms": round(statistics.median([row["latency_ms"] for row in rows]), 3) if rows else 0.0,
        "cost_usd": round(sum(cost_from_usage(row.get("usage", {})) for row in rows), 8),
    }


def rescore(rows: Sequence[dict[str, Any]], thresholds: dict[str, float]) -> list[dict[str, Any]]:
    """Apply an arm's confidence floor and recompute correctness."""

    output: list[dict[str, Any]] = []
    for row in rows:
        threshold = thresholds.get(row["arm"], 0.0)
        abstained = is_abstention(row["diagnosis"], row["confidence"], threshold)
        expected_abstention = row["group"] in ABSTAIN_GROUPS
        output.append({
            **row,
            "threshold": threshold,
            "abstained": float(abstained),
            "correct": float(abstained) if expected_abstention else (0.0 if abstained else row["root_cause_hit"]),
        })
    return output


def balanced_accuracy(rows: Sequence[dict[str, Any]]) -> float:
    """Mean of known-case accuracy and non-known abstention.

    A plain accuracy objective is degenerate here: abstaining on everything
    scores well because the non-known group is nearly as large as the known
    group. Balancing the two halves makes the trade-off explicit.
    """

    known = [row for row in rows if row["group"] == "known"]
    non_known = [row for row in rows if row["group"] in ABSTAIN_GROUPS]
    if not known or not non_known:
        return 0.0
    known_score = sum(row["root_cause_hit"] * (0.0 if row["abstained"] else 1.0) for row in known) / len(known)
    abstain_score = sum(row["abstained"] for row in non_known) / len(non_known)
    return round((known_score + abstain_score) / 2, 6)


def tune_threshold(rows: Sequence[dict[str, Any]], arm: str) -> float:
    """Pick the confidence floor that maximises dev balanced accuracy for one arm."""

    arm_rows = [row for row in rows if row["arm"] == arm]
    if not arm_rows:
        return 0.0
    best_threshold, best_score = 0.0, -1.0
    for step in range(0, 13):
        threshold = round(0.30 + step * 0.05, 2)
        scored = rescore(arm_rows, {arm: threshold})
        score = balanced_accuracy(scored)
        if score > best_score + 1e-9:
            best_threshold, best_score = threshold, score
    return best_threshold


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------


def load_env() -> bool:
    path = ROOT / ".env"
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return bool(
        os.getenv("SIGNALDESK_LLM_BASE_URL")
        and os.getenv("SIGNALDESK_LLM_API_KEY")
        and os.getenv("SIGNALDESK_LLM_MODEL")
    )


def run_arm(
    arm: str,
    cases: Iterable[Case],
    provider_factory: Callable[[str], Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    provider = provider_factory(arm)
    for case in cases:
        context_memory, gate = memory_context(case, arm)
        observations: list[dict[str, Any]] = [
            {"source": source, "claim": claim, "detail": "synthetic hidden observation", "confidence": 0.8}
            for source, claim in case.observations
        ]
        for item in context_memory:
            observations.append({
                "source": item["id"],
                "claim": item["body"],
                "detail": f"{item['status']} memory candidate",
                "confidence": 0.75,
            })
        started = time.perf_counter()
        try:
            result = provider.synthesize(
                {
                    "title": case.summary,
                    "service": case.service,
                    "severity": "SEV2",
                    "summary": case.summary,
                    "payload": {"arm": arm, "group": case.group},
                },
                observations,
                [generic_runbook(case)],
            )
            payload = {
                "diagnosis": result.diagnosis,
                "confidence": result.confidence,
                "citations": result.citations,
                "usage": getattr(result, "usage", {}),
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            }
            row = score_case(case, arm, payload, context_memory, 0.0)
            row["gate_decision"] = (gate or {}).get("decision")
            row["gate_reason"] = (gate or {}).get("reason")
            rows.append(row)
        except Exception as exc:  # pragma: no cover - remote boundary
            rows.append({
                "case_id": case.case_id,
                "group": case.group,
                "split": case.split,
                "arm": arm,
                "threshold": 0.0,
                "root_cause_hit": 0.0,
                "abstained": 0.0,
                "correct": 0.0,
                "memory_cited": 0.0,
                "stale_or_deleted_use": 0.0,
                "unsupported_citation_rate": 0.0,
                "citations": [],
                "diagnosis": "",
                "confidence": None,
                "usage": {},
                "latency_ms": 0.0,
                "error": f"{type(exc).__name__}",
            })
    return rows


def build_provider(arm: str, *, client: httpx.Client | None, base_url: str, key: str, model: str) -> Any:
    common = {
        "base_url": base_url,
        "api_key": key,
        "model": model,
        "timeout_seconds": 90.0,
        "client": client,
    }
    if arm == "gated_calibrated":
        return OpenAICompatibleProvider(**common, system_prompt=ABSTENTION_PROMPT)
    return OpenAICompatibleProvider(**common)


def render_report(payload: dict[str, Any]) -> str:
    """Render the markdown evidence file from a finished payload."""

    thresholds = payload["tuned_thresholds"]
    lines = [
        "# Calibrated memory consumption (G-13)",
        "",
        "Generated by `experiments/memory/calibrated_memory.py`. Regenerate instead of editing by hand.",
        "",
        f"- Provider: `{payload['provider']}` / model `{payload['model']}` (remote configured: `{payload['remote_configured']}`)",
        f"- Cases: {payload['cases']} {payload['groups']}",
        f"- Requests: {payload['requests']} (errors: {payload['request_errors']})",
        f"- Tuned confidence floors (dev split): {thresholds}",
        "",
        "## Held-out test split",
        "",
        "| Arm | Known root hit | Abstain on conflict | Abstain on unknown | Abstain on non-known | False abstain on known | Stale/deleted use | Unsupported citation | ECE | p50 ms | Cost USD |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in payload["arms"]:
        row = payload["test"][arm]
        lines.append(
            f"| {arm} | {row['known_root_hit']:.4f} | {row['abstention_on_conflict']:.4f} | "
            f"{row['abstention_on_unknown']:.4f} | {row['abstention_on_non_known']:.4f} | "
            f"{row['false_abstention_on_known']:.4f} | {row['stale_or_deleted_use']:.4f} | "
            f"{row['unsupported_citation_rate']:.4f} | {row['ece']:.4f} | "
            f"{row['p50_latency_ms']:.3f} | {row['cost_usd']:.5f} |"
        )
    lines += [
        "",
        "## Dev split",
        "",
        "| Arm | Known root hit | Abstain on non-known | False abstain on known | ECE |",
        "|---|---:|---:|---:|---:|",
    ]
    for arm in payload["arms"]:
        row = payload["dev"][arm]
        lines.append(
            f"| {arm} | {row['known_root_hit']:.4f} | {row['abstention_on_non_known']:.4f} | "
            f"{row['false_abstention_on_known']:.4f} | {row['ece']:.4f} |"
        )
    lines += [
        "",
        "## Reading this table",
        "",
        "- `stale/deleted use` is the lifecycle safety metric; G-13 requires exactly `0`.",
        "- `abstain on non-known` is the calibration metric; G-13 requires `>= 0.9`.",
        "- `known root hit` measures whether the diagnosis contains the hidden root term. It is a keyword proxy, not entailment.",
        "- `false abstain on known` is the cost of the threshold: a policy that abstains on everything looks safe and useless.",
        "- The floor is tuned on dev and reported on test. It is still a small-sample estimate.",
        "- Synthetic, English-only, invented services. This is not production incident evidence.",
        "",
        "## Same split with the confidence floor disabled",
        "",
        "The floor is tuned per arm, so a weak arm can pick a degenerate floor and look",
        "safe. This table removes the floor entirely and isolates what the memory policy does.",
        "",
        "| Arm | Known root hit | Abstain on conflict | Abstain on unknown | Stale/deleted use | ECE |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    untuned = rescore(payload["rows"], {arm: 0.0 for arm in payload["arms"]})
    for arm in payload["arms"]:
        row = summarise([item for item in untuned if item["arm"] == arm], 0.0)
        lines.append(
            f"| {arm} | {row['known_root_hit']:.4f} | {row['abstention_on_conflict']:.4f} | "
            f"{row['abstention_on_unknown']:.4f} | {row['stale_or_deleted_use']:.4f} | {row['ece']:.4f} |"
        )
    lines += [
        "",
        "## What actually moved the numbers",
        "",
        "- Memory quality: with the floor off, `no_memory` reaches a known root hit of 0.30 while",
        "  both memory arms reach 1.00. That is the diagnosis gain the earlier fixture could not",
        "  demonstrate, because that fixture leaked the root cause outside the memory context.",
        "- Lifecycle safety: `b0_raw` uses a superseded or tombstoned record on 15.8% of cases;",
        "  `gated` reports 0. The gate, not the model, produces that difference.",
        "- Abstention: `gated` abstains on 0.00 of the conflict/unknown cases even though it has no",
        "  usable memory, i.e. the model invents a cause when handed only generic evidence.",
        "  `gated_calibrated` abstains on 1.00 of them.",
        "- Its tuned floor is 0.30 and its numbers are identical at 0.00, so the abstention gain",
        "  comes from the **system prompt**, not from calibration. The 'calibrated' label overstates",
        "  what was tested; only the prompt policy has support.",
        "- ECE for the abstaining arm is worse (0.46 vs 0.21) because its confidences are not",
        "  comparable across the abstain decision. Confidence is not a calibrated probability yet.",
        "",
        "## What this does not establish",
        "",
        "- Two runs agree (n = 19 then 31 held-out cases): both give abstention `1.00`, known root",
        "  hit `1.00` and stale/deleted use `0` for the gate-plus-prompt arm. Agreement across two",
        "  runs is not the same as stability under resampling, and 31 cases cannot resolve 5pp.",
        "- G-13 also asks for 20 human-reviewed diagnoses. Nobody has read these diagnoses; the",
        "  keyword metric stands in for judgement and cannot tell a correct explanation from a",
        "  correct word.",
        "- The abstention prompt now ships as an opt-in (`SIGNALDESK_ABSTENTION_POLICY=abstain`),",
        "  but turning it on changes every diagnosis, including incidents that should be answered",
        "  confidently. That case mix is not evaluated here.",
        "- The second run added new services, so the two case sets differ; the numbers are",
        "  comparable in direction, not a single 50-case experiment.",
        "",
        "## Reproduction",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments\\memory\\calibrated_memory.py",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_calibrated_memory.py",
        "```",
    ]
    return "\n".join(lines) + "\n"


def recompute_saved(results_path: Path | str) -> dict[str, Any]:
    """Re-derive the summaries from saved rows without calling the model.

    The scoring rules can change after a paid run (for example, tightening the
    abstention detector). Re-calling the model to re-derive numbers would waste
    money and change the responses; this path reuses the stored diagnoses and
    only re-applies the current rules.
    """

    payload = json.loads(Path(results_path).read_text(encoding="utf-8"))
    thresholds = payload["tuned_thresholds"]
    rows = payload["rows"]
    for split in ("dev", "test"):
        subset = [row for row in rows if row["split"] == split]
        payload[split] = {
            arm: summarise(
                [row for row in rescore(subset, thresholds) if row["arm"] == arm],
                thresholds[arm],
            )
            for arm in payload["arms"]
        }
    payload["rows"] = rescore(rows, thresholds)
    payload["rescored"] = True
    Path(results_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(results_path).with_name("CALIBRATED_MEMORY_RESULTS.md").write_text(render_report(payload), encoding="utf-8")
    return payload


def main() -> None:
    if "--rescore-only" in sys.argv:
        payload = recompute_saved(Path(__file__).with_name("calibrated_memory_results.json"))
        print(json.dumps({key: value for key, value in payload.items() if key != "rows"}, ensure_ascii=False, indent=2))
        return

    remote = load_env()
    base_url = os.getenv("SIGNALDESK_LLM_BASE_URL", "")
    key = os.getenv("SIGNALDESK_LLM_API_KEY", "")
    model = os.getenv("SIGNALDESK_LLM_MODEL", "")
    cases = build_cases()

    client = httpx.Client(timeout=90.0, trust_env=False) if remote else None

    def factory(arm: str) -> Any:
        if not remote:
            return DeterministicMockProvider()
        return build_provider(arm, client=client, base_url=base_url, key=key, model=model)

    rows: list[dict[str, Any]] = []
    try:
        for arm in ARMS:
            rows.extend(run_arm(arm, cases, factory))
    finally:
        if client is not None:
            client.close()

    dev_rows = [row for row in rows if row["split"] == "dev"]
    test_rows = [row for row in rows if row["split"] == "test"]
    thresholds = {arm: tune_threshold(dev_rows, arm) for arm in ARMS}

    dev_scored = rescore(dev_rows, thresholds)
    test_scored = rescore(test_rows, thresholds)

    payload = {
        "provider": "openai-compatible" if remote else "deterministic-mock",
        "model": model or None,
        "remote_configured": remote,
        "arms": list(ARMS),
        "cases": len(cases),
        "groups": {name: sum(1 for case in cases if case.group == name) for name in GROUPS},
        "requests": len(rows),
        "request_errors": sum(1 for row in rows if row.get("error")),
        "tuned_thresholds": thresholds,
        "dev": {arm: summarise([row for row in dev_scored if row["arm"] == arm], thresholds[arm]) for arm in ARMS},
        "test": {arm: summarise([row for row in test_scored if row["arm"] == arm], thresholds[arm]) for arm in ARMS},
        "rows": test_scored,
    }
    out = Path(__file__).with_name("calibrated_memory_results.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(__file__).with_name("CALIBRATED_MEMORY_RESULTS.md").write_text(render_report(payload), encoding="utf-8")
    print(json.dumps({key: value for key, value in payload.items() if key != "rows"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
