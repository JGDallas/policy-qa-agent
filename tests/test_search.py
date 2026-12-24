import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.search import keyword_search, main, search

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


# The real corpus lives in the same database, so keyword tests search a private audience
# that only their own rows belong to.
LAB = "lab"
LAB_VISITORS = ManifestEntry(
    "t-lab-visitors",
    "Visitor Hours Policy",
    "Test Org",
    "https://example.org/lab-visitors",
    "html",
    audience=LAB,
)
LAB_HYGIENE = ManifestEntry(
    "t-lab-hygiene",
    "Hand Hygiene Policy",
    "Test Org",
    "https://example.org/lab-hygiene",
    "html",
    audience=LAB,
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


def test_main_json_stdout_parses_whole_because_log_lines_go_to_stderr(
    conn, two_documents, monkeypatch, capsys
):
    class LoggingEmbedder(FakeEmbedder):
        def embed_query(self, text):
            logging.getLogger("policyqa.test").info("model loaded")
            return super().embed_query(text)

    @contextmanager
    def fake_connect():
        yield conn

    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", root.handlers)  # put back after main() replaces them
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr("policyqa.retrieval.search.connect", fake_connect)
    monkeypatch.setattr("policyqa.retrieval.search.get_embedder", LoggingEmbedder)
    assert main(["clean hands alcohol rub", "--json", "-k", "1"]) == 0
    out, err = capsys.readouterr()
    assert len(json.loads(out)) == 1
    assert "model loaded" in err


def chunk_ids(conn, document_id: str) -> set[int]:
    rows = conn.execute("select id from chunks where document_id = %s", (document_id,))
    return {row[0] for row in rows}


def test_search_results_carry_the_chunk_id_of_their_row(conn, two_documents):
    results = search(conn, EMBEDDER, "clean hands alcohol rub")
    top = results[0]
    assert top.document_id == "t-hygiene"
    assert top.chunk_id in chunk_ids(conn, "t-hygiene")


@pytest.fixture
def lab_documents(conn):
    load(
        conn,
        LAB_VISITORS,
        "Rules > Zebra crossing",
        "Visiting hours run from two to four in the afternoon each day.",
    )
    load(
        conn,
        LAB_HYGIENE,
        "Procedure > Cleaning hands",
        "Staff must clean hands with alcohol rub before every patient contact.",
    )


def test_keyword_search_ranks_the_matching_chunk_first(conn, lab_documents):
    results = keyword_search(conn, "visiting hours", audiences=[LAB])
    assert results[0].document_id == "t-lab-visitors"
    assert results[0].chunk_id in chunk_ids(conn, "t-lab-visitors")
    assert results[0].score > 0


def test_keyword_search_finds_a_word_only_in_the_section_path(conn, lab_documents):
    results = keyword_search(conn, "zebra", audiences=[LAB])
    assert [p.document_id for p in results] == ["t-lab-visitors"]


def test_keyword_search_matches_when_only_one_word_is_present(conn, lab_documents):
    results = keyword_search(conn, "when must staff wear gloves or clean hands", audiences=[LAB])
    assert results[0].document_id == "t-lab-hygiene"


@pytest.mark.parametrize("query", ["?!", "what is the", "a & b | c:* 'quoted\""])
def test_keyword_search_never_raises_on_odd_input(conn, lab_documents, query):
    results = keyword_search(conn, query, audiences=[LAB])
    if query in ("?!", "what is the"):  # no searchable words at all
        assert results == []
    else:
        assert isinstance(results, list)


def test_keyword_search_for_an_audience_with_no_documents_is_empty(conn, lab_documents):
    assert keyword_search(conn, "visiting hours", audiences=["nobody"]) == []


@pytest.mark.parametrize("query", ["", "   ", "\n"])
def test_an_empty_keyword_query_raises(conn, query):
    with pytest.raises(ValueError):
        keyword_search(conn, query)


def test_no_approximate_vector_index_so_the_best_match_is_never_lost(conn):
    # An approximate (hnsw, ivfflat) index lost the top passage for 6 of 68 eval questions.
    rows = conn.execute(
        "select indexname from pg_indexes where tablename = 'chunks'"
        " and indexdef ~* 'using (hnsw|ivfflat)'"
    ).fetchall()
    assert rows == []
