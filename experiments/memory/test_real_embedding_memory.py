from experiments.memory.real_embedding_memory import _service_from_query, build_memory


def test_fixture_marks_deleted_and_conflicting_records_before_indexing():
    memory, _, queries = build_memory()
    active = [fact for fact in memory.facts.values() if fact.status == "active"]
    assert len(active) == 1100
    assert all(not fact.id.startswith("conflict-old") for fact in active)
    assert all(not fact.id.startswith("delete-") for fact in active)
    assert any(query.category == "deletion" for query in queries)


def test_service_parser_preserves_metadata_filter_boundary():
    assert _service_from_query("For service-0042, which datastore provides distributed locking?") == "service-0042"
    assert _service_from_query("unknown-service-007:unseen_policy") == "unknown-service-007"
