# Adversarial claim grounding evaluation

This offline fixture compares the lexical gate with the rule-enhanced gate on
240 contract-labeled claims across 20 synthetic services. It includes unit
equivalence/conflict, range boundaries, scope attacks, double negation, time
windows, cross-source composition, mixed Chinese/English terminology, and
lexical-overlap attacks. `review_like` is a deterministic audit slice and is
not human annotation.

## Results

| Arm | Status accuracy | Supported precision/recall | Review-like accuracy | p50/p95 ms |
|---|---:|---:|---:|---:|
| Lexical | `0.1667` | `0.4000 / 0.3333` | `0.1667` | `0.0252 / 0.0383` |
| Rules | `0.2500` | `0.3333 / 0.1667` | `0.2500` | `0.0684 / 0.0904` |

The rules arm rejects numeric and time conflicts, but it still fails several
adversarial cases:

- unit equivalence and supported time windows are false rejects because no
  unit conversion or interval reasoning exists;
- double negation and lexical-overlap attacks are false accepts because the
  current polarity check is document-wide and does not model clause scope;
- cross-source composition and mixed Chinese/English terminology are false
  rejects without a richer evidence graph and multilingual normalization;
- range boundaries need explicit `under/at most/above` semantics.

The result is a failure-analysis gate. It does not justify wiring either arm
into live claim approval. The next implementation should add scoped polarity,
unit normalization, interval reasoning, and human-checked multilingual/domain
claims before any automatic rejection or memory promotion.

## Reproduction

```powershell
python experiments/rag/claim_adversarial_eval.py
python -m pytest -q tests/test_claim_adversarial.py
```

No API calls or production data are used. Raw per-claim results are in
`claim_adversarial_results.json`.
