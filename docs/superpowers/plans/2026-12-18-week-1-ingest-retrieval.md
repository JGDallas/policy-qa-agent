# Week 1: Ingestion and Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make up`, `make ingest` and `make search q="..."` return passages with document and section from about 30 public policy documents.

**Architecture:** A pipeline of small pure steps: fetch (manifest to files), extract (file to blocks with headings), chunk (blocks to passages that keep their section path), embed (local model), load (Postgres + pgvector), then search (embed the question, nearest passages by cosine distance). Everything that touches the network, the model or the database sits behind a thin function so the logic is tested without them.

**Tech Stack:** Python 3.12, uv, httpx, pypdf, beautifulsoup4, fastembed (`BAAI/bge-small-en-v1.5`, 384 dimensions), psycopg 3, pgvector, pytest, ruff.

**Spec:** `docs/design.md`

## Global Constraints

- No patient data or protected health information anywhere, including tests and fixtures.
- Fetched documents are never committed. `data/` stays ignored. Test fixtures are synthetic text written for the test, never copied from a fetched document.
- New dependencies allowed: `pypdf`, `beautifulsoup4`, `fastembed`. Add with `uv add`. Nothing else without asking.
- Before calling a library API you have not used in this repo, confirm it exists (`uv run python -c "help(...)"` or the installed source). Do not write calls from memory.
- Configuration only through `policyqa.config.Settings` (environment variables). Logs only through `policyqa.logs` with fields in `extra`. `print` only for CLI output a person reads.
- SQL is parametrized (`%s`); never build SQL with f-strings or concatenation.
- Type hints on every function. Docstrings say why, not what. Functions stay under about 40 lines. Prefer a function to a class.
- The fetcher identifies itself honestly (`policyqa-ingest/0.1`). If a site refuses it, record the refusal; do not imitate a browser or otherwise work around the block.
- `make lint` and `make test` pass at the end of every task.
- Do not commit, push or open pull requests. Leave changes in the working tree; the lead reviews and commits.
- The owner will learn Python from this code afterwards: clarity beats cleverness.

## Review Focus

1. A server answers 200 with an HTML error page for an entry whose format is `pdf`: `fetch_document` raises and writes nothing (Task 1).
2. A scanned PDF yields no text: the pipeline logs the document as failed, loads nothing for it, continues, and exits 1 (Task 3).
3. A document with no detectable headings: every chunk still has a non-empty `section_path` (the document title) (Task 2).
4. `make ingest` run twice: no duplicate rows; a document whose sha256 changed has its chunks replaced (Task 3).
5. An empty question, or a search against an empty database: a one-line message and a sensible exit code, no traceback (Task 4).

## File map

| File | Responsibility |
| --- | --- |
| `src/policyqa/ingest/fetch.py` | manifest to files on disk (exists as stubs) |
| `src/policyqa/ingest/extract.py` | file to `Block`s: text, page, heading level |
| `src/policyqa/ingest/chunk.py` | `Block`s to `Chunk`s with section path |
| `src/policyqa/ingest/embed.py` | `Embedder` protocol and the fastembed implementation |
| `src/policyqa/ingest/load.py` | write one document and its chunks in a transaction |
| `src/policyqa/ingest/__main__.py` | the pipeline: `python -m policyqa.ingest` |
| `src/policyqa/retrieval/search.py` | question to `Passage`s; `python -m policyqa.retrieval.search` |
| `tests/conftest.py` | `conn` fixture (applies migrations, rolls back), `FakeEmbedder` |
| `corpus/manifest.yaml` | the 30 chosen documents |
| `docs/week-1-notes.md` | what was fetched, refused, and the retrieval hand check |
| `docs/walkthrough-week-1.md` | reading guide for the owner |

---

### Task 1: Fetch and the manifest

**Files:** Modify `src/policyqa/ingest/fetch.py`, `tests/test_fetch.py`, `corpus/manifest.yaml`, `src/policyqa/config.py`. Create `docs/week-1-notes.md`.

**Interfaces**
- Consumes: `ManifestEntry`, `FetchResult` (already in `fetch.py`), `get_settings()`, `configure_logging()`, `get_logger()`.
- Produces:
  - `USER_AGENT = "policyqa-ingest/0.1"`
  - `make_client() -> httpx.Client` (follows redirects, 60 s timeout, sends `USER_AGENT`)
  - `load_manifest(path: Path) -> list[ManifestEntry]`
  - `fetch_document(entry: ManifestEntry, data_dir: Path, client: httpx.Client) -> FetchResult`
  - `fetch_all(entries: list[ManifestEntry], data_dir: Path, client: httpx.Client) -> tuple[list[FetchResult], list[tuple[ManifestEntry, str]]]` (results, and failures with the reason)
  - `main() -> int`

- [ ] **Step 1:** Run `make test`; six tests in `tests/test_fetch.py` fail with `NotImplementedError`.
- [ ] **Step 2:** Add tests: `test_pdf_entry_with_html_body_raises_and_writes_nothing` (200 response, body `b"<html>Access denied</html>"`, format `pdf` raises `ValueError`, directory stays empty); `test_fetch_all_continues_after_a_failure` (two entries, the first answers 500: one result, one failure naming the first id); `test_load_manifest_rejects_unknown_format` (`format: docx` raises `ValueError`).
- [ ] **Step 3:** Implement the functions. A `pdf` body must start with `b"%PDF"`. Compute the sha256 from the downloaded bytes before touching the disk. `fetch_all` catches `httpx.HTTPError` and `ValueError` per document. `main` logs one line per document (`doc_id`, `status`, `bytes`, `sha256` or `error`) and returns 1 if any failed.
- [ ] **Step 4:** `make test` passes.
- [ ] **Step 5: Choose the manifest.** Copy `corpus/candidates.yaml` entries into a temporary manifest and run the real fetcher against all 46. Then write `corpus/manifest.yaml` with up to 30 that fetched, by this rule: at least 8 hospital documents from at least 4 organisations, at most 5 from any one organisation (the two University of Toledo publisher names count as one), the rest federal with a spread of CMS, CDC, OSHA and HHS. If fewer than 30 qualify, list fewer; do not pad. `audience: all` for every entry.
- [ ] **Step 6:** Write `docs/week-1-notes.md`, section "Fetch": counts fetched and refused, and each refused URL with its status code.
- [ ] **Step 7:** `make fetch` exits 0 against the chosen manifest; `make lint` passes.

### Task 2: Extract and chunk

**Files:** Create `src/policyqa/ingest/extract.py`, `src/policyqa/ingest/chunk.py`, `tests/test_extract.py`, `tests/test_chunk.py`.

**Interfaces**
- Produces, in `extract.py`:
  ```python
  @dataclass(frozen=True)
  class Block:
      text: str
      page: int | None           # 1-based; PDFs only
      heading_level: int | None  # 1-4 when the block is a heading

  def heading_level(line: str) -> int | None
  def blocks_from_pdf_pages(pages: list[str]) -> list[Block]
  def blocks_from_html(html: str) -> list[Block]
  def extract(path: Path, format: Literal["pdf", "html"]) -> list[Block]
  ```
- Produces, in `chunk.py`:
  ```python
  MAX_CHARS = 1500   # bge-small reads 512 tokens; this stays inside that
  MIN_CHARS = 200

  @dataclass(frozen=True)
  class Chunk:
      ordinal: int               # 0-based position in the document
      section_path: str          # "Chapter 13 > 60.1 - Incident To"; never empty
      section_title: str | None  # the innermost heading
      page: int | None           # page of the chunk's first block
      text: str

  def chunk_blocks(blocks: list[Block], doc_title: str) -> list[Chunk]
  ```

**Decisions**
- PDF heading rules, applied to one line of at most 120 characters with no final period:
  - numbered, `60.1 - Incident To` or `3.2 Scope`: level is the count of number parts, capped at 4
  - roman outline, `IV. PROCEDURE`: level 1
  - all capitals, 3-80 characters, at least two letters, `POLICY STATEMENT`: level 1
  - a short label ending in a colon alone on its line, `Purpose:`: level 1
- PDF lines dropped: table-of-contents lines (four or more dot leaders), `Page N` / `Page N of M`, and any line that repeats on at least half the pages of a document with four or more pages (running headers and footers).
- PDF text lines between headings join into paragraphs; a blank line ends a paragraph.
- HTML: use `<main>` or `<article>` when present; remove `script`, `style`, `nav`, `header`, `footer`, `aside`, `form`; `h1`-`h4` are headings at that level; `p`, `li`, `blockquote`, `pre` and table rows (cells joined with ` | `) are text.
- Chunking: a heading at level L replaces any open heading at level L or deeper. `section_path` joins the open headings with ` > `; before the first heading it is `doc_title`. Text blocks in the same section accumulate until the next would pass `MAX_CHARS`. A block longer than `MAX_CHARS` splits at sentence ends, and a sentence longer than `MAX_CHARS` splits hard. A section's last chunk shorter than `MIN_CHARS` merges into the previous chunk of the same section when the result fits `MAX_CHARS`. Headings are not repeated in `text`. A heading with no body makes no chunk. No overlap between chunks this week.
- After the tests pass, run extract and chunk over the real fetched files and tune the heading rules where they plainly misfire, adding a synthetic test for each change. Tests stay green.

- [ ] **Step 1: Write failing tests.** `test_extract.py`: `heading_level` parametrized over `("60.1 - Incident To", 2)`, `("3 Scope", 1)`, `("1.2.3.4.5 Deep", 4)`, `("IV. PROCEDURE", 1)`, `("POLICY STATEMENT", 1)`, `("Purpose:", 1)`, `("1. Wash hands with soap and water.", None)`, `("The patient must be identified.", None)`, `("OK", None)`; PDF pages: dot-leader lines dropped, a footer repeated on four pages dropped, page numbers carried on blocks; HTML: nav and script text absent, `h2` gives level 2, a table row joins cells with ` | `.
- [ ] **Step 2: Write failing tests.** `test_chunk.py`: section path nests and un-nests (`A > A.1`, then a new level-1 heading gives `B`); text before any heading gets `doc_title`; no headings at all gives `doc_title` on every chunk; no chunk exceeds `MAX_CHARS`, including one 5,000-character paragraph with no sentence breaks; a short tail merges; a heading without body yields nothing; ordinals run 0..n-1; empty input gives `[]`.
- [ ] **Step 3:** Run them; they fail on import.
- [ ] **Step 4:** Implement `extract.py` (`pypdf` for page text, `BeautifulSoup(html, "html.parser")`), then `chunk.py`.
- [ ] **Step 5:** `make test` passes.
- [ ] **Step 6:** Run over every file in `data/` and append to `docs/week-1-notes.md`, section "Chunking": per document, pages or bytes, chunk count, distinct section paths, and the share of chunks whose path is only the document title. Name any document with zero chunks.
- [ ] **Step 7:** `make lint` passes.

### Task 3: Embed, load, and the pipeline

**Files:** Create `src/policyqa/ingest/embed.py`, `src/policyqa/ingest/load.py`, `src/policyqa/ingest/__main__.py`, `tests/conftest.py`, `tests/test_load.py`, `tests/test_embed.py`. Modify `Makefile`, `Dockerfile`, `.github/workflows/ci.yml`, `src/policyqa/config.py`, `.env.example`.

**Interfaces**
- Consumes: `ManifestEntry`, `fetch_all`, `make_client`, `load_manifest`, `extract`, `chunk_blocks`, `Chunk`, `connect`.
- Produces, in `embed.py`:
  ```python
  class Embedder(Protocol):
      dim: int
      def embed_passages(self, texts: list[str]) -> list[list[float]]: ...
      def embed_query(self, text: str) -> list[float]: ...

  class FastEmbedder: ...            # loads the model on first use
  def get_embedder() -> Embedder     # from settings; one per process
  def passage_text(doc_title: str, chunk: Chunk) -> str   # f"{doc_title} | {chunk.section_path}\n{chunk.text}"
  ```
- Produces, in `load.py`:
  ```python
  def document_is_current(conn: psycopg.Connection, doc_id: str, sha256: str) -> bool
  def load_document(conn: psycopg.Connection, entry: ManifestEntry, sha256: str,
                    fetched_at: datetime, chunks: list[Chunk],
                    embeddings: list[list[float]]) -> None
  ```
- Produces, in `tests/conftest.py`: fixture `conn` (applies `migrations/*.sql` once per session, yields a connection, rolls back after each test, and skips the test when the database is unreachable) and `FakeEmbedder` (384 dimensions; hashes each lowercase word into a bucket and normalises, so texts that share words are close).

**Decisions**
- The stored `text` is the raw chunk; the embedded text is `passage_text(...)`, so the title and section help retrieval.
- Use fastembed's separate passage and query methods if the installed version has them; confirm by introspection. `FastEmbedder` raises `ValueError` when a vector's length differs from `dim`.
- New setting `embedding_cache_dir: Path = Path(".cache/fastembed")`, passed to fastembed explicitly; add `.cache/` to `.gitignore` and `.dockerignore`.
- Currency uses the extracted text, not the file bytes: Task 1 found that some HTML pages change bytes on every fetch. The pipeline computes `content_sha256` as the sha256 of the block texts joined with newlines and passes that as `sha256` to `document_is_current` and `load_document`, so `documents.sha256` holds the content hash.
- `load_document` runs in one transaction: upsert the `documents` row, delete that document's chunks, insert the new ones. `document_is_current` is true when the row has the same sha256 and at least one chunk.
- Pipeline (`python -m policyqa.ingest`, flag `--skip-fetch` to use files already on disk): for each document, skip when current; otherwise extract, chunk, embed, load. Zero chunks is a failure for that document. One log line per document: `doc_id`, `status` (`loaded`, `current`, `failed`), `chunks`, `seconds`, `error`. Exit 1 if any failed.
- `Makefile`: `ingest` becomes `uv run python -m policyqa.ingest`; keep `fetch`.
- `Dockerfile`: download the model at build time into the cache directory, so the running container needs no network for embeddings.
- CI: add a `pgvector/pgvector:pg17` service with a health check and set `DATABASE_URL` so the database tests run. CI never downloads the model; database tests use `FakeEmbedder`.

- [ ] **Step 1: Write failing tests.** `test_load.py`: loading twice leaves one document row and the same chunk count; a second load with different chunks replaces them; `document_is_current` is false for an unknown id, false for a different sha256, true after a load; a stored embedding reads back with 384 values. `test_embed.py`: `passage_text` format; `FakeEmbedder` vectors have length 384 and two texts sharing words score closer than two that share none.
- [ ] **Step 2:** `make up`, then run the tests; they fail on import.
- [ ] **Step 3:** Implement `embed.py`, `load.py`, `__main__.py`.
- [ ] **Step 4:** `make test` passes with the database up, and passes (database tests skipped) after `make down`.
- [ ] **Step 5:** `make up && make ingest` loads the manifest. Run `make ingest` again: every document logs `current` and row counts are unchanged.
- [ ] **Step 6:** `make build`, then `docker run --rm --network none policy-qa-agent-app python -c "from policyqa.ingest.embed import get_embedder; print(len(get_embedder().embed_query('hand hygiene')))"` prints `384`.
- [ ] **Step 7:** Append to `docs/week-1-notes.md`, section "Ingest": documents loaded, total chunks, wall-clock seconds, image size, and any failed document with its reason.
- [ ] **Step 8:** `make lint` passes.

### Task 4: Search, the hand check, and the reading guide

**Files:** Create `src/policyqa/retrieval/__init__.py`, `src/policyqa/retrieval/search.py`, `tests/test_search.py`, `docs/walkthrough-week-1.md`. Modify `README.md`, `docs/week-1-notes.md`.

**Interfaces**
- Consumes: `Embedder`, `get_embedder`, `connect`, the `conn` fixture, `FakeEmbedder`, `load_document`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class Passage:
      document_id: str
      title: str
      publisher: str
      source_url: str
      section_path: str
      page: int | None
      text: str
      score: float               # cosine similarity, 1.0 is identical

  def search(conn: psycopg.Connection, embedder: Embedder, query: str, k: int = 5,
             audiences: Sequence[str] = ("all",)) -> list[Passage]
  def main(argv: list[str] | None = None) -> int
  ```

**Decisions**
- Order by pgvector cosine distance (`<=>`); `score = 1 - distance`. Only documents whose `audience` is in `audiences`.
- `search` raises `ValueError` on an empty or whitespace query. The CLI turns that into a one-line message on stderr and exit code 2. No results prints `No passages found.` and exits 0.
- CLI output per passage: rank and score, title, section path and page, source URL, then the first 300 characters of text. `--json` prints a JSON list of the full passages; `-k N` sets the count.

- [ ] **Step 1: Write failing tests.** With `conn` and `FakeEmbedder`, load two small synthetic documents (hand hygiene; visitor hours): a hand-hygiene question ranks the hand-hygiene chunk first; results carry title, section path and URL; `k=1` returns one; an audience with no documents returns `[]`; an empty query raises `ValueError`; `main([""])` returns 2 and `main(["anything"])` against an empty table returns 0.
- [ ] **Step 2:** Run them; they fail on import. Implement; `make test` passes.
- [ ] **Step 3: Hand check.** Before running any search, write 10 staff-style questions in `docs/week-1-notes.md`, section "Retrieval check": 8 answerable, each from a different document with the expected document and section named, and 2 the corpus does not answer. Then run `make search` for each and record the top 3 (document, section, score) and whether the expected section is in the top 3. Report the count as it is; do not rewrite questions after seeing results.
- [ ] **Step 4:** Write `docs/walkthrough-week-1.md`, at most 120 lines, for a reader who reads Python well and wants to write it: the order to read the files in, what each does and why it is shaped that way, the idioms used (frozen dataclass, `Protocol`, context manager, parametrized SQL, pytest fixtures and `parametrize`), and five small changes to try with the test that would confirm each.
- [ ] **Step 5:** Update `README.md`: status, the real `make` commands, and the measured numbers from `docs/week-1-notes.md`. State only what was measured.
- [ ] **Step 6:** `make lint` and `make test` pass; `make search q="how often must hands be cleaned"` prints passages.
