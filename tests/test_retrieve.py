from dataclasses import replace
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
    # Extra chunks so that k=1 or k=2 leaves most of the audience out of the results.
    load(conn, "r-delta", "Delta", "Fire exits are marked with green signs on every floor.")
    load(conn, "r-epsilon", "Epsilon", "Pharmacy orders are filled within one working day.")
    load(conn, "r-zeta", "Zeta", "Lost property is kept at the front desk for thirty days.")


class FakeReranker:
    """Scores texts by a fixed rule and records what it was asked."""

    def __init__(self, favourite: str) -> None:
        self.favourite = favourite
        self.calls: list[tuple[str, list[str]]] = []

    def scores(self, query: str, texts: list[str]) -> list[float]:
        self.calls.append((query, texts))
        return [1.0 if self.favourite in text else 0.0 for text in texts]


def run(
    conn,
    mode: str,
    question: str,
    deps: RetrievalDeps | None = None,
    k: int = 8,
    **options,
):
    return retrieve(
        conn, deps or RetrievalDeps(EMBEDDER), question, mode, k=k, audiences=[LAB], **options
    )


def doc_ids(passages) -> list[str]:
    return [p.document_id for p in passages]


def test_vector_mode_equals_search(conn, corpus):
    # k=1: past the one chunk that shares words with the question, every score is a tie and
    # the order of tied rows is not fixed, so a longer list could differ between two queries.
    expected = search(conn, EMBEDDER, "clean hands", k=1, audiences=[LAB])
    assert run(conn, "vector", "clean hands", k=1) == expected


def test_hybrid_returns_a_passage_only_keyword_search_finds(conn, corpus):
    # Postgres stems words ("visitor" and "visitors" both become "visitor"); FakeEmbedder does
    # not, so the vectors of this question and the Beta chunk share nothing. Only the keyword
    # list can put that chunk at the top, so k=1 shows whether the keyword stage ran.
    # No chunk shares a whole word with "visitor", so vector search scores every chunk 0 and
    # cannot prefer r-beta; only the keyword path (which stems "Visitors") can pick it.
    all_chunks = run(conn, "vector", "visitor", k=6)
    assert len(all_chunks) == 6
    assert all(p.score == pytest.approx(0.0, abs=1e-6) for p in all_chunks)
    assert doc_ids(run(conn, "hybrid", "visitor", k=1)) == ["r-beta"]


def test_rewrite_searches_with_the_question_and_the_rewrite(conn, corpus):
    seen: list[str] = []

    def rewriter(question: str) -> str:
        seen.append(question)
        return "xylophone"  # appears in the Gamma chunk only

    deps = RetrievalDeps(EMBEDDER, rewriter=rewriter)
    # The question shares no word with any chunk, so with k=1 only the rewrite can win
    # (it is the only query that scores gamma in both the vector and keyword lists).
    results = run(conn, "hybrid+rewrite", "where do cars go", deps, k=1)
    assert seen == ["where do cars go"]
    assert doc_ids(results) == ["r-gamma"]


def test_rewrite_fusion_prefers_a_strong_hit_for_one_wording(conn, corpus, monkeypatch):
    # r-gamma is 8th for the rewrite only; r-beta is 22nd for one wording and 44th for the other.
    everything = search(conn, EMBEDDER, "anything", k=6, audiences=[LAB])
    by_doc = {p.document_id: p for p in everything}
    filler = [replace(everything[0], chunk_id=-n) for n in range(1, 101)]
    for_question, for_rewrite = filler[:50], filler[50:]
    for_rewrite[7] = by_doc["r-gamma"]
    for_question[21] = for_rewrite[43] = by_doc["r-beta"]
    results = {"staff words": for_question, "policy words": for_rewrite}
    monkeypatch.setattr(
        "policyqa.retrieval.retrieve.search", lambda conn, embedder, query, *_: results[query]
    )
    deps = RetrievalDeps(EMBEDDER, rewriter=lambda q: "policy words")
    found = [p.chunk_id for p in run(conn, "vector+rewrite", "staff words", deps, k=50)]
    gamma, beta = by_doc["r-gamma"].chunk_id, by_doc["r-beta"].chunk_id
    assert found.index(gamma) < found.index(beta)


def test_rerank_orders_by_reranker_scores_using_the_original_question(conn, corpus):
    reranker = FakeReranker(favourite="Parking")
    deps = RetrievalDeps(EMBEDDER, reranker=reranker, rewriter=lambda q: "alcohol")
    results = run(conn, "hybrid+rewrite+rerank", "original question", deps)
    assert doc_ids(results)[0] == "r-gamma"
    ((query, texts),) = reranker.calls
    assert query == "original question"
    assert texts[0].startswith("Title ") and " | " in texts[0] and "\n" in texts[0]


def test_candidates_limits_what_each_list_and_the_fusion_keep(conn, corpus):
    # Every vector score ties at 0 for "visitor" and only keyword search finds r-beta, so the
    # default of 50 candidates returns many passages and candidates=1 can return only one: the
    # single best of the vector list or of the keyword list.
    assert len(run(conn, "hybrid", "visitor", k=8)) > 2
    one = run(conn, "hybrid", "visitor", k=8, candidates=1)
    assert len(one) == 1
    assert doc_ids(one)[0] in {doc_ids(run(conn, "vector", "visitor", k=1))[0], "r-beta"}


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
