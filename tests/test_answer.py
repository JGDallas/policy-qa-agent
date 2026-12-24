import json
import logging
from dataclasses import replace
from types import SimpleNamespace

import anthropic
import pytest
from conftest import FakeEmbedder

from policyqa import answer as answer_module
from policyqa.answer import (
    DECLINED_TEXT,
    EXCERPTS,
    NOT_FOUND_TEXT,
    SYSTEM_PROMPT,
    Answer,
    AnswerError,
    Segment,
    answer_question,
    build_content,
    main,
    parse_message,
)
from policyqa.config import get_settings
from policyqa.logs import configure_logging
from policyqa.retrieval.retrieve import RetrievalDeps
from policyqa.retrieval.search import Passage

QUESTION = "may a visitor stay after visiting hours"


def make_passage(n: int, doc: str | None = None) -> Passage:
    return Passage(
        chunk_id=n,
        document_id=doc or f"doc-{n}",
        title=f"Visitor Policy {n}",
        publisher="Example Clinic",
        source_url=f"https://example.test/doc-{n}",
        section_path=f"Section {n} > Hours",
        page=n if n % 2 else None,
        text=f"Synthetic policy text number {n}.",
        score=0.5,
    )


PASSAGES = [make_passage(0), make_passage(1), make_passage(2)]


def citation(
    index: int, type: str = "search_result_location", start: int = 0, end: int = 1
) -> SimpleNamespace:
    """Cites blocks `start` up to, but not including, `end` of one search result."""
    return SimpleNamespace(
        type=type, search_result_index=index, start_block_index=start, end_block_index=end
    )


def text_block(text: str, citations=None) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text, citations=citations)


def message(content, stop_reason="end_turn", model="the-real-model") -> SimpleNamespace:
    usage = SimpleNamespace(input_tokens=120, output_tokens=30)
    return SimpleNamespace(content=content, stop_reason=stop_reason, model=model, usage=usage)


class FakeClient:
    """Stands in for anthropic.Anthropic: records each request and replays a canned reply."""

    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.reply


def fake_retrieve(passages):
    calls: list[dict] = []

    def retrieve(conn, deps, question, mode, k, audiences, candidates, follow, whole_policies):
        calls.append(
            {
                "question": question,
                "mode": mode,
                "k": k,
                "audiences": audiences,
                "candidates": candidates,
                "follow": follow,
                "whole_policies": whole_policies,
            }
        )
        return list(passages)

    retrieve.calls = calls
    return retrieve


DEPS = RetrievalDeps(FakeEmbedder())


# Best first, as retrieval returns them: two policies, one of them with three passages.
MIXED = [make_passage(7, "a"), make_passage(3, "b"), make_passage(5, "a"), make_passage(9, "a")]


def test_build_content_has_one_search_result_per_policy_then_the_question():
    """The policy with the best passage comes first, and each policy reads in its own order."""
    content = build_content(QUESTION, MIXED)
    assert [block["type"] for block in content] == ["search_result", "search_result", "text"]
    first, second, question = content
    assert first == {
        "type": "search_result",
        "source": MIXED[2].source_url,
        "title": MIXED[2].title,
        "content": [
            {"type": "text", "text": f"Section: {p.section_path}\n{p.text}"}
            for p in (MIXED[2], MIXED[0], MIXED[3])
        ],
        "citations": {"enabled": True},
    }
    assert [b["text"] for b in second["content"]] == [
        "Section: Section 3 > Hours\nSynthetic policy text number 3."
    ]
    assert question == {"type": "text", "text": QUESTION}


def titles(passages: list[Passage]) -> list[str]:
    return [block["title"] for block in build_content(QUESTION, passages)[:-1]]


def test_the_title_says_if_only_some_passages_of_a_policy_are_sent():
    """Otherwise the model takes what is missing here for a gap in the policy itself."""
    three_of_four = [replace(p, document_passages=4) for p in MIXED if p.document_id == "a"]
    whole = replace(make_passage(3, "b"), document_passages=1)
    assert titles([*three_of_four, whole]) == [f"Visitor Policy 5 {EXCERPTS}", "Visitor Policy 3"]


def test_a_policy_sent_to_its_last_passage_is_not_marked():
    assert titles([replace(p, document_passages=3) for p in MIXED if p.document_id == "a"]) == [
        "Visitor Policy 5"
    ]


def test_the_model_is_told_what_the_mark_means():
    assert EXCERPTS in SYSTEM_PROMPT


def test_a_citation_names_the_passage_by_its_policy_and_its_place_in_it():
    """Segments point into the passages as retrieved, not as sent."""
    reply = message(
        [
            text_block("First.", [citation(0, start=1, end=2)]),
            text_block("Second.", [citation(1)]),
            text_block("Third.", [citation(0, start=0, end=3)]),
        ]
    )
    answer = parse_message(reply, MIXED)
    assert answer.passages == tuple(MIXED)
    assert [s.passages for s in answer.segments] == [(0,), (1,), (2, 0, 3)]


@pytest.mark.parametrize(("start", "end"), [(3, 4), (0, 4), (-1, 1), (1, 1)])
def test_a_citation_outside_the_policy_sent_raises(start, end):
    reply = message([text_block("Yes.", [citation(0, start=start, end=end)])])
    with pytest.raises(AnswerError):
        parse_message(reply, MIXED)


def test_parse_message_keeps_cited_and_uncited_text_as_segments():
    reply = message(
        [
            text_block("Visitors may stay until nine.", [citation(1)]),
            text_block(" However, ", None),
            text_block("a nurse may allow more.", [citation(2), citation(0)]),
        ]
    )
    answer = parse_message(reply, PASSAGES)
    assert answer.status == "answered"
    assert answer.segments == (
        Segment("Visitors may stay until nine.", (1,)),
        Segment(" However, ", ()),
        Segment("a nurse may allow more.", (2, 0)),
    )
    assert answer.passages == tuple(PASSAGES)
    assert answer.model == "the-real-model"
    assert (answer.input_tokens, answer.output_tokens) == (120, 30)


def test_a_block_citing_one_passage_twice_lists_it_once():
    reply = message([text_block("Yes.", [citation(1), citation(1), citation(0), citation(1)])])
    assert parse_message(reply, PASSAGES).segments == (Segment("Yes.", (1, 0)),)


def test_other_citation_types_do_not_count_and_other_blocks_are_skipped():
    reply = message(
        [
            SimpleNamespace(type="thinking", thinking="hmm"),
            text_block("Ungrounded.", [citation(0, type="char_location")]),
            text_block(""),
            text_block("Grounded.", [citation(2)]),
        ]
    )
    answer = parse_message(reply, PASSAGES)
    assert answer.segments == (Segment("Ungrounded.", ()), Segment("Grounded.", (2,)))


def test_text_with_no_citation_is_shown_as_not_found():
    reply = message([text_block("Visitors may stay as long as they like.", None)])
    answer = parse_message(reply, PASSAGES)
    assert answer.status == "not_found"
    assert answer.segments == (Segment(NOT_FOUND_TEXT, ()),)
    assert answer.model == "the-real-model"
    assert answer.input_tokens == 120


def test_only_other_citation_types_is_not_found():
    reply = message([text_block("Text.", [citation(0, type="char_location")])])
    assert parse_message(reply, PASSAGES).status == "not_found"


def test_the_model_replying_not_found_is_not_found():
    answer = parse_message(message([text_block(NOT_FOUND_TEXT)]), PASSAGES)
    assert answer.status == "not_found"
    assert answer.segments == (Segment(NOT_FOUND_TEXT, ()),)


def test_refusal_is_declined():
    answer = parse_message(message([], stop_reason="refusal"), PASSAGES)
    assert answer.status == "declined"
    assert answer.segments == (Segment(DECLINED_TEXT, ()),)
    assert answer.output_tokens == 30


@pytest.mark.parametrize("stop_reason", ["max_tokens", "pause_turn", "tool_use", None])
def test_any_other_stop_reason_raises(stop_reason):
    reply = message([text_block("Partial.", [citation(0)])], stop_reason=stop_reason)
    with pytest.raises(AnswerError):
        parse_message(reply, PASSAGES)


@pytest.mark.parametrize("index", [3, -1])
def test_citation_outside_the_passages_sent_raises(index):
    reply = message([text_block("Yes.", [citation(index)])])
    with pytest.raises(AnswerError):
        parse_message(reply, PASSAGES)


def test_answer_question_sends_one_request_with_the_configured_settings(monkeypatch):
    settings = get_settings()
    retrieve = fake_retrieve(PASSAGES)
    monkeypatch.setattr(answer_module, "retrieve", retrieve)
    client = FakeClient(message([text_block("Yes.", [citation(0)])]))

    answer = answer_question(object(), DEPS, client, QUESTION, audiences=("all", "staff"))

    assert answer.status == "answered"
    assert retrieve.calls == [
        {
            "question": QUESTION,
            "mode": settings.retrieval_mode,
            "k": settings.context_passages,
            "audiences": ("all", "staff"),
            "candidates": settings.retrieval_candidates,
            "follow": True,
            "whole_policies": 2,
        }
    ]
    assert len(client.calls) == 1
    request = client.calls[0]
    assert request["model"] == settings.answer_model
    assert request["max_tokens"] == 16000
    assert request["output_config"] == {"effort": settings.answer_effort}
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    assert request["fallbacks"] == "default"
    assert request["system"] == SYSTEM_PROMPT
    assert request["messages"] == [{"role": "user", "content": build_content(QUESTION, PASSAGES)}]
    for name in ("thinking", "temperature", "top_p", "top_k"):
        assert name not in request


def test_no_passages_means_not_found_and_no_api_call(monkeypatch):
    monkeypatch.setattr(answer_module, "retrieve", fake_retrieve([]))
    client = FakeClient(message([]))
    answer = answer_question(object(), DEPS, client, QUESTION)
    assert answer == Answer("not_found", (Segment(NOT_FOUND_TEXT, ()),), (), "", 0, 0)
    assert client.calls == []


@pytest.mark.parametrize("question", ["", "   \n\t"])
def test_blank_question_raises_before_any_retrieval(monkeypatch, question):
    retrieve = fake_retrieve(PASSAGES)
    monkeypatch.setattr(answer_module, "retrieve", retrieve)
    client = FakeClient(message([]))
    with pytest.raises(ValueError):
        answer_question(object(), DEPS, client, question)
    assert retrieve.calls == []
    assert client.calls == []


def test_api_errors_propagate_unchanged(monkeypatch):
    monkeypatch.setattr(answer_module, "retrieve", fake_retrieve(PASSAGES))
    error = anthropic.APIConnectionError(request=SimpleNamespace())
    with pytest.raises(anthropic.APIConnectionError) as raised:
        answer_question(object(), DEPS, FakeClient(error=error), QUESTION)
    assert raised.value is error


def test_the_log_line_has_counts_and_never_the_question_or_answer(monkeypatch, caplog):
    monkeypatch.setattr(answer_module, "retrieve", fake_retrieve(PASSAGES))
    reply = message([text_block("Secret answer words.", [citation(1), citation(1), citation(2)])])
    with caplog.at_level(logging.INFO, logger="policyqa.answer"):
        answer_question(object(), DEPS, FakeClient(reply), QUESTION)
    record = next(r for r in caplog.records if r.getMessage() == "answered question")
    assert record.status == "answered"
    assert record.mode == get_settings().retrieval_mode
    assert record.model == "the-real-model"
    assert (record.passages, record.cited) == (3, 2)
    assert (record.input_tokens, record.output_tokens) == (120, 30)
    assert record.ms >= 0
    assert "Secret answer" not in caplog.text
    assert QUESTION not in caplog.text


def test_discarded_uncited_text_is_logged_by_length_only(monkeypatch, caplog):
    monkeypatch.setattr(answer_module, "retrieve", fake_retrieve(PASSAGES))
    reply = message([text_block("Ungrounded claim.", None)])
    with caplog.at_level(logging.INFO, logger="policyqa.answer"):
        answer = answer_question(object(), DEPS, FakeClient(reply), QUESTION)
    assert answer.status == "not_found"
    record = next(r for r in caplog.records if r.getMessage() == "uncited_answer_discarded")
    assert record.chars == len("Ungrounded claim.")
    assert "Ungrounded" not in caplog.text


# --- the command line ---------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch):
    """Run main() with no database, model or API: every collaborator is replaced."""
    monkeypatch.setattr(answer_module, "connect", lambda: FakeConnection())
    monkeypatch.setattr(answer_module, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(answer_module, "get_client", lambda: object())
    monkeypatch.setattr(answer_module, "configure_logging", lambda level, stream=None: None)
    monkeypatch.setattr(answer_module, "get_reranker", lambda: pytest.fail("no reranker needed"))
    monkeypatch.setattr(answer_module, "claude_rewriter", lambda client, model: lambda q: q)


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def stub_answer(monkeypatch, result=None, error=None):
    def fake(conn, deps, client, question, audiences=("all",)):
        if error:
            raise error
        return result

    monkeypatch.setattr(answer_module, "answer_question", fake)


ANSWERED = Answer(
    "answered",
    (Segment("Visitors may stay.", (1,)), Segment(" Ask a nurse.", ())),
    tuple(PASSAGES),
    "the-real-model",
    120,
    30,
)


def test_cli_json_is_one_last_line_without_scores(cli, monkeypatch, capsys):
    stub_answer(monkeypatch, ANSWERED)
    assert main([QUESTION, "--json"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    data = json.loads(last)
    assert set(data) == {
        "status",
        "segments",
        "passages",
        "model",
        "input_tokens",
        "output_tokens",
    }
    assert data["segments"][0] == {"text": "Visitors may stay.", "passages": [1]}
    assert set(data["passages"][1]) == {
        "document_id",
        "title",
        "publisher",
        "section_path",
        "page",
        "source_url",
        "text",
    }


def test_cli_json_stdout_parses_whole_because_log_lines_go_to_stderr(cli, monkeypatch, capsys):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", root.handlers)  # put back after the real call below
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(answer_module, "configure_logging", configure_logging)

    def answer_and_log(conn, deps, client, question, audiences=("all",)):
        answer_module.log.info("answered question")
        return ANSWERED

    monkeypatch.setattr(answer_module, "answer_question", answer_and_log)
    assert main([QUESTION, "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["status"] == "answered"
    assert "answered question" in err


def test_cli_text_shows_status_answer_and_only_the_cited_passages(cli, monkeypatch, capsys):
    stub_answer(monkeypatch, ANSWERED)
    assert main([QUESTION]) == 0
    out = capsys.readouterr().out
    assert "answered" in out
    assert "Visitors may stay. Ask a nurse." in out
    assert "1. Visitor Policy 1 | Section 1 > Hours" in out
    assert "page 1" in out
    assert "https://example.test/doc-1" in out
    assert "Visitor Policy 0" not in out


def stub_answer_that_rewrites(monkeypatch):
    """Like the real pipeline, call the rewriter once so the CLI has a rewrite to show."""

    def fake(conn, deps, client, question, audiences=("all",)):
        if deps.rewriter is not None:
            deps.rewriter(question)
        return ANSWERED

    monkeypatch.setattr(answer_module, "answer_question", fake)


def test_cli_show_queries_prints_the_question_and_its_rewrite_first(cli, monkeypatch, capsys):
    monkeypatch.setattr(answer_module, "claude_rewriter", lambda client, model: lambda q: "formal")
    stub_answer_that_rewrites(monkeypatch)
    assert main([QUESTION, "--show-queries"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == [f"question: {QUESTION}", "rewrite:  formal", "status: answered"]


def test_cli_show_queries_says_when_the_rewrite_came_back_unchanged(cli, monkeypatch, capsys):
    stub_answer_that_rewrites(monkeypatch)  # the fixture's rewriter returns the question
    assert main([QUESTION, "--show-queries"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("rewrite:  (unchanged")
    assert lines[1].count(QUESTION) == 0


def test_cli_show_queries_says_when_the_mode_has_no_rewrite(cli, monkeypatch, capsys):
    settings = get_settings().model_copy(update={"retrieval_mode": "vector"})
    monkeypatch.setattr(answer_module, "get_settings", lambda: settings)
    stub_answer_that_rewrites(monkeypatch)
    assert main([QUESTION, "--show-queries"]) == 0
    assert "rewrite:  (off: mode 'vector' has no rewrite stage)" in capsys.readouterr().out


def test_cli_show_queries_adds_them_to_the_json_line(cli, monkeypatch, capsys):
    monkeypatch.setattr(answer_module, "claude_rewriter", lambda client, model: lambda q: "formal")
    stub_answer_that_rewrites(monkeypatch)
    assert main([QUESTION, "--json", "--show-queries"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1
    assert json.loads(out[0])["queries"] == {"question": QUESTION, "rewrite": "formal"}


def test_cli_without_show_queries_prints_neither(cli, monkeypatch, capsys):
    stub_answer_that_rewrites(monkeypatch)
    assert main([QUESTION]) == 0
    out = capsys.readouterr().out
    assert "question:" not in out
    assert "rewrite:" not in out


@pytest.mark.parametrize(
    "error",
    [
        AnswerError("The answer was cut off."),
        anthropic.APIConnectionError(request=SimpleNamespace()),
    ],
)
def test_cli_reports_failures_in_one_sentence(cli, monkeypatch, capsys, error):
    stub_answer(monkeypatch, error=error)
    assert main([QUESTION]) == 1
    out = capsys.readouterr().out.strip()
    assert out and "\n" not in out and "Traceback" not in out


def test_the_model_saying_not_found_is_not_logged_as_a_discard(monkeypatch, caplog):
    monkeypatch.setattr(answer_module, "retrieve", fake_retrieve(PASSAGES))
    reply = message([text_block(NOT_FOUND_TEXT)])
    with caplog.at_level(logging.INFO, logger="policyqa.answer"):
        answer_question(object(), DEPS, FakeClient(reply), QUESTION)
    assert "uncited_answer_discarded" not in caplog.text


def test_the_prompt_tells_the_model_to_refuse_on_a_related_matter():
    assert NOT_FOUND_TEXT in SYSTEM_PROMPT
    assert "{not_found}" not in SYSTEM_PROMPT
    assert "does not answer the question" in SYSTEM_PROMPT
    assert "answer only part" not in SYSTEM_PROMPT


def test_an_unfinished_reply_error_carries_the_model_and_tokens_it_cost():
    reply = message([text_block("Partial.", [citation(0)])], stop_reason="max_tokens")
    with pytest.raises(AnswerError) as caught:
        parse_message(reply, PASSAGES)
    error = caught.value
    assert (error.model, error.input_tokens, error.output_tokens) == ("the-real-model", 120, 30)


def test_a_bad_citation_error_carries_the_model_and_tokens_it_cost():
    reply = message([text_block("Yes.", [citation(9)])])
    with pytest.raises(AnswerError) as caught:
        parse_message(reply, PASSAGES)
    assert (caught.value.model, caught.value.input_tokens) == ("the-real-model", 120)


def test_an_answer_error_made_without_a_reply_has_no_cost():
    error = AnswerError("plain")
    assert (error.model, error.input_tokens, error.output_tokens) == ("", 0, 0)
