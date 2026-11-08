# Deterministic claim-to-span gate

This experiment evaluates the evidence gate that runs after model synthesis.
It is deliberately model-free: a model is allowed to propose claims and
citations, but acceptance depends on source status and lexical evidence spans.

## Fixture

- 20 versioned runbook pairs, 40 source records total;
- 100 claims: 20 supported, 20 partial-support, 20 unsupported, 20 superseded, and 20 unknown-source cases;
- source types include runbook and observation-compatible metadata;
- no API calls and no personal or production data.

## Results

| Metric | Result |
|---|---:|
| Exact status accuracy | `1.0000` |
| Supported precision | `1.0000` |
| Supported recall | `1.0000` |
| Unsupported false-accept rate | `0.0000` |
| Superseded-source rejection | `1.0000` |
| Unknown-source rejection | `1.0000` |
| p50 latency | `0.0279 ms` |
| p95 latency | `0.0384 ms` |

The evaluator returns matched terms and character spans for supported or
partial citations. Partial citations are routed to review and are not added to
`accepted_citations`; superseded and unknown sources are rejected before text
matching. This closes the source/version integrity gap exposed by the real
DeepSeek runs, while remaining separate from semantic entailment.

## Limits

The fixture uses controlled English and lexical normalization. It does not
prove paraphrase entailment, multilingual support, negation handling, or
production document chunking. The next gate should add human-labelled
paraphrases and negated claims, then compare this deterministic evaluator with
an LLM verifier without allowing the verifier to override source status.

## Reproduction

```powershell
python experiments/rag/claim_span_eval.py
```

Raw rows are written to `claim_span_results.json`.
