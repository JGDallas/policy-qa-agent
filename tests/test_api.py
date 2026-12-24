import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager, nullcontext
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import anthropic
import anyio
import httpx
import psycopg
import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient

from policyqa.access import ROLE_AUDIENCES, User, hash_token, new_token
from policyqa.answer import Answer, AnswerError, Segment
from policyqa.api import (
    AUDIT_FAILED,
    MAX_BODY_BYTES,
    MAX_QUESTION_CHARS,
    QUESTION_THREADS,
    DatabaseJournal,
    _real_answerer,
    create_app,
    read_body,
)
from policyqa.audit import AuditEntry, entry_for_answer
from policyqa.config import Settings, get_settings
from policyqa.db import SERVICE_STATEMENT_SECONDS, connect
from policyqa.limits import STUCK_SECONDS, Limits, TooManyQuestions
from policyqa.llm import MODEL_SERVICE_ERRORS
from policyqa.retrieval.search import Passage

ANSWER_SERVICE_DOWN = {"detail": "The answer service is unavailable. Try again shortly."}
LIBRARY_DOWN = {"detail": "The policy library is unavailable. Try again shortly."}
INCOMPLETE = {"detail": "The answer could not be completed. Try again."}
INDEX_HTML = Path(__file__).parent.parent / "src" / "policyqa" / "static" / "index.html"


# Tokens made at run time for each role; only their hashes reach the settings.
TOKENS = {role: new_token() for role in ROLE_AUDIENCES}
ACCESS_TOKENS = json.dumps(
    {hash_token(token): {"user": f"{role}-user", "role": role} for role, token in TOKENS.items()}
)


@pytest.fixture(autouse=True)
def access_tokens(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    monkeypatch.setenv("ACCESS_TOKENS", ACCESS_TOKENS)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)  # runs after monkeypatch restores the env


@pytest.fixture(autouse=True)
def no_database_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that do not pass their own journal must not reach the database."""
    monkeypatch.setattr("policyqa.api.DatabaseJournal", lambda limits: FakeJournal())


def bearer(role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKENS[role]}"}


def make_passage(n: int) -> Passage:
    return Passage(
        chunk_id=n,
        document_id=f"doc-{n}",
        title=f"Visitor Policy {n}",
        publisher="Example Clinic",
        source_url=f"https://example.test/doc-{n}",
        section_path=f"Section {n} > Hours",
        page=n if n % 2 else None,
        text=f"Synthetic policy text number {n}.",
        score=0.5,
    )


def make_answer(status="answered", segments=(), passages=()) -> Answer:
    return Answer(status, tuple(segments), tuple(passages), "the-model", 10, 5)


class Recorder:
    """A fake answerer that remembers its questions and returns or raises what it was given."""

    def __init__(self, result: Answer | Exception) -> None:
        self.result = result
        self.questions: list[str] = []
        self.users: list[User] = []

    def __call__(self, question: str, user: User) -> Answer:
        self.questions.append(question)
        self.users.append(user)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeJournal:
    """Stands in for the audit log: notes each question taken and each finished entry.

    `refuse_with` is raised when a question asks for its place, `fail_with` when it is finished.
    """

    def __init__(
        self, fail_with: Exception | None = None, refuse_with: Exception | None = None
    ) -> None:
        self.taken: list[tuple[str, str]] = []
        self.entries: list[AuditEntry] = []
        self.fail_with = fail_with
        self.refuse_with = refuse_with

    def take(self, user: User, question: str) -> int:
        if self.refuse_with is not None:
            raise self.refuse_with
        self.taken.append((user.id, question))
        return len(self.taken)

    def finish(self, row_id: int, entry: AuditEntry) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        assert (entry.user_id, entry.question) == self.taken[row_id - 1]  # the row it was given
        self.entries.append(entry)


def client_for(result: Answer | Exception, role: str = "manager") -> tuple[TestClient, Recorder]:
    """A client that signs in as `role` on every request."""
    answerer = Recorder(result)
    return TestClient(create_app(answerer), headers=bearer(role)), answerer


def audited_client(
    result: Answer | Exception, journal: FakeJournal, role: str = "manager"
) -> TestClient:
    return TestClient(
        create_app(Recorder(result), journal),
        raise_server_exceptions=False,
        headers=bearer(role),
    )


def status_error(cls: type[anthropic.APIStatusError]) -> anthropic.APIStatusError:
    """Build an SDK status error without a real HTTP response (the SDK does not check types)."""
    response = SimpleNamespace(request=None, status_code=429, headers={})
    return cls("rate limited", response=response, body=None)


def test_answered_returns_only_cited_passages_in_first_cited_order() -> None:
    sent = [make_passage(n) for n in range(6)]
    answer = make_answer(
        segments=[Segment("First. ", (5,)), Segment("Second. ", (2, 5)), Segment("Plain.", ())],
        passages=sent,
    )
    client, _ = client_for(answer)

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "answered"
    assert body["segments"] == [
        {"text": "First. ", "passages": [0]},
        {"text": "Second. ", "passages": [1, 0]},
        {"text": "Plain.", "passages": []},
    ]
    assert [p["document_id"] for p in body["passages"]] == ["doc-5", "doc-2"]
    assert set(body["passages"][0]) == {
        "document_id",
        "title",
        "publisher",
        "section_path",
        "page",
        "source_url",
        "text",
    }
    assert body["passages"][0]["page"] == 5
    assert body["passages"][1]["page"] is None


@pytest.mark.parametrize("status", ["not_found", "declined"])
def test_unanswered_status_has_no_passages(status: str) -> None:
    answer = make_answer(status, [Segment("Stock sentence.", ())], [make_passage(0)])
    client, _ = client_for(answer)

    body = client.post("/api/ask", json={"question": "anything"}).json()

    assert body == {
        "status": status,
        "segments": [{"text": "Stock sentence.", "passages": []}],
        "passages": [],
        "role": "manager",
    }


SIGN_IN = {"detail": "Sign in with your access token."}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer not-a-real-token"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer  " + TOKENS["manager"]},
        {"Authorization": TOKENS["manager"]},
    ],
    ids=["none", "empty", "no-token", "unknown", "basic", "two-spaces", "no-scheme"],
)
def test_a_missing_or_bad_token_is_401_and_the_answerer_is_never_called(headers: dict) -> None:
    answerer = Recorder(make_answer())
    client = TestClient(create_app(answerer))

    response = client.post("/api/ask", json={"question": "may a visitor stay?"}, headers=headers)

    assert response.status_code == 401
    assert response.json() == SIGN_IN
    assert answerer.questions == []


def test_a_bad_token_gets_401_even_when_the_body_is_not_valid() -> None:
    answerer = Recorder(make_answer())
    client = TestClient(create_app(answerer))

    for kwargs in ({"content": b"{not json"}, {"json": {"question": ""}}):
        response = client.post("/api/ask", **kwargs)
        assert response.status_code == 401
    assert answerer.questions == []


def test_a_good_token_reaches_the_answerer_with_its_user_and_the_role_is_returned() -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]), "clinical")

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert response.status_code == 200
    assert response.json()["role"] == "clinical"
    assert answerer.users == [User("clinical-user", "clinical")]
    assert answerer.users[0].audiences == ("all", "clinical")


def test_a_front_desk_token_reaches_the_answerer_with_only_the_all_audience() -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]), "front_desk")

    client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert [u.audiences for u in answerer.users] == [("all",)]


def test_a_scheme_in_any_case_is_accepted() -> None:
    answerer = Recorder(make_answer("not_found", [Segment("x", ())]))
    client = TestClient(create_app(answerer))

    response = client.post(
        "/api/ask",
        json={"question": "may a visitor stay?"},
        headers={"Authorization": f"BEARER {TOKENS['manager']}"},
    )

    assert response.status_code == 200


def test_with_no_tokens_configured_the_app_starts_and_every_ask_is_401(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ACCESS_TOKENS", "")
    get_settings.cache_clear()
    answerer = Recorder(make_answer())

    client = TestClient(create_app(answerer))

    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events.count("no_access_tokens") == 1
    response = client.post(
        "/api/ask", json={"question": "may a visitor stay?"}, headers=bearer("manager")
    )
    assert response.status_code == 401
    assert client.get("/healthz").status_code == 200
    assert answerer.questions == []


def test_a_bad_access_tokens_setting_stops_startup_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "not-json-" + new_token()
    monkeypatch.setenv("ACCESS_TOKENS", secret)
    get_settings.cache_clear()

    with pytest.raises(ValueError) as caught:
        create_app(Recorder(make_answer()))

    assert secret not in str(caught.value)


def test_the_page_and_health_checks_need_no_token() -> None:
    client = TestClient(create_app(Recorder(make_answer())))

    assert client.get("/").status_code == 200
    assert client.get("/healthz").status_code == 200


def test_question_is_stripped_before_answering() -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]))

    client.post("/api/ask", json={"question": "  may a visitor stay?  \n"})

    assert answerer.questions == ["may a visitor stay?"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": ""},
        {"question": "   \n\t "},
        {"question": "a" * (MAX_QUESTION_CHARS + 1)},
        {"question": 5},
    ],
)
def test_invalid_question_is_422_and_answerer_not_called(payload: dict) -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]))

    response = client.post("/api/ask", json=payload)

    assert response.status_code == 422
    assert answerer.questions == []


def test_question_of_exactly_the_limit_is_accepted() -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]))

    response = client.post("/api/ask", json={"question": "a" * MAX_QUESTION_CHARS})

    assert MAX_QUESTION_CHARS == 500
    assert response.status_code == 200
    assert len(answerer.questions) == 1


def test_the_longest_question_fits_the_body_cap_even_when_every_character_is_escaped() -> None:
    client, answerer = client_for(make_answer("not_found", [Segment("x", ())]))
    question = "\U0001f489" * MAX_QUESTION_CHARS  # each becomes two \\uXXXX escapes, 12 bytes

    response = client.post("/api/ask", content=json.dumps({"question": question}))

    assert response.status_code == 200
    assert answerer.questions == [question]


def test_a_body_over_the_cap_is_413_and_nothing_is_asked_or_recorded() -> None:
    audit, answerer = FakeJournal(), Recorder(make_answer())
    client = TestClient(create_app(answerer, audit), headers=bearer("manager"))

    response = client.post("/api/ask", content=b" " * (MAX_BODY_BYTES + 1))

    assert response.status_code == 413
    assert response.json() == {"detail": "That request is too large."}
    assert answerer.questions == []
    assert audit.entries == []


def test_reading_a_body_stops_at_the_first_part_past_the_cap() -> None:
    """Tested on its own because the test client always reads a request to the end first."""
    taken = []

    async def endless() -> AsyncIterator[bytes]:
        while True:
            taken.append(1024)
            yield b" " * 1024

    with pytest.raises(HTTPException) as caught:
        asyncio.run(read_body(SimpleNamespace(stream=endless)))

    assert caught.value.status_code == 413
    assert sum(taken) == MAX_BODY_BYTES + 1024


def test_a_body_over_the_cap_without_a_token_is_still_401() -> None:
    client = TestClient(create_app(Recorder(make_answer())))

    response = client.post("/api/ask", content=b" " * (MAX_BODY_BYTES + 1))

    assert response.status_code == 401


def test_the_real_answerer_searches_only_the_users_audiences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = []

    def fake_answer(conn, deps, client, question, audiences=("all",)) -> Answer:
        seen.append((question, audiences))
        return make_answer()

    monkeypatch.setattr("policyqa.api.build_deps", lambda: None)
    monkeypatch.setattr("policyqa.api.get_client", lambda: None)
    monkeypatch.setattr("policyqa.api.connect", lambda *_, **__: nullcontext(None))
    monkeypatch.setattr("policyqa.api.answer_question", fake_answer)

    _real_answerer()("may a visitor stay?", User("amira", "clinical"))

    assert seen == [("may a visitor stay?", ("all", "clinical"))]


@pytest.mark.parametrize(
    "error",
    [
        anthropic.APIConnectionError(request=None),
        status_error(anthropic.RateLimitError),
        status_error(anthropic.AuthenticationError),
        status_error(anthropic.InternalServerError),
        anthropic.CredentialsError("no credentials"),
        TypeError(
            '"Could not resolve authentication method. Expected one of api_key, auth_token, '
            'or credentials to be set."'
        ),
    ],
    ids=lambda e: type(e).__name__,
)
def test_model_service_failure_is_503_and_recorded_as_one_that_does_not_count(error) -> None:
    journal = FakeJournal()

    response = audited_client(error, journal).post(
        "/api/ask", json={"question": "may a visitor stay?"}
    )

    assert response.status_code == 503
    assert response.json() == ANSWER_SERVICE_DOWN
    assert "Traceback" not in response.text
    assert [entry.error in MODEL_SERVICE_ERRORS for entry in journal.entries] == [True]


def test_database_failure_is_503_without_traceback() -> None:
    client, _ = client_for(psycopg.OperationalError("connection refused"))

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert response.status_code == 503
    assert response.json() == LIBRARY_DOWN
    assert "Traceback" not in response.text


def test_unusable_model_reply_is_502() -> None:
    client, _ = client_for(AnswerError("cut off"))

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert response.status_code == 502
    assert response.json() == INCOMPLETE
    assert "Traceback" not in response.text


def test_unrelated_type_error_is_not_reported_as_missing_key() -> None:
    answerer = Recorder(TypeError("unsupported operand"))
    client = TestClient(
        create_app(answerer), raise_server_exceptions=False, headers=bearer("manager")
    )

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert response.status_code == 500
    assert "Traceback" not in response.text


def test_an_unknown_error_is_a_plain_500_and_its_text_is_never_logged(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An exception's own text can quote the question, and a server prints any that reach it."""
    answerer = Recorder(RuntimeError("could not handle: may a visitor stay?"))
    # This client re-raises any error that escapes the app, which is what a server would print.
    client = TestClient(create_app(answerer), headers=bearer("manager"))

    response = client.post("/api/ask", json={"question": "may a visitor stay?"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong. Try again."}
    out, err = capsys.readouterr()
    (logged,) = [json.loads(line) for line in out.splitlines() if "unhandled_error" in line]
    assert logged["error"] == "RuntimeError"
    assert logged["where"][-1].startswith("test_api.py:")  # the line that raised it
    assert logged["where"][-1].endswith(" in __call__")
    (request_line,) = [json.loads(line) for line in out.splitlines() if '"/api/ask"' in line]
    assert request_line["status_code"] == 500
    assert "may a visitor stay?" not in out + err


def test_healthz_is_ok() -> None:
    client, _ = client_for(make_answer())

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_reports_the_database(conn: psycopg.Connection) -> None:
    client, _ = client_for(make_answer())

    assert client.get("/readyz").status_code == 200


def test_readyz_is_503_when_database_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(seconds: float) -> None:
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("policyqa.api.connect", refuse)
    client, _ = client_for(make_answer())

    response = client.get("/readyz")

    assert response.status_code == 503
    assert "Traceback" not in response.text


def test_index_page_is_served() -> None:
    client, _ = client_for(make_answer())

    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'id="question"' in response.text


def test_index_page_carries_the_patient_details_warning() -> None:
    client, _ = client_for(make_answer())

    text = client.get("/").text

    assert 'id="phi-warning"' in text
    assert (
        "Ask about policies only. Do not type patient names, dates of birth, "
        "record numbers or other patient details."
    ) in text


def test_page_has_no_unsafe_dom_writes_or_external_assets() -> None:
    page = INDEX_HTML.read_text()

    assert "innerHTML" not in page
    assert "document.write" not in page
    assert "http://" not in page
    assert "https://" not in page


def test_page_only_links_web_addresses() -> None:
    page = INDEX_HTML.read_text()

    assert "new URL(" in page
    assert '"http:"' in page
    assert '"https:"' in page
    assert page.index("isWebUrl(passage.source_url)") < page.index("link.href")


def test_page_keeps_the_token_in_session_storage_and_sends_it_as_a_bearer_header() -> None:
    page = INDEX_HTML.read_text()

    assert 'id="token" type="password" autocomplete="off"' in page
    assert page.index('id="token"') < page.index('id="question"')
    assert '"policyqa-token"' in page
    assert "sessionStorage" in page
    assert '"Bearer " +' in page
    assert "response.status === 401" in page
    assert '"Signed in as " + data.role' in page


ASK = {"question": "may a visitor stay?"}


def test_an_answered_question_leaves_one_audit_entry() -> None:
    sent = [make_passage(n) for n in range(3)]
    answer = make_answer(segments=[Segment("Yes. ", (1,)), Segment("Plain.", ())], passages=sent)
    audit = FakeJournal()

    response = audited_client(answer, audit, "clinical").post("/api/ask", json=ASK)

    assert response.status_code == 200
    (entry,) = audit.entries
    assert entry.status == "answered"
    assert (entry.user_id, entry.role) == ("clinical-user", "clinical")
    assert entry.question == "may a visitor stay?"
    assert entry.answer_text == "Yes. Plain."
    assert [c["chunk_id"] for c in entry.cited] == [1]
    assert entry.sent_chunk_ids == (0, 1, 2)


def test_a_refusal_is_recorded_as_not_found() -> None:
    audit = FakeJournal()
    answer = make_answer("not_found", [Segment("I can't find that.", ())], [make_passage(0)])

    audited_client(answer, audit).post("/api/ask", json=ASK)

    (entry,) = audit.entries
    assert entry.status == "not_found"
    assert entry.cited == ()


def test_a_declined_answer_is_recorded_as_declined_and_shows_no_passages() -> None:
    audit = FakeJournal()
    answer = make_answer(
        "declined", [Segment("I can only answer policy questions.", ())], [make_passage(0)]
    )

    response = audited_client(answer, audit).post("/api/ask", json=ASK)

    assert response.status_code == 200
    assert response.json()["status"] == "declined"
    assert response.json()["passages"] == []
    (entry,) = audit.entries
    assert entry.status == "declined"
    assert entry.cited == ()


def test_an_answer_that_cannot_be_built_is_a_500_with_one_error_audit_entry() -> None:
    audit = FakeJournal()
    answer = make_answer(
        segments=[Segment("distinctive-answer-text. ", (7,))], passages=[make_passage(0)]
    )

    response = audited_client(answer, audit).post("/api/ask", json=ASK)

    assert response.status_code == 500
    assert "distinctive-answer-text" not in response.text
    (entry,) = audit.entries
    assert entry.status == "error"
    assert entry.answer_text is None


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (AnswerError("cut off"), 502),
        (psycopg.OperationalError("down"), 503),
        (anthropic.APIConnectionError(request=None), 503),
        (TypeError("unsupported operand"), 500),
    ],
    ids=["incomplete", "database", "model", "unknown"],
)
def test_a_failed_answer_is_recorded_as_an_error_with_the_class_name(
    error: Exception, code: int
) -> None:
    audit = FakeJournal()

    response = audited_client(error, audit).post("/api/ask", json=ASK)

    assert response.status_code == code
    (entry,) = audit.entries
    assert entry.status == "error"
    assert entry.error == type(error).__name__
    assert entry.answer_text is None
    assert entry.question == "may a visitor stay?"


def test_when_the_audit_row_cannot_be_written_the_answer_is_not_shown(
    capsys: pytest.CaptureFixture[str],
) -> None:
    answer = make_answer(
        segments=[Segment("The secret answer text.", (0,))], passages=[make_passage(0)]
    )
    audit = FakeJournal(psycopg.OperationalError("audit database down for may a visitor stay?"))

    response = audited_client(answer, audit).post("/api/ask", json=ASK)

    assert response.status_code == 503
    assert response.json() == {"detail": AUDIT_FAILED}
    assert "secret answer text" not in response.text
    out = capsys.readouterr().out
    failed = [json.loads(line) for line in out.splitlines() if "audit_write_failed" in line]
    assert [f["error"] for f in failed] == ["OperationalError"]
    assert "may a visitor stay?" not in out


def test_a_failed_answer_whose_audit_row_also_fails_is_the_audit_503() -> None:
    audit = FakeJournal(psycopg.OperationalError("down"))

    response = audited_client(AnswerError("cut off"), audit).post("/api/ask", json=ASK)

    assert response.status_code == 503
    assert response.json() == {"detail": AUDIT_FAILED}


def test_a_request_without_a_token_leaves_no_audit_entry() -> None:
    audit = FakeJournal()
    client = TestClient(create_app(Recorder(make_answer()), audit))

    assert client.post("/api/ask", json=ASK).status_code == 401
    assert (
        client.post("/api/ask", json=ASK, headers={"Authorization": "Bearer nope"}).status_code
        == 401
    )
    assert audit.entries == []


def test_an_invalid_question_leaves_no_audit_entry() -> None:
    audit = FakeJournal()

    response = audited_client(make_answer(), audit).post("/api/ask", json={"question": ""})

    assert response.status_code == 422
    assert audit.entries == []


def test_logs_never_hold_the_question_or_the_answer(capsys: pytest.CaptureFixture[str]) -> None:
    question = "may a distinctive-question-text visitor stay?"
    answer = make_answer(
        segments=[Segment("A distinctive-answer-text sentence.", (0,))], passages=[make_passage(0)]
    )
    audit = FakeJournal()
    client = audited_client(answer, audit)

    client.post("/api/ask", json={"question": question})
    audit.fail_with = psycopg.OperationalError(question)
    client.post("/api/ask", json={"question": question})

    out = capsys.readouterr()
    assert out.out.strip()  # the request lines were logged, so the check is not vacuous
    token = TOKENS["manager"]
    for text in (out.out, out.err):
        assert "distinctive-question-text" not in text
        assert "distinctive-answer-text" not in text
        assert token not in text
        assert hash_token(token) not in text
    assert len(audit.entries) == 1


def test_readyz_is_503_when_the_audit_table_is_missing(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn.execute("alter table audit_log rename to audit_log_gone")  # rolled back by the fixture

    @contextmanager
    def the_test_connection(seconds: float) -> Iterator[psycopg.Connection]:
        yield conn

    monkeypatch.setattr("policyqa.api.connect", the_test_connection)
    client, _ = client_for(make_answer())

    response = client.get("/readyz")

    assert response.status_code == 503
    assert "Traceback" not in response.text


# ---- limits, and the row a question gets before it is asked ----


def test_a_question_has_its_audit_row_before_the_model_is_asked() -> None:
    journal = FakeJournal()
    taken_by_then = []

    def answerer(question: str, user: User) -> Answer:
        taken_by_then.extend(journal.taken)
        return make_answer()

    client = TestClient(create_app(answerer, journal), headers=bearer("clinical"))
    assert client.post("/api/ask", json=ASK).status_code == 200
    assert taken_by_then == [("clinical-user", "may a visitor stay?")]


def test_a_question_over_a_limit_gets_a_429_and_nothing_is_asked_or_recorded() -> None:
    journal = FakeJournal(refuse_with=TooManyQuestions("You have reached the limit.", 126))
    answerer = Recorder(make_answer())
    client = TestClient(create_app(answerer, journal), headers=bearer("clinical"))

    response = client.post("/api/ask", json=ASK)

    assert response.status_code == 429
    assert response.headers["retry-after"] == "126"
    assert response.json() == {"detail": "You have reached the limit."}
    assert answerer.questions == [] and journal.entries == []


@pytest.mark.parametrize(
    "error",
    [
        psycopg.OperationalError("connection to secret-host failed"),
        psycopg.errors.ReadOnlySqlTransaction("cannot execute INSERT"),
    ],
    ids=["down", "read-only"],
)
def test_a_question_that_cannot_be_recorded_is_never_asked(error: Exception) -> None:
    """Otherwise the model is paid for answers nobody sees, and no limit counts them."""
    answerer = Recorder(make_answer())
    client = TestClient(
        create_app(answerer, FakeJournal(refuse_with=error)), headers=bearer("clinical")
    )

    response = client.post("/api/ask", json=ASK)

    assert (response.status_code, response.json()) == (503, LIBRARY_DOWN)
    assert answerer.questions == []


@pytest.mark.parametrize("text", ["may a visitor\u0000 stay?", "\ud800 stay?"], ids=["nul", "half"])
def test_text_the_database_cannot_hold_is_an_invalid_question(text: str) -> None:
    answerer = Recorder(make_answer())
    client = TestClient(create_app(answerer), headers=bearer("clinical"))

    response = client.post(
        "/api/ask",
        content=json.dumps({"question": text}),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert answerer.questions == []


def test_the_limits_come_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    given = []
    monkeypatch.setattr(
        "policyqa.api.DatabaseJournal", lambda limits: given.append(limits) or FakeJournal()
    )
    monkeypatch.setenv("QUESTIONS_PER_PERSON_DAY", "4")
    monkeypatch.setenv("QUESTIONS_PER_DAY", "9")
    get_settings.cache_clear()

    create_app(Recorder(make_answer()))

    assert given == [Limits(per_person=4, per_day=9)]


@pytest.mark.parametrize("name", ["QUESTIONS_PER_PERSON_DAY", "QUESTIONS_PER_DAY"])
def test_a_negative_limit_stops_startup(monkeypatch, name):
    monkeypatch.setenv(name, "-1")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match=name.lower()):
        create_app(Recorder(make_answer()))


def test_the_container_gets_every_setting_of_the_env_file() -> None:
    """Compose hands over only what it names; a setting left out would silently be the default."""
    compose = yaml.safe_load((Path(__file__).parent.parent / "compose.yaml").read_text())
    environment = compose["services"]["app"]["environment"]
    handed_over = {name for name, value in environment.items() if value is None}
    of_the_image = {"DATABASE_URL", "MANIFEST_PATH", "DATA_DIR", "EMBEDDING_CACHE_DIR"}
    assert handed_over == {name.upper() for name in Settings.model_fields} - of_the_image


def test_the_real_journal_commits_the_row_and_then_its_outcome(conn: psycopg.Connection) -> None:
    """It commits, so this test deletes the one row it made."""
    user = User(f"test-{uuid4().hex}", "clinical")
    journal = DatabaseJournal(Limits(per_person=1, per_day=0))
    # `conn` is a different connection, so it sees only what is committed.
    seen = "select status, error from audit_log where user_id = %s"
    try:
        row_id = journal.take(user, "q?")
        assert conn.execute(seen, (user.id,)).fetchall() == [("error", "Unfinished")]
        journal.finish(row_id, entry_for_answer(user, "q?", make_answer(), 1))
        assert conn.execute(seen, (user.id,)).fetchall() == [("answered", None)]
        with pytest.raises(TooManyQuestions):
            journal.take(user, "and another?")
    finally:
        with connect() as cleanup:
            cleanup.execute("delete from audit_log where user_id = %s", (user.id,))


def test_the_page_and_the_checks_answer_while_questions_wait_for_the_model(monkeypatch) -> None:
    """Every question holds a thread until the model has answered, and the page needs one too."""
    give_up, finished, waiting = time.monotonic() + 5, threading.Event(), []

    def answerer(question: str, user: User) -> Answer:
        waiting.append(question)
        finished.wait(max(0, give_up - time.monotonic()))
        return make_answer()

    database = SimpleNamespace(execute=lambda sql: None)
    monkeypatch.setattr("policyqa.api.connect", lambda seconds: nullcontext(database))
    app = create_app(answerer, FakeJournal())

    async def scenario() -> None:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="http://test",
                headers=bearer("manager"),
            ) as client,
            anyio.create_task_group() as questions,
        ):
            for _ in range(QUESTION_THREADS + 5):
                questions.start_soon(partial(client.post, "/api/ask", json={"question": "q?"}))
            try:
                with anyio.fail_after(3):
                    assert QUESTION_THREADS >= 20  # many may ask at once, for ten seconds each
                    while len(waiting) < QUESTION_THREADS:
                        await anyio.sleep(0.01)
                    for path in ("/", "/healthz", "/readyz"):
                        assert (await client.get(path)).status_code == 200
            finally:
                finished.set()

    anyio.run(scenario)


def test_the_library_is_not_locked_while_the_model_writes(conn, monkeypatch) -> None:
    """A schema update would wait for the answer, and every other question for the update."""

    def fake_answer(searching, *_) -> Answer:
        searching.execute("select 1 from chunks limit 1")
        conn.execute("lock table chunks in access exclusive mode nowait")
        return make_answer()

    monkeypatch.setattr("policyqa.api.build_deps", lambda: None)
    monkeypatch.setattr("policyqa.api.get_client", lambda: None)
    monkeypatch.setattr("policyqa.api.answer_question", fake_answer)

    assert _real_answerer()("q?", User("amira", "clinical")).status == "answered"


def test_every_step_in_the_database_has_a_time_limit(monkeypatch) -> None:
    """One without it could hold a thread for as long as the database is silent."""
    given = []

    def refuse(seconds: float = 0, **_) -> None:
        given.append(seconds)
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr("policyqa.api.connect", refuse)
    monkeypatch.setattr("policyqa.api.build_deps", lambda: None)
    user, journal = User("amira", "clinical"), DatabaseJournal(Limits(0, 0))
    steps = [
        lambda: journal.take(user, "q?"),
        lambda: journal.finish(1, entry_for_answer(user, "q?", make_answer(), 1)),
        lambda: _real_answerer()("q?", user),
    ]
    for step in steps:
        with pytest.raises(psycopg.OperationalError):
            step()
    client_for(make_answer())[0].get("/readyz")

    assert given == [SERVICE_STATEMENT_SECONDS] * 4
    # A turn that is stuck has to end before the ones waiting for it give up.
    assert STUCK_SECONDS < SERVICE_STATEMENT_SECONDS <= 30
