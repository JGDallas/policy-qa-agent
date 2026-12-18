"""Database access: a connection with the pgvector type registered.

Usage:
    from policyqa.db import connect
    with connect() as conn:
        rows = conn.execute("select id, title from documents").fetchall()

The `with` block commits on success and rolls back on an exception.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector

from policyqa.config import get_settings


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    with psycopg.connect(get_settings().database_url) as conn:
        register_vector(conn)
        yield conn
