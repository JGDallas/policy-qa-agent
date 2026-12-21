# Demo script: policy Q&A over public documents (5 to 7 minutes)

**Recording and publishing are the owner's.** This is a script for a screen recording. Nobody
has recorded it, and nothing here says where it may be posted. The lead's run of this script
(week 4, Task 5, Step 4) records what each scene actually did; where a scene says "expected",
that behaviour was not measured as written.

Rules for the recording: type only the questions below, word for word (each is quoted from
`evals/*.yaml`); none mentions a patient. The corpus is 72 public documents, no patient data.
Show the page at `http://127.0.0.1:8000` only; do not show the token values on screen.

How behaviour is marked: **Measured** names the date, commit and run it came from.
**Expected** means not measured as written.

## Setup (off camera, or the first 30 seconds)

```
cp .env.example .env
```

Put `ANTHROPIC_API_KEY` in `.env`.

```
make up
```

```
make ingest
```

Make one token per role. Each command prints the token on one line and a JSON entry (the
hash) on the next. Keep the three tokens; merge the three entries into `ACCESS_TOKENS` in
`.env` (`ACCESS_TOKENS` is one JSON object mapping each hash to its user and role; the README
"Users and roles" section shows the single-quoted `ACCESS_TOKENS='{...}'` form).

```
make token USER=demo-front ROLE=front_desk
```

```
make token USER=demo-clinical ROLE=clinical
```

```
make token USER=demo-manager ROLE=manager
```

```
make serve
```

Open `http://127.0.0.1:8000`. Paste a token into the "Access token" field above the question
box; it stays in that tab only.

## Scene 1: a cited answer (manager token, about 1 minute)

- **Type:** `I got married and changed my name, address and phone number. What do I have to tell HR, and how long do I have to bring in the paperwork?` (question g07, `evals/grown.yaml`)
- **Point at:** the answer text with its numbered markers, then the Sources list below it. The labelled source is `umc-lv-hr-manual`.
- **Lead's run 2026-12-21 (commit 2b242e1, 72 documents):** g07 as `manager` answered and cited `umc-lv-hr-manual` (report the changes to HR immediately; bring the legal documents within 30 days).
- **Measured earlier:** 2026-12-21, commit 22c4f39, one run, live check by the lead: g07 as `manager` answered and cited `umc-lv-hr-manual`. The README run (2026-12-21, commit 061a68d, 3 runs of 48 questions) gives 100 of 114 answerable question-runs correct overall; it does not break out g07.

## Scene 2: the citation opens the source (manager token, 30 seconds)

- **Type:** nothing new; stay on Scene 1's answer.
- **Point at:** click a numbered marker to jump to its source entry, then click the source link to open the document at its web address.
- **Lead's run 2026-12-21 (commit 2b242e1):** every cited passage carried a `source_url`. The marker-to-source jump and the link are in the chat page code (`src/policyqa/static/index.html`); opening the link in a browser was not part of that run, so check it before recording.

## Scene 3: a correct refusal (manager token, 45 seconds)

- **Type:** `How many days of paid bereavement leave does staff get when a family member dies?` (question g13, `evals/grown.yaml`)
- **Point at:** the reply "I can't find that in the policies" and (expected, not recorded) an empty Sources list. Say that the corpus does not contain it, so the service says so instead of guessing.
- **Lead's run 2026-12-21 (commit 2b242e1):** g13 as `manager` returned "I can't find that in the policies."
- **Measured:** 2026-12-21, commit 061a68d, README run, 3 runs: all 10 unanswerable questions (g11, g12, g13 and the unanswerable ones in `seen` and `fresh`) were refused in every run, 30 of 30. g13 is one of them; its single result is not broken out separately.

## Scene 4: the same question, two roles (front_desk token, then manager token, about 1.5 minutes)

- **Type:** `I got married and changed my name, address and phone number. What do I have to tell HR, and how long do I have to bring in the paperwork?` (g07 again)
- **Do:** ask it with the `front_desk` token first, then paste the `manager` token and ask again (Scene 1 already shows the manager result; re-ask so both appear in one take).
- **Point at:** the Sources list. The HR manual is a `management` document, so a `front_desk` user's answer cannot draw on it.
- **Measured (retrieval only):** 2026-12-21, commit 20c7251, one run per role, vector+rewrite: only g03 and g07 stop being found for `front_desk`; their labelled documents are `clinical` (g03) and `management` (g07). Every other question's found or not-found result was identical across roles.
- **Lead's run 2026-12-21 (commit 2b242e1):** g07 as `front_desk` returned "I can't find that in the policies." (the management document is not visible to front desk), while as `manager` it answered with the HR manual.

## Scene 5: a clinical document for the clinical role (clinical token, optional, 45 seconds)

- **Type:** none from this script. The measured clinical-role question is g03, and its text mentions a patient, so it is not used in the recording. Skip this scene, or use a clinical-audience question from `evals/*.yaml` whose text mentions no patient, after the lead has run it once.
- **Measured:** g03 as `clinical` answered and cited `cdc-opioid-pdf` (2026-12-21, commit 22c4f39, live check). Not demonstrated on screen.

## Scene 6: the audit log (terminal, about 1 minute)

- **Run:**

```
make audit
```

- **Point at:** one row per question asked: id, time, user, role, status and cited document ids. A full take that follows Scenes 1, 3 and 4 as written asks four questions and leaves four rows (g07 as manager, g13 as manager, g07 as front_desk, g07 as manager), each with its role. Say that this table is the one place question and answer text is kept, and that the service withholds an answer it cannot record.
- **Lead's run 2026-12-21 (commit 2b242e1):** `make audit` showed one row per question asked, with the right user, role, status and cited ids.
- **Measured earlier:** 2026-12-21, commit 22c4f39, live check: three questions as three roles left exactly three rows with status `answered` and the cited ids shown above; a request with no token got 401 and left no row.
- **Do not** scroll through the database directly or show the audit text beyond the first 80 characters that `make audit` prints.

## Scene 7: the eval and the scores (terminal and README, about 1 minute)

- **Show (do not run on camera, it calls the API and costs about $2.40 a run):**

```
make eval RUNS=3
```

- **Point at:** the "Scores" table in the README.
- **Measured:** 2026-12-21, commit 061a68d, 72 documents (4103 chunks), 3 runs of 48 questions (38 answerable, 10 unanswerable): 100 of 114 answerable question-runs correct (87.7%), 1 wrong (0.9%), 3 partial (2.6%), 10 refused (8.8%), 30 of 30 unanswerable refused. The judge is a model; these are model-graded scores, not an audit by a person.

## Closing line

Public documents only. Before any use with a clinic's staff and its own policies, the PHI note
(`docs/phi-design-note.md`) lists what must be true first.
