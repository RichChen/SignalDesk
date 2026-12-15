# Fast decision experiments

These experiments are deliberately small and bounded. Most are deterministic/local controls; the explicitly marked DeepSeek runs use synthetic data and the project `.env`. They decide which ideas deserve a second implementation pass; they do not claim production quality or general model-quality gains.

Promotion decisions live in `GATES.md`, and `scripts/check_gates.py` (also run by `tests/test_gates.py`) fails the suite when a default-path module cites a gate that is not `passed` or whose evidence file has disappeared.

## Reproduce

```powershell
python experiments/rag/run_experiment.py
cd experiments/memory
python run_experiment.py
pytest -q
cd ../orchestration
python -m pytest -q
python fsm_spike.py
..\..\.venv-lg\Scripts\python.exe -m pytest -q test_langgraph_spike.py
python multiagent_ablation.py
python -m pytest -q test_multiagent_ablation.py
cd ..\model_ablation
python run_experiment.py
pytest -q
cd ..\durability
python durable_spike.py
pytest -q
cd ..\memory
python ood_stress.py
pytest -q test_ood_stress.py
cd ..\model_ablation
python hidden_ablation.py
cd ..\rag
python run_real_citation_eval.py
python claim_span_eval.py
cd ..\memory
python semantic_ood.py
cd ..\rl
python observation_policy.py
python offline_bandit.py
cd ..\orchestration
..\..\.venv-lg\Scripts\python.exe durable_compare.py
cd ..\model_ablation
python larger_hidden_ablation.py
cd ..\rag
.\.venv-noisy-embed\Scripts\python.exe noisy_embedding_gate.py
python claim_generalization_eval.py
python claim_rules_eval.py
cd ..\memory
..\rag\.venv-noisy-embed\Scripts\python.exe real_embedding_memory.py
python memory_consumption_ablation.py
python hidden_memory_consumption.py
cd ..\rag
python claim_adversarial_eval.py
cd ..\memory
python safety_replay.py
cd ..\productization
python run_memory_review_eval.py
cd ..\connectors
python connector_e2e_replay.py
python loki_e2e_replay.py
cd ..\rag
python claim_hardened_eval.py
cd ..\replay
python failure_matrix.py
```

The LangGraph command is optional and uses the isolated environment created by the capability gate.

## Results

| Area | Comparison | Result | Decision |
|---|---|---|---|
| Retrieval | BM25 vs A0-RRF on 30 documents / 60 queries | Recall@5 `0.6667 -> 1.0000`; MRR `0.5833 -> 0.8333`; root-cause hit@1 `0.50 -> 0.667`; p50 about `0.25ms` | Keep A0-RRF as the next RAG baseline; replace TF-IDF with one real embedding model before claiming semantic benefit |
| Memory lifecycle | no-memory vs B0 on 30 incidents / 60 queries | factual hit `0 -> 1`; time consistency `1`; conflict resolution `1`; deletion residual `0`; p50 lookup about `0.016ms` | Keep B0 data model; next test must include semantic noise, OOD facts, stale memories, and real retrieval |
| Orchestration | dependency-free FSM | checkpoint/replay, approval resume, 3 evidence items, 3 unique citations, 10 events; 2 tests pass | Keep as reference control plane |
| Orchestration | equivalent LangGraph 1.2.20 spike | interrupt/checkpoint/resume works; 3 evidence items, 3 unique citations, 5 events; test passes | LangGraph is viable as an adapter, but no production advantage is established |
| Multi-agent | single vs parallel specialists vs parallel + verifier on 12 fixed incidents | coverage `0.667 -> 1.000`; unsupported claim `0.333 -> 0`; root-cause hit `0 -> 1`; latency units `9 -> 5` | Keep the parallel + verifier shape as a hypothesis; it still needs a model-backed replication |
| Model-backed harness | single vs parallel vs verifier on 12 cases with no provider | Deterministic-mock gave coverage `1.0`, unsupported `0`, root hit `0.25`, p50 `~0.004ms` | Keep the offline control; do not treat it as an LLM quality result |
| Real DeepSeek Flash harness | single vs parallel vs verifier on the same 12 synthetic cases, 36 requests, `deepseek-flash` | coverage/root hit `1.0` for all; unsupported claim `0.6111 -> 0.6736 -> 0`; p50 `3504ms -> 3314ms -> 3220ms`; observed usage cost about `$0.00794` off-peak / `$0.01589` peak | Keep verifier only as an experimental path; hidden/noisy replication is required |
| Hidden/noisy DeepSeek Flash harness | single vs two specialists vs verifier on 6 held-out synthetic incidents, 24 actual requests | current-runbook coverage `1.0` and root hit `1.0` for all; strict unsupported citation `0.7722 -> 0.6631 -> 0.7806`; p50 `3544 -> 6467 -> 10957ms`; cost envelope `$0.043-$0.086` | Keep specialists behind a feature flag; add typed evidence/version gates because the verifier did not remove stale/noisy citations |
| Larger hidden DeepSeek Flash harness | single vs two specialists on 20 held-out variants derived from 6 base incident families, 60 requests; parallel outputs rescored with typed gate | coverage/root hit `1.0`; strict unsupported `0.7625 -> 0.6816` raw; raw stale `0.0100 -> 0.0509`; typed gate rejected all stale IDs; p50/p95 `3721/4838 -> 6339/8318ms`; cost `$0.02013` off-peak | Keep the gate mandatory and specialists feature-flagged; no multi-agent quality gain is established because all arms hit root cause `1.0`; this is not 20 independent incident families |
| Real DeepSeek RAG citation grounding | generation vs generation+verifier on 12 synthetic cases, 24 requests | current-runbook recall `1.0`; strict runbook-only precision `0.3333` in both modes; verifier accepted current source in `1.0` but did not improve claim-level precision; observed usage 51,768 tokens, about `$0.0211` off-peak | Keep RAG as a first-class path; build deterministic claim-to-span/source typing checks before promoting an LLM verifier |
| Deterministic claim-to-span gate | 20 versioned runbook pairs / 40 sources / 100 claims covering supported, partial, unsupported, stale, and unknown citations | supported precision/recall `1.0`; unsupported false-accept `0`; stale/unknown rejection `1.0`; p50/p95 `0.0279/0.0384ms` | Keep as an offline evidence gate; add paraphrase, negation, and human-checked claims before wiring it into the live diagnosis path |
| Claim-to-span generalization gate | 20 services / 100 typed sources / 200 claims with paraphrase, negation, numeric/time conflict, cross-source, partial, stale, and unknown cases | mixed exact status accuracy `0.50`; supported precision/recall `0.25/0.3333`; paraphrase recall `0`; negation/numeric/temporal false accept `1.0`; cross-source recall `0`; stale/unknown rejection `1.0` | Keep out of live path until polarity, numeric/time normalization, cross-source composition, and human-checked labels exist |
| Claim rules upgrade spike | Same 200 claims with synonym, polarity, numeric/time, and cross-source rules | status accuracy `1.0`; supported precision/recall `1.0/1.0`; paraphrase/cross-source recall `1.0`; negation/numeric/temporal false accept `0`; stale/unknown rejection `1.0`; p50/p95 `0.0706/0.0937ms` | Keep offline; rules are English-specific and controlled, so human-checked/adversarial validation is still required |
| Adversarial claim grounding | 240 claims covering units, ranges, scope attacks, double negation, time windows, cross-source, mixed Chinese/English, lexical overlap | lexical status accuracy `0.1667`; rules `0.2500`; rules supported precision/recall `0.3333/0.1667`; double-negation/range/unit/time/scope failures remain | Keep out of live rejection; add scoped polarity, unit conversion, interval reasoning, multilingual normalization, and human-checked labels |
| Durability contract | stdlib append-only journal with 6 crash/duplicate cases | All cases recovered `COMPLETED`; 3 evidence records; side effect count `1`; duplicate-safe | Keep the idempotency/replay contract; defer Temporal until process-independent waits or workflow versioning are required |
| Temporal server | pinned `temporalio/temporal:1.4.1` + `temporalio==1.35.0`; retryable Activity, approval Signal, duplicate start/signal | Activity attempts `2`; workflow `COMPLETED`; duplicate start rejected; duplicate signal safe; evidence `metrics/logs/deploy` | Temporal is technically viable for cross-process waits/retries; still a focused smoke test, not load/operations proof |
| Memory stress/OOD | B0 on 1,000 facts, 100 updates, 1,000 exact, 200 case-noise, 100 temporal, 100 OOD queries | exact/noise/temporal hit `1.0`; stale use `0`; deletion residual `0`; OOD false positive `0`; p95 `1.80ms` | Keep B0 semantics; add semantic paraphrase and indexed storage before claiming memory quality |
| Memory semantic/OOD gate | 1,000 active facts + 100 conflict + 100 deletion + 100 OOD + 200 paraphrase queries | B0 paraphrase hit `0`; conflict current `1.0`; deletion abstention `1.0`/residual `0`; OOD abstention `1.0`/FP `0`; char-TFIDF paraphrase `1.0` but deletion/OOD FP `1.0` | Keep B0 as authority; semantic retrieval may only candidate-generate behind status/version/service/abstention gates |
| Real embedding memory gate | 1,000 active facts + 100 conflict + 100 deletion + 100 OOD + 200 paraphrase queries, FastEmbed BGE-small | exact/paraphrase/conflict hit `1.0`; deleted/OOD abstention `1.0`; false positive `0`; superseded use `0`; p50/p95 `11.87/33.38ms`; build `20.4s` | FastEmbed is a safe opt-in candidate generator after active/service/version filters; memory-augmented synthesis remains untested |
| DeepSeek memory-consumption ablation | 8 held-out synthetic incidents × 3 contexts, 24 requests | root hit `1.0` for no-memory/B0/FastEmbed; memory citation `0 -> 1.0`; unsupported citation `0.6667 -> 0.5000/0.5208`; stale/deleted use `0`; p50 `2358/3512/2559ms`; observed cost about `$0.00674` off-peak | Safety and citation path work, but diagnosis gain is unproven because the fixture leaks root-cause terms; repeat with hidden root detail and contradictory memories |
| Hidden DeepSeek memory consumption | 8 known + 2 unknown incidents × 3 contexts, 30 requests | no-memory known root hit `0`; B0 hit `1.0` but stale/deleted use `0.10`; FastEmbed filtered hit `0.875`, stale/deleted use `0`; unknown abstention `0.5` for both memory arms; p50 `3235/4262/3188ms`; cost about `$0.00910` off-peak | Keep lifecycle gate mandatory; memory can reveal hidden causes, but B0 leakage and unknown-case behavior block promotion |
| B0 contradiction safety gate | 2 offline cases with contemporaneous conflicting values | ambiguous conflict abstains; authoritative source priority resolves lower-confidence rival; 2 tests pass | Keep as an opt-in safety layer; exact-key and caller-supplied priorities are not semantic contradiction detection |
| B0 safety-gate replay | 100 deterministic cases covering single facts, conflicts, source priority, low confidence, tombstones, and OOD keys | decision accuracy `1.0`; raw B0 selected all 25 ambiguous conflicts; safety gate selected `0`; stale/tombstoned use `0` | Product-facing gate preserves abstention and lifecycle safety; semantic contradiction and calibration remain unproven |
| Productized DeepSeek memory/evidence review | 4 synthetic incidents × no-memory/approved-memory/abstain-memory, 12 requests | approved-memory root hit `0.75` overall (`3/3` known cases), runbook recall `1.0` all arms; stale/deleted use `0`; evidence review `4/4` accepted for approved memory and `4/4` abstain for other arms; rerun cost about `$0.00483` off-peak | Keep memory/evidence review mandatory and feature-flagged; promising hidden-root signal, but sample and rerun variance are too small for a general quality claim |
| Connector evidence-review replay | Prometheus MockTransport → ReadOnlyTelemetry → InvestigationEngine → evidence hash/review API | 1 mock request; 3 evidence records; connector/access provenance present; content hash chain valid; review status `abstain` before approval; run remains `AWAITING_APPROVAL` | Connector provenance and review boundaries work end-to-end; provider availability and real diagnosis quality remain untested |
| Bounded RSI | 28 traces: train/dev/hidden; proposal→replay→promotion with immutable model/tool/permission/evaluator gates | good proposal promoted; unsafe shortcut rolled back; tool-schema mutation rejected; 3 tests pass | Keep as a control-plane experiment only; real model traces and held-out incidents are required before policy promotion |
| Real embedding | live direct install of `fastembed==0.9.1`, `BAAI/bge-small-en-v1.5` (384d, ~67.2MB cache) on fixed 30-document/60-query corpus | A0-RRF+fastembed Recall@5 `1.0000`; MRR `0.8167`; citation precision `0.2`; root hit@1 `0.6333`; p50 `112.8ms`, p95 `198.6ms` | Real semantic arm works through direct access; keep TF-IDF as offline fallback and accept the latency tradeoff only when quality gates require it |
| Noisy/versioned embedding gate | 70 docs / 80 queries with current, superseded, irrelevant, paraphrase, stale-trap, and OOD cases | filtered TF-IDF: Recall/MRR/root-hit `1.0/1.0/1.0`, stale/OOD FP `0/0`, p50/p95 `0.17/0.18ms`; filtered FastEmbed: `1.0/0.9417/0.8833`, stale/OOD FP `0/0`, p50/p95 `14.96/35.35ms`; unfiltered FastEmbed stale/OOD FP `1.0/1.0` | Keep metadata/version/status/abstention gates mandatory; TF-IDF remains default and FastEmbed stays opt-in |
| Provider probe | local endpoints/env detection | no configured provider; localhost Ollama/OpenAI-compatible ports did not respond; no secrets printed | Keep deterministic default; rerun model-backed ablation when a local or hosted endpoint is configured |
| Temporal adapter | optional app adapter with lazy import and fallback | default in-process path remains offline; Temporal backend is selected only by config and records fallback reason | Keep the adapter boundary; use the pinned Temporal smoke path when cross-process waits/retries are needed |
| FSM vs LangGraph durable gate | same typed state, SQLite checkpoint store, 6 failure points, approval resume, duplicate approval | both adapters recovery `1.0`, duplicate side-effect cases `0`, trace completeness `1.0`, p50 checkpoint writes `8` | No winner yet; LangGraph is viable but adds no measured benefit in this gate, so keep explicit FSM as control plane and treat LangGraph as optional adapter |
| RL data contract | 500 deterministic trajectories; heuristic vs random offline replay | heuristic hit `1.0`, mean reward `0.9796`; random hit `0.15`, mean reward `0.1291`; state/action/reward hashes persist in SQLite | Keep logging only; collect real/human-reviewed traces before LinUCB/Thompson or offline RL |
| Offline contextual bandit gate | 250 train + 250 held-out synthetic trajectories; heuristic vs contextual UCB vs random with IPS | heuristic direct hit/reward `1.0/0.9799`; UCB `0.836/0.815`; random `0.204/0.183`; IPS high variance | Keep the data contract and evaluator; do not claim policy improvement or online exploration from this closed-world fixture |
| Bounded offline policy evaluation | 250 train + 250 row-disjoint same-family holdout + 100 unknown-family safety holdout | safe heuristic known hit `1.0000`, OOD unsafe action `0`; contextual UCB known hit `0.7800`, OOD unsafe action `1.0000`; external requests/production side effects `0` | Evaluator contract passed, learned policy and promotion gate failed. Keep as an RL-lite research artifact and do not promote without human-reviewed or real traces |
| Family-holdout transfer/safety probe | 144 train rows from 3 families + 144 test rows from 3 disjoint families; family markers/template IDs have zero overlap | safe heuristic test abstain `1.0000`, unsafe `0`; contextual UCB test hit `0.3333`, unsafe `0.6667`; random unsafe `0.9097`; external requests/production side effects `0` | Stronger synthetic transfer probe confirms the learned arm is unsafe on unseen families. Evaluator contract passes, promotion gate fails; do not call this production or real-incident generalization |
| RL outcome closure | 200 deterministic SQLite trajectories from telemetry decision through approval/rejection | terminal rate `1.0`; terminal outcome rate `1.0`; duplicate closure safe; approved rate `0.75` | Keep outcome closure in the app; collect real/human-reviewed outcomes before policy training |
| Outcome closure replay | 200 SQLite-backed observation decisions closed through approval outcomes, including repeated closure calls | terminal rate `1.0`; terminal outcome rate `1.0`; duplicate-safe `true`; approved rate `0.75` | Keep terminal closure in the approval path; this validates replay integrity, not reward quality |
| Loki read-only connector | MockTransport → LokiJSONConnector → ReadOnlyTelemetry → InvestigationEngine → hash/review | 1 mock request, 2 log streams, 4 total records including the runbook and synthesis. Content hash and chain verified, provenance `connector=loki-http`, `access=read-only`. Review `abstain`, pending `schedule_followup`, external requests `0`. | Opt-in adapter. Live Loki authentication, tenants and rate limits remain untested. |
| Hardened claim grounding | Same 240-claim adversarial fixture, three arms, imported not copied | lexical `0.1667` → rules `0.2500` → hardened `1.0000`; supported P/R `1.0/1.0`; unsupported false-accept `0`; p50 `0.27ms` | Fixture coverage, not generalization: `ground_claims_hardened` stays out of the live rejection path and G-12 stays blocked |
| Independent claim holdout | 200 claims written after the rules were frozen, 10 new domains, labels declared per case | hardened `0.6000` accuracy / `0.2844` unsupported false-accept; paraphrase `0.05`; `cross_source` `0.50`; `lexical_trap` `0.25` | The adversarial `1.0000` was fixture coverage. Keep G-12 and G-22 blocked |
| LLM verifier on that holdout | 200 real DeepSeek Flash calls, verifier sees only claim + cited text | accuracy `0.6000 → 0.8750`; unsupported false-accept `0.2844 → 0.0092`; supported recall `0.8352`; p50 `1.17s`; cost `$0.0213` | Errors move from false-accept to `partial` (human review), but same-family data, one run, and `0.8750 < 0.9`: G-23 stays blocked |
| Cross-family label check | 100 cases stratified 10 per category from the same frozen holdout; a different family reads only the claim + cited spans | cross-family accuracy `0.9100`, unsupported false-accept `0.0175`; same-family on the same 100 rows `0.8700` / `0.0175`; per-case agreement `0.9400` | **8 of 9 cross-family errors are cases where both families agree and the frozen label disagrees** — that is label defect, not judge error. Four rule groups went to `CLAIM_LABEL_DISPUTES.md` |
| Label adjudication | Owner ruled on five rules; 19 of 200 labels changed through a documented overlay; frozen fixture untouched | same-family `0.8750 → 0.9600`; cross-family `0.9100 → 0.9800`; deterministic `hardened` `0.6000 → 0.5500` (worse) | The gain is partly mechanical: every ruling moved toward a rater. On the 100 cases no cross-family judge saw, frozen labels give `0.8800` and adjudicated give `0.9600`; `0.8800` is the number with no selection effect. Rule A also reclassified the only documented false-accept (`lt-19`), so `lexical_trap` loses one adversarial case |
| Restored lexical adversarial set | 15 cases outside the holdout: 12 mechanism-level traps + 3genuinely equivalent controls | verifier catches `11/12` traps with `0` false accepts, but accepts only `1/3` controls → balanced accuracy `0.6250` vs `0.5000` for answering `unsupported` to everything; deterministic gate `0.1667` balanced with 4 outright false accepts | Mechanism-level substitutions are still caught, so rule A did not soften the category wholesale. But the same semantic pattern as `lt-19` (`lx-13`) is now judged `partial`, so that pattern is **not reproducible** and cannot be quoted as a supported capability |
| Calibrated memory consumption | 82 cases (60 known / 8 conflict / 14 unknown) × 4 arms, 328 real DeepSeek Flash calls; held-out known 40 | assertion metric: `gated_calibrated` known `0.9750` (39/40), keyword `1.0000`, clean subset `0.9688`; non-known aggregate abstention `0.9091` with the tuned floor (`conflict 0.7500`, `unknown 1.0000`); floor-off aggregate `0.8182`; `b0_raw` stale/deleted use `0.1613` → `0` gated | Memory helps the clean subset (`no_memory` `0.12` vs `gated` `0.91` with the floor off). The online investigator now enforces a narrow abstention boundary when `SIGNALDESK_ABSTENTION_POLICY=abstain`, but that opt-in path has not been re-evaluated on confident real incidents. The aggregate clears the bar by one case (`c-search-boost` sits exactly on the floor). G-13's current `passed` state is based on a separate frozen human-review snapshot |
| Human spot check | Owner reviewed 20/20 held-out diagnoses plus 11/11 abstention cases from the frozen `review_sheet_source.json` snapshot (31 cases / 62 calls) | conservative score `0.9750` (19 correct, 1 partial); the `k-warehouse-sync` dispute is retained in `human_review.json` | This is complete human coverage for the frozen review snapshot, not a re-review of the newer 82-case run; do not combine the numbers as one run |
| Keyword metric audit | Re-read every held-out diagnosis against its `root_cause_hit`; then replaced the metric | The old substring check counted refusals as hits (`k-warehouse-sync`) and could not tell that the root word sits in the observations on 8/40 held-out known cases. `root_cause_asserted` fixes both: same 248-call run rescores `1.0000 → 0.9500` | Reported next to the old number (`known_root_hit_keyword`) so the change is auditable; still lexical, so the human review stays mandatory |
| Fixed replay recovery matrix | Durable FSM with normal path plus crashes after `triage`, `evidence`, `verify`, `synthesize`, and `approval` | 6/6 cases recover to `COMPLETED`; every case has exactly one simulated side effect and a complete trace; suite manifest is hashed | Keep as the pre-RL control-plane contract; next feed real and human-confirmed traces into the same replay artifact |

## What is established

- A0-RRF improves retrieval metrics on the fixed synthetic corpus while adding negligible local latency.
- B0 lifecycle semantics are correct for approval, supersession, conflict resolution, and tombstone deletion.
- Both the explicit FSM and LangGraph can express the five-node workflow and human approval interrupt.
- On a deterministic control-flow fixture, parallel evidence specialists plus a typed verifier improve coverage and remove noisy claims.
- The provider and evaluation harness can run offline, and the same structured path has now been exercised against the configured DeepSeek Flash endpoint using synthetic data only.
- DeepSeek Flash returned current-runbook citations and root-cause terms reliably on the small ordinary and hidden fixtures, but free-form citation lists remained noisy.
- The larger hidden run shows typed/version filtering removes stale citation IDs without extra model calls, while parallel specialists roughly double latency and do not improve root-cause hit on the fixture.
- The real citation-grounding run measured usage and cache counters without persisting the API key or raw response.
- The noisy/versioned embedding gate confirms that metadata and abstention filters are more important than the choice between TF-IDF and FastEmbed for stale/OOD safety.
- FastEmbed can safely retrieve controlled semantic memory candidates when only active records are indexed and service/version/abstention filters are applied, but model consumption is still untested.
- The first real memory-consumption run shows approved memory enters the context and is cited without stale/deleted use, but it does not improve root-cause hit on the current fixture.
- The hidden memory run shows approved memory can recover hidden roots, but lifecycle leakage and one FastEmbed miss keep memory augmentation out of the default diagnosis path.
- The deterministic claim-to-span gate handles exact supported/partial/unsupported and stale/unknown cases on its controlled fixture with no false accepts.
- The durability contract is implementable with an append-only journal and idempotency keys before introducing an external workflow service.
- A pinned Temporal server and SDK can execute retryable Activities, approval Signals, and duplicate-safe workflow boundaries in a focused smoke test.
- B0 remains correct under a larger deterministic stress fixture with supersession, temporal queries, and tombstone deletion.
- B0 remains safe under semantic/OOD stress when treated as the authoritative lifecycle store; lexical similarity alone resurrects deleted/OOD facts.
- The application now records replayable read-only observation decisions with state hashes, candidate actions, policy version, reward, and outcome.
- A bounded RSI control plane can promote safe configuration proposals and reject unsafe or schema-changing proposals on hidden replay gates.

## What is not established

- The hardened claim gate scores `1.0` on the adversarial fixture only because the rules were written after reading that fixture's failure modes; on an independent 200-claim holdout it drops to `0.6000` with `0.2844` unsupported false-accept and paraphrase `0.05`. The earlier score was fixture coverage, not entailment capability.
- The LLM verifier's `0.8750` / `0.0092` was measured with a holdout written by the same model family that judged it, in a single run, and still sits below the 0.9 bar. It also raises review load (supported recall `0.8352`, `0.5165` when conjoined with the deterministic gate) and handles `time_window` only at `0.50`.
- The cross-family check (`0.9100` / `0.0175`) removes the label-family bias but not the other three: latency and cost are missing because a pasted answer carries no timing or billing, the sample is 100 cases (binomial half-width about ±5.6pp, so `0.91` is statistically indistinguishable from the `0.90` bar), and the frozen labels themselves are now known to be contested on at least 8 percent of cases. **On those 8 cases both families agree with each other and disagree with the label**, which is why they were escalated to a human worksheet rather than counted as judge errors. Until those four rules are settled, G-22's "independent holdout" is not fully independent.
- The memory result establishes that approved memory raises **asserted** root-cause hits on the clean subset from `0.12` to `0.91` (floor off) and that the lifecycle gate removes stale/deleted use (`0.1613 → 0`) across 82 synthetic cases. It does not establish that the abstention prompt generalises: the tuned confidence floor is inert, the `0.9091` abstention sits one case above the bar, and the human review covers a separate frozen 31-case snapshot rather than the newer 82-case run.
- The old `1.00` root-cause figure was a proxy that failed twice: `k-warehouse-sync` was counted as a hit although the model refused (the root terms sit in the in-context memory text), and on 8 of 40 held-out known cases the root word also sits in the observations, so the no-memory arm can copy it. The metric is now `root_cause_asserted`, the old number is reported alongside as `known_root_hit_keyword`, and the claim "memory lifts root-cause hit from 0.55 to 1.00" stays withdrawn.
- The abstention metric in the first version of this report was overstated: the detector matched the substring `lack`, so an ordinary phrase counted as a refusal. After switching to word-boundary patterns the A-section false-abstention rate is `0.050` rather than `0.100`, and the earlier `0.935` overall accuracy becomes `0.968`. Saved responses were rescored rather than re-requested.
- The abstention policy now exists as an opt-in (`SIGNALDESK_ABSTENTION_POLICY=abstain`) but has not been evaluated on incidents that should be answered confidently, so enabling it could suppress correct diagnoses.
- The Loki and GitHub connectors are exercised only through `httpx.MockTransport`; authentication, tenant isolation, rate limiting, and non-200 recovery are untested.
- RAG semantic arm now has a real fastembed result, but the measured latency is much higher than TF-IDF and the corpus is still synthetic.
- Synthetic retrieval labels do not prove incident diagnosis quality.
- B0 does not prove that a language model benefits from long-term memory.
- The LangGraph spike uses an in-memory checkpointer; it does not compare durable Postgres persistence, failure injection, or operational overhead.
- The multi-agent ablation is a deterministic control-flow test, not evidence that LLM multi-agent reasoning beats a single LLM.
- The successful fastembed run does not establish production throughput or quality on noisy real runbooks.
- The ordinary and hidden model-backed ablations are small synthetic evaluations; they do not establish production incident quality, multi-agent superiority, or robust entailment.
- The larger hidden multi-agent run still uses synthetic incidents; typed filtering improves citation safety but does not demonstrate a diagnosis-quality gain from parallel reasoning.
- The claim-to-span gate is lexical and controlled; it does not yet handle negation, complex paraphrase, cross-source composition, or real runbook language.
- The generalization gate confirms these limitations: lexical overlap accepts negation and numeric/time conflicts and misses paraphrases and cross-source support.
- The rules upgrade fixes those controlled failure modes, but its explicit English patterns are not yet a general entailment system.
- The adversarial claim set breaks both gates on units, ranges, scope, double negation, mixed language, and cross-source composition.
- The citation verifier did not improve strict precision on the RAG fixture and did not remove noisy/stale citations on the hidden fixture; an LLM verifier alone is not a sufficient evidence gate.
- The durability spike is not a Temporal benchmark because no Temporal server was available locally.
- The B0 stress fixture uses exact keys and case noise, not semantic paraphrases or a language model.
- The memory semantic gate uses a character TF-IDF proxy, not a neural embedding, and does not prove that an LLM benefits from long-term memory.
- The DeepSeek memory-consumption fixture exposes root-cause terms outside the memory context, so equal root-cause hit is not evidence that memory helped.
- The initial provider probe found no endpoint before the project `.env` was configured; later DeepSeek runs used the project `.env` without printing the key.
- The Temporal smoke test does not establish production operations, throughput, or migration safety.
- The FSM/LangGraph durable gate uses a shared SQLite checkpoint contract; it does not compare Postgres, LangGraph-native persistence, multi-worker operations, or load.
- The bounded RSI result does not establish model self-improvement.
- No result justifies online RL or an unrestricted multi-agent swarm yet.
- The observation-policy replay is a schema/replay smoke test; its heuristic advantage is built into the synthetic fixture and is not a policy-quality result.
- The contextual-bandit replay is also synthetic; IPS has high variance and the UCB arm does not beat the hand-written heuristic.
- The observation decision contract now closes with terminal approval/rejection outcomes and is idempotent, but it still contains no real operator labels.

## Post-freeze optional work

The current product and evaluation line is complete enough to present and should be frozen here.
The following items are deliberately conditional rather than an active sprint:

1. **Owner scoring (G-22/G-23/G-24).** Fill the prepared review sheets only when a stronger claim-grounding or memory-review claim is needed; these gates remain outside the default path.
2. **Concrete deployment target.** If a real connector, controlled action, or cross-process worker is later required, add credentials and a run-version/connector-side idempotency fence first, then rerun the relevant operations drills.
3. **Policy-learning research.** Collect human-reviewed traces with propensities, abstention labels, and independent incident families before comparing policies again. The bounded RL-lite result is not a promotion signal.
4. **Otherwise, stop.** Do not add PPO/GRPO, unrestricted multi-agent execution, or framework migrations without a concrete use case and a measurable acceptance bar.

## Stop conditions

- Retrieval: no end-to-end citation/root-cause improvement after the real embedding gate.
- Memory: any deletion residual, stale-fact regression, or OOD collapse that cannot be bounded by policy.
- Multi-agent: hidden model-backed gains disappear, or cost/latency grows by more than roughly 50% without a measured quality benefit.
- Framework: no reduction in failure-handling code or recovery defects under the same persistence and fault-injection test.
- Temporal: no reproducible benefit for cross-process recovery or human waits.
- RSI: any proposal that changes a forbidden surface, regresses hidden quality/safety, or lacks a rollback record.

