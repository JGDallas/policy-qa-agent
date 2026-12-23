# Demo script: policy Q&A over public documents (5 to 7 minutes)

**Recording and publishing are the owner's.** This is a script for a screen recording. Nobody
has recorded it, and nothing here says where it may be posted. Every question was asked again on
2026-12-22 or 23, during or after the week-5 changes; each scene says when. The model words an answer a
little differently each time, so read the answer on screen before you talk about it.

Rules for the recording: type only the questions below, word for word (each is quoted from
`evals/*.yaml`); none mentions a patient. The corpus is 71 public documents, no patient data.
Show the page at `http://127.0.0.1:8000` only; do not show the token values on screen.

**Record in a guest window** (Chrome: click the profile picture, then the guest entry). With the Bitwarden
extension on, its pop-up opens over the Ask button after the first question, because the token field is a
password field, and clicks on the button do nothing (seen 2026-12-22). Enter in the question box works.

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
- **Point at:** the answer text with its numbered markers, then the Sources list below it. Two things should be there: tell HR about all of the changes right away, and bring the legal papers within 30 days. The source is the HR manual of UMC in Las Vegas.
- **Measured 2026-12-23 (commit `554ba9e`, asked once as `manager` in the container):** both halves in the answer, after 6 seconds. Asked on 2026-12-22 with the same retrieval (commit `2116b2a`), it was graded correct and supported. An earlier run that day missed "right away"; the cause is fixed (`docs/week-5-notes.md`).

## Scene 2: the citation opens the source (manager token, 30 seconds)

- **Type:** nothing new; stay on Scene 1's answer.
- **Point at:** click a numbered marker to jump to its source entry, then click the source link to open the document at its web address.
- **Checked 2026-12-22 in Chrome:** a marker jumps to its source and highlights it, "Show the passage" opens the exact text, and the HR manual's address answers with the PDF. It is a long file: have the page number from the source line ready.

## Scene 3: a correct refusal (manager token, 45 seconds)

- **Type:** `How many days of paid bereavement leave does staff get when a family member dies?` (question g13, `evals/grown.yaml`)
- **Point at:** the reply "I can't find that in the policies." with no sources under it. Say that the documents do not contain it, so the service says so instead of guessing.
- **Measured 2026-12-22 (commit 0a7fe8c, the graded run):** refused, as were all 10 questions the documents do not answer. The page showed the sentence and no sources.

## Scene 4: the same question, two roles (front_desk token, then manager token, about 1.5 minutes)

- **Type:** `I got married and changed my name, address and phone number. What do I have to tell HR, and how long do I have to bring in the paperwork?` (g07 again)
- **Do:** ask it with the `front_desk` token first, then paste the `manager` token and ask again (Scene 1 already shows the manager result; re-ask so both appear in one take).
- **Point at:** the Sources list. The HR manual is a `management` document, so a `front_desk` user's answer cannot draw on it.
- **Measured 2026-12-23** (commit `7ccbcbf`, asked once on the running service): the front desk got "I can't find that in the policies." after 4 seconds. The manager's answer is the one of Scene 1.

## Scene 5: a policy that says two things (manager token, 45 seconds)

- **Type:** `I have a complaint about a rule my manager is enforcing. Can HR help me with it?` (question c09, `evals/conflicts.yaml`)
- **Point at:** the two halves in the answer. HR may help settle the matter while it is informal, at any point; HR may not help the employee prepare or present the case. Both sentences are on page 2 of the University of Toledo's dispute policy, a few paragraphs apart. Say that a tool that reads only the best match could give one of them as the whole rule.
- **Measured 2026-12-22 (commit 0a7fe8c, the graded run):** both halves reported, graded correct and supported, and right in the second reading too. Of the ten questions of this kind, eight were right in both. Asked again on the running service on 2026-12-23 (commit `7ccbcbf`): both halves again, after 9 seconds.

## Scene 6: the audit log (terminal, about 1 minute)

- **Run:**

```
make audit
```

- **Point at:** one row per question asked: id, time, user, role, status and cited document ids. A full take of Scenes 1, 3, 4 and 5 asks five questions and leaves five rows (g07 as manager, g13 as manager, g07 as front_desk, g07 as manager, c09 as manager), each with its role. Say that this table is the one place question and answer text is kept, and that the service withholds an answer it cannot record.
- **Checked 2026-12-22 on the page:** four questions left exactly four rows with the right user, role, status and sources; a fifth, over a limit set to four for the test, was turned away and left none. On 2026-12-21 a request with no token got 401 and left no row.
- **Do not** scroll through the database directly or show the audit text beyond the first 80 characters that `make audit` prints.

## Scene 7: the eval and the scores (terminal and README, about 1 minute)

- **Show (do not run on camera: it calls the API, costs about $7.50 for all 88 questions and takes a while):**

```
make eval
```

- **Point at:** "Latest run" under "Scores" in the README: 45 of 48 answerable questions correct, 3 partly, none wrong; 10 of 10 unanswerable refused; on policies that contradict themselves, 10 of 10 by the judge and 8 of 10 in the second reading. Say that models did both gradings, in one run, and that nobody at a clinic has used it.
- **Measured 2026-12-22**, commit 0a7fe8c, 71 documents.

## Closing line

Public documents only. Before any use with a clinic's staff and its own policies, the PHI note
(`docs/phi-design-note.md`) lists what must be true first.
