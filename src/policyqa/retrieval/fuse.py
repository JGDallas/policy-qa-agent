"""Combine several ranked lists of passages into one.

Usage:
    from policyqa.retrieval.fuse import rrf
    best = rrf([vector_results, keyword_results], k=8)

Reciprocal rank fusion (RRF) scores a passage by how high it sits in each list, ignoring the
lists' own scores. That matters because cosine similarity and keyword rank are on different
scales and cannot be added directly; ranks always can.
"""

from collections.abc import Sequence
from dataclasses import replace

from policyqa.retrieval.search import Passage


def rrf(rankings: Sequence[Sequence[Passage]], k: int, c: int = 60) -> list[Passage]:
    """Fuse ranked lists; a passage's score is the sum of 1 / (c + rank) over the lists it is in.

    Rank starts at 1. The constant c stops the very top ranks from dominating; 60 is the
    value the method's authors suggested. Ties go to the lower chunk_id so results are stable.
    """
    scores: dict[int, float] = {}
    first_seen: dict[int, Passage] = {}
    for ranking in rankings:
        for rank, passage in enumerate(ranking, start=1):
            scores[passage.chunk_id] = scores.get(passage.chunk_id, 0.0) + 1 / (c + rank)
            first_seen.setdefault(passage.chunk_id, passage)
    best_first = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return [replace(first_seen[chunk_id], score=scores[chunk_id]) for chunk_id in best_first[:k]]
