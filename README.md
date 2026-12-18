# Policy Q&A agent

Staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents
don't cover it. Public documents only: no patient data or protected health information.

**Status: week 1 of 4 done (ingestion and retrieval).** Thirty public documents are fetched,
split into passages that keep their section path, embedded with a local model and searchable.
The agent that writes answers, the chat page and the evals are not built yet, and there are
no eval scores. What exists is a 10-question hand check of retrieval (below), which is not an
evaluation.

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

## Layout

```
corpus/manifest.yaml     documents the agent may answer from (URLs; files are not committed)
migrations/              SQL schema, applied by `make migrate`
src/policyqa/config.py   settings from environment variables
src/policyqa/logs.py     JSON structured logs
src/policyqa/db.py       database connection
src/policyqa/ingest/     fetch, extract, chunk, embed, load, pipeline
src/policyqa/retrieval/  search
docs/walkthrough-week-1.md  reading guide for the code
docs/design.md           the design and the plan
```

Configuration is environment variables only; see `.env.example`.
