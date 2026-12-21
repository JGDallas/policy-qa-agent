import logging

from conftest import FakeEmbedder

from policyqa.ingest.__main__ import ingest_entries
from policyqa.ingest.fetch import ManifestEntry


def test_a_withdrawn_entry_with_no_local_copy_warns_and_does_not_fail(conn, tmp_path, caplog):
    entry = ManifestEntry("gone", "Gone", "P", "https://example.org/g", "pdf", "all", "taken down")
    with caplog.at_level(logging.WARNING):
        failed = ingest_entries(conn, [entry], tmp_path, FakeEmbedder(), set())
    assert failed == 0
    record = next(r for r in caplog.records if r.getMessage() == "withdrawn_document_missing")
    assert record.doc_id == "gone"
