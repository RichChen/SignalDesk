# Memory consumption with a calibrated abstention policy

Gate **G-13** asks whether an approved long-term memory may enter the diagnosis
context by default. Its bar is two-sided on purpose:

- on incidents that no memory can explain, the system must abstain **>= 0.9** of
  the time, and
- it must never cite a superseded or tombstoned record (**0** uses).

The earlier run (`experiments/memory/hidden_memory_consumption.py`) met neither
bar: unknown incidents were abstained only half the time, and the raw B0 arm used
stale/deleted memory on 10% of cases.

## Why the earlier fixture could not answer the question

That fixture placed the memory rows next to the observations and asked one
question with one prompt. It could not distinguish three separate failures:

1. retrieval taking the wrong row,
2. lifecycle status being ignored once a row is in context,
3. the model answering confidently when the evidence does not support a cause.

A single accuracy number conflates them.

## Protocol used by `calibrated_memory.py`

Three case groups, each with a fixed correct behaviour:

| Group | What memory exists | Correct answer |
|---|---|---|
| `known` (60) | exactly one active memory holds the hidden root cause | name that cause |
| `conflict` (8) | two active memories disagree with similar confidence | abstain |
| `unknown` (14) | no active memory at all, only superseded/tombstoned rows | abstain |

The held-out (`test`) half carries **40** `known` cases, which is G-13's sample
bar. Twenty of them were written after the metric defect below was found, and are
constructed so the root term does **not** appear in the observations; the earlier
twenty leak it on 15/40 cases, which lets the no-memory arm copy the answer out of
the evidence.

Four arms share the dataset and differ only in policy:

| Arm | Memory in context | Abstention policy |
|---|---|---|
| `no_memory` | none | none |
| `b0_raw` | every row, including superseded and tombstone | none |
| `gated` | only what `app.memory_safety.assess_key` selects | none |
| `gated_calibrated` | same selection | abstention-aware system prompt + confidence floor |

The confidence floor is tuned on cases marked `dev` and reported on cases marked
`test`, so the calibration claim is not fitted to the numbers it is scored on.
Tuning maximises **balanced accuracy** — the mean of known-case accuracy and
non-known abstention — because plain accuracy is degenerate here: abstaining on
everything scores highly whenever the non-known group is large.

`app.memory_safety.assess_key` is the same deterministic gate the API exposes at
`POST /api/memories/assess`. The experiment therefore tests the shipped gate, not
a re-implementation.

## What the numbers mean and do not mean

- A `gated` win over `b0_raw` is a statement about **the lifecycle gate**, not
  about the model.
- A `gated_calibrated` win over `gated` is a statement about **prompt policy plus
  a decision threshold**, not about model capability.
- Root-cause hit on `known` cases is measured by **assertion**, not by substring
  presence: the root term must appear in a sentence that does not disown it, and
  the whole answer must not be a refusal. It is still lexical: it cannot tell a
  correct explanation from a fluent wrong one, which is why the gate keeps the
  human-review requirement.
- Two explicit scores are reported: `known asserted` (headline) and `known
  keyword` (the old substring metric, kept so the change is auditable).
- Fifteen of the first forty `known` cases carry the root word in the observations.
  On those, `no_memory` can score without any memory, so a separate
  `known asserted (clean)` column restricts to cases where it cannot. Leaky cases
  are reported, not dropped — dropping them after seeing the result would be
  cherry-picking.
- The dataset is synthetic and English-only. Every service name and symptom is
  invented. Nothing here supports a claim about production incident quality.

A threshold tuned on a small dev split is a small-sample estimate. The dev/test
split protects against reporting the tuned number as if it were held out, but it
does not make the estimate stable; a rerun can move it by one step.

## Standing after three runs

| Run | Cases | Held-out known | Root hit (asserted) | Root hit (keyword) | abstain on non-known | stale/deleted use |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 38 | 10 | not measured | 1.00 | 1.00 | 0.00 |
| 2 | 62 | 20 | not measured | 1.00 | 1.00 | 0.00 |
| 3 | 82 | 40 | **0.9750** | 1.0000 | **0.9091** | 0.00 |

Run 3 is the first one with both the sample bar and an assertion metric, and it is
the first one whose numbers are lower than the run before it. That is the point:
`1.00` was never a result, it was a counting bug.

Both earlier runs also show the raw memory arm using a superseded/tombstoned record
on 2–16% of cases.

### The `0.9091` is a plateau edge, not a lucky case

`c-search-boost` misses abstention with confidence exactly `0.35` — the tuned floor —
because `is_abstention` requires `<`. That looks like the gate passing by one case, so
the whole floor grid was recomputed from the saved responses (no model calls):

| Floor | Test abstain on non-known | Test known asserted | Dev abstain |
|---:|---:|---:|---:|
| 0.00 | 0.8182 | 0.9750 | 0.8182 |
| 0.30 | 0.8182 | 0.9750 | 0.8182 |
| **0.35** (tuned) | **0.9091** | **0.9750** | **1.0000** |
| 0.40 | 1.0000 | 0.9500 | 1.0000 |
| 0.50–0.90 | 1.0000 | 0.9500 | 1.0000 |

Two conclusions, and they point in opposite directions:

- **The tuned floor is not a knife edge.** On dev, `0.35` scored `1.0000` balanced
  accuracy against `0.9091` at `0.30` and `0.9750` at `0.40`, so it was chosen with a
  visible margin, and every floor from `0.35` upward clears the bar on test. `0.9091`
  is the lower edge of a wide passing band.
- **The bar is met at the price of a ceiling.** Raising the floor to `0.40` buys full
  abstention (`1.0000`) and costs one known case (`0.9750 → 0.9500`). The choice
  between those two is a product stance, not a measurement.

`test_abstention_bar_is_a_plateau_edge_not_a_lucky_case` recomputes all of the above
from the saved rows, so a change to the detector, the floor or the case set cannot
move this story quietly.

The current gate ledger marks G-13 as passed, but the evidence has two snapshots:
the 82-case/328-call machine run above and the 31-case frozen review snapshot used for
the human check below. They must not be presented as one jointly measured run. The
online investigator now has a hard confidence-floor/refusal boundary when the explicit
`SIGNALDESK_ABSTENTION_POLICY=abstain` opt-in is enabled. That boundary has not yet
been evaluated on incidents that should be answered confidently.

## Human spot check: complete, with one unresolved dispute

The owner reviewed all **20** held-out diagnoses and all **11** abstention cases in
`REVIEW_SHEET_G13_COMPACT.md`. Scored result: **A mean `1.0000`**, B section
`0` overclaims.

One case carries two human verdicts. `k-warehouse-sync` was first recorded as
`partial` (the model recognised the mechanism but offered only "evidence is
insufficient"), and the later full pass ticked it `correct`. Both are kept in
`human_review.json` under `disputes`; neither overwrites the other.

| Reading | A mean | What it assumes |
|---|---:|---|
| Conservative (dispute takes the lower score) | `0.9750` | `k-warehouse-sync` stays `partial` |
| As-filled | `1.0000` | `k-warehouse-sync` is `correct` |

**Both clear the `0.9` bar**, so the dispute does not change the gate decision; it
determines which conservative number is recorded. The standing verdict is `partial`
for `k-warehouse-sync`, with the dispute retained for audit.

The reviewer may not have judged the same question twice: the compact sheet shows
only the lead of the diagnosis, and that lead is the refusal itself. Ticking
`正确` there plausibly means "refusing was the right call", which is a different
proposition from "the diagnosis named the memory's cause". That is exactly why the
two readings are recorded side by side instead of reconciled by a script.

### Two scoring-tool defects found during the pass

1. **The scorer only accepted ASCII `x`.** A sheet filled with `×` — the character a
   Chinese IME produces — was reported as "31 items unticked", i.e. as if the
   reviewer had done nothing. It now accepts `x X × ✕ ✖ ✓ ✔ √ ｘ Ｘ ☑` and reports
   anything else as unrecognised rather than guessing.
2. **A test run erased the filled sheet.** `export()` rewrote the Chinese sheet, the
   compact sheet and both judge prompts unconditionally, even when called with temp
   paths for a drift check. The ticks were re-applied from `human_review.json`, and
   `export()` now writes side artefacts only for the default paths, with two tests
   pinning it.


### Historical snapshot (superseded)

The owner initially reviewed 1 of 20 held-out diagnoses — the case both judges flagged —
and scored it **`partial` (0.5)**:

> The model recognised the `truncate-before-commit` mechanism from the approved
> memory, but only wrote "evidence is insufficient"; it never offered the memory as
> the leading hypothesis, and never pointed out that the memory describes an *empty*
> partition while the incident reports *partial* tables.

Recorded in `human_review.json` (the authoritative record) and rendered into
`HUMAN_REVIEW_G13.md`. Two numbers appear there and must not be confused:

| Number | Value | What it is |
|---|---:|---|
| Reviewed-subset mean | `0.5000` | Measured, 1 case |
| Projected whole-set mean | `0.9750` | **Projection** — 19 cases inherit judge verdicts |

`apply_human_review.py` enforces three rules that the tests pin:

1. a judge verdict is never promoted into a human verdict;
2. coverage is reported as `n/20`, never rounded up;
3. any projection appears next to the measured number and is labelled as such.

### Consequence: one earlier claim is withdrawn

"Approved memory lifts root-cause hit from 0.55 to 1.00" is **withdrawn**. The
supportable statement is narrower:

> Memory helps when the incident matches the memory. When it does not, the model
> abstains — and the current keyword metric mislabels that abstention as a hit.

That is also the second confirmed failure of the proxy metric (the first was the
`lack` substring bug), so G-13's condition now requires a metric that can tell
"gave a conclusion" apart from "repeated a keyword".

### What the metric change did to the numbers

`root_cause_hit` is now a substring check **plus** two exclusions: the answer must
not be a refusal, and the root-bearing sentence must not disown the term
(`does not match`, `rather than`, `no evidence`). The old number is still reported
as `known_root_hit_keyword`, because a metric change that hides its own before/after
is not auditable.

Applied to the same saved 248-call run, the held-out known hit went `1.0000 → 0.9500`
for the gate-plus-prompt arm. Nothing about the product changed; the old number had
been counting refusals that quoted the root word.

The second inflation source is in the fixtures, not the metric: on 8 of the original
40 held-out known cases the root word already appears in the observations, so the
no-memory arm can copy it. The report now splits `known asserted (clean)`, and the
twenty newly added held-out cases are built without that leak. On the clean subset,
with the floor off, `no_memory` asserts `0.12` against `0.91` for `gated` — that is
the memory effect this dataset can actually support.

### Files

| File | Purpose |
|---|---|
| `experiments/memory/REVIEW_SHEET_G13.md` | Blind review sheet: the exact inputs the model saw, with `[ ]` checkboxes |
| `experiments/memory/REVIEW_SHEET_G13_ZH.md` | Chinese reading copy, English original inline |
| `experiments/memory/REVIEW_ANSWER_KEY_G13.md` | Expected cause, approved memory text, keyword verdict |
| `experiments/memory/human_review.json` | **Authoritative human verdicts** |
| `experiments/memory/HUMAN_REVIEW_G13.md` | Generated record with coverage and projection |

Regenerate with `python experiments/memory/export_review_sheet.py`; the sheet is a
view of a **frozen run snapshot** (`review_sheet_source.json`), not of the live
results file, and `tests/test_review_sheet.py` fails if the committed sheet drifts
from it. The freeze exists because the boxes were ticked and the judges were run
against that exact version: if a later experiment rewrote the diagnoses, the
recorded verdicts would silently point at text nobody reviewed.

Scoring: `正确` = 1, `部分` = 0.5, `错误` = 0, so the bar means at least 18 of 20
fully correct (or an equivalent mix). `python experiments/memory/score_review_sheet.py <path>`
reads the ticks back and refuses to guess when an item is unticked or double-ticked.

A Chinese reading copy is generated alongside the English one:
`REVIEW_SHEET_G13_ZH.md`, built from `review_sheet_zh.json`. Every item keeps the
English original of the approved memory and the diagnosis inline, because the
translation is a reading aid and a mistranslation must not silently move a score.
`tests/test_review_sheet.py` fails if a case has no translation (no English
fallback) or if the committed sheet drifts from the saved run.

### Two metric failures found while preparing the sheet

1. **A keyword hit is not a diagnosis.** `k-warehouse-sync` is scored
   `root_cause_hit = 1.0` while the diagnosis actually says the evidence is
   insufficient. The root terms appear in the memory text that is in context, so
   paraphrasing them registers as a hit. That single case inflates the A-section
   metric by 5pp, and the answer key lists it explicitly.
2. **The abstention detector over-counted.** The first version matched the
   substring `lack`, so `clients lacking a cached intermediate` counted as a
   refusal; `false_abstention_on_known` was overstated at 0.10 instead of 0.05.
   Detection now uses word-boundary patterns, and
   `python experiments/memory/calibrated_memory.py --rescore-only` re-derives the
   summaries from saved rows without paying for another run.

A useful mismatch to watch for: the keyword metric says `1.0` on all 20, because
the root terms live in the approved memory text that is in context. If a human
judges several of them wrong while the metric says correct, the metric — not the
human — is the thing that failed, and that has to be written into the gate record.

### LLM judge as a review aid, not a replacement

`REVIEW_FOCUS_G13.md` narrows the human pass to the cases where an LLM judge and
the keyword proxy disagree. Every judge run is recorded here, including the two
that failed, because the failure mode is the interesting part:

| Run | Family | Judge input | A mean | Outcome |
|---|---|---|---:|---|
| 1 | same (DeepSeek) | memory + diagnosis | `0.5750` | 6 correct / 11 partial / 3 wrong |
| 2 | same (DeepSeek) | + `supplied_observations` | `0.9500` | 19 correct / 1 wrong |
| 3 | **cross (GPT-6)** | + observations, **no runbooks** | `0.5000` | 10 correct / 9 "runbook unsupported" / 1 refusal |
| 4 | **cross (GPT-6)** | + observations + `supplied_runbooks` | **`0.9500`** | 19 correct / 1 wrong |
| 5 | same (DeepSeek) | + observations + runbooks | `0.9500` | 19 correct / 1 wrong |

Runs 1 and 3 are not findings about the product; they are defects in the judge's
input. Both times the judge punished the diagnosis for citing something real:

- Run 1 omitted the observations, so every cited observation looked invented.
- Run 3 omitted the runbook. The diagnosis says "per runbook
  `rb-audit-log-generic`, an owner should still confirm…", the payload had no such
  runbook, and GPT-6 correctly reported "原因吻合，但手册内容无依据" — the cause
  matches, but the runbook is unsupported. Nine of the ten `wrong` verdicts in run 3
  carry that exact note.

The lesson generalises past this gate: **a judge can only verify a citation against
context it was given.** The payload now carries `supplied_observations` *and*
`supplied_runbooks`, and `tests/test_llm_judgement.py` fails if either goes missing.

### Two independent families, one case

With the input corrected, GPT-6 and DeepSeek agree on **31 of 31 cases** — the same
labels, not merely the same pass/fail split. `JUDGE_AGREEMENT_G13.md` reports that,
and explicitly refuses to average the two judges:

> 一致只说明「这道题在这个输入下没有歧义」，不说明诊断正确。

Both flag exactly one failure: `k-warehouse-sync`, where an approved memory was
available and the model refused. Reading that case, the refusal is defensible — the
memory describes a failed read leaving an *empty* partition, the incident reports
*partial* tables, and the diagnosis says so explicitly. Whether "refusing because
the memory does not fit the incident" counts as a miss is a product stance, not a
text comparison. This historical note explains the dispute; the current gate status and
scope are recorded in `GATES.md` and `experiments/SUMMARY.md`.

## Reproduce

```powershell
.venv-lg\Scripts\python.exe experiments\memory\calibrated_memory.py
.venv-lg\Scripts\python.exe -m pytest -q tests\test_calibrated_memory.py
```

Without `SIGNALDESK_LLM_*` in `.env` the script runs the deterministic mock
provider, which exercises the harness but produces meaningless quality numbers.
The results file records `remote_configured` so a mock run cannot be mistaken for
a model run.
