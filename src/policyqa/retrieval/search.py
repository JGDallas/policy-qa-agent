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
from typing import Literal

import psycopg
from pgvector import Vector

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.ingest.embed import Embedder, get_embedder
from policyqa.logs import configure_logging

PREVIEW_CHARS = 300

# What a Passage is made of, in this order: `_passage`.
PASSAGE_COLUMNS = """c.id, d.id, d.title, d.publisher, d.source_url, c.section_path, c.page, c.text,
           (select count(*) from chunks where document_id = d.id)"""

# `<=>` is pgvector's cosine distance (0 = identical direction, 2 = opposite). The %s that
# follows each vector is filled in by psycopg, never by string formatting.
SEARCH_SQL = f"""
    select {PASSAGE_COLUMNS},
           c.embedding <=> %s as distance
    from chunks c
    join documents d on d.id = c.document_id
    where d.audience = any(%s)
    order by c.embedding <=> %s
    limit %s
"""

# Keyword search. plainto_tsquery turns any text into a safe query of word stems joined by
# AND (punctuation and stop words like "the" are dropped, never an error); swapping AND for
# OR means a passage matches if it has any of the words, and ts_rank_cd ranks the ones with
# more of them, closer together, higher. A question made only of stop words becomes an empty
# query, which matches nothing.
KEYWORD_SQL = f"""
    select {PASSAGE_COLUMNS},
           ts_rank_cd(c.fts, q.tsq) as rank
    from chunks c
    join documents d on d.id = c.document_id
    cross join (
        select replace(plainto_tsquery('english', %s)::text, ' & ', ' | ')::tsquery as tsq
    ) q
    where d.audience = any(%s) and c.fts @@ q.tsq
    order by rank desc, c.id
    limit %s
"""

# The passage a number of places on from each given one, if it is in the same document and section.
# Results keep the order of the given ids.
ADJACENT_SQL = f"""
    select {PASSAGE_COLUMNS}
    from chunks given
    join chunks c on c.document_id = given.document_id
                 and c.ordinal = given.ordinal + %s
                 and c.section_path = given.section_path
    join documents d on d.id = c.document_id
    where given.id = any(%s) and c.id <> all(%s) and d.audience = any(%s)
    order by array_position(%s::bigint[], given.id)
"""

# Every other passage of some documents, one document after another, each in reading order.
REST_SQL = f"""
    select {PASSAGE_COLUMNS}
    from chunks c
    join documents d on d.id = c.document_id
    where d.id = any(%s) and c.id <> all(%s) and d.audience = any(%s)
    order by array_position(%s::text[], d.id), c.ordinal
"""

SHORT_DOCUMENTS_SQL = """
    select document_id from chunks
    where document_id = any(%s)
    group by document_id
    having sum(length(text)) <= %s
"""


@dataclass(frozen=True)
class Passage:
    chunk_id: int  # chunks.id, the key that lets two searches' results be matched up
    document_id: str
    title: str
    publisher: str
    source_url: str
    section_path: str
    page: int | None
    text: str
    # Scale depends on the producer: cosine similarity (search), ts_rank_cd (keyword_search)
    # or a fused rank score (rrf). Only compare scores that came from the same list.
    score: float
    document_passages: int = 0  # how many its document has in all; 0 if nobody counted them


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
    return [_passage(row[:-1], score=1.0 - row[-1]) for row in rows]


def keyword_search(
    conn: psycopg.Connection,
    query: str,
    k: int = 5,
    audiences: Sequence[str] = ("all",),
) -> list[Passage]:
    """Return the k passages sharing the most words with the question, best first.

    Complements `search`: embeddings blur rare exact terms (a form number, a drug name) that
    a word match finds reliably.
    """
    if not query.strip():
        raise ValueError("the question is empty")
    rows = conn.execute(KEYWORD_SQL, (query, list(audiences), k)).fetchall()
    return [_passage(row[:-1], score=row[-1]) for row in rows]


def adjacent(
    conn: psycopg.Connection,
    passages: Sequence[Passage],
    step: Literal[1, -1],
    already: Sequence[Passage],
    audiences: Sequence[str] = ("all",),
) -> list[Passage]:
    """The next (1) or previous (-1) passage of the same section for each given one, leaving out
    those in `already`.

    A long section is stored as several passages, and a rule is often stated in the first and
    finished in the second ("notify the patient", then "within 60 days"). Score is 0: these are
    here for their position, not for matching the question.
    """
    ids, seen = [p.chunk_id for p in passages], [p.chunk_id for p in already]
    rows = conn.execute(ADJACENT_SQL, (step, ids, seen, list(audiences), ids)).fetchall()
    return [_passage(row, score=0.0) for row in rows]


def short_documents(
    conn: psycopg.Connection, document_ids: Sequence[str], max_chars: int
) -> set[str]:
    """Those of the given documents whose whole text is at most `max_chars` long."""
    rows = conn.execute(SHORT_DOCUMENTS_SQL, (list(document_ids), max_chars)).fetchall()
    return {document_id for (document_id,) in rows}


def rest_of_documents(
    conn: psycopg.Connection,
    document_ids: Sequence[str],
    already: Sequence[Passage],
    audiences: Sequence[str] = ("all",),
) -> list[Passage]:
    """All passages of these documents that are not in `already`, in the order given.

    Score is 0: they are here to complete the document, not for matching the question.
    """
    ids, seen = list(document_ids), [p.chunk_id for p in already]
    rows = conn.execute(REST_SQL, (ids, seen, list(audiences), ids)).fetchall()
    return [_passage(row, score=0.0) for row in rows]


def _passage(row: Sequence, score: float) -> Passage:
    """The one place a database row becomes a Passage, so both searches agree on its shape."""
    chunk_id, doc_id, title, publisher, url, section_path, page, text, document_passages = row
    return Passage(
        chunk_id=chunk_id,
        document_id=doc_id,
        title=title,
        publisher=publisher,
        source_url=url,
        section_path=section_path,
        page=page,
        text=text,
        score=score,
        document_passages=document_passages,
    )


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
    configure_logging(get_settings().log_level, sys.stderr)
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
