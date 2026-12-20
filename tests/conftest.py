"""Shared test helpers: a database connection that undoes its work, and a fake embedder."""

import hashlib
import math
import re
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from pgvector.psycopg import register_vector

from policyqa.config import get_settings

MIGRATIONS = sorted((Path(__file__).parent.parent / "migrations").glob("*.sql"))
DIM = 384


@pytest.fixture(scope="session")
def _database_ready() -> bool:
    """Apply the migrations once. They are safe to repeat. False if the database is down."""
    try:
        with psycopg.connect(get_settings().database_url, connect_timeout=2) as setup:
            for path in MIGRATIONS:
                setup.execute(path.read_text())
    except psycopg.OperationalError:
        return False
    return True


@pytest.fixture
def conn(_database_ready: bool) -> Iterator[psycopg.Connection]:
    """A connection whose work is rolled back, so tests leave no rows.

    Skips the test when Postgres is not running (run `make up` to enable these tests).
    """
    if not _database_ready:
        pytest.skip("database not reachable; run `make up`")
    with psycopg.connect(get_settings().database_url, connect_timeout=2) as connection:
        register_vector(connection)
        # Open the transaction now. Otherwise load_document's own `with conn.transaction()`
        # would be the outermost one and would really COMMIT, leaking rows past the rollback.
        # The same statement turns off index scans for this transaction (`set local` ends at
        # the rollback). Tests check ranking logic, so they read the table directly instead of
        # through the approximate vector index, whose state is disturbed by the rows every test
        # run rolls back. The real service still uses the index.
        connection.execute("set local enable_indexscan = off")
        yield connection
        connection.rollback()


class FakeEmbedder:
    """A model-free embedder for tests: texts that share words get similar vectors.

    Each lowercase word is hashed into one of 384 buckets, then the vector is normalised.
    """

    dim = DIM

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * DIM
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            bucket = int(hashlib.sha256(word.encode()).hexdigest(), 16) % DIM
            vector[bucket] += 1.0
        length = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / length for v in vector]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
