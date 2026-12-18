import hashlib

import httpx
import pytest

from policyqa.ingest.fetch import ManifestEntry, fetch_document, load_manifest

ENTRY = ManifestEntry(
    id="hand-hygiene",
    title="Hand Hygiene",
    publisher="Example Health",
    url="https://example.org/hand-hygiene.pdf",
    format="pdf",
)


def client_returning(body: bytes, status: int = 200) -> httpx.Client:
    """An httpx client that answers every request with `body`; no network involved."""
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, content=body))
    )


def test_load_manifest_returns_entries(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n"
        "  - id: hand-hygiene\n"
        "    title: Hand Hygiene\n"
        "    publisher: Example Health\n"
        "    url: https://example.org/hand-hygiene.pdf\n"
        "    format: pdf\n"
    )
    assert load_manifest(manifest) == [ENTRY]  # audience defaults to "all"


def test_load_manifest_rejects_duplicate_ids(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    one = "  - {id: a, title: T, publisher: P, url: 'https://example.org/a', format: html}\n"
    manifest.write_text("documents:\n" + one + one)
    with pytest.raises(ValueError, match="a"):
        load_manifest(manifest)


def test_first_fetch_writes_the_file(tmp_path):
    result = fetch_document(ENTRY, tmp_path, client_returning(b"policy text"))
    assert result.status == "new"
    assert result.path == tmp_path / "hand-hygiene.pdf"
    assert result.path.read_bytes() == b"policy text"
    assert result.sha256 == hashlib.sha256(b"policy text").hexdigest()


def test_same_content_is_unchanged(tmp_path):
    fetch_document(ENTRY, tmp_path, client_returning(b"policy text"))
    again = fetch_document(ENTRY, tmp_path, client_returning(b"policy text"))
    assert again.status == "unchanged"


def test_different_content_is_changed_and_overwritten(tmp_path):
    fetch_document(ENTRY, tmp_path, client_returning(b"version 1"))
    result = fetch_document(ENTRY, tmp_path, client_returning(b"version 2"))
    assert result.status == "changed"
    assert result.path.read_bytes() == b"version 2"


def test_http_error_raises_and_writes_nothing(tmp_path):
    with pytest.raises(httpx.HTTPStatusError):
        fetch_document(ENTRY, tmp_path, client_returning(b"not found", status=404))
    assert list(tmp_path.iterdir()) == []
