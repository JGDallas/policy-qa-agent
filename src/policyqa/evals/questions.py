"""Labelled questions: what staff ask, and which passage answers each.

Usage:
    uv run python -m policyqa.evals.questions evals/fresh.yaml

Checks that the file is well formed and that every label points at a stored section.
Prints each problem and exits 1 if there are any.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

import psycopg
import yaml

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.logs import configure_logging

STYLES = ("everyday", "same-words", "unanswerable")


@dataclass(frozen=True)
class Expected:
    document_id: str
    section_path: str


@dataclass(frozen=True)
class LabelledQuestion:
    """An empty `expected` means the corpus does not answer the question.

    `reference` says, in our words, what the labelled section states that answers it. The
    judge grades an answer against it, so it is required when answerable and empty otherwise.
    """

    id: str
    question: str
    expected: tuple[Expected, ...]
    style: str
    reference: str = ""


def parse_label(qid: str, entry: dict) -> Expected:
    """One expected label. Both fields are required, so a typo fails here, not as a KeyError."""
    for field in ("document_id", "section_path"):
        if not entry.get(field):
            raise ValueError(f"question {qid}: an expected label needs '{field}'")
    return Expected(entry["document_id"], entry["section_path"])


def parse_question(item: dict) -> LabelledQuestion:
    """Turn one YAML entry into a question, or raise ValueError saying what is wrong."""
    qid = item.get("id", "<no id>")
    for field in ("id", "style", "question"):
        if not item.get(field):
            raise ValueError(f"question {qid}: missing field '{field}'")
    if item["style"] not in STYLES:
        raise ValueError(f"question {qid}: style '{item['style']}' is not one of {STYLES}")
    expected = tuple(parse_label(qid, entry) for entry in item.get("expected") or [])
    if item["style"] == "unanswerable" and expected:
        raise ValueError(f"question {qid}: an unanswerable question must have no expected labels")
    if item["style"] != "unanswerable" and not expected:
        raise ValueError(
            f"question {qid}: an answerable question needs at least one expected label"
        )
    reference = str(item.get("reference") or "").strip()
    if item["style"] == "unanswerable" and reference:
        raise ValueError(f"question {qid}: an unanswerable question must have no reference")
    if item["style"] != "unanswerable" and not reference:
        raise ValueError(f"question {qid}: an answerable question needs a reference")
    return LabelledQuestion(item["id"], item["question"], expected, item["style"], reference)


def load_questions(path: Path) -> list[LabelledQuestion]:
    """Read a question file. Raises ValueError on a repeated id or any malformed entry."""
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        raise ValueError(f"{path}: no top-level 'questions' list")
    questions = [parse_question(item) for item in data["questions"]]
    ids = [q.id for q in questions]
    for qid in sorted(set(ids)):
        if ids.count(qid) > 1:
            raise ValueError(f"question id {qid} appears more than once")
    return questions


def check_labels(conn: psycopg.Connection, questions: list[LabelledQuestion]) -> list[str]:
    """One message per label that no stored chunk matches. A mistyped label would
    otherwise count as a retrieval miss and quietly skew the measurement.
    """
    problems = []
    for q in questions:
        for label in q.expected:
            found = conn.execute(
                "select 1 from chunks where document_id = %s and section_path = %s limit 1",
                (label.document_id, label.section_path),
            ).fetchone()
            if found is None:
                problems.append(
                    f"{q.id}: no chunk for {label.document_id} / {label.section_path!r}"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a labelled question file.")
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    try:
        questions = load_questions(args.path)
    except ValueError as error:
        print(f"error: {error}")
        return 1
    with connect() as conn:
        problems = check_labels(conn, questions)
    for problem in problems:
        print(problem)
    if not problems:
        print(f"{len(questions)} questions, all labels found")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
