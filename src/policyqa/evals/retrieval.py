"""Measure how often each retrieval mode finds the labelled passage.

Usage:
    make eval-retrieval
    make eval-retrieval SET=evals/seen.yaml
    uv run python -m policyqa.evals.retrieval --set evals/fresh.yaml --mode vector --mode hybrid
    uv run python -m policyqa.evals.retrieval --json
    uv run python -m policyqa.evals.retrieval --runs 5 --out evals/runs/bakeoff.json

For every answerable question the mode retrieves k passages; the rank is the position of the
first one a label points at (document, section and, if given, a phrase in the text), or "-" if
none is sent. A question marked `all_needed` counts only when every labelled passage is found.
The model also gets the next passage of each section found (FOLLOW_PASSAGES) and the rest of short
policies (WHOLE_POLICIES); those come after the top k, so a rank above k means only those steps
found it. "sent" counts all of them.
Rewrites are made once per question and shared by every mode, so the modes are compared on
the same words. Mode times leave out the rewrite call, which is timed on its own. With --runs N
the whole measurement repeats with fresh rewrites, which shows how much the rewrite wording
alone moves the score.
"""

import argparse
import json
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import psycopg

from policyqa.access import EVAL_ROLE, ROLE_AUDIENCES
from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.evals.cost import dollars
from policyqa.evals.questions import (
    Expected,
    LabelledQuestion,
    load_questions,
    matching_chunk_ids,
)
from policyqa.ingest.embed import get_embedder
from policyqa.llm import get_client
from policyqa.logs import configure_logging
from policyqa.retrieval.rerank import get_reranker
from policyqa.retrieval.retrieve import MODES, RetrievalDeps, Rewriter, retrieve
from policyqa.retrieval.rewrite import claude_rewriter
from policyqa.retrieval.search import Passage

# As many ranked passages as the model is sent (CONTEXT_PASSAGES).
K = 12
# Given a function to report token counts, builds a rewriter. A parameter so tests can fake it.
RewriterFactory = Callable[[Callable[[int, int], None]], Rewriter]


@dataclass(frozen=True)
class ModeResult:
    """One mode's outcome, keyed by question id. A rank of None means not sent."""

    mode: str
    ranks: dict[str, int | None]
    seconds: dict[str, float]


def hit_rank(
    passages: Sequence[Passage], expected: Sequence[Expected], all_needed: bool = False
) -> int | None:
    """1-based position of the first passage that is a labelled answer, else None.

    With `all_needed` every label must be found, and the rank is that of the last one found.
    """
    firsts = [_first_match(passages, label) for label in expected]
    found = [rank for rank in firsts if rank is not None]
    if not found or (all_needed and len(found) < len(firsts)):
        return None
    return max(found) if all_needed else min(found)


def _first_match(passages: Sequence[Passage], label: Expected) -> int | None:
    for rank, p in enumerate(passages, start=1):
        if label.matches(p.document_id, p.section_path, p.text):
            return rank
    return None


def hits_at(result: ModeResult, n: int) -> int:
    """How many questions found their passage within the first n results."""
    return sum(1 for rank in result.ranks.values() if rank is not None and rank <= n)


def evaluate(
    conn: psycopg.Connection,
    deps: RetrievalDeps,
    questions: list[LabelledQuestion],
    mode: str,
    k: int = K,
    audiences: Sequence[str] = ("all",),
    candidates: int | None = None,
) -> ModeResult:
    """Run one mode over the answerable questions, timing each retrieval.

    Unanswerable questions have no passage to find, so they cannot score a hit or a miss.
    """
    ranks: dict[str, int | None] = {}
    seconds: dict[str, float] = {}
    for q in questions:
        if not q.expected:
            continue
        start = time.perf_counter()
        passages = retrieve(
            conn,
            deps,
            q.question,
            mode,
            k=k,
            audiences=audiences,
            candidates=candidates or get_settings().retrieval_candidates,
            follow=get_settings().follow_passages,
            whole_policies=get_settings().whole_policies,
        )
        seconds[q.id] = time.perf_counter() - start
        ranks[q.id] = hit_rank(passages, q.expected, q.all_needed)
    return ModeResult(mode, ranks, seconds)


def memoised(rewriter: Rewriter) -> tuple[Rewriter, dict[str, str]]:
    """Wrap a rewriter so each question is rewritten once; the dict records every rewrite.

    Every mode then searches with the same rewrite, and each question costs one API call.
    """
    rewrites: dict[str, str] = {}

    def cached(question: str) -> str:
        if question not in rewrites:
            rewrites[question] = rewriter(question)
        return rewrites[question]

    return cached, rewrites


def count_matching_chunks(conn: psycopg.Connection, expected: Sequence[Expected]) -> int:
    """How many stored chunks carry any of these labels. A label on a wide section covers
    many chunks, which makes a hit there easier to get; the reader needs that to judge it.
    """
    return sum(len(matching_chunk_ids(conn, label)) for label in expected)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Measure the retrieval modes.")
    parser.add_argument("--set", type=Path, default=Path("evals/fresh.yaml"), help="question file")
    parser.add_argument(
        "--mode",
        action="append",
        choices=MODES,
        help="mode to run; repeat for several (default: all)",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("--runs", type=int, default=1, help="repeat with fresh rewrites")
    parser.add_argument(
        "--candidates",
        type=int,
        default=get_settings().retrieval_candidates,
        help="results each search contributes before fusion",
    )
    parser.add_argument("--out", type=Path, help="write the JSON report to this file")
    parser.add_argument(
        "--role",
        choices=list(ROLE_AUDIENCES),
        default=EVAL_ROLE,
        help="retrieve as this role, so only its documents are visible (default: manager)",
    )
    return parser


def claude_rewriter_factory(on_usage: Callable[[int, int], None]) -> Rewriter:
    return claude_rewriter(get_client(), get_settings().rewrite_model, on_usage)


def warm_up_reranker(modes: Sequence[str]) -> RetrievalDeps:
    """Build the embedder and (if a mode needs it) the re-ranker once, loaded before any timing.

    Loading the model would otherwise land in whichever mode ran first.
    """
    stages = {stage for mode in modes for stage in mode.split("+")}
    reranker = get_reranker() if "rerank" in stages else None
    if reranker is not None:
        reranker.scores("warm up", ["warm up"])
    return RetrievalDeps(get_embedder(), reranker)


def run_once(
    conn: psycopg.Connection,
    base: RetrievalDeps,
    new_rewriter: Rewriter | None,
    questions: list[LabelledQuestion],
    modes: Sequence[str],
    path: Path,
    candidates: int,
    audiences: Sequence[str],
) -> dict:
    """One full measurement: rewrite each question once (timed), then run every mode."""
    answerable = [q for q in questions if q.expected]
    rewrites: dict[str, str] = {}
    rewrite_seconds: list[float] = []
    deps = base
    if new_rewriter is not None:
        rewriter, rewrites = memoised(new_rewriter)
        for q in answerable:
            start = time.perf_counter()
            rewriter(q.question)
            rewrite_seconds.append(time.perf_counter() - start)
        deps = replace(base, rewriter=rewriter)
    results = [evaluate(conn, deps, questions, m, K, audiences, candidates) for m in modes]
    chunks = {q.id: count_matching_chunks(conn, q.expected) for q in answerable}
    # The rewriter caches by question text; the report is easier to read keyed by question id.
    by_id = {q.id: rewrites[q.question] for q in answerable if q.question in rewrites}
    return build_report(results, chunks, by_id, rewrite_seconds, path, K)


def summarise(runs: list[dict]) -> tuple[dict, dict]:
    """Per mode: hit@12 of every run with min, median and max; per question: runs that found it."""
    summary: dict[str, dict] = {}
    for mode in runs[0]["modes"]:
        scores = [run["modes"][mode]["hit_at_12"] for run in runs]
        summary[mode] = {
            "hit_at_12": scores,
            "min": min(scores),
            "median": statistics.median(scores),
            "max": max(scores),
        }
    found = {
        qid: {
            m: sum(run["questions"][qid]["ranks"][m] is not None for run in runs) for m in summary
        }
        for qid in runs[0]["questions"]
    }
    return summary, found


def build_report(
    results: list[ModeResult],
    chunks: dict[str, int],
    rewrites: dict[str, str],  # by question id
    rewrite_seconds: list[float],
    path: Path,
    k: int,
) -> dict:
    """Everything the run measured, as plain data that prints either way."""
    return {
        "set": str(path),
        "k": k,
        "modes": {
            r.mode: {
                "hit_at_3": hits_at(r, 3),
                "hit_at_12": hits_at(r, 12),
                "sent": sum(rank is not None for rank in r.ranks.values()),
                "out_of": len(r.ranks),
                "median_seconds": statistics.median(r.seconds.values()) if r.seconds else 0.0,
            }
            for r in results
        },
        "questions": {
            qid: {
                "chunks": chunks[qid],
                "ranks": {r.mode: r.ranks[qid] for r in results},
                "seconds": {r.mode: r.seconds[qid] for r in results},
            }
            for qid in chunks
        },
        "rewrites": rewrites,
        "median_rewrite_seconds": statistics.median(rewrite_seconds) if rewrite_seconds else None,
    }


def print_report(report: dict) -> None:
    """The tables a person reads: modes, then questions, then (if any) the rewrites."""
    modes = list(report["modes"])
    role = f"   role: {report['role']}" if "role" in report else ""
    print(f"set: {report['set']}   k: {report['k']}{role}")
    print(f"{'mode':<24}{'hit@3':>7}{'hit@12':>7}{'sent':>6}{'of':>5}{'median s':>10}")
    for mode, row in report["modes"].items():
        print(
            f"{mode:<24}{row['hit_at_3']:>7}{row['hit_at_12']:>7}{row['sent']:>6}{row['out_of']:>5}"
            f"{row['median_seconds']:>10.3f}"
        )
    print()
    print(f"{'question':<10}{'chunks':>7}  " + "  ".join(f"{m:<22}" for m in modes))
    for qid, row in report["questions"].items():
        ranks = ["-" if row["ranks"][m] is None else str(row["ranks"][m]) for m in modes]
        print(f"{qid:<10}{row['chunks']:>7}  " + "  ".join(f"{r:<22}" for r in ranks))
    if report["median_rewrite_seconds"] is not None:
        median = report["median_rewrite_seconds"]
        print(f"\nmedian rewrite time {median:.3f}s (mode times above exclude it)")
        for qid, text in report["rewrites"].items():
            print(f"{qid}: {text}")


def print_summary(summary: dict, found: dict, runs: int) -> None:
    """The repeat-run tables: the spread of each mode, then which questions are unstable."""
    print(f"\nhit@12 per run, {runs} runs")
    print(f"{'mode':<24}{'hit@12 per run':<26}{'min':>5}{'median':>8}{'max':>5}")
    for mode, row in summary.items():
        per_run = " ".join(str(n) for n in row["hit_at_12"])
        print(f"{mode:<24}{per_run:<26}{row['min']:>5}{row['median']:>8}{row['max']:>5}")
    print(f"\nruns (of {runs}) that found each question")
    print(f"{'question':<10}" + "  ".join(f"{m:<22}" for m in summary))
    for qid, counts in found.items():
        print(f"{qid:<10}" + "  ".join(f"{counts[m]:<22}" for m in summary))


def main(
    argv: list[str] | None = None,
    rewriter_factory: RewriterFactory = claude_rewriter_factory,
    audiences: Sequence[str] | None = None,
) -> int:
    """`audiences` overrides what --role allows; tests use it to read a private audience."""
    args = build_parser().parse_args(argv)
    if audiences is None:
        audiences = ROLE_AUDIENCES[args.role]
    modes = [m for m in MODES if args.mode is None or m in args.mode]
    settings = get_settings()
    configure_logging(settings.log_level, sys.stderr)
    try:
        questions = load_questions(args.set)
    except ValueError as error:
        print(f"error: {error}")
        return 1
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

    def tally(input_tokens: int, output_tokens: int) -> None:
        usage["calls"] += 1
        usage["input_tokens"] += input_tokens
        usage["output_tokens"] += output_tokens

    needs_rewrite = any("rewrite" in mode.split("+") for mode in modes)
    base = warm_up_reranker(modes)
    runs: list[dict] = []
    with connect() as conn:
        for _ in range(args.runs):
            # A fresh rewriter each run, so every run asks the model again.
            new_rewriter = rewriter_factory(tally) if needs_rewrite else None
            report_run = run_once(
                conn, base, new_rewriter, questions, modes, args.set, args.candidates, audiences
            )
            runs.append({**report_run, "role": args.role})
    summary, found = summarise(runs)
    rewrite = {
        **usage,
        "model": settings.rewrite_model,
        "dollars": dollars(settings.rewrite_model, usage["input_tokens"], usage["output_tokens"]),
    }
    report = {
        **runs[0],
        "candidates": args.candidates,
        "runs": runs,
        "summary": summary,
        "found_in_runs": found,
        "rewrite": rewrite,
    }
    return emit(report, args, runs)


def emit(report: dict, args: argparse.Namespace, runs: list[dict]) -> int:
    """Write the JSON file if asked, then print the tables (or the JSON with --json)."""
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2))
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print_report(runs[0])
    if len(runs) > 1:
        print_summary(report["summary"], report["found_in_runs"], len(runs))
    if report["rewrite"]["calls"]:
        r = report["rewrite"]
        print(
            f"\nrewrite calls: {r['calls']}, tokens: {r['input_tokens']} in / "
            f"{r['output_tokens']} out, {r['model']}, dollars: {r['dollars']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
