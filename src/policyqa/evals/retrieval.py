"""Measure how often each retrieval mode finds the labelled passage.

Usage:
    make eval-retrieval
    make eval-retrieval SET=evals/seen.yaml
    uv run python -m policyqa.evals.retrieval --set evals/fresh.yaml --mode vector --mode hybrid
    uv run python -m policyqa.evals.retrieval --json

For every answerable question the mode retrieves k passages; the rank is the position of the
first one whose (document, section) is a labelled answer, or "-" if none is in the top k.
Rewrites are made once per question and shared by every mode, so the modes are compared on
the same words. Mode times leave out the rewrite call, which is timed on its own.
"""

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import psycopg

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.evals.questions import Expected, LabelledQuestion, load_questions
from policyqa.ingest.embed import get_embedder
from policyqa.llm import get_client
from policyqa.logs import configure_logging
from policyqa.retrieval.rerank import get_reranker
from policyqa.retrieval.retrieve import MODES, RetrievalDeps, Rewriter, retrieve
from policyqa.retrieval.rewrite import claude_rewriter
from policyqa.retrieval.search import Passage

K = 8


@dataclass(frozen=True)
class ModeResult:
    """One mode's outcome, keyed by question id. A rank of None means not found in the top k."""

    mode: str
    ranks: dict[str, int | None]
    seconds: dict[str, float]


def hit_rank(passages: Sequence[Passage], expected: Sequence[Expected]) -> int | None:
    """1-based position of the first passage that is a labelled answer, else None."""
    wanted = {(label.document_id, label.section_path) for label in expected}
    for rank, p in enumerate(passages, start=1):
        if (p.document_id, p.section_path) in wanted:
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
        passages = retrieve(conn, deps, q.question, mode, k=k, audiences=audiences)
        seconds[q.id] = time.perf_counter() - start
        ranks[q.id] = hit_rank(passages, q.expected)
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
    total = 0
    for label in expected:
        row = conn.execute(
            "select count(*) from chunks where document_id = %s and section_path = %s",
            (label.document_id, label.section_path),
        ).fetchone()
        total += row[0] if row else 0
    return total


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
    return parser


def prepare(
    modes: Sequence[str], answerable: list[LabelledQuestion]
) -> tuple[RetrievalDeps, dict[str, str], list[float]]:
    """Build only the collaborators the modes need, and warm them up before any timing.

    Loading the re-ranker model and calling the API would otherwise land in whichever mode
    ran first. Returns the deps, the rewrite for each question, and each rewrite's seconds.
    """
    stages = {stage for mode in modes for stage in mode.split("+")}
    reranker = get_reranker() if "rerank" in stages else None
    if reranker is not None:
        reranker.scores("warm up", ["warm up"])
    rewriter = None
    rewrites: dict[str, str] = {}
    rewrite_seconds: list[float] = []
    if "rewrite" in stages:
        rewriter, rewrites = memoised(claude_rewriter(get_client(), get_settings().rewrite_model))
        for q in answerable:
            start = time.perf_counter()
            rewriter(q.question)
            rewrite_seconds.append(time.perf_counter() - start)
    return RetrievalDeps(get_embedder(), reranker, rewriter), rewrites, rewrite_seconds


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
                "hit_at_8": hits_at(r, 8),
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
    print(f"set: {report['set']}   k: {report['k']}")
    print(f"{'mode':<24}{'hit@3':>7}{'hit@8':>7}{'of':>5}{'median s':>10}")
    for mode, row in report["modes"].items():
        print(
            f"{mode:<24}{row['hit_at_3']:>7}{row['hit_at_8']:>7}{row['out_of']:>5}"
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    modes = [m for m in MODES if args.mode is None or m in args.mode]
    configure_logging(get_settings().log_level)
    try:
        questions = load_questions(args.set)
    except ValueError as error:
        print(f"error: {error}")
        return 1
    answerable = [q for q in questions if q.expected]
    deps, rewrites, rewrite_seconds = prepare(modes, answerable)
    with connect() as conn:
        results = [evaluate(conn, deps, questions, mode) for mode in modes]
        chunks = {q.id: count_matching_chunks(conn, q.expected) for q in answerable}
    # The rewriter caches by question text; the report is easier to read keyed by question id.
    by_id = {q.id: rewrites[q.question] for q in answerable if q.question in rewrites}
    report = build_report(results, chunks, by_id, rewrite_seconds, args.set, K)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
