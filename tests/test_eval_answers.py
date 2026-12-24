import json

import pytest

from policyqa.answer import Answer, AnswerError, Segment
from policyqa.evals.answers import (
    StageError,
    build_parser,
    build_real,
    grade,
    main,
    run_eval,
    summarise,
    summary_header,
)
from policyqa.evals.judge import JudgeError, Judgement
from policyqa.evals.questions import Expected, LabelledQuestion
from policyqa.retrieval.search import Passage


def judgement(verdict: str, supported: bool = True) -> Judgement:
    return Judgement(verdict, supported, "because", "claude-opus-5-5", 100, 20)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("answerable", "status", "verdict", "expected"),
    [
        (True, "not_found", None, "refused"),
        (True, "answered", "answers_correctly", "correct"),
        (True, "answered", "answers_wrongly", "wrong"),
        (True, "answered", "does_not_answer", "partial"),
        (False, "not_found", None, "refused"),
        (False, "answered", "does_not_answer", "partial"),
        (False, "answered", "answers_correctly", "answered"),
        (False, "answered", "answers_wrongly", "answered"),
        (True, "declined", None, "declined"),
    ],
)
def test_grade_table(answerable, status, verdict, expected):
    j = judgement(verdict) if verdict else None
    assert grade(answerable, status, j) == expected


# ---- summarise ----


def row(qid, run, answerable, grade_, cited=False, supported=True, tokens=100):
    return {
        "id": qid,
        "run": run,
        "answerable": answerable,
        "grade": grade_,
        "cited": cited,
        "supported": supported,
        "answer_model": "claude-opus-5-5",
        "judge_model": "claude-opus-5-5",
        "rewrite_tokens": [tokens, 10],
        "answer_tokens": [tokens * 10, 50],
        "judge_tokens": [tokens, 20],
    }


ROWS = [
    row("a", 1, True, "correct", cited=True),
    row("b", 1, True, "wrong", supported=False),
    row("c", 1, False, "refused", supported=None),
    row("a", 2, True, "correct", cited=False),
    row("b", 2, True, "partial"),
    row("c", 2, False, "answered"),
]


def test_summarise_counts_each_run_and_all_runs_by_hand():
    summary = summarise(ROWS, [{"id": "d", "run": 2, "stage": "judge", "error": "JudgeError"}])
    run1, run2 = summary["runs"]
    assert (run1["answerable"], run1["correct"], run1["wrong"], run1["partial"]) == (2, 1, 1, 0)
    assert run1["accuracy"] == 0.5
    assert (run1["unanswerable"], run1["unanswerable_refused"]) == (1, 1)
    assert run1["correct_refusal_rate"] == 1.0
    assert (run2["partial"], run2["unanswerable_answered"]) == (1, 1)
    assert run2["correct_refusal_rate"] == 0.0
    total = summary["all"]
    assert (total["answerable"], total["correct"], total["wrong"], total["partial"]) == (4, 2, 1, 1)
    assert total["accuracy"] == 0.5
    assert total["cited_expected"] == 1  # of the two correct rows, one cited the label
    assert total["errors"] == 1
    assert run1["errors"] == 0 and run2["errors"] == 1


def test_summarise_supported_counts_only_judged_rows_and_spread_covers_runs():
    summary = summarise(ROWS, [])
    # rows a1 b1 a2 b2 c2 were judged (c1 was refused); b1 is the one unsupported
    assert summary["all"]["judged"] == 5
    assert summary["all"]["supported"] == 4
    assert summary["spread"]["accuracy"] == {"min": 0.5, "median": 0.5, "max": 0.5}
    assert summary["spread"]["correct_refusal_rate"] == {"min": 0.0, "median": 0.5, "max": 1.0}


def test_summarise_splits_tokens_and_dollars_by_stage():
    summary = summarise([row("a", 1, True, "correct", tokens=1_000_000)], [])
    tokens = summary["all"]["tokens"]
    assert tokens["rewrite"] == [1_000_000, 10]
    assert tokens["answer"] == [10_000_000, 50]
    assert tokens["judge"] == [1_000_000, 20]
    dollars = summary["all"]["dollars"]
    assert dollars["rewrite"] == pytest.approx(4.0 + 10 * 20 / 1e6)
    assert dollars["answer"] == pytest.approx(40.0 + 50 * 20 / 1e6)
    assert dollars["total"] == pytest.approx(
        dollars["rewrite"] + dollars["answer"] + dollars["judge"]
    )


# ---- run_eval with fakes ----

LABEL = Expected("d1", "Rules")


def passage(n: int, doc: str = "d1", section: str = "Rules") -> Passage:
    return Passage(n, doc, "Title", "Org", "https://x.test", section, None, f"text {n}", 0.5)


QUESTIONS = [
    LabelledQuestion("q1", "First?", (LABEL,), "everyday", "Ref one."),
    LabelledQuestion("q2", "Second?", (LABEL,), "everyday", "Ref two."),
    LabelledQuestion("q3", "Third?", (), "unanswerable"),
]


def make_answer(status="answered", cited=(0,)) -> Answer:
    passages = (passage(1), passage(2, "d9", "Other"))
    text = "Some answer." if status == "answered" else "I can't find that in the policies."
    return Answer(status, (Segment(text, tuple(cited)),), passages, "claude-opus-5-5", 500, 60)  # type: ignore[arg-type]


class Fakes:
    def __init__(self, judge_fails_on=None):
        self.answered: list[str] = []
        self.judged: list[str] = []
        self.judge_fails_on = judge_fails_on

    def answerer(self, q):
        self.answered.append(q.id)
        if q.id == "q3":
            return make_answer("not_found", ()), (30, 5)
        return make_answer(), (30, 5)

    def judger(self, q, text, cited):
        self.judged.append(q.id)
        if q.id == self.judge_fails_on:
            raise JudgeError("bad reply")
        return judgement("answers_correctly")


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_dollars_is_none_when_a_model_has_no_price(tmp_path):
    def unpriced(q):
        answer = make_answer()
        return Answer(answer.status, answer.segments, answer.passages, "mystery-model", 5, 5), (
            0,
            0,
        )

    run_eval([("seen", QUESTIONS[:1])], 1, tmp_path, unpriced, Fakes().judger)
    assert read(tmp_path / "results.jsonl")[0]["dollars"] is None


def test_a_judge_error_leaves_the_question_out_of_results_and_in_errors(tmp_path):
    fakes = Fakes(judge_fails_on="q2")
    run_eval([("seen", QUESTIONS)], 1, tmp_path, fakes.answerer, fakes.judger)
    rows = read(tmp_path / "results.jsonl")
    assert [r["id"] for r in rows] == ["q1", "q3"]
    (record,) = read(tmp_path / "errors.jsonl")
    assert {k: record[k] for k in ("id", "run", "stage", "error")} == {
        "id": "q2",
        "run": 1,
        "stage": "judge",
        "error": "JudgeError",
    }


def test_a_result_row_has_the_fields_the_summary_needs(tmp_path):
    fakes = Fakes()
    run_eval([("seen", QUESTIONS)], 1, tmp_path, fakes.answerer, fakes.judger)
    q1, q2, q3 = read(tmp_path / "results.jsonl")
    assert (q1["set"], q1["answerable"], q1["status"], q1["grade"]) == (
        "seen",
        True,
        "answered",
        "correct",
    )
    assert (q1["sent"], q1["cited"], q1["supported"]) == (True, True, True)
    assert q1["answer_text"] == "Some answer."
    assert q1["cited_sections"] == ["d1 / Rules"]
    assert q1["answer_tokens"] == [500, 60] and q1["rewrite_tokens"] == [30, 5]
    assert q1["judge_tokens"] == [100, 20]
    assert q1["dollars"] is not None
    # a refusal makes no judge call
    assert (q3["grade"], q3["judge_tokens"], q3["supported"]) == ("refused", [0, 0], None)
    assert fakes.judged == ["q1", "q2"]


def test_a_second_call_with_the_same_out_makes_no_new_calls_for_finished_rows(tmp_path):
    first = Fakes()
    run_eval([("seen", QUESTIONS)], 1, tmp_path, first.answerer, first.judger)
    second = Fakes()
    run_eval([("seen", QUESTIONS)], 1, tmp_path, second.answerer, second.judger)
    assert second.answered == [] and second.judged == []
    assert len(read(tmp_path / "results.jsonl")) == 3


def test_a_rerun_retries_only_what_errored_and_adds_runs(tmp_path):
    run_eval([("seen", QUESTIONS)], 1, tmp_path, Fakes("q2").answerer, Fakes("q2").judger)
    retry = Fakes()
    run_eval([("seen", QUESTIONS)], 2, tmp_path, retry.answerer, retry.judger)
    assert sorted(retry.answered) == ["q1", "q2", "q2", "q3"]  # q2 run 1, then all of run 2
    assert len(read(tmp_path / "results.jsonl")) == 6


def test_an_answer_failure_is_recorded_with_the_answer_stage(tmp_path):
    def broken(q):
        raise ValueError("no")

    from policyqa.answer import AnswerError

    def failing(q):
        raise AnswerError("cut off")

    run_eval([("seen", QUESTIONS[:1])], 1, tmp_path, failing, Fakes().judger)
    (record,) = read(tmp_path / "errors.jsonl")
    assert (record["id"], record["stage"], record["error"]) == ("q1", "answer", "AnswerError")
    assert record["answer_tokens"] == [0, 0] and record["answer_model"] == ""
    assert read(tmp_path / "results.jsonl") == []


def test_a_failed_question_logs_ids_and_class_but_no_question_or_error_text(tmp_path, caplog):
    from policyqa.answer import AnswerError

    question = QUESTIONS[0]

    def failing(q):
        raise AnswerError(f"cut off while answering: {q.question}")

    with caplog.at_level("DEBUG"):
        run_eval([("seen", QUESTIONS[:1])], 1, tmp_path, failing, Fakes().judger)

    (line,) = [r for r in caplog.records if r.getMessage() == "eval question failed"]
    assert (line.id, line.error) == (question.id, "AnswerError")
    assert question.question not in caplog.text


def test_parser_defaults():
    args = build_parser().parse_args([])
    assert args.runs == 1 and args.limit is None and args.out is None and args.set is None
    assert args.role == "manager"
    args = build_parser().parse_args(["--set", "a.yaml", "--set", "b.yaml", "--runs", "3"])
    assert [str(p) for p in args.set] == ["a.yaml", "b.yaml"] and args.runs == 3


def test_main_writes_summary_and_exits_1_on_an_error(tmp_path, conn, capsys):
    qfile = tmp_path / "q.yaml"
    qfile.write_text(
        "questions:\n  - id: q1\n    style: everyday\n    question: Why?\n"
        '    reference: "Because."\n    expected:\n      - document_id: d1\n'
        '        section_path: "Rules"\n'
    )
    fakes = Fakes(judge_fails_on="q1")
    out = tmp_path / "run"
    code = main(
        ["--set", str(qfile), "--out", str(out)], build=lambda c, a: (fakes.answerer, fakes.judger)
    )
    assert code == 1
    assert json.loads((out / "summary.json").read_text())["all"]["errors"] == 1
    assert "runs: 1" in capsys.readouterr().out


def test_main_passes_the_roles_audiences_to_build_and_names_the_role(tmp_path, conn, capsys):
    qfile = tmp_path / "q.yaml"
    qfile.write_text(
        "questions:\n  - id: q1\n    style: everyday\n    question: Why?\n"
        '    reference: "Because."\n    expected:\n      - document_id: d1\n'
        '        section_path: "Rules"\n'
    )
    fakes = Fakes()
    seen = []

    def build(c, audiences):
        seen.append(audiences)
        return fakes.answerer, fakes.judger

    main(["--set", str(qfile), "--out", str(tmp_path / "run"), "--role", "front_desk"], build=build)
    assert seen == [("all",)]
    assert "role: front_desk" in capsys.readouterr().out


# ---- errors, retries and the spend on failed attempts ----


def flaky_answerer(fail_first_for: str):
    """An answerer that fails the first time it sees one question, then behaves."""
    seen: list[str] = []

    def answerer(q):
        seen.append(q.id)
        if q.id == fail_first_for and seen.count(q.id) == 1:
            raise AnswerError("cut off")
        return make_answer(), (30, 5)

    return answerer


def summary_of(out):
    return summarise(read(out / "results.jsonl"), read(out / "errors.jsonl"))


def test_a_retried_pair_that_succeeds_is_not_an_unresolved_error(tmp_path):
    answerer = flaky_answerer("q1")
    run_eval([("seen", QUESTIONS)], 1, tmp_path, answerer, Fakes().judger)
    run_eval([("seen", QUESTIONS)], 1, tmp_path, answerer, Fakes().judger)
    totals = summary_of(tmp_path)["all"]
    assert totals["errors"] == 0
    assert totals["errored_attempts"] == 1
    assert len(read(tmp_path / "errors.jsonl")) == 1  # the history is kept, never rewritten
    assert totals["answerable"] == 2  # q1 counted once, from its result row


def test_a_judge_failure_records_the_tokens_already_paid_and_the_summary_counts_them(tmp_path):
    run_eval([("seen", QUESTIONS[:1])], 1, tmp_path, Fakes().answerer, Fakes("q1").judger)
    (record,) = read(tmp_path / "errors.jsonl")
    assert record["stage"] == "judge"
    assert record["answer_tokens"] == [500, 60] and record["rewrite_tokens"] == [30, 5]
    assert record["answer_model"] == "claude-opus-5-5"
    totals = summary_of(tmp_path)["all"]
    assert totals["errors"] == 1 and totals["errored_attempts"] == 1
    assert totals["tokens"]["answer"] == [500, 60]
    assert totals["tokens"]["rewrite"] == [30, 5]
    assert totals["dollars"]["answer"] == pytest.approx((500 * 4.0 + 60 * 20.0) / 1e6)
    assert totals["dollars"]["total"] > 0


def test_a_pair_that_errors_and_is_never_retried_stays_an_error_and_exits_1(tmp_path, conn):
    qfile = tmp_path / "q.yaml"
    qfile.write_text(
        "questions:\n  - id: q1\n    style: everyday\n    question: Why?\n"
        '    reference: "Because."\n    expected:\n      - document_id: d1\n'
        '        section_path: "Rules"\n'
    )
    out = tmp_path / "run"
    fakes = Fakes(judge_fails_on="q1")
    args = ["--set", str(qfile), "--out", str(out)]
    assert main(args, build=lambda c, a: (fakes.answerer, fakes.judger)) == 1
    assert summary_of(out)["all"]["errors"] == 1
    good = Fakes()
    assert main(args, build=lambda c, a: (good.answerer, good.judger)) == 0  # resume succeeds
    assert summary_of(out)["all"]["errors"] == 0


# ---- answer-stage spend and the header ----


def real_answerer(monkeypatch, request, failure):
    """build_real's answerer with the rewrite call reporting 30/5 tokens, then `failure`."""
    import policyqa.evals.answers as module
    from policyqa.config import get_settings
    from policyqa.retrieval.retrieve import RetrievalDeps

    monkeypatch.setattr(module, "get_client", lambda: object())
    monkeypatch.setattr(module, "warm_up_reranker", lambda modes: RetrievalDeps(None, None, None))
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid+rewrite")
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)  # runs after monkeypatch restores the env
    captured = {}

    def fake_rewriter(client, model, on_usage):
        captured["on_usage"] = on_usage
        return lambda q: q

    monkeypatch.setattr(module, "claude_rewriter", fake_rewriter)

    def fake_answer_question(conn, deps, client, question, audiences):
        captured["audiences"] = audiences
        captured["on_usage"](30, 5)
        raise failure

    monkeypatch.setattr(module, "answer_question", fake_answer_question)
    answerer, _ = build_real(None, ("all", "clinical"))
    answerer.captured = captured
    return answerer


def test_an_unusable_answer_reply_carries_the_rewrite_and_answer_tokens(monkeypatch, request):
    failure = AnswerError("cut off", "claude-opus-5-5", 500, 60)
    answerer = real_answerer(monkeypatch, request, failure)
    with pytest.raises(StageError) as caught:
        answerer(QUESTIONS[0])
    error = caught.value
    assert error.stage == "answer" and error.error == "AnswerError"
    assert error.rewrite_tokens == (30, 5)
    assert error.answer_tokens == (500, 60) and error.answer_model == "claude-opus-5-5"
    assert answerer.captured["audiences"] == ("all", "clinical")


def test_an_answer_failure_with_no_reply_carries_only_the_rewrite_tokens(monkeypatch, request):
    answerer = real_answerer(monkeypatch, request, AnswerError("no reply"))
    with pytest.raises(StageError) as caught:
        answerer(QUESTIONS[0])
    assert caught.value.rewrite_tokens == (30, 5)
    assert caught.value.answer_tokens == (0, 0) and caught.value.answer_model == ""


def test_the_header_describes_the_rows_the_summary_covers(tmp_path):
    from datetime import UTC, datetime

    run_eval([("seen", QUESTIONS)], 2, tmp_path, Fakes().answerer, Fakes().judger)
    (tmp_path / "results.jsonl").write_text(
        "".join(
            json.dumps({**r, "answer_model": "other-model"}) + "\n"
            for r in read(tmp_path / "results.jsonl")
        )
    )
    summary = summary_header_input(tmp_path)
    header = summary_header(summary, datetime(2026, 1, 2, tzinfo=UTC), "abc1234", 3, 9, tmp_path)
    assert "runs: 2" in header
    assert "answer other-model (differs from settings)" in header
    assert "judge claude-opus-5-5" in header and "date: 2026-01-02" in header


def summary_header_input(out):
    return summarise(read(out / "results.jsonl"), read(out / "errors.jsonl"))


def test_a_question_that_needs_every_label_is_sent_and_cited_only_when_all_are(tmp_path):
    """make_answer sends passages of d1 and d9 and cites only d1's."""
    both = (LABEL, Expected("d9", "Other"))
    questions = [
        LabelledQuestion("any", "First?", both, "everyday", "Ref."),
        LabelledQuestion("all", "Second?", both, "everyday", "Ref.", all_needed=True),
        LabelledQuestion("gone", "Third?", (LABEL, Expected("d7", "X")), "everyday", "Ref.", True),
    ]
    fakes = Fakes()
    run_eval([("seen", questions)], 1, tmp_path, fakes.answerer, fakes.judger)
    rows = {r["id"]: (r["sent"], r["cited"]) for r in read(tmp_path / "results.jsonl")}
    assert rows == {"any": (True, True), "all": (True, False), "gone": (False, False)}
