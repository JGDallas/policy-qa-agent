from policyqa.ingest.chunk import MAX_CHARS, MIN_CHARS, chunk_blocks
from policyqa.ingest.extract import Block

TITLE = "Example Policy"


def heading(text: str, level: int) -> Block:
    return Block(text, None, level)


def body(text: str, page: int | None = None) -> Block:
    return Block(text, page, None)


def test_section_path_nests_and_unnests():
    blocks = [
        heading("A", 1),
        body("a" * 300),
        heading("A.1", 2),
        body("b" * 300),
        heading("B", 1),
        body("c" * 300),
    ]
    paths = [chunk.section_path for chunk in chunk_blocks(blocks, TITLE)]
    assert paths == ["A", "A > A.1", "B"]


def test_text_before_first_heading_gets_doc_title():
    chunks = chunk_blocks([body("x" * 300), heading("A", 1), body("y" * 300)], TITLE)
    assert chunks[0].section_path == TITLE
    assert chunks[0].section_title is None
    assert chunks[1].section_title == "A"


def test_no_headings_gives_doc_title_everywhere():
    chunks = chunk_blocks([body("word " * 600)], TITLE)
    assert len(chunks) > 1
    assert all(chunk.section_path == TITLE for chunk in chunks)


def test_no_chunk_exceeds_max_chars_even_without_sentence_breaks():
    chunks = chunk_blocks([body("x" * 5000)], TITLE)
    assert all(len(chunk.text) <= MAX_CHARS for chunk in chunks)
    assert sum(len(chunk.text) for chunk in chunks) == 5000


def test_long_paragraph_splits_at_sentence_ends():
    sentence = "This is a sentence of moderate length that ends cleanly. "
    chunks = chunk_blocks([body(sentence * 60)], TITLE)
    assert len(chunks) > 1
    assert all(chunk.text.endswith(".") for chunk in chunks)
    assert all(len(chunk.text) <= MAX_CHARS for chunk in chunks)


def test_short_tail_merges_into_previous_chunk():
    first = "a" * (MAX_CHARS - 100)
    tail = "b" * 50
    chunks = chunk_blocks([heading("A", 1), body(first), body(tail)], TITLE)
    assert len(chunks) == 1
    assert chunks[0].text.endswith(tail)


def test_short_tail_stays_separate_when_merge_would_not_fit():
    first = "a" * (MAX_CHARS - 10)
    tail = "b" * (MIN_CHARS - 50)
    chunks = chunk_blocks([heading("A", 1), body(first), body(tail)], TITLE)
    assert len(chunks) == 2


def test_tail_never_merges_across_sections():
    blocks = [heading("A", 1), body("a" * 300), heading("B", 1), body("b" * 20)]
    chunks = chunk_blocks(blocks, TITLE)
    assert [chunk.section_path for chunk in chunks] == ["A", "B"]


def test_heading_without_body_makes_no_chunk():
    chunks = chunk_blocks([heading("A", 1), heading("B", 1), body("t" * 300)], TITLE)
    assert [chunk.section_path for chunk in chunks] == ["B"]


def test_ordinals_run_from_zero_and_page_is_first_blocks_page():
    blocks = [body("a" * 1000, page=3), body("b" * 1000, page=4)]
    chunks = chunk_blocks(blocks, TITLE)
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert chunks[0].page == 3
    assert chunks[1].page == 4


def test_headings_are_not_repeated_in_text():
    chunks = chunk_blocks([heading("Scope", 1), body("t" * 300)], TITLE)
    assert "Scope" not in chunks[0].text


def test_empty_input_gives_no_chunks():
    assert chunk_blocks([], TITLE) == []
