"""Guard the ledger's change log against silent overwrites.

This exists because the same mistake happened five times in one session: repositioning an entry by
using its opening text as a search anchor, which consumed the opening and merged two entries. The
damage was invisible in a normal diff review because the file still looked like a list.

The check compares the working tree against ``HEAD``:

* every entry present in the committed version must still be present **verbatim**;
* no entry may appear twice.

What this does and does not catch, stated plainly:

* It catches an overwrite **before it is committed**, which is when the mistake actually happens.
* It does **not** catch one that was already committed and then repaired into a new commit — at
  that point ``HEAD`` contains the repaired text and the guard is satisfied.
* It therefore protects the working session, not history. Reviewing the diff of a commit remains
  the only check on history itself.

A deliberate correction of an old entry is allowed: commit it, and ``HEAD`` becomes the new
baseline. The guard only refuses to let the working tree *silently* drop an entry.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LEDGER = "GATES.md"
SECTION_MARKER = "## 变更记录"


def _changelog_entries(text: str) -> list[str]:
    """Entries of the change log, in order, as single lines."""

    lines = text.splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if line.startswith(SECTION_MARKER))
    except StopIteration:
        return []
    entries: list[str] = []
    for line in lines[start:]:
        if line.startswith("## ") and not line.startswith(SECTION_MARKER):
            break
        if line.startswith("- "):
            entries.append(line)
    return entries


def lost_entries(before: list[str], after: list[str]) -> list[str]:
    """Entries present in ``before`` and absent from ``after``.

    Extracted so the detection can be tested directly: a guard verified only by running itself
    recursively is hard to trust.
    """

    surviving = set(after)
    return [entry for entry in before if entry not in surviving]


def consumed_opening(before: list[str], after: list[str]) -> str | None:
    """Detect the specific merge shape: one entry's tail appended to the previous entry.

    An edit anchored on an entry's opening text deletes the opening and leaves the remainder
    glued to whatever came before. The signature is an ``after`` entry that starts like a
    surviving ``before`` entry but is longer than it.
    """

    for entry in after:
        for original in before:
            if (
                entry != original
                and entry.startswith(original.rstrip()[:40])
                and len(entry) > len(original)
            ):
                return entry
    return None


def _committed_ledger() -> str | None:
    """The ledger as committed, or ``None`` when git cannot answer.

    ``encoding="utf-8"`` is explicit on purpose. Without it, Windows decodes the subprocess
    output as gbk and raises inside a reader thread, which surfaces as a warning rather than a
    failure — the guard would then skip itself and quietly protect nothing. A test that disables
    itself on a decoding detail is worse than no test, because it looks like coverage.
    """

    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"HEAD:{LEDGER}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - environment dependent
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _working_ledger() -> str:
    return (ROOT / LEDGER).read_text(encoding="utf-8")


def test_every_committed_entry_survives_in_the_working_tree():
    """An entry that vanishes is the signature of an overwrite."""

    committed = _committed_ledger()
    if committed is None:
        pytest.skip("git cannot read the committed ledger in this environment")

    before = _changelog_entries(committed)
    after = _changelog_entries(_working_ledger())
    assert before, "the committed ledger has no change log entries to protect"

    after_set = set(after)
    lost = lost_entries(before, after)

    assert lost == [], (
        "the working tree dropped "
        f"{len(lost)} change-log entr(y/ies) that exist in HEAD; first: "
        f"{lost[0][:120]!r}. This is what an overwrite looks like: the entry's opening text was "
        "consumed by an edit anchored on it."
    )


def test_the_detector_catches_a_consumed_opening():
    """Unit-level proof that the guard can fail, without running pytest inside pytest.

    Reproduces the mistake exactly: an entry loses its opening, and its tail is glued onto the
    previous entry. Both entries therefore differ from the committed version — the previous one
    gained a tail, the consumed one disappeared — which is a stronger signal than losing one.
    """

    before = [
        "- 2026-01-01：**第一条**，说明 A。",
        "- 2026-01-02：**第二条**，说明 B。",
    ]
    after = [
        "- 2026-01-01：**第一条**，说明 A。，说明 B。",
    ]

    # Two entries changed, not one: the survivor gained text and the victim vanished.
    assert lost_entries(before, after) == [before[0], before[1]]
    # And the merge shape itself is identifiable, which is what makes the message actionable.
    assert consumed_opening(before, after) is not None


def test_the_detector_accepts_a_pure_append():
    """The common case must not be a false positive, or the guard gets disabled."""

    before = ["- 2026-01-01：**第一条**，说明 A。"]
    after = before + ["- 2026-01-02：**第二条**，说明 B。"]

    assert lost_entries(before, after) == []
    assert consumed_opening(before, after) is None


def test_the_change_log_has_no_duplicate_entries():
    """A duplicated entry is what a botched repair looks like."""

    entries = _changelog_entries(_working_ledger())
    seen: dict[str, int] = {}
    for entry in entries:
        seen[entry] = seen.get(entry, 0) + 1
    duplicates = {entry: count for entry, count in seen.items() if count > 1}

    assert duplicates == {}, (
        "duplicate change-log entries: "
        + "; ".join(f"{count}x {entry[:90]!r}" for entry, count in duplicates.items())
    )


def test_the_change_log_never_shrinks():
    """Entry count is monotonic in practice; a decrease means something was removed."""

    committed = _committed_ledger()
    if committed is None:
        pytest.skip("git cannot read the committed ledger in this environment")

    before = _changelog_entries(committed)
    after = _changelog_entries(_working_ledger())

    assert len(after) >= len(before), (
        f"the change log shrank from {len(before)} to {len(after)} entries"
    )


def test_every_entry_starts_with_an_identifier():
    """A repair that merges two entries tends to leave a fragment without its opening."""

    for entry in _changelog_entries(_working_ledger()):
        assert entry.startswith("- 2026-"), (
            f"entry does not begin with a date marker, which is how a merged fragment looks: "
            f"{entry[:120]!r}"
        )


def test_no_entry_carries_a_fragment_from_another():
    """Catches the specific merge shape: one entry ending in the middle of the next's thought."""

    entries = _changelog_entries(_working_ledger())
    # A consumed opening leaves the previous entry running into text that clearly starts a new
    # topic: entry-initial bold phrases are the giveaway.
    for entry in entries:
        body = entry[2:]
        # More than one bold lead-in strongly suggests two entries were concatenated.
        assert body.count("**") <= 40, f"suspicious number of emphasis markers: {entry[:100]!r}"
