# Week 2 reading guide

Paths are relative to the repo root. Line numbers were correct when this was written; if they
have drifted, search for the name. Run `make up` first so the database tests run. No test in
this guide calls the Anthropic API: each one uses a fake.

## Reading order

1. `src/policyqa/retrieval/fuse.py`: the smallest new file, one function (`rrf`).
2. `src/policyqa/retrieval/retrieve.py`: picks the search stages from a mode name.
3. `src/policyqa/retrieval/rewrite.py`, `rerank.py`: the two optional stages.
4. `src/policyqa/answer.py`: passages in, cited answer or refusal out.
5. `src/policyqa/api.py`, then `src/policyqa/static/index.html`: the service and the page.
6. Tests beside each: `tests/test_fuse.py`, `test_retrieve.py`, `test_answer.py`, `test_api.py`.

## One question, start to finish

1. The page posts `{"question": "..."}` to `/api/ask`. `AskRequest` (`api.py:47`) strips the
   spaces and rejects an empty question or one over `MAX_QUESTION_CHARS` (500) with a 422,
   before the answerer runs.
2. `ask` (`api.py:158`) calls `answer_or_http_error` (`api.py:126`). That calls the answerer
   function and turns each known failure into a plain HTTP error: 503 for the database or the
   model service, 502 for a reply we cannot use. Anything unknown is re-raised, so a real bug
   shows up as a 500 and in the logs.
3. The answerer calls `answer_question` (`answer.py:167`). First it calls `retrieve`.
4. `answer_question` reads the mode (`vector+rewrite`) and the passage count (8) from
   `Settings` and passes them to `retrieve` (`retrieve.py:52`). `retrieve` asks the rewriter
   for a second, reworded query, searches with both, and fuses the two lists with `rrf`. It
   returns the best 8 `Passage`s.
5. Back in `answer_question`: no passages means a fixed "not found" with no model call. If
   there are passages, `build_content` (`answer.py:94`) turns each into a `search_result` block
   with citations switched on and puts the bare question last. One model call is made.
6. `parse_message` (`answer.py:141`) turns the reply into an `Answer`: a status, a tuple of
   `Segment`s (text plus the passage numbers it cites) and the passages that were sent.
7. `answer_to_response` (`api.py:54`) keeps only the passages that were cited, renumbers them
   from zero, and returns the JSON. The page draws the text and the sources.

## Why refusal rests on citations, not scores

Week 1 found that the two unanswerable questions scored 0.627 and 0.737 on their best passage,
while answerable questions scored 0.719 to 0.787 (README). A score cutoff would let some
through and block others. So `parse_message` ignores scores. If no text block cites a passage,
the status is `not_found` and the text is replaced by `NOT_FOUND_TEXT` (the check is at
`answer.py:155`).
A model that writes a confident sentence with no citation cannot get it onto the page.
`_log_discarded_text` (`answer.py:215`) records that this happened, by length only.

What this does not catch is the partial answer: one true, cited sentence plus "the passages
do not say". The hand check in `docs/week-2-notes.md` (judged by the agent that built the
system, one run) found 3 of those among the 28 answerable questions (status `answered`,
text says the passages do not cover it), and the notes call f22, one of the 7 unanswerable
ones, similar. Week 3's graded eval needs a category for it.

## The retrieval stages and what the bake-off showed

- Vector: `search` in `search.py` embeds the question and orders by cosine distance.
- Hybrid: adds `keyword_search` (Postgres full-text) as a second list, fused with `rrf`.
- Rewrite: `claude_rewriter` (`rewrite.py:37`) asks the model for formal policy terms, then
  searches with the question and with those terms. An API error, an unfinished reply or
  empty text returns the original question.
- Rerank: `_rerank` (`retrieve.py:85`) re-orders candidates with a model that reads the
  question and each passage together. It scores against the user's words, not the rewrite.

Fresh questions (these decided), hit@8 of 20: vector 15, hybrid 13, hybrid+rerank 15,
vector+rewrite 17, hybrid+rewrite 15, hybrid+rewrite+rerank 16. The rule was fixed before the
run: simplest mode within one question of the best, so `vector+rewrite`. One run; the margin
over plain vector is two questions. Keyword search did not help on this corpus.

## Idioms new this week

- `Protocol` as a seam: `Reranker` (`retrieve.py:37`) says what a re-ranker must do and not
  who it is. `FastReranker` (`rerank.py:20`) is the real one; `FakeReranker`
  (`test_retrieve.py:39`) scores by a fixed rule. Same idea as `Embedder` in week 1.
- `Callable` type alias: `Rewriter = Callable[[str], str]` (`retrieve.py:34`) and
  `Answerer = Callable[[str], Answer]` (`api.py:44`). A function is the seam, so a test
  passes a lambda or the `Recorder` class (`test_api.py:37`) instead of a mock library.
- Wiring in FastAPI: this code does not use FastAPI's `Depends`. `create_app` (`api.py:146`)
  takes an optional answerer; tests pass a fake, the server passes nothing and gets
  `_real_answerer` (`api.py:93`), a closure that opens a database connection per call.
  `RetrievalDeps` (`retrieve.py:44`) is the same idea for retrieval: one frozen object
  carrying the embedder and the optional re-ranker and rewriter.
- `Literal`: `Answer.status` (`answer.py:86`) can only be one of three strings, and the type
  checker and the editor know which. `_fixed_answer` (`answer.py:127`) narrows it to two.
- A middleware function: `log_request` (`api.py:104`) logs the path and timing, never the body.

## Five small changes to try

1. Send fewer passages to the model. Set `context_passages: int = 5` (`config.py:30`).
   Test: `test_defaults` in `tests/test_config.py` fails on `== 8`; change it to 5 and it passes.
2. A shorter question limit. Set `MAX_QUESTION_CHARS = 300` (`api.py:33`). Test:
   `test_question_of_exactly_the_limit_is_accepted` in `tests/test_api.py` fails on its
   `== 500` line, while `test_invalid_question_is_422_and_answerer_not_called` follows the constant.
3. Break ties the other way in `rrf` (`fuse.py:30`): make the sort key
   `(-scores[chunk_id], -chunk_id)`. Test:
   `test_equal_scores_order_by_chunk_id` in `tests/test_fuse.py` fails.
4. Add a `vector+rerank` mode: put it in `MODES` (`retrieve.py:23`). Test:
   `test_every_documented_mode_is_accepted` in `tests/test_retrieve.py` loops over `MODES` and
   still passes. That shows only that the name is accepted, because a mode is just its
   stage names joined by `+`. It needs `make up`.
5. Return the model name from the API: add `"model": answer.model` to the dict in
   `answer_to_response` (`api.py:65`). Test: `test_unanswered_status_has_no_passages` in
   `tests/test_api.py` compares the whole body, so it fails; add the key to its expected dict.

## Commands

`make serve` (page at http://127.0.0.1:8000), `make ask q="..."` (add `ARGS=--json`),
`make eval-retrieval` (`SET=evals/seen.yaml` for the other set), `make test`, `make lint`.
`make serve`, `make ask` and `make eval-retrieval` call the API and cost money. The page has
no login, so it listens on this machine only.
