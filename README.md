# Policy Q&A agent

Staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents
don't cover it. Public documents only: no patient data or protected health information (see `docs/phi-design-note.md`).

**Status (2026-12-23): built and measured. The demo is not recorded and no clinic uses it.** 71
public documents are fetched, split into passages that keep their section path, embedded with
a local model and searchable. A question gets an answer from Claude with citations to the
passages it used, or "I can't find that in the policies." In the latest graded run, 45 of 48
answerable questions were answered correctly, 3 partly and none wrongly, and all 10 questions the
documents do not cover were refused. A model did the grading: see "Scores". Who may ask, how much
and what is recorded are in "Users and roles", "Cost and limits" and "Audit log".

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
model grade each answer. All 88 questions cost about $7.50 a run, estimated from the tokens of the
latest graded run; `ARGS="--set evals/fresh.yaml"` runs one file.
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

Each question spends API credit (see "Cost and limits"), and `make eval-retrieval` makes one
rewrite call per answerable question, per run. `/api/ask` needs an access token (next section), and
`make serve` and the compose file publish the service and database ports on 127.0.0.1 only. Do not
expose the port.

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

## Your own documents

The library is built from public documents, and it can also hold an organisation's own policies. Put
each file in one of three folders, which decides who may be answered from it:

```
my-policies/
    all/          everyone who may ask
    clinical/     clinical staff and managers
    management/   managers only
```

Set `OWN_DOCUMENTS_DIR=my-policies` in `.env` (any folder will do, a shared drive included) and run
`make ingest`, again after every change or on a schedule. The file name is the title staff see, so name
files well. A changed file is read again, a moved one changes its audience, a deleted one is gone.

- **PDF and HTML only.** Save a Word document as a PDF first. A PDF that forbids copying or printing is
  read. One that needs a password to open is reported as failed.
- **No scans, if there is another way.** A scan is a picture without text: a PDF made only of scans is
  reported as failed, and scanned pages between others are named in the log (`scanned_pages`). So are pages
  with letters that no program can read. To try a file, copy a sentence out of it and paste it somewhere. If
  the scanner has added the text it recognised, that is read, but the section shown with an answer is often
  an earlier one than the right one.
- **One policy per file.** The file name is then the policy's name, whatever the file looks like. In a
  file with several, each needs a title in capitals above a numbered section 1, or a contents page with
  dotted lines and page numbers that names it. Otherwise a rule is shown without the name of its policy,
  or under the one before. The log names most such files (`several_policies_in_one_file`).
- **Make titles bold or larger than the text, and number them.** Sections come from numbered headings ("2
  Scope", "2. Scope", "2.1 Staff"), titles in capitals, short labels with a colon ("Purpose:") or a contents
  page. Without any of these, bold or larger lines such as "Purpose" are the titles. "3) Records" is not found
  between numbered titles. If titles look
  like the text, "2. Scope" may be taken for step 2 of a list. Number the parts of section 2 "2.1", "2.2": with
  "1." or "A." an answer often names only the section above. On a web page the sections are its headings.
  The page shown is the one on which the quoted passage starts.
- **Nobody's access is guessed.** A file outside the three folders is not loaded, nor are two files with
  the same name, since one may be a copy somebody forgot in `all`. Each is logged as
  `own_document_problem` with what to do; the rest are loaded and the command ends with exit code 1.
- **A missing folder stops the run**, and so does one with none of the three in it, so an unplugged drive
  cannot empty the library.
- **An answer names the file, section and page** and shows the passage. There is no link: the service
  does not hand out the file itself.
- **To answer from your own documents only**, point `MANIFEST_PATH` at a file that says `documents: []`.
- **To measure the answers on them**, write questions in the format of `evals/*.yaml` and run
  `make eval ARGS="--set path/to/questions.yaml"`.

The files stay on your machine and `my-policies/` is git-ignored, but the passages picked for a question
go to the model provider with it. Load policies only, nothing about a patient (see "PHI").

## Cost and limits

A question costs about 7 cents: one model call rewrites it, a second answers it from about 30
passages. That is the average of 58 graded questions at list price, computed from logged tokens and
not read from a bill; the dearest was about 12 cents (`docs/week-5-notes.md`).

So the service counts questions:

| Setting | Default | What it limits |
|---|---|---|
| `QUESTIONS_PER_PERSON_DAY` | 50 | one person, in any 24 hours |
| `QUESTIONS_PER_DAY` | 200 | everyone together, in any 24 hours: about $14 at 7 cents each |

0 turns a limit off. Past a limit the person gets a 429 and a sentence saying when to try again; the
question does not go to the model. A question gets its row in the audit log before the model is asked,
and the limits count those rows. So a question that cannot be recorded is not paid for, one that is
still being answered already counts, and a restart changes nothing. A question the model service does
not answer is not counted, so an outage cannot use up the day. It may still have cost about half a cent,
for its rewrite, so with these included nobody gets more than twice the limit.

The $14 is an average, not a ceiling: an unusually long answer costs more. The limits also leave out
`make ask` and the evals. So set a spending limit on the API account as well.

## Audit log

Every question a signed-in user asks of `/api/ask` gets one row in the `audit_log`
table of the same Postgres database (migration `003_audit.sql`, applied by `make migrate`):
who asked (user and role), when, the question, the status (`answered`, `not_found`,
`declined` or `error`), the answer text, the passages the answer cites (chunk, document and
section), the id of every passage sent to the model, the model, token counts, how long it
took and, for an error, the exception class name only. A request with no valid token has no
user to record and leaves no row; neither does a malformed question (422), an oversized request (413)
or a question turned away by a limit (429). Refusals and failed answers (model unavailable,
incomplete reply) are recorded too.

The row is written before the model is asked and completed afterwards. If it cannot be written the
question is not asked; if it cannot be completed the answer is not shown. The person gets a 503 either
way. A row that stays at `error` with the class name `Unfinished` is a question that never got its
answer, for example because the service was stopped. `/readyz` also checks that the table exists.

Anyone with access to the database can read the table, question and answer text included.
This table is the only place that text is stored; the service's stdout logs never hold a
question, an answer, a token or a token hash.

`make audit` prints the newest rows (`make audit ARGS="--limit 50"`): id, time, user, role,
status, the first 80 characters of the question and the cited document ids. Rows are kept for
`AUDIT_RETENTION_DAYS` (default 90); `make audit-prune` deletes older ones and prints how
many. Nothing prunes on its own, so run it on a schedule if the log should stay bounded.

## PHI

The corpus is public documents, plus your own policy files if you add them, and the service holds no
patient data by design. The chat page warns staff not to type patient details, and that warning is
the only control against it: nothing checks what is typed. A question that did contain PHI would go
to the model provider and be stored in the audit table until pruned. `docs/phi-design-note.md` is one page for a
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
  was withdrawn by its publisher and was loaded from a saved copy, so a fresh clone built 71 of
  72 documents. It was dropped in week 5; the 71 left could all be downloaded on 2026-12-22.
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

That led to the last change of the week. When at least two of the 12 passages come from the same
short policy, the rest of that policy is sent too (`WHOLE_POLICIES`, up to two policies). The library
holds 32 places we know of where a policy states two different things. Over 64 searches for them, both
statements are now sent in 53, up from 30 (half of them chose the setting; the other half went from 21
to 30 of 34). Passages are grouped into one search result per policy, which cut input tokens by 22%, and the
passage before each of the best three is sent as well. In ingest, section titles that wrap are no
longer cut (61 cut-off titles, now 2), journal page headers are no longer taken for sections and lists
of codes stay text. The withdrawn document was dropped, leaving 71 documents and 4,070 passages.
"Scores" has the graded run.

After that run other model sessions reviewed the code five times (`docs/week-5-notes.md`, from "Code review" to
"Fifth review", with what is fixed and what is not). The worst defects kept policy text out of the library
without a word, so no search could find it: rules read as empty headings, a step that ends every page taken
for a footer, steps that two procedures share, lists with dotted lines, and on web pages all text outside a
paragraph, such as the CDC's notice that its HIV recommendations have changed. All 69,615 source lines were
then checked. 1,729 are in no passage: page headers and numbers, revision notes, contents entries, menus and
buttons. The third review tried made-up files of the kind a small clinic has. In 24% of them a rule was lost
or shown under the wrong policy or section; after the fixes, in none of 24,000. The fourth printed such files as
PDFs. Every rule stood in its place in 400 of 800; now, with bold titles and tables recognised, in 798, and in
all 800 when a Mac prints them. The fifth wrote policies in many more forms. A rule was lost or under a wrong
section in 781 of 1,398; now in 264. The library went from 4,070 to 4,126 passages. After pulling, run `make ingest`.

## Scores

### Latest run

```
date: 2026-12-22  commit: 0a7fe8c  corpus: 71 documents, 4070 chunks  runs: 1  models: answer claude-opus-5-6, rewrite claude-opus-5-5, judge claude-opus-5-5
```

| Measure | 58 questions | 10 on policies that contradict themselves |
| --- | --- | --- |
| Correct, of answerable | 45 of 48 | 10 of 10 |
| Partly correct | 3 (f19, g07, g09) | 0 |
| Wrong | 0 | 0 |
| Refused though answerable | 0 | 0 |
| Refused, of unanswerable | 10 of 10 | none in the set |
| Fully supported by the cited passages, of answered | 45 of 48 | 9 of 10 |
| Right in a second reading (below) | 45 of 48 | 8 of 10 |
| Rewrite and answer, per question | 6.5 cents | 8.7 cents |

The 58 are `fresh`, `seen`, `grown` and `follow`; the ten are `conflicts`, counted correct only when
the answer reports both statements. Three of the ten were used to choose the setting.

- **The run before it** (commit `3b2cadf`, same 58 questions) had 47 correct and 1 wrong (f19), 47 of 48
  supported. f19 went from wrong to partial, g07 and g09 from correct to partial. One run cannot show
  whether a difference of one or two answers is real.
- **g07** lost half of a rule to a passage boundary. The passage-before step was added because of it, after
  this run, and is not in the table. Asked once more with it, g07 is correct and supported.
- **g09** reported a stricter sentence in a second CMS manual that our reference did not mention. The
  reference now has it, and the same saved answer is then graded correct. The table keeps the
  grades as first given.
- **A second reading** checks the judge. Two other model sessions (`claude-opus-5-6`) got each question, its
  answer and the 71 documents, without our references or the grades. They found 53 of the 58 answers
  right, 4 partly right (c02, f07, f12, n02), 1 wrong (c07) and all ten refusals justified. They and
  the judge gave the same grade to 50 of 58, and each marked down answers that the other passed. In c07
  the app wrote "the passage gives no phone number" about one hospital. That was true of the two passages
  it had been sent from that policy, but the policy does give the number. **No person has graded these
  answers.**
- **The four unsupported answers** (f01, f07, f12, c08) each state a detail, such as a phone number, that is
  in a passage the model was sent but did not cite.
- **What the model is sent changed after this run**: the passage-before step, and a repaired library (4,070
  to 4,126 passages, see week 5). The passages with the answer are now sent for all 58 answerable
  questions, up from 57. Ten of the 14 whose text changed most were asked and graded again on 2026-12-23
  (commit `7ccbcbf`, $0.40). All kept their grade: nine correct, one rightly refused. Eight of the nine are
  fully supported, up from seven. The others were not graded again, except g07.
- **How it was run:** through the app's own code, with the model calls sent to Anthropic's batch service
  at half price ($2.85) and rewrites partly reused. `make eval` asks the same questions live:

```
make eval ARGS="--set evals/fresh.yaml --set evals/seen.yaml --set evals/grown.yaml --set evals/follow.yaml --set evals/conflicts.yaml"
```

### Earlier: three runs with Opus 5.5

Measured on 2026-12-21 with `claude-opus-5-5` writing the answers and 8 passages sent.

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
the published prices, not read from a bill.

`make eval RUNS=3 ARGS="--set evals/seen.yaml --set evals/fresh.yaml --set evals/grown.yaml"` at that
commit repeats it. How to read it:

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
- **Two questions were refused in every one of these runs** (s01 and f11), because their labelled
  passage was not among the 8 sent. Both are fixed: each was answered correctly in the last two
  graded runs. s01's answer sits in the second half of a split section, which is now sent too. f11
  asked about something its passage does not cover, so the question was reworded.
- **Some grown questions have labels on wide sections**, so the "cites the labelled section" figure
  is lenient on those.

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
src/policyqa/ingest/     fetch, own files, PDF pages, extract, chunk, embed, load, pipeline
src/policyqa/retrieval/  search, fuse, rewrite, rerank, retrieve (the pipeline)
src/policyqa/answer.py   question to cited answer or refusal
src/policyqa/access.py   users, roles, tokens (hashes only)
src/policyqa/limits.py   how many questions a person, and everyone together, may ask
src/policyqa/audit.py    the audit log: one row per question
src/policyqa/api.py      FastAPI service; src/policyqa/static/ is the chat page
src/policyqa/evals/      retrieval bake-off, graded eval (answers, judge, cost), miss report
evals/                   labelled question sets, 88 questions in 7 files; evals/runs/ is git-ignored
docs/walkthrough-week-1.md ... docs/walkthrough-week-4.md  reading guides for the code (week 4: roles, tokens, audit)
docs/week-4-notes.md     what week 4 built, measured and left open; the owner's list
docs/week-5-notes.md     why search dropped passages it had found, and what each fix changed
docs/design.md           the design and the plan
docs/phi-design-note.md  one page on protected health information: what is held, what a real deployment needs
docs/demo-script.md      script for the recorded demo (not recorded)
```

Configuration is environment variables only; see `.env.example`.

## License

MIT, see [LICENSE](LICENSE). The policy documents are not in this repository and belong to their publishers.
