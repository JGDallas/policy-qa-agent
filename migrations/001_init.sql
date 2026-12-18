-- Week 1 schema. Safe to run more than once.
create extension if not exists vector;

create table if not exists documents (
    id          text primary key,            -- the id from corpus/manifest.yaml
    title       text not null,
    publisher   text not null,
    source_url  text not null,
    format      text not null,               -- pdf | html
    audience    text not null default 'all', -- week 4: role-based access filters on this
    sha256      text not null,               -- of the fetched file; changes mean re-ingest
    fetched_at  timestamptz not null
);

create table if not exists chunks (
    id            bigint generated always as identity primary key,
    document_id   text not null references documents (id) on delete cascade,
    ordinal       integer not null,          -- position within the document
    section_path  text not null,             -- e.g. "Chapter 15 > 60.1 > B"
    section_title text,
    page          integer,                   -- PDFs only
    text          text not null,
    embedding     vector(384),               -- width must match EMBEDDING_DIM
    unique (document_id, ordinal)
);

create index if not exists chunks_embedding_idx
    on chunks using hnsw (embedding vector_cosine_ops);
