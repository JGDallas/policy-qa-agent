from datetime import timedelta

import psycopg
import pytest

from policyqa.access import User
from policyqa.limits import Limiter, TooManyQuestions, in_words, seconds_until_free

AMIRA, BEN = User("amira", "clinical"), User("ben", "front_desk")
HOUR = timedelta(hours=1)


# ---- seconds_until_free: reads the audit log ----


@pytest.fixture
def log(conn: psycopg.Connection):
    """An audit log that holds only this test's rows (the fixture's rollback restores the rest)."""
    conn.execute("delete from audit_log")

    def add(user: str, minutes_ago: float, status: str = "answered", error: str | None = None):
        conn.execute(
            "insert into audit_log (user_id, role, question, status, error, ms, asked_at)"
            " values (%s, 'clinical', 'q', %s, %s, 1, now() - %s)",
            (user, status, error, timedelta(minutes=minutes_ago)),
        )

    return add


def wait(conn, place: int, user: str | None = None, window: timedelta = HOUR) -> float | None:
    seconds = seconds_until_free(conn, window, place, user)
    return None if seconds is None else round(float(seconds))


def test_the_wait_is_until_the_question_that_many_places_back_is_older_than_the_window(conn, log):
    for minutes_ago in (10, 50, 30):
        log("amira", minutes_ago)
    assert wait(conn, 0) == 50 * 60  # the newest
    assert wait(conn, 2) == 10 * 60  # the oldest of the three
    assert wait(conn, 3) is None


def test_questions_older_than_the_window_do_not_count(conn, log):
    log("amira", 61)
    assert wait(conn, 0) is None
    assert wait(conn, 0, window=timedelta(hours=2)) == 59 * 60


def test_a_user_id_counts_only_that_persons_questions(conn, log):
    log("amira", 10)
    log("ben", 20)
    assert wait(conn, 0, "ben") == 40 * 60
    assert wait(conn, 1, "ben") is None
    assert wait(conn, 1) == 40 * 60


def test_a_failure_that_cost_nothing_does_not_count(conn, log):
    """Otherwise people retrying during an outage would use up the day's questions."""
    log("amira", 10, "error", "APIConnectionError")
    log("amira", 10, "error", "OperationalError")
    assert wait(conn, 0) is None
    log("amira", 20, "error", "AnswerError")  # the model replied, so it was paid for
    log("amira", 30, "not_found")
    assert wait(conn, 0) == 40 * 60
    assert wait(conn, 1) == 30 * 60


# ---- Limiter: no database ----


class Asked:
    """Stands in for the audit log: how many questions each person asked, all a minute ago."""

    def __init__(self, **counts: int) -> None:
        self.counts = counts

    def __call__(self, window: timedelta, place: int, user_id: str | None) -> float | None:
        asked = sum(self.counts.values()) if user_id is None else self.counts.get(user_id, 0)
        return window.total_seconds() - 60 if place < asked else None


def test_questions_below_both_limits_are_let_through():
    limiter = Limiter(per_person_hour=3, per_day=10, wait=Asked(amira=2, ben=5))
    with limiter.place(AMIRA):
        pass


def test_a_person_at_the_hourly_limit_is_told_when_to_come_back_and_others_are_not_affected():
    limiter = Limiter(per_person_hour=3, per_day=10, wait=Asked(amira=3))
    with pytest.raises(TooManyQuestions) as caught, limiter.place(AMIRA):
        pytest.fail("the question should not have been taken")
    assert str(caught.value) == (
        "You have reached the limit of 3 questions an hour. Try again in 59 minutes."
    )
    assert caught.value.seconds == 59 * 60
    with limiter.place(BEN):
        pass


def test_the_daily_limit_is_for_everyone_together():
    limiter = Limiter(per_person_hour=100, per_day=7, wait=Asked(amira=3, ben=4))
    with pytest.raises(TooManyQuestions) as caught, limiter.place(BEN):
        pytest.fail("the question should not have been taken")
    assert str(caught.value) == (
        "The service has reached its limit of 7 questions a day. Try again in about 24 hours."
    )


def test_zero_turns_a_limit_off():
    limiter = Limiter(per_person_hour=0, per_day=0, wait=Asked(amira=10_000))
    with limiter.place(AMIRA):
        pass


def test_questions_still_being_answered_count_too():
    """They have no audit row yet, so many at once would otherwise all get through."""
    limiter = Limiter(per_person_hour=2, per_day=3, wait=Asked())
    with limiter.place(AMIRA), limiter.place(AMIRA):
        with pytest.raises(TooManyQuestions, match="an hour"), limiter.place(AMIRA):
            pytest.fail("a third question by the same person")
        refused = pytest.raises(TooManyQuestions, match="a day")
        with limiter.place(BEN), refused, limiter.place(BEN):
            pytest.fail("a fourth question in all")
    with limiter.place(AMIRA):
        pass


def test_an_open_question_and_an_answered_one_add_up():
    limiter = Limiter(per_person_hour=2, per_day=0, wait=Asked(amira=1))
    with limiter.place(AMIRA), pytest.raises(TooManyQuestions), limiter.place(AMIRA):
        pytest.fail("one answered and one open make two")


def test_a_question_that_fails_gives_its_place_back():
    limiter = Limiter(per_person_hour=1, per_day=1, wait=Asked())
    with pytest.raises(RuntimeError), limiter.place(AMIRA):
        raise RuntimeError
    with limiter.place(AMIRA):
        pass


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
