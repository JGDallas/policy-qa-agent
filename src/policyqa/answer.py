"""Answer a staff question from the policy library, with every claim tied to a passage.

Usage:
    make ask q="Can a family member stay after visiting hours?"
    uv run python -m policyqa.answer "Can a family member stay after hours?" --json
    uv run python -m policyqa.answer "Can a family member stay after hours?" --show-queries

    from policyqa.answer import answer_question
    answer = answer_question(conn, deps, get_client(), "Can a family member stay after hours?")

The retrieved passages go to Claude as `search_result` blocks, one per policy, with citations
switched on, so the reply comes back as text blocks that name the passages they rest on. A
reply with no citation at all is never shown as an answer: it is treated as "not found",
because a confident sentence the policies do not support is the failure this service exists to
avoid.
"""

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

import anthropic
import psycopg

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.ingest.embed import get_embedder
from policyqa.llm import get_client
from policyqa.logs import configure_logging, get_logger
from policyqa.retrieval.rerank import get_reranker
from policyqa.retrieval.retrieve import RetrievalDeps, Rewriter, retrieve
from policyqa.retrieval.rewrite import claude_rewriter
from policyqa.retrieval.search import Passage

log = get_logger(__name__)

NOT_FOUND_TEXT = "I can't find that in the policies."
DECLINED_TEXT = "This question could not be answered. Try rewording it."
# After the title of a policy of which the model gets only some passages.
EXCERPTS = "(excerpts)"

_PROMPT_TEMPLATE = """\
You answer questions from staff at a medical clinic about the clinic's policies and the
federal rules it follows. The user message contains passages retrieved from the policy
library, followed by the question.

Answer only from those passages. Staff act on these answers, and a confident answer the
policy does not support is worse than no answer, so state only what a passage says and let
every factual sentence rest on a passage you can cite. Do not fill gaps from general
knowledge, even when you are sure of the general rule.

If the passages do not answer the question, reply with exactly this sentence and nothing
else: {not_found}
A passage about a related matter does not answer the question. If the passages do not state
the answer to what was asked, send that sentence alone and do not describe what they cover
instead.

A title that ends in "{excerpts}" marks a policy of which you have only some passages. What they
leave out may stand elsewhere in it, so never write that such a policy, or its passage, does not
give something. If staff need that detail, tell them to open the policy, and name it. Do not
repeat the mark.

The passages can come from different organisations' policies and may disagree. When they
do, say which document says what instead of merging them.

Write for someone at a front desk or a nursing station: lead with the answer in a sentence
or two, then any condition or exception that changes what they should do. The application
shows your reply exactly as typed, with no formatting applied, so write plain sentences with
no Markdown: no asterisks for bold, no bullet or numbered lists, no headings. No preamble,
and no list of sources at the end; the application shows the citations.
"""
# Built from the constants, so the sentence the model is told to send is the one we compare to, and
# the mark it is told about is the one it gets.
SYSTEM_PROMPT = _PROMPT_TEMPLATE.format(not_found=NOT_FOUND_TEXT, excerpts=EXCERPTS)

# The request asks for server-side fallback so a policy refusal is retried on another model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
CITATION_TYPE = "search_result_location"


class AnswerError(Exception):
    """The model's reply cannot be turned into an answer (cut off, or cites a missing passage).

    When the reply was received, `model` and the token counts say what it cost, so an eval can
    count the spend of an attempt that produced no answer.
    """

    def __init__(
        self, message: str, model: str = "", input_tokens: int = 0, output_tokens: int = 0
    ) -> None:
        super().__init__(message)
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


@dataclass(frozen=True)
class Segment:
    """A run of answer text. `passages` index into Answer.passages, in first-cited order."""

    text: str
    passages: tuple[int, ...]


@dataclass(frozen=True)
class Answer:
    status: Literal["answered", "not_found", "declined"]
    segments: tuple[Segment, ...]
    passages: tuple[Passage, ...]  # everything sent, so a segment's indexes point into this
    model: str
    input_tokens: int
    output_tokens: int


def _by_policy(passages: Sequence[Passage]) -> list[list[int]]:
    """Positions in `passages`, one list per policy: the policy with the best passage first, and
    inside a policy the order of its own text (chunk ids rise through a document).
    """
    groups: dict[str, list[int]] = {}
    for index, p in enumerate(passages):
        groups.setdefault(p.document_id, []).append(index)
    return [sorted(group, key=lambda i: passages[i].chunk_id) for group in groups.values()]


def _title(passage: Passage, sent: int) -> str:
    """The title of a policy, with a mark if fewer of its passages are sent than it has."""
    is_part = sent < passage.document_passages
    return f"{passage.title} {EXCERPTS}" if is_part else passage.title


def build_content(question: str, passages: Sequence[Passage]) -> list[dict]:
    """The user message: one search result per policy, then the bare question.

    Each passage is a block of its own inside its policy's result, because a block is the smallest
    thing a citation can name. One result per passage would cost about 230 tokens more for each
    (title, link and markup), and would hide which passages belong together.
    """
    blocks: list[dict] = [
        {
            "type": "search_result",
            "source": passages[group[0]].source_url,
            "title": _title(passages[group[0]], len(group)),
            "content": [
                {"type": "text", "text": f"Section: {passages[i].section_path}\n{passages[i].text}"}
                for i in group
            ],
            "citations": {"enabled": True},
        }
        for group in _by_policy(passages)
    ]
    blocks.append({"type": "text", "text": question})
    return blocks


def _cited_indexes(block: Any, sent: list[list[int]]) -> tuple[int, ...]:
    """Passage indexes a text block cites, first-cited order, no repeats.

    A citation names a search result and a run of blocks in it; `sent` is what `_by_policy` gave.
    """
    indexes: list[int] = []
    for citation in block.citations or []:
        if citation.type != CITATION_TYPE:
            continue
        result, start = citation.search_result_index, citation.start_block_index
        end = citation.end_block_index
        if not 0 <= result < len(sent) or not 0 <= start < end <= len(sent[result]):
            raise AnswerError("The model cited a passage that was not sent to it.")
        indexes.extend(i for i in sent[result][start:end] if i not in indexes)
    return tuple(indexes)


def cited_indexes(answer: Answer) -> list[int]:
    """Indexes into answer.passages of the passages an answered reply cites, first-cited order.

    Anything that is not an answer cites nothing.
    """
    cited: list[int] = []
    if answer.status == "answered":
        for segment in answer.segments:
            cited.extend(i for i in segment.passages if i not in cited)
    return cited


def _fixed_answer(
    status: Literal["not_found", "declined"], text: str, passages: Sequence[Passage], message: Any
) -> Answer:
    """An answer that is a single stock sentence, keeping the call's model and token counts."""
    return Answer(
        status,
        (Segment(text, ()),),
        tuple(passages),
        message.model,
        message.usage.input_tokens,
        message.usage.output_tokens,
    )


def _paid_error(text: str, message: Any) -> AnswerError:
    """An AnswerError that carries the model and tokens of the reply it rejects."""
    usage = message.usage
    return AnswerError(text, message.model, usage.input_tokens, usage.output_tokens)


def parse_message(message: Any, passages: Sequence[Passage]) -> Answer:
    """Turn the model's reply into an Answer, showing anything uncited as a refusal.

    Text is kept verbatim because the segments are joined back together for display.
    """
    if message.stop_reason == "refusal":
        return _fixed_answer("declined", DECLINED_TEXT, passages, message)
    if message.stop_reason != "end_turn":
        raise _paid_error(
            f"The answer was not finished (stop reason: {message.stop_reason}).", message
        )
    sent = _by_policy(passages)
    try:
        segments = [
            Segment(block.text, _cited_indexes(block, sent))
            for block in message.content
            if block.type == "text" and block.text != ""
        ]
    except AnswerError as error:
        raise _paid_error(str(error), message) from error
    if not any(segment.passages for segment in segments):
        return _fixed_answer("not_found", NOT_FOUND_TEXT, passages, message)
    return Answer(
        "answered",
        tuple(segments),
        tuple(passages),
        message.model,
        message.usage.input_tokens,
        message.usage.output_tokens,
    )


def answer_question(
    conn: psycopg.Connection,
    deps: RetrievalDeps,
    client: anthropic.Anthropic,
    question: str,
    audiences: Sequence[str] = ("all",),
) -> Answer:
    """Retrieve passages, ask the model once, and return a cited answer or a refusal.

    Anthropic errors are not caught here: the caller decides what each one means for a user.
    """
    if not question.strip():
        raise ValueError("The question is empty.")
    settings = get_settings()
    start = time.perf_counter()
    passages = retrieve(
        conn,
        deps,
        question,
        settings.retrieval_mode,
        settings.context_passages,
        audiences,
        settings.retrieval_candidates,
        follow=settings.follow_passages,
        whole_policies=settings.whole_policies,
    )
    if passages:
        message = client.beta.messages.create(
            model=settings.answer_model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_content(question, passages)}],
            output_config={"effort": settings.answer_effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
        answer = parse_message(message, passages)
        _log_discarded_text(message, answer)
    else:
        answer = Answer("not_found", (Segment(NOT_FOUND_TEXT, ()),), (), "", 0, 0)
    log.info(
        "answered question",
        extra={
            "status": answer.status,
            "mode": settings.retrieval_mode,
            "model": answer.model,
            "passages": len(passages),
            "cited": len({i for s in answer.segments for i in s.passages}),
            "input_tokens": answer.input_tokens,
            "output_tokens": answer.output_tokens,
            "ms": round((time.perf_counter() - start) * 1000),
        },
    )
    return answer


def _log_discarded_text(message: Any, answer: Answer) -> None:
    """Record that uncited text was replaced by a refusal, by length only.

    The model saying "not found" itself is the expected path, not a discard.
    """
    if answer.status != "not_found":
        return
    text = "".join(b.text for b in message.content if b.type == "text")
    if text.strip() and text.strip() != NOT_FOUND_TEXT:
        log.warning("uncited_answer_discarded", extra={"chars": len(text)})


def answer_to_dict(answer: Answer) -> dict:
    """The answer as plain data for JSON. Scores and chunk ids are retrieval detail, so left out."""
    return {
        "status": answer.status,
        "segments": [asdict(s) for s in answer.segments],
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
            for p in answer.passages
        ],
        "model": answer.model,
        "input_tokens": answer.input_tokens,
        "output_tokens": answer.output_tokens,
    }


def print_answer(answer: Answer) -> None:
    """What a person reads: status, the answer text, then the passages it cites."""
    print(f"status: {answer.status}")
    print("".join(segment.text for segment in answer.segments))
    cited = sorted({i for segment in answer.segments for i in segment.passages})
    for number, index in enumerate(cited, start=1):
        p = answer.passages[index]
        page = f", page {p.page}" if p.page is not None else ""
        print(f"{number}. {p.title} | {p.section_path}{page}\n   {p.source_url}")


def build_deps() -> RetrievalDeps:
    """The embedder always; the rewriter and re-ranker only when the mode names them."""
    settings = get_settings()
    stages = settings.retrieval_mode.split("+")
    reranker = get_reranker() if "rerank" in stages else None
    rewriter = None
    if "rewrite" in stages:
        rewriter = claude_rewriter(get_client(), settings.rewrite_model)
    return RetrievalDeps(get_embedder(), reranker, rewriter)


def _recording(rewriter: Rewriter, seen: list[str]) -> Rewriter:
    """Wrap a rewriter so every rewrite it returns is also appended to `seen`."""

    def rewrite(question: str) -> str:
        text = rewriter(question)
        seen.append(text)
        return text

    return rewrite


def _rewrite_shown(question: str, rewrites: list[str], rewriting: bool) -> str:
    """The rewrite as text for the operator, or why there is none to show."""
    if not rewriting:
        return f"(off: mode {get_settings().retrieval_mode!r} has no rewrite stage)"
    if not rewrites or rewrites[-1] == question:
        return "(unchanged: the rewrite failed or returned the question as it was)"
    return rewrites[-1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Answer a question from the policy library.")
    parser.add_argument("question")
    parser.add_argument("--json", action="store_true", help="print the answer as one JSON line")
    parser.add_argument(
        "--show-queries",
        action="store_true",
        help="also print the question and the rewrite it was searched with",
    )
    args = parser.parse_args(argv)
    configure_logging(get_settings().log_level, sys.stderr)
    # Printed for the operator who typed the question, never logged: both are staff text.
    rewrites: list[str] = []
    try:
        deps = build_deps()
        rewriting = deps.rewriter is not None
        if deps.rewriter is not None:
            deps = replace(deps, rewriter=_recording(deps.rewriter, rewrites))
        with connect() as conn:
            answer = answer_question(conn, deps, get_client(), args.question)
    except anthropic.APIError as error:
        print(f"The model service failed ({type(error).__name__}). Try again in a moment.")
        return 1
    except (AnswerError, ValueError) as error:
        print(f"The answer could not be used: {error}")
        return 1
    rewrite = _rewrite_shown(args.question, rewrites, rewriting)
    if args.json:
        data = answer_to_dict(answer)
        if args.show_queries:
            data["queries"] = {"question": args.question, "rewrite": rewrite}
        print(json.dumps(data))
    else:
        if args.show_queries:
            print(f"question: {args.question}\nrewrite:  {rewrite}")
        print_answer(answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
