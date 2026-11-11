"""Generate a postmortem from the frozen timeline and hash chain.

The value of this module is not that it writes prose. It is that every sentence in the output
either cites evidence that exists in the incident's own hash chain, or is marked as unable to.
A postmortem that reads well and cannot be checked is the same as one written from memory.

Four rules, each testable:

1. **No model call.** The input is the timeline and the evidence rows already in the database.
   A generator that re-asks a model can produce a narrative that no longer matches the record,
   and nothing would notice.
2. **Every finding carries evidence ids.** A finding with no citation is not silently dropped;
   it is recorded with a reason, because a dropped claim is indistinguishable from a claim that
   was never made.
3. **Ids are checked against the chain, not against the text.** Each citation must resolve to an
   evidence row belonging to this incident.
4. **The report states what it cannot verify.** "This id exists" and "this id supports this
   sentence" are different claims, and only the first is checked here. That gap is the same one
   ``claim_grounding`` has not closed, so it is named rather than papered over.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Sequence

from .db import Database

# Citation states, ordered by how much they actually guarantee.
CITED = "cited"                      # resolves to an evidence row in this incident
UNKNOWN = "unknown_evidence"         # id does not exist in the chain
NO_CITATION = "no_citation"          # a finding that cites nothing at all
ENTAILMENT_UNCHECKED = "entailment_unchecked"  # id exists; support is not verified here


@dataclass
class Finding:
    """One sentence of the report plus what backs it."""

    text: str
    evidence_ids: list[str] = field(default_factory=list)
    state: str = CITED
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "evidence_ids": list(self.evidence_ids),
            "state": self.state,
            "detail": self.detail,
        }


def _evidence_index(db: Database, incident_id: str) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in db.list_evidence(incident_id)}


def _cite(finding: Finding, known: dict[str, dict[str, Any]]) -> Finding:
    """Resolve a finding's citations against the incident's own chain."""

    if not finding.evidence_ids:
        finding.state = NO_CITATION
        finding.detail = "no evidence id supplied; this cannot be checked against the record"
        return finding
    missing = [item for item in finding.evidence_ids if item not in known]
    if missing:
        finding.state = UNKNOWN
        finding.detail = f"ids not present in this incident's chain: {', '.join(missing)}"
        return finding
    finding.state = ENTAILMENT_UNCHECKED
    finding.detail = (
        "every id resolves to evidence in this incident; whether the evidence *supports* the "
        "sentence is not verified by this generator"
    )
    return finding


def _evidence_findings(db: Database, incident_id: str, run_id: str | None) -> list[Finding]:
    """One finding per evidence row, citing itself.

    Trivial by construction, and that is the point: the factual spine of the report is the
    evidence chain, quoted rather than paraphrased. Paraphrasing here would introduce exactly the
    drift this module exists to avoid.
    """

    rows = db.list_evidence(incident_id, run_id)
    findings: list[Finding] = []
    for row in rows:
        source = str(row.get("source") or "unknown")
        findings.append(
            Finding(
                text=f"{source}: {row['claim']}",
                evidence_ids=[str(row["id"])],
                state=CITED,
                detail="direct quote of an evidence row",
            )
        )
    return findings


def _ruled_out(db: Database, incident_id: str, run_id: str | None) -> list[Finding]:
    """What the system declined to conclude, and why.

    This section is the most useful part of a real postmortem and the easiest to omit, because it
    contains no findings — only decisions not to have findings.
    """

    findings: list[Finding] = []
    for event in db.list_timeline(incident_id, run_id):
        meta = event.get("metadata") or {}
        if event["kind"] == "memory_review" and meta.get("decision") == "abstain":
            finding = Finding(
                text=f"Memory gate abstained ({meta.get('reason')}); no stored lesson was treated as current.",
                evidence_ids=[],
                state=CITED,
                detail="abstention is a recorded decision, not a missing citation",
            )
            findings.append(finding)
        if event["kind"] == "diagnosis":
            rejected = (meta.get("citation_gate") or {}).get("rejected") or []
            for item in rejected:
                findings.append(
                    Finding(
                        text=(
                            f"Diagnosis cited `{item.get('source_id')}`, which the gate refused "
                            f"({item.get('reason')}); it is not treated as support."
                        ),
                        evidence_ids=[],
                        state=CITED,
                        detail="refusal recorded by the citation gate",
                    )
                )
    return findings


def _action_findings(db: Database, incident_id: str) -> list[Finding]:
    findings: list[Finding] = []
    for action in db.list_actions(incident_id):
        findings.append(
            Finding(
                text=(
                    f"Action `{action.get('kind')}` ({action['risk']} risk) ended as "
                    f"{action['status']}."
                ),
                evidence_ids=[],
                state=CITED,
                detail="action state is a recorded row, not a claim about evidence",
            )
        )
    return findings


def _open_items(db: Database, incident_id: str, run_id: str | None) -> list[Finding]:
    """Things this report cannot establish, stated as such."""

    items: list[Finding] = [
        Finding(
            text=(
                "Whether the diagnosis correctly explains the incident is not established here; "
                "this report quotes evidence and records decisions, it does not judge causality."
            ),
            evidence_ids=[],
            state=CITED,
            detail="scope limit of the generator, recorded on purpose",
        )
    ]
    chain = db.verify_evidence_chain(incident_id)
    if not chain.get("valid"):
        items.append(
            Finding(
                text=f"The evidence chain failed verification at `{chain.get('broken_at')}`; "
                "treat every citation above as unverified.",
                evidence_ids=[],
                state=CITED,
                detail="chain integrity failure",
            )
        )
    return items


def generate(db: Database, incident_id: str, run_id: str | None = None) -> dict[str, Any]:
    """Build a postmortem for one incident (optionally one run)."""

    incident = db.get_incident(incident_id)
    if incident is None:
        raise KeyError(incident_id)

    known = _evidence_index(db, incident_id)
    runs = db.list_runs(incident_id) if run_id is None else [db.get_run(run_id) or {}]

    evidence_findings = _evidence_findings(db, incident_id, run_id)
    ruled_out = _ruled_out(db, incident_id, run_id)
    actions = _action_findings(db, incident_id)
    open_items = _open_items(db, incident_id, run_id)

    # Everything that carries citations goes through the resolver. Findings that are records
    # rather than claims (abstentions, action states, scope limits) are exempt by construction,
    # and that exemption is stated in the report rather than left implicit.
    for finding in evidence_findings:
        _cite(finding, known)

    chain = db.verify_evidence_chain(incident_id)
    cited = [item for item in evidence_findings if item.state == ENTAILMENT_UNCHECKED]
    unresolved = [
        item for item in evidence_findings if item.state in {UNKNOWN, NO_CITATION}
    ]

    return {
        "incident": {
            "id": incident_id,
            "title": incident.get("title"),
            "service": incident.get("service"),
            "severity": incident.get("severity"),
            "status": incident.get("status"),
        },
        "runs": [
            {
                "id": run.get("id"),
                "status": run.get("status"),
                "diagnosis": run.get("diagnosis"),
                "confidence": run.get("confidence"),
            }
            for run in runs
            if run.get("id")
        ],
        "chain": chain,
        "evidence": [finding.as_dict() for finding in evidence_findings],
        "ruled_out": [finding.as_dict() for finding in ruled_out],
        "actions": [finding.as_dict() for finding in actions],
        "open_items": [finding.as_dict() for finding in open_items],
        "stats": {
            "evidence_rows": len(evidence_findings),
            "cited": len(cited),
            "unresolved": len(unresolved),
            "recorded_decisions": len(ruled_out) + len(actions),
        },
    }


def verify(report: dict[str, Any], db: Database, incident_id: str) -> list[str]:
    """Check the report against the record. Returns problems, empty when structurally sound.

    This is the check that makes the report worth more than prose: it re-resolves every citation
    against the database rather than trusting the report's own labels.
    """

    problems: list[str] = []
    known = _evidence_index(db, incident_id)

    for entry in report.get("evidence", []):
        ids = entry.get("evidence_ids") or []
        if not ids:
            problems.append(f"finding has no citation: {entry.get('text', '')[:60]}")
            continue
        for item in ids:
            if item not in known:
                problems.append(f"citation {item!r} is not in this incident's chain")
        if entry.get("state") != ENTAILMENT_UNCHECKED:
            problems.append(
                f"finding labelled {entry.get('state')!r} should be "
                f"{ENTAILMENT_UNCHECKED!r} once its ids resolve"
            )

    for section in ("ruled_out", "actions", "open_items"):
        for entry in report.get(section, []):
            if entry.get("state") != CITED:
                problems.append(
                    f"{section} entry labelled {entry.get('state')!r}; these are recorded "
                    "decisions, not evidence claims"
                )
    return problems


def render_markdown(report: dict[str, Any]) -> str:
    """Human-readable form. The verification states travel with the text, not behind it."""

    incident = report["incident"]
    chain = report["chain"]
    stats = report["stats"]
    # Pre-format the run list instead of using a nested f-string: same-quote nesting inside an
    # f-string is only legal from Python 3.12, and this project declares >=3.11.
    run_list = ", ".join(
        "`{}` ({})".format(run.get("id"), run.get("status")) for run in report["runs"]
    )
    chain_state = "valid" if chain.get("valid") else "BROKEN at {}".format(chain.get("broken_at"))
    lines = [
        f"# Postmortem · {incident['title']}",
        "",
        f"- Incident: `{incident['id']}` · service `{incident['service']}` · "
        f"{incident['severity']} · status `{incident['status']}`",
        f"- Runs: {run_list or '—'}",
        f"- Evidence chain: {chain_state} ({chain.get('checked')} rows)",
        f"- Generated from the record only (no model call). {stats['evidence_rows']} evidence rows, "
        f"{stats['unresolved']} with unresolved citations.",
        "",
        "## What was observed",
        "",
        "Each line quotes one evidence row and cites its id. That the id resolves is verified; "
        "whether the row *supports* the sentence it is attached to is not — see the open items.",
        "",
    ]
    for entry in report["evidence"]:
        lines.append(f"- {entry['text']} · `{', '.join(entry['evidence_ids']) or 'no id'}`")
        # The standard caveat is stated once above the list. Repeating it per line buried the
        # report in six identical sentences, which is how caveats get skipped rather than read.
        # Only an unusual state is repeated here.
        if entry["state"] != ENTAILMENT_UNCHECKED:
            lines.append(f"  - **{entry['state']}**: {entry['detail']}")

    if report["runs"] and any(run.get("diagnosis") for run in report["runs"]):
        lines += ["", "## What the system concluded", ""]
        for run in report["runs"]:
            if not run.get("diagnosis"):
                continue
            confidence = run.get("confidence")
            lines.append(f"- `{run['id']}` (confidence {confidence}): {run['diagnosis']}")
        lines.append("")
        lines.append(
            "> This is the model's own account, quoted. It is **not** checked against the "
            "evidence above; see the open items."
        )

    if report["ruled_out"]:
        lines += ["", "## What was ruled out", ""]
        lines += [f"- {entry['text']}" for entry in report["ruled_out"]]

    if report["actions"]:
        lines += ["", "## Actions", ""]
        lines += [f"- {entry['text']}" for entry in report["actions"]]

    if report["open_items"]:
        lines += ["", "## What this report cannot establish", ""]
        lines += [f"- {entry['text']}" for entry in report["open_items"]]

    lines += [
        "",
        "---",
        "",
        "Every line under *What was observed* cites an evidence row in this incident's hash "
        "chain. That the row exists is verified; that it supports the sentence is not. The "
        "difference is the same one the claim-grounding gate has not closed.",
        "",
    ]
    return "\n".join(lines)
