# Noisy/versioned embedding gate

This run compares lexical and real embedding retrieval on a controlled but
harder corpus: 70 documents (40 current runbooks, 30 superseded runbooks, and
10 unrelated active documents) and 80 queries (30 paraphrases, 30 stale traps,
and 20 OOD queries). The corpus is synthetic and contains no production data.

The filtered A0 arms apply service and lifecycle metadata before ranking. The
unfiltered FastEmbed arm is included only to show the cost of skipping those
filters.

## Results

| Arm | Recall@5 | MRR | Root hit@1 | Citation precision@5 | Stale false accept | OOD false accept | p50 / p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| BM25 unfiltered | 0.5000 | 0.2500 | 1.0000 | 0.1000 | 0.9875 | 1.0000 | 1.58 / 1.76 |
| A0-RRF TF-IDF + metadata | 1.0000 | 1.0000 | 1.0000 | 0.2000 | 0.0000 | 0.0000 | 0.17 / 0.18 |
| A0-RRF FastEmbed + metadata | 1.0000 | 0.9417 | 0.8833 | 0.2000 | 0.0000 | 0.0000 | 14.96 / 35.35 |
| A0-RRF FastEmbed unfiltered | 0.6333 | 0.2900 | 1.0000 | 0.2400 | 1.0000 | 1.0000 | 22.53 / 42.30 |

FastEmbed used `BAAI/bge-small-en-v1.5`, 384 dimensions. The first model build
took about 27.9 seconds while the cached rerun took about 1.8 seconds. Query
latency excludes the one-time model build.

## Interpretation

The filtered FastEmbed arm preserved Recall@5 and eliminated stale/OOD false
accepts, but it did not improve this fixture's root-hit or MRR over the
transparent TF-IDF arm. The unfiltered arm demonstrates why vector similarity
cannot be allowed to bypass service, version, status, and abstention checks.

The current decision is to keep TF-IDF as the deterministic default and retain
FastEmbed as an opt-in semantic candidate generator. A production promotion
would require a human-checked noisy runbook set and an end-to-end grounded
diagnosis gain, not retrieval metrics alone.

## Reproduce

```powershell
foreach($name in @('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')){
  Remove-Item -Path ("Env:" + $name) -ErrorAction SilentlyContinue
}
experiments/rag/.venv-noisy-embed/Scripts/python.exe experiments/rag/noisy_embedding_gate.py
```

Raw per-query results are in `noisy_embedding_results.json`.
