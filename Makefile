.PHONY: up down migrate fetch ingest search test lint fmt build

up:        ## start Postgres and apply the schema
	docker compose up -d --wait db
	$(MAKE) migrate

down:      ## stop Postgres (data is kept; add -v to drop it)
	docker compose down

migrate:   ## apply migrations/*.sql in name order
	@for f in migrations/*.sql; do \
		echo "applying $$f"; \
		docker compose exec -T db psql -q -v ON_ERROR_STOP=1 -U policyqa -d policyqa < $$f || exit 1; \
	done

fetch:     ## download the documents listed in corpus/manifest.yaml
	uv run python -m policyqa.ingest.fetch

ingest:    ## fetch, then chunk, embed and load (add ARGS=--skip-fetch to reuse data/)
	uv run python -m policyqa.ingest $(ARGS)

search:    ## make search q="how long to report a breach"
	uv run python -m policyqa.retrieval.search "$(q)"

test:
	uv run pytest -q

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

build:     ## build the service image
	docker compose build app
