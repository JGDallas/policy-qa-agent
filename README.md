# Policy Q&A agent

Staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents
don't cover it. Public documents only: no patient data or protected health information.

**Status: week 1 of 4, in progress.** The skeleton runs (database, schema, configuration,
logging, image build). Ingestion, retrieval, the agent and the evals are not built yet.
Eval scores will appear here when they exist.

## Run

Needs Docker and [uv](https://docs.astral.sh/uv/).

```
cp .env.example .env
make up        # Postgres with pgvector, schema applied
make test
make lint
```

`make fetch`, `make ingest` and `make search q="..."` arrive during week 1.

## Layout

```
corpus/manifest.yaml     documents the agent may answer from (URLs; files are not committed)
migrations/              SQL schema, applied by `make migrate`
src/policyqa/config.py   settings from environment variables
src/policyqa/logs.py     JSON structured logs
src/policyqa/db.py       database connection
src/policyqa/ingest/     fetch, extract, chunk, embed
docs/design.md           the design and the plan
```

Configuration is environment variables only; see `.env.example`.
