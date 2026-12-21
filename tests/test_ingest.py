import json
import logging

from conftest import FakeEmbedder

from policyqa.ingest import __main__ as ingest_main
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


def test_main_syncs_audience_for_entries_that_fetch_or_extraction_never_reach(
    conn, tmp_path, monkeypatch, capsys
):
    for doc_id in ("kept", "gone"):
        conn.execute(
            "insert into documents (id, title, publisher, source_url, format, audience, sha256,"
            " fetched_at) values (%s, 'T', 'P', 'https://example.org/x', 'pdf', 'all', 'abc',"
            " now())",
            (doc_id,),
        )
    conn.commit()
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n"
        "  - {id: kept, title: T, publisher: P, url: 'https://example.org/x', format: pdf,"
        " audience: clinical}\n"
        "  - {id: gone, title: T, publisher: P, url: 'https://example.org/x', format: pdf,"
        " audience: management, withdrawn: '2026-01-01: taken down'}\n"
    )

    class FakeSettings:
        manifest_path = manifest
        data_dir = tmp_path
        log_level = "INFO"

    monkeypatch.setattr(ingest_main, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(ingest_main, "fetch_step", lambda entries, data_dir: {"kept"})
    monkeypatch.setattr(ingest_main, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(ingest_main, "prune_removed", lambda conn, keep: [])  # keep other rows
    try:
        ingest_main.main([])
        rows = conn.execute(
            "select id, audience from documents where id in ('kept', 'gone') order by id"
        ).fetchall()
        assert rows == [("gone", "management"), ("kept", "clinical")]
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        updated = {r["doc_id"] for r in lines if r["event"] == "metadata_updated"}
        assert updated == {"kept", "gone"}
    finally:
        conn.execute("delete from documents where id in ('kept', 'gone')")
        conn.commit()
