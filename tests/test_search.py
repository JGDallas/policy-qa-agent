import json
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.search import main, search

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EMBEDDER = FakeEmbedder()

HYGIENE = ManifestEntry(
    "t-hygiene", "Hand Hygiene Policy", "Test Org", "https://example.org/hygiene", "html"
)
VISITORS = ManifestEntry(
    "t-visitors", "Visitor Hours Policy", "Test Org", "https://example.org/visitors", "html"
)
STAFF_ONLY = ManifestEntry(
    "t-staff",
    "Staff Parking Policy",
    "Test Org",
    "https://example.org/parking",
    "html",
    audience="staff",
)


def load(conn, entry: ManifestEntry, section_path: str, text: str) -> None:
    chunk = Chunk(0, section_path, section_path, 3, text)
    load_document(conn, entry, "sha", NOW, [chunk], EMBEDDER.embed_passages([text]))


@pytest.fixture
def two_documents(conn):
    load(
        conn,
        HYGIENE,
        "Procedure > Cleaning hands",
        "Staff must clean hands with alcohol rub before and after every patient contact.",
    )
    load(
        conn,
        VISITORS,
        "Rules > Visiting times",
        "Visitors may enter the ward between two and four in the afternoon.",
    )


def test_a_hand_hygiene_question_ranks_the_hand_hygiene_chunk_first(conn, two_documents):
    results = search(conn, EMBEDDER, "when must staff clean hands with alcohol rub")
    assert results[0].document_id == "t-hygiene"
    assert results[0].score > results[1].score


def test_results_carry_title_section_page_and_url(conn, two_documents):
    top = search(conn, EMBEDDER, "clean hands alcohol rub")[0]
    assert top.title == "Hand Hygiene Policy"
    assert top.publisher == "Test Org"
    assert top.section_path == "Procedure > Cleaning hands"
    assert top.page == 3
    assert top.source_url == "https://example.org/hygiene"


def test_k_limits_the_number_of_results(conn, two_documents):
    assert len(search(conn, EMBEDDER, "hands", k=1)) == 1


def test_an_audience_with_no_documents_gets_nothing(conn, two_documents):
    assert search(conn, EMBEDDER, "hands", audiences=["nobody"]) == []


def test_documents_for_other_audiences_stay_hidden(conn, two_documents):
    load(conn, STAFF_ONLY, "Parking", "Staff park in lot B near the clean hands station.")
    ids = {p.document_id for p in search(conn, EMBEDDER, "clean hands")}
    assert "t-staff" not in ids
    ids = {p.document_id for p in search(conn, EMBEDDER, "clean hands", audiences=["staff"])}
    assert ids == {"t-staff"}


@pytest.mark.parametrize("query", ["", "   ", "\n"])
def test_an_empty_query_raises(conn, query):
    with pytest.raises(ValueError):
        search(conn, EMBEDDER, query)


def test_main_returns_2_for_an_empty_question(capsys):
    assert main([""]) == 2
    assert "empty" in capsys.readouterr().err


def test_main_prints_no_passages_and_returns_0_when_the_table_is_empty(conn, monkeypatch, capsys):
    # Point the CLI at the test connection and empty it inside the test's transaction;
    # the rollback afterwards puts the real rows back.
    conn.execute("delete from documents")

    @contextmanager
    def fake_connect():
        yield conn

    monkeypatch.setattr("policyqa.retrieval.search.connect", fake_connect)
    monkeypatch.setattr("policyqa.retrieval.search.get_embedder", lambda: EMBEDDER)
    assert main(["anything"]) == 0
    assert "No passages found." in capsys.readouterr().out


def test_main_json_prints_full_passages(conn, two_documents, monkeypatch, capsys):
    @contextmanager
    def fake_connect():
        yield conn

    monkeypatch.setattr("policyqa.retrieval.search.connect", fake_connect)
    monkeypatch.setattr("policyqa.retrieval.search.get_embedder", lambda: EMBEDDER)
    assert main(["clean hands alcohol rub", "--json", "-k", "1"]) == 0
    (passage,) = json.loads(capsys.readouterr().out)
    assert passage["document_id"] == "t-hygiene"
    assert "alcohol rub" in passage["text"]
