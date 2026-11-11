"""Does the ledger guard actually catch an overwrite?

Reproduces the exact mistake it exists for: edit an entry by anchoring on its opening text, which
consumes the opening and merges the remainder into the previous entry. The guard must go red.

A guard that cannot fail is decoration, so this check is itself part of the suite's evidence.
"""

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEDGER = ROOT / "GATES.md"


def run_guard() -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "tests/test_ledger_history.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def main() -> int:
    original = LEDGER.read_text(encoding="utf-8")

    baseline_code, _ = run_guard()
    if baseline_code != 0:
        print("baseline is already failing; fix the ledger first")
        return 1

    lines = original.split("\n")
    # Simulate the mistake: find an entry that begins a topic, and merge it into the one above by
    # deleting only its opening clause.
    target = next(
        index
        for index, line in enumerate(lines)
        if line.startswith("- 2026-") and "**新增 G-31（审批后动作执行）" in line
    )
    head, _, tail = lines[target].partition("**新增 G-31（审批后动作执行）并判 passed**，")
    merged = lines[target - 1].rstrip() + tail
    lines[target - 1] = merged
    del lines[target]
    LEDGER.write_text("\n".join(lines), encoding="utf-8")
    try:
        code, output = run_guard()
    finally:
        LEDGER.write_text(original, encoding="utf-8")

    if code == 0:
        print("NOT CAUGHT: the guard passed after an entry opening was consumed")
        return 1
    failed = [line for line in output.splitlines() if line.startswith("FAILED")]
    print("CAUGHT:", failed[0] if failed else output.strip().splitlines()[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
