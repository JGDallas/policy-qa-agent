import logging
from types import SimpleNamespace

import anthropic
import httpx2  # the SDK sends its requests with it
import pytest

from policyqa.llm import MISSING_CREDENTIALS_TEXT
from policyqa.retrieval.rewrite import REWRITE_PROMPT, claude_rewriter

USAGE = SimpleNamespace(input_tokens=1, output_tokens=1)
QUESTION = "what do we do if a fax goes to the wrong number"


class FakeClient:
    """Stands in for anthropic.Anthropic: records the request and replays a canned reply."""

    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error
        self.kwargs: dict = {}
        self.messages = SimpleNamespace(create=self._create)

    def with_options(self, **_):
        return self

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.reply


def text_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def reply(text: str, stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(stop_reason=stop_reason, content=[text_block(text)], usage=USAGE)


def test_returns_the_stripped_text():
    client = FakeClient(reply("\n breach impermissible disclosure \n"))
    assert claude_rewriter(client, "m")(QUESTION) == "breach impermissible disclosure"


def test_joins_text_blocks_and_skips_other_blocks():
    thinking = SimpleNamespace(type="thinking", thinking="ignored")
    message = SimpleNamespace(
        stop_reason="end_turn",
        content=[thinking, text_block("breach"), text_block("notice")],
        usage=USAGE,
    )
    assert claude_rewriter(FakeClient(message), "m")(QUESTION) == "breach notice"


def test_request_uses_the_model_low_effort_and_the_prompt():
    client = FakeClient(reply("breach"))
    claude_rewriter(client, "some-model")(QUESTION)
    kwargs = client.kwargs
    assert kwargs["model"] == "some-model"
    assert kwargs["output_config"] == {"effort": "low"}
    assert kwargs["system"] == REWRITE_PROMPT
    assert kwargs["messages"] == [{"role": "user", "content": QUESTION}]
    assert kwargs["max_tokens"] == 2000
    assert "temperature" not in kwargs
    assert "thinking" not in kwargs


def test_the_question_does_not_wait_long_for_its_rewrite():
    """Without one the search still has the question. A rewrite takes two or three seconds."""
    client = FakeClient(reply("breach"))
    claude_rewriter(client, "some-model")(QUESTION)
    timeout = client.kwargs["timeout"]
    assert 10 <= timeout.read <= 20
    assert timeout.connect <= 5


def test_a_service_that_takes_the_request_and_never_replies_is_asked_twice(monkeypatch):
    """The SDK asks three times. The search began 46 seconds after the question."""
    requests = []

    def never_reply(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        raise httpx2.ReadTimeout("no reply", request=request)

    monkeypatch.setattr("time.sleep", lambda _: None)  # between two requests
    connection = httpx2.Client(transport=httpx2.MockTransport(never_reply))
    client = anthropic.Anthropic(api_key="test", http_client=connection)
    assert claude_rewriter(client, "m")(QUESTION) == QUESTION
    assert len(requests) == 2


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "pause_turn"])
def test_unfinished_reply_returns_the_original_question(stop_reason):
    client = FakeClient(reply("partial words", stop_reason))
    assert claude_rewriter(client, "m")(QUESTION) == QUESTION


@pytest.mark.parametrize("text", ["", "   \n "])
def test_blank_reply_returns_the_original_question(text):
    assert claude_rewriter(FakeClient(reply(text)), "m")(QUESTION) == QUESTION


def test_reply_without_text_blocks_returns_the_original_question():
    message = SimpleNamespace(stop_reason="end_turn", content=[], usage=USAGE)
    assert claude_rewriter(FakeClient(message), "m")(QUESTION) == QUESTION


def test_api_error_returns_the_original_question():
    # The SDK only stores `request`, so a stand-in avoids importing its HTTP library.
    error = anthropic.APIConnectionError(request=SimpleNamespace())
    assert claude_rewriter(FakeClient(error=error), "m")(QUESTION) == QUESTION


def test_two_text_blocks_are_joined_with_one_space():
    message = SimpleNamespace(
        stop_reason="end_turn",
        content=[text_block("breach\n"), text_block(" notice")],
        usage=USAGE,
    )
    assert claude_rewriter(FakeClient(message), "m")(QUESTION) == "breach notice"


def test_on_usage_is_called_once_with_the_token_counts():
    seen: list[tuple[int, int]] = []
    usage = SimpleNamespace(input_tokens=40, output_tokens=7)
    message = SimpleNamespace(stop_reason="end_turn", content=[text_block("breach")], usage=usage)
    claude_rewriter(FakeClient(message), "m", on_usage=lambda i, o: seen.append((i, o)))(QUESTION)
    assert seen == [(40, 7)]


def test_on_usage_is_not_called_when_the_call_raises():
    seen: list[tuple[int, int]] = []
    error = anthropic.APIConnectionError(request=SimpleNamespace())
    rewrite = claude_rewriter(
        FakeClient(error=error), "m", on_usage=lambda i, o: seen.append((i, o))
    )
    assert rewrite(QUESTION) == QUESTION
    assert seen == []


def test_missing_credentials_return_the_question_and_log_the_failure(caplog):
    error = TypeError(f"{MISSING_CREDENTIALS_TEXT} - set an API key")
    with caplog.at_level(logging.WARNING, logger="policyqa.retrieval.rewrite"):
        result = claude_rewriter(FakeClient(error=error), "m")(QUESTION)
    assert result == QUESTION
    assert "rewrite failed" in caplog.text
    assert QUESTION not in caplog.text


def test_an_unrelated_type_error_is_not_swallowed():
    with pytest.raises(TypeError):
        claude_rewriter(FakeClient(error=TypeError("a real bug")), "m")(QUESTION)


def test_a_successful_rewrite_logs_token_usage_but_not_the_text(caplog):
    usage = SimpleNamespace(input_tokens=40, output_tokens=7)
    message = SimpleNamespace(
        stop_reason="end_turn", content=[text_block("breach notice")], usage=usage
    )
    with caplog.at_level(logging.INFO, logger="policyqa.retrieval.rewrite"):
        claude_rewriter(FakeClient(message), "m")(QUESTION)
    record = next(r for r in caplog.records if r.getMessage() == "rewrite done")
    assert (record.input_tokens, record.output_tokens) == (40, 7)
    assert record.ms >= 0
    assert QUESTION not in caplog.text
    assert "breach notice" not in caplog.text


def test_an_unfinished_reply_still_reports_the_tokens_it_cost():
    seen: list[tuple[int, int]] = []
    usage = SimpleNamespace(input_tokens=40, output_tokens=2000)
    message = SimpleNamespace(stop_reason="max_tokens", content=[text_block("part")], usage=usage)
    rewrite = claude_rewriter(FakeClient(message), "m", on_usage=lambda i, o: seen.append((i, o)))
    assert rewrite(QUESTION) == QUESTION
    assert seen == [(40, 2000)]
