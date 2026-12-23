"""The limits are counted in the audit log, so most of these tests use the database."""

import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest

from policyqa import limits
from policyqa.access import User
from policyqa.audit import UNFINISHED
from policyqa.db import connect
from policyqa.limits import Limits, TooManyQuestions, in_words, seconds_until_free, take_place
from policyqa.llm import MODEL_SERVICE_ERRORS

AMIRA, BEN = User("amira", "clinical"), User("ben", "front_desk")
HOUR = 3600


@pytest.fixture
def log(conn: psycopg.Connection):
    """An audit log that holds only this test's rows (the fixture's rollback restores the rest)."""
    conn.execute("delete from audit_log")

    def add(user: str, hours_ago: float, status: str = "answered", error: str | None = None):
        conn.execute(
            "insert into audit_log (user_id, role, question, status, error, ms, asked_at)"
            " values (%s, 'clinical', 'q', %s, %s, 1, now() - %s)",
            (user, status, error, timedelta(hours=hours_ago)),
        )

    return add


def rows(conn: psycopg.Connection) -> list[tuple]:
    return conn.execute(
        "select user_id, role, question, status, error from audit_log order by id"
    ).fetchall()


# ---- seconds_until_free ----


def wait(conn, place: int, user: str | None = None) -> int | None:
    seconds = seconds_until_free(conn, place, user, MODEL_SERVICE_ERRORS)
    return None if seconds is None else round(seconds)


def test_the_wait_is_until_the_question_that_many_places_back_is_a_day_old(conn, log):
    for hours_ago in (2, 10, 6):
        log("amira", hours_ago)
    assert wait(conn, 0) == 22 * HOUR  # the newest
    assert wait(conn, 2) == 14 * HOUR  # the oldest of the three
    assert wait(conn, 3) is None


def test_questions_older_than_a_day_do_not_count(conn, log):
    log("amira", 25)
    assert wait(conn, 0) is None


def test_a_user_id_counts_only_that_persons_questions(conn, log):
    log("amira", 1)
    log("ben", 2)
    assert wait(conn, 0, "ben") == 22 * HOUR
    assert wait(conn, 1, "ben") is None
    assert wait(conn, 1) == 22 * HOUR


@pytest.mark.parametrize("error", ["APIConnectionError", "RateLimitError", "CredentialsError"])
def test_a_question_the_model_service_did_not_answer_does_not_count(conn, log, error):
    """Otherwise people retrying during an outage would use up the day's questions."""
    log("amira", 1, "error", error)
    assert wait(conn, 0) is None


@pytest.mark.parametrize("error", ["AnswerError", "OperationalError", "KeyError", UNFINISHED])
def test_any_other_failure_counts_because_the_model_may_have_been_paid(conn, log, error):
    log("amira", 1, "error", error)
    assert wait(conn, 0) == 23 * HOUR


# ---- take_place ----


def test_a_question_gets_its_audit_row_before_it_is_answered(conn, log):
    row_id = take_place(conn, AMIRA, "may a visitor stay?", Limits(per_person=2, per_day=3))
    assert conn.execute("select max(id) from audit_log").fetchone() == (row_id,)
    assert rows(conn) == [("amira", "clinical", "may a visitor stay?", "error", UNFINISHED)]


def test_a_person_at_their_limit_is_told_when_to_come_back_and_others_are_not_affected(conn, log):
    limit = Limits(per_person=2, per_day=100)
    log("amira", 23.5)
    log("amira", 1)
    with pytest.raises(TooManyQuestions) as caught:
        take_place(conn, AMIRA, "q?", limit)
    assert str(caught.value) == (
        "You have reached the limit of 2 questions a day. Try again in 30 minutes."
    )
    assert caught.value.seconds == pytest.approx(HOUR / 2, abs=2)
    take_place(conn, BEN, "q?", limit)


def test_the_limit_for_everyone_counts_all_questions_together(conn, log):
    log("amira", 4)
    log("ben", 2)
    with pytest.raises(TooManyQuestions) as caught:
        take_place(conn, BEN, "q?", Limits(per_person=100, per_day=2))
    assert str(caught.value) == (
        "The service has reached its limit of 2 questions a day. Try again in about 20 hours."
    )


def test_failed_questions_are_free_only_as_many_times_as_the_limit_again(conn, log):
    """The rewrite of a question may have been paid for before its answer failed."""
    limit = Limits(per_person=2, per_day=0)
    for _ in range(3):
        log("amira", 4, "error", "InternalServerError")
    take_place(conn, AMIRA, "q?", limit)
    with pytest.raises(TooManyQuestions, match="in about 20 hours"):
        take_place(conn, AMIRA, "q?", limit)
    take_place(conn, BEN, "q?", limit)
    with pytest.raises(TooManyQuestions):
        take_place(conn, BEN, "q?", Limits(per_person=0, per_day=2))


def test_a_person_told_to_wait_is_not_turned_away_again_for_the_other_limit(conn, log):
    log("amira", 23.9)
    log("ben", 2)
    with pytest.raises(TooManyQuestions, match="The service has .* in about 22 hours"):
        take_place(conn, AMIRA, "q?", Limits(per_person=1, per_day=1))


def test_a_question_that_is_turned_away_leaves_no_row(conn, log):
    log("amira", 1)
    before = rows(conn)
    with pytest.raises(TooManyQuestions):
        take_place(conn, AMIRA, "q?", Limits(per_person=1, per_day=1))
    assert rows(conn) == before


def test_a_question_still_being_answered_counts(conn, log):
    limit = Limits(per_person=1, per_day=0)
    take_place(conn, AMIRA, "q?", limit)
    with pytest.raises(TooManyQuestions):
        take_place(conn, AMIRA, "and another?", limit)


def test_zero_turns_a_limit_off(conn, log):
    for _ in range(5):
        log("amira", 1)
    take_place(conn, AMIRA, "q?", Limits(per_person=0, per_day=0))


@pytest.fixture
def one_time_user(conn: psycopg.Connection) -> Iterator[User]:
    """For tests that commit: a user of their own, whose rows are deleted afterwards."""
    user = User(f"test-{uuid4().hex}", "clinical")
    yield user
    with connect() as cleanup:
        cleanup.execute("delete from audit_log where user_id = %s", (user.id,))


def test_questions_sent_at_the_same_moment_cannot_slip_past_the_limit(one_time_user):
    together, results = threading.Barrier(12), []

    def ask() -> None:
        try:
            with connect() as own:
                together.wait()
                results.append(take_place(own, one_time_user, "q?", Limits(3, 0)))
        except TooManyQuestions:
            results.append(None)

    threads = [threading.Thread(target=ask) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 12
    assert sum(row_id is not None for row_id in results) == 3


def test_a_question_that_gets_stuck_holds_up_the_others_only_briefly(monkeypatch, one_time_user):
    """It holds the lock that makes questions take their turn; the database ends it."""
    monkeypatch.setattr(limits, "STUCK_SECONDS", 0.3)
    with (
        # The stuck one finds its connection closed when it goes on.
        pytest.raises(psycopg.errors.IdleInTransactionSessionTimeout),
        connect() as stuck,
        connect(statement_seconds=5) as other,
    ):
        take_place(stuck, one_time_user, "stuck?", Limits(9, 0))  # and never commits
        start = time.monotonic()
        take_place(other, one_time_user, "q?", Limits(9, 0))
        assert time.monotonic() - start < 3


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (1, "in a minute"),
        (60, "in a minute"),
        (61, "in 2 minutes"),
        (89 * 60, "in 89 minutes"),
        (90 * 60, "in about 2 hours"),
        (23 * 3600, "in about 23 hours"),
    ],
)
def test_waits_are_put_in_words(seconds, words):
    assert in_words(seconds) == words
