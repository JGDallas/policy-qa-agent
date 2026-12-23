"""How many questions may be asked: per person in an hour, and in all in a day.

Every question costs money (README "Cost"), so the daily number is also the spending limit, and the
hourly one keeps a single person or a runaway script from using it up. Both are counted from the
audit log, plus the questions being answered right now, which have no audit row yet.

    limiter = Limiter(per_person_hour=30, per_day=200, wait=wait_in_own_connection)
    with limiter.place(user):      # raises TooManyQuestions
        ...                        # answer the question and record it

Questions being answered are counted in this process only. With several server processes, each could
let through its own share too many at the same moment.
"""

import math
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta

import psycopg

from policyqa.access import User
from policyqa.db import connect

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
# When open questions alone fill a limit there is no audit row to wait for; answers take seconds.
OPEN_QUESTIONS_WAIT = 30

# A failure that never got a reply from the model cost nothing. Counting those would let people
# retrying during an outage use up the day. AnswerError means a reply came back but was unusable.
WAIT_SQL = """
    select extract(epoch from asked_at + %(window)s - now())
    from audit_log
    where asked_at > now() - %(window)s
      and (%(user)s::text is null or user_id = %(user)s)
      and (status <> 'error' or error = 'AnswerError')
    order by asked_at desc
    offset %(place)s limit 1
"""

# (window, place, user id or None for everyone) -> seconds, or None. See seconds_until_free.
Wait = Callable[[timedelta, int, str | None], float | None]


class TooManyQuestions(Exception):
    """A limit is reached. The message is the sentence to show; `seconds` is how long to wait."""

    def __init__(self, message: str, seconds: int) -> None:
        super().__init__(message)
        self.seconds = seconds


def seconds_until_free(
    conn: psycopg.Connection, window: timedelta, place: int, user_id: str | None
) -> float | None:
    """How long until the question `place` places back (0 is the newest) is older than `window`.

    None when that many questions were not asked, so nothing has to be waited for.
    """
    row = conn.execute(WAIT_SQL, {"window": window, "place": place, "user": user_id}).fetchone()
    return None if row is None else float(row[0])


def wait_in_own_connection(window: timedelta, place: int, user_id: str | None) -> float | None:
    with connect() as conn:
        return seconds_until_free(conn, window, place, user_id)


def in_words(seconds: float) -> str:
    minutes = max(1, math.ceil(seconds / 60))
    if minutes >= 90:
        return f"in about {math.ceil(minutes / 60)} hours"
    return "in a minute" if minutes == 1 else f"in {minutes} minutes"


class Limiter:
    """Hands out places for questions. A limit of 0 is off."""

    def __init__(self, per_person_hour: int, per_day: int, wait: Wait) -> None:
        self._per_person_hour = per_person_hour
        self._per_day = per_day
        self._wait = wait
        self._open: Counter[str] = Counter()
        self._lock = threading.Lock()

    @contextmanager
    def place(self, user: User) -> Iterator[None]:
        """Hold a place while a question is answered and recorded, or raise TooManyQuestions."""
        with self._lock:
            self._check(
                self._per_person_hour,
                HOUR,
                user.id,
                self._open[user.id],
                "You have reached the limit of {} questions an hour.",
            )
            self._check(
                self._per_day,
                DAY,
                None,
                self._open.total(),
                "The service has reached its limit of {} questions a day.",
            )
            self._open[user.id] += 1
        try:
            yield
        finally:
            with self._lock:
                self._open[user.id] -= 1

    def _check(
        self, limit: int, window: timedelta, user_id: str | None, open_now: int, text: str
    ) -> None:
        if limit == 0:
            return
        # With `open_now` places taken, the question this many places back is the one that must
        # leave the window before there is room again.
        place = limit - open_now - 1
        seconds = OPEN_QUESTIONS_WAIT if place < 0 else self._wait(window, place, user_id)
        if seconds is not None:
            message = f"{text.format(limit)} Try again {in_words(seconds)}."
            raise TooManyQuestions(message, math.ceil(seconds))
