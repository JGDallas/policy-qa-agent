"""Reword a staff question into the formal terms policies use, to search with.

Usage:
    from policyqa.llm import get_client
    from policyqa.retrieval.rewrite import claude_rewriter
    rewrite = claude_rewriter(get_client(), settings.rewrite_model)
    search_text = rewrite("we sent a fax to the wrong number, now what")

Search is only an aid: if the model cannot help, the original question is returned and
retrieval carries on without a rewrite.
"""

import time

import anthropic

from policyqa.logs import get_logger
from policyqa.retrieval.retrieve import Rewriter

log = get_logger(__name__)

REWRITE_PROMPT = """\
You turn a question from clinic staff into a search query for a library of healthcare
policies and federal guidance (HIPAA, Medicare manuals, CDC infection control, hospital
policies).

Staff describe situations in everyday words; the policies use formal terms. For example,
staff say "sent to the wrong person" where a policy says "breach" or "impermissible
disclosure", and "our billing company" where a policy says "business associate".

Reply with one line: the formal terms and phrases a policy covering this question would
most likely contain, separated by spaces. Do not answer the question, and do not add
anything else.
"""


def claude_rewriter(client: anthropic.Anthropic, model: str) -> Rewriter:
    """Build a rewriter that asks the model once per question."""

    def rewrite(question: str) -> str:
        start = time.perf_counter()
        try:
            response = client.messages.create(
                model=model,
                max_tokens=2000,
                system=REWRITE_PROMPT,
                messages=[{"role": "user", "content": question}],
                output_config={"effort": "low"},
            )
        except anthropic.APIError as error:
            # Log the error class only; the question is staff text and stays out of logs.
            log.warning("rewrite failed", extra={"error": type(error).__name__})
            return question
        if response.stop_reason != "end_turn":
            log.warning("rewrite unfinished", extra={"stop_reason": response.stop_reason})
            return question
        # Token counts and time only: the question and its rewrite are staff text.
        log.info(
            "rewrite done",
            extra={
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "ms": round((time.perf_counter() - start) * 1000),
            },
        )
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        return text or question

    return rewrite
