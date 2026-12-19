from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.retrieve import MODES, RetrievalDeps, retrieve
from policyqa.retrieval.search import search

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EMBEDDER = FakeEmbedder()
# The real corpus shares the database, so these tests read only their own audience.
LAB = "retrieve-lab"


def load(conn, doc_id: str, section_path: str, text: str) -> None:
    entry = ManifestEntry(
        doc_id, f"Title {doc_id}", "Test Org", f"https://example.org/{doc_id}", "html", audience=LAB
    )
    chunk = Chunk(0, section_path, section_path, 1, text)
    load_document(
        conn, entry, "sha", NOW, [chunk], EMBEDDER.embed_passages([section_path + " " + text])
    )


@pytest.fixture
def corpus(conn):
    load(conn, "r-alpha", "Alpha", "Alcohol rub is used to clean hands before patient contact.")
    load(conn, "r-beta", "Beta", "Visitors may enter the ward in the afternoon.")
    load(conn, "r-gamma", "Gamma", "Parking is available in lot B near the xylophone entrance.")


class FakeReranker:
    """Scores texts by a fixed rule and records what it was asked."""

    def __init__(self, favourite: str) -> None:
        self.favourite = favourite
        self.calls: list[tuple[str, list[str]]] = []

    def scores(self, query: str, texts: list[str]) -> list[float]:
        self.calls.append((query, texts))
        return [1.0 if self.favourite in text else 0.0 for text in texts]


def run(conn, mode: str, question: str, deps: RetrievalDeps | None = None, k: int = 8):
    return retrieve(conn, deps or RetrievalDeps(EMBEDDER), question, mode, k=k, audiences=[LAB])


def doc_ids(passages) -> list[str]:
    return [p.document_id for p in passages]


def test_vector_mode_equals_search(conn, corpus):
    expected = search(conn, EMBEDDER, "clean hands", k=2, audiences=[LAB])
    assert run(conn, "vector", "clean hands", k=2) == expected


def test_hybrid_returns_a_passage_only_keyword_search_finds(conn, corpus):
    # The rare word is a keyword hit, so the fused list must contain that chunk first.
    assert doc_ids(run(conn, "hybrid", "xylophone", k=1)) == ["r-gamma"]


def test_rewrite_searches_with_the_question_and_the_rewrite(conn, corpus):
    seen: list[str] = []

    def rewriter(question: str) -> str:
        seen.append(question)
        return "xylophone"

    deps = RetrievalDeps(EMBEDDER, rewriter=rewriter)
    results = run(conn, "hybrid+rewrite", "where do cars go", deps)
    assert seen == ["where do cars go"]
    assert "r-gamma" in doc_ids(results)


def test_rerank_orders_by_reranker_scores_using_the_original_question(conn, corpus):
    reranker = FakeReranker(favourite="Parking")
    deps = RetrievalDeps(EMBEDDER, reranker=reranker, rewriter=lambda q: "alcohol")
    results = run(conn, "hybrid+rewrite+rerank", "original question", deps)
    assert doc_ids(results)[0] == "r-gamma"
    ((query, texts),) = reranker.calls
    assert query == "original question"
    assert texts[0].startswith("Title ") and " | " in texts[0] and "\n" in texts[0]


def test_unknown_mode_raises(conn, corpus):
    with pytest.raises(ValueError, match="mode"):
        run(conn, "magic", "anything")


@pytest.mark.parametrize(
    ("mode", "missing"), [("hybrid+rerank", "reranker"), ("vector+rewrite", "rewriter")]
)
def test_a_mode_missing_its_dependency_raises(conn, corpus, mode, missing):
    with pytest.raises(ValueError, match=missing):
        run(conn, mode, "anything")


def test_every_documented_mode_is_accepted(conn, corpus):
    deps = RetrievalDeps(EMBEDDER, reranker=FakeReranker("Alpha"), rewriter=lambda q: q)
    for mode in MODES:
        assert run(conn, mode, "clean hands", deps)
