"""Download the documents listed in the manifest into the data directory.

Run with:  make fetch   (or: uv run python -m policyqa.ingest.fetch)

Your part: the three functions marked TODO. The tests in tests/test_fetch.py describe
exactly what each must do; make them pass one at a time with `make test`.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx


@dataclass(frozen=True)
class ManifestEntry:
    id: str
    title: str
    publisher: str
    url: str
    format: Literal["pdf", "html"]
    audience: str = "all"


@dataclass(frozen=True)
class FetchResult:
    entry: ManifestEntry
    path: Path
    sha256: str
    status: Literal["new", "changed", "unchanged"]


def load_manifest(path: Path) -> list[ManifestEntry]:
    """Read the manifest YAML and return its `documents` as ManifestEntry objects.

    Raise ValueError if two entries share an id.
    """
    raise NotImplementedError("TODO (you): load_manifest")


def fetch_document(entry: ManifestEntry, data_dir: Path, client: httpx.Client) -> FetchResult:
    """Download one document to data_dir/<id>.<format> and report what happened.

    - status "new": no file was there before
    - status "changed": a file was there and its sha256 differs; overwrite it
    - status "unchanged": a file was there with the same sha256; leave it alone
    A non-2xx response raises httpx.HTTPStatusError and writes nothing.
    """
    raise NotImplementedError("TODO (you): fetch_document")


def main() -> int:
    """Fetch every manifest entry. Log one line per document. Return a process exit code:
    0 if every document was fetched, 1 if any failed (but keep going after a failure).
    """
    raise NotImplementedError("TODO (you): main")


if __name__ == "__main__":
    raise SystemExit(main())
