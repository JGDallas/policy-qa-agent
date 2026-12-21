# Week 3 reading guide

Paths are relative to the repo root. Line numbers were correct at the commit this guide was
written for; if they have drifted, search for the name. Run `make up` first so the database
tests run. No test in this guide calls the Anthropic API: each one uses a fake. The five
changes to try below need no database either.

Week 3 changed the service itself very little: a prompt change, a manifest field, a
`candidates` parameter and a token-count callback on the rewriter. Almost all of the new code
measures things. The numbers it produced are in `docs/week-3-notes.md`.

## Reading order

1. `src/policyqa/evals/cost.py`: the smallest new file, one function (`dollars`).
2. `src/policyqa/evals/questions.py`: the question file format, now with a `reference`.
3. `src/policyqa/evals/judge.py`: one model call that grades one answer.
4. `src/policyqa/evals/answers.py`: the graded eval itself (`make eval`).
5. `src/policyqa/evals/misses.py`: where a labelled chunk really ranks (`make eval-misses`).
6. `src/policyqa/evals/retrieval.py`: the bake-off, now with repeated runs.
7. `src/policyqa/ingest/fetch.py` (`withdrawn`) and `src/policyqa/ingest/__main__.py`
   (`ingest_entries`): how a document its publisher took down is still loaded.
8. The prompt change in `src/policyqa/answer.py`, and the new settings in
   `src/policyqa/config.py`.
9. Tests beside each: `tests/test_cost.py`, `test_questions.py`, `test_judge.py`,
   `test_eval_answers.py`, `test_misses.py`, `test_eval_retrieval.py`, `test_fetch.py`,
   `test_ingest.py`, `test_config.py`.

## What each function is for

`src/policyqa/evals/cost.py`

- `dollars` (`cost.py:11`): tokens in, dollars out, using the prices in
  `Settings.model_prices` (`config.py:44`). It returns `None` for a model with no price, so a
  missing price shows up as a gap in a report and not as a quietly low total.

`src/policyqa/evals/questions.py`

- `LabelledQuestion` (`questions.py:31`): one question with its labels, its style and, new
  this week, a `reference`: our own wording of what the labelled section states.
- `parse_question` (`questions.py:53`): turns one YAML entry into a question or raises
  `ValueError` naming the id. Since week 3 an answerable question must have a reference and an
  unanswerable one must not (`questions.py:68` to `72`).
- `check_labels` (`questions.py:89`): says which labels no stored chunk carries. A mistyped
  label would otherwise look like a retrieval miss.

`src/policyqa/evals/judge.py`

- `JUDGE_PROMPT` (`judge.py:29`): what the judge is told. Three verdicts and one flag
  (`supported`).
- `build_user_message` (`judge.py:83`): the question, the reference, the answer and each cited
  passage with its title, publisher, source and section. The publisher and source lines were
  added after the first judge check; see the first change to try.
- `parse_reply` (`judge.py:102`): checks the JSON the judge sent back and raises `JudgeError`
  for anything unusable. A grade built on a malformed reply is worse than none.
- `judge_answer` (`judge.py:122`): the one model call.

`src/policyqa/evals/answers.py`

- `grade` (`answers.py:56`): one answer and its verdict become one of `correct`, `wrong`,
  `partial`, `refused`, `declined` or `answered`. The word `answered` here means "an
  unanswerable question was given an answer".
- `cited_passages` (`answers.py:71`): which passages the answer actually cites.
- `make_row` (`answers.py:89`): one line of `results.jsonl`: the grade, whether the labelled
  section was sent and cited, and what the call cost.
- `grade_one` (`answers.py:162`): answer, then judge, one question. A failure raises
  `StageError` (`answers.py:141`) carrying the stage and what was already paid for.
- `run_eval` (`answers.py:194`): every question, `runs` times, appending to `results.jsonl` or
  `errors.jsonl`. A pair already in `results.jsonl` is skipped, which is what makes a resumed
  run safe.
- `summarise_rows` (`answers.py:256`) and `summarise` (`answers.py:308`): the counts, tokens and
  dollars for one run, for all runs, and the spread between runs.
- `build_real` (`answers.py:348`) and `main` (`answers.py:405`): the real wiring. `main` takes a
  `build` function so a test can pass fakes.

`src/policyqa/evals/misses.py`

- `DEEP_RANK_SQL` (`misses.py:35`) and `deep_rank` (`misses.py:50`): the position of the
  labelled chunk when every chunk is ordered by vector distance. It tells a near miss (rank 9)
  from a far one (rank 400).
- `explain` (`misses.py:81`): one table row for one question.

`src/policyqa/evals/retrieval.py`

- `run_once` (`retrieval.py:167`): one full measurement, with the rewrite made once per
  question and shared by every mode.
- `summarise` (`retrieval.py:196`): for each mode the hit@8 of every run with min, median and
  max, and for each question how many runs found it.

`src/policyqa/ingest/fetch.py`, `__main__.py`

- `ManifestEntry.withdrawn` (`fetch.py:33`): an optional "date: reason" string.
  `load_manifest` (`fetch.py:49`) rejects an empty or non-string value.
- `fetch_all` (`fetch.py:113`): skips a withdrawn entry with a warning (`fetch.py:124` to
  `126`); it is not a failure.
- `ingest_entries` (`__main__.py:92`): loads a withdrawn entry from its local copy in `data/`,
  or warns and skips it if the copy is missing.

## How a graded run goes, start to finish

1. `make eval RUNS=3` calls `main` (`answers.py:405`). It reads every `evals/*.yaml` with
   `load_questions`, opens the database, and asks `corpus_size` (`answers.py:341`) how big the
   corpus is, so the printed header carries it.
2. `build_real` (`answers.py:348`) builds the answerer and the judge. The answerer runs the real
   `answer_question` (`answer.py:170`), with a rewriter that reports its token use into a small
   counter, because the answer object does not carry the rewrite's tokens.
3. `run_eval` loops run, then file, then question. For each pair it calls `grade_one`
   (`answers.py:162`): one answer, and one judge call if the status is `answered`. A refusal needs
   no judge.
4. `make_row` (`answers.py:89`) writes the grade and the cost to `results.jsonl`.
5. `summarise` (`answers.py:308`) adds the rows up and `main` prints the header line and the
   summary. The README's Scores table comes from that output.

## Why the judge is not the last word

The judge is `claude-opus-5-5`, the same model that writes the answers. The week-3 notes record
how it did on 28 saved answers: it agreed with the week-2 hand check on 26 of 28, twice, and
one verdict changed between two runs on identical input. The hand check was itself made by the
agent that built the system, not by the owner. So a score in the README is "graded by a model
that agreed with a hand check 26 of 28 times", and nothing stronger.

## The prompt change for partial answers

Week 2 found replies that carry one true cited sentence beside "the passages do not say". Week 3
tried a third status first (the model tagged each reply `[full]` or `[partial]` and the page
showed a notice). It flagged 4 of 26 correct answers against a limit of 2, so it was dropped
and reverted. What stayed is a few lines in the prompt (`answer.py:53` to `55`): a passage about
a related matter does not answer the question; if the passages do not state the answer, send the
not-found sentence alone. The test that pins it is
`test_the_prompt_tells_the_model_to_refuse_on_a_related_matter` (`tests/test_answer.py:375`).

## Idioms new this week

- A function as a seam: `main(argv, build=build_real)` (`answers.py:405`) takes the builder as a
  parameter, so `tests/test_eval_answers.py` runs the whole eval with fakes and never touches
  the API. Same idea as `Rewriter` and `Answerer` in week 2.
- An append-only log with a skip rule: `run_eval` never rewrites `results.jsonl`; it only adds
  lines and skips pairs that already have one. Errors go to a separate file and a pair that later
  succeeds is counted as resolved (`summarise_rows`, `answers.py:275` to `276`).
- Structured output from the model: `judge_answer` (`judge.py:122`) asks for JSON that matches
  `REPLY_SCHEMA` (`judge.py:57`), then `parse_reply` checks it again anyway.
- A field that changes behaviour only for the entries that carry it: `withdrawn` is `None` for
  every normal entry, so nothing else in the manifest changed.

## Five small changes to try

Each was run at this commit: the change was made, the named test was run and failed as
described, then the change was undone with `git checkout -- <file>`. None of them calls the API.
After each, undo it before trying the next.

1. Raise the candidate count. In `src/policyqa/config.py:41` change
   `retrieval_candidates: int = 50` to `100`. Test:
   `uv run pytest -q tests/test_config.py::test_week_3_defaults` fails on its `== 50` line. Change
   the test to 100 and it passes. This is the experiment the notes report: 200 was tried and not
   adopted.
2. Change a price. In `src/policyqa/config.py:45` change the Opus price `(4.0, 20.0)` to
   `(5.0, 20.0)`. Test: `uv run pytest -q
   tests/test_cost.py::test_dollars_uses_the_price_per_million_tokens
   tests/test_config.py::test_week_3_defaults` fails twice, because both pin the price. It shows
   that `dollars` reads the setting and nothing else.
3. Grade a "does not answer" verdict as wrong instead of partial. In
   `src/policyqa/evals/answers.py:65` change `return "partial"` to `return "wrong"`. Test:
   `uv run pytest -q tests/test_eval_answers.py::test_grade_table` fails on the two
   `does_not_answer` rows (one answerable, one not). This is the line that decides what the
   README's "partial answers" row counts.
4. Stop showing the judge the publisher. In `src/policyqa/evals/judge.py:94` and `95` delete the
   `Publisher:` and `Source:` parts of the f-string so it reads
   `f"Cited passage {number}\nTitle: {p.title}\n"` then `f"Section: {p.section_path}\n{p.text}"`.
   Test: `uv run pytest -q
   tests/test_judge.py::test_the_user_message_holds_question_reference_answer_and_each_cited_passage`
   fails. In the real eval this is what made answers that name a publisher count as unsupported.
5. Turn the withdrawn skip off. In `src/policyqa/ingest/fetch.py:124` change
   `if entry.withdrawn:` to `if entry.withdrawn and False:`. Test:
   `uv run pytest -q
   tests/test_fetch.py::test_fetch_all_skips_a_withdrawn_entry_without_calling_the_client`
   fails: the fake client is now called for an entry that should never be requested.

## Commands

`make eval` (`RUNS=3`; `ARGS="--set evals/seen.yaml --limit 5"`) grades every labelled question
through the real answer path and a judge model. `make eval-misses` (`SET=evals/seen.yaml
ARGS="--id s01 --rewrite"`) shows where a labelled chunk ranks. `make eval-retrieval`
(`SET=evals/seen.yaml ARGS="--runs 5 --mode vector+rewrite"`) runs the retrieval modes; the
options `--runs`, `--candidates`, `--out` and `--mode` go in `ARGS`. `make test`, `make lint`.

`make eval`, `make eval-retrieval` with a rewrite mode, `make ask`, `make serve` and
`make eval-misses` with `--rewrite` call the API and cost money. A `make eval` run of 48
questions costs about $2.40.
