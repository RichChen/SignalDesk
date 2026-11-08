# Claim-to-span generalization gate

This offline experiment extends the deterministic lexical evaluator with 20
synthetic services and 200 claims over 100 typed source records. Categories are
exact support, lexical paraphrase, negation, numeric conflict, temporal
conflict, cross-source composition, partial support, unsupported claims,
superseded citations, and unknown citations.

All labels are generated from the fixture contract. The `review_like` subset
contains two services per category and is a deterministic audit slice; it is
not human annotation and must not be described as human-reviewed evidence.

## Results

The raw results are in `claim_generalization_results.json`. The important
finding is that the gate continues to reject stale and unknown source IDs, but
lexical overlap is insufficient for semantic entailment:

- exact status accuracy is `0.50`, supported precision `0.25`, and supported
  recall `0.3333` across the mixed fixture;
- lexical paraphrase recall is `0.0` for the controlled substitutions used
  here, so the evaluator is brittle even before negation is considered;
- cross-source recall is `0.0` because the current evaluator scores each cited
  source independently instead of composing evidence;
- negation false-accept is `1.0` because the source terms match while the word
  `no` changes the claim polarity;
- numeric and temporal conflicts can also be accepted when most words overlap;
- exact, partial, stale, and unknown cases remain useful controls; paraphrase
  is intentionally retained as a failure case rather than counted as a pass.

This is a failure analysis, not a promotion result. The next implementation
should add polarity, numeric/time normalization, and claim-level evidence
composition before the evaluator is allowed to reject or approve live model
claims. A human-checked set is still required after those rules are added.

## Reproduce

```powershell
python experiments/rag/claim_generalization_eval.py
python -m pytest -q tests/test_claim_generalization.py
```

No API calls or production data are used.
