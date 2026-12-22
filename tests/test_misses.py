from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.evals.misses import deep_rank
from policyqa.evals.questions import Expected
from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EMBEDDER = FakeEmbedder()
# The real corpus shares the database, so these tests read only their own audiences.
LAB = "misses-lab"
HIDDEN = "misses-hidden"
TEXT = "alpha beta gamma delta"


def load(conn, doc_id: str, text: str, audience: str = LAB) -> None:
    entry = ManifestEntry(
        doc_id, f"Title {doc_id}", "Test Org", f"https://example.org/{doc_id}", "html", audience
    )
    chunk = Chunk(0, doc_id, doc_id, 1, text)
    load_document(conn, entry, "sha", NOW, [chunk], EMBEDDER.embed_passages([text]))


@pytest.fixture
def corpus(conn):
    # Nearest to TEXT first: all four words, then three, then two, then one.
    load(conn, "m-first", "alpha beta gamma delta")
    load(conn, "m-second", "alpha beta gamma zulu")
    load(conn, "m-third", "alpha beta yankee zulu")
    load(conn, "m-fourth", "alpha xray yankee zulu")


def rank(conn, *labels: str, audiences=(LAB,)) -> int | None:
    expected = [Expected(doc, doc) for doc in labels]
    return deep_rank(conn, EMBEDDER, TEXT, expected, audiences)


def test_the_nearest_labelled_chunk_ranks_first(conn, corpus):
    assert rank(conn, "m-first") == 1


def test_a_label_on_the_third_nearest_chunk_ranks_third(conn, corpus):
    assert rank(conn, "m-third") == 3


def test_two_labels_give_the_better_rank(conn, corpus):
    assert rank(conn, "m-fourth", "m-second") == 2


def test_a_label_no_chunk_carries_gives_none(conn, corpus):
    assert rank(conn, "m-nowhere") is None


def test_chunks_the_audience_may_not_see_are_not_counted(conn, corpus):
    load(conn, "m-hidden", "alpha beta gamma delta", audience=HIDDEN)
    assert rank(conn, "m-first") == 1
    assert rank(conn, "m-hidden") is None
    assert rank(conn, "m-third", audiences=(LAB, HIDDEN)) == 4


def test_a_phrase_picks_the_one_passage_that_holds_it(conn, corpus):
    def ranked(phrase: str) -> int | None:
        label = Expected("m-second", "m-second", phrase)
        return deep_rank(conn, EMBEDDER, TEXT, [label], (LAB,))

    assert ranked("gamma zulu") == 2
    assert ranked("yankee zulu") is None
