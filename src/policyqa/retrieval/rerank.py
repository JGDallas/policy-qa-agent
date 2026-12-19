"""Re-order candidate passages with a cross-encoder.

Usage:
    from policyqa.retrieval.rerank import get_reranker
    scores = get_reranker().scores("how long to report a breach", ["passage one", "passage two"])

Unlike the embedding search, which compares two separately made vectors, a cross-encoder
reads the question and a passage together, so it judges relevance more accurately but too
slowly to run over the whole corpus. It only sees the few candidates search already found.
"""

from functools import lru_cache

from fastembed.rerank.cross_encoder import TextCrossEncoder

from policyqa.config import get_settings
from policyqa.retrieval.retrieve import Reranker


class FastReranker:
    """The real model. It loads on first use, so importing this module stays fast."""

    def __init__(self, model_name: str, cache_dir: str) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._model: TextCrossEncoder | None = None

    def _get_model(self) -> TextCrossEncoder:
        if self._model is None:
            self._model = TextCrossEncoder(model_name=self._model_name, cache_dir=self._cache_dir)
        return self._model

    def scores(self, query: str, texts: list[str]) -> list[float]:
        # The pipeline calls this even with no candidates; do not load a model for that.
        if not texts:
            return []
        return [float(score) for score in self._get_model().rerank(query, texts)]


@lru_cache
def get_reranker() -> Reranker:
    """One re-ranker per process, because loading the model takes a moment."""
    settings = get_settings()
    return FastReranker(settings.rerank_model, str(settings.embedding_cache_dir))
