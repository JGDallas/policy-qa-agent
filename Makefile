.PHONY: eval eval-misses up down migrate fetch ingest search test test-repeat lint fmt build eval-retrieval ask serve token audit audit-prune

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

search:    ## make search q="how long to report a breach" (ARGS="-k 10" or ARGS=--json)
	@uv run python -m policyqa.retrieval.search "$(q)" $(ARGS)

test:
	uv run pytest -q

# A test that fails only now and then passes a single run. Run this before committing.
N ?= 20
test-repeat:  ## run the whole suite N times and stop at the first failure (make test-repeat N=50)
	@for i in $$(seq 1 $(N)); do \
		uv run pytest -q -x > .test-repeat.log 2>&1 || { cat .test-repeat.log; echo "failed on run $$i of $(N)"; rm -f .test-repeat.log; exit 1; }; \
	done; rm -f .test-repeat.log; echo "$(N) runs, all passed"

ask:       ## make ask q="..." prints the question, its rewrite, then the answer (add ARGS=--json for one JSON line)
	@uv run python -m policyqa.answer "$(q)" --show-queries $(ARGS)

serve:     ## chat page and API on http://127.0.0.1:8000, reloading on code changes
	uv run uvicorn policyqa.api:create_app --factory --reload --port 8000

token:     ## make token USER=amira ROLE=front_desk|clinical|manager: a new access token and its entry
	@test "$(origin USER)" = "command line" || { echo "give the user on the command line: make token USER=amira ROLE=front_desk" >&2; exit 1; }
	uv run python -m policyqa.access --user "$(USER)" --role "$(ROLE)"

audit:     ## the newest audit rows (make audit ARGS="--limit 50")
	uv run python -m policyqa.audit show $(ARGS)

audit-prune:  ## delete audit rows older than AUDIT_RETENTION_DAYS
	uv run python -m policyqa.audit prune

SET ?= evals/fresh.yaml
eval-retrieval:  ## measure the retrieval modes (make eval-retrieval SET=evals/seen.yaml ARGS="--runs 5 --mode vector+rewrite")
	uv run python -m policyqa.evals.retrieval --set $(SET) $(ARGS)

RUNS ?= 1
eval:  ## graded eval of the answers (make eval RUNS=3; ARGS="--set evals/seen.yaml --limit 5"); calls the API
	uv run python -m policyqa.evals.answers --runs $(RUNS) $(ARGS)

eval-misses:  ## explain missed questions (make eval-misses SET=evals/seen.yaml ARGS="--id s01 --rewrite")
	uv run python -m policyqa.evals.misses --set $(SET) $(ARGS)

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

build:     ## build the service image
	docker compose build app
