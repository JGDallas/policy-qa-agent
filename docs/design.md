# Design: policy Q&A agent

Approved by the owner on 2026-12-18. Tracked as epic 132 (`ts-clinic-policy-qa-agent`) in the
personal ECS; decisions TS-DEC-068 to TS-DEC-071.

## Intent

Clinic staff ask a plain-English question and get an answer with citations to the exact policy
document and section, or a clear "I can't find that in the policies" when the documents don't
cover it. The project is a portfolio piece for applied AI / forward deployed engineering work
and the basis of a fixed-price offer to a clinic. A second project will deploy this service on
Kubernetes, so it is containerized, configured by environment variables, logs structured JSON,
and will run its evals from one command.

Changed 2026-12-18: the agent writes all the code and the owner learns from it afterwards
(the first version of this note had the owner writing the core Python himself). So the code
favours clarity, each week ends with a reading guide in `docs/walkthrough-week-N.md`, and each
week has an implementation plan in `docs/superpowers/plans/`.

## Goals

- Answers come strictly from retrieved passages, each with a document and section citation.
- A correct refusal when the corpus does not answer the question.
- Measured: answer accuracy, citation correctness, correct-refusal rate, on 40-50 questions.
- Audit log of every question, answer and source; role-based access; a one-page note on
  handling protected health information in a real deployment; a recorded demo.

## Non-goals

- No patient data or protected health information anywhere, including tests and fixtures.
- No Kubernetes, telemetry dashboards, rate limits or spending caps here (second project).
- No agent framework.

## Anti-goals

- An answer that sounds right with a citation that does not support it.
- Scores in the README that cannot be reproduced with one command.

## Constraints

- Python service, Postgres with pgvector, Claude through the Anthropic API, a simple chat page.
- About 10 owner hours a week for four weeks.
- Fetched documents are never committed: the repository holds URLs, not copies.

## Approaches considered

1. **Retrieve, then answer in one model call (chosen).** The service searches, passes the top
   passages to Claude as citable search results, and Claude answers or refuses. Deterministic,
   easy to evaluate, small enough for the owner to write.
2. **Tool loop** where Claude decides when to search. Harder to evaluate and debug; a possible
   later upgrade once evals exist.
3. **A framework** (LangChain, LlamaIndex). Fastest to a demo, but hides the logic the owner
   wants to learn.

## Decisions

| Topic | Decision | Who |
| --- | --- | --- |
| Corpus | Federal documents (CMS manuals, HHS HIPAA guidance) plus real published hospital policies, fetched from `corpus/manifest.yaml` | Owner (TS-DEC-069) |
| Embeddings | A small open model inside the container; no second vendor | Owner (TS-DEC-070) |
| Embedding model | `BAAI/bge-small-en-v1.5` (384 dimensions) through `fastembed`, added at the embed task | Agent's call |
| Retrieval | Changed 2026-12-18 after the week-1 hand check (4 of 8): week 2 measures six combinations of vector search, keyword search, question rewriting and re-ranking on 20 fresh labelled questions and ships the simplest one within one question of the best. Result 2026-12-19: `vector+rewrite` (vector search with the question and with a reworded question, fused), 17 of 20 fresh questions in the top 8 against 15 for vector search alone; target was 16. Rule and numbers: week-2 plan, `docs/week-2-notes.md`. Re-measured in week 3 (2026-12-20, commit `061a68d`, 72 documents, 5 runs): the rule gives `vector+rewrite` again. hit@8 on fresh 18, 17, 17, 18, 18 of 20 and on the grown set 9 of 10 every run, against 16 of 20 and 8 of 10 for plain vector search. Candidates per search stay 50: 200 gave a median of 17 either way (measured separately, 2026-12-20, commit `ba53941`, 30 documents, 5 runs, not at 72). Numbers: `docs/week-3-notes.md`; ECS TS-DEC-077. Changed 2026-12-22: fusion constant 10 instead of 60 and 12 passages sent instead of 8, because fusion dropped passages only one wording found; the next passage of the same section is sent with each of them, because long sections are split and the answer can sit in the second part; `docs/week-5-notes.md` | Agent's call |
| Refusal | An answer with no citation is shown as "I can't find that in the policies." Never a similarity cutoff. Week 2 hand check (one run, judged by the agent): this did not catch a partial answer, where one cited sentence sits beside "the passages do not say" (3 of 28 answerable, 1 of 7 unanswerable). Week 3 measured it (see the partial-answers row). Final eval, 2026-12-21, commit `061a68d`, 72 documents, 3 runs, graded by a model: 30 of 30 unanswerable question-runs refused; 10 of 114 answerable question-runs refused (s01 and f11 in every run); 1 wrong, 3 partial | Agent's call |
| Claude model | `claude-opus-5-6` for the answer (changed 2026-12-22 from `claude-opus-5-5`: level accuracy, shorter answers; README "Answer model change") and `claude-opus-5-5` for the question rewrite, set by `ANSWER_MODEL` and `REWRITE_MODEL`; passages sent as `search_result` blocks with citations enabled. Judge for the eval: `claude-opus-5-5` (`JUDGE_MODEL`), which was the same model as the answerer until 2026-12-22; the grader is still a model, not a person, and a limitation | Agent's call |
| Partial answers | Handled by a prompt change, not a third status: a reply that does not state the answer to the question asked becomes the not-found sentence alone (ECS TS-DEC-076). A third status was built and measured first (2026-12-20, commit `0b4e1e8`, 30 documents, one run) and dropped by the rule fixed before measuring: it flagged 4 of 26 correct answers, the limit was 2. The prompt change (commit `eba9350`, same date, 30 documents, one run) kept correct at 26 of 28 (24 at baseline, `586df31`) and cut judge-partial rows from 4 to 1 | Agent's call |
| Rewrite model | Stays `claude-opus-5-5`. 2026-12-20, commit `061a68d`, 72 documents, 5 runs: summed hit@8 over three files (of 38) had median 34 for Opus, Sonnet and Haiku, and minimum 33, 32 and 31. The rule needed a minimum no lower than Opus's, so neither cheaper model was a candidate. Rewrite cost for 190 calls: $0.83, $0.32, $0.011 (ECS TS-DEC-077) | Agent's call |
| Withdrawn documents | A manifest entry may carry `withdrawn: "<date>: reason"`: it is not fetched, is not a failure, and is loaded from its local copy in `data/` (warning if missing). Used for `uci-dress-code`, whose publisher took it down. A fresh clone therefore builds 71 of 72 documents and s03's label does not resolve there (ECS tech debt 324) | Agent's call |
| Dropped from the corpus | `mshs-social-media`: its text carries a named staff member's email and mobile number | Agent's call |
| Service exposure | Changed 2026-12-21 (week 4): `/api/ask` now needs an access token, but each question still spends API credit and the service has no TLS, rate limit or spending cap, so compose publishes the service (`127.0.0.1:8000`) and the database (`127.0.0.1:5433`, narrowed from all interfaces after a review found it, commit `cfc025a`) on this machine only. Exposing it further is the owner's, after the PHI note's checklist (`docs/phi-design-note.md`) | Agent's call; exposure is the owner's |
| Tooling | uv, psycopg with plain SQL (no ORM), pytest, ruff; FastAPI added in week 2 | Agent's call |
| Migrations | Idempotent SQL files applied by `make migrate`; a migration tool only if the schema grows | Agent's call |
| Access roles | Built in week 4 (2026-12-21, ECS tasks 184 and 185, commits `1791512` to `20c7251`). Each manifest entry has an `audience` of `all`, `clinical` or `management`; 11 of 72 documents are not `all` (6 management, 5 clinical). Three roles: `front_desk` reads `all`, `clinical` reads `all` and `clinical`, `manager` reads all three. The filter is in the SQL of both searches, so every retrieval mode inherits it. A person asks with a bearer token; only its sha256 hash is stored (`ACCESS_TOKENS`), compared with `hmac.compare_digest`, and a bad token gets 401 before the body is read. Measured 2026-12-21, commit `20c7251`, 72 documents, `vector+rewrite`, one run per role: front desk loses only g03 and g07 (hit@8 of the labelled questions). Sign-in through an identity provider is not built (second project). Numbers: `docs/week-4-notes.md` | Agent's call |
| Audit log | Built in week 4 (2026-12-21, ECS task 186, commit `22c4f39`). Table `audit_log` (migration `003_audit.sql`): one row per question from a signed-in user, with user, role, question, status, answer text, cited and sent passages, model, tokens, time and the error class for a failure. Fail closed: if the row cannot be written the user gets a 503 and no answer text. A refusal, a model error and an incomplete answer each leave a row. It is the one place question and answer text is stored; stdout logs never hold them or any token or hash. Retention `AUDIT_RETENTION_DAYS` (default 90), pruned only by `make audit-prune`. The PHI note is `docs/phi-design-note.md` (ECS task 187) | Agent's call |
| Chat page | One static HTML page served by the service, no Node build | Agent's call |
| Repository | Private until the demo runs end to end, then public; license chosen then | Owner |
| Website | Hidden demo 05 on touchstonedata.io until the demo runs | Owner (TS-DEC-071) |

## Data model (week 1)

`documents` holds one row per manifest entry (id, title, publisher, source URL, format,
audience, sha256, fetched_at). `chunks` holds passages (document, ordinal, section path,
section title, page, text, embedding). See `migrations/001_init.sql`. No vector index: search is exact (`migrations/004_exact_vector_search.sql`).

## Plan

| Week | Outcome |
| --- | --- |
| 1 | `make up`, `make ingest`, `make search q="..."` return passages with document and section, on about 30 documents |
| 2 | Retrieval measured and fixed; question to grounded answer with citations; chat page. Done 2026-12-20 |
| 3 | Corpus grows toward 50-100 (moved from week 2, owner's word 2026-12-18: "write the plan with your picks"); eval set and one-command eval run; scores in the README. The graded eval needs a category for the partial answer (status `answered` but the text says the passages do not cover the question), and label fixes where week 2 showed a label to be wrong. Done 2026-12-21: 72 documents, `make eval`, scores in the README (`docs/week-3-notes.md`) |
| 4 | Audit log, role-based access, protected-health-information design note, demo script, offer. Done 2026-12-21: roles and audiences, bearer tokens, audit log, PHI note, `docs/demo-script.md` (not recorded), offer draft in `touchstone-data` on a local branch (not pushed, price blank); regression eval 34 of 38 correct, one run, inside week 3's per-run range (`docs/week-4-notes.md`) |

### Week 1 tasks

1. Prune `corpus/candidates.yaml` to the first 30 documents in `corpus/manifest.yaml` (agent)
2. `ingest/fetch.py`: read manifest, download, checksum, skip unchanged (agent)
3. `ingest/chunk.py`: split on headings, keep the section path, cap size; tests first (agent)
4. `ingest/embed.py`: embed chunks and load them (agent)
5. `retrieval/search.py` and `make search` (agent)
6. Run 10 real questions by hand and note failures; these seed the eval set

## Left to the builder

Text extraction library for PDF and HTML, chunk size and overlap, the answer prompt, the
Claude model, and the eval grading method. Each is decided when its task starts, with a
measurement where one is possible.
