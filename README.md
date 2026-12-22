# Policy Q&A agent

Staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents
don't cover it. Public documents only: no patient data or protected health information (see `docs/phi-design-note.md`).

**Status: week 4 of 4 done (roles, tokens, audit log, PHI note, demo script; scores below).** 72
public documents are fetched, split into passages that keep their section path, embedded with
a local model and searchable. A question gets an answer from Claude with citations to the
passages it used, or "I can't find that in the policies." A graded eval of 48 questions runs
with one command; its scores are in "Scores" below. Access roles and the audit log
are described in "Users and roles" and "Audit log"; "What was measured (week 4)" has the
numbers and "Demo" the recording script.

## Run

Needs Docker and [uv](https://docs.astral.sh/uv/).

```
cp .env.example .env
make up        # Postgres with pgvector, schema applied
make ingest    # fetch, chunk, embed, load (first run downloads a ~64 MB model)
make search q="how often must hands be cleaned"
make test
make lint
```

To ask questions you also need an Anthropic API key in `.env` (`ANTHROPIC_API_KEY`).

```
make serve                      # chat page and API on http://127.0.0.1:8000
make ask q="Can a family member stay after visiting hours?"   # question, rewrite, answer; ARGS=--json for one JSON line
make eval                       # graded eval of the answers on every evals/*.yaml, one run
make eval RUNS=3                # three runs; ARGS="--set evals/seen.yaml --limit 5" for a trial
make eval-misses SET=evals/seen.yaml ARGS="--id s01 --rewrite"   # where a labelled chunk ranks
make eval-retrieval             # six retrieval modes on evals/fresh.yaml
make eval-retrieval SET=evals/seen.yaml
```

`make eval` answers every labelled question through the real service code and has a second
model grade each answer; it spends about $2.40 per run of 48 questions (see "Scores").
`make eval-misses` makes one rewrite call per question when you add `--rewrite`.
`make eval-retrieval` takes `SET` and passes `ARGS` on to the module:

```
make eval-retrieval SET=evals/grown.yaml ARGS="--runs 5 --out evals/runs/bakeoff.json"
```

The same thing without make: `uv run python -m policyqa.evals.retrieval --set evals/grown.yaml --runs 5 --out evals/runs/bakeoff.json`.

`--runs N` repeats the measurement with fresh rewrites, `--candidates N` sets how many results
each search contributes before fusion (default 50), `--out FILE` writes the JSON report, and
`--mode NAME` (repeatable) runs only the named modes. Results go under `evals/runs/`, which is
git-ignored: they hold question and answer text.

Each question spends API credit: two model calls (the rewrite, then the answer), about 4
cents, computed from logged tokens (`docs/week-2-notes.md`, "Cost and time"). `make eval-retrieval` also makes
one rewrite call per answerable question, per run. `make eval` adds a judge call per answered
question; see "Scores" for its cost. `/api/ask` needs an access token (next section), and
`make serve` and the compose file publish the service and database ports on 127.0.0.1 only. Do not expose the port.

Other commands: `make fetch` (download only), `make ingest ARGS=--skip-fetch` (reuse `data/`),
`make fmt`, `make build` (service image). `make search` prints the top 5 passages with
document, section, page and URL; the script accepts `-k N` and `--json`. Running `make ingest`
twice is safe: unchanged documents are logged `current` and skipped.

## Users and roles

Each person asks with an access token, and their role decides which documents the answers
may draw on. Make one token per person:

```
make token USER=amira ROLE=front_desk
```

It prints the token on one line (give it to that person; it is not stored anywhere) and, on
the next line, a JSON entry holding only the token's hash. Merge that entry into
`ACCESS_TOKENS` in `.env` (one JSON object, in single quotes, for example
`ACCESS_TOKENS='{"<hash>": {"user": "amira", "role": "front_desk"}, ...}'`) and restart the
service. The chat page has a token field above the question box; it keeps the token for the
tab only. With `ACCESS_TOKENS` empty the service starts but every question gets a 401.

| Role | Documents it may use |
|---|---|
| `front_desk` | `all` |
| `clinical` | `all`, `clinical` |
| `manager` | `all`, `clinical`, `management` |

Each document's audience is set in `corpus/manifest.yaml`. A question from a role never
retrieves a passage from a document outside its audiences, in any retrieval mode. The evals
take `--role` (default `manager`, which sees everything, so scores stay comparable with
week 3). `make ask` (the local command-line tool) is not a user path and reads `all` documents
only. The service listens on 127.0.0.1 only; nothing here exposes it further.

## Audit log

Every question asked of `/api/ask` by a signed-in user leaves one row in the `audit_log`
table of the same Postgres database (migration `003_audit.sql`, applied by `make migrate`):
who asked (user and role), when, the question, the status (`answered`, `not_found`,
`declined` or `error`), the answer text, the passages the answer cites (chunk, document and
section), the id of every passage sent to the model, the model, token counts, how long it
took and, for an error, the exception class name only. A request with no valid token has no
user to record and leaves no row, and a malformed question (422) leaves none either. Refusals and failed answers (database down, model
unavailable, incomplete reply) are recorded too.

The service will not show an answer it could not record: if the row cannot be written the
user gets a 503 and no answer text. `/readyz` also checks that the table exists.

Anyone with access to the database can read the table, question and answer text included.
This table is the only place that text is stored; the service's stdout logs never hold a
question, an answer, a token or a token hash.

`make audit` prints the newest rows (`make audit ARGS="--limit 50"`): id, time, user, role,
status, the first 80 characters of the question and the cited document ids. Rows are kept for
`AUDIT_RETENTION_DAYS` (default 90); `make audit-prune` deletes older ones and prints how
many. Nothing prunes on its own, so run it on a schedule if the log should stay bounded.

## PHI

The corpus is public documents and the service holds no patient data by design. The chat page
warns staff not to type patient details, and that warning is the only control against it:
nothing checks what is typed. A question that did contain PHI would go to the model provider
and be stored in the audit table until pruned. `docs/phi-design-note.md` is one page for a
clinic's IT or compliance lead: where PHI could enter, the seven things a deployment needs
first (agreements with each vendor, encryption, audit-table access, retention, a PHI screen,
sign-in through the clinic's identity provider, a breach path), and what this repository does
for each today (for several, nothing).

## Demo

`docs/demo-script.md` is a script for a 5 to 7 minute screen recording: setup, a cited answer,
a correct refusal, the same question under two roles, the audit log and the scores. Each scene
says whether its behaviour was measured (date, commit, run) or only expected. It uses only
questions that mention no patient. Nobody has recorded it, and nothing in it says where it may
be posted.

## What was measured (week 1)

From `docs/week-1-notes.md`:

- Corpus: 30 documents (18 federal: 7 CMS, 7 HHS OCR, 4 CDC; 12 hospital policies from 7
  organisations). Four of 46 candidate URLs (three OSHA, one HHS) answered `403 Forbidden` and
  were left out, so the corpus has no OSHA document.
- 2,182 passages, none over 1,500 characters; every document produced at least one.
- First full ingest took about 56 seconds, including the model download. The service image is
  687 MB with the model baked in and embeds with no network.
- 10-question hand check, run once, not tuned: 4 of 8 answerable questions had the expected
  document and section in the top 3 results. The two questions the corpus cannot answer
  scored 0.627 and 0.737 on their best passage, and the answerable questions' best passages
  scored 0.719 to 0.787, so a score cutoff alone would not separate them. The misses used
  everyday words where the policy uses its own terms (for example "breach"). Hybrid keyword
  search or re-ranking might help; neither has been tried.

Known limits: PDF headings are guessed from line shapes and sometimes wrong; see
`docs/week-1-notes.md`.

## What was measured (week 2)

From `docs/week-2-notes.md`. One run each, at the commits named there.

**Retrieval bake-off, 20 fresh labelled questions** (`evals/fresh.yaml`). hit@8 means a passage
from the labelled section was among the 8 returned. This set decided the choice.

| Mode | hit@3 | hit@8 | median s |
| --- | --- | --- | --- |
| vector | 11 | 15 | 0.012 |
| hybrid | 11 | 13 | 0.026 |
| hybrid+rerank | 12 | 15 | 0.413 |
| **vector+rewrite** (chosen) | 15 | 17 | 0.021 |
| hybrid+rewrite | 13 | 15 | 0.161 |
| hybrid+rewrite+rerank | 12 | 16 | 0.561 |

The rule (simplest mode within one question of the best) was fixed before the run. Times leave
out the rewrite call, whose median was 2.097 s on this set. Margin over plain vector: two
questions of 20. A repeat could move a question or two.

**Answer hand check, 35 questions.** This is a hand check, judged by the agent that built the
system, one run, not an eval. Week 3 replaced it with the graded eval in "Scores".

- 28 answerable: 24 answered correctly, 0 answered wrongly, 1 refused when answerable, and 3
  with status `answered` whose text says the passages do not cover the question. Those 3 are
  not counted as correct.
- 7 unanswerable: 6 refused, 1 status `answered` (its text says the passages give no
  temperature and states none).
- Cost and time: about 4 cents and a median of 8.1 s per question, computed from logged
  tokens at the published price, not from a bill.

## What was measured (week 3)

From `docs/week-3-notes.md`, which names the date, commit, corpus size and number of runs of
every table.

- **Corpus** (2026-12-20, the final count at commit `061a68d`): grew from 30 to 72 documents (4,103 passages). 43 were added; one was dropped because its
  text carries a named staff member's contact details. One original document (`uci-dress-code`)
  was withdrawn by its publisher and is loaded from a saved copy, so a fresh clone builds 71 of
  72 documents (ECS tech debt 324) and one question's label then does not resolve.
- **Retrieval** (2026-12-20, commit `061a68d`, 72 documents, 5 runs): `vector+rewrite` stays
  the mode by the week-2 rule. hit@8 on the 20 fresh questions was 18, 17, 17, 18, 18; plain
  vector search scored 16 on every run. The rewrite stays on `claude-opus-5-5` (same date,
  commit, corpus and 5 runs, 190 rewrite calls per model): Sonnet and Haiku had the same
  median but a lower worst run.
- **200 candidates per search** (2026-12-20, commit `ba53941`, 30 documents, 5 runs): sending
  200 candidates instead of 50 did not help. This was not re-measured at 72 documents.
- **Partial answers** (2026-12-20, 30 documents, one run each): a reply that does not state the
  answer now becomes "I can't find that in the policies" (prompt change, commit `eba9350`). A
  third "partly answered" status (commit `0b4e1e8`) was built, flagged 4 of 26 correct answers
  against a limit of 2, and was dropped.

## What was measured (week 4)

From `docs/week-4-notes.md`, which names the date, commit, corpus size and number of runs of
every table.

- **Audiences** (corpus at 2026-12-21, 72 documents): 11 are not `all` (6 `management`, 5
  `clinical`). Retagging reaches the database without re-embedding (11 updated, 0 re-embedded).
- **What roles hide** (2026-12-21, commit `20c7251`, 72 documents, `vector+rewrite`, one run per
  role, retrieval only): hit@8 for `manager` and `front_desk` on `seen` 7 and 7 of 8, `fresh`
  18 and 18 of 20, `grown` 9 and 7 of 10. Only g03 and g07 stop being found for front desk;
  their labelled documents are `clinical` and `management`.
- **Live check** (2026-12-21, commit `22c4f39`, one run): one question per role answered with
  citations; a request with no token got 401 and left no row; the audit table held exactly the
  three rows.
- **Regression eval** (2026-12-21, commit `d6cb3f2`, 72 documents, role `manager`, one run of
  48 questions, model-graded, $2.35): 34 of 38 answerable correct, 0 wrong, 1 partial, 3
  refused (s01, f11, g08); 10 of 10 unanswerable refused. Week 3's three runs gave 32, 35 and
  33 correct, so this one run is inside that range. One run cannot show a small change.

## What was measured (week 5)

From `docs/week-5-notes.md`. Fusing the two searches with a constant of 10 instead of 60, and
sending 12 passages instead of 8 (2026-12-22, commit `7ec3eb5`): the passage that states the answer
is among those sent for 53 of 58 answerable questions, up from 50, with none lost. The ten
questions written after the setting was chosen show no change (9 of 10). One graded
run of 48 questions: 35 of 38 answerable correct, 0 wrong, 3 refused (s01, f11, g06); 10 of 10
unanswerable refused; 32 of 35 judged answers fully supported. That is level with the three runs
before (33 to 34 correct, 33 to 35 supported), not a measured gain. The table in "Scores" is still
from before this change.

Two later fixes the same day, checked mainly on retrieval. Wrapped sentences such as "42 CFR 482 and
below..." are no longer read as section headings, and search compares every passage exactly instead
of using an approximate index, which lost the best match for 6 of 68 questions after documents were
reloaded. The passage is now sent for 54 of 58 questions; f11 is the one gained. Of the five questions
whose labels moved, graded once, four are correct and supported. f11 is still refused, which looks
right: its passage covers a CMS contractor, not the plan's investigator the question asks about.
f11 was then reworded (graded once: correct), and f04 and g08 got labels for other passages that state
the answer. That makes 56 of 58, a label correction rather than better search. Still missed: s01, k10.
After pulling, run `make migrate` and `make ingest`.

Then the next passage of the same section was sent along with each of the 12 (`FOLLOW_PASSAGES`):
58 of 58 on the same questions, for about 42% more text. One graded run (commit `3b2cadf`, $4.19): 37 of
38 answerable correct, 1 wrong (f19), 0 refused; 10 of 10 unanswerable refused; 37 of 38 fully supported;
and 10 of 10 on ten new questions. In f19 one policy contradicts itself and the answer gave one side.

## Scores

The table below was measured with `claude-opus-5-5` writing the answers. The answer model is now
`claude-opus-5-6`; see "Answer model change" at the end of this section.

```
date: 2026-12-21  commit: 061a68d  corpus: 72 documents, 4103 chunks  runs: 3  models: answer claude-opus-5-5, rewrite claude-opus-5-5, judge claude-opus-5-5
```

48 questions per run (38 answerable, 10 unanswerable), 3 runs, so 114 answerable and 30
unanswerable question-runs. The count and percentage are over all three runs; min and max are
the lowest and highest single run.

| Measure | All 3 runs | Min of a run | Max of a run |
| --- | --- | --- | --- |
| Answer accuracy (correct, of answerable) | 100 of 114 (87.7%) | 32 of 38 (84.2%) | 35 of 38 (92.1%) |
| Wrong answers (of answerable) | 1 of 114 (0.9%) | 0 of 38 (0.0%) | 1 of 38 (2.6%) |
| Partial answers (of answerable) | 3 of 114 (2.6%) | 1 of 38 (2.6%) | 1 of 38 (2.6%) |
| Refusals of answerable questions | 10 of 114 (8.8%) | 2 of 38 (5.3%) | 4 of 38 (10.5%) |
| Correct refusals of unanswerable questions | 30 of 30 (100%) | 10 of 10 (100%) | 10 of 10 (100%) |
| Correct answers that cite the labelled section | 94 of 100 (94.0%) | 30 of 32 (93.8%) | 33 of 35 (94.3%) |
| Answers fully supported by their citations (of those judged) | 100 of 104 (96.2%) | 31 of 34 (91.2%) | 36 of 36 (100%) |

Cost: $2.39, $2.42 and $2.37 for the three runs, $7.18 in all, computed from logged tokens at
the published prices, not read from a bill. `make eval` spends about $2.40 per run of 48
questions.

To reproduce:

```
make eval RUNS=3
```

How to read it:

- **The judge is a model.** Each answer is graded by `claude-opus-5-5`, the same model that
  wrote the answers in this table, against a reference we wrote. On 28 answers saved from week 2 it agreed
  with the hand check on 26 of 28, twice; one of the 28 verdicts changed between two runs on
  identical input. That hand check was made by the agent that built the system, not the owner.
  So these are model-graded scores. They are not an audit by a person.
- **Three runs of the same questions** show how much the model and the judge vary, not how the
  service would do on questions nobody has seen. The three files are `evals/seen.yaml` (8
  answerable and 2 unanswerable; reported but not used to decide in week 2), `evals/fresh.yaml`
  (20 and 5; the set that decided in week 2) and `evals/grown.yaml` (10 and 3; new in week 3,
  on documents added this week).
- **The one wrong answer** (question g06, run 1) gives the general incident-reporting steps of
  the cited policy and leaves out the serious-harm escalation chain the question asks for. The
  judge called the same kind of answer partial in the other two runs. The lead agent's reading of
  the answer against the reference is that it is incomplete; the judge found its statements
  in the cited passages.
- **Two questions are always refused** (s01 and f11): their labelled passage is not among the
  8 sent. Some grown questions have labels on wide sections, so the "cites the labelled
  section" figure is lenient on those.

**Answer model change** (2026-12-22, commit `845300f`, 72 documents, 3 runs, role `manager`,
rewrite and judge still `claude-opus-5-5`, $6.88). With `claude-opus-5-6` writing the answers: 101
of 114 answerable correct (88.6%; runs 34, 34 and 33 of 38), 0 wrong, 4 partial, 9 refused; 30 of
30 unanswerable refused; 102 of 105 judged answers fully supported. That is level with the table
above, not a measured gain. Median answer length fell from 1,244 to 864 characters. In all 9
refusals the labelled passage was not among the 8 sent. g06 was partial in every run. Between
the two measurements some references were reworded and code outside the answer prompt changed.
Questions ran in parallel, so times are not comparable. Opus 5.6 needs 30-day data retention at
Anthropic unless the organisation is exempt; settle that before a clinic uses it, or set
`ANSWER_MODEL=claude-opus-5-5`.

## Layout

```
corpus/manifest.yaml     documents the agent may answer from (URLs; files are not committed)
migrations/              SQL schema, applied by `make migrate`
src/policyqa/config.py   settings from environment variables
src/policyqa/logs.py     JSON structured logs
src/policyqa/db.py       database connection
src/policyqa/ingest/     fetch, extract, chunk, embed, load, pipeline
src/policyqa/retrieval/  search, fuse, rewrite, rerank, retrieve (the pipeline)
src/policyqa/answer.py   question to cited answer or refusal
src/policyqa/access.py   users, roles, tokens (hashes only)
src/policyqa/audit.py    the audit log: one row per question
src/policyqa/api.py      FastAPI service; src/policyqa/static/ is the chat page
src/policyqa/evals/      retrieval bake-off, graded eval (answers, judge, cost), miss report
evals/                   labelled question sets (seen, fresh, grown); evals/runs/ is git-ignored
docs/walkthrough-week-1.md ... docs/walkthrough-week-4.md  reading guides for the code (week 4: roles, tokens, audit)
docs/week-4-notes.md     what week 4 built, measured and left open; the owner's list
docs/design.md           the design and the plan
docs/phi-design-note.md  one page on protected health information: what is held, what a real deployment needs
docs/demo-script.md      script for the recorded demo (not recorded)
```

Configuration is environment variables only; see `.env.example`.
