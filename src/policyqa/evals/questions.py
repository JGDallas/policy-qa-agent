"""Labelled questions: what staff ask, and which passage answers each.

Usage:
    uv run python -m policyqa.evals.questions evals/fresh.yaml

Checks that the file is well formed and that every label points at a stored section.
Prints each problem and exits 1 if there are any.
"""

import argparse
import sys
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
    """The passage that answers a question: its document, its section and, when the section is
    split into several passages, a phrase only the answering one contains.
    """

    document_id: str
    section_path: str
    contains: str = ""

    def matches(self, document_id: str, section_path: str, text: str) -> bool:
        """Line breaks and repeated spaces in the passage do not matter to the phrase."""
        same_section = (document_id, section_path) == (self.document_id, self.section_path)
        return same_section and self.contains in " ".join(text.split())


@dataclass(frozen=True)
class LabelledQuestion:
    """An empty `expected` means the corpus does not answer the question.

    `reference` says, in our words, what the labelled section states that answers it. The
    judge grades an answer against it, so it is required when answerable and empty otherwise.

    Any one label is enough, unless `all_needed`: then the answer takes every labelled passage, as
    when a policy says one thing in one section and the opposite in another.
    """

    id: str
    question: str
    expected: tuple[Expected, ...]
    style: str
    reference: str = ""
    all_needed: bool = False


def parse_label(qid: str, entry: dict) -> Expected:
    """One expected label. A missing document or section fails here, not as a KeyError."""
    for field in ("document_id", "section_path"):
        if not entry.get(field):
            raise ValueError(f"question {qid}: an expected label needs '{field}'")
    return Expected(entry["document_id"], entry["section_path"], entry.get("contains") or "")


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
    all_needed = item.get("all_needed", False)
    if not isinstance(all_needed, bool) or (all_needed and len(expected) < 2):
        raise ValueError(
            f"question {qid}: all_needed is true or false, and true needs two expected labels"
        )
    return LabelledQuestion(
        item["id"], item["question"], expected, item["style"], reference, all_needed
    )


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


def matching_chunk_ids(conn: psycopg.Connection, label: Expected) -> list[int]:
    """The stored chunks this label points at."""
    rows = conn.execute(
        "select id, text from chunks where document_id = %s and section_path = %s order by id",
        (label.document_id, label.section_path),
    ).fetchall()
    return [
        chunk_id
        for chunk_id, text in rows
        if label.matches(label.document_id, label.section_path, text)
    ]


def check_labels(conn: psycopg.Connection, questions: list[LabelledQuestion]) -> list[str]:
    """One message per label that no stored chunk matches. A mistyped label would
    otherwise count as a retrieval miss and quietly skew the measurement.
    """
    problems = []
    for q in questions:
        for label in q.expected:
            if not matching_chunk_ids(conn, label):
                phrase = f" containing {label.contains!r}" if label.contains else ""
                problems.append(
                    f"{q.id}: no chunk for {label.document_id} / {label.section_path!r}{phrase}"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a labelled question file.")
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level, sys.stderr)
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
