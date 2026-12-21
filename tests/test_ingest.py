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


def test_a_withdrawn_entry_with_a_local_copy_is_loaded_and_is_not_a_failure(conn, tmp_path):
    entry = ManifestEntry("kept", "Kept", "P", "https://example.org/k", "html", "all", "taken down")
    (tmp_path / "kept.html").write_text(
        "<html><body><h1>Kept policy</h1>"
        "<p>Staff must lock the cabinet at the end of every shift.</p></body></html>"
    )
    failed = ingest_entries(conn, [entry], tmp_path, FakeEmbedder(), set())
    assert failed == 0
    (count,) = conn.execute("select count(*) from documents where id = %s", ("kept",)).fetchone()
    assert count == 1
