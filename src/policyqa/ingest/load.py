"""Write one document and its chunks to Postgres.

Usage:
    with connect() as conn:
        if not document_is_current(conn, entry.id, sha256):
            load_document(conn, entry, sha256, fetched_at, chunks, embeddings)
"""

from datetime import datetime

import psycopg
from pgvector import Vector

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import ManifestEntry


def document_is_current(conn: psycopg.Connection, doc_id: str, sha256: str) -> bool:
    """True when this exact content is already loaded. A document row with no chunks (an
    interrupted run) does not count, so it gets loaded again.
    """
    row = conn.execute(
        """
        select exists (
            select 1 from documents d
            where d.id = %s and d.sha256 = %s
              and exists (select 1 from chunks c where c.document_id = d.id)
        )
        """,
        (doc_id, sha256),
    ).fetchone()
    return bool(row[0])


def load_document(
    conn: psycopg.Connection,
    entry: ManifestEntry,
    sha256: str,
    fetched_at: datetime,
    chunks: list[Chunk],
    embeddings: list[list[float]],
) -> None:
    """Replace a document and its chunks in one transaction.

    If anything fails midway, the old rows are still there: a half-loaded document would
    answer questions from a mix of old and new text.
    """
    if len(chunks) != len(embeddings):
        raise ValueError(f"{len(chunks)} chunks but {len(embeddings)} embeddings")
    with conn.transaction():
        conn.execute(
            """
            insert into documents (id, title, publisher, source_url, format, audience,
                                   sha256, fetched_at)
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (id) do update set
                title = excluded.title, publisher = excluded.publisher,
                source_url = excluded.source_url, format = excluded.format,
                audience = excluded.audience, sha256 = excluded.sha256,
                fetched_at = excluded.fetched_at
            """,
            (
                entry.id, entry.title, entry.publisher, entry.url, entry.format,
                entry.audience, sha256, fetched_at,
            ),
        )  # fmt: skip
        conn.execute("delete from chunks where document_id = %s", (entry.id,))
        with conn.cursor() as cur:
            cur.executemany(
                """
                insert into chunks (document_id, ordinal, section_path, section_title, page,
                                    text, embedding)
                values (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (entry.id, c.ordinal, c.section_path, c.section_title, c.page, c.text,
                     Vector(embedding))
                    for c, embedding in zip(chunks, embeddings, strict=True)
                ],
            )  # fmt: skip


def sync_metadata(conn: psycopg.Connection, entry: ManifestEntry) -> bool:
    """Copy the manifest's title, publisher, url, format and audience onto an existing row.

    Return True when the row changed. Chunks and embeddings are untouched, so a retagged
    audience reaches the database without re-embedding.
    """
    cur = conn.execute(
        """
        update documents set title = %s, publisher = %s, source_url = %s, format = %s,
                             audience = %s
        where id = %s
          and (title, publisher, source_url, format, audience)
              is distinct from (%s, %s, %s, %s, %s)
        """,
        (
            entry.title, entry.publisher, entry.url, entry.format, entry.audience, entry.id,
            entry.title, entry.publisher, entry.url, entry.format, entry.audience,
        ),
    )  # fmt: skip
    return cur.rowcount > 0


def prune_removed(conn: psycopg.Connection, keep_ids: set[str]) -> list[str]:
    """Delete documents whose id is not in `keep_ids` (their chunks go with them, by the
    foreign key's on delete cascade). Return the deleted ids.

    Only call this with every id in the manifest: a partial list would delete the rest.
    An empty set is refused: it would delete everything (an empty manifest file does this).
    """
    if not keep_ids:
        raise ValueError("refusing to prune: the manifest lists no documents")
    rows = conn.execute(
        "delete from documents where id <> all(%s) returning id", (sorted(keep_ids),)
    ).fetchall()
    return sorted(row[0] for row in rows)
