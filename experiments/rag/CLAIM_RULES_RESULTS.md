# Claim grounding rules spike

This offline spike adds four explicit rules to the lexical claim gate:
synonym normalization, polarity compatibility, numeric/time compatibility, and
cross-source composition. It reuses the 200-claim fixture from the
generalization gate. The rules are English-specific and are not wired into the
live diagnosis path.

The result is recorded in `claim_rules_results.json`. It is a feasibility
check, not a semantic entailment proof. Any promotion still requires human
checked claims and a broader language/domain evaluation.

## Results

On the same 200-claim fixture, the rules gate reached status accuracy `1.0`,
supported precision/recall `1.0/1.0`, paraphrase recall `1.0`, cross-source
recall `1.0`, and stale/unknown rejection `1.0`. Negation, numeric-conflict,
and temporal-conflict false-accept rates were all `0`; p50/p95 evaluation
latency was `0.0706/0.0937 ms`.

This is a controlled fixture result. The rules are English-specific, rely on
explicitly chosen synonym and number patterns, and do not prove entailment for
open-ended text, scope, sarcasm, units, or multilingual claims. Keep the
evaluator offline until a human-checked set and adversarial tests cover those
failure modes.

