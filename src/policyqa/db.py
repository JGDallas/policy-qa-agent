"""Database access: a connection with the pgvector type registered.

Usage:
    from policyqa.db import connect
    with connect() as conn:
        rows = conn.execute("select id, title from documents").fetchall()

The `with` block commits on success and rolls back on an exception. The service passes
SERVICE_STATEMENT_SECONDS, so that no request can hang on a statement; loading a corpus does not.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector

from policyqa.config import get_settings

# psycopg waits over two minutes for a database that does not answer.
CONNECT_SECONDS = 5
SERVICE_STATEMENT_SECONDS = 10


@contextmanager
def connect(statement_seconds: float = 0, autocommit: bool = False) -> Iterator[psycopg.Connection]:
    """A connection on which a statement may take `statement_seconds`; 0 is as long as it needs.

    With `autocommit` each statement is a transaction of its own, so no table stays locked between
    two of them.
    """
    url = get_settings().database_url
    with psycopg.connect(url, connect_timeout=CONNECT_SECONDS, autocommit=autocommit) as conn:
        conn.execute(f"set statement_timeout = {int(statement_seconds * 1000)}")
        register_vector(conn)
        yield conn
