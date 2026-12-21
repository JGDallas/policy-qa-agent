# Week 4: Roles, Audit Log, PHI Note, Demo Script and Offer — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every question is asked by a known user with a role, retrieval only sees the documents that role may see, every question and answer is kept in an audit table, and the owner has a PHI design note, a demo script and a draft clinic offer.

**Architecture:** A bearer token per user, configured in the environment, maps to one of three roles; the role maps to the `documents.audience` values retrieval may search, through the `audiences` argument that already runs from `answer_question` to the SQL. The API writes one `audit_log` row per question in Postgres and refuses to return an answer it could not record. Stdout logs keep their week-2 rule: no question or answer text.

**Tech Stack:** Python 3.12, FastAPI, psycopg, Postgres + pgvector, pytest, ruff; no new dependency.

**Spec:** `docs/design.md` (week 4 row, the Goals list, the Service exposure and Access roles rows) and the owner's goal message of 2026-12-20 (recorded in the ledger).

## Global Constraints

- Postgres + pgvector, Claude via the Anthropic API with model ids only in Settings, local embeddings, no agent framework, no Rust.
- No PHI anywhere: not in code, tests, fixtures, documents, demo questions or the audit table during this work. Demo and test questions are about policies, never about a named or described patient.
- Fetched documents are never committed.
- Refusals never by score cutoff.
- Stdout/stderr logs never contain question or answer text, user tokens or token hashes. The audit table is the one place question and answer text is stored (this plan is the audit-log design that says how).
- The service stays published on `127.0.0.1` only. Nothing in this plan exposes it further; that stays the owner's.
- State only what was measured; hand checks are marked as hand checks; every table gives date, commit, corpus size and run count.
- Implementers do not commit; implementers and reviewers never call the Anthropic API (no `make ask`, `make eval*`, `make search`, `make serve` followed by a question); only the lead runs paid checks. Reviewers that run code set `PYTHONDONTWRITEBYTECODE=1`.
- No secrets in the repository: tokens are generated at run time and live only in the git-ignored `.env`.

## Review Focus

1. A request with no token, a wrong token, a malformed header or a token for an unknown role gets 401 and never reaches retrieval or the model. Test in Task 2.
2. A `front_desk` user can never receive a passage from a `clinical` or `management` document, through any retrieval mode, including the rewrite and keyword paths. Test in Task 2.
3. When the audit row cannot be written (database down, constraint error), the user gets an error and no answer text. Test in Task 3.
4. A refusal, a model error and an answer-incomplete error each still leave an audit row (with status and error class), so the log covers every question asked. Test in Task 3.
5. Changing only `audience` in the manifest reaches the database on the next ingest without re-embedding. Test in Task 1.

---

### Task 1: Audiences in the corpus, and metadata that follows the manifest

**Files:** Modify `src/policyqa/ingest/load.py`, `src/policyqa/ingest/__main__.py` (only where it calls the skip check), `corpus/manifest.yaml`, `corpus/manifest.yaml` header comment, `tests/test_load.py` or `tests/test_ingest.py`.

**Interfaces**
- Produces: audience values `all`, `clinical`, `management` (lower case, exactly these); `policyqa.ingest.load.sync_metadata(conn, entry: ManifestEntry) -> bool` updating `title, publisher, source_url, format, audience` of an existing document row and returning whether anything changed; ingest calls it for every document it skips as current and logs `metadata_updated` with the document id when it returns True.
- `load_manifest` rejects an `audience` outside the three values (ValueError naming the entry).
- `policyqa.ingest.load.prune_removed(conn, keep_ids: set[str]) -> list[str]`: deletes documents (and their chunks) whose id is not in the manifest and returns the deleted ids; ingest calls it after loading and logs `document_removed` with each id. A run with `--skip-fetch` prunes too. (Week-3 final review: `mshs-social-media` was removed by hand SQL; a database built earlier would keep it.)

- [ ] **Step 1: Failing tests.** A loaded document whose manifest entry changes only `audience` from `all` to `clinical`: after the ingest step for it, the row's audience is `clinical`, its chunk ids are unchanged (no re-embed), and `sync_metadata` returned True; run again, it returns False. `load_manifest` with `audience: staff` raises ValueError. `prune_removed` with two loaded documents and `keep_ids` naming one deletes the other and its chunks and returns its id; with all ids kept it returns `[]`.
- [ ] **Step 2:** Implement. One `update ... where id = %s and (title, publisher, source_url, format, audience) is distinct from (...)` statement; `rowcount` gives the bool.
- [ ] **Step 3: Tag the corpus**, by this rule, in `corpus/manifest.yaml` (and say the rule in its header comment):
  - `management`: documents whose main subject is managing employees — discipline and corrective action, separation, dispute resolution, just-culture review of staff conduct, HR administration manuals.
  - `clinical`: documents whose main subject is a decision only a licensed clinician makes — prescribing, post-exposure prophylaxis, medical staff rules and privileges.
  - `all`: everything else, including billing, privacy, infection control, patient rights, safety reporting, dress code and conduct rules every employee follows.
  - Expect roughly 5-8 `management` and 4-6 `clinical`. List every non-`all` document with one line of reason in the report. Do not change any other field.
- [ ] **Step 4:** `make ingest ARGS=--skip-fetch` exits 0 and logs `metadata_updated` once per retagged document; SQL `select audience, count(*) from documents group by 1` matches the manifest; no document lost chunks. Label checks for the three eval files still pass. `make lint`, `make test`.

### Task 2: Users, roles and role-filtered answers

**Files:** Create `src/policyqa/access.py`, `tests/test_access.py`. Modify `src/policyqa/config.py`, `src/policyqa/api.py`, `src/policyqa/answer.py` (only `build_deps`/caller wiring if needed), `src/policyqa/static/index.html`, `src/policyqa/evals/answers.py`, `src/policyqa/evals/retrieval.py`, `src/policyqa/evals/misses.py`, `Makefile`, `.env.example`, `tests/test_api.py`, `tests/test_config.py`, `tests/test_eval_answers.py`, `tests/test_eval_retrieval.py`.

**Interfaces**
- `policyqa.access`:
  - `ROLE_AUDIENCES: dict[str, tuple[str, ...]] = {"front_desk": ("all",), "clinical": ("all", "clinical"), "manager": ("all", "clinical", "management")}`.
  - `@dataclass(frozen=True) class User: id: str; role: str` with `audiences` property from `ROLE_AUDIENCES`.
  - `hash_token(token: str) -> str`: sha256 hex.
  - `parse_access_tokens(raw: str) -> dict[str, User]`: `raw` is JSON `{"<sha256 hex>": {"user": "<id>", "role": "<role>"}}`; raises ValueError for bad JSON, a key that is not 64 lowercase hex characters, a missing user, or a role not in `ROLE_AUDIENCES`. Empty string gives `{}`.
  - `user_for_header(header: str | None, users: dict[str, User]) -> User | None`: accepts exactly `Bearer <token>` (scheme case-insensitive, one space); anything else, or an unknown token, gives None.
  - `new_token() -> str`: `secrets.token_urlsafe(32)`.
  - CLI `python -m policyqa.access --user ID --role ROLE`: prints the new token on one line and, on the next, the JSON entry to add to `ACCESS_TOKENS`. `make token USER=... ROLE=...` runs it.
- `Settings.access_tokens: str = ""` (env `ACCESS_TOKENS`); parsed once at app creation; a parse error stops startup with the ValueError message (no token in it).
- API: `Answerer = Callable[[str, User], Answer]`; the real answerer passes `user.audiences` to `answer_question`. `POST /api/ask` reads `Authorization`; no user → 401 `{"detail": "Sign in with your access token."}` before the body is used. The response gains `"role": user.role`. `/`, `/healthz`, `/readyz` stay open. With no tokens configured the app starts, logs `no_access_tokens` once at warning, and every ask is 401.
- Page: a token field (type `password`, autocomplete off) above the question box, kept in `sessionStorage` under `policyqa-token`, sent as `Authorization: Bearer ...`; on 401 the page shows the detail text and focuses the token field; on success it shows "Signed in as <role>" set with `textContent`. No `innerHTML`.
- Evals: `--role` option on `policyqa.evals.answers`, `.retrieval`, `.misses`, choices `ROLE_AUDIENCES`, default `manager` (sees every document, so scores stay comparable with week 3). The eval header line and the retrieval report record the role.

- [ ] **Step 1: Failing tests** in `tests/test_access.py`: `parse_access_tokens` accepts a good entry and rejects each bad case above; `user_for_header` for `None`, `""`, `"Bearer"`, `"Basic abc"`, `"Bearer  two-spaces"`, an unknown token, a good token (and `"bearer <good>"`); `ROLE_AUDIENCES` exactly as above. `tests/test_api.py`: no header, bad token, unknown token → 401 and the fake answerer is never called; good token → 200, `role` in the body, and the fake answerer received that `User`; a front-desk token reaches the answerer with audiences `("all",)`. A database-backed test (reuse the fixtures in `tests/test_search.py`): with one `all`, one `clinical` and one `management` document, `retrieve` in every mode of `MODES` (fake rewriter, fake reranker) with front-desk audiences returns no passage from the other two. `make test` without `ACCESS_TOKENS` set must still pass.
- [ ] **Step 2:** Run them; they fail. Implement.
- [ ] **Step 3:** `.env.example` gains `ACCESS_TOKENS=` with a comment on `make token`. README section "Users and roles": how to make a token per role, the role table, and that the service stays on 127.0.0.1.
- [ ] **Step 4:** `make lint`, `make test`.
- [ ] **Step 5 (lead): Measure what the roles hide.** `make eval-retrieval` with `ARGS="--runs 1 --mode vector+rewrite --role front_desk"` on the three question files, and the same with `--role manager`. Record which labelled questions drop out for front desk and that each one's labels are on `clinical` or `management` documents. One run; rewrite dollars recorded.

### Task 3: The audit log

**Files:** Create `migrations/003_audit.sql`, `src/policyqa/audit.py`, `tests/test_audit.py`. Modify `src/policyqa/api.py`, `src/policyqa/config.py`, `Makefile`, `.env.example`, `tests/test_api.py`.

**Interfaces**
- Table `audit_log`: `id bigserial primary key, asked_at timestamptz not null default now(), user_id text not null, role text not null, question text not null, status text not null` (one of `answered`, `not_found`, `declined`, `error`), `answer_text text` (null on error), `cited jsonb not null default '[]'` (list of `{"chunk_id", "document_id", "section_path"}` for the passages the answer cites), `sent_chunk_ids bigint[] not null default '{}'` (every passage sent to the model), `answer_model text`, `input_tokens int`, `output_tokens int`, `error text` (exception class name only), `ms int not null`. Index on `asked_at`. Idempotent (`create table if not exists`).
- `policyqa.audit.record(conn, entry: AuditEntry) -> int` (returns id); `AuditEntry` a frozen dataclass of the columns above minus `id`/`asked_at`; `entry_for_answer(user, question, answer, ms) -> AuditEntry`; `entry_for_error(user, question, error, ms) -> AuditEntry`; `prune(conn, older_than_days: int) -> int` deleting rows older than that and returning the count; CLI `python -m policyqa.audit show [--limit N]` printing the newest rows (id, time, user, role, status, first 80 characters of question, cited document ids) and `python -m policyqa.audit prune`; `make audit` and `make audit-prune`.
- `Settings.audit_retention_days: int = 90`.
- `/readyz` also checks that the `audit_log` table exists (`select 1 from audit_log limit 1`), since the service now refuses answers it cannot record.
- Audit writes never go through `policyqa.logs`; the audit module logs only ids, statuses and error class names.
- API flow for `/api/ask`: authenticate → answer → build the entry (answer or error) → `record` → respond. If `record` raises, respond 503 `{"detail": "The answer could not be recorded, so it is not shown. Try again later."}` and do not return the answer; log `audit_write_failed` with the exception class only. Known answer errors (503 database, 502 incomplete, 503 model) are recorded with status `error` before the HTTP error is raised; an unknown exception is recorded as `error` too, then re-raised.
- The audit connection is the API's own (`connect()`), separate from the answerer's, so a failed answer transaction cannot roll back the audit row.

- [ ] **Step 1: Failing tests** (`tests/test_audit.py`, database-backed): `record` round-trips every column; `prune(conn, 90)` deletes a row with `asked_at` 91 days ago and keeps one from 89 days ago; `entry_for_answer` for an answered fake Answer lists exactly the cited passages; for a `not_found` answer `cited` is empty and `answer_text` is the refusal sentence. `tests/test_api.py` with a fake recorder: answered → one entry, status `answered`; refusal → `not_found`; fake answerer raising `AnswerError` → entry `error`/`AnswerError` and the 502; recorder raising → 503 with the audit message and the answer text absent from the response body; 401 → no entry (no user to record). A test that captures log output for an answered request asserts the question text and the answer text appear in no log line.
- [ ] **Step 2:** Run; fail. Implement. `make migrate` applies 003.
- [ ] **Step 3:** README "Audit log" section: what is stored, where, who can read it (anyone with database access), retention and `make audit-prune`, and that stdout logs never hold the text.
- [ ] **Step 4:** `make lint`, `make test`.
- [ ] **Step 5 (lead): Live check.** `make migrate`; start the service; make three tokens (one per role) into `.env`; ask one question per role with `curl` (a policy question with no patient detail), plus one with no token. Show `make audit` output and confirm four requests made three rows. About $0.10.

### Task 4: The protected-health-information design note, and a warning on the page

**Files:** Create `docs/phi-design-note.md`. Modify `src/policyqa/static/index.html`, `README.md`.

- [ ] **Step 1:** The page shows, above the question box, exactly: `Ask about policies only. Do not type patient names, dates of birth, record numbers or other patient details.` set with `textContent`.
- [ ] **Step 2:** `docs/phi-design-note.md`, at most one printed page (about 600 words), plain style, for a clinic's IT or compliance lead. Sections: what this proof of concept holds (public policies only; no PHI by design; the warning); where PHI could enter in a real deployment (a staff member types patient details into a question; the answer echoes it) and where it would then be stored or sent (the audit table, the model provider's API, any log or backup); what a real deployment needs before staff may use it with live questions, as a checklist: a signed BAA with every vendor that would receive PHI (model provider, hosting, backups) confirmed in writing, encryption at rest and in transit, access to the audit table limited and itself logged, a retention period set by the clinic's policy, a PHI screen on questions before they leave the clinic's network (named as an option, not built), sign-in through the clinic's identity provider instead of shared tokens, a breach-notification path; and what this repository does today against each item (a two-column table). Do not state any vendor's current BAA, retention or certification terms as fact; write them as questions to confirm with the vendor in writing.
- [ ] **Step 3:** README links the note. `make lint`, `make test`.

### Task 5: The demo script and the clinic offer draft

**Files:** Create `docs/demo-script.md`. In the separate repository `~/10-19-GitRepositories/touchstone-data`, create `docs/offers/clinic-policy-qa.md` on a new branch `docs/clinic-policy-qa-offer` made from `origin/main` in a separate git worktree (that checkout is on another session's branch; do not switch it).

- [ ] **Step 1: `docs/demo-script.md`**, a script for recording a 5-7 minute screen demo: setup commands (`make up`, `make ingest`, `make token` for each role into `.env`, `make serve`), then 6-8 scenes, each with the exact question to type, which role's token, what to point at on screen, and the measured behaviour it shows. Scenes: a cited answer; the citation link opening the source; a correct refusal; the same question as `front_desk` and as `manager` where a `management` or `clinical` document changes the answer; the audit log (`make audit`); the eval command and the README scores. Every question is one from `evals/*.yaml` whose behaviour the README run measured (say which id), and no question mentions a patient. Note at the top: recording and publishing are the owner's.
- [ ] **Step 2: The offer draft**, in the style and length of `docs/offers/startup-foundation.md` in that repository (read it and `cloud-infrastructure.md` first): a fixed-scope pilot for one clinic to stand up this service over the clinic's own policy documents. Price written as `$____ (owner sets)` and nowhere else; no other number pretends to be a price. Scope by week; what the clinic provides (its policy documents and a contact); deliverables (the service on the clinic's network or a private host, the graded eval run on questions the clinic's staff write, the audit log, the PHI note adapted, a handover); out of scope (EHR integration, any patient data, legal or compliance determinations); the no-PHI rule stated plainly; what must be true before live use (the PHI note's checklist); follow-on. Mark it "Draft, not on the website".
- [ ] **Step 3:** In the touchstone-data worktree, commit the offer on its branch with a plain message. Do not push. Report the worktree path, branch and commit.
- [ ] **Step 4 (lead): Run the demo script once** end to end against the running service (each scene's question once), and correct the script where the behaviour differs. About $0.40.

### Task 6: Week-4 measurement, notes and the reading guide

**Files:** Create `docs/week-4-notes.md`, `docs/walkthrough-week-4.md`. Modify `README.md`, `docs/design.md`.

- [ ] **Step 1 (lead): Regression check.** `make eval` once (role `manager`) at the final code. Compare with the week-3 README run's per-run range; record. About $2.40.
- [ ] **Step 2: `docs/week-4-notes.md`** in the style of `docs/week-3-notes.md`: what was built and why each design choice; the audience rule and the tagged documents; what the roles hide (Task 2 Step 5); the audit-log design and the fail-closed rule; the live check; the regression eval; the PHI note in one paragraph; cost in dollars and subagent tokens per task; what is left for the owner.
- [ ] **Step 3: `docs/walkthrough-week-4.md`** in the manner of the week-3 guide: reading order, what each new function is for, three to five changes to try with the test that shows each, each run by you and restored.
- [ ] **Step 4:** `docs/design.md`: week 4 row done with the date; Access roles, Service exposure and a new Audit log row with what was built; README reflects roles, tokens, audit, the PHI note and the demo script.
- [ ] **Step 5:** `make lint`, `make test`.

## Deferred, on purpose

- Sign-in through an identity provider, per-user rate limits and spending caps (the second project, and the PHI note's checklist).
- Exposing the service beyond 127.0.0.1, publishing the demo, choosing a license, making the repository public, setting the offer price: the owner's.
- A PHI detector on questions: named in the note, not built.
- Week-3 Minors not taken by the final fix wave stay in the ledger and ECS.
