"""Verify the frozen-input manifest for the G-22/G-23/G-24 review packet.

This check never scores a claim and never writes an experiment result. It only makes sure
that the files a reviewer is about to read are the same bytes that were frozen for the packet.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "experiments" / "rag" / "CLAIM_REVIEW_MANIFEST.json"


def verify() -> list[str]:
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    problems: list[str] = []
    for name, expected in payload.get("inputs", {}).items():
        path = ROOT / name
        if not path.exists():
            problems.append(f"missing: {name}")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected.get("sha256"):
            problems.append(f"hash mismatch: {name}")
        if path.stat().st_size != expected.get("bytes"):
            problems.append(f"size mismatch: {name}")
    return problems


def main() -> int:
    problems = verify()
    if problems:
        print("claim review packet is not frozen:")
        print("\n".join(f"- {problem}" for problem in problems))
        return 1
    print("claim review packet verified: frozen inputs match manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
