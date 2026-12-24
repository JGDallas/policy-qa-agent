"""The audit log: one row per question asked, including the ones that failed.

A question gets its row before the model is asked (policyqa.limits), marked as unfinished, and
`finish` fills in the outcome. So a question whose answer was lost still has a row.

Usage:
    make audit                  # the newest rows (python -m policyqa.audit show --limit 20)
    make audit-prune            # delete rows older than AUDIT_RETENTION_DAYS

The table is the one place question and answer text is stored. This module logs only ids,
statuses and error class names, never that text.
"""

import argparse
import time
from dataclasses import dataclass

import psycopg
from psycopg.types.json import Jsonb

from policyqa.access import User
from policyqa.answer import Answer, cited_indexes
from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.logs import get_logger

log = get_logger(__name__)

# The error in the row of a question that has no outcome: it is still being answered, or the
# service stopped before it could write one.
UNFINISHED = "Unfinished"


@dataclass(frozen=True)
class AuditEntry:
    user_id: str
    role: str
    question: str
    status: str  # answered, not_found, declined or error
    answer_text: str | None
    cited: tuple[dict, ...]  # {"chunk_id", "document_id", "section_path"} per cited passage
    sent_chunk_ids: tuple[int, ...]  # every passage the model was shown
    answer_model: str | None
    input_tokens: int | None
    output_tokens: int | None
    error: str | None  # exception class name only
    ms: int


def unfinished_entry(user: User, question: str) -> AuditEntry:
    return AuditEntry(
        user_id=user.id,
        role=user.role,
        question=question,
        status="error",
        answer_text=None,
        cited=(),
        sent_chunk_ids=(),
        answer_model=None,
        input_tokens=None,
        output_tokens=None,
        error=UNFINISHED,
        ms=0,
    )


def entry_for_answer(user: User, question: str, answer: Answer, ms: int) -> AuditEntry:
    return AuditEntry(
        user_id=user.id,
        role=user.role,
        question=question,
        status=answer.status,
        answer_text="".join(segment.text for segment in answer.segments),
        cited=tuple(
            {
                "chunk_id": answer.passages[i].chunk_id,
                "document_id": answer.passages[i].document_id,
                "section_path": answer.passages[i].section_path,
            }
            for i in cited_indexes(answer)
        ),
        sent_chunk_ids=tuple(p.chunk_id for p in answer.passages),
        answer_model=answer.model,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        error=None,
        ms=ms,
    )


def entry_for_error(user: User, question: str, error: Exception, ms: int) -> AuditEntry:
    return AuditEntry(
        user_id=user.id,
        role=user.role,
        question=question,
        status="error",
        answer_text=None,
        cited=(),
        sent_chunk_ids=(),
        answer_model=None,
        input_tokens=None,
        output_tokens=None,
        error=type(error).__name__,
        ms=ms,
    )


def elapsed_ms(start: float) -> int:
    """Milliseconds since `start`, a time.perf_counter() reading."""
    return round((time.perf_counter() - start) * 1000)


def record(conn: psycopg.Connection, entry: AuditEntry) -> int:
    """Insert the entry and return its id. The caller's connection commits it."""
    row = conn.execute(
        """
        insert into audit_log (user_id, role, question, status, answer_text, cited,
                               sent_chunk_ids, answer_model, input_tokens, output_tokens,
                               error, ms)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        returning id
        """,
        (
            entry.user_id,
            entry.role,
            entry.question,
            entry.status,
            entry.answer_text,
            Jsonb(list(entry.cited)),
            list(entry.sent_chunk_ids),
            entry.answer_model,
            entry.input_tokens,
            entry.output_tokens,
            entry.error,
            entry.ms,
        ),
    ).fetchone()
    return row[0]


def finish(conn: psycopg.Connection, row_id: int, entry: AuditEntry) -> None:
    """Fill in how the question ended. Raises LookupError if there is no such row to hold it."""
    changed = conn.execute(
        """
        update audit_log
        set status = %s, answer_text = %s, cited = %s, sent_chunk_ids = %s, answer_model = %s,
            input_tokens = %s, output_tokens = %s, error = %s, ms = %s
        where id = %s
        """,
        (
            entry.status,
            entry.answer_text,
            Jsonb(list(entry.cited)),
            list(entry.sent_chunk_ids),
            entry.answer_model,
            entry.input_tokens,
            entry.output_tokens,
            entry.error,
            entry.ms,
            row_id,
        ),
    ).rowcount
    if changed != 1:
        raise LookupError("no such audit row")
    log.info("audit_recorded", extra={"audit_id": row_id, "status": entry.status})


def prune(conn: psycopg.Connection, older_than_days: int) -> int:
    """Delete rows older than the given number of days; return how many went."""
    deleted = conn.execute(
        "delete from audit_log where asked_at < now() - make_interval(days => %s)",
        (older_than_days,),
    ).rowcount
    log.info("audit_pruned", extra={"deleted": deleted, "older_than_days": older_than_days})
    return deleted


def show(conn: psycopg.Connection, limit: int) -> list[str]:
    """The newest rows as printable lines: id, time, user, role, status, question, documents."""
    rows = conn.execute(
        "select id, asked_at, user_id, role, status, question, cited"
        " from audit_log order by id desc limit %s",
        (limit,),
    ).fetchall()
    lines = []
    for row_id, asked_at, user_id, role, status, question, cited in rows:
        documents = ",".join(dict.fromkeys(c["document_id"] for c in cited)) or "-"
        asked = asked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        short = " ".join(question.split())[:80]
        lines.append(f"{row_id}\t{asked}\t{user_id}\t{role}\t{status}\t{short}\t{documents}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read or prune the audit log.")
    commands = parser.add_subparsers(dest="command", required=True)
    show_parser = commands.add_parser("show", help="print the newest rows")
    show_parser.add_argument("--limit", type=int, default=20)
    commands.add_parser("prune", help="delete rows older than AUDIT_RETENTION_DAYS")
    args = parser.parse_args(argv)

    with connect() as conn:
        if args.command == "show":
            for line in show(conn, args.limit):
                print(line)
        else:
            days = get_settings().audit_retention_days
            print(f"deleted {prune(conn, days)} rows older than {days} days")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
