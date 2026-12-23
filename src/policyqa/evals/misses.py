"""Explain why labelled questions are missed: where does the labelled chunk really rank?

Usage:
    make eval-misses SET=evals/seen.yaml ARGS="--id s01 --id s06"
    make eval-misses SET=evals/fresh.yaml ARGS="--id f08 --rewrite"

For each answerable question this prints how many chunks carry the label, the labelled
chunk's position when EVERY visible chunk is ordered by vector distance (the "deep rank",
which shows how far outside the candidate lists it sits), and with --rewrite the same for a
fresh rewrite plus the rank among the passages sent (above 12: sent only as the next passage of a
section that was found). --rewrite makes one
API call per question.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg
from pgvector import Vector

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
from policyqa.evals.retrieval import K, count_matching_chunks, hit_rank, memoised
from policyqa.ingest.embed import Embedder, get_embedder
from policyqa.llm import get_client
from policyqa.logs import configure_logging
from policyqa.retrieval.rerank import get_reranker
from policyqa.retrieval.retrieve import RetrievalDeps, Rewriter, retrieve
from policyqa.retrieval.rewrite import claude_rewriter

# Number every chunk the audience may see by distance to the text, then keep the best label.
# Ties break by chunk id so the answer does not change between runs.
DEEP_RANK_SQL = """
    select min(ranked.position)
    from (
        select row_number() over (order by c.embedding <=> %s, c.id) as position,
               c.id
        from chunks c
        join documents d on d.id = c.document_id
        where d.audience = any(%s)
    ) ranked
    where ranked.id = any(%s)
"""


def deep_rank(
    conn: psycopg.Connection,
    embedder: Embedder,
    text: str,
    expected: Sequence[Expected],
    audiences: Sequence[str] = ("all",),
) -> int | None:
    """1-based position of the best labelled chunk among all chunks the audience may see.

    Unlike the retrieval modes this has no candidate limit, so it shows whether a miss is a
    near miss (rank 9) or a far one (rank 400). None when no chunk carries a label.
    """
    vector = Vector(embedder.embed_query(text))
    wanted = [chunk_id for label in expected for chunk_id in matching_chunk_ids(conn, label)]
    row = conn.execute(DEEP_RANK_SQL, (vector, list(audiences), wanted)).fetchone()
    return row[0] if row else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Explain missed questions.")
    parser.add_argument("--set", type=Path, required=True, help="question file")
    parser.add_argument("--id", action="append", help="question id; repeat for several")
    parser.add_argument("--rewrite", action="store_true", help="also rewrite (one API call each)")
    parser.add_argument(
        "--role",
        choices=list(ROLE_AUDIENCES),
        default=EVAL_ROLE,
        help="look only at the documents this role may see (default: manager)",
    )
    return parser


def show(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def explain(
    conn: psycopg.Connection,
    deps: RetrievalDeps,
    q: LabelledQuestion,
    rewriter: Rewriter | None,
    audiences: Sequence[str] = ROLE_AUDIENCES[EVAL_ROLE],
) -> list[str]:
    """One table row: chunks, deep rank of the question, then the rewrite columns."""
    settings = get_settings()
    embedder = deps.embedder
    row = [q.id, str(count_matching_chunks(conn, q.expected))]
    row.append(show(deep_rank(conn, embedder, q.question, q.expected, audiences)))
    if rewriter is None:
        return [*row, "n/a", "n/a"]
    rewrite = rewriter(q.question)
    row.append(show(deep_rank(conn, embedder, rewrite, q.expected, audiences)))
    top = retrieve(
        conn,
        deps,
        q.question,
        settings.retrieval_mode,
        K,
        audiences,
        settings.retrieval_candidates,
        follow=settings.follow_passages,
        whole_policies=settings.whole_policies,
    )
    return [*row, show(hit_rank(top, q.expected, q.all_needed))]


WIDTHS = (6, 7, 9, 10, 26)


def print_row(cells: Sequence[str]) -> None:
    print("".join(f"{cell:>{width}}" for cell, width in zip(cells, WIDTHS, strict=True)))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, sys.stderr)
    try:
        questions = load_questions(args.set)
    except ValueError as error:
        print(f"error: {error}")
        return 1
    chosen = [q for q in questions if q.expected and (not args.id or q.id in args.id)]
    unknown = set(args.id or []) - {q.id for q in chosen}
    if unknown:
        print(f"error: no answerable question with id {', '.join(sorted(unknown))}")
        return 1

    usage = {"input": 0, "output": 0}

    def tally(input_tokens: int, output_tokens: int) -> None:
        usage["input"] += input_tokens
        usage["output"] += output_tokens

    # Memoised, so the rewrite shown in the table is the one the retrieval used: one call each.
    rewriter = None
    if args.rewrite:
        rewriter, _ = memoised(claude_rewriter(get_client(), settings.rewrite_model, tally))
    reranker = get_reranker() if "rerank" in settings.retrieval_mode.split("+") else None
    deps = RetrievalDeps(get_embedder(), reranker, rewriter)
    print(f"role: {args.role}")
    print_row(["id", "chunks", "deep(q)", "deep(rw)", f"sent {settings.retrieval_mode}"])
    with connect() as conn:
        for q in chosen:
            print_row(explain(conn, deps, q, rewriter, ROLE_AUDIENCES[args.role]))
    if args.rewrite:
        cost = dollars(settings.rewrite_model, usage["input"], usage["output"])
        print(f"\nrewrite tokens: {usage['input']} in, {usage['output']} out, dollars: {cost}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
