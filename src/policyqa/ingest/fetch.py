"""Download the documents listed in the manifest into the data directory.

Run with:  make fetch   (or: uv run python -m policyqa.ingest.fetch)

The fetcher identifies itself honestly. If a site refuses that, the refusal is logged and
the document is skipped; we do not pretend to be a browser.
"""

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

import httpx
import yaml

from policyqa.config import get_settings
from policyqa.logs import configure_logging, get_logger

USER_AGENT = "policyqa-ingest/0.1"
AUDIENCES = ("all", "clinical", "management")
log = get_logger(__name__)


@dataclass(frozen=True)
class ManifestEntry:
    id: str
    title: str
    publisher: str
    url: str
    format: Literal["pdf", "html"]
    audience: str = "all"
    withdrawn: str | None = None  # date and reason; the publisher removed it, so never fetch
    file: Path | None = None  # one of our own files (ingest/own.py): read where it is

    def path(self, data_dir: Path) -> Path:
        """Where this document's file is, or will be once fetched."""
        return self.file or data_dir / f"{self.id}.{self.format}"


@dataclass(frozen=True)
class FetchResult:
    entry: ManifestEntry
    path: Path
    sha256: str
    status: Literal["new", "changed", "unchanged"]


def make_client() -> httpx.Client:
    """An HTTP client that follows redirects (CMS and CDC move files) and says who we are."""
    return httpx.Client(follow_redirects=True, timeout=60.0, headers={"User-Agent": USER_AGENT})


def load_manifest(path: Path) -> list[ManifestEntry]:
    """Read the manifest YAML and return its `documents` as ManifestEntry objects.

    Raise ValueError if two entries share an id, an entry's format is not pdf or html, its
    audience is missing or is not all, clinical or management (it is an access field, so
    there is no default), or its optional `withdrawn` is not a non-empty string.
    Extra keys on an entry (such as notes) are ignored, so candidates.yaml also loads.
    """
    raw = yaml.safe_load(path.read_text()) or {}
    allowed_formats = get_args(ManifestEntry.__annotations__["format"])
    entries: list[ManifestEntry] = []
    seen: set[str] = set()
    for item in raw.get("documents") or []:
        if item["id"] in seen:
            raise ValueError(f"duplicate document id: {item['id']}")
        if item["format"] not in allowed_formats:
            raise ValueError(f"{item['id']}: unknown format {item['format']!r}")
        if "audience" not in item:
            raise ValueError(f"{item['id']}: missing audience (use {AUDIENCES})")
        audience = item["audience"]
        if audience not in AUDIENCES:
            raise ValueError(f"{item['id']}: unknown audience {audience!r} (use {AUDIENCES})")
        withdrawn = item.get("withdrawn")
        if "withdrawn" in item and (not isinstance(withdrawn, str) or not withdrawn.strip()):
            raise ValueError(f"{item['id']}: withdrawn must be a non-empty string")
        seen.add(item["id"])
        entries.append(
            ManifestEntry(
                id=item["id"],
                title=item["title"],
                publisher=item["publisher"],
                url=item["url"],
                format=item["format"],
                audience=audience,
                withdrawn=withdrawn,
            )
        )
    return entries


def fetch_document(entry: ManifestEntry, data_dir: Path, client: httpx.Client) -> FetchResult:
    """Download one document to data_dir/<id>.<format> and report what happened.

    - status "new": no file was there before
    - status "changed": a file was there and its sha256 differs; overwrite it
    - status "unchanged": a file was there with the same sha256; leave it alone
    A non-2xx response raises httpx.HTTPStatusError and writes nothing. A pdf entry whose
    body is not a PDF (servers often send an HTML error page with status 200) raises
    ValueError and writes nothing, so a bad download never replaces a good file.
    """
    response = client.get(entry.url)
    response.raise_for_status()
    body = response.content
    if entry.format == "pdf" and not body.startswith(b"%PDF"):
        raise ValueError(f"{entry.id}: expected a PDF but the body does not start with %PDF")

    sha256 = hashlib.sha256(body).hexdigest()
    path = entry.path(data_dir)
    if not path.exists():
        status = "new"
    elif hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
        return FetchResult(entry, path, sha256, "unchanged")
    else:
        status = "changed"

    data_dir.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return FetchResult(entry, path, sha256, status)


def fetch_all(
    entries: list[ManifestEntry], data_dir: Path, client: httpx.Client
) -> tuple[list[FetchResult], list[tuple[ManifestEntry, str]]]:
    """Fetch every entry in order, one at a time. One bad document must not stop the rest.

    Returns the successful results and, separately, each failed entry with the reason.
    A withdrawn entry is never requested and is not a failure; its local copy is used as is.
    """
    results: list[FetchResult] = []
    failures: list[tuple[ManifestEntry, str]] = []
    for entry in entries:
        if entry.withdrawn:
            log.warning("fetch_skipped_withdrawn", extra={"doc_id": entry.id})
            continue
        try:
            results.append(fetch_document(entry, data_dir, client))
        except (httpx.HTTPError, ValueError) as error:
            failures.append((entry, str(error)))
    return results, failures


def main() -> int:
    """Fetch every manifest entry. Log one line per document. Return a process exit code:
    0 if every document was fetched, 1 if any failed (but keep going after a failure).
    """
    settings = get_settings()
    configure_logging(settings.log_level)
    # httpx logs every request at INFO; our one line per document is enough.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    entries = load_manifest(settings.manifest_path)
    with make_client() as client:
        results, failures = fetch_all(entries, settings.data_dir, client)
    for result in results:
        log.info(
            "fetched",
            extra={
                "doc_id": result.entry.id,
                "status": result.status,
                "bytes": result.path.stat().st_size,
                "sha256": result.sha256,
            },
        )
    for entry, reason in failures:
        log.error("fetch failed", extra={"doc_id": entry.id, "status": "failed", "error": reason})
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
