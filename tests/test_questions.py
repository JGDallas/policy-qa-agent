from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import FakeEmbedder

from policyqa.evals.questions import Expected, LabelledQuestion, check_labels, load_questions
from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document

TWO_QUESTIONS = """
questions:
  - id: q01
    style: everyday
    question: "A visitor wants to stay overnight. Is that allowed?"
    reference: "Visitors may not stay overnight on the ward."
    expected:
      - document_id: t-visitors
        section_path: "Rules > Overnight"
  - id: q02
    style: unanswerable
    question: "How many parking spaces are reserved for staff?"
    expected: []
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "questions.yaml"
    path.write_text(text)
    return path


def question(style: str, expected: list[str], reference: str | None = "Because.") -> str:
    """A one-question file with the given style and expected entries (each 'doc|section')."""
    lines = ["questions:", "  - id: q01", f"    style: {style}", '    question: "Why?"']
    if reference is not None:
        lines.append(f'    reference: "{reference}"')
    if not expected:
        lines.append("    expected: []")
    else:
        lines.append("    expected:")
        for item in expected:
            doc, section = item.split("|")
            lines += [f"      - document_id: {doc}", f'        section_path: "{section}"']
    return "\n".join(lines)


def test_loads_answerable_and_unanswerable_questions(tmp_path):
    loaded = load_questions(write(tmp_path, TWO_QUESTIONS))
    assert [q.id for q in loaded] == ["q01", "q02"]
    assert loaded[0].expected == (Expected("t-visitors", "Rules > Overnight"),)
    assert loaded[0].reference == "Visitors may not stay overnight on the ward."
    assert loaded[1].expected == ()
    assert loaded[1].style == "unanswerable"


def test_a_repeated_id_is_rejected(tmp_path):
    text = TWO_QUESTIONS.replace("id: q02", "id: q01")
    with pytest.raises(ValueError, match="q01"):
        load_questions(write(tmp_path, text))


def test_an_unknown_style_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="style"):
        load_questions(write(tmp_path, question("tricky", ["d|s"])))


def test_unanswerable_with_labels_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="unanswerable"):
        load_questions(write(tmp_path, question("unanswerable", ["d|s"], reference=None)))


def test_answerable_without_a_reference_is_rejected_naming_the_id(tmp_path):
    with pytest.raises(ValueError, match="q01.*reference"):
        load_questions(write(tmp_path, question("everyday", ["d|s"], reference=None)))


def test_unanswerable_with_a_reference_is_rejected_naming_the_id(tmp_path):
    with pytest.raises(ValueError, match="q01.*reference"):
        load_questions(write(tmp_path, question("unanswerable", [])))


def test_answerable_without_labels_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="expected"):
        load_questions(write(tmp_path, question("everyday", [])))


def test_a_missing_field_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="question q01: missing field 'question'"):
        load_questions(write(tmp_path, "questions:\n  - id: q01\n    style: everyday\n"))


def test_a_file_without_a_questions_key_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="no top-level 'questions' list"):
        load_questions(write(tmp_path, "items: []\n"))


def test_a_label_without_a_section_path_is_rejected(tmp_path):
    text = (
        "questions:\n  - id: q01\n    style: everyday\n    question: Why?\n"
        "    expected:\n      - document_id: d\n"
    )
    with pytest.raises(ValueError, match="question q01: an expected label needs 'section_path'"):
        load_questions(write(tmp_path, text))


def test_check_labels_names_the_question_whose_label_is_missing(conn):
    entry = ManifestEntry("t-visitors", "Visitors", "Test Org", "https://example.org/v", "html")
    embedder = FakeEmbedder()
    text = "Visitors may not stay overnight."
    chunk = Chunk(0, "Rules > Overnight", "Overnight", None, text)
    load_document(
        conn,
        entry,
        "sha",
        datetime(2026, 1, 1, tzinfo=UTC),
        [chunk],
        embedder.embed_passages([text]),
    )
    present = LabelledQuestion(
        "q01", "Q?", (Expected("t-visitors", "Rules > Overnight"),), "everyday"
    )
    absent = LabelledQuestion("q02", "Q?", (Expected("t-visitors", "Rules > Nowhere"),), "everyday")
    nothing = LabelledQuestion("q03", "Q?", (), "unanswerable")

    assert check_labels(conn, [present, nothing]) == []
    problems = check_labels(conn, [present, absent])
    assert len(problems) == 1
    assert "q02" in problems[0]


def test_a_label_can_name_the_passage_by_a_phrase_it_contains(tmp_path):
    text = TWO_QUESTIONS.replace(
        'section_path: "Rules > Overnight"',
        'section_path: "Rules > Overnight"\n        contains: "may not stay"',
    )
    loaded = load_questions(write(tmp_path, text))
    assert loaded[0].expected == (Expected("t-visitors", "Rules > Overnight", "may not stay"),)


def test_check_labels_reports_a_phrase_no_passage_in_the_section_contains(conn):
    entry = ManifestEntry("t-visitors", "Visitors", "Test Org", "https://example.org/v", "html")
    embedder = FakeEmbedder()
    text = "Visitors may not\nstay overnight."
    load_document(
        conn,
        entry,
        "sha",
        datetime(2026, 1, 1, tzinfo=UTC),
        [Chunk(0, "Overnight", "Overnight", None, text)],
        embedder.embed_passages([text]),
    )

    def ask(qid: str, phrase: str) -> LabelledQuestion:
        return LabelledQuestion(
            qid, "Q?", (Expected("t-visitors", "Overnight", phrase),), "everyday"
        )

    assert check_labels(conn, [ask("q01", "may not stay")]) == []  # line breaks do not matter
    problems = check_labels(conn, [ask("q02", "may always stay")])
    assert len(problems) == 1 and "q02" in problems[0] and "may always stay" in problems[0]


TWO_LABELS = """
questions:
  - id: q01
    style: everyday
    question: "Can a visitor stay overnight?"
    reference: "One section says no and another says yes."
    all_needed: true
    expected:
      - document_id: t-visitors
        section_path: "Rules"
      - document_id: t-visitors
        section_path: "Exceptions"
"""


def test_a_question_can_need_all_of_its_labels(tmp_path):
    assert load_questions(write(tmp_path, TWO_LABELS))[0].all_needed is True
    assert load_questions(write(tmp_path, TWO_QUESTIONS))[0].all_needed is False


def test_all_needed_must_be_true_or_false_and_needs_two_labels(tmp_path):
    with pytest.raises(ValueError, match="q01.*all_needed"):
        load_questions(write(tmp_path, TWO_LABELS.replace("true", '"yes"')))
    one_label = TWO_QUESTIONS.replace("    expected:\n", "    all_needed: true\n    expected:\n", 1)
    with pytest.raises(ValueError, match="q01.*all_needed"):
        load_questions(write(tmp_path, one_label))
