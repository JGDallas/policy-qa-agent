-- Week 2: keyword (full-text) search. Safe to run more than once.
-- A generated column keeps the search index in step with the text automatically: Postgres
-- recomputes `fts` whenever a chunk is inserted or changed. The section path is included so
-- a word that appears only in a heading still matches.
alter table chunks add column if not exists fts tsvector
    generated always as (to_tsvector('english', section_path || ' ' || text)) stored;

create index if not exists chunks_fts_idx on chunks using gin (fts);
