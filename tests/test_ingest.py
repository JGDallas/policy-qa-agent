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
    conn.execute("delete from documents where id = 'kept'")  # run_one committed it
    conn.commit()


class ExplodingEmbedder:
    def embed_passages(self, texts):
        raise AssertionError("an unchanged document must not be embedded again")


def test_a_changed_audience_updates_the_row_without_re_embedding(conn, tmp_path, caplog):
    entry = ManifestEntry("kept", "Kept", "P", "https://example.org/k", "html")
    (tmp_path / "kept.html").write_text(
        "<html><body><h1>Kept policy</h1>"
        "<p>Staff must lock the cabinet at the end of every shift.</p></body></html>"
    )
    assert ingest_entries(conn, [entry], tmp_path, FakeEmbedder(), set()) == 0
    ids = conn.execute("select id from chunks where document_id = 'kept' order by id").fetchall()
    retagged = ManifestEntry("kept", "Kept", "P", "https://example.org/k", "html", "clinical")
    with caplog.at_level(logging.INFO):
        assert ingest_entries(conn, [retagged], tmp_path, ExplodingEmbedder(), set()) == 0
    updated = [r for r in caplog.records if r.getMessage() == "metadata_updated"]
    assert [r.doc_id for r in updated] == ["kept"]
    assert conn.execute("select audience from documents where id = 'kept'").fetchone() == (
        "clinical",
    )
    assert (
        conn.execute("select id from chunks where document_id = 'kept' order by id").fetchall()
        == ids
    )
    conn.execute("delete from documents where id = 'kept'")  # run_one committed it
    conn.commit()
