import hashlib

import httpx
import pytest

from policyqa.ingest.fetch import ManifestEntry, fetch_all, fetch_document, load_manifest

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
        "    audience: all\n"
    )
    assert load_manifest(manifest) == [ENTRY]


def test_load_manifest_rejects_duplicate_ids(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    one = (
        "  - {id: a, title: T, publisher: P, url: 'https://example.org/a', format: html,"
        " audience: all}\n"
    )
    manifest.write_text("documents:\n" + one + one)
    with pytest.raises(ValueError, match="a"):
        load_manifest(manifest)


def test_first_fetch_writes_the_file(tmp_path):
    result = fetch_document(ENTRY, tmp_path, client_returning(b"%PDF policy text"))
    assert result.status == "new"
    assert result.path == tmp_path / "hand-hygiene.pdf"
    assert result.path.read_bytes() == b"%PDF policy text"
    assert result.sha256 == hashlib.sha256(b"%PDF policy text").hexdigest()


def test_same_content_is_unchanged(tmp_path):
    fetch_document(ENTRY, tmp_path, client_returning(b"%PDF policy text"))
    again = fetch_document(ENTRY, tmp_path, client_returning(b"%PDF policy text"))
    assert again.status == "unchanged"


def test_different_content_is_changed_and_overwritten(tmp_path):
    fetch_document(ENTRY, tmp_path, client_returning(b"%PDF version 1"))
    result = fetch_document(ENTRY, tmp_path, client_returning(b"%PDF version 2"))
    assert result.status == "changed"
    assert result.path.read_bytes() == b"%PDF version 2"


def test_http_error_raises_and_writes_nothing(tmp_path):
    with pytest.raises(httpx.HTTPStatusError):
        fetch_document(ENTRY, tmp_path, client_returning(b"not found", status=404))
    assert list(tmp_path.iterdir()) == []


def test_pdf_entry_with_html_body_raises_and_writes_nothing(tmp_path):
    with pytest.raises(ValueError):
        fetch_document(ENTRY, tmp_path, client_returning(b"<html>Access denied</html>"))
    assert list(tmp_path.iterdir()) == []


def test_fetch_all_continues_after_a_failure(tmp_path):
    first = ManifestEntry("first", "First", "P", "https://example.org/first", "html")
    second = ManifestEntry("second", "Second", "P", "https://example.org/second", "html")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/first":
            return httpx.Response(500)
        return httpx.Response(200, content=b"<html>ok</html>")

    client = httpx.Client(transport=httpx.MockTransport(answer))
    results, failures = fetch_all([first, second], tmp_path, client)
    assert [r.entry.id for r in results] == ["second"]
    assert [entry.id for entry, _ in failures] == ["first"]


def test_load_manifest_rejects_unknown_format(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n"
        "  - {id: a, title: T, publisher: P, url: 'https://example.org/a', format: docx,"
        " audience: all}\n"
    )
    with pytest.raises(ValueError, match="docx"):
        load_manifest(manifest)


def test_load_manifest_reads_the_optional_withdrawn_field(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n"
        "  - {id: a, title: T, publisher: P, url: 'https://example.org/a', format: pdf,"
        " audience: all, withdrawn: '2026-01-01: taken down'}\n"
        "  - {id: b, title: T, publisher: P, url: 'https://example.org/b', format: pdf,"
        " audience: all}\n"
    )
    first, second = load_manifest(manifest)
    assert first.withdrawn == "2026-01-01: taken down"
    assert second.withdrawn is None


@pytest.mark.parametrize("value", ["''", "5", "[x]"])
def test_load_manifest_rejects_a_withdrawn_field_that_is_not_a_non_empty_string(tmp_path, value):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n"
        f"  - {{id: a, title: T, publisher: P, url: 'https://example.org/a', format: pdf,"
        f" audience: all, withdrawn: {value}}}\n"
    )
    with pytest.raises(ValueError, match="withdrawn"):
        load_manifest(manifest)


def test_fetch_all_skips_a_withdrawn_entry_without_calling_the_client(tmp_path):
    withdrawn = ManifestEntry("gone", "Gone", "P", "https://example.org/gone", "pdf", "all", "x")
    calls: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(answer))
    results, failures = fetch_all([withdrawn], tmp_path, client)
    assert (results, failures, calls) == ([], [], [])


def test_a_normal_entry_whose_fetch_fails_is_still_a_failure(tmp_path):
    results, failures = fetch_all([ENTRY], tmp_path, client_returning(b"", status=404))
    assert results == []
    assert [entry.id for entry, _ in failures] == ["hand-hygiene"]


def test_load_manifest_rejects_an_unknown_audience(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n  - id: a\n    title: A\n    publisher: P\n    url: https://x/a\n"
        "    format: pdf\n    audience: staff\n"
    )
    with pytest.raises(ValueError, match="a: .*audience"):
        load_manifest(manifest)


def test_load_manifest_rejects_a_missing_audience(tmp_path):
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        "documents:\n  - id: a\n    title: A\n    publisher: P\n    url: https://x/a\n"
        "    format: pdf\n"
    )
    with pytest.raises(ValueError, match="a: missing audience"):
        load_manifest(manifest)
