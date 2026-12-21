# Week 4 notes

Week 4 added who may ask (access tokens and three roles), what each role may see (an audience
on every document, applied in retrieval), a record of every question (the audit log), a note on
protected health information (PHI), a demo script and a draft offer. It also re-ran the graded
eval once to check that none of this lowered the scores. Every table below names its date,
commit, corpus size and number of runs. A number that comes from one run says so, and a hand
check says it is a hand check.

"The lead" in this file is the coordinating agent, not the owner: no person audited these
numbers. All dates are 2026-12-21 (the ledger's date for the week's work).

The raw result files (the role measurement in `.superpowers/sdd/`, the regression eval in
`evals/runs/w4-regression-d6cb3f2/`) are not committed: they hold question and answer text and
sit in git-ignored folders. This file is the record; its numbers were copied from the lead's
ledger and from those files.

Commits named below are on the branch `week4/access-audit-handover`, which starts at
`37d0d62` (week 3 merged, PR #3). The work is ECS tasks 184 to 189, one per plan task.

## What was built, and why each choice

### 1. Audiences on documents (task 184, `1791512`, `8f0bae0`)

Every manifest entry carries `audience: all | clinical | management`
(`src/policyqa/ingest/fetch.py:22`; any other value is refused by `load_manifest`,
`fetch.py:67` to `71`: a missing audience is refused too, because it is an access field and has
no default). The column existed since the first migration; week 4 fills it and uses it.

**The audience rule** (the comment at the top of `corpus/manifest.yaml`): a document is
tagged by its main subject.

- `management`: managing employees (discipline and corrective action, separation, dispute
  resolution, review of staff conduct after events, HR administration manuals).
- `clinical`: a decision only a licensed clinician makes (prescribing, post-exposure
  prophylaxis, medical staff rules and privileges).
- `all`: everything else, including billing, privacy, infection control, patient rights, safety
  reporting, dress code and conduct rules every employee follows.

**The 11 documents that are not `all`** (database after ingest: `all` 61, `clinical` 5,
`management` 6, of 72 documents and 4,103 chunks):

| Audience | Documents |
| --- | --- |
| `management` (6) | `ut-dispute-resolution`, `ut-separation`, `ut-corrective-action`, `utmc-just-culture`, `umc-lv-hr-manual`, `uhnj-competency` |
| `clinical` (5) | `cdc-hiv-pep`, `cdc-opioid-pdf`, `fda-opioid`, `dea-telemedicine`, `ucsf-medstaff-rules` |

The tagging is the agent's reading of each document's subject, not a decision by the clinic or
the owner. Two calls were borderline and were ruled by the rule above: `uhnj-competency` is
HR-department policy on assessing employee competency, so `management`; `cdc-hepb-hcp`
(a clinical overview of hepatitis B, mostly prevention) stays `all`. If either is wrong, front
desk sees or misses one document.

**The audience reaches the database without re-embedding.** `sync_metadata`
(`src/policyqa/ingest/load.py:83`) copies title, publisher, URL, format and audience onto an
existing row when they differ, leaving chunks and embeddings alone. The real ingest after
tagging (`make ingest ARGS=--skip-fetch`): 11 `metadata_updated`, 0 documents re-embedded.
Audience is synced for every manifest entry on every full ingest, before fetch or extract
outcomes, so a fetch failure or a withdrawn entry cannot leave an old audience in place.
Review Focus 5 (changing only `audience` reaches the database on the next ingest) is tested in
`tests/test_load.py` and `tests/test_ingest.py`.

**A document removed from the manifest is removed from the database.** `prune_removed`
(`load.py:105`) runs on a full ingest only, called from `main` (`ingest/__main__.py:152`), never
on a partial run, because a partial list would delete the rest. It refuses an empty set of ids
(a review finding: an empty manifest file would have deleted every document). It has no size
guard beyond that: the manifest is committed, so a truncated manifest shows in `git diff`. If
it were truncated by mistake and ingested, documents would go until the next ingest re-adds
them, at the cost of re-embedding.

### 2. Tokens and roles (task 185, `20c7251`)

`src/policyqa/access.py` holds the whole design.

| Role | Audiences it may read |
| --- | --- |
| `front_desk` | `all` |
| `clinical` | `all`, `clinical` |
| `manager` | `all`, `clinical`, `management` |

(`ROLE_AUDIENCES`, `access.py:20`.) A person asks with `Authorization: Bearer <token>`.

- **Only hashes are stored.** `make token USER=... ROLE=...` prints a fresh random token
  (`new_token`, `access.py:46`) and, on the next line, a JSON entry holding the token's sha256
  hash. The token is not kept anywhere; the `ACCESS_TOKENS` setting in the git-ignored `.env`
  holds hashes only. Why: a leaked `.env` or log then does not hand out working tokens.
- **Constant-time compare.** `user_for_header` (`access.py:81`) hashes the presented token and
  compares it with every stored hash using `hmac.compare_digest`, with no early exit. Why:
  an ordinary `==` can leak how many leading characters matched; the cost of avoiding that is
  three lines. (This was the lead's ruling; the brief was silent on it.)
- **401 before the body.** `/api/ask` checks the header before it reads the request body
  (`api.py:197` to `199`), so a stranger learns nothing from the body being valid or not: a
  malformed-JSON body with no token gets 401, not 422. A missing, wrong, malformed or
  unknown-role token never reaches retrieval or the model. Review Focus 1; tests in
  `tests/test_api.py` (`test_a_missing_or_bad_token_is_401_and_the_answerer_is_never_called`,
  `test_a_bad_token_gets_401_even_when_the_body_is_not_valid`).
- **A bad setting never echoes itself.** `parse_access_tokens` (`access.py:50`) raises errors
  that name the entry number and the problem, never the setting's text, so a bad value cannot
  reach a log. A bad setting stops startup; an empty one starts the service with a
  `no_access_tokens` warning and every question gets 401.
- **The filter is in the SQL**, not applied after retrieval: both the vector search and the
  keyword search say `where d.audience = any(%s)` (`retrieval/search.py:37` and `:55`), and
  `retrieve` passes the asker's audiences to both (`retrieval/retrieve.py:58`), so the rewrite,
  keyword and rerank paths cannot add a passage the role may not see. Review Focus 2; the test
  (`tests/test_access.py::test_front_desk_never_gets_a_clinical_or_management_passage`) runs
  every one of the six retrieval modes.
- **The evals read as `manager`** (`EVAL_ROLE`, `access.py:27`; `--role` on all three evals),
  which sees every document, so scores stay comparable with week 3.
- **`make ask` (the local command-line tool) reads `all` documents only.** It is an operator
  debug tool run with database access, not a user path (lead's ruling).

### 3. The audit log (task 186, `22c4f39`)

Every question from a signed-in user leaves one row in `audit_log` (`migrations/003_audit.sql`):
user, role, time, question, status (`answered`, `not_found`, `declined` or `error`, enforced by
a check constraint), answer text, the passages the answer cites (chunk, document and section),
the id of every passage sent to the model, the model, token counts, milliseconds, and for an
error the exception class name only. `make audit` prints the newest rows; `make audit-prune`
deletes rows older than `AUDIT_RETENTION_DAYS` (default 90). Nothing prunes on its own: a
scheduler is out of scope for a PoC on one laptop, and the PHI note names retention as a
deployment item.

- **Fail closed.** If the row cannot be written, the user gets a 503 and no answer text
  (`_record`, `api.py:133` to `139`; Review Focus 3, test
  `test_when_the_audit_row_cannot_be_written_the_answer_is_not_shown`). Why: an answer nobody
  recorded is worse, for this purpose, than no answer.
- **Every outcome leaves a row.** A refusal, a model error, an answer-incomplete error and a
  database error are each recorded with their status and error class
  (`answer_or_http_error`, `api.py:142` to `174`; Review Focus 4, tests
  `test_a_refusal_is_recorded_as_not_found` and
  `test_a_failed_answer_is_recorded_as_an_error_with_the_class_name`). Unknown errors are
  recorded, then re-raised so a real bug is a 500 and shows in the logs.
- **The row is written on its own connection** (`record_in_own_connection`, `audit.py:118`), so
  no other transaction can roll it back. A consequence the lead accepted: when the database is
  down, the answer fails and the audit write fails too, so the user sees the audit 503
  ("could not be recorded") rather than the library 503. Both say try later.
- **Not recorded:** a request with no valid token (no user to record) and a malformed question
  (422). Both are in tests. `/readyz` also checks that the table exists.
- **What stdout logs never hold:** question text, answer text, tokens or token hashes. The
  audit table is the one place the question and answer are stored. Logged instead: audit id,
  status, error class, path, status code, milliseconds. `tests/test_api.py::test_logs_never_hold_the_question_or_the_answer`
  and `tests/test_audit.py` pin this.

### 4. The PHI note and the page warning (task 187, `043368e`, `cfc025a`)

`docs/phi-design-note.md`, in one paragraph's worth: the system holds no PHI by design, and the
only control against PHI entering is the sentence on the chat page ("Ask about policies only.
Do not type patient names, dates of birth, record numbers or other patient details."); a typed
question would go to the model provider with the retrieved passages, would be stored in the
audit table until pruned, and would be in any database backup; the note lists seven things a
clinic needs before staff use it with live questions (a signed business associate agreement
with each vendor, encryption at rest and in transit, limited and logged access to the audit
table, a retention period, a PHI screen on questions, sign-in through the clinic's identity
provider, a breach-notification path) and says for each what this repository does today (a PHI
screen and a breach process do not exist; sign-in is by token, not an identity provider). It
states only what the repository shows: it does not claim no BAA exists, only that the
repository records none.

**A review finding changed the system, not just the note:** the note first said the service was
127.0.0.1-only while `compose.yaml` published the Postgres port on all interfaces with a fixed
development password. The port is now bound to `127.0.0.1` (`compose.yaml:9`, commit `cfc025a`;
the lead recreated the database and checked it answers on 127.0.0.1:5433, 72 documents, the
three audit rows kept). The cost if wrong: a tool connecting to the database from another host
on the network stops working; none is known.

### 5. The demo script and the offer draft (task 188, `2b242e1`, `d6cb3f2`, `e246ef2`)

`docs/demo-script.md`: setup and seven scenes, one of them optional (the cited answer, the
citation link, a correct refusal, the same question under two roles, a clinical document, the
audit log, the eval scores), with each scene marked as measured (date, commit, run) or expected. **Nobody has
recorded it**; recording and publishing are the owner's. Scenes use g07 (the HR manual
question) and g13 (a refusal) because they are the measured questions without the word
"patient" in them.

The offer draft is a separate repository's file, `docs/offers/clinic-policy-qa.md` in
`touchstone-data`, **committed on the local branch `docs/clinic-policy-qa-offer`** (commits
`ccac68a` and `ad8b8bf`, 403 words) in a local worktree at
`td-clinic-policy-qa-offer`, from
`origin/main` at `2a207e4`. **It is not pushed** and its price is blank (`$____ (owner sets)`).
Its scope ("30 or more questions", "about 30 owner hours (an estimate, to be confirmed)", four
weeks) are the drafting agent's choices for the owner to confirm. The branch is in a separate
worktree because the main checkout was on another session's branch.

## What the roles hide: measured

Retrieval only, no answer calls. 2026-12-21, commit `20c7251`, 72 documents, mode
`vector+rewrite`, **one run per file per role**, rewrite model `claude-opus-5-5`, $0.34.
hit@8 means a passage from the labelled section was among the 8 passages returned.

| File | Questions | hit@8, `manager` | hit@8, `front_desk` |
| --- | --- | --- | --- |
| `seen.yaml` | 8 | 7 | 7 |
| `fresh.yaml` | 20 | 18 | 18 |
| `grown.yaml` | 10 | 9 | 7 |

**Front desk loses exactly two questions: g03 and g07.** g03's label sits on `cdc-opioid-pdf`
(`clinical`); g07's label sits on `umc-lv-hr-manual` (`management`). For every other question
the found / not-found result was the same for both roles. This is measured on the 38
answerable labelled questions only; it says nothing about questions nobody labelled. And it is
one run each, with a model-written rewrite, so a repeat could move a question.

Two other facts from the same step. The `clinical` role was not measured by retrieval; its
behaviour is the live check below (g03 answered and cited `cdc-opioid-pdf`) and the test that
each role gets exactly its audiences. And between the tagging commit and the roles commit, the
evals' default audience (`all`) could not reach g03 and g07; the roles commit made the evals
read as `manager` so week-3 comparisons hold.

## Checks run on the running service

**Live check** (2026-12-21, commit `22c4f39`, 72 documents, one run, service on
`127.0.0.1:8000`, three tokens, one per role, in the git-ignored `.env`):

| Question | Role | Result |
| --- | --- | --- |
| f01 | `front_desk` | 200, answered; cites `lacdhs-language-services` and `natividad-communication` |
| g03 | `clinical` | 200, answered; cites `cdc-opioid-pdf` (a clinical document) |
| g07 | `manager` | 200, answered; cites `umc-lv-hr-manual` (a management document) |
| g07 | no token | 401, no audit row |

The `audit_log` table held exactly three rows afterwards (`demo-front`, `demo-clinical`,
`demo-manager`), status `answered`, with the cited ids above. Cost about $0.12 (answers 16,373
tokens in and 2,255 out, plus three rewrites). The first attempt sent a malformed
`Authorization` header from a shell quoting mistake: all four requests got 401 and wrote no
row, which is what the design says should happen.

**Demo-script run** (2026-12-21, commit `2b242e1`, 72 documents, one run):

| Scene | Question and role | Result |
| --- | --- | --- |
| 1 | g07, `manager` | answered; cites `umc-lv-hr-manual` (report changes to HR immediately; documents within 30 days); every cited passage carried a source URL |
| 3 | g13, `manager` | `not_found`: "I can't find that in the policies." |
| 4 | g07, `front_desk` | `not_found` (the management document is not visible to front desk) |

The audit rows (68 to 70) matched the users, roles, statuses and cited ids. Scene 5 (clinical
role) was skipped by design and Scene 7 (the eval) is the regression run below. Opening the
citation link in a browser was not part of this run. Answers 16,354 tokens in and 521 out,
about $0.09 with the rewrites.

## The regression eval

`make eval`, role `manager`, **one run**, 48 questions (38 answerable, 10 unanswerable). 2026-12-21
(UTC), commit `d6cb3f2`, 72 documents / 4,103 chunks, answer, rewrite and judge all
`claude-opus-5-5`, graded by the model. 0 errors. $2.35 (rewrite $0.20, answer $1.61, judge
$0.53).

| Measure | Week 4, 1 run (`d6cb3f2`) | Week 3, per run, 3 runs (`061a68d`) |
| --- | --- | --- |
| Correct, of 38 | 34 | 32, 35, 33 |
| Wrong | 0 | 1, 0, 0 |
| Partial | 1 (g06) | 1, 1, 1 |
| Refused when answerable | 3 (s01, f11, g08) | 4, 2, 4 |
| Unanswerable refused, of 10 | 10 | 10, 10, 10 |
| Correct answers that cite the labelled section | 31 of 34 | 30 of 32, 33 of 35, 31 of 33 |
| Answers judged fully supported, of those judged | 34 of 35 | 33 of 34, 36 of 36, 31 of 34 |

The one week-4 run is inside the week-3 per-run range on correct (34 against 32 to 35). The
s01, f11 and g06 were not correct in all three week-3 runs, g08 in two of three, and f13
(refused in two week-3 runs) was correct this time. This shows that the roles
and the audit did not obviously cost accuracy for `manager`; it cannot show a small change,
because one run varies by a few questions by itself (week 3's three runs did). It does not
test the other two roles' answers: their retrieval cost is the table above.

## Open items

ECS tech debt rows open at the end of week 4:

- **320** (medium): s01 is a retrieval miss. The rewrite finds the chunk at rank 5, plain
  search at 192, and fusion drops it. Refused in every run.
- **321**: f11 is a chunking problem: a sentence was taken for the heading, so the chunk starts
  mid-sentence. Refused in every run.
- **324**: `uci-dress-code` is loaded from a saved copy (`data/`, fetched 2026-12-18) because its
  publisher took it down. **A fresh clone builds 71 of 72 documents** and s03's label does not
  resolve there.
- **325**: the judge is the same model as the answerer, its agreement with a hand check was
  measured on 28 answers (26 of 28, twice), and some grown questions have coarse labels.
- **326**: `make ask --json` mixes log lines into stdout. Nothing consumes that output today.

Minors deferred from the reviews (in the lead's ledger and ECS, not fixed):

- A manifest entry with no `audience` key becomes `all` (fail open on an access field). Every
  entry is tagged today.
- `make token` uses the shell's `$USER` silently when `USER=` is omitted.
- No test that the real answerer passes `user.audiences`; no DB-backed test of
  `record_in_own_connection` (the live check covers it once); no test for the `declined` status
  through the API.
- `request.body()` has no size cap (token holders only can reach it).
- `entry_for_answer` and `answer_to_response` run outside the recording path, so a bug there
  would give a 500 and no row.
- Uvicorn tracebacks of unknown errors could carry exception text (pre-existing).
- The comment in `index.html` about 422 field-error lists is stale (the 422 body is now one
  sentence).
- "Each question that reaches the service" in the PHI note: a 401 or 422 leaves no row, so the
  wording is looser than the behaviour.
- `make audit-prune` is manual.

## Cost

**API spend for week 4**, computed from logged tokens at the prices in `Settings`, not from a
bill. The $25 cap covers weeks 3 and 4; $17.14 was spent before week 4.

| Date | What | Dollars | Running total |
| --- | --- | --- | --- |
| 2026-12-21 | Task 2: role measurement, 3 files x 2 roles, 1 run each | 0.34 | 17.48 |
| 2026-12-21 | Task 3: live check, 3 questions | 0.12 | 17.60 |
| 2026-12-21 | Task 5: demo-script run, 3 questions | 0.09 | 17.69 |
| 2026-12-21 | Task 6: regression eval, 48 questions, 1 run | 2.35 | 20.04 |

**$20.04 of $25 is spent; $4.96 is left.** Week 4 itself cost $2.90. Tasks 1 and 4 made no API
calls. The Task 6 notes and walkthrough made none either.

**Subagent tokens** (from each task's notifications in the lead's ledger; tokens, not dollars):

| Task | Role | Tokens |
| --- | --- | --- |
| 1 | implementer (with fix round) | 112,834 |
| 1 | reviewer | 95,375 |
| 1 | re-reviewer | 73,108 |
| 2 | implementer | 139,048 |
| 2 | reviewer | 115,847 |
| 3 | implementer | 106,715 |
| 3 | reviewer | 99,288 |
| 4 | implementer (with fix round) | 86,968 |
| 4 | reviewer | 90,167 |
| 4 | re-reviewer | 74,795 |
| 5 | implementer (with follow-up and fix round) | 108,632 |
| 5 | reviewer | 91,500 |
| 5 | re-review | 79,436 |
| 6 | writer | 171,978 |
| 6 | reviewer | 147,160 |

Per task: Task 1 281,317; Task 2 254,895; Task 3 206,003; Task 4 251,930; Task 5 279,568;
Task 6 319,138. Tasks 1 to 6 together: 1,592,851. **Not in these figures:** the final
whole-branch review and its fix wave, and the lead's own turns (the PR description reports
them).

## Left for the owner

Nothing below was done, and none of it is the agent's to do.

1. Make the repository public and choose a license (`docs/design.md` says: private until the
   demo runs end to end, then public).
2. Publish demo 05 on the website and record the demo. The script exists
   (`docs/demo-script.md`); nobody has recorded it, and Scene 2's link click was not run.
3. Set the offer's price, and confirm its scope and its hour estimate (30 hours, 30 or more
   questions, four weeks are drafting choices).
4. Expose the service beyond `127.0.0.1`. Everything here assumes it is not exposed; the PHI
   note's checklist comes first.
5. Start the second proof of concept (the Kubernetes platform), where sign-in through an
   identity provider, per-user rate limits and spending caps belong.
6. Push or merge the `touchstone-data` offer branch (`docs/clinic-policy-qa-offer`, two local
   commits ahead of `origin/main`, not pushed).

Not done on purpose: a PHI detector on questions (named in the note, not built), sign-in
through an identity provider, an automatic audit pruning schedule, and any change to retrieval
modes, prompt or corpus.
