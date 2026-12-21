# Week 3: Diagnosed Misses, a Graded Eval and a Larger Corpus Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make eval` grades every labelled question in one command, the README shows its scores with the date, commit, corpus size and run count, and the corpus holds 50 or more documents with the before and after retrieval numbers recorded.

**Architecture:** Three measuring tools, then two changes measured with them. A miss report ranks each labelled passage in the full vector ordering so a miss can be named as a label, chunking or retrieval problem, and the bake-off gains repeated runs so rewrite variation is a number. A graded eval runs each question through the real `answer_question`, then a judge model compares the answer with a short reference and with the passages it cites. With those in place, a partial answer becomes a third status that the model declares itself, and the corpus grows from 30 documents toward 55 or more, each measured before and after.

**Tech Stack:** Python 3.12, uv, psycopg 3, pgvector, fastembed, `anthropic` SDK 2.23.0 (`claude-opus-5-5`), FastAPI, pytest, ruff. No new dependencies.

**Spec:** `docs/design.md` (week 3 row). Background: `docs/week-2-notes.md` ("Retrieval bake-off", "Answer check"). ECS tasks 178 (graded eval), 179 (corpus growth), 180 (misses and labels); tech debt 320, 321, 323.

## Global Constraints

- No patient data or protected health information anywhere, including tests, fixtures, questions and references.
- Fetched documents are never committed. Test fixtures are synthetic text written for the test. Questions and references are our own wording; a reference never repeats more than five consecutive words of a passage.
- No new dependencies. Ask first if one seems needed.
- Before calling a library API you have not used in this repo, confirm it exists in the installed version (`uv run python -c "help(...)"` or the installed source). Do not write calls from memory. This applies with most force to the `anthropic` SDK; its HTTP library is `httpx2`, and tests never import it.
- Tests never call the Anthropic API and never load a real model. They use `FakeEmbedder` (in `tests/conftest.py`) and fakes written for the test.
- Model ids, prices, effort and retrieval settings come only from `policyqa.config.Settings`. No model id appears anywhere else in `src/`.
- Service logs never contain question text or answer text. Eval result files under `evals/runs/` may hold both, because the questions are ours and the answers come from public documents; that directory is git-ignored.
- Refusals never use a similarity or rank score cutoff.
- Configuration only through `Settings`. Logs only through `policyqa.logs` with fields in `extra`. `print` only for CLI output a person reads.
- SQL is parametrized (`%s`); never build SQL with f-strings or concatenation.
- Type hints on every function. Docstrings say why, not what. Functions stay under about 40 lines. Prefer a function to a class.
- `make lint` and `make test` pass at the end of every task.
- Do not commit, push or open pull requests. Leave changes in the working tree; the lead reviews and commits. Branch: `week3/eval-and-corpus`.
- The owner will learn Python from this code afterwards: clarity beats cleverness.
- Steps marked **(lead)** are run by the lead, not a subagent. Only the lead runs commands that call the Anthropic API; an implementer never does.
- Every paid run is added to the budget ledger (`.superpowers/sdd/_carry/budget.md`) with dollars computed from logged tokens. The owner's cap is $25 across weeks 3 and 4; this plan expects to spend at most $18.
- State only what was measured. A number in the notes or the README names its date, commit, corpus size and run count.

## Review Focus

1. The judge call fails, is refused, or returns something that is not the expected shape: the row goes to `errors.jsonl` with its stage and error class, the run carries on, and the summary says how many rows were not scored. It is never counted as correct or wrong (Task 2).
2. An eval run is interrupted and started again with the same `--out`: finished rows are not paid for twice (Task 2).
3. The model leaves out the coverage line, writes it in capitals, or puts the answer on the same line: the tag never reaches the reader, and a missing tag means `answered` as before (Task 3).
4. A document in the manifest cannot be fetched or has no extractable text: the others still load, and every corpus size in the notes is counted from the database, not from the manifest (Task 4).
5. A question that had no answer in 30 documents has one in the larger corpus: it is found by the re-check and relabelled, not left to count against the system (Task 5).
6. A model id with no entry in the price table: the dollar figure is reported as unpriced, never as zero (Task 1).

## File map

| File | Responsibility |
| --- | --- |
| `src/policyqa/config.py` | adds `judge_model`, `model_prices`, `retrieval_candidates` |
| `src/policyqa/evals/cost.py` | tokens to dollars from `Settings.model_prices` |
| `src/policyqa/evals/misses.py` | where a labelled passage ranks in the whole library; `make eval-misses` |
| `src/policyqa/evals/retrieval.py` | gains `--runs`, `--candidates`, `--out`, rewrite tokens and dollars |
| `src/policyqa/retrieval/rewrite.py` | reports token usage to a callback; two week-2 minors |
| `src/policyqa/retrieval/retrieve.py` | `candidates` becomes a parameter |
| `src/policyqa/evals/questions.py` | `reference` on every answerable question |
| `src/policyqa/evals/judge.py` | one judge call: verdict and whether the citations support the answer |
| `src/policyqa/evals/answers.py` | the graded eval runner; `make eval` |
| `src/policyqa/answer.py`, `api.py`, `static/index.html` | the `partial` status |
| `corpus/candidates.yaml`, `corpus/manifest.yaml` | the larger corpus |
| `evals/grown.yaml` | questions on the new documents |
| `docs/week-3-notes.md`, `docs/walkthrough-week-3.md`, `README.md`, `docs/design.md` | numbers, reading guide, scores |

---

### Task 1: Miss report, repeated bake-off and token cost (ECS task 180)

**Files:** Create `src/policyqa/evals/cost.py`, `src/policyqa/evals/misses.py`, `tests/test_cost.py`, `tests/test_misses.py`. Modify `src/policyqa/config.py`, `src/policyqa/retrieval/retrieve.py`, `src/policyqa/retrieval/rewrite.py`, `src/policyqa/evals/retrieval.py`, `src/policyqa/answer.py` (only `build_deps`), `src/policyqa/static/index.html`, `Makefile`, `.gitignore`, `.env.example`, and the matching tests.

**Interfaces**
- Consumes: `retrieve`, `RetrievalDeps`, `claude_rewriter`, `load_questions`, `Expected`, `search`, `Embedder`.
- Produces:
  - `Settings.judge_model: str = "claude-opus-5-5"`; `Settings.retrieval_candidates: int = 50`; `Settings.model_prices: dict[str, tuple[float, float]]`, dollars per million input and output tokens, default `{"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}` with a comment that these are Anthropic's published prices as read on 2026-12-20 and must be re-checked before quoting a bill.
  - `policyqa.evals.cost.dollars(model: str, input_tokens: int, output_tokens: int) -> float | None`: `None` when the model has no price.
  - `claude_rewriter(client, model, on_usage: Callable[[int, int], None] | None = None) -> Rewriter`: after each successful call, `on_usage(input_tokens, output_tokens)`.
  - `retrieve(conn, deps, question, mode, k=8, audiences=("all",), candidates: int = CANDIDATES)`. `answer_question` passes `settings.retrieval_candidates`.
  - `policyqa.evals.misses.deep_rank(conn, embedder, text: str, expected: Sequence[Expected], audiences: Sequence[str] = ("all",)) -> int | None`: 1-based position of the best labelled chunk when every chunk the audience may see is ordered by vector distance to `text` (ties broken by chunk id); `None` when no chunk carries a label.
  - `python -m policyqa.evals.misses --set FILE [--id QID ...] [--rewrite]` and `make eval-misses SET=... ARGS=...`: one row per answerable question (or per `--id`): chunks under the label, `deep_rank` for the question, `deep_rank` for a fresh rewrite (only with `--rewrite`; one API call per question), and the rank in the top 8 of `Settings.retrieval_mode` using that same rewrite (`-` if absent).
  - `python -m policyqa.evals.retrieval` gains `--runs N` (default 1; each run makes fresh rewrites), `--candidates N` (default `Settings.retrieval_candidates`) and `--out FILE` (write the JSON report there; the tables still print). The report keeps today's shape for one run under `runs[0]` and adds `summary[mode] = {"hit_at_8": [per run], "min": .., "median": .., "max": ..}`, `found_in_runs[qid][mode] = count`, and `rewrite = {"calls": n, "input_tokens": n, "output_tokens": n, "model": id, "dollars": float | None}`. With more than one run the printed output adds one table: mode, hit@8 per run, min, median, max; and for each question the number of runs that found it in each mode.

- [ ] **Step 1: Failing tests.** `tests/test_cost.py`: `dollars("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0`; an unknown model returns `None`. `tests/test_misses.py` (with `conn` and `FakeEmbedder`, synthetic chunks): the labelled chunk nearest the text ranks 1; a label on the third-nearest chunk ranks 3; two labels return the better rank; a label no chunk carries returns `None`; a chunk in a document whose audience is not allowed is not counted in the ordering. `tests/test_retrieve.py`: `candidates=1` with a hybrid mode returns at most the single best of each list. `tests/test_rewrite.py`: `on_usage` is called once with the fake response's token counts and not at all when the call raises `anthropic.APIError`; two text blocks are joined with one space; a client that raises `TypeError("Could not resolve authentication method ...")` makes the rewriter return the original question and log `rewrite failed`. `tests/test_eval_retrieval.py`: with a fake rewriter and `runs=3`, `summary` has three entries per mode and `found_in_runs` counts to 3 for a question every run finds; `--out` writes valid JSON and stdout holds no JSON object.
- [ ] **Step 2:** Run them; they fail. Implement. In `rewrite.py` the missing-credentials `TypeError` is matched by the same sentence `api.py` uses (import the constant from one place; move it to `policyqa.llm` as `MISSING_CREDENTIALS_TEXT` and import it in both).
- [ ] **Step 3: Week-2 minors.** `index.html`: `setBusy(false)` moves into a `finally`. `.gitignore` gains `.test-repeat.log` and `evals/runs/`. `Makefile` gains `eval-misses`.
- [ ] **Step 4:** `make lint`, `make test`, and `make test-repeat N=5` pass.
- [ ] **Step 5 (lead): Name each miss.** Run `make eval-misses` with `--rewrite` for s01, s06 (`evals/seen.yaml`) and f08, f11, f19 (`evals/fresh.yaml`), read each labelled section and its neighbours by SQL, and class each miss by these definitions, fixed here before the run:
  - **label**: the labelled section does not state the answer, or another section states the same answer and is not listed. Fix: correct the label or add the second section (at most 2 per question).
  - **chunking**: the label is right, but the stored chunk is cut or headed in a way that hides it (a sentence taken for a heading, the rule split from the words that name its subject). Not fixed this week unless the fix is a few lines; recorded on tech debt 321.
  - **retrieval**: the label is right and the chunk is sound, and it still ranks below 8 in the fused list. Recorded on tech debt 320 with the two deep ranks.
- [ ] **Step 6 (lead): Repeat the bake-off.** `make eval-retrieval` with `--runs 5` on both sets at the 30-document corpus with corrected labels, all six modes. Record per mode the hit@8 of each run, min, median, max, and which questions change between runs. This is the "before" for Task 4.
- [ ] **Step 7 (lead): One retrieval experiment, rule fixed here.** The first look at the misses suggests the labelled chunk is sometimes near the top for the rewrite and outside the first 50 for the question, so fusion drops it. Run `vector+rewrite` with `--candidates 200 --runs 5` on both sets. Adopt 200 as the `retrieval_candidates` default only if the fresh-set median hit@8 rises by at least 2 questions and the seen-set median does not fall; otherwise keep 50 and record the numbers.

### Task 2: The graded eval (ECS task 178)

**Files:** Create `src/policyqa/evals/judge.py`, `src/policyqa/evals/answers.py`, `tests/test_judge.py`, `tests/test_eval_answers.py`. Modify `src/policyqa/evals/questions.py`, `evals/seen.yaml`, `evals/fresh.yaml`, `tests/test_questions.py`, `Makefile`.

**Interfaces**
- Consumes: `answer_question`, `Answer`, `build_deps`-style wiring with `claude_rewriter(..., on_usage=...)`, `dollars`, `hit_rank`-style label matching, `get_client`, `Settings.judge_model`.
- Produces:
  - `LabelledQuestion.reference: str`: one or two sentences, in our words, saying what the labelled section states that answers the question. Required for an answerable question, forbidden for an unanswerable one; `load_questions` raises `ValueError` naming the question id otherwise.
  - `policyqa.evals.judge`:
    - `Judgement(verdict: Literal["answers_correctly", "answers_wrongly", "does_not_answer"], supported: bool, reason: str, model: str, input_tokens: int, output_tokens: int)`, a frozen dataclass.
    - `JudgeError(Exception)`: the judge reply could not be used (refusal, unfinished, or not the expected shape).
    - `judge_answer(client: anthropic.Anthropic, model: str, question: LabelledQuestion, answer_text: str, cited: Sequence[Passage]) -> Judgement`. One call, structured output (the SDK's JSON-schema output; confirm the exact call in the installed SDK), `stop_reason` checked before the content is read. The user message holds the question, the reference (or the line `The library holds no answer to this question.`), the answer text, and each cited passage as title, section and text.
    - `JUDGE_PROMPT` exactly:

```
You grade one answer from a system that answers clinic staff questions from a library of
policy documents. You are given the question, a reference stating what the policy says (or a
note that the library holds no answer), the system's answer, and the passages the answer
cites.

Decide two things.

verdict:
- answers_correctly: the answer states an answer to the question that was asked, and it
  agrees with the reference. Extra true detail is fine. Different wording is fine.
- answers_wrongly: the answer states an answer to the question that was asked, and it
  disagrees with the reference or says something the reference contradicts. When the library
  holds no answer, any stated answer to the question is answers_wrongly.
- does_not_answer: the answer does not state an answer to the question that was asked. It
  says the passages do not cover it, or it covers only a related matter, or only part of the
  question while leaving out what the reference says.

supported: true when every factual statement in the answer is stated in the cited passages.
false when the answer states a fact the cited passages do not contain, even if that fact is
true.

Give the reason in one sentence. Judge only against the reference and the passages; do not
use what you know about healthcare rules.
```

  - `policyqa.evals.answers`:
    - `grade(answerable: bool, status: str, judgement: Judgement | None) -> str`. `not_found` gives `refused` and `declined` gives `declined`, both without a judge call. Otherwise, answerable: `answers_correctly` gives `correct`, `answers_wrongly` gives `wrong`, `does_not_answer` gives `partial`; unanswerable: `does_not_answer` gives `partial`, either other verdict gives `answered`.
    - One row per (question, run) in `results.jsonl`: `id`, `run`, `set`, `answerable`, `status`, `grade`, `sent` (a labelled section was among the passages sent), `cited` (a labelled section was cited), `supported`, `reason`, `answer_text`, `cited_sections`, `answer_model`, `judge_model`, `rewrite_tokens`, `answer_tokens`, `judge_tokens` (each `[input, output]`), `seconds`, `dollars` (`None` if any model is unpriced).
    - A failure in the answer or the judge (`anthropic.APIError`, `AnswerError`, `JudgeError`) writes `{"id", "run", "stage": "answer" | "judge", "error": class name}` to `errors.jsonl`, and nothing to `results.jsonl`.
    - `summarise(rows: list[dict], errors: list[dict]) -> dict`: for each run and for all runs together: answerable count and how many `correct`, `wrong`, `partial`, `refused`; unanswerable count and how many `refused`, `partial`, `answered`; `accuracy` (correct over answerable); `correct_refusal_rate` (refused over unanswerable); `cited_expected` (of `correct` rows, how many have `cited` true); `supported` (of judged rows, how many true); error count; tokens and dollars split into rewrite, answer and judge; and across runs the min, median and max of `accuracy` and `correct_refusal_rate`.
    - `python -m policyqa.evals.answers [--set FILE ...] [--runs N] [--out DIR] [--limit N]`. Default sets: every `evals/*.yaml` in name order. Default `--out`: `evals/runs/<UTC yyyymmdd-hhmmss>-<short commit>`. Rows are appended as each question finishes; if `--out` already holds `results.jsonl`, any (id, run) in it is skipped. At the end it writes `summary.json` and prints the summary with a header line holding the date, the commit, the corpus size read from the database (documents and chunks), the run count and the three model ids. Exit code 1 if any row errored.
    - `make eval` runs it; `make eval RUNS=3` passes `--runs 3`; `ARGS=` passes anything else.

- [ ] **Step 1: Failing tests.** `tests/test_questions.py`: an answerable question with no `reference` raises `ValueError` naming its id; an unanswerable question with one raises too. `tests/test_judge.py` (fake client): a well-formed reply becomes a `Judgement` with the reply's token counts; `stop_reason == "refusal"` raises `JudgeError`; a reply whose verdict is not one of the three raises `JudgeError`; the request names `settings.judge_model` and its user message contains the reference and each cited passage's text, and for an unanswerable question the no-answer line. `tests/test_eval_answers.py`: `grade` for every row of this table: (True, "not_found", None) is `refused`; (True, "answered", answers_correctly) is `correct`; (True, "answered", answers_wrongly) is `wrong`; (True, "answered", does_not_answer) is `partial`; (False, "not_found", None) is `refused`; (False, "answered", does_not_answer) is `partial`; (False, "answered", answers_correctly) is `answered`; (True, "declined", None) is `declined`. `summarise` on six hand-made rows over two runs gives the counts and `accuracy` you can work out by hand, with an errored row counted under errors and in no grade. With a fake answerer and fake judge: a judge that raises `JudgeError` on one question leaves that question out of `results.jsonl`, in `errors.jsonl`, and the other questions graded; a second call with the same `--out` makes no new answer calls for rows already present.
- [ ] **Step 2:** Run them; they fail. Implement `questions.py`, `judge.py`, `answers.py`, the Makefile target.
- [ ] **Step 3: Write the references** for the 28 answerable questions in `evals/seen.yaml` and `evals/fresh.yaml`. For each, read the labelled section with plain SQL on `document_id` and `section_path` (no search of any kind), and write what it says that answers the question, in one or two sentences of your own. Where a question has two labels that say different things (two hospitals), the reference states both. If a labelled section does not seem to answer its question, do not change the label: list the question in your report. Add a header comment to each file: references were written by a model from the labelled section and spot-checked by the lead.
- [ ] **Step 4:** `uv run python -m policyqa.evals.questions` exits 0 for both files; `make lint` and `make test` pass.
- [ ] **Step 5 (lead): Check the references and the judge before trusting either.** Read 10 references beside their sections. Then with a scratch script (not committed) run `judge_answer` on: the 35 saved week-2 answers, comparing each verdict with the week-2 hand verdict; the reference itself as the answer for 5 questions (must be `answers_correctly`); and one fixed off-topic sentence as the answer for 5 questions (must not be `answers_correctly`). Record agreement and every disagreement in the notes.
- [ ] **Step 6 (lead): Baseline.** `make eval` once at the 30-document corpus. Record the summary and the dollars. This is the "before" for Tasks 3 and 4.

### Task 3: A partial answer gets its own status (tech debt 323)

Decision, recorded here before any measurement: of the three options (a third status, a page treatment, a prompt change that turns partial answers into refusals) this plan tries the third status first, declared by the model and shown differently on the page, because a partial answer often holds something true and useful and a refusal would throw it away. It is kept or dropped by the rule in Step 5.

**Files:** Modify `src/policyqa/answer.py`, `src/policyqa/api.py`, `src/policyqa/static/index.html`, `src/policyqa/evals/answers.py`, `tests/test_answer.py`, `tests/test_api.py`, `tests/test_eval_answers.py`.

**Interfaces**
- Produces:
  - `Answer.status: Literal["answered", "partial", "not_found", "declined"]`.
  - `policyqa.answer.split_coverage(text: str) -> tuple[Literal["full", "partial"] | None, str]`: reads a leading `[full]` or `[partial]` (any case, leading whitespace allowed, with or without a line break after it) and returns the tag and the text with the tag and the whitespace after it removed; `(None, text)` when there is none.
  - `parse_message`: unchanged for refusal, unfinished and uncited replies. Otherwise the tag is read from the first non-empty text block and removed from it; a block left empty is dropped; status is `partial` when the tag is `partial`, else `answered`. A cited reply with no tag logs `coverage_tag_missing` (no text) and is `answered`.
  - `SYSTEM_PROMPT`: the sentence "If they answer only part of it, answer that part and say plainly which part the passages do not cover." is replaced by exactly:

```
Otherwise start your reply with a line that holds only [full] or [partial]. Use [full] when
the passages answer the question that was asked. Use [partial] when they answer only part of
it, or only a related matter: then give what the passages do say and state plainly what they
do not cover. The application removes this line and uses it to tell the reader how far to
rely on the answer.
```

    and the not-found sentence in the prompt is built from `NOT_FOUND_TEXT` instead of typed twice.
  - `answer_to_response`: a `partial` answer carries its cited passages like an `answered` one.
  - Page: a `partial` card shows, above the answer and set with `textContent`, exactly `The policies only partly cover this question. Check the sources before acting on it.`, styled as a notice. `print_answer` needs no change beyond the status line it already prints.
  - Eval summary gains `partial_status = {"of_judged_partial": [flagged, total], "of_correct": [flagged, total]}`: how many rows the judge graded `partial` had service status `partial`, and how many `correct` rows did.

- [ ] **Step 1: Failing tests.** `split_coverage`: `"[partial]\nThe policy says"` gives `("partial", "The policy says")`; `"[FULL] Yes."` gives `("full", "Yes.")`; `"  [full]\n\nYes."` gives `("full", "Yes.")`; `"Yes [partial] no"` gives `(None, "Yes [partial] no")`; `""` gives `(None, "")`. `parse_message` with fake messages: a cited reply starting `[partial]` has status `partial` and no segment contains `[partial]`; one starting `[full]` is `answered`; a cited reply with no tag is `answered`; an uncited reply starting `[partial]` is `not_found`; a first block holding only `[full]\n` followed by a cited block gives one segment. `tests/test_api.py`: a `partial` answer's response has its cited passages and status `partial`. Eval: `partial_status` counts from four hand-made rows.
- [ ] **Step 2:** Run them; they fail. Implement.
- [ ] **Step 3:** Page: add the notice line for `partial`. No `innerHTML` anywhere.
- [ ] **Step 4:** `make lint`, `make test` pass.
- [ ] **Step 5 (lead): Measure, and decide by this rule.** `make eval` once at the 30-document corpus and compare with the Task 2 baseline. Keep the third status if all three hold: it flags at least half of the rows the judge grades `partial`; it flags at most 2 rows the judge grades `correct`; and `correct` does not fall by more than 1. If it fails, revert the prompt and tag, apply the prompt change instead (when the passages do not answer the question asked, reply only with the not-found sentence), run once more, and keep that if `correct` does not fall by more than 1 and judged-`partial` rows fall. If both fail, restore the week-2 behaviour and leave tech debt 323 open with all three sets of numbers. Record the decision in ECS with the measurement either way.
- [ ] **Step 6 (lead):** View a `partial` answer in the page (the week-2 question s01 is a likely one) and confirm no tag text shows.

### Task 4: Grow the corpus (ECS task 179)

**Files:** Modify `corpus/candidates.yaml`, `corpus/manifest.yaml`. Modify `src/policyqa/ingest/fetch.py` and `tests/test_fetch.py` only if a document that a browser can fetch is refused to the fetcher and a small, honest change fixes it (say so in the report).

**Interfaces**
- Consumes: `make fetch`, `make ingest`, the candidate and manifest file shapes already in use.
- Produces: a database holding at least 55 documents (the week's floor is 50), every one with chunks; `corpus/manifest.yaml` listing exactly the documents that loaded; `corpus/candidates.yaml` recording every document tried, with `verified: ok` or the reason it was dropped.

- [ ] **Step 1: Record the starting point** from the database: documents, chunks, chunks per document.
- [ ] **Step 2: Choose at least 30 new candidates** so that 25 or more survive. Start with the eight unused `verified: ok` entries already in `corpus/candidates.yaml`. Find the rest on the web. Rules:
  - Published by a US government body (CMS, CDC, HHS, OSHA, AHRQ, FDA, SAMHSA and the like) or published by a hospital, health system or clinic on its own public policy pages. No paywalls, no logins, no documents marked confidential, no vendor marketing.
  - Topics clinic staff would ask about: privacy and release of records, infection control, sharps and exposure, vaccines and medicine storage, consent, minors, interpreters, complaints and grievances, patient identification, safety events, billing and financial help, emergency treatment duties, controlled substances, telehealth, staff conduct.
  - At least 10 new federal documents and at least 10 new hospital or clinic policies. Of the hospital policies, at least 5 are about staff rather than patients (dress, attendance, social media, conduct, training, workplace safety), because week 4 will limit some documents to staff roles.
  - Prefer documents under 120 pages. The three long CMS chapters already listed may be used; say how many chunks each adds.
  - Nothing that contains patient information. A policy that shows a filled-in example with a real person's details is dropped.
  - `audience: all` for every entry; week 4 changes some.
- [ ] **Step 3:** Add them to both files, run `make fetch`, then `make ingest`. A document that fails to fetch or yields no text is removed from the manifest and kept in `candidates.yaml` with the reason. Repeat until the database holds at least 55 documents or you have tried 45 candidates; report honestly if you stop short.
- [ ] **Step 4: Check.** Every manifest id has chunks. Read the first and one middle chunk of each new document to confirm it is the document its title says and is text, not navigation. `uv run python -m policyqa.evals.questions` still exits 0 for `evals/seen.yaml` and `evals/fresh.yaml` (existing labels untouched). `make lint`, `make test` pass.
- [ ] **Step 5: Report** documents and chunks before and after, chunks per new document, every candidate dropped and why, and how long `make ingest` took.
- [ ] **Step 6 (lead): Measure how the baseline moved.** Same questions, larger corpus: `make eval-retrieval --runs 5` on both sets (all six modes) and `make eval-misses` for the five known misses. Record beside the Task 1 numbers.

### Task 5: Questions on the new documents, and the unanswerable re-check

**Files:** Create `evals/grown.yaml`. Modify `evals/seen.yaml`, `evals/fresh.yaml` only where Step 3 finds a question that now has an answer.

**Interfaces**
- Consumes: the question file shape with `reference` (Task 2), the documents added in Task 4.
- Produces: `evals/grown.yaml` with ids `g01` to `g13`: 10 answerable questions on new documents and 3 unanswerable ones.

- [ ] **Step 1: Write `evals/grown.yaml` without running any search.** Do not call `make search`, `make ask`, `make eval*`, `search()`, `retrieve()` or any vector or keyword query; choose passages with plain SQL only. Rules:
  - Candidates: `select c.id, c.document_id, c.section_path, c.text from chunks c where length(c.text) >= 300 and c.document_id = any(%s) order by md5(c.id::text || 'week3')`, with the ids of the documents added in Task 4. Walk down the list and take a passage only if it states a rule a clinic staff member could ask about, and the picks still allow: at least 8 different documents, no more than 2 per document, at least 4 federal and at least 4 hospital.
  - Write the question a front-desk or nursing staff member would ask. At least 4 are `everyday` (the situation described without the policy's term of art); the rest `same-words`. Never copy the heading.
  - If another section states the same answer, add it as a second label, found with `ilike` on the term of art. At most 2 labels.
  - Write each `reference` by the Task 2 rules.
  - 3 `unanswerable` questions a clinic would plausibly ask on topics the larger corpus lacks; confirm each with two `ilike` lookups on its key terms that return nothing on point, and give the lookups in your report.
- [ ] **Step 2:** `uv run python -m policyqa.evals.questions evals/grown.yaml` exits 0.
- [ ] **Step 3: Re-check the seven old unanswerable questions** (s09, s10, f21, f22, f23, f24, f25) against the larger corpus with `ilike` lookups on their key terms, in the new documents only. For each, report the lookups and whether any passage now answers it. Where one does, change the question to answerable in its file (style `everyday` or `same-words` as fits), with the label and a reference, and say so in the report; the lead confirms each.
- [ ] **Step 4:** All three files pass the label check; `make lint`, `make test` pass.

### Task 6: Final measurement, README scores, notes and the reading guide

**Files:** Create `docs/week-3-notes.md`, `docs/walkthrough-week-3.md`. Modify `README.md`, `docs/design.md`.

- [ ] **Step 1 (lead): Final retrieval numbers.** `make eval-retrieval --runs 5` on `evals/grown.yaml` (all six modes) at the final corpus.
- [ ] **Step 2 (lead): The rewrite model, rule fixed here.** `vector+rewrite`, `--runs 5`, all three question files, with `REWRITE_MODEL` set to `claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5` in turn. A cheaper model is a candidate only if, summed over the three files, its median hit@8 is no lower than Opus's and its minimum is no lower than Opus's minimum. If there is a candidate, run `make eval` once with the cheapest one and switch the `rewrite_model` default only if `correct` is within 1 of the Opus run in Step 3 and `wrong` does not rise. Otherwise the rewrite stays on `claude-opus-5-5`. Record the numbers either way.
- [ ] **Step 3 (lead): The README run.** `make eval RUNS=3` on all three files at the final commit of the code. This is the run the README quotes.
- [ ] **Step 4: Write `docs/week-3-notes.md`** from the lead's result files (paths given in the dispatch), in the plain style of `docs/week-2-notes.md`: the five misses and what kind each is; label changes; the repeated bake-off before and after the corpus grew; the candidates experiment; the judge check; the eval baseline, the partial-status measurement and decision; the corpus (what was added, what was dropped and why); the rewrite-model comparison; the final eval; cost in tokens and dollars per run. Every table names its date, commit, corpus size and run count. Where a number comes from one run, say so.
- [ ] **Step 5: README.** A "Scores" section holding the final eval's header line and a table: answer accuracy, wrong answers, partial answers, refusals of answerable questions, correct refusals of unanswerable questions, citations that name the labelled section, answers fully supported by their citations, each as count and percentage with the min and max across runs; the dollars per run; and the one command that reproduces it. Add `make eval`, `make eval-misses` and the new `make eval-retrieval` options to the commands list. Say plainly that the judge is a model and how it agreed with the hand check.
- [ ] **Step 6: `docs/walkthrough-week-3.md`**, a reading guide for the owner in the manner of `docs/walkthrough-week-2.md`: the order to read the new files in, what each function is for, three to five small changes to try with the test that shows the effect, each checked by running it. File and line references must be correct at the commit.
- [ ] **Step 7: `docs/design.md`**: week 3 row marked done with the date; the Refusal and Retrieval decision rows updated with what was measured; any new decision added to the table.
- [ ] **Step 8:** `make lint`, `make test` pass.

## Deferred, on purpose

- Chunker changes beyond a few lines (tech debt 321) unless Task 1 Step 5 shows one is small.
- Any change to the six retrieval modes or the fusion constant; only `candidates` is tried, under the rule in Task 1 Step 7.
- Prompt caching, batch pricing and parallel eval workers: the eval is run a handful of times, and a slower, plainer runner is easier to read.
- Dark mode check, favicon, and mapping database errors other than `OperationalError` to 503 (week-2 minors).
- Audit log, roles and the audience filter in the service: week 4.
