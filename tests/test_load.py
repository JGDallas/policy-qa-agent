from dataclasses import replace
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import document_is_current, load_document, prune_removed, sync_metadata

ENTRY = ManifestEntry("test-doc", "Test Policy", "Test Org", "https://example.org/p", "html")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_chunks(*texts: str) -> list[Chunk]:
    return [Chunk(i, f"Section {i}", None, None, text) for i, text in enumerate(texts)]


def load(conn, sha256: str, *texts: str) -> None:
    chunks = make_chunks(*texts)
    embeddings = FakeEmbedder().embed_passages(list(texts))
    load_document(conn, ENTRY, sha256, NOW, chunks, embeddings)


def test_loading_twice_keeps_one_document_and_the_same_chunks(conn):
    load(conn, "aaa", "first chunk", "second chunk")
    load(conn, "aaa", "first chunk", "second chunk")
    documents = conn.execute("select count(*) from documents where id = 'test-doc'").fetchone()
    chunks = conn.execute("select count(*) from chunks where document_id = 'test-doc'").fetchone()
    assert documents == (1,)
    assert chunks == (2,)


def test_loading_different_chunks_replaces_the_old_ones(conn):
    load(conn, "aaa", "old one", "old two", "old three")
    load(conn, "bbb", "new one")
    rows = conn.execute("select text from chunks where document_id = 'test-doc'").fetchall()
    assert rows == [("new one",)]
    assert conn.execute("select sha256 from documents where id = 'test-doc'").fetchone() == ("bbb",)


def test_chunk_ids_rise_in_the_order_of_the_text(conn):
    """The answer request puts a policy's passages in order by their ids."""
    texts = [f"part {n}" for n in range(30)]
    load(conn, "aaa", *texts)
    load(conn, "bbb", *texts)
    rows = conn.execute("select text from chunks where document_id = 'test-doc' order by id")
    assert [text for (text,) in rows.fetchall()] == texts


def test_document_is_current(conn):
    assert not document_is_current(conn, "test-doc", "aaa")
    load(conn, "aaa", "some text")
    assert document_is_current(conn, "test-doc", "aaa")
    assert not document_is_current(conn, "test-doc", "different")


def test_a_document_row_without_chunks_is_not_current(conn):
    load(conn, "aaa", "some text")
    conn.execute("delete from chunks where document_id = 'test-doc'")
    assert not document_is_current(conn, "test-doc", "aaa")


def test_a_stored_embedding_reads_back_with_384_values(conn):
    load(conn, "aaa", "some text")
    (embedding,) = conn.execute(
        "select embedding from chunks where document_id = 'test-doc'"
    ).fetchone()
    assert len(embedding.to_list()) == 384


def chunk_ids(conn, doc_id: str = "test-doc") -> list[int]:
    rows = conn.execute("select id from chunks where document_id = %s order by id", (doc_id,))
    return [row[0] for row in rows.fetchall()]


def test_sync_metadata_changes_only_the_row_and_reports_it_once(conn):
    load(conn, "aaa", "first chunk", "second chunk")
    ids_before = chunk_ids(conn)
    retagged = replace(ENTRY, audience="clinical")
    assert sync_metadata(conn, retagged) is True
    assert conn.execute("select audience from documents where id = 'test-doc'").fetchone() == (
        "clinical",
    )
    assert chunk_ids(conn) == ids_before
    assert sync_metadata(conn, retagged) is False


def test_sync_metadata_updates_title_publisher_url_and_format(conn):
    load(conn, "aaa", "some text")
    changed = replace(ENTRY, title="New", publisher="Other", url="https://example.org/n")
    assert sync_metadata(conn, changed) is True
    row = conn.execute(
        "select title, publisher, source_url, format from documents where id = 'test-doc'"
    ).fetchone()
    assert row == ("New", "Other", "https://example.org/n", "html")


def test_sync_metadata_for_an_unknown_document_changes_nothing(conn):
    assert sync_metadata(conn, ENTRY) is False


def load_two(conn) -> None:
    load(conn, "aaa", "kept text")
    other = replace(ENTRY, id="other-doc")
    load_document(
        conn,
        other,
        "bbb",
        NOW,
        make_chunks("other text"),
        FakeEmbedder().embed_passages(["other text"]),
    )


def test_prune_removed_deletes_the_document_and_its_chunks(conn):
    load_two(conn)
    keep = {row[0] for row in conn.execute("select id from documents").fetchall()}
    assert prune_removed(conn, keep - {"other-doc"}) == ["other-doc"]
    assert conn.execute("select count(*) from documents where id = 'other-doc'").fetchone() == (0,)
    assert chunk_ids(conn, "other-doc") == []
    assert chunk_ids(conn) != []


def test_prune_removed_with_every_id_kept_deletes_nothing(conn):
    load_two(conn)
    keep = {row[0] for row in conn.execute("select id from documents").fetchall()}
    assert prune_removed(conn, keep) == []


def test_prune_removed_refuses_an_empty_keep_set_and_deletes_nothing(conn):
    load(conn, "aaa", "some text")
    with pytest.raises(ValueError, match="manifest lists no documents"):
        prune_removed(conn, set())
    assert conn.execute("select count(*) from documents where id = 'test-doc'").fetchone() == (1,)
