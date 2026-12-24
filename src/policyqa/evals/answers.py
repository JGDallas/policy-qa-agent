"""Grade the service's answers: every labelled question goes through `answer_question`.

Usage:
    make eval
    make eval RUNS=3
    make eval ARGS="--set evals/seen.yaml --limit 5"
    uv run python -m policyqa.evals.answers --runs 3 --out evals/runs/mytry

Each (question, run) is answered by the real function and then graded by a judge model
against the question's reference (see policyqa.evals.judge). Rows are appended to
results.jsonl as each one finishes, so an interrupted run can be resumed with the same
--out: finished (question, run) pairs are skipped, and ones that errored are tried again.
The files hold question and answer text; evals/runs/ is git-ignored for that reason.

Grades: correct, wrong, partial (the answer covers only part, or says the passages do not
cover the question), refused (the service said it could not find it), declined (the model
declined to answer), answered (an unanswerable question got a stated answer).
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import anthropic
import psycopg

from policyqa.access import EVAL_ROLE, ROLE_AUDIENCES
from policyqa.answer import Answer, AnswerError, answer_question
from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.evals.cost import dollars
from policyqa.evals.judge import JudgeError, Judgement, judge_answer
from policyqa.evals.questions import LabelledQuestion, load_questions
from policyqa.evals.retrieval import hit_rank, warm_up_reranker
from policyqa.llm import get_client
from policyqa.logs import configure_logging, get_logger
from policyqa.retrieval.rewrite import claude_rewriter
from policyqa.retrieval.search import Passage

log = get_logger(__name__)

# Answers a question and says how many (input, output) tokens its rewrite call used.
Answerer = Callable[[LabelledQuestion], tuple[Answer, tuple[int, int]]]
Judger = Callable[[LabelledQuestion, str, Sequence[Passage]], Judgement]
Build = Callable[[psycopg.Connection, Sequence[str]], tuple[Answerer, Judger]]

GRADES = ("correct", "wrong", "partial", "refused", "declined", "answered")
STAGES = ("rewrite", "answer", "judge")


def grade(answerable: bool, status: str, judgement: Judgement | None) -> str:
    """The grade for one answer. A refusal or a decline needs no judge, so judgement may be None."""
    if status == "not_found":
        return "refused"
    if status == "declined":
        return "declined"
    if judgement is None:
        raise ValueError("an answered question needs a judgement")
    if judgement.verdict == "does_not_answer":
        return "partial"
    if answerable:
        return "correct" if judgement.verdict == "answers_correctly" else "wrong"
    return "answered"


def cited_passages(answer: Answer) -> list[Passage]:
    """The passages any segment cites, in the order the answer first cites them."""
    indexes = list(dict.fromkeys(i for s in answer.segments for i in s.passages))
    return [answer.passages[i] for i in indexes]


def stage_dollars(model: str | None, tokens: Sequence[int]) -> float | None:
    """Dollars for one stage; a stage that made no call costs nothing even with no model."""
    if not any(tokens):
        return 0.0
    return dollars(model, tokens[0], tokens[1]) if model else None


def total_dollars(parts: Sequence[float | None]) -> float | None:
    """The sum, or None if any part is unpriced, so a gap shows up instead of a low total."""
    return None if any(p is None for p in parts) else sum(p for p in parts if p is not None)


def make_row(
    question: LabelledQuestion,
    set_name: str,
    run: int,
    answer: Answer,
    rewrite_tokens: tuple[int, int],
    judgement: Judgement | None,
    seconds: float,
) -> dict:
    """One results.jsonl row: the grade, how retrieval did, and what the call cost."""
    cited = cited_passages(answer)
    rewrite_model = get_settings().rewrite_model
    answer_tokens = [answer.input_tokens, answer.output_tokens]
    judge_tokens = [judgement.input_tokens, judgement.output_tokens] if judgement else [0, 0]
    parts = [
        stage_dollars(rewrite_model, rewrite_tokens),
        stage_dollars(answer.model, answer_tokens),
        stage_dollars(judgement.model if judgement else None, judge_tokens),
    ]
    return {
        "id": question.id,
        "run": run,
        "set": set_name,
        "answerable": bool(question.expected),
        "status": answer.status,
        "grade": grade(bool(question.expected), answer.status, judgement),
        "sent": hit_rank(answer.passages, question.expected, question.all_needed) is not None,
        "cited": hit_rank(cited, question.expected, question.all_needed) is not None,
        "supported": judgement.supported if judgement else None,
        "reason": judgement.reason if judgement else None,
        "answer_text": "".join(s.text for s in answer.segments),
        "cited_sections": [f"{p.document_id} / {p.section_path}" for p in cited],
        "answer_model": answer.model,
        "judge_model": judgement.model if judgement else None,
        "rewrite_model": rewrite_model,
        "rewrite_tokens": list(rewrite_tokens),
        "answer_tokens": answer_tokens,
        "judge_tokens": judge_tokens,
        "seconds": round(seconds, 2),
        "dollars": total_dollars(parts),
    }


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def append_jsonl(path: Path, record: dict) -> None:
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")


class StageError(Exception):
    """A failure in one stage of grading: the stage, the original error's class name, and what
    the stages before it had already cost, so a failed attempt's spend is not lost.
    """

    def __init__(
        self,
        stage: str,
        cause: Exception,
        rewrite_tokens: tuple[int, int] = (0, 0),
        answer_tokens: tuple[int, int] = (0, 0),
        answer_model: str = "",
    ) -> None:
        super().__init__(f"{stage}: {type(cause).__name__}")
        self.stage = stage
        self.error = type(cause).__name__
        self.rewrite_tokens = rewrite_tokens
        self.answer_tokens = answer_tokens
        self.answer_model = answer_model


def grade_one(
    question: LabelledQuestion,
    set_name: str,
    run: int,
    answerer: Answerer,
    judger: Judger,
) -> dict:
    """Answer and judge one question; raises with `.stage` set so the caller can record where."""
    start = time.perf_counter()
    try:
        answer, rewrite_tokens = answerer(question)
    except (anthropic.APIError, AnswerError) as error:
        raise StageError("answer", error) from error
    judgement = None
    if answer.status == "answered":
        try:
            judgement = judger(
                question, "".join(s.text for s in answer.segments), cited_passages(answer)
            )
        except (anthropic.APIError, JudgeError) as error:
            raise StageError(
                "judge",
                error,
                rewrite_tokens,
                (answer.input_tokens, answer.output_tokens),
                answer.model,
            ) from error
    return make_row(
        question, set_name, run, answer, rewrite_tokens, judgement, time.perf_counter() - start
    )


def run_eval(
    sets: Sequence[tuple[str, list[LabelledQuestion]]],
    runs: int,
    out: Path,
    answerer: Answerer,
    judger: Judger,
) -> None:
    """Grade every question `runs` times, appending to results.jsonl or errors.jsonl.

    A (question, run) already in results.jsonl is skipped, which is what makes resuming safe.
    errors.jsonl is an append-only history of failed attempts; a pair that later succeeds
    keeps its old error record, and `summarise` knows to count it as resolved.
    """
    out.mkdir(parents=True, exist_ok=True)
    results, errors = out / "results.jsonl", out / "errors.jsonl"
    done = {(r["id"], r["run"]) for r in read_jsonl(results)}
    for run in range(1, runs + 1):
        for set_name, questions in sets:
            for q in questions:
                if (q.id, run) in done:
                    continue
                try:
                    append_jsonl(results, grade_one(q, set_name, run, answerer, judger))
                except StageError as error:
                    record = {
                        "id": q.id,
                        "run": run,
                        "stage": error.stage,
                        "error": error.error,
                        "rewrite_model": get_settings().rewrite_model,
                        "rewrite_tokens": list(error.rewrite_tokens),
                        "answer_tokens": list(error.answer_tokens),
                        "answer_model": error.answer_model,
                    }
                    append_jsonl(errors, record)
                    # Ids, stage and error class only: no question or answer text in logs.
                    log.warning(
                        "eval question failed",
                        extra={k: record[k] for k in ("id", "run", "stage", "error")},
                    )


def rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def spend_items(rows: list[dict], errors: list[dict]) -> list[tuple[str, str | None, list[int]]]:
    """(stage, model, [input, output]) for every paid call the files record, failed attempts too."""
    default_rewrite = get_settings().rewrite_model  # only for rows written before rows had it
    items = []
    for r in rows:
        items.append(("rewrite", r.get("rewrite_model") or default_rewrite, r["rewrite_tokens"]))
        items.append(("answer", r["answer_model"], r["answer_tokens"]))
        items.append(("judge", r["judge_model"], r["judge_tokens"]))
    for e in errors:
        items.append(
            ("rewrite", e.get("rewrite_model") or default_rewrite, e.get("rewrite_tokens", [0, 0]))
        )
        items.append(("answer", e.get("answer_model"), e.get("answer_tokens", [0, 0])))
    return items


def summarise_rows(rows: list[dict], errors: list[dict]) -> dict:
    """Counts, rates, tokens and dollars for one group of rows (one run, or all of them).

    `errors` counts pairs with an error record and no result row. Tokens and dollars also
    include failed attempts, with these exceptions, whose usage is not captured so the dollars
    can undercount by them: a judge call whose reply could not be parsed, and an answer call
    that raised an Anthropic API error (no reply arrived, so nothing was reported). An
    answer reply that arrived but could not be used (cut off, bad citation) is counted.
    """
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    count = lambda group, name: sum(1 for r in group if r["grade"] == name)  # noqa: E731
    judged = [r for r in rows if r["supported"] is not None]
    items = spend_items(rows, errors)
    tokens = {
        s: [sum(t[0] for st, _, t in items if st == s), sum(t[1] for st, _, t in items if st == s)]
        for s in STAGES
    }
    by_stage = {
        s: total_dollars([stage_dollars(m, t) for st, m, t in items if st == s]) for s in STAGES
    }
    resolved = {(r["id"], r["run"]) for r in rows}
    unresolved = {(e["id"], e["run"]) for e in errors} - resolved
    return {
        "answerable": len(answerable),
        "correct": count(answerable, "correct"),
        "wrong": count(answerable, "wrong"),
        "partial": count(answerable, "partial"),
        "refused": count(answerable, "refused"),
        "declined": sum(1 for r in rows if r["grade"] == "declined"),
        "unanswerable": len(unanswerable),
        "unanswerable_refused": count(unanswerable, "refused"),
        "unanswerable_partial": count(unanswerable, "partial"),
        "unanswerable_answered": count(unanswerable, "answered"),
        "accuracy": rate(count(answerable, "correct"), len(answerable)),
        "correct_refusal_rate": rate(count(unanswerable, "refused"), len(unanswerable)),
        "cited_expected": sum(1 for r in rows if r["grade"] == "correct" and r["cited"]),
        "judged": len(judged),
        "supported": sum(1 for r in judged if r["supported"]),
        "errors": len(unresolved),
        "errored_attempts": len(errors),
        "tokens": tokens,
        "dollars": {**by_stage, "total": total_dollars(list(by_stage.values()))},
    }


def spread(values: list[float | None]) -> dict:
    """Min, median and max of the runs' values, leaving out runs where the value is undefined."""
    known = [v for v in values if v is not None]
    if not known:
        return {"min": None, "median": None, "max": None}
    return {"min": min(known), "median": statistics.median(known), "max": max(known)}


def summarise(rows: list[dict], errors: list[dict]) -> dict:
    """The whole eval in one dict: per run, over all runs, and the spread between runs."""
    run_numbers = sorted({r["run"] for r in rows} | {e["run"] for e in errors})
    per_run = [
        {
            "run": n,
            **summarise_rows(
                [r for r in rows if r["run"] == n], [e for e in errors if e["run"] == n]
            ),
        }
        for n in run_numbers
    ]
    return {
        "runs": per_run,
        "all": summarise_rows(rows, errors),
        "spread": {
            "accuracy": spread([r["accuracy"] for r in per_run]),
            "correct_refusal_rate": spread([r["correct_refusal_rate"] for r in per_run]),
        },
    }


def short_commit() -> str:
    """The current commit's short hash, or 'nogit' outside a repository."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "nogit"
    return result.stdout.strip()


def corpus_size(conn: psycopg.Connection) -> tuple[int, int]:
    """(documents, chunks) now in the database, so a score is read against its corpus."""
    docs = conn.execute("select count(*) from documents").fetchone()
    chunks = conn.execute("select count(*) from chunks").fetchone()
    return (docs[0] if docs else 0, chunks[0] if chunks else 0)


def build_real(
    conn: psycopg.Connection, audiences: Sequence[str] = ROLE_AUDIENCES[EVAL_ROLE]
) -> tuple[Answerer, Judger]:
    """The real answerer and judger, reading the documents `audiences` may see.

    The rewriter reports its tokens into `tally`, which the answerer resets before each
    question and reads after it.
    """
    settings = get_settings()
    client = get_client()
    tally = [0, 0]

    def on_usage(input_tokens: int, output_tokens: int) -> None:
        tally[0] += input_tokens
        tally[1] += output_tokens

    deps = warm_up_reranker([settings.retrieval_mode])
    if "rewrite" in settings.retrieval_mode.split("+"):
        deps = replace(deps, rewriter=claude_rewriter(client, settings.rewrite_model, on_usage))

    def answerer(q: LabelledQuestion) -> tuple[Answer, tuple[int, int]]:
        tally[:] = [0, 0]
        try:
            answer = answer_question(conn, deps, client, q.question, audiences)
        except (anthropic.APIError, AnswerError) as error:
            # Carry what the attempt already paid, so a failed answer is not free in the summary.
            paid = error if isinstance(error, AnswerError) else None
            raise StageError(
                "answer",
                error,
                (tally[0], tally[1]),
                (paid.input_tokens, paid.output_tokens) if paid else (0, 0),
                paid.model if paid else "",
            ) from error
        return answer, (tally[0], tally[1])

    def judger(q: LabelledQuestion, text: str, cited: Sequence[Passage]) -> Judgement:
        return judge_answer(client, settings.judge_model, q, text, cited)

    return answerer, judger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Grade the service's answers.")
    parser.add_argument(
        "--set", action="append", type=Path, help="question file; repeat (default: evals/*.yaml)"
    )
    parser.add_argument("--runs", type=int, default=1, help="answer every question this often")
    parser.add_argument("--out", type=Path, help="result folder; reuse one to resume")
    parser.add_argument("--limit", type=int, help="only the first N questions, across the sets")
    parser.add_argument(
        "--role",
        choices=list(ROLE_AUDIENCES),
        default=EVAL_ROLE,
        help="answer as this role, so only its documents are retrievable (default: manager)",
    )
    return parser


def limit_questions(
    sets: list[tuple[str, list[LabelledQuestion]]], limit: int | None
) -> list[tuple[str, list[LabelledQuestion]]]:
    """Keep the first `limit` questions in set order, for a cheap trial."""
    if limit is None:
        return sets
    kept, left = [], limit
    for name, questions in sets:
        kept.append((name, questions[: max(left, 0)]))
        left -= len(questions)
    return kept


def print_summary(summary: dict, header: str) -> None:
    """The header line, then the whole summary as indented JSON."""
    print(header)
    print(json.dumps(summary, indent=2))


def summary_header(
    summary: dict,
    stamp: datetime,
    commit: str,
    docs: int,
    chunks: int,
    out: Path,
    role: str = EVAL_ROLE,
) -> str:
    """The line above the summary, describing the rows it covers (a resumed run covers more
    runs than this invocation asked for) and the models found in them.
    """
    settings = get_settings()
    rows = read_jsonl(out / "results.jsonl")
    found = {
        "answer": sorted({r["answer_model"] for r in rows if r.get("answer_model")}),
        "rewrite": sorted({r["rewrite_model"] for r in rows if r.get("rewrite_model")}),
        "judge": sorted({r["judge_model"] for r in rows if r.get("judge_model")}),
    }
    configured = {
        "answer": settings.answer_model,
        "rewrite": settings.rewrite_model,
        "judge": settings.judge_model,
    }
    differs = {s: bool(found[s]) and found[s] != [configured[s]] for s in STAGES}
    note = " (differs from settings)"
    models = ", ".join(
        f"{s} {'/'.join(found[s]) or configured[s]}{note if differs[s] else ''}" for s in STAGES
    )
    return (
        f"date: {stamp:%Y-%m-%d}  commit: {commit}  corpus: {docs} documents, {chunks} chunks  "
        f"role: {role}  runs: {len(summary['runs'])}  models: {models}\nresults: {out}"
    )


def main(argv: list[str] | None = None, build: Build = build_real) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, sys.stderr)
    paths = args.set or sorted(Path("evals").glob("*.yaml"))
    try:
        sets = [(p.stem, load_questions(p)) for p in paths]
    except ValueError as error:
        print(f"error: {error}")
        return 1
    commit = short_commit()
    stamp = datetime.now(UTC)
    out = args.out or Path("evals/runs") / f"{stamp:%Y%m%d-%H%M%S}-{commit}"
    with connect() as conn:
        docs, chunks = corpus_size(conn)
        answerer, judger = build(conn, ROLE_AUDIENCES[args.role])
        run_eval(limit_questions(sets, args.limit), args.runs, out, answerer, judger)
    summary = summarise(read_jsonl(out / "results.jsonl"), read_jsonl(out / "errors.jsonl"))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    header = summary_header(summary, stamp, commit, docs, chunks, out, args.role)
    print_summary(summary, header)
    return 1 if summary["all"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
