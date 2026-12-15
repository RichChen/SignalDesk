# Postmortem generation (G-33)

The evidence chain previously had one consumer: the incident it was collected for. A postmortem
is the second use, and it is only worth having if every sentence can be traced back to a row.

```powershell
GET /api/incidents/{incident_id}/postmortem?format=md
GET /api/incidents/{incident_id}/postmortem            # JSON, with per-finding verification state
```

For an archived review artifact, use the dependency-free CLI. It reads the same database rows,
runs the same self-verification, and writes atomically so a partial file is never presented as a
finished report:

```powershell
python scripts/export_postmortem.py --db .\\data\\signaldsk.db `
  --incident inc-123 --run run-456 --format md --output .\\archives\\inc-123.md
```

Existing files are protected by default; pass `--force` only when replacing an intentional
export. Omitting `--output` prints the verified JSON/Markdown to stdout, which is useful for a
ticketing or object-storage wrapper. The exporter does not call a model and does not change the
database.

## What it does, and what it deliberately does not

| | |
|---|---|
| Input | the `timeline` and `evidence` rows already in the database |
| Model calls | **none** |
| Output | a structured report where every evidence finding cites an id |
| Checked | that each cited id resolves to evidence **belonging to this incident** |
| **Not** checked | that the evidence **supports** the sentence it is attached to |

That last row is the whole point of this document. "This id exists" and "this id backs this
claim" are different guarantees, and only the first is provided here. It is the same gap the
claim-grounding gate has not closed, so the report says so in its own text rather than leaving a
reader to assume otherwise.

## Why no model call

A generator that re-asks a model can produce a narrative the record no longer supports, and
nothing would notice — the prose would be fluent and the citations plausible. Deriving the report
from rows makes drift impossible by construction. Paraphrasing is avoided for the same reason: the
factual spine quotes evidence rather than rewriting it.

## Structure

```json
{
  "incident": {"id": "...", "service": "...", "severity": "...", "status": "..."},
  "runs":     [{"id": "...", "status": "...", "diagnosis": "...", "confidence": 0.89}],
  "chain":    {"valid": true, "checked": 6},
  "evidence": [{"text": "metrics: ...", "evidence_ids": ["1"], "state": "entailment_unchecked"}],
  "ruled_out": [{"text": "Memory gate abstained (no_eligible_fact)...", "state": "cited"}],
  "actions":   [{"text": "Action `pause_rollout` ended as PENDING.", "state": "cited"}],
  "open_items": [{"text": "Whether the diagnosis correctly explains ...", "state": "cited"}],
  "stats": {"evidence_rows": 6, "cited": 6, "unresolved": 0, "recorded_decisions": 2}
}
```

Four citation states, and the distinction between them is the substance of the module:

| State | Meaning |
|---|---|
| `cited` | a recorded decision (abstention, action state, scope limit) — not an evidence claim |
| `entailment_unchecked` | every id resolves; support is not verified here |
| `unknown_evidence` | at least one id is not in this incident's chain |
| `no_citation` | a finding that cites nothing |

## Self-verification, and refusal to serve

`verify()` re-resolves every citation against the database rather than trusting the report's own
labels. The endpoint runs it before responding and returns **500** when it fails, because serving
a structurally broken document as if it were sound is worse than not serving one.

Tested by monkeypatching the verifier to fail and asserting the endpoint refuses.

## "Ruled out" is the most useful section

A real postmortem's value is often in what was *not* concluded. The generator surfaces:

- memory-gate abstentions and their reason (`no_eligible_fact`, `unresolved_contradiction`);
- citations the gate refused, with the refusal reason;
- action states.

These carry no evidence id because they are **records of decisions**, not claims about evidence.
The exemption is explicit and labelled, not an oversight.

## Still open

- **Entailment is not verified.** The largest gap, stated above and in the report itself.
- **No operator scoring.** The report is structurally checkable but nobody has rated whether it
  reads well. A cited report can still be a bad postmortem.
- **No incident-recovery outcome.** The report cannot say whether the incident was actually
  resolved, because nothing records that. It records what was observed and what was approved.
- **No built-in retention policy.** The CLI can archive a verified report, but choosing how long
  to retain incident data and exports remains a deployment policy rather than an automatic purge.
- **Section ordering is fixed.** A real postmortem often leads with impact and duration; this one
  leads with evidence because that is what it can substantiate.

## Guarding the ledger itself

While building this, the change log in `GATES.md` was overwritten **five times** by the same
mistake: anchoring a text replacement on an entry's opening, which consumes the opening and glues
two entries together. Each was found by eye afterwards, and none of them looked wrong in a diff —
the file still read as an ordinary list.

`tests/test_ledger_history.py` now compares the working tree against `HEAD`:

- every committed entry must still be present **verbatim**;
- no entry may appear twice;
- the entry count may not decrease;
- every entry must begin with a date, because a consumed opening leaves a fragment without one.

Its boundary is stated in the test rather than implied: it catches an overwrite *before it is
committed*. Once an overwrite is committed and later repaired in a new commit, `HEAD` becomes the
new baseline and the guard passes. **It protects the working session, not history.**

`experiments/deploy/ledger_guard_check.py` manufactures the exact mistake and asserts the guard
goes red, so the guard is itself verified rather than assumed.

One failure mode was worth recording: the guard initially **skipped itself** on Windows, because
`git show` output was decoded as gbk and raised inside a reader thread — surfacing as a warning,
not a failure. A test that disables itself on an encoding detail is worse than no test, since it
looks like coverage. The decoding is now explicit and all seven checks run.
