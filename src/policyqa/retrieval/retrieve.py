"""The retrieval pipeline: pick the search stages from a mode name.

Usage:
    from policyqa.retrieval.retrieve import RetrievalDeps, retrieve
    deps = RetrievalDeps(get_embedder())
    passages = retrieve(conn, deps, "how long to report a breach", mode="hybrid")

A mode is the stages joined by "+": vector search always; "hybrid" adds keyword search;
"rewrite" also searches with a reworded question; "rerank" re-orders the candidates with a
model that reads question and passage together.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import psycopg

from policyqa.ingest.embed import Embedder
from policyqa.retrieval.fuse import rrf
from policyqa.retrieval.search import Passage, following, keyword_search, search

MODES = (
    "vector",
    "hybrid",
    "hybrid+rerank",
    "vector+rewrite",
    "hybrid+rewrite",
    "hybrid+rewrite+rerank",
)
# How many results each search contributes before fusion and re-ranking narrow them down.
CANDIDATES = 50
# The fusion constant when a rewrite is searched too. The right passage is often near the top for
# only one wording (staff words or policy words); with the usual 60 it lost to passages that were
# middling for both. Numbers, and why the rewrite is not weighted: docs/week-5-notes.md.
REWRITE_FUSION_C = 10

Rewriter = Callable[[str], str]


class Reranker(Protocol):
    def scores(self, query: str, texts: list[str]) -> list[float]:
        """One relevance score per text for the query; higher is more relevant."""
        ...


@dataclass(frozen=True)
class RetrievalDeps:
    """The optional collaborators a mode may need; the embedder is always required."""

    embedder: Embedder
    reranker: Reranker | None = None
    rewriter: Rewriter | None = None


def retrieve(
    conn: psycopg.Connection,
    deps: RetrievalDeps,
    question: str,
    mode: str,
    k: int = 8,
    audiences: Sequence[str] = ("all",),
    candidates: int = CANDIDATES,
    follow: bool = False,
) -> list[Passage]:
    """Return the k best passages for the question using the stages the mode names.

    `candidates` is how many results each search contributes before fusion narrows them.
    `follow` adds, after the k best, the next passage of the section each of them comes from, so
    up to 2k come back.
    """
    if mode not in MODES:
        raise ValueError(f"unknown retrieval mode {mode!r}; choose one of {', '.join(MODES)}")
    stages = mode.split("+")
    if "rewrite" in stages and deps.rewriter is None:
        raise ValueError(f"mode {mode!r} needs a rewriter")
    if "rerank" in stages and deps.reranker is None:
        raise ValueError(f"mode {mode!r} needs a reranker")

    queries = [question]
    if deps.rewriter is not None and "rewrite" in stages:
        queries.append(deps.rewriter(question))

    lists: list[list[Passage]] = []
    for query in queries:
        lists.append(search(conn, deps.embedder, query, candidates, audiences))
        if "hybrid" in stages:
            lists.append(keyword_search(conn, query, candidates, audiences))
    if len(lists) == 1:
        ordered = lists[0]
    elif "rewrite" in stages:
        ordered = rrf(lists, candidates, REWRITE_FUSION_C)
    else:
        ordered = rrf(lists, candidates)

    if deps.reranker is not None and "rerank" in stages:
        ordered = _rerank(deps.reranker, question, ordered)
    best = ordered[:k]
    return best + following(conn, best, audiences) if follow else best


def _rerank(reranker: Reranker, question: str, candidates: list[Passage]) -> list[Passage]:
    """Order candidates by the reranker, judging against the user's own words, not a rewrite."""
    texts = [f"{p.title} | {p.section_path}\n{p.text}" for p in candidates]
    scores = reranker.scores(question, texts)
    ranked = sorted(zip(scores, candidates, strict=True), key=lambda pair: -pair[0])
    return [passage for _, passage in ranked]
