# Policy Q&A agent

Staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents
don't cover it. Public documents only: no patient data or protected health information.

**Status: week 2 of 4 done (retrieval measured, answers with citations, chat page).** Thirty
public documents are fetched, split into passages that keep their section path, embedded with
a local model and searchable. A question now gets an answer from Claude with citations to the
passages it used, or "I can't find that in the policies." The graded eval, corpus growth,
audit log and access roles are not built yet. The only answer scores below come from a hand
check, not an eval.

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
make ask q="Can a family member stay after visiting hours?"   # add ARGS=--json for one JSON line
make eval-retrieval             # six retrieval modes on evals/fresh.yaml
make eval-retrieval SET=evals/seen.yaml
```

Each question spends API credit: two model calls (the rewrite, then the answer), about 4
cents, computed from logged tokens (`docs/week-2-notes.md`, "Cost and time"). `make eval-retrieval` also makes
one rewrite call per answerable question. The chat page and `/api/ask` have no login, so
`make serve` and the compose file listen on 127.0.0.1 only. Do not expose the port.

Other commands: `make fetch` (download only), `make ingest ARGS=--skip-fetch` (reuse `data/`),
`make fmt`, `make build` (service image). `make search` prints the top 5 passages with
document, section, page and URL; the script accepts `-k N` and `--json`. Running `make ingest`
twice is safe: unchanged documents are logged `current` and skipped.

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
system, one run, not an eval. Week 3 replaces it with a graded eval.

- 28 answerable: 24 answered correctly, 0 answered wrongly, 1 refused when answerable, and 3
  with status `answered` whose text says the passages do not cover the question. Those 3 are
  not counted as correct.
- 7 unanswerable: 6 refused, 1 status `answered` (its text says the passages give no
  temperature and states none).
- Cost and time: about 4 cents and a median of 8.1 s per question, computed from logged
  tokens at the published price, not from a bill.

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
src/policyqa/api.py      FastAPI service; src/policyqa/static/ is the chat page
src/policyqa/evals/      retrieval bake-off
evals/                   labelled question sets
docs/walkthrough-week-1.md, docs/walkthrough-week-2.md  reading guides for the code
docs/design.md           the design and the plan
```

Configuration is environment variables only; see `.env.example`.
