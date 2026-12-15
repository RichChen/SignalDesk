from __future__ import annotations

from scripts.verify_claim_review_packet import verify


def test_claim_review_packet_frozen_inputs_match_manifest():
    assert verify() == []
