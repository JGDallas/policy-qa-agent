# Week 4 reading guide

Paths are relative to the repo root. Line numbers were correct at commit `e246ef2` (the commit
this guide was written on top of); if they have drifted, search for the name. Run `make up`
first: the access and audit tests read the real database, and without it they are skipped. No
test in this guide calls the Anthropic API: each one uses a fake answerer or retrieves only.

Week 4 added three small things to the service: who is asking (`access.py`), what they may see
(a `where` clause and a manifest field), and a record of what happened (`audit.py`). The
numbers it produced are in `docs/week-4-notes.md`.

## Reading order

1. `corpus/manifest.yaml`: the comment at the top says how a document gets its audience; then
   look at one tagged entry (`audience: management` on `umc-lv-hr-manual`).
2. `src/policyqa/access.py`: users, roles, tokens. The smallest new file with the most new ideas.
3. `src/policyqa/retrieval/search.py` (the `where d.audience = any(%s)` lines), then
   `retrieval/retrieve.py`: how the role's audiences reach both searches.
4. `src/policyqa/ingest/load.py` (`sync_metadata`, `prune_removed`) and
   `ingest/__main__.py`: how a changed audience reaches the database.
5. `migrations/003_audit.sql`, then `src/policyqa/audit.py`: the table and the code that fills it.
6. `src/policyqa/api.py`: where the three meet. Read `ask` (`api.py:195`) first, then
   `answer_or_http_error` (`api.py:142`).
7. `src/policyqa/static/index.html`: the token field and the warning.
8. Tests beside each: `tests/test_access.py`, `test_audit.py`, `test_api.py`, `test_load.py`,
   `test_ingest.py`, `test_fetch.py`.
9. `docs/phi-design-note.md` and `docs/demo-script.md`, which are documents, not code.

## What each function is for

`src/policyqa/access.py`

- `ROLE_AUDIENCES` (`access.py:20`): the whole access policy in five lines: which audiences each
  role may read. A test pins it exactly, and another checks every value is an audience the
  manifest allows.
- `User` (`access.py:33`): an id and a role; `audiences` looks the role up.
- `hash_token` (`access.py:42`) and `new_token` (`access.py:46`): a token is 32 random bytes, and
  only its sha256 hash is ever stored.
- `parse_access_tokens` (`access.py:50`): reads the `ACCESS_TOKENS` setting. Its error messages
  never repeat the setting's text, so a bad value cannot leak into a log.
- `user_for_header` (`access.py:81`): the user a `Bearer <token>` header names, or `None`. It
  compares with `hmac.compare_digest` against every stored hash, with no early exit.
- `main` (`access.py:98`): what `make token` runs: print a token, then the entry to store.

`src/policyqa/audit.py`

- `AuditEntry` (`audit.py:28`): one row, as a value. It is just data, with no behaviour.
- `entry_for_answer` (`audit.py:43`) and `entry_for_error` (`audit.py:67`): turn an answer, or an
  exception, into an entry. The error entry keeps the exception's class name and nothing else.
- `record` (`audit.py:89`): one insert. It logs the audit id and status, never the text.
- `record_in_own_connection` (`audit.py:118`): the version the service uses, on its own
  connection so no other transaction can roll the row back.
- `prune` (`audit.py:124`) and `show` (`audit.py:134`): what `make audit-prune` and `make audit`
  run.

`src/policyqa/api.py`

- `ask` (`api.py:195`): checks the token, and only then reads the body. That order is the point.
- `answer_or_http_error` (`api.py:142`): answers, records, and turns each known failure into the
  right HTTP error. Every path ends in `_record`.
- `_record` (`api.py:133`): writes the row, and if that fails raises a 503 so the answer is never
  returned. This is the fail-closed rule in one place.
- `create_app` (`api.py:177`): parses the tokens once at startup (a bad setting stops the
  service here), warns once if there are none, and takes a fake answerer and a fake recorder for
  tests.

`src/policyqa/ingest/`

- `AUDIENCES` (`fetch.py:22`): the three allowed values; `load_manifest` rejects a missing value and anything else.
- `sync_metadata` (`load.py:83`): one `update ... where ... is distinct from`, so a retag is a
  row update and the chunks and embeddings are untouched.
- `prune_removed` (`load.py:105`): deletes documents no longer in the manifest, and refuses an
  empty list. Called only after a full ingest (`ingest/__main__.py:152`).

`src/policyqa/retrieval/`

- `SEARCH_SQL` (`search.py:37`) and `KEYWORD_SQL` (`search.py:55`): both filter on
  `d.audience = any(%s)`. `retrieve` (`retrieve.py:58`) takes `audiences` and hands it to both,
  so every mode inherits the filter.

## How one question goes now, start to finish

1. The page sends `POST /api/ask` with `Authorization: Bearer <token>` and the question
   (`index.html:282`).
2. `ask` (`api.py:195`) calls `user_for_header`. No match: 401, and nothing else runs.
3. The body is checked (1 to 500 characters); a bad one is a 422 and leaves no row.
4. `answer_or_http_error` calls the answerer with the question and the `User`
   (the real one is `_real_answerer`, `api.py:100`, whose inner `answerer`, `api.py:104`, passes
   `user.audiences` down to retrieval).
5. Retrieval searches only documents whose audience the role may read. The model sees only those
   passages.
6. The answer, or the failure, becomes an `AuditEntry` and `_record` writes it. If the write
   fails the user gets a 503 and no answer text.
7. The response carries the answer, the cited passages and the role.

## Idioms new this week

- Hashing a secret before storing it, and comparing in constant time: the service can check a
  token but cannot show anyone one.
- Checking before reading: `ask` looks at the header before it touches the body, so the order of
  two lines is a security property (and a test).
- An error that names the problem but not the value: `parse_access_tokens` and the audit's
  `error` column keep a class name, never the text that caused it.
- Fail closed: when the safety record cannot be written, the feature stops, not the record.
- A column that was waiting: `documents.audience` existed since the first migration; week 4 only
  had to fill it and filter on it.

## Five small changes to try

Each was run at commit `e246ef2` by the agent that wrote this guide: the change was made, the
named test was run and failed as described, then the file was restored with
`git checkout -- <file>`. The `git diff` was empty afterwards. None calls the API. They need the
database running (`make up`) only where stated. After each, undo it before trying the next.
All five were run again after the final-review fixes (the line numbers below are current)
and failed as described; the code was restored from a copy afterwards.

1. Let a role see every document. In `src/policyqa/retrieval/search.py:37` change
   `where d.audience = any(%s)` to `where true or d.audience = any(%s)`. Test:
   `uv run pytest -q tests/test_access.py -k front_desk_never` (needs the database) fails 6
   times, once per retrieval mode, on the assertion that no clinical or management passage
   reaches `front_desk`. This is the line the whole access rule rests on.
2. Show the answer when the audit row cannot be written. In `src/policyqa/api.py:139` change
   `raise HTTPException(503, AUDIT_FAILED) from error` to `return`. Test:
   `uv run pytest -q tests/test_api.py -k "audit_row_cannot_be_written or also_fails"` fails
   twice: one gets 200 where it expects 503, the other 502 where it expects 503. The fail-closed
   rule is that one line.
3. Stop recording failures. In `src/policyqa/api.py:156` replace the `_record(...)` line with
   `pass`. Test: `uv run pytest -q tests/test_api.py -k failed_answer_is_recorded` fails 4 times
   (one per error kind: incomplete, database, model, unknown) with "not enough values to
   unpack (expected 1, got 0)": there is no audit row where one is expected. This is Review
   Focus 4.
4. Record every passage sent as if it were cited. In `src/policyqa/audit.py:56` change
   `for i in cited_indexes(answer)` to `for i in range(len(answer.passages))`. Test:
   `uv run pytest -q tests/test_audit.py -k lists_exactly` fails: the cited chunk ids come back
   as `[100, 101, 102, 103]` where `[102, 100]` is expected. The log would then claim the answer
   relied on passages it never cited.
5. Make the scheme case-sensitive. In `src/policyqa/access.py:86` change
   `scheme.lower() != "bearer"` to `scheme != "Bearer"`. Test:
   `uv run pytest -q tests/test_api.py tests/test_access.py` fails twice
   (`test_a_scheme_in_any_case_is_accepted` and `test_a_good_token_finds_its_user_in_any_scheme_case`):
   a valid token sent as `bearer ...` now gets 401. HTTP schemes are case-insensitive, and
   tools differ in how they write it.

## Commands

`make token USER=amira ROLE=front_desk` (or `clinical`, `manager`) prints a new token and the
entry to merge into `ACCESS_TOKENS` in `.env`. `make audit` (`ARGS="--limit 50"`) prints the
newest audit rows; `make audit-prune` deletes rows older than `AUDIT_RETENTION_DAYS`.
`make eval`, `make eval-retrieval` and `make eval-misses` take `ARGS="--role front_desk"` (or
`clinical`; the default is `manager`). `make ingest ARGS=--skip-fetch` applies a changed
audience to the database without re-embedding. `make test`, `make lint`.

`make eval`, `make eval-retrieval` with a rewrite mode, `make ask`, `make serve` followed by a
question, and `make eval-misses` with `--rewrite` call the API and cost money. A `make eval` run
of 48 questions costs about $2.40.
