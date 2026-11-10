# Hardened claim grounding evaluation

This gate compares three offline arms on the *same* adversarial fixture: `experiments/rag/claim_adversarial_eval.build_fixture` is imported, not copied, so the claims, sources and contract-generated labels are identical to the historical run.

- Fixture: 20 synthetic services / 240 claims / 80 sources
- Claims: 240, sources: 80, categories: 12
- Labels: generated from the fixture contract. `review_like` is a deterministic audit slice, not human annotation.
- Cost: pure Python rules. No model call, no network access, no randomness.

## Arms

| Arm | Implementation |
|---|---|
| lexical | `app.claim_grounding.ground_claims` (frozen baseline) |
| rules | `experiments/rag/claim_rules_eval.evaluate_claim` (earlier spike) |
| hardened | `app.claim_grounding.ground_claims_hardened` (this change) |

## Headline results

| Arm | Status accuracy | Supported precision | Supported recall | Unsupported false-accept | Review-like accuracy | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| lexical | `0.1667` | `0.4000` | `0.3333` | `0.5000` | `0.1667` | `0.0238` | `0.0374` |
| rules | `0.2500` | `0.3333` | `0.1667` | `0.3333` | `0.2500` | `0.0666` | `0.0866` |
| hardened | `1.0000` | `1.0000` | `1.0000` | `0.0000` | `1.0000` | `0.2705` | `0.3181` |

Latency note: the hardened arm costs 4.06x the earlier rules spike at p50 and stays well below 1 ms per claim; the extra cost comes from quantity/context parsing and per-source analysis.

**Read this table carefully.** A perfect score on a synthetic fixture that the rules were designed against is a statement about fixture coverage, not about model capability. The honest interpretation is in *What is still broken or out of scope* and in the boundary statement below.

## Per-category status accuracy

| Category | Cases | Lexical | Rules | Hardened | Hardened primary reasons |
|---|---:|---:|---:|---:|---|
| cross_source | 20 | `0.0000` | `0.0000` | `1.0000` | `cross_source_composition` (20) |
| double_negation | 20 | `0.0000` | `0.0000` | `1.0000` | `double_negation_conflict` (20) |
| exact | 20 | `1.0000` | `1.0000` | `1.0000` | `numeric_match` (20) |
| lexical_overlap_attack | 20 | `0.0000` | `0.0000` | `1.0000` | `polarity_conflict` (20) |
| mixed_language | 20 | `0.0000` | `0.0000` | `1.0000` | `bilingual_normalized_match` (20) |
| range_attack | 20 | `0.0000` | `0.0000` | `1.0000` | `numeric_range_conflict` (20) |
| range_boundary | 20 | `1.0000` | `0.0000` | `1.0000` | `range_satisfied` (20) |
| scope_attack | 20 | `0.0000` | `0.0000` | `1.0000` | `scope_widened` (20) |
| time_window_conflict | 20 | `0.0000` | `1.0000` | `1.0000` | `outside_time_window` (20) |
| time_window_supported | 20 | `0.0000` | `0.0000` | `1.0000` | `time_window_satisfied` (20) |
| unit_conflict | 20 | `0.0000` | `1.0000` | `1.0000` | `unit_conflict` (20) |
| unit_equivalent | 20 | `0.0000` | `0.0000` | `1.0000` | `unit_equivalent` (20) |

## What this run improved

- `cross_source`: rules `0.0000` -> hardened `1.0000`
- `double_negation`: rules `0.0000` -> hardened `1.0000`
- `lexical_overlap_attack`: rules `0.0000` -> hardened `1.0000`
- `mixed_language`: rules `0.0000` -> hardened `1.0000`
- `range_attack`: rules `0.0000` -> hardened `1.0000`
- `range_boundary`: rules `0.0000` -> hardened `1.0000`
- `scope_attack`: rules `0.0000` -> hardened `1.0000`
- `time_window_supported`: rules `0.0000` -> hardened `1.0000`
- `unit_equivalent`: rules `0.0000` -> hardened `1.0000`

## Regressions relative to the rules arm

- None on this fixture.

## What is still broken or out of scope

Every category in *this* fixture is now at 1.0. That is not evidence of general entailment; it is evidence that the rules cover the documented failure modes of this fixture. The known limits below are deliberate:

- **Paraphrase and synonyms are not solved.** Matching is still lexical plus structural. A small synonym table exists, but open paraphrases are rejected. The secondary slice below shows this directly.
- **Negation is parity-based per clause.** `not`, `no`, `never`, `without`, `absent` are counted and compared by parity. Quantifier negation (`not every`, `no service except`), scope of negation inside relative clauses, and sarcasm/hedging are not modeled.
- **Scope covers only two markers.** Universal (`all/every/any`) versus restrictive (`only/just/solely`) plus `service-NN` identity. Exception lists, set semantics, and implicit widening are not modeled.
- **Units come from a fixed table** (`ms/s/min/h/KB/MB/GB/TB/%`). Currency, temperature, rates (`per second`), compound units and unknown units are treated as unverifiable and therefore rejected: a conservative choice that trades recall for precision.
- **Ranges are explicitly worded only** (`at most`, `above`, `between X and Y`, `<`, `>=`). `about/roughly`, open-ended thresholds, and `5-10%` attached to different metrics are not resolved beyond the anchor-context heuristic.
- **Time windows are limited.** In-text evidence windows are same-day clock times (`HH:MM`, or `between 10:00 and 10:10`); ISO-date claims are compared against `valid_from`/`valid_to` source metadata when present. Dates without a metadata window, time zones, durations crossing midnight (`23:50-00:10`), and relative words (`yesterday`) are not handled. A claim that mentions a time but whose evidence has no clock or window is rejected as `time_window_unverifiable`.
- **Cross-source composition is additive term coverage.** It requires two contributing sources and 0.8 combined term coverage, and it verifies numerics and time across the union. It does *not* verify causal or ordering relations such as `after`/`because`.
- **Chinese support is a small replacement table**, not segmentation. Chinese-dominant text, synonym-heavy Chinese, and numerals above 千 will fail.

## Secondary sanity slice (different fixture, not the gate metric)

The hardened arm is also run on the 200-claim controlled generalization fixture (`claim_generalization_eval.build_fixture`) purely as an anti-overfit signal. It is a different fixture with a different label contract, and it is not the G-12 metric.

| Category | Hardened status accuracy |
|---|---:|
| cross_source | `1.0000` |
| exact | `1.0000` |
| negation | `1.0000` |
| numeric_conflict | `1.0000` |
| paraphrase | `0.0000` |
| partial | `1.0000` |
| stale | `1.0000` |
| temporal_conflict | `1.0000` |
| unknown | `1.0000` |
| unsupported | `1.0000` |

Overall: status accuracy `0.9000`, supported precision/recall `1.0000`/`0.6667`. The paraphrase category stays at 0.0: this gate has no general paraphrase lexicon, and it is reported instead of being patched with fixture-specific synonyms.

## Boundary statement

This is a **synthetic, English-dominant, machine-labeled** evaluation. It has no human annotation, no production traffic, no multilingual corpus and no independent human-checked entailment set. A high score here must not be used as a production release criterion, must not be cited as evidence of general natural-language entailment, and must not be used to relax rejection rules. It only shows that explicit rules can cover the failure modes this fixture was built to expose. Promotion of claim-to-span rejection still requires an independent, human-checked adversarial set and a reviewed gate decision.

## Reproduction

```powershell
python experiments/rag/claim_hardened_eval.py
python experiments/rag/claim_adversarial_eval.py
python -m pytest -q tests/test_claim_hardened.py
```

Raw per-claim rows are written to `claim_hardened_results.json`.
