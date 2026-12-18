from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items


ROOT = Path(__file__).resolve().parents[1]
MEMORY = ROOT / "experiments" / "memory"


def _matches_frozen_sha256(raw: bytes, expected: str) -> bool:
    lf = raw.replace(b"\r\n", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    return any(hashlib.sha256(v).hexdigest() == expected for v in (raw, lf, crlf))


def test_g13_scoring_packet_is_pinned_to_the_frozen_snapshot():
    manifest = json.loads(
        (MEMORY / "SCORING_PACKET_G13_MANIFEST.json").read_text(encoding="utf-8-sig")
    )
    source = MEMORY / manifest["snapshot"]
    assert _matches_frozen_sha256(source.read_bytes(), manifest["snapshot_sha256"])
    items = review_items(json.loads(source.read_text(encoding="utf-8")))
    assert len(items) == manifest["scope"]["total_cases"] == 31
    assert sum(item["case"].group == "known" for item in items) == manifest["scope"]["a_cases"] == 20
    assert sum(item["case"].group != "known" for item in items) == manifest["scope"]["b_cases"] == 11
    assert source == Path(SHEET_SOURCE)


def test_g13_scoring_packet_artifacts_have_stable_hashes():
    manifest = json.loads(
        (MEMORY / "SCORING_PACKET_G13_MANIFEST.json").read_text(encoding="utf-8-sig")
    )
    for name, expected in manifest["artifacts"].items():
        assert _matches_frozen_sha256((MEMORY / name).read_bytes(), expected)
