import json
import logging
from dataclasses import replace

import pytest
from conftest import FakeEmbedder

from policyqa.ingest import __main__ as ingest_main
from policyqa.ingest.__main__ import content_sha256, ingest_entries
from policyqa.ingest.chunk import Chunk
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


@pytest.mark.parametrize(
    ("titles", "warned"),
    [(["Purpose", "Records"], [["Purpose", "Records"]]), (["Purpose", "Fees"], [])],
)
def test_a_file_that_seems_to_hold_several_policies_is_named_in_the_log(
    conn, tmp_path, caplog, titles, warned
):
    """Nothing tells whose "Records" those are. One title that comes again is not unusual."""
    entry = ManifestEntry("kept", "Kept", "P", "https://example.org/k", "html")
    sections = [f"<h2>{t}</h2><p>About {t}.</p>" for t in ["Purpose", "Records", *titles]]
    (tmp_path / "kept.html").write_text(f"<html><body>{''.join(sections)}</body></html>")
    with caplog.at_level(logging.WARNING):
        for _ in range(2):  # until somebody splits the file, not only on the day it was new
            ingest_entries(conn, [entry], tmp_path, FakeEmbedder(), set())
    records = [r for r in caplog.records if r.getMessage() == "several_policies_in_one_file"]
    assert [(r.doc_id, r.sections) for r in records] == [("kept", w) for w in warned] * 2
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


def test_everything_that_is_stored_or_embedded_counts_as_content():
    chunk = Chunk(0, "1 Purpose", "1 Purpose", 3, "Keep it safe.")
    others = [
        replace(chunk, section_path="2 Purpose"),
        replace(chunk, page=4),
        replace(chunk, text="Keep it."),
    ]
    hashes = [content_sha256("Keys", [c]) for c in (chunk, *others)]
    hashes.append(content_sha256("Badges", [chunk]))  # each passage is embedded with the title
    assert len(set(hashes)) == 5


def test_a_document_with_the_same_words_but_other_sections_is_loaded_again(conn, tmp_path):
    """After a better way to find headings, the words are what they were."""
    entry = ManifestEntry("kept", "Kept", "P", "https://example.org/k", "html")
    file = tmp_path / "kept.html"
    query = "select section_path from chunks where document_id = 'kept' order by ordinal"
    paths = []
    try:
        for tag in ("h3", "h2"):
            keys = f"<{tag}>Keys</{tag}><p>Hide them.</p>"
            file.write_text(f"<main><h2>Storage</h2><p>Lock the cabinet.</p>{keys}</main>")
            assert ingest_entries(conn, [entry], tmp_path, FakeEmbedder(), set()) == 0
            paths.append([path for (path,) in conn.execute(query).fetchall()])
        assert paths == [["Storage", "Storage > Keys"], ["Storage", "Keys"]]
    finally:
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
        own_documents_dir = ""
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


LEAVE = "<html><body><h1>Leave</h1><p>Ask for leave two weeks ahead, in writing.</p></body></html>"


@pytest.fixture
def run_main(conn, tmp_path, monkeypatch):
    """Run the real `main` on a folder of our own files, with no manifest documents and no network.

    Other documents in the database are kept: pruning only reports what it was told to keep.
    """
    folder = tmp_path / "my-policies"
    (folder / "all").mkdir(parents=True)
    (tmp_path / "manifest.yaml").write_text("documents: []\n")
    kept: list[set[str]] = []

    class FakeSettings:
        manifest_path = tmp_path / "manifest.yaml"
        data_dir = tmp_path / "data"
        own_documents_dir = str(folder)
        log_level = "INFO"

    fetched = []
    monkeypatch.setattr(ingest_main, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(
        ingest_main, "fetch_step", lambda entries, data_dir: fetched.extend(entries) or set()
    )
    monkeypatch.setattr(ingest_main, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(ingest_main, "prune_removed", lambda conn, keep: kept.append(keep) or [])
    run = lambda: ingest_main.main([])  # noqa: E731
    run.folder, run.kept, run.fetched, run.settings = folder, kept, fetched, FakeSettings
    yield run
    conn.execute("delete from documents where id like 'own-test-%'")
    conn.commit()


def test_our_own_file_is_loaded_from_its_folder_and_never_fetched(conn, run_main):
    (run_main.folder / "all" / "Test Leave.html").write_text(LEAVE)
    assert run_main() == 0
    row = conn.execute(
        "select title, source_url, audience, format from documents where id = 'own-test-leave'"
    ).fetchone()
    assert row == ("Test Leave", "all/Test Leave.html", "all", "html")
    (text,) = conn.execute(
        "select text from chunks where document_id = 'own-test-leave'"
    ).fetchone()
    assert "two weeks ahead" in text
    assert run_main.fetched == []
    assert run_main.kept == [{"own-test-leave"}]


def test_moving_our_own_file_changes_who_may_read_it_without_embedding_again(
    conn, run_main, monkeypatch
):
    file = run_main.folder / "all" / "Test Leave.html"
    file.write_text(LEAVE)
    assert run_main() == 0
    (run_main.folder / "management").mkdir()
    file.rename(run_main.folder / "management" / "Test Leave.html")
    monkeypatch.setattr(ingest_main, "get_embedder", lambda: ExplodingEmbedder())
    assert run_main() == 0
    assert conn.execute(
        "select audience, source_url from documents where id = 'own-test-leave'"
    ).fetchone() == ("management", "management/Test Leave.html")


def test_a_problem_with_one_of_our_files_is_reported_and_the_rest_are_loaded(
    conn, run_main, capsys
):
    (run_main.folder / "all" / "Test Leave.html").write_text(LEAVE)
    (run_main.folder / "all" / "Test Dress Code.docx").write_text("x")
    assert run_main() == 1
    assert conn.execute("select count(*) from documents where id like 'own-test-%'").fetchone() == (
        1,
    )
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    problem = next(line for line in lines if line["event"] == "own_document_problem")
    assert problem["file"] == "all/Test Dress Code.docx"
    assert "Save it as a PDF" in problem["reason"]
    assert next(line for line in lines if line["event"] == "ingest finished")["failed"] == 1


def test_a_missing_folder_stops_before_anything_is_removed(run_main):
    run_main.settings.own_documents_dir = str(run_main.folder / "gone")
    with pytest.raises(ValueError, match="OWN_DOCUMENTS_DIR"):
        run_main()
    assert run_main.kept == []


def test_no_folder_set_means_no_documents_of_our_own(run_main):
    run_main.settings.own_documents_dir = ""
    assert run_main() == 0
    assert run_main.kept == [set()]
