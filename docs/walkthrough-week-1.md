# Week 1 reading guide

Paths are relative to the repo root. Line numbers were correct when this was written; if they
have drifted, search for the name. Run `make up` first so the database tests run.

## Reading order

1. `src/policyqa/config.py`, `logs.py`, `db.py`: the three things everything else imports.
2. `src/policyqa/ingest/fetch.py`: manifest to files. Network code kept thin.
3. `src/policyqa/ingest/extract.py`: file to `Block`s (text, page, heading level). Since week 5
   `pdf_page.py` reads each PDF page for it, with the place, size and font of every line.
4. `src/policyqa/ingest/chunk.py`: `Block`s to `Chunk`s that carry their section path.
5. `src/policyqa/ingest/embed.py`, `load.py`: text to vectors, vectors to Postgres.
6. `src/policyqa/ingest/__main__.py`: the pipeline that wires 2 to 5 together.
7. `src/policyqa/retrieval/search.py`: question to `Passage`s.
8. `tests/conftest.py`, then each `tests/test_*.py` beside the module it covers.

## What each file does, and why it is shaped that way

- `config.py`: one `Settings` class; every knob is an environment variable (a container needs
  nothing else). `get_settings()` is cached, so tests that change the environment must call
  `get_settings.cache_clear()`.
- `logs.py`: JSON log lines, with extra fields passed through `extra={...}`. Log fields are
  data you can query later, so we do not format them into the message.
- `db.py`: `connect()` hands out a connection with the pgvector type registered.
- `fetch.py`: `fetch_document` does one document and raises on failure; `fetch_all` catches per
  document, so one bad URL does not stop the batch. A PDF must start with `%PDF`: a site that
  answers 200 with an HTML error page must not be stored as a policy.
- `extract.py`: most of the file is regexes for what counts as a heading in a PDF, because PDFs
  have no structure, only lines. This is the least elegant file and the one most likely to
  need tuning when documents are added.
- `chunk.py`: the unit we retrieve and cite is a chunk plus its `section_path`. A chunk never
  crosses a heading, so a citation can name the exact section.
- `embed.py`: a local model, so no policy text leaves the machine. Passages and queries are
  embedded by different methods on purpose (bge models expect a prefix on queries).
- `load.py`: replaces one document in one transaction, so a crash cannot leave half old and
  half new text. `document_is_current` makes ingest safe to run twice.
- `__main__.py`: hashes the extracted text, not the file, because some pages change bytes
  every fetch. One bad document is logged and skipped; the exit code says whether any failed.
- `search.py`: embeds the question, orders by cosine distance in SQL, and returns frozen
  `Passage`s. The `audience` filter is already in the query for role-based access in week 4.

## Idioms in this code

- Frozen dataclass: `Chunk` (`chunk.py:21`), `Passage` (`search.py:43`). Immutable data
  with an `__init__`, `__eq__` and `__repr__` for free; nothing can change it by accident.
- `Protocol`: `Embedder` (`embed.py:23`). Any object with these methods qualifies, with no
  inheritance. This is why `FakeEmbedder` in `tests/conftest.py:48` can stand in for the model.
- `lru_cache` as "make one": `get_embedder` (`embed.py:64`), `get_settings` (`config.py:28`).
- Context manager: `@contextmanager` in `db.py:20`; `with conn.transaction():` in
  `load.py:50`. The `with` block commits, or rolls back on an exception.
- Parametrised SQL: `search.py:32` and `load.py`. Values go in as `%s` parameters, never into
  the SQL string. `Vector(...)` (`search.py:70`) tells psycopg to send a pgvector value.
- `zip(..., strict=True)`: `load.py:78` raises if the two lists differ in length.
- Walrus operator: `extract.py:199` (`elif (level := heading_level(line)) is not None`).
- Pytest fixture with setup and teardown around a `yield`: `conn` (`conftest.py:32`).
  `@pytest.mark.parametrize` runs one test over a table of cases: `test_extract.py:11`.
- A narrow `# noqa` with a reason: `__main__.py:67`. Catching `Exception` is normally a smell;
  here one bad document must not stop the others, and the comment says so.

Something a senior reviewer would raise: `extract.py:188` defines a function inside a loop and
binds loop variables through default arguments to avoid the late-binding trap. It works, but a
small class or a helper that returns the finished paragraph would read more easily.

## Five small changes to try

1. Drop weak matches. Add `min_score: float = 0.0` to `search()` and filter the rows.
   Test: in `tests/test_search.py`, `search(conn, EMBEDDER, "hands", min_score=0.99)` returns `[]`
   and the default still returns results.
2. Show the chunk's position. Add `ordinal: int` to `Passage`, select `c.ordinal` in the SQL.
   Test: assert `top.ordinal == 0` in `test_results_carry_title_section_page_and_url`.
3. Smaller chunks. Set `MAX_CHARS = 1000` in `chunk.py`. Test: `make test`; the "no chunk
   exceeds MAX_CHARS" tests in `tests/test_chunk.py` follow the constant. Note the stored
   chunks only change after `make ingest`, and only documents whose text changed re-embed.
4. A new heading style. Make `heading_level` accept `"Section 4. Scope"` as level 1. Test: add
   `("Section 4. Scope", 1)` to the parametrised list at `tests/test_extract.py:11`, and run the
   whole file to see what else changes.
5. Log every search. In `search()`, call `log.info("search", extra={"k": k, "results": len(rows)})`
   using `get_logger` from `policyqa.logs`. Test: use pytest's `caplog` and assert the record has
   `results == 2` after a search over the two documents in `two_documents`. This is the first
   step toward the week 4 audit log.

## Commands

`make up`, `make ingest`, `make search q="..."`, `make test`, `make lint`, `make fmt`.
Search options: `-k 3` for fewer results, `--json` for full passages.
