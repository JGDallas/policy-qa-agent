"""The HTTP service: one question endpoint, health checks, and the chat page.

Usage:
    make serve                       # http://127.0.0.1:8000, reloads on code changes
    docker compose --profile app up app

    curl -s localhost:8000/api/ask -H 'content-type: application/json' \
         -H "Authorization: Bearer $TOKEN" \
         -d '{"question": "Can a family member stay after visiting hours?"}'

Every question needs an access token (see policyqa.access) and spends model credit, so there is a
limit per person and per day (policyqa.limits). The service also listens on this machine only (see
compose.yaml).
"""

import time
import traceback
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Annotated, Protocol

import anthropic
import anyio
import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, StringConstraints, ValidationError

from policyqa.access import User, parse_access_tokens, user_for_header
from policyqa.answer import Answer, AnswerError, answer_question, build_deps, cited_indexes
from policyqa.audit import AuditEntry, elapsed_ms, entry_for_answer, entry_for_error, finish
from policyqa.config import get_settings
from policyqa.db import SERVICE_STATEMENT_SECONDS, connect
from policyqa.limits import Limits, TooManyQuestions, take_place
from policyqa.llm import MISSING_CREDENTIALS_TEXT, get_client
from policyqa.logs import configure_logging, get_logger

log = get_logger(__name__)

MAX_QUESTION_CHARS = 500
# Room for the longest question with every character escaped (12 bytes each), and little more.
MAX_BODY_BYTES = 16_384
# How many questions are worked on at once. Their threads are counted on their own, so the page and
# the checks, which need one too, never wait for the model.
QUESTION_THREADS = 40
INDEX_PAGE = Path(__file__).parent / "static" / "index.html"

MODEL_UNAVAILABLE = "The answer service is unavailable. Try again shortly."
LIBRARY_UNAVAILABLE = "The policy library is unavailable. Try again shortly."
AUDIT_FAILED = "The answer could not be recorded, so it is not shown. Try again later."
ANSWER_INCOMPLETE = "The answer could not be completed. Try again."
SIGN_IN = "Sign in with your access token."
BAD_QUESTION = f"Ask a question of 1 to {MAX_QUESTION_CHARS} characters."
TOO_LARGE = "That request is too large."
UNEXPECTED = "Something went wrong. Try again."

Answerer = Callable[[str, User], Answer]


class Journal(Protocol):
    """Where a question gets its place and row before it is asked, and its outcome afterwards."""

    def take(self, user: User, question: str) -> int:
        """The id of the question's row. Raises TooManyQuestions when a limit is reached."""

    def finish(self, row_id: int, entry: AuditEntry) -> None: ...


class DatabaseJournal:
    """The audit log. Each step has a connection of its own and is committed at once."""

    def __init__(self, limits: Limits) -> None:
        self._limits = limits

    def take(self, user: User, question: str) -> int:
        with connect(SERVICE_STATEMENT_SECONDS) as conn:
            return take_place(conn, user, question, self._limits)

    def finish(self, row_id: int, entry: AuditEntry) -> None:
        with connect(SERVICE_STATEMENT_SECONDS) as conn:
            finish(conn, row_id, entry)


class AskRequest(BaseModel):
    # Stripped first, then length-checked, so whitespace alone is empty and padding is free. The
    # pattern keeps out the one character a Postgres text column cannot hold.
    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_QUESTION_CHARS,
            pattern=r"^[^\x00]*$",
        ),
    ]


def answer_to_response(answer: Answer) -> dict:
    """The JSON the page needs: only the passages the answer cites, renumbered from zero.

    `answer.passages` is everything sent to the model, so the indexes in each segment are
    remapped to the shorter list. Anything that is not an answer shows no sources at all.
    """
    cited = cited_indexes(answer)
    new_index = {old: new for new, old in enumerate(cited)}
    return {
        "status": answer.status,
        "segments": [
            {"text": s.text, "passages": [new_index[i] for i in s.passages if i in new_index]}
            for s in answer.segments
        ],
        "passages": [
            {
                "document_id": p.document_id,
                "title": p.title,
                "publisher": p.publisher,
                "section_path": p.section_path,
                "page": p.page,
                "source_url": p.source_url,
                "text": p.text,
            }
            for p in (answer.passages[i] for i in cited)
        ],
    }


def _recognised(error: Exception) -> Exception:
    """The error itself, or a CredentialsError for the TypeError the SDK raises without a key."""
    if isinstance(error, TypeError) and MISSING_CREDENTIALS_TEXT in str(error):
        return anthropic.CredentialsError("no API key")
    return error


def _real_answerer() -> Answerer:
    """Build the embedder and other retrieval parts once; open a database connection per call."""
    deps = build_deps()

    def answerer(question: str, user: User) -> Answer:
        # The connection stays open while the model writes. In a transaction it would keep the
        # tables locked, and a schema update waiting for them would hold up every other question.
        with connect(SERVICE_STATEMENT_SECONDS, autocommit=True) as conn:
            return answer_question(conn, deps, get_client(), question, user.audiences)

    return answerer


async def read_body(request: Request) -> bytes:
    """The request body, given up on with a 413 as soon as it passes the cap."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, TOO_LARGE)
    return body


def raised_at(error: Exception) -> list[str]:
    """The call path to where an error was raised, outermost first, as "file.py:12 in name"."""
    frames = traceback.extract_tb(error.__traceback__)
    return [f"{Path(f.filename).name}:{f.lineno} in {f.name}" for f in frames]


async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """One log line per request. The path only, never the body, so no question is logged.

    An error nothing else handled stops here with its class and the lines it came through. Left
    to the server, its full traceback would be printed, and an error's own text can quote the
    question.
    """
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as error:
        log.error(
            "unhandled_error", extra={"error": type(error).__name__, "where": raised_at(error)}
        )
        response = JSONResponse({"detail": UNEXPECTED}, status_code=500)
    log.info(
        "request",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "ms": round((time.perf_counter() - start) * 1000),
        },
    )
    return response


def _record(finish_row: Callable[[AuditEntry], None], entry: AuditEntry) -> None:
    """Write the outcome. If that fails nothing is shown, so no answer goes out unlogged."""
    try:
        finish_row(entry)
    except Exception as error:
        log.error("audit_write_failed", extra={"error": type(error).__name__})
        raise HTTPException(503, AUDIT_FAILED) from error


def answer_or_http_error(
    answer_for: Answerer, question: str, user: User, finish_row: Callable[[AuditEntry], None]
) -> dict:
    """Answer the question and record it, turning each known failure into the HTTP error a
    person should see.

    Every outcome is written to the question's audit row, a failed answer included. If that cannot
    be done the answer is dropped. Unknown errors are recorded, then re-raised so `log_request`
    turns a real bug into a 500 and a log line.
    """
    start = time.perf_counter()
    try:
        answer = answer_for(question, user)
    except Exception as raised:
        error = _recognised(raised)
        _record(finish_row, entry_for_error(user, question, error, elapsed_ms(start)))
        if isinstance(error, psycopg.OperationalError):
            log.warning("database unavailable", extra={"error": type(error).__name__})
            raise HTTPException(503, LIBRARY_UNAVAILABLE) from error
        if isinstance(error, AnswerError):
            log.warning("answer not usable", extra={"error": type(error).__name__})
            raise HTTPException(502, ANSWER_INCOMPLETE) from error
        if not isinstance(error, anthropic.APIError | anthropic.CredentialsError):
            raise
        log.warning("model unavailable", extra={"error": type(error).__name__})
        raise HTTPException(503, MODEL_UNAVAILABLE) from error
    try:
        response = {**answer_to_response(answer), "role": user.role}
        entry = entry_for_answer(user, question, answer, elapsed_ms(start))
    except Exception as error:
        _record(finish_row, entry_for_error(user, question, error, elapsed_ms(start)))
        raise
    _record(finish_row, entry)
    return response


def take_or_http_error(journal: Journal, user: User, question: str) -> int:
    """The id of the question's audit row, or a 429 if the person or the service has had its day.

    A question that is turned away is not asked and leaves no audit row, only a log line. The same
    goes for one that cannot be recorded.
    """
    try:
        return journal.take(user, question)
    except TooManyQuestions as error:
        log.warning("question_limited", extra={"seconds": error.seconds})
        raise HTTPException(429, str(error), headers={"Retry-After": str(error.seconds)}) from error
    except psycopg.Error as error:
        log.warning("database unavailable", extra={"error": type(error).__name__})
        raise HTTPException(503, LIBRARY_UNAVAILABLE) from error


def create_app(answerer: Answerer | None = None, journal: Journal | None = None) -> FastAPI:
    """Build the app. Tests pass a fake answerer and journal; the server passes nothing and gets
    the real ones.

    A missing API key does not stop startup: the page and health checks still work, and a
    question gets the "answer service unavailable" message instead.
    """
    settings = get_settings()
    configure_logging(settings.log_level)
    users = parse_access_tokens(settings.access_tokens)  # a bad setting stops startup here
    if not users:
        log.warning("no_access_tokens")
    answer_for = answerer if answerer is not None else _real_answerer()
    if journal is None:
        limits = Limits(settings.questions_per_person_day, settings.questions_per_day)
        journal = DatabaseJournal(limits)
    question_threads = anyio.CapacityLimiter(QUESTION_THREADS)
    app = FastAPI(title="Policy Q&A", docs_url=None, redoc_url=None)
    app.middleware("http")(log_request)

    @app.post("/api/ask")
    async def ask(request: Request) -> dict:
        # The token is checked before the body is read, so a stranger learns nothing from it.
        user = user_for_header(request.headers.get("authorization"), users)
        if user is None:
            raise HTTPException(401, SIGN_IN, headers={"WWW-Authenticate": "Bearer"})
        try:
            body = AskRequest.model_validate_json(await read_body(request))
        except ValidationError as error:
            raise HTTPException(422, BAD_QUESTION) from error

        def take_and_answer() -> dict:
            row_id = take_or_http_error(journal, user, body.question)
            finish_row = partial(journal.finish, row_id)
            return answer_or_http_error(answer_for, body.question, user, finish_row)

        return await anyio.to_thread.run_sync(take_and_answer, limiter=question_threads)

    @app.get("/healthz")
    async def healthz() -> dict:
        """Is the process up. Never touches the database, so an outage there cannot restart it."""
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict:
        """Can the service reach its database and the audit table it must write to."""
        try:
            with connect(SERVICE_STATEMENT_SECONDS) as conn:
                conn.execute("select 1")
                conn.execute("select 1 from audit_log limit 1")
        except psycopg.Error as error:
            log.warning("database not ready", extra={"error": type(error).__name__})
            raise HTTPException(503, LIBRARY_UNAVAILABLE) from error
        return {"status": "ready"}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(INDEX_PAGE, media_type="text/html")

    return app
