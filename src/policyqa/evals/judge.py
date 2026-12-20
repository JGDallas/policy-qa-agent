"""Grade one answer against a reference, with a second model as the judge.

Usage:
    from policyqa.evals.judge import judge_answer
    judgement = judge_answer(get_client(), settings.judge_model, question, answer_text, cited)

The judge reads the question, a reference saying what the policy states (or a note that the
library holds no answer), the system's answer and the passages it cites. It returns a verdict
and whether the answer's facts all appear in those passages. The reply is requested as JSON
matching a schema, then checked here anyway: a grade built on a malformed reply is worse than
a missing one.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

import anthropic

from policyqa.evals.questions import LabelledQuestion
from policyqa.retrieval.search import Passage

Verdict = Literal["answers_correctly", "answers_wrongly", "does_not_answer"]
VERDICTS: tuple[str, ...] = get_args(Verdict)
MAX_TOKENS = 2000
NO_ANSWER_LINE = "The library holds no answer to this question."

JUDGE_PROMPT = """\
You grade one answer from a system that answers clinic staff questions from a library of
policy documents. You are given the question, a reference stating what the policy says (or a
note that the library holds no answer), the system's answer, and the passages the answer
cites.

Decide two things.

verdict:
- answers_correctly: the answer states an answer to the question that was asked, and it
  agrees with the reference. Extra true detail is fine. Different wording is fine.
- answers_wrongly: the answer states an answer to the question that was asked, and it
  disagrees with the reference or says something the reference contradicts. When the library
  holds no answer, any stated answer to the question is answers_wrongly.
- does_not_answer: the answer does not state an answer to the question that was asked. It
  says the passages do not cover it, or it covers only a related matter, or only part of the
  question while leaving out what the reference says.

supported: true when every factual statement in the answer is stated in the cited passages.
false when the answer states a fact the cited passages do not contain, even if that fact is
true. Naming a document, or the organisation that published it, is not a factual statement
to check when it matches the title, publisher or source shown for a cited passage.

Give the reason in one sentence. Judge only against the reference and the passages; do not
use what you know about healthcare rules.
"""

# The shape the reply must have; sent to the API and checked again in `parse_reply`.
REPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "supported": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "supported", "reason"],
    "additionalProperties": False,
}


class JudgeError(Exception):
    """The judge's reply could not be used: a refusal, an unfinished reply, or the wrong shape."""


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    supported: bool
    reason: str
    model: str
    input_tokens: int
    output_tokens: int


def build_user_message(
    question: LabelledQuestion, answer_text: str, cited: Sequence[Passage]
) -> str:
    """The question, the reference, the answer and each cited passage, in plain labelled parts."""
    parts = [
        f"Question:\n{question.question}",
        f"Reference:\n{question.reference or NO_ANSWER_LINE}",
        f"Answer:\n{answer_text}",
    ]
    for number, p in enumerate(cited, start=1):
        parts.append(
            f"Cited passage {number}\nTitle: {p.title}\nPublisher: {p.publisher}\n"
            f"Source: {p.source_url}\nSection: {p.section_path}\n{p.text}"
        )
    if not cited:
        parts.append("Cited passages: none")
    return "\n\n".join(parts)


def parse_reply(response: Any) -> tuple[Verdict, bool, str]:
    """Read the verdict, the supported flag and the reason, or raise JudgeError saying why not."""
    if response.stop_reason != "end_turn":
        raise JudgeError(f"The judge did not finish (stop reason: {response.stop_reason}).")
    texts = [block.text for block in response.content if block.type == "text"]
    if not texts:
        raise JudgeError("The judge reply had no text.")
    try:
        data = json.loads(texts[0])
    except json.JSONDecodeError as error:
        raise JudgeError("The judge reply was not JSON.") from error
    if not isinstance(data, dict):
        raise JudgeError("The judge reply was not a JSON object.")
    if data.get("verdict") not in VERDICTS:
        raise JudgeError(f"The judge gave an unknown verdict: {data.get('verdict')!r}.")
    if not isinstance(data.get("supported"), bool) or not isinstance(data.get("reason"), str):
        raise JudgeError("The judge reply lacked 'supported' or 'reason'.")
    return data["verdict"], data["supported"], data["reason"]


def judge_answer(
    client: anthropic.Anthropic,
    model: str,
    question: LabelledQuestion,
    answer_text: str,
    cited: Sequence[Passage],
) -> Judgement:
    """One judge call. Anthropic errors are not caught: the eval records them as errors."""
    response = client.messages.create(
        model=model,
        max_tokens=MAX_TOKENS,
        system=JUDGE_PROMPT,
        messages=[{"role": "user", "content": build_user_message(question, answer_text, cited)}],
        output_config={"format": {"type": "json_schema", "schema": REPLY_SCHEMA}},
    )
    verdict, supported, reason = parse_reply(response)
    return Judgement(
        verdict,
        supported,
        reason,
        response.model,
        response.usage.input_tokens,
        response.usage.output_tokens,
    )
