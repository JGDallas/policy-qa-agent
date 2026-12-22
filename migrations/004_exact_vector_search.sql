-- Search every chunk exactly instead of through the approximate hnsw index. Safe to run again.
-- Measured 2026-12-22 on 4,100 chunks, 68 eval questions: a freshly rebuilt index lost the best
-- match for 6 of them, exact search takes about 9 ms (docs/week-5-notes.md). Reconsider an index
-- when exact search is slow, and check it against exact results first.
drop index if exists chunks_embedding_idx;
