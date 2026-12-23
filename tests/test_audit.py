import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from policyqa.access import User
from policyqa.answer import Answer, Segment
from policyqa.audit import (
    AuditEntry,
    entry_for_answer,
    entry_for_error,
    finish,
    prune,
    record,
    show,
    unfinished_entry,
)
from policyqa.retrieval.search import Passage

USER = User("amira", "clinical")


def passage(n: int) -> Passage:
    return Passage(
        chunk_id=100 + n,
        document_id=f"doc-{n}",
        title=f"Policy {n}",
        publisher="Example Clinic",
        source_url=f"https://example.test/doc-{n}",
        section_path=f"Section {n} > Hours",
        page=None,
        text=f"Synthetic policy text {n}.",
        score=0.5,
    )


def answered() -> Answer:
    return Answer(
        "answered",
        (Segment("First. ", (2,)), Segment("Second. ", (0, 2)), Segment("Plain.", ())),
        tuple(passage(n) for n in range(4)),
        "the-model",
        120,
        30,
    )


def test_a_finished_row_holds_every_column(conn: psycopg.Connection) -> None:
    entry = AuditEntry(
        user_id="amira",
        role="clinical",
        question="may a visitor stay?",
        status="answered",
        answer_text="Yes.",
        cited=({"chunk_id": 7, "document_id": "doc-7", "section_path": "A > B"},),
        sent_chunk_ids=(7, 8, 9),
        answer_model="the-model",
        input_tokens=11,
        output_tokens=3,
        error=None,
        ms=250,
    )

    row_id = record(conn, unfinished_entry(USER, "may a visitor stay?"))
    finish(conn, row_id, entry)

    row = conn.execute(
        "select user_id, role, question, status, answer_text, cited, sent_chunk_ids,"
        " answer_model, input_tokens, output_tokens, error, ms, asked_at from audit_log"
        " where id = %s",
        (row_id,),
    ).fetchone()
    assert row[:12] == (
        "amira",
        "clinical",
        "may a visitor stay?",
        "answered",
        "Yes.",
        [{"chunk_id": 7, "document_id": "doc-7", "section_path": "A > B"}],
        [7, 8, 9],
        "the-model",
        11,
        3,
        None,
        250,
    )
    assert abs(datetime.now(UTC) - row[12]) < timedelta(minutes=1)


def test_an_unfinished_row_says_so(conn: psycopg.Connection) -> None:
    """What is left behind if the service stops while it is answering."""
    row_id = record(conn, unfinished_entry(USER, "may a visitor stay?"))

    row = conn.execute(
        "select user_id, role, question, status, error, answer_text from audit_log where id = %s",
        (row_id,),
    ).fetchone()
    assert row == ("amira", "clinical", "may a visitor stay?", "error", "Unfinished", None)


def test_finishing_changes_only_that_row(conn: psycopg.Connection) -> None:
    before, row_id, after = (record(conn, unfinished_entry(USER, "q?")) for _ in range(3))

    finish(conn, row_id, entry_for_answer(USER, "q?", answered(), 5))

    statuses = dict(
        conn.execute("select id, status from audit_log where id >= %s", (before,)).fetchall()
    )
    assert statuses == {before: "error", row_id: "answered", after: "error"}


def test_finishing_a_row_that_is_not_there_is_an_error(conn: psycopg.Connection) -> None:
    """Otherwise an answer would be shown that no row holds."""
    with pytest.raises(LookupError):
        finish(conn, -1, entry_for_answer(USER, "q?", answered(), 5))


def test_an_error_row_round_trips_with_nulls(conn: psycopg.Connection) -> None:
    row_id = record(conn, unfinished_entry(USER, "q?"))
    finish(conn, row_id, entry_for_error(USER, "q?", ValueError("secret detail"), 5))

    row = conn.execute(
        "select status, answer_text, cited, sent_chunk_ids, answer_model, input_tokens,"
        " output_tokens, error from audit_log where id = %s",
        (row_id,),
    ).fetchone()
    assert row == ("error", None, [], [], None, None, None, "ValueError")


def test_a_status_outside_the_four_is_refused(conn: psycopg.Connection) -> None:
    bad = AuditEntry("u", "manager", "q", "weird", None, (), (), None, None, None, None, 1)

    with pytest.raises(psycopg.errors.CheckViolation):
        record(conn, bad)


def test_prune_deletes_rows_past_the_cutoff_and_keeps_newer_ones(conn: psycopg.Connection) -> None:
    old = record(conn, entry_for_error(USER, "old", ValueError(), 1))
    recent = record(conn, entry_for_error(USER, "recent", ValueError(), 1))
    conn.execute("delete from audit_log where id not in (%s, %s)", (old, recent))
    conn.execute("update audit_log set asked_at = now() - interval '91 days' where id = %s", (old,))
    conn.execute(
        "update audit_log set asked_at = now() - interval '89 days' where id = %s", (recent,)
    )

    deleted = prune(conn, 90)

    assert deleted == 1
    assert [r[0] for r in conn.execute("select id from audit_log").fetchall()] == [recent]


def test_entry_for_an_answer_lists_exactly_the_cited_passages() -> None:
    entry = entry_for_answer(USER, "may a visitor stay?", answered(), 42)

    assert entry.status == "answered"
    assert (entry.user_id, entry.role, entry.ms) == ("amira", "clinical", 42)
    assert entry.answer_text == "First. Second. Plain."
    assert [c["chunk_id"] for c in entry.cited] == [102, 100]
    assert entry.cited[0] == {
        "chunk_id": 102,
        "document_id": "doc-2",
        "section_path": "Section 2 > Hours",
    }
    assert entry.sent_chunk_ids == (100, 101, 102, 103)
    assert (entry.answer_model, entry.input_tokens, entry.output_tokens) == ("the-model", 120, 30)
    assert entry.error is None


def test_a_not_found_entry_cites_nothing_and_holds_the_refusal_sentence() -> None:
    refusal = Answer(
        "not_found",
        (Segment("I can't find that in the policies.", (0,)),),
        (passage(0),),
        "the-model",
        50,
        8,
    )

    entry = entry_for_answer(USER, "unrelated?", refusal, 9)

    assert entry.status == "not_found"
    assert entry.cited == ()
    assert entry.answer_text == "I can't find that in the policies."
    assert entry.sent_chunk_ids == (100,)


def test_an_error_entry_keeps_only_the_class_name() -> None:
    entry = entry_for_error(USER, "q?", RuntimeError("contains the question q?"), 3)

    assert entry.status == "error"
    assert entry.error == "RuntimeError"
    assert entry.answer_text is None
    assert entry.cited == ()


def test_show_prints_newest_first_with_the_question_cut_to_80_characters(
    conn: psycopg.Connection,
) -> None:
    record(conn, entry_for_error(USER, "older", ValueError(), 1))
    newest = record(conn, entry_for_answer(USER, "x" * 200, answered(), 1))

    lines = show(conn, 2)

    first = lines[0].split("\t")
    assert first[0] == str(newest)
    assert first[2:5] == ["amira", "clinical", "answered"]
    assert first[5] == "x" * 80
    assert first[6] == "doc-2,doc-0"
    assert lines[1].split("\t")[5:] == ["older", "-"]


def test_recording_logs_ids_and_statuses_but_no_question_or_answer(
    conn: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    row_id = record(conn, unfinished_entry(USER, "a distinctive question"))
    finish(conn, row_id, entry_for_answer(USER, "a distinctive question", answered(), 1))

    text = caplog.text + json.dumps([r.__dict__.get("status") for r in caplog.records])
    assert "audit_recorded" in text
    assert "a distinctive question" not in text
    assert "First. Second." not in text
