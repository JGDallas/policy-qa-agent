"""The ingest pipeline: fetch, extract, chunk, embed, load.

Run with:  make ingest   (or: uv run python -m policyqa.ingest [--skip-fetch])

Running it twice is safe. A document whose extracted text is unchanged is logged `current`
and left alone (its title, publisher, url, format and audience still follow the manifest);
one whose text changed has its chunks replaced. Documents no longer in the manifest are
deleted. The exit code is 1 if any document failed, but a failure never stops the other documents.
"""

import argparse
import hashlib
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from policyqa.config import get_settings
from policyqa.db import connect
from policyqa.ingest.chunk import chunk_blocks
from policyqa.ingest.embed import Embedder, get_embedder, passage_text
from policyqa.ingest.extract import Block, extract
from policyqa.ingest.fetch import ManifestEntry, fetch_all, load_manifest, make_client
from policyqa.ingest.load import document_is_current, load_document, prune_removed, sync_metadata
from policyqa.logs import configure_logging, get_logger

log = get_logger(__name__)


def content_sha256(blocks: list[Block]) -> str:
    """Hash the extracted text, not the file. Some HTML pages change bytes on every fetch
    (timestamps, tokens) while saying the same thing; hashing the file would re-embed them
    on every run.
    """
    joined = "\n".join(block.text for block in blocks)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def ingest_document(
    conn: psycopg.Connection, entry: ManifestEntry, data_dir: Path, embedder: Embedder
) -> tuple[str, int]:
    """Process one document. Return (status, chunk count); raise if it cannot be loaded.

    A current document gets its metadata synced from the manifest. If extraction fails
    (such as a missing local file) that sync is skipped and waits for the next good run.
    """
    path = data_dir / f"{entry.id}.{entry.format}"
    blocks = extract(path, entry.format)
    sha256 = content_sha256(blocks)
    if document_is_current(conn, entry.id, sha256):
        if sync_metadata(conn, entry):
            log.info("metadata_updated", extra={"doc_id": entry.id})
        return "current", 0
    chunks = chunk_blocks(blocks, entry.title)
    if not chunks:
        # Typically a scanned PDF: pages are images, so there is no text to read.
        raise ValueError("no text could be extracted (a scanned PDF?)")
    embeddings = embedder.embed_passages([passage_text(entry.title, c) for c in chunks])
    fetched_at = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    load_document(conn, entry, sha256, fetched_at, chunks, embeddings)
    return "loaded", len(chunks)


def run_one(
    conn: psycopg.Connection, entry: ManifestEntry, data_dir: Path, embedder: Embedder
) -> str:
    """Run one document and log one line about it. Return its status."""
    started = time.monotonic()
    status, chunks, error = "failed", 0, None
    try:
        status, chunks = ingest_document(conn, entry, data_dir, embedder)
    except Exception as exc:  # noqa: BLE001 - one bad document must not stop the others
        error = f"{type(exc).__name__}: {exc}"
    conn.commit()  # end this document's transaction so a later crash cannot undo it
    log.info(
        "document",
        extra={
            "doc_id": entry.id,
            "status": status,
            "chunks": chunks,
            "seconds": round(time.monotonic() - started, 2),
            "error": error,
        },
    )
    return status


def fetch_step(entries: list[ManifestEntry], data_dir: Path) -> set[str]:
    """Download the files. Return the ids that failed so the pipeline skips them."""
    with make_client() as client:
        _, failures = fetch_all(entries, data_dir, client)
    for entry, reason in failures:
        log.error("document", extra={"doc_id": entry.id, "status": "failed", "error": reason})
    return {entry.id for entry, _ in failures}


def ingest_entries(
    conn: psycopg.Connection,
    entries: list[ManifestEntry],
    data_dir: Path,
    embedder: Embedder,
    fetch_failed: set[str],
) -> int:
    """Run every entry that was fetched. Return the failure count, fetch failures included.

    A withdrawn entry has no download to refresh, so a missing local copy is a warning, not
    a failure: nothing we could fix by running again.
    """
    statuses = []
    for entry in entries:
        if entry.id in fetch_failed:
            continue
        path = data_dir / f"{entry.id}.{entry.format}"
        if entry.withdrawn and not path.exists():
            log.warning("withdrawn_document_missing", extra={"doc_id": entry.id})
            continue
        statuses.append(run_one(conn, entry, data_dir, embedder))
    log.info(
        "ingest finished",
        extra={
            "loaded": statuses.count("loaded"),
            "current": statuses.count("current"),
            "failed": len(fetch_failed) + statuses.count("failed"),
        },
    )
    return len(fetch_failed) + statuses.count("failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch, chunk, embed and load the corpus.")
    parser.add_argument("--skip-fetch", action="store_true", help="use files already in data/")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per document is enough
    entries = load_manifest(settings.manifest_path)
    fetch_failed = set() if args.skip_fetch else fetch_step(entries, settings.data_dir)

    embedder = get_embedder()
    with connect() as conn:
        # Audience is an access field: sync it for every entry first, so a fetch failure,
        # a withdrawn entry or an extraction failure cannot leave an old value in place.
        for entry in entries:
            if sync_metadata(conn, entry):
                log.info("metadata_updated", extra={"doc_id": entry.id})
        conn.commit()
        failed = ingest_entries(conn, entries, settings.data_dir, embedder, fetch_failed)
        # Every run reads the whole manifest, so anything missing from it was removed.
        for doc_id in prune_removed(conn, {entry.id for entry in entries}):
            log.info("document_removed", extra={"doc_id": doc_id})
        conn.commit()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
