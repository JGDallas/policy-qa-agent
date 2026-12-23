import socket
import time

import psycopg
import pytest

from policyqa.config import get_settings
from policyqa.db import connect


def test_a_statement_that_takes_too_long_is_ended(conn):
    with pytest.raises(psycopg.errors.QueryCanceled), connect(statement_seconds=0.2) as own:
        own.execute("select pg_sleep(5)")


def test_statements_are_not_limited_unless_asked(conn):
    """Loading a corpus may need long ones."""
    with connect() as own:
        assert own.execute("show statement_timeout").fetchone() == ("0",)


def test_a_database_that_never_answers_is_given_up_on(monkeypatch, request):
    """psycopg waits over two minutes by default, with a thread of the service held all along."""
    with socket.create_server(("127.0.0.1", 0)) as silent:  # accepts, then says nothing
        port = silent.getsockname()[1]
        monkeypatch.setenv("DATABASE_URL", f"postgresql://u:p@127.0.0.1:{port}/db")
        monkeypatch.setattr("policyqa.db.CONNECT_SECONDS", 2)  # the least psycopg accepts
        get_settings.cache_clear()
        request.addfinalizer(get_settings.cache_clear)
        start = time.monotonic()
        with pytest.raises(psycopg.OperationalError), connect():
            pytest.fail("there is nobody to connect to")
        assert time.monotonic() - start < 4
