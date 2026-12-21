-- Every question asked, who asked it and what they were shown. Safe to run again.
create table if not exists audit_log (
    id bigserial primary key,
    asked_at timestamptz not null default now(),
    user_id text not null,
    role text not null,
    question text not null,
    status text not null check (status in ('answered', 'not_found', 'declined', 'error')),
    answer_text text,
    cited jsonb not null default '[]',
    sent_chunk_ids bigint[] not null default '{}',
    answer_model text,
    input_tokens int,
    output_tokens int,
    error text,
    ms int not null
);
create index if not exists audit_log_asked_at_idx on audit_log (asked_at);
