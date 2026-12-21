import json
from types import SimpleNamespace

import pytest

from policyqa.config import get_settings
from policyqa.evals.judge import JUDGE_PROMPT, JudgeError, Judgement, judge_answer
from policyqa.evals.questions import Expected, LabelledQuestion
from policyqa.retrieval.search import Passage

ANSWERABLE = LabelledQuestion(
    "q1",
    "May a visitor stay overnight?",
    (Expected("d1", "Rules"),),
    "everyday",
    "Visitors may not stay overnight on the ward.",
)
UNANSWERABLE = LabelledQuestion("q2", "Where is the car park?", (), "unanswerable")
CITED = [
    Passage(1, "d1", "Visitor Policy", "Org", "https://example.test", "Rules > Night", None,
            "Synthetic overnight rule text.", 0.5),
    Passage(2, "d2", "Other Policy", "Org", "https://example.test", "Misc", None,
            "Synthetic second passage text.", 0.4),
]  # fmt: skip


def reply(payload, stop_reason="end_turn", model="judge-model-x"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        model=model,
        usage=SimpleNamespace(input_tokens=210, output_tokens=40),
    )


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


GOOD = {"verdict": "answers_correctly", "supported": True, "reason": "It matches."}


def test_a_well_formed_reply_becomes_a_judgement_with_the_reply_token_counts():
    client = FakeClient(reply(GOOD))
    result = judge_answer(client, "judge-model-x", ANSWERABLE, "No.", CITED)
    assert result == Judgement("answers_correctly", True, "It matches.", "judge-model-x", 210, 40)


def test_a_refusal_raises_judge_error():
    client = FakeClient(reply(GOOD, stop_reason="refusal"))
    with pytest.raises(JudgeError, match="refusal"):
        judge_answer(client, "m", ANSWERABLE, "No.", CITED)


def test_an_unfinished_reply_raises_judge_error():
    client = FakeClient(reply(GOOD, stop_reason="max_tokens"))
    with pytest.raises(JudgeError):
        judge_answer(client, "m", ANSWERABLE, "No.", CITED)


def test_a_verdict_outside_the_three_raises_judge_error():
    bad = {**GOOD, "verdict": "mostly_right"}
    with pytest.raises(JudgeError, match="verdict"):
        judge_answer(FakeClient(reply(bad)), "m", ANSWERABLE, "No.", CITED)


def test_a_reply_that_is_not_json_or_lacks_fields_raises_judge_error():
    with pytest.raises(JudgeError):
        judge_answer(FakeClient(reply("not json")), "m", ANSWERABLE, "No.", CITED)
    with pytest.raises(JudgeError):
        judge_answer(FakeClient(reply({"verdict": "does_not_answer"})), "m", ANSWERABLE, "x", [])


def test_the_request_uses_the_judge_model_prompt_and_schema_and_no_sampling_options():
    client = FakeClient(reply(GOOD))
    judge_answer(client, get_settings().judge_model, ANSWERABLE, "No.", CITED)
    call = client.calls[0]
    assert call["model"] == get_settings().judge_model
    assert call["system"] == JUDGE_PROMPT
    assert call["output_config"]["format"]["type"] == "json_schema"
    for forbidden in ("temperature", "top_p", "thinking"):
        assert forbidden not in call


def test_the_user_message_holds_question_reference_answer_and_each_cited_passage():
    client = FakeClient(reply(GOOD))
    judge_answer(client, "m", ANSWERABLE, "Not allowed at night.", CITED)
    content = client.calls[0]["messages"][0]["content"]
    assert ANSWERABLE.question in content
    assert ANSWERABLE.reference in content
    assert "Not allowed at night." in content
    for p in CITED:
        assert p.text in content and p.title in content and p.section_path in content
        assert f"Publisher: {p.publisher}" in content and f"Source: {p.source_url}" in content


def test_an_unanswerable_question_gets_the_no_answer_line():
    client = FakeClient(reply(GOOD))
    judge_answer(client, "m", UNANSWERABLE, "Lot B.", CITED)
    content = client.calls[0]["messages"][0]["content"]
    assert "The library holds no answer to this question." in content
