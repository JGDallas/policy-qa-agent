# Week 2: Measured Retrieval, Grounded Answers and the Chat Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A staff member types a question into a chat page and gets an answer whose sentences cite the policy passages they rest on, or "I can't find that in the policies."

**Architecture:** Retrieval becomes a small pipeline of optional stages (vector search, keyword search, question rewriting, re-ranking) selected by one setting, and the setting is chosen by measuring six combinations on 20 freshly written labelled questions under a rule fixed in this plan. The answer step sends the top 8 passages to Claude as `search_result` blocks with citations enabled; an answer that comes back with no citation is shown as a refusal, so refusals never depend on a similarity score. A FastAPI service exposes `POST /api/ask` and serves one static HTML page.

**Tech Stack:** Python 3.12, uv, psycopg 3, pgvector, Postgres full-text search, fastembed (embedding and cross-encoder), `anthropic` SDK (`claude-opus-5-5`), FastAPI, uvicorn, pytest, ruff.

**Spec:** `docs/design.md` (week 2 row, as revised 2026-12-18). Background: `docs/week-1-notes.md`, section "Retrieval check".

## Global Constraints

- No patient data or protected health information anywhere, including tests, fixtures and the labelled questions.
- Fetched documents are never committed. Test fixtures are synthetic text written for the test. The labelled questions are our own wording; they name a document id and section path and never quote passage text.
- New dependencies allowed: `anthropic`, `fastapi`, `uvicorn`. Add with `uv add`. Nothing else without asking.
- Before calling a library API you have not used in this repo, confirm it exists in the installed version (`uv run python -c "help(...)"` or the installed source). Do not write calls from memory. This applies with most force to the `anthropic` SDK.
- Tests never call the Anthropic API and never load a real model. They use `FakeEmbedder` (in `tests/conftest.py`) and the fakes each task defines.
- Model ids, effort and retrieval mode come only from `policyqa.config.Settings`. No model id appears anywhere else in `src/`.
- Logs never contain the question text or the answer text (a real user may type patient details; the audit log and its rules are week 4). Log counts, ids, status, token usage and milliseconds.
- Refusals never use a similarity or rank score cutoff.
- Configuration only through `Settings`. Logs only through `policyqa.logs` with fields in `extra`. `print` only for CLI output a person reads.
- SQL is parametrized (`%s`); never build SQL with f-strings or concatenation.
- Type hints on every function. Docstrings say why, not what. Functions stay under about 40 lines. Prefer a function to a class.
- `make lint` and `make test` pass at the end of every task.
- Do not commit, push or open pull requests. Leave changes in the working tree; the lead reviews and commits. Branch: `week2/answers-and-chat`.
- The owner will learn Python from this code afterwards: clarity beats cleverness.
- One task per session, then `/clear`. Steps marked **(lead)** are run by the lead, not a subagent.

## Prerequisite (met 2026-12-18)

Tasks 4 to 7 call the Anthropic API. `ANTHROPIC_API_KEY` is in the git-ignored `.env` (a key, not a browser sign-in, because the container needs it too); it is the key the owner's other personal projects use, and the free model-list call confirmed it works and lists `claude-opus-5-5`. Tasks 1 to 3 need no key.

## Review Focus

1. Claude returns fluent text with no citation: the service shows the refusal sentence, never the uncited text (Task 5).
2. The Anthropic API is unreachable, rate limited, or the key is missing: `POST /api/ask` answers 503 with one plain sentence and the page shows it; no traceback reaches the client (Task 6).
3. A question made only of punctuation or stop words (`"?!"`, `"what is the"`), or containing `&`, `|`, `:*`, quotes: keyword search returns `[]` and raises no SQL error (Task 2).
4. Passage text or a model answer containing `<script>` or other markup: the page shows it as text (Task 6).
5. Retrieval finds no passages (empty database, or an audience with no documents): the answer is the refusal sentence and Claude is not called (Task 5).

## File map

| File | Responsibility |
| --- | --- |
| `evals/seen.yaml` | the 10 week-1 questions, reported but never used to decide |
| `evals/fresh.yaml` | 20 answerable and 5 unanswerable new questions with labels |
| `src/policyqa/evals/questions.py` | load and validate labelled questions |
| `src/policyqa/evals/retrieval.py` | hit ranks per mode; `python -m policyqa.evals.retrieval` |
| `migrations/002_fts.sql` | `chunks.fts` generated column and its index |
| `src/policyqa/retrieval/search.py` | vector search (exists) and keyword search |
| `src/policyqa/retrieval/fuse.py` | reciprocal rank fusion |
| `src/policyqa/retrieval/rerank.py` | `Reranker` protocol and the fastembed cross-encoder |
| `src/policyqa/retrieval/rewrite.py` | question to policy-vocabulary search query, through Claude |
| `src/policyqa/retrieval/retrieve.py` | the pipeline: mode string to passages |
| `src/policyqa/llm.py` | the one place an Anthropic client is built |
| `src/policyqa/answer.py` | passages and question to `Answer`; `python -m policyqa.answer` |
| `src/policyqa/api.py` | FastAPI app: `/api/ask`, `/healthz`, `/readyz`, the page |
| `src/policyqa/static/index.html` | the chat page, one file, no build |
| `docs/week-2-notes.md` | bake-off numbers, the decision, the answer hand check, measured cost |
| `docs/walkthrough-week-2.md` | reading guide for the owner |

---

### Task 1: Labelled questions

**Files:** Create `evals/seen.yaml`, `evals/fresh.yaml`, `src/policyqa/evals/__init__.py`, `src/policyqa/evals/questions.py`, `tests/test_questions.py`.

**Interfaces**
- Consumes: `connect()`, the `documents` and `chunks` tables.
- Produces:
  - `Expected(document_id: str, section_path: str)` and `LabelledQuestion(id: str, question: str, expected: tuple[Expected, ...], style: str)`, both frozen dataclasses. An empty `expected` means the corpus does not answer the question.
  - `load_questions(path: Path) -> list[LabelledQuestion]`
  - `check_labels(conn: psycopg.Connection, questions: list[LabelledQuestion]) -> list[str]`: one message per label whose `(document_id, section_path)` has no chunk; `[]` when all exist.
  - `python -m policyqa.evals.questions evals/fresh.yaml`: prints the problems, exits 1 if any.
- File shape:

```yaml
questions:
  - id: f01
    style: everyday          # everyday | same-words | unanswerable
    question: "..."
    expected:
      - document_id: hhs-breach
        section_path: "Breach Notification Rule > Breach Notification Requirements > Individual Notice"
```

- [ ] **Step 1: Write failing tests** in `tests/test_questions.py` (synthetic YAML in `tmp_path`): a file with one answerable and one unanswerable question loads to two `LabelledQuestion`s with the right `expected` lengths; a duplicate `id` raises `ValueError`; a `style` outside the three values raises `ValueError`; `style: unanswerable` with a non-empty `expected` (and the reverse) raises `ValueError`; with `conn`, `check_labels` returns `[]` for a label loaded in the test and one message naming the id for a label that is not there.
- [ ] **Step 2:** Run them; they fail on import. Implement `questions.py`. `make test` passes.
- [ ] **Step 3:** Write `evals/seen.yaml`: the ten questions from `docs/week-1-notes.md`, ids `s01` to `s10`, wording and labels copied exactly, `style: same-words` for 2 to 5, `everyday` for 1, 6, 7, 8, `unanswerable` for 9 and 10.
- [ ] **Step 4: Write `evals/fresh.yaml` without running any search.** Do not call `make search`, `search()`, or any vector or keyword query while writing it; choose passages with plain SQL only. Rules:
  - Pick 20 passages by `select c.id, c.document_id, c.section_path, c.text from chunks c where length(c.text) >= 300 order by md5(c.id::text || 'week2')`, walking down the list and taking a passage only if it states a rule a clinic staff member could ask about (skip contents lists, signature blocks, definitions-only text) and the picks so far still allow: at least 14 different documents; at least 10 from `cms-*`, `hhs-*`, `cdc-*`; at least 5 of those from `hhs-*` or `cdc-*` HTML documents; no more than 2 per document.
  - Do not use the eight answerable sections already in `evals/seen.yaml`.
  - For each, write the question a front-desk or nursing staff member would ask. At least 8 of the 20 are `everyday`: the policy uses a term of art (for example "breach", "business associate", "presumptive eligibility") and the question describes the situation without that term. The rest are `same-words`. Never copy the heading.
  - If another section states the same answer, add it as a second `expected` entry, found with `ilike` lookups on the term of art, never by search. At most 2 entries.
  - Write 5 `unanswerable` questions a clinic would plausibly ask on topics the corpus lacks; confirm each with two `ilike` lookups on its key terms that return nothing on point. Not sick leave or glucose meters (used in week 1).
  - Ids `f01` to `f25`.
- [ ] **Step 5:** `uv run python -m policyqa.evals.questions evals/fresh.yaml` and the same for `evals/seen.yaml` exit 0. `make lint` passes.

### Task 2: Keyword search, fusion, and the retrieval pipeline

**Files:** Create `migrations/002_fts.sql`, `src/policyqa/retrieval/fuse.py`, `src/policyqa/retrieval/retrieve.py`, `tests/test_fuse.py`, `tests/test_retrieve.py`. Modify `src/policyqa/retrieval/search.py`, `tests/test_search.py`, `src/policyqa/config.py`, `.env.example`.

**Interfaces**
- Consumes: `search(conn, embedder, query, k, audiences)`, `Passage`, `Embedder`.
- Produces:
  - `Passage` gains `chunk_id: int` as its first field (from `chunks.id`).
  - `keyword_search(conn: psycopg.Connection, query: str, k: int = 5, audiences: Sequence[str] = ("all",)) -> list[Passage]`; `score` is `ts_rank_cd`.
  - `rrf(rankings: Sequence[Sequence[Passage]], k: int, c: int = 60) -> list[Passage]`: passages keyed by `chunk_id`, `score = sum(1 / (c + rank))` over the lists that contain it (rank from 1), best first, ties broken by lower `chunk_id`, first `k` returned.
  - In `retrieve.py`:
    - `MODES = ("vector", "hybrid", "hybrid+rerank", "vector+rewrite", "hybrid+rewrite", "hybrid+rewrite+rerank")`
    - `CANDIDATES = 50`
    - `Rewriter = Callable[[str], str]`
    - `class Reranker(Protocol): def scores(self, query: str, texts: list[str]) -> list[float]: ...`
    - `RetrievalDeps(embedder: Embedder, reranker: Reranker | None = None, rewriter: Rewriter | None = None)`, frozen dataclass.
    - `retrieve(conn, deps: RetrievalDeps, question: str, mode: str, k: int = 8, audiences: Sequence[str] = ("all",)) -> list[Passage]`
  - Settings: `retrieval_mode: str = "hybrid"` (Task 4 sets the measured default), `context_passages: int = 8`.

- [ ] **Step 1:** Write `migrations/002_fts.sql`, safe to run twice: `alter table chunks add column if not exists fts tsvector generated always as (to_tsvector('english', section_path || ' ' || text)) stored;` and `create index if not exists chunks_fts_idx on chunks using gin (fts);`.
- [ ] **Step 2: Write failing tests.** `test_search.py`: every `Passage` from `search` has the `chunk_id` of its row; `keyword_search` for `"visiting hours"` ranks the visitor chunk first and finds a word that appears only in a section path; a question whose words are joined by OR still matches when only one word is present; `"?!"`, `"what is the"`, and `"a & b | c:* 'quoted\""` each return `[]` or passages and never raise; an audience with no documents returns `[]`; an empty query raises `ValueError`. `test_fuse.py` (hand-built `Passage`s, no database): a passage ranked 1 in two lists beats one ranked 1 in a single list; a passage in one list only is kept; equal scores order by `chunk_id`; `k` truncates; empty input gives `[]`. `test_retrieve.py`: `"vector"` equals `search` with the same `k`; `"hybrid"` returns a passage that only keyword search finds; a mode with `rewrite` calls the rewriter once and searches with both the question and its output (use a rewriter returning a word present in one chunk only, and assert that chunk is returned); a mode with `rerank` orders by the fake reranker's scores and passes it the original question, not the rewrite; an unknown mode raises `ValueError`; a mode needing a missing `reranker` or `rewriter` raises `ValueError` naming it.
- [ ] **Step 3:** Run them; they fail. `make migrate`.
- [ ] **Step 4:** Implement. The keyword query is built in SQL so any input is safe: `replace(plainto_tsquery('english', %s)::text, ' & ', ' | ')::tsquery` (OR of the question's word stems; an all-stop-word question gives an empty query that matches nothing). `retrieve`: the queries are the question plus, with `rewrite`, the rewriter's output; each query gives a vector list of `CANDIDATES` and, with `hybrid`, a keyword list of `CANDIDATES`; one list is used as is, several are fused with `rrf(lists, CANDIDATES)`; with `rerank`, score `f"{title} | {section_path}\n{text}"` for each candidate against the original question and sort; return the first `k`.
- [ ] **Step 5:** `make test` and `make lint` pass. `make search q="visiting hours"` still prints passages.

### Task 3: Re-ranker, rewriter, and the Anthropic client

**Files:** Create `src/policyqa/llm.py`, `src/policyqa/retrieval/rerank.py`, `src/policyqa/retrieval/rewrite.py`, `tests/test_rerank.py`, `tests/test_rewrite.py`. Modify `src/policyqa/config.py`, `.env.example`, `pyproject.toml` (`uv add anthropic`).

**Interfaces**
- Consumes: `Reranker`, `Rewriter` from Task 2.
- Produces:
  - Settings: `anthropic_api_key: SecretStr | None = None`, `answer_model: str = "claude-opus-5-5"`, `rewrite_model: str = "claude-opus-5-5"`, `answer_effort: str = "medium"`, `rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"`.
  - `llm.get_client() -> anthropic.Anthropic`: one per process; passes `api_key` when the setting is present, otherwise lets the SDK resolve credentials.
  - `rerank.FastReranker(model_name: str, cache_dir: str)` with `scores(query, texts) -> list[float]`, loading on first use like `FastEmbedder`; `rerank.get_reranker() -> Reranker`.
  - `rewrite.REWRITE_PROMPT: str` and `rewrite.claude_rewriter(client: anthropic.Anthropic, model: str) -> Rewriter`.

- [ ] **Step 1:** Confirm in the installed packages: `fastembed.rerank.cross_encoder.TextCrossEncoder` and its `rerank` method's signature and return type; after `uv add anthropic`, `client.messages.create` accepts `output_config`, and the response has `stop_reason` and `content` blocks with `type` and `text`.
- [ ] **Step 2: Write failing tests.** `test_rewrite.py` with a fake client (`client.messages.create(**kwargs)` records `kwargs` and returns a `SimpleNamespace` with `stop_reason` and `content`): the rewriter returns the stripped text of the text blocks; the request uses the model passed in, `output_config == {"effort": "low"}`, and puts the question in the user message and `REWRITE_PROMPT` in `system`; a `stop_reason` other than `"end_turn"`, empty text, or any `anthropic.APIError` returns the original question unchanged (retrieval must still work without the rewrite). `test_rerank.py`: `FastReranker` is not loaded on construction (constructing with a nonsense model name raises nothing).
- [ ] **Step 3:** Implement. The rewrite request: `max_tokens=2000`, `output_config={"effort": "low"}`, no `thinking`, `temperature` or other sampling parameter (the model rejects them). `REWRITE_PROMPT`, exactly:

```text
You turn a question from clinic staff into a search query for a library of healthcare
policies and federal guidance (HIPAA, Medicare manuals, CDC infection control, hospital
policies).

Staff describe situations in everyday words; the policies use formal terms. For example,
staff say "sent to the wrong person" where a policy says "breach" or "impermissible
disclosure", and "our billing company" where a policy says "business associate".

Reply with one line: the formal terms and phrases a policy covering this question would
most likely contain, separated by spaces. Do not answer the question, and do not add
anything else.
```

- [ ] **Step 4:** `make test` and `make lint` pass.

### Task 4: Measure the six modes and choose one

**Files:** Create `src/policyqa/evals/retrieval.py`, `tests/test_eval_retrieval.py`, `docs/week-2-notes.md`. Modify `Makefile`, `src/policyqa/config.py`, `.env.example`, `docs/design.md`.

**Interfaces**
- Consumes: `load_questions`, `LabelledQuestion`, `retrieve`, `MODES`, `RetrievalDeps`, `get_reranker`, `claude_rewriter`, `get_client`.
- Produces:
  - `hit_rank(passages: Sequence[Passage], expected: Sequence[Expected]) -> int | None`: 1-based rank of the first passage whose `(document_id, section_path)` equals any expected entry.
  - `ModeResult(mode: str, ranks: dict[str, int | None], seconds: dict[str, float])`, frozen dataclass, keyed by question id.
  - `evaluate(conn, deps: RetrievalDeps, questions: list[LabelledQuestion], mode: str, k: int = 8) -> ModeResult`: answerable questions only.
  - `hits_at(result: ModeResult, n: int) -> int`
  - `python -m policyqa.evals.retrieval --set evals/fresh.yaml [--mode M ...] [--json]`: all modes by default; prints one row per mode (hit@3, hit@8, out of how many, median seconds) and one row per question with its rank in each mode. The rewriter is memoised per question for the run, so every mode sees the same rewrite and each question costs one API call.
  - `make eval-retrieval` (`SET=evals/fresh.yaml` by default).

- [ ] **Step 1: Write failing tests** (hand-built passages, fake deps): `hit_rank` gives 1, 3, and `None` for a match at the top, third, and absent; matches on a second `expected` entry; requires both document and section to match. `hits_at` counts ranks `<= n` and ignores `None`. `evaluate` skips unanswerable questions and calls the rewriter once per question across two rewrite modes when given a memoised rewriter.
- [ ] **Step 2:** Implement; `make test` and `make lint` pass.
- [ ] **Step 3 (lead): Run it.** `make eval-retrieval`, then `make eval-retrieval SET=evals/seen.yaml`. Paste both tables into `docs/week-2-notes.md`, section "Retrieval bake-off", with the date, the model used for rewriting, and the rewrite produced for each question.
- [ ] **Step 4 (lead): Decide by this rule, fixed before any run.**
  1. Only `evals/fresh.yaml` decides (20 answerable questions, `k = 8`). `evals/seen.yaml` is reported beside it.
  2. Drop any mode with `rerank` whose median retrieval time is over 3 seconds.
  3. The best score is the highest hit@8. Every mode within one question of it is tied.
  4. Among tied modes take the first in this order, simplest first: `vector`, `hybrid`, `hybrid+rerank`, `vector+rewrite`, `hybrid+rewrite`, `hybrid+rewrite+rerank`.
  5. The target is hit@8 of at least 16 of 20. If the chosen mode misses it, ship it anyway, write the gap in the notes and in ECS tech debt 320, and do not add modes or change `CANDIDATES`, `c` or `k` this week. No question or label is edited after a run; a label that proves wrong is listed in the notes and fixed in week 3.
- [ ] **Step 5 (lead):** Set the `retrieval_mode` default in `config.py` and `.env.example` to the chosen mode. Record the decision and the numbers in `docs/week-2-notes.md` and the "Retrieval" row of `docs/design.md`.

### Task 5: The grounded answer

**Files:** Create `src/policyqa/answer.py`, `tests/test_answer.py`. Modify `Makefile`.

**Interfaces**
- Consumes: `retrieve`, `RetrievalDeps`, `Passage`, `get_client`, `get_settings`.
- Produces:
  - `NOT_FOUND_TEXT = "I can't find that in the policies."`
  - `DECLINED_TEXT = "This question could not be answered. Try rewording it."`
  - `SYSTEM_PROMPT: str`
  - `Segment(text: str, passages: tuple[int, ...])`: `passages` are indexes into `Answer.passages`, in first-cited order, no repeats.
  - `Answer(status: Literal["answered", "not_found", "declined"], segments: tuple[Segment, ...], passages: tuple[Passage, ...], model: str, input_tokens: int, output_tokens: int)`, frozen dataclasses.
  - `class AnswerError(Exception)`
  - `build_content(question: str, passages: Sequence[Passage]) -> list[dict]`
  - `parse_message(message: Any, passages: Sequence[Passage]) -> Answer`
  - `answer_question(conn, deps: RetrievalDeps, client, question: str, audiences: Sequence[str] = ("all",)) -> Answer`
  - `python -m policyqa.answer "question" [--json]` and `make ask q="..."`.

- [ ] **Step 1:** Confirm in the installed SDK: `anthropic.types.SearchResultBlockParam` and its fields; `client.beta.messages.create` accepts `betas` and `fallbacks`; a response text block has `citations` (or `None`), and a search-result citation has `type == "search_result_location"` and `search_result_index`.
- [ ] **Step 2: Write failing tests** with a fake client (`client.beta.messages.create(**kwargs)` records `kwargs` and returns `SimpleNamespace` messages) and hand-built passages:
  - `build_content`: one `search_result` block per passage, in order, then one `text` block holding only the question; each block has `source == passage.source_url`, `title == f"{passage.title} | {passage.section_path}"`, a single text block with `passage.text`, and `citations == {"enabled": True}`.
  - `parse_message`: two cited text blocks and one uncited connective block give status `"answered"`, three segments, and `passages` indexes taken from `search_result_index`; a block citing the same passage twice lists it once.
  - Text with no citation at all gives status `"not_found"` and exactly one segment with `NOT_FOUND_TEXT` (Review Focus 1). The model replying with `NOT_FOUND_TEXT` itself gives the same.
  - `stop_reason == "refusal"` gives status `"declined"` with one segment of `DECLINED_TEXT`.
  - `stop_reason == "max_tokens"` raises `AnswerError`.
  - A `search_result_index` outside the passages sent raises `AnswerError`.
  - `answer_question` with a retrieval that returns no passages gives `"not_found"` and the fake client records zero calls (Review Focus 5).
  - The request uses `settings.answer_model`, `max_tokens == 16000`, `output_config == {"effort": settings.answer_effort}`, `betas == ["server-side-fallback-2026-07-01"]`, `fallbacks == "default"`, `system == SYSTEM_PROMPT`, and sends no `thinking`, `temperature`, `top_p` or `top_k`.
  - An empty or whitespace question raises `ValueError` before any retrieval.
- [ ] **Step 3:** Implement. `answer_question` retrieves `settings.context_passages` passages with `settings.retrieval_mode`, sends one request, parses it, and logs one line (`status`, `mode`, `model`, `passages`, `cited`, `input_tokens`, `output_tokens`, `ms`); when uncited text is discarded it logs `uncited_answer_discarded` with the character count only. `SYSTEM_PROMPT`, exactly:

```text
You answer questions from staff at a medical clinic about the clinic's policies and the
federal rules it follows. The user message contains passages retrieved from the policy
library, followed by the question.

Answer only from those passages. Staff act on these answers, and a confident answer the
policy does not support is worse than no answer, so state only what a passage says and let
every factual sentence rest on a passage you can cite. Do not fill gaps from general
knowledge, even when you are sure of the general rule.

If the passages do not answer the question, reply with exactly this sentence and nothing
else: I can't find that in the policies.
If they answer only part of it, answer that part and say plainly which part the passages
do not cover.

The passages can come from different organisations' policies and may disagree. When they
do, say which document says what instead of merging them.

Write for someone at a front desk or a nursing station: lead with the answer in a sentence
or two, then any condition or exception that changes what they should do. Plain prose, no
headings, no preamble, and no list of sources at the end; the application shows the
citations.
```

- [ ] **Step 4:** `make test` and `make lint` pass.
- [ ] **Step 5 (lead): Live check.** `make ask q="Can a family member stay with a patient after visiting hours are over?"` returns status `answered` with at least one cited passage, and `make ask q="How many paid sick days do staff get each year?"` returns `not_found`. If the API rejects `betas` or `fallbacks` together with `search_result` blocks, switch to `client.messages.create` without them, keep the `refusal` handling, and record the error text in `docs/week-2-notes.md`.

### Task 6: The service and the chat page

**Files:** Create `src/policyqa/api.py`, `src/policyqa/static/index.html`, `tests/test_api.py`. Modify `pyproject.toml` (`uv add fastapi uvicorn`), `Dockerfile`, `compose.yaml`, `Makefile`, `.env.example`.

**Interfaces**
- Consumes: `answer_question`, `Answer`, `AnswerError`, `RetrievalDeps`, `get_embedder`, `get_reranker`, `claude_rewriter`, `get_client`, `connect`.
- Produces:
  - `create_app(answerer: Callable[[str], Answer] | None = None) -> FastAPI`. With `None`, the app builds the real dependencies once at startup (embedder; re-ranker and rewriter only when `settings.retrieval_mode` names them) and opens a database connection per request.
  - `POST /api/ask`, body `{"question": str}`, 200 response:

```json
{"status": "answered",
 "segments": [{"text": "...", "passages": [0, 2]}],
 "passages": [{"document_id": "...", "title": "...", "publisher": "...",
               "section_path": "...", "page": 3, "source_url": "...", "text": "..."}]}
```

  - `GET /healthz` returns `{"status": "ok"}` without touching the database; `GET /readyz` runs `select 1` and returns 503 when it fails; `GET /` returns the page.
  - `make serve` (uvicorn with reload on port 8000); `docker compose --profile app up app` serves the same on port 8000.

- [ ] **Step 1: Write failing tests** with `fastapi.testclient.TestClient` and a fake `answerer`:
  - A question returns 200 with the shape above; when status is `answered`, `passages` holds only the passages some segment cites, in first-cited order, and each segment's `passages` indexes point into that shorter list (an answer citing sent passages 5 and 2 returns two passages and indexes `0` and `1`); otherwise `passages` is `[]`.
  - A missing, empty, whitespace-only, or 501-character question returns 422 and the answerer is not called; a 500-character question is accepted.
  - An answerer raising `anthropic.APIConnectionError`, `anthropic.RateLimitError` or `anthropic.AuthenticationError` returns 503 with `{"detail": "The answer service is unavailable. Try again shortly."}`; `psycopg.OperationalError` returns 503 with `{"detail": "The policy library is unavailable. Try again shortly."}`; `AnswerError` returns 502 with `{"detail": "The answer could not be completed. Try again."}`. No response body contains `Traceback` (Review Focus 2).
  - `GET /healthz` is 200; `GET /` is 200, `text/html`, and contains `id="question"`.
  - `index.html` contains neither `innerHTML` nor `document.write` nor any `http://` or `https://` asset reference (Review Focus 4; the page must work offline).
- [ ] **Step 2:** Implement `api.py`. Route functions are plain `def` so FastAPI runs them in its thread pool. The log line per request carries `status_code` and `ms` and never the question.
- [ ] **Step 3:** Write `index.html`: one file with inline CSS and JavaScript, no framework, no external asset. It has:
  - a question box (`id="question"`, `maxlength="500"`) and an Ask button; Enter submits; both are disabled while a request is in flight and a "Searching the policies…" line shows;
  - one card per question, newest first, with the question, then the answer built from `segments` using `textContent` and `createElement` only; after each cited segment, a numbered marker per passage that scrolls to that source;
  - under the answer, a numbered "Sources" list: title, section path, page when present, a link to `source_url` (`target="_blank" rel="noopener noreferrer"`), and the passage text inside a closed `<details>`;
  - `not_found` and `declined` shown in a visibly different card style with no sources; a 4xx or 5xx shows the `detail` sentence in the card;
  - two fixed lines under the box: "Demo on public documents. Do not enter patient names or other patient details." and "Each question is answered on its own; earlier questions are not remembered.";
  - readable at 380 px wide and in dark mode (`prefers-color-scheme`); labels and focus states for keyboard use.
- [ ] **Step 4:** `Dockerfile`: the `CMD` becomes `uvicorn policyqa.api:create_app --factory --host 0.0.0.0 --port 8000`; bake the re-ranker model beside the embedding model only if the chosen `retrieval_mode` contains `rerank`. `compose.yaml`: the `app` service publishes `8000:8000` and passes `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}`. Confirm `index.html` is inside the built image (`uv_build` must package it; if it does not, say so and fix the build configuration, not the path).
- [ ] **Step 5:** `make test` and `make lint` pass. `make build`, then with the database up `docker compose --profile app up -d app` and `curl -s localhost:8000/healthz` prints `{"status":"ok"}`.
- [ ] **Step 6 (lead):** Open the page, ask one answerable and one unanswerable question, and screenshot both cards in light and narrow layouts for the owner.

### Task 7: Answer hand check, notes, and the reading guide

**Files:** Modify `docs/week-2-notes.md`, `README.md`, `docs/design.md`. Create `docs/walkthrough-week-2.md`.

- [ ] **Step 1 (lead): Hand check, labelled as one.** Run all 35 questions (`evals/seen.yaml` and `evals/fresh.yaml`) through `make ask ... --json` and record per question in `docs/week-2-notes.md`, section "Answer check": status; for the 28 answerable ones, whether a cited passage is the expected section, and whether the answer matches that section read by eye; for the 7 unanswerable ones, whether it refused. Report four counts as they are: answered correctly, answered wrongly, refused when answerable, answered when unanswerable. State that the judge is the agent that built the system and that week 3 replaces this with a graded eval.
- [ ] **Step 2 (lead):** Record measured cost and time from the logged token counts: median and total input and output tokens per answer, median seconds per answer, and the dollar total at the published price for the model used.
- [ ] **Step 3:** Write `docs/walkthrough-week-2.md`, at most 120 lines, same reader as week 1: the path of one question through `api.py`, `answer.py`, `retrieve.py` and back; why refusal rests on citations and not on scores; what each retrieval stage does and what the bake-off showed; the idioms new this week (`Protocol` as a seam for fakes, `Callable` type aliases, FastAPI dependency wiring, `Literal`); five small changes to try with the test that confirms each.
- [ ] **Step 4:** Update `README.md`: status, `make serve`, `make ask`, `make eval-retrieval`, the bake-off table, and the hand-check counts, each marked as a hand check. State only what was measured.
- [ ] **Step 5 (lead):** Update ECS: tech debt 320 with the measured result, a decision row for the chosen retrieval mode, and week-3 tasks (corpus growth to 50-100, the graded eval set, any label fixes).
- [ ] **Step 6:** `make lint` and `make test` pass.

## Deferred, on purpose

- Corpus growth toward 50-100 documents: week 3, after retrieval is measured (more documents before then makes misses worse and moves the baseline).
- Streaming the answer to the page; conversation memory; prompt caching (each request's passages differ, so there is no shared prefix worth caching yet).
- Audit log, role-based access, the protected-health-information note: week 4, unchanged.
- Chunking fixes (ECS tech debt 321): only if the week-3 eval shows they cost accuracy.
