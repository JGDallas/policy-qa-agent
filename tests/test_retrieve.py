from dataclasses import replace
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.retrieve import MODES, RetrievalDeps, retrieve
from policyqa.retrieval.search import rest_of_documents, search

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


# ---- follow: the passages around the best ones, in the same section ----


@pytest.fixture
def split_section(conn):
    """One document: a section in three passages, then another section."""
    entry = ManifestEntry(
        "r-split", "Title", "Test Org", "https://example.org/r-split", "html", audience=LAB
    )
    texts = [
        ("Notice", "Breach letters go to every patient."),
        ("Notice", "They are due within sixty days."),
        ("Notice", "Keep a copy for six years."),
        ("Penalties", "Fines depend on the harm."),
    ]
    chunks = [Chunk(i, path, path, 1, text) for i, (path, text) in enumerate(texts)]
    load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages([t for _, t in texts]))


def texts_of(passages) -> list[str]:
    return [p.text for p in passages]


def test_follow_adds_the_next_passage_of_the_section(conn, split_section):
    found = run(conn, "vector", "breach letters", k=1, follow=True)
    assert texts_of(found) == [
        "Breach letters go to every patient.",
        "They are due within sixty days.",
    ]


def test_without_follow_only_the_ranked_passages_come_back(conn, split_section):
    assert len(run(conn, "vector", "breach letters", k=1)) == 1


def test_follow_also_adds_the_passage_before(conn, split_section):
    """A list can start at the end of one passage and go on in the next."""
    found = run(conn, "vector", "keep copy six years", k=1, follow=True)
    assert texts_of(found) == ["Keep a copy for six years.", "They are due within sixty days."]


def test_follow_adds_the_passage_before_for_the_best_three_only(conn):
    for n in range(4):
        # The more of a passage is the word asked for, the higher it ranks: n = 0 comes first.
        texts = [f"Opening {n}.", "apple " * (5 - n) + "and some other words"]
        entry = ManifestEntry(
            f"r-list-{n}", "Title", "Test Org", "https://example.org/l", "html", audience=LAB
        )
        chunks = [Chunk(i, "Rules", "Rules", 1, text) for i, text in enumerate(texts)]
        load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages(texts))
    found = run(conn, "vector", "apple", k=4, follow=True)
    assert doc_ids(found[:4]) == ["r-list-0", "r-list-1", "r-list-2", "r-list-3"]
    assert texts_of(found[4:]) == ["Opening 0.", "Opening 1.", "Opening 2."]


def test_a_passage_between_two_of_the_best_is_added_once(conn, split_section):
    """It is the next one of the first and the one before of the last."""
    found = run(conn, "vector", "breach letters copy six years", k=2, follow=True)
    assert sorted(texts_of(found[:2])) == [
        "Breach letters go to every patient.",
        "Keep a copy for six years.",
    ]
    assert texts_of(found[2:]) == ["They are due within sixty days."]


def test_follow_stays_inside_the_section(conn, split_section):
    found = run(conn, "vector", "fines depend on harm", k=1, follow=True)
    assert texts_of(found) == ["Fines depend on the harm."]


def test_follow_never_crosses_into_another_document(conn, corpus):
    load(conn, "r-other", "Alpha", "Unrelated words entirely.")
    found = run(conn, "vector", "alcohol rub clean hands", k=1, follow=True)
    assert doc_ids(found) == ["r-alpha"]


def test_follow_keeps_the_ranked_order_and_repeats_nothing(conn, split_section):
    ranked = run(conn, "vector", "breach letters sixty days", k=2)
    assert set(texts_of(ranked)) == {
        "Breach letters go to every patient.",
        "They are due within sixty days.",
    }
    found = run(conn, "vector", "breach letters sixty days", k=2, follow=True)
    assert found[:2] == ranked
    assert texts_of(found[2:]) == ["Keep a copy for six years."]


def test_follow_adds_in_the_order_of_the_passages_they_follow(conn, split_section):
    load_two = [("Hours", "Zebra clinic opens early."), ("Hours", "It shuts at noon.")]
    entry = ManifestEntry(
        "r-hours", "Title", "Test Org", "https://example.org/r-hours", "html", audience=LAB
    )
    chunks = [Chunk(i, path, path, 1, text) for i, (path, text) in enumerate(load_two)]
    load_document(
        conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages([t for _, t in load_two])
    )
    # The later-loaded document ranks first, so chunk ids and rank order disagree.
    found = run(conn, "vector", "zebra clinic opens early breach", k=2, follow=True)
    assert texts_of(found) == [
        "Zebra clinic opens early.",
        "Breach letters go to every patient.",
        "It shuts at noon.",
        "They are due within sixty days.",
    ]


# ---- whole_policies: the rest of a short policy that several of the best passages come from ----

VISITS = [
    "Visitors must leave at eight.",
    "Badges are blue.",
    "Visitors may stay overnight.",
    "Parking is free.",
]


def load_policy(conn, doc_id: str, texts: list[str], audience: str = LAB) -> None:
    """One document with a section per text, so that no passage follows another in its section."""
    entry = ManifestEntry(
        doc_id, "Title", "Test Org", f"https://example.org/{doc_id}", "html", audience=audience
    )
    chunks = [Chunk(i, f"Part {i}", f"Part {i}", 1, text) for i, text in enumerate(texts)]
    load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages(texts))


def test_a_short_policy_with_two_of_the_best_passages_is_sent_whole(conn, corpus):
    """Its other passages may say the opposite, so they come too, in the order of the policy."""
    load_policy(conn, "r-visits", VISITS)
    best = run(conn, "vector", "visitors must leave stay overnight", k=2)
    assert doc_ids(best) == ["r-visits", "r-visits"]
    found = run(conn, "vector", "visitors must leave stay overnight", k=2, whole_policies=1)
    assert found[:2] == best
    assert texts_of(found[2:]) == ["Badges are blue.", "Parking is free."]


def test_every_passage_knows_how_many_its_document_has(conn, corpus):
    """Found by either search, added as a neighbour or to complete the policy."""
    load_policy(conn, "r-visits", [*VISITS, "Ask at the desk."])
    entry = ManifestEntry("r-rules", "Title", "Test Org", "https://example.org/r", "html", LAB)
    texts = ["Pets wait outside.", "Service dogs may enter."]
    chunks = [Chunk(i, "Pets", "Pets", 1, text) for i, text in enumerate(texts)]
    load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages(texts))
    question = "visitors must leave stay overnight pets wait outside"
    found = run(conn, "hybrid", question, k=3, follow=True, whole_policies=1)
    assert {(p.document_id, p.document_passages) for p in found} == {
        ("r-visits", 5),
        ("r-rules", 2),
    }
    assert len(found) == 7


def test_a_policy_with_only_one_of_the_best_passages_is_not_sent_whole(conn, corpus):
    load_policy(conn, "r-visits", VISITS)
    assert len(run(conn, "vector", "badges are blue", k=1, whole_policies=1)) == 1


def test_a_long_policy_is_not_sent_whole(conn, corpus, monkeypatch):
    load_policy(conn, "r-visits", VISITS)
    length = sum(len(text) for text in VISITS)
    monkeypatch.setattr("policyqa.retrieval.retrieve.WHOLE_POLICY_MAX_CHARS", length)
    assert len(run(conn, "vector", "visitors leave stay overnight", k=2, whole_policies=1)) == 4
    monkeypatch.setattr("policyqa.retrieval.retrieve.WHOLE_POLICY_MAX_CHARS", length - 1)
    assert len(run(conn, "vector", "visitors leave stay overnight", k=2, whole_policies=1)) == 2


def test_the_policies_with_the_most_of_the_best_passages_are_sent_whole_first(conn):
    # "apple" makes up more of these two passages, so this document holds the best rank.
    load_policy(conn, "r-two", ["apple apple one", "apple apple two", "pear"])
    load_policy(conn, "r-three", ["apple three", "apple four", "apple five", "plum"])
    found = run(conn, "vector", "apple", k=5, whole_policies=1)
    assert doc_ids(found[:2]) == ["r-two", "r-two"]
    assert texts_of(found[5:]) == ["plum"]
    found = run(conn, "vector", "apple", k=5, whole_policies=2)
    assert texts_of(found[5:]) == ["plum", "pear"]


def test_whole_policies_and_follow_together_repeat_nothing(conn, split_section):
    found = run(conn, "vector", "breach letters sixty days", k=2, follow=True, whole_policies=1)
    assert len({p.chunk_id for p in found}) == len(found)


def test_rest_of_documents_never_returns_an_audience_the_user_may_not_see(conn):
    load_policy(conn, "r-secret", ["one", "two"], audience="retrieve-secret")
    assert rest_of_documents(conn, ["r-secret"], [], [LAB]) == []
    assert len(rest_of_documents(conn, ["r-secret"], [], ["retrieve-secret"])) == 2
