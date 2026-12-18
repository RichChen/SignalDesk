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


def _eol_variants(raw: bytes) -> list[bytes]:
    """Return raw, LF-normalized, and CRLF-normalized byte views for cross-OS Git checkouts."""
    lf = raw.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    variants = [raw]
    if lf != raw:
        variants.append(lf)
    if crlf not in variants:
        variants.append(crlf)
    return variants


def verify() -> list[str]:
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    problems: list[str] = []
    for name, expected in payload.get("inputs", {}).items():
        path = ROOT / name
        if not path.exists():
            problems.append(f"missing: {name}")
            continue
        raw = path.read_bytes()
        expected_sha = expected.get("sha256")
        matched = next(
            (v for v in _eol_variants(raw) if hashlib.sha256(v).hexdigest() == expected_sha),
            None,
        )
        if matched is None:
            problems.append(f"hash mismatch: {name}")
            continue
        if len(matched) != expected.get("bytes"):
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
