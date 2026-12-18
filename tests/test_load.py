from datetime import UTC, datetime

from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import document_is_current, load_document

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
