"""Find the passages that best match a question.

Usage:
    make search q="how often must hands be cleaned"
    uv run python -m policyqa.retrieval.search "how often must hands be cleaned" -k 3 --json

    from policyqa.retrieval.search import search
    passages = search(conn, get_embedder(), "how often must hands be cleaned")

The question is embedded with the same model as the passages; Postgres then returns the
passages nearest to it by cosine distance. A higher score means a closer match.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass

import psycopg
from pgvector import Vector

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.ingest.embed import Embedder, get_embedder
from policyqa.logs import configure_logging

PREVIEW_CHARS = 300

# `<=>` is pgvector's cosine distance (0 = identical direction, 2 = opposite). The %s that
# follows each vector is filled in by psycopg, never by string formatting.
SEARCH_SQL = """
    select d.id, d.title, d.publisher, d.source_url, c.section_path, c.page, c.text,
           c.embedding <=> %s as distance
    from chunks c
    join documents d on d.id = c.document_id
    where d.audience = any(%s)
    order by c.embedding <=> %s
    limit %s
"""


@dataclass(frozen=True)
class Passage:
    document_id: str
    title: str
    publisher: str
    source_url: str
    section_path: str
    page: int | None
    text: str
    score: float  # cosine similarity, 1.0 is identical


def search(
    conn: psycopg.Connection,
    embedder: Embedder,
    query: str,
    k: int = 5,
    audiences: Sequence[str] = ("all",),
) -> list[Passage]:
    """Return the k passages closest to the question, best first.

    Only documents whose audience is listed are searched: this is the hook that role-based
    access will use in week 4, so a restricted document can never be returned by accident.
    """
    if not query.strip():
        raise ValueError("the question is empty")
    # Vector tells psycopg to send a pgvector value, not a plain float array.
    vector = Vector(embedder.embed_query(query))
    rows = conn.execute(SEARCH_SQL, (vector, list(audiences), vector, k)).fetchall()
    return [
        Passage(
            document_id=doc_id,
            title=title,
            publisher=publisher,
            source_url=url,
            section_path=section_path,
            page=page,
            text=text,
            score=1.0 - distance,
        )
        for doc_id, title, publisher, url, section_path, page, text, distance in rows
    ]


def format_passage(rank: int, passage: Passage) -> str:
    """One passage as a person reads it in a terminal."""
    page = f" (page {passage.page})" if passage.page is not None else ""
    preview = " ".join(passage.text.split())[:PREVIEW_CHARS]
    return (
        f"{rank}. [{passage.score:.3f}] {passage.title}\n"
        f"   {passage.section_path}{page}\n"
        f"   {passage.source_url}\n"
        f"   {preview}\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search the policy passages.")
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5, help="how many passages to return")
    parser.add_argument("--json", action="store_true", help="print full passages as JSON")
    args = parser.parse_args(argv)

    if not args.question.strip():
        # Checked before connecting, so an empty question never needs the database.
        print("error: the question is empty", file=sys.stderr)
        return 2
    configure_logging(get_settings().log_level)
    with connect() as conn:
        passages = search(conn, get_embedder(), args.question, k=args.k)
    if args.json:
        print(json.dumps([asdict(p) for p in passages], indent=2))
    elif not passages:
        print("No passages found.")
    else:
        print("\n".join(format_passage(i, p) for i, p in enumerate(passages, start=1)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
