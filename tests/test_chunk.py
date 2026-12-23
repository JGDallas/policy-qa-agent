import pytest

from policyqa.ingest.chunk import (
    MAX_CHARS,
    MIN_CHARS,
    chunk_blocks,
    repeated_titles,
    split_long_text,
)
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


def test_a_sentence_longer_than_a_passage_is_cut_between_two_words():
    """The dose in "Amoxicillin 250 mg" was cut in two, and a search found neither half."""
    sentence = " ".join(f"word{number}" for number in range(1000))
    chunks = chunk_blocks([body(sentence)], "Doses")
    assert all(len(chunk.text) <= MAX_CHARS for chunk in chunks)
    assert " ".join(chunk.text for chunk in chunks) == sentence


@pytest.mark.parametrize("limit", [97, 98, 99, 100, 101])
def test_a_long_sentence_is_never_cut_too_late(limit):
    sentence = " ".join(["ninechars"] * 40)
    parts = split_long_text(sentence, limit)
    assert max(map(len, parts)) <= limit
    assert " ".join(parts) == sentence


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


def paths_and_texts(blocks: list[Block]) -> list[tuple[str, str]]:
    return [(chunk.section_path, chunk.text) for chunk in chunk_blocks(blocks, TITLE)]


def test_a_heading_with_nothing_under_it_is_text_of_the_section_around_it():
    """It may be a rule that only looks like a heading. In no passage, no search could find it."""
    blocks = [
        heading("2 Medicines", 1),
        body("Lock them up."),
        heading("2.1 Never leave the keys", 2),
        heading("2.2 Count at every shift", 2),
        heading("3 Records", 1),
        body("Keep them."),
        heading("4 Ask the pharmacist", 1),
    ]
    assert paths_and_texts(blocks) == [
        ("2 Medicines", "Lock them up.\n\n2.1 Never leave the keys\n\n2.2 Count at every shift"),
        ("3 Records", "Keep them."),
        (TITLE, "4 Ask the pharmacist"),
    ]


def test_a_step_that_several_procedures_share_is_in_the_passage_of_each():
    """Otherwise the answer about needle sticks would leave out that the nurse must be told."""
    tell = heading("Tell the charge nurse", 2)
    blocks = [
        *(heading("Falls", 1), heading("Do not move the patient", 2), tell),
        *(heading("Needle sticks", 1), heading("Wash the wound", 2), tell),
        *(heading("Fainting", 1), heading("Move the patient", 2), tell, body("Call 555-0100.")),
    ]
    assert paths_and_texts(blocks) == [
        ("Falls", "Do not move the patient\n\nTell the charge nurse"),
        ("Needle sticks", "Wash the wound\n\nTell the charge nurse"),
        ("Fainting", "Move the patient"),
        ("Fainting > Tell the charge nurse", "Call 555-0100."),
    ]


def test_a_heading_with_nothing_under_it_is_kept_when_its_section_only_has_the_same_words():
    blocks = [
        heading("Falls", 1),
        body("Do not move the patient."),
        heading("Move the patient", 2),
    ]
    assert paths_and_texts(blocks) == [("Falls", "Do not move the patient.\n\nMove the patient")]


def test_a_passage_of_such_headings_has_a_page():
    blocks = [Block("2.1 Keep the door locked", 3, 2), Block("2.2 Count the drugs", 3, 2)]
    assert [chunk.page for chunk in chunk_blocks(blocks, TITLE)] == [3]


def test_a_heading_that_is_printed_twice_with_nothing_under_it_is_kept_once():
    """The second time it is in capitals, as titles often are after a contents list."""
    never = heading("NEVER RECAP NEEDLES", 1)
    blocks = [body("Never recap needles"), heading("SHARPS", 1), body("Use the box."), never]
    assert paths_and_texts(blocks) == [(TITLE, "Never recap needles"), ("SHARPS", "Use the box.")]


def test_two_sections_in_a_row_with_the_same_title_stay_apart():
    blocks = [heading("Subject:", 1), body("Leave."), heading("Subject:", 1), body("Pay.")]
    assert paths_and_texts(blocks) == [("Subject:", "Leave."), ("Subject:", "Pay.")]


def test_a_numbered_section_is_never_filed_under_another_number():
    """ "1 Medical Care" is a code in a list; 10.8.3 comes after it but is not part of it."""
    blocks = [
        heading("10 Billing", 1),
        heading("10.8 Codes", 2),
        body("Use these."),
        heading("10.9.1 Units", 3),
        body("Count them."),
        heading("1 Medical Care", 1),
        body("2 Surgery"),
        heading("10.8.3 Suppliers", 3),
        body("Shops."),
    ]
    assert [path for path, _ in paths_and_texts(blocks)] == [
        "10 Billing > 10.8 Codes",
        "10 Billing > 10.9.1 Units",
        "1 Medical Care",
        "10.8.3 Suppliers",
    ]


def test_a_part_of_another_section_is_not_filed_under_one_numbered_3_0():
    blocks = [heading("3.0 Records", 1), body("Kept."), heading("4.1 Paper", 2), body("Blue.")]
    assert paths_and_texts(blocks) == [("3.0 Records", "Kept."), ("4.1 Paper", "Blue.")]


def test_a_numbered_section_stays_under_a_heading_that_has_no_section_number():
    """On a web page the tags give the levels, and "5 Moments" counts something."""
    blocks = [
        heading("Part A", 1),
        heading("4.1 Reporting", 2),
        body("Call."),
        heading("5 Moments for Hand Hygiene", 1),
        heading("1 Before Touching a Patient", 2),
        body("Wash."),
    ]
    assert [path for path, _ in paths_and_texts(blocks)] == [
        "Part A > 4.1 Reporting",
        "5 Moments for Hand Hygiene > 1 Before Touching a Patient",
    ]


def test_titles_that_come_again_in_another_place_are_found():
    """A long section makes several passages and is still one place."""
    long = body("a" * 1500)
    blocks = [heading("Records", 1), long, long, heading("Medical Records", 1), long]
    assert repeated_titles(chunk_blocks(blocks, TITLE)) == []
    assert repeated_titles(chunk_blocks([*blocks, *blocks[:2]], TITLE)) == ["Records"]


def test_text_without_a_section_does_not_count_as_a_repeated_section():
    """It is filed under the title of the document, wherever it stands."""
    untitled = [heading("", 0), body("Ask the desk.")]
    blocks = [body("Welcome."), heading("Fees", 1), body("None."), *untitled]
    assert paths_and_texts(blocks)[::2] == [(TITLE, "Welcome."), (TITLE, "Ask the desk.")]
    assert repeated_titles(chunk_blocks(blocks, TITLE)) == []


def test_a_section_without_the_name_of_its_policy_is_found_next_to_one_that_has_it():
    records = [heading("1 Records", 1), body("Two years.")]
    named = [heading("SPILLS", 0), *records, heading("LOST KEYS", 0), *records]
    assert repeated_titles(chunk_blocks(named, TITLE)) == []
    assert repeated_titles(chunk_blocks([*named, heading("", 0), *records], TITLE)) == ["1 Records"]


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
