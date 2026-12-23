import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.config import Settings, get_settings
from policyqa.evals.questions import Expected, LabelledQuestion
from policyqa.evals.retrieval import (
    K,
    ModeResult,
    build_parser,
    count_matching_chunks,
    evaluate,
    hit_rank,
    hits_at,
    main,
    memoised,
)
from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.retrieve import RetrievalDeps
from policyqa.retrieval.search import Passage

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EMBEDDER = FakeEmbedder()
# The real corpus shares the database, so these tests read only their own audience.
LAB = "eval-retrieval-lab"


def passage(document_id: str, section_path: str) -> Passage:
    url = "https://example.org"
    return Passage(0, document_id, "Title", "Org", url, section_path, None, "", 1.0)


def question(qid: str, text: str, *labels: tuple[str, str]) -> LabelledQuestion:
    expected = tuple(Expected(doc, section) for doc, section in labels)
    return LabelledQuestion(qid, text, expected, "everyday" if expected else "unanswerable")


# ---- hit_rank and hits_at: no database needed ----


PASSAGES = [passage("d1", "A"), passage("d2", "B"), passage("d3", "C")]


@pytest.mark.parametrize(
    ("label", "rank"), [(("d1", "A"), 1), (("d3", "C"), 3), (("d9", "Z"), None)]
)
def test_hit_rank_is_one_based_and_none_when_absent(label, rank):
    assert hit_rank(PASSAGES, [Expected(*label)]) == rank


def test_hit_rank_matches_a_second_expected_entry():
    expected = [Expected("d9", "Z"), Expected("d2", "B")]
    assert hit_rank(PASSAGES, expected) == 2


def test_hit_rank_needs_document_and_section_to_both_match():
    assert hit_rank(PASSAGES, [Expected("d1", "B")]) is None
    assert hit_rank(PASSAGES, [Expected("d2", "A")]) is None


def test_hit_rank_with_a_phrase_skips_other_passages_of_the_same_section():
    # The eval question g06: six passages share a section and only one holds the answer.
    other = replace(passage("d1", "A"), text="Keep the patient safe.")
    answer = replace(passage("d1", "A"), text="The manager tells the\nhouse supervisor.")
    label = Expected("d1", "A", "tells the house supervisor")
    assert hit_rank([other, answer], [label]) == 2
    assert hit_rank([other], [label]) is None


def test_hit_rank_for_a_question_that_needs_every_label_is_the_rank_of_the_last_one():
    both = [Expected("d3", "C"), Expected("d1", "A")]
    assert hit_rank(PASSAGES, both) == 1
    assert hit_rank(PASSAGES, both, all_needed=True) == 3
    assert hit_rank(PASSAGES, [*both, Expected("d9", "Z")], all_needed=True) is None


def test_the_eval_retrieves_as_many_passages_as_the_model_is_sent():
    assert Settings.model_fields["context_passages"].default == K


def test_hits_at_counts_ranks_within_n_and_ignores_none():
    result = ModeResult("vector", {"a": 1, "b": 3, "c": 8, "d": None}, {})
    assert hits_at(result, 3) == 2
    assert hits_at(result, 8) == 3
    assert hits_at(result, 1) == 1


def test_memoised_calls_the_rewriter_once_per_question_and_exposes_rewrites():
    calls: list[str] = []

    def rewriter(text: str) -> str:
        calls.append(text)
        return text.upper()

    wrapped, rewrites = memoised(rewriter)
    assert wrapped("one") == "ONE"
    assert wrapped("one") == "ONE"
    assert wrapped("two") == "TWO"
    assert calls == ["one", "two"]
    assert rewrites == {"one": "ONE", "two": "TWO"}


def test_parser_rejects_an_unknown_mode_and_lists_the_real_ones(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--mode", "magic"])
    assert "hybrid+rewrite+rerank" in capsys.readouterr().err


def test_parser_takes_runs_candidates_and_out():
    args = build_parser().parse_args(["--runs", "3", "--candidates", "200", "--out", "r.json"])
    assert (args.runs, args.candidates, str(args.out)) == (3, 200, "r.json")
    defaults = build_parser().parse_args([])
    assert defaults.runs == 1 and defaults.out is None
    assert defaults.candidates == get_settings().retrieval_candidates


def test_parser_defaults_to_the_fresh_set_and_allows_repeated_modes():
    args = build_parser().parse_args(["--mode", "vector", "--mode", "hybrid"])
    assert str(args.set) == "evals/fresh.yaml"
    assert args.mode == ["vector", "hybrid"]


# ---- evaluate and count_matching_chunks: need the database ----


def load(conn, doc_id: str, section_path: str, text: str) -> None:
    entry = ManifestEntry(
        doc_id, f"Title {doc_id}", "Test Org", f"https://example.org/{doc_id}", "html", audience=LAB
    )
    chunk = Chunk(0, section_path, section_path, 1, text)
    load_document(
        conn, entry, "sha", NOW, [chunk], EMBEDDER.embed_passages([section_path + " " + text])
    )


@pytest.fixture
def corpus(conn):
    load(conn, "ev-alpha", "Alpha", "Alcohol rub is used to clean hands before patient contact.")
    load(conn, "ev-beta", "Beta", "Visitors may enter the ward in the afternoon.")
    load(conn, "ev-gamma", "Gamma", "Parking is available in lot B near the xylophone entrance.")


QUESTIONS = [
    question("q1", "alcohol rub clean hands patient contact", ("ev-alpha", "Alpha")),
    question("q2", "parking lot xylophone entrance", ("ev-gamma", "Gamma")),
    question("q3", "what is the capital of France"),  # unanswerable
    question("q4", "alcohol rub clean hands", ("ev-nowhere", "Missing")),  # label not stored
]


def test_evaluate_ranks_answerable_questions_and_skips_unanswerable(conn, corpus):
    deps = RetrievalDeps(EMBEDDER)
    result = evaluate(conn, deps, QUESTIONS, "vector", k=3, audiences=[LAB])
    assert result.mode == "vector"
    assert result.ranks == {"q1": 1, "q2": 1, "q4": None}
    assert set(result.seconds) == {"q1", "q2", "q4"}
    assert all(s >= 0 for s in result.seconds.values())


def test_evaluate_finds_an_answer_in_the_next_passage_of_the_section(conn, corpus):
    entry = ManifestEntry(
        "ev-split", "Title", "Test Org", "https://example.org/s", "html", audience=LAB
    )
    texts = ["Breach letters go to every patient.", "They are due within sixty days."]
    chunks = [Chunk(i, "Notice", "Notice", 1, text) for i, text in enumerate(texts)]
    load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages(texts))
    asked = LabelledQuestion(
        "q5", "breach letters", (Expected("ev-split", "Notice", "sixty days"),), "everyday"
    )
    result = evaluate(conn, RetrievalDeps(EMBEDDER), [asked], "vector", k=1, audiences=[LAB])
    assert result.ranks == {"q5": 2}  # past k, so it was sent only as the next passage
    assert hits_at(result, 1) == 0


def test_evaluate_counts_a_question_that_needs_both_passages_only_when_both_are_sent(conn, corpus):
    labels = (Expected("ev-alpha", "Alpha"), Expected("ev-gamma", "Gamma"))
    asked = LabelledQuestion("q6", "alcohol rub hands", labels, "everyday", all_needed=True)
    deps = RetrievalDeps(EMBEDDER)
    assert evaluate(conn, deps, [asked], "vector", k=1, audiences=[LAB]).ranks == {"q6": None}
    assert evaluate(conn, deps, [asked], "vector", k=3, audiences=[LAB]).ranks["q6"] in (2, 3)


def test_evaluate_finds_an_answer_in_the_rest_of_a_short_policy(conn, corpus):
    entry = ManifestEntry("ev-whole", "Title", "Org", "https://example.org/w", "html", audience=LAB)
    texts = ["Visitors leave at eight.", "Visitors sign in.", "Overnight stays are allowed."]
    chunks = [Chunk(i, f"Part {i}", f"Part {i}", 1, text) for i, text in enumerate(texts)]
    load_document(conn, entry, "sha", NOW, chunks, EMBEDDER.embed_passages(texts))
    label = (Expected("ev-whole", "Part 2"),)
    asked = LabelledQuestion("q7", "visitors leave at eight sign in", label, "everyday")
    result = evaluate(conn, RetrievalDeps(EMBEDDER), [asked], "vector", k=2, audiences=[LAB])
    assert result.ranks == {"q7": 3}


def test_evaluate_calls_a_memoised_rewriter_once_per_question_across_modes(conn, corpus):
    calls: list[str] = []

    def rewriter(text: str) -> str:
        calls.append(text)
        return "xylophone"

    wrapped, rewrites = memoised(rewriter)
    deps = RetrievalDeps(EMBEDDER, rewriter=wrapped)
    for mode in ("vector+rewrite", "hybrid+rewrite"):
        evaluate(conn, deps, QUESTIONS, mode, k=3, audiences=[LAB])
    assert sorted(calls) == sorted(q.question for q in QUESTIONS if q.expected)
    assert set(rewrites) == set(calls)


def test_count_matching_chunks_counts_rows_for_every_label(conn, corpus):
    both = [Expected("ev-alpha", "Alpha"), Expected("ev-gamma", "Gamma")]
    assert count_matching_chunks(conn, both) == 2
    assert count_matching_chunks(conn, [Expected("ev-alpha", "Nope")]) == 0
    assert count_matching_chunks(conn, [Expected("ev-alpha", "Alpha", "clean hands")]) == 1
    assert count_matching_chunks(conn, [Expected("ev-alpha", "Alpha", "dirty hands")]) == 0


# ---- main with several runs: a fake rewriter, the test database, a questions file ----


def fake_rewriter_factory(on_usage):
    """Each run asks for a new rewriter; this one reports 10 input and 2 output tokens a call."""

    def rewrite(text: str) -> str:
        on_usage(10, 2)
        return "xylophone"

    return rewrite


@pytest.fixture
def cli(conn, corpus, tmp_path, monkeypatch):
    """Point main at the rolled-back test connection, the fake embedder and a tiny question file."""
    questions = tmp_path / "q.yaml"
    questions.write_text(
        """
questions:
  - id: q1
    style: everyday
    question: where do cars go
    reference: Cars park in lot B.
    expected:
      - {document_id: ev-gamma, section_path: Gamma}
  - id: q2
    style: everyday
    question: nothing here matches zzzz
    reference: Nothing matches.
    expected:
      - {document_id: ev-nowhere, section_path: Missing}
"""
    )

    @contextmanager
    def fake_connect():
        yield conn

    monkeypatch.setattr("policyqa.evals.retrieval.connect", fake_connect)
    monkeypatch.setattr("policyqa.evals.retrieval.get_embedder", lambda: EMBEDDER)
    return questions


def test_main_repeats_the_run_and_summarises_hit_at_12(cli, tmp_path, capsys):
    out = tmp_path / "report.json"
    argv = ["--set", str(cli), "--mode", "vector+rewrite", "--runs", "3", "--out", str(out)]
    assert main(argv, rewriter_factory=fake_rewriter_factory, audiences=[LAB]) == 0
    report = json.loads(out.read_text())
    assert len(report["runs"]) == 3
    assert report["summary"]["vector+rewrite"]["hit_at_12"] == [1, 1, 1]
    assert {k: report["summary"]["vector+rewrite"][k] for k in ("min", "median", "max")} == {
        "min": 1,
        "median": 1,
        "max": 1,
    }
    assert report["found_in_runs"] == {
        "q1": {"vector+rewrite": 3},
        "q2": {"vector+rewrite": 0},
    }
    # Two questions rewritten in each of three runs: six calls of 10 in and 2 out.
    rewrite = report["rewrite"]
    assert (rewrite["calls"], rewrite["input_tokens"], rewrite["output_tokens"]) == (6, 60, 12)
    assert rewrite["model"] == get_settings().rewrite_model
    printed = capsys.readouterr().out
    assert "hit@12 per run" in printed
    assert not printed.lstrip().startswith("{")


def test_main_with_out_prints_tables_and_no_json(cli, tmp_path, capsys):
    out = tmp_path / "one.json"
    argv = ["--set", str(cli), "--mode", "vector", "--out", str(out)]
    assert main(argv, rewriter_factory=fake_rewriter_factory, audiences=[LAB]) == 0
    printed = capsys.readouterr().out
    assert "hit@12" in printed
    with pytest.raises(json.JSONDecodeError):
        json.loads(printed)
    report = json.loads(out.read_text())
    assert len(report["runs"]) == 1
    assert report["runs"][0]["modes"]["vector"]["out_of"] == 2
    assert report["runs"][0]["modes"]["vector"]["sent"] == 1
    assert report["rewrite"]["calls"] == 0


def test_role_option_defaults_to_manager_and_rejects_unknown_roles():
    assert build_parser().parse_args([]).role == "manager"
    assert build_parser().parse_args(["--role", "front_desk"]).role == "front_desk"
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--role", "janitor"])


def test_the_report_and_the_printed_tables_record_the_role(cli, tmp_path, capsys):
    out = tmp_path / "role.json"
    argv = ["--set", str(cli), "--mode", "vector", "--role", "front_desk", "--out", str(out)]
    assert main(argv, rewriter_factory=fake_rewriter_factory, audiences=[LAB]) == 0
    assert json.loads(out.read_text())["role"] == "front_desk"
    assert "role: front_desk" in capsys.readouterr().out
