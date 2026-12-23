"""How many questions are taken in a day: from one person, and from everyone together.

Every question costs money (README "Cost and limits"), so the number for everyone is also what
limits the spending. The one per person keeps somebody, or a script with their token, from using
all of it up.

Both are counted in the audit log. A question gets its row there before the model is asked, so one
that cannot be recorded is never paid for, and one that is still being answered already counts.

    row_id = take_place(conn, user, question, Limits(per_person=50, per_day=200))
"""

import math
from dataclasses import dataclass

import psycopg

from policyqa.access import User
from policyqa.audit import record, unfinished_entry
from policyqa.llm import MODEL_SERVICE_ERRORS

# Questions take their place one at a time, or several sent at the same moment would all find the
# last one free. Any number will do, as long as nothing else in this database locks on it.
TURN_LOCK = 7_401_001
# If the one whose turn it is falls silent, the database ends its connection after this long.
STUCK_SECONDS = 5

# A question the model service did not answer cost nothing. Counting those would let people
# retrying during an outage use up the day. Any other failure may have come after a paid reply.
WAIT_SQL = """
    select extract(epoch from asked_at + interval '1 day' - now())
    from audit_log
    where asked_at > now() - interval '1 day'
      and (%(user)s::text is null or user_id = %(user)s)
      and not (status = 'error' and error = any(%(free)s))
    order by asked_at desc
    offset %(place)s limit 1
"""


@dataclass(frozen=True)
class Limits:
    """Questions in any 24 hours. 0 turns a limit off."""

    per_person: int
    per_day: int


class TooManyQuestions(Exception):
    """A limit is reached. The message is the sentence to show; `seconds` is how long to wait."""

    def __init__(self, message: str, seconds: int) -> None:
        super().__init__(message)
        self.seconds = seconds


def take_place(conn: psycopg.Connection, user: User, question: str, limits: Limits) -> int:
    """Give the question its audit row and return the row's id, or raise TooManyQuestions.

    The caller commits; until then other questions wait for their turn.
    """
    conn.execute(f"set local idle_in_transaction_session_timeout = {int(STUCK_SECONDS * 1000)}")
    conn.execute("select pg_advisory_xact_lock(%s)", (TURN_LOCK,))
    for limit, user_id, text in (
        (limits.per_person, user.id, "You have reached the limit of {} questions a day."),
        (limits.per_day, None, "The service has reached its limit of {} questions a day."),
    ):
        if limit == 0:
            continue
        # There is room again once the question `limit` places back has left the day.
        seconds = seconds_until_free(conn, limit - 1, user_id)
        if seconds is not None:
            message = f"{text.format(limit)} Try again {in_words(seconds)}."
            raise TooManyQuestions(message, math.ceil(seconds))
    return record(conn, unfinished_entry(user, question))


def seconds_until_free(conn: psycopg.Connection, place: int, user_id: str | None) -> float | None:
    """How long until the question `place` places back (0 is the newest) is a day old.

    None when that many questions were not asked, so nothing has to be waited for.
    """
    row = conn.execute(
        WAIT_SQL, {"place": place, "user": user_id, "free": MODEL_SERVICE_ERRORS}
    ).fetchone()
    return None if row is None else float(row[0])


def in_words(seconds: float) -> str:
    minutes = max(1, math.ceil(seconds / 60))
    if minutes >= 90:
        return f"in about {math.ceil(minutes / 60)} hours"
    return "in a minute" if minutes == 1 else f"in {minutes} minutes"
