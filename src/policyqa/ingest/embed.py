"""Turn text into vectors with a local model, so no document text leaves the machine.

Usage:
    from policyqa.ingest.embed import get_embedder
    vectors = get_embedder().embed_passages(["text one", "text two"])
    query_vector = get_embedder().embed_query("how often must hands be cleaned")

Passages and queries are embedded differently on purpose: the bge models were trained with
a short instruction prefix on queries, and fastembed adds it for us in `query_embed`.
"""

from functools import lru_cache
from typing import Protocol

from fastembed import TextEmbedding

from policyqa.config import get_settings
from policyqa.ingest.chunk import Chunk

BATCH_SIZE = 32


class Embedder(Protocol):
    """What the rest of the code needs. Tests supply a fake with the same shape."""

    dim: int

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedder:
    """The real model. It loads on first use, so importing this module stays fast."""

    def __init__(self, model_name: str, cache_dir: str, dim: int) -> None:
        self.dim = dim
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._model: TextEmbedding | None = None

    def _get_model(self) -> TextEmbedding:
        if self._model is None:
            self._model = TextEmbedding(model_name=self._model_name, cache_dir=self._cache_dir)
        return self._model

    def _check(self, vectors: list[list[float]]) -> list[list[float]]:
        """A model swap that changes the width would corrupt the index; fail loudly instead."""
        for vector in vectors:
            if len(vector) != self.dim:
                raise ValueError(f"expected {self.dim} dimensions, the model gave {len(vector)}")
        return vectors

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        model = self._get_model()
        vectors = model.passage_embed(texts, batch_size=BATCH_SIZE)
        return self._check([vector.tolist() for vector in vectors])

    def embed_query(self, text: str) -> list[float]:
        vectors = self._get_model().query_embed(text)
        return self._check([vector.tolist() for vector in vectors])[0]


@lru_cache
def get_embedder() -> Embedder:
    """One embedder per process, because loading the model takes a moment."""
    settings = get_settings()
    return FastEmbedder(
        settings.embedding_model, str(settings.embedding_cache_dir), settings.embedding_dim
    )


def passage_text(doc_title: str, chunk: Chunk) -> str:
    """The text we embed. The title and section go in so a chunk about "Purpose" still says
    which policy it belongs to. The stored text stays the raw chunk.
    """
    return f"{doc_title} | {chunk.section_path}\n{chunk.text}"
