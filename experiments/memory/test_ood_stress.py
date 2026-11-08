from ood_stress import build, stamp


def test_stress_fixture_has_scale_and_temporal_updates():
    store, base, updates, _ = build()
    assert len(base) == 1000
    assert len(updates) == 100
    assert store.query(base[0].key).id == updates[0].id
    assert store.query(base[0].key, at=stamp(90)).id == base[0].id

