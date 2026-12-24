"""Titles such as "Purpose", without a number or capitals, are known only by their look."""

from pathlib import Path

import pytest
from test_pdf_file import Page, Text, pdf_file

from policyqa.ingest.chunk import chunk_blocks
from policyqa.ingest.extract import extract


def page(text: str) -> Page:
    """A page with these lines. "15# Purpose" has letters of 15 points, the text has 11. Stars stand
    around what is bold, and a blank line leaves some space.
    """
    place, lines = 90.0, {}
    for line in text.strip().splitlines():
        size, _, words = line.rpartition("# ")
        font = "Helvetica-Bold" if words.startswith("**") else "Helvetica"
        place += 1.25 * int(size or 11)
        if words:
            lines[round(place)] = Text(words.strip("*"), int(size or 11), font)
    return lines


def passages(folder: Path, *pages: str) -> list[tuple[str, str]]:
    """Section and text of each passage."""
    blocks = extract(pdf_file(folder / "policy.pdf", *map(page, pages)), "pdf")
    return [(chunk.section_path, chunk.text) for chunk in chunk_blocks(blocks, "File name")]


def sections(folder: Path, *pages: str) -> list[str]:
    return [section for section, _ in passages(folder, *pages)]


POLICY = """
20# Hand Hygiene

15# Purpose
To keep our patients safe from what we carry from one room to the next.
This is for everybody who works here, also for those who only come in once.

15# Procedure
1. Wash your hands
2. Dry them

15# Records
The log hangs next to the door. The manager looks at it on Fridays.
When it is full, it goes to the office, where we keep it for two years.
"""
TEXTS = [text.partition("\n")[2].replace("\n", " ").strip() for text in POLICY.split("15# ")]


@pytest.mark.parametrize(
    "looks",
    [{}, {"15# ": "**"}, {"15# ": "**", "20# ": "**"}],
    ids=["larger", "bold", "bold like the name"],
)
def test_titles_are_known_by_their_look(tmp_path, looks):
    policy = POLICY
    for larger, bold in looks.items():
        policy = "\n".join(
            f"{bold}{line.removeprefix(larger)}{bold}" if line.startswith(larger) else line
            for line in policy.splitlines()
        )
    assert passages(tmp_path, policy) == [
        ("File name", "Hand Hygiene"),
        ("Purpose", TEXTS[1]),
        ("Procedure", "1. Wash your hands 2. Dry them"),
        ("Records", TEXTS[3]),
    ]


def test_a_larger_title_stands_above_a_smaller_one(tmp_path):
    parts = (
        "13# At the desk\nUse the gel.\n\n12# **At night**\nUse the sink.\n\n13# In a room\n1. Wash"
    )
    assert sections(tmp_path, POLICY.replace("1. Wash", parts)) == [
        *("File name", "Purpose"),
        "Procedure > At the desk",
        "Procedure > At the desk > At night",
        "Procedure > In a room",
        "Records",
    ]


def test_titles_of_one_level_may_differ_by_a_point(tmp_path):
    policy = POLICY.replace("15# Procedure", "14# Procedure")
    assert sections(tmp_path, policy) == ["File name", "Purpose", "Procedure", "Records"]


def test_each_policy_of_a_file_has_its_own_sections(tmp_path):
    falls = "20# Falls\n\n15# Purpose\nTo help at once.\n\n15# Records\nIn the chart."
    assert passages(tmp_path, POLICY, falls)[-3:] == [
        ("Hand Hygiene > Records", TEXTS[3]),
        ("Falls > Purpose", "To help at once."),
        ("Falls > Records", "In the chart."),
    ]


def test_the_name_of_a_handbook_may_stand_above_its_contents(tmp_path):
    contents = "20# Staff Handbook\n\n20# Contents\nPurpose\nProcedure\nRecords"
    policy = POLICY.replace("20# Hand Hygiene", contents)
    assert sections(tmp_path, policy) == ["File name", "Purpose", "Procedure", "Records"]


def test_a_title_may_have_two_lines(tmp_path):
    policy = POLICY.replace("15# Records", "15# Records of Patients and\n15# Visitors Who Fall")
    policy = policy.replace("15# Purpose", "15# Purpose of Washing\n15# Hands")
    assert sections(tmp_path, policy) == [
        *("File name", "Purpose of Washing Hands", "Procedure"),
        "Records of Patients and Visitors Who Fall",
    ]


@pytest.mark.parametrize(
    "line",
    [
        "**Never put a cap back on a needle.**",
        "**Never put a cap back on a needle, and do not leave one on a table or in**\n**a coat.**",
        "**Never put a cap back on a needle, and do not leave one on a table or in**\na coat.",
        "**This is what to do before you see the next patient:**",
        "**1. Take off your rings**",
        "**(a) Take off your rings**",
        "**2.5 mL for a child**",
        "**Step\tAction\tWho**\n1\tWash\tNurse",
    ],
    ids=[
        *("a sentence", "a long sentence", "half a sentence", "a lead-in", "a step"),
        *("a part of a step", "a dose", "a table"),
    ],
)
def test_other_bold_lines_are_text(tmp_path, line):
    policy = POLICY.replace("1. Wash", f"{line}\nThis is new.\n1. Wash")
    assert sections(tmp_path, policy) == ["File name", "Purpose", "Procedure", "Records"]


def test_a_title_may_stand_right_above_the_head_of_a_table(tmp_path):
    table = "**Supplies**\n**Item\tPlace**\nSoap\tAt the sink\n\n15# Records"
    assert sections(tmp_path, POLICY.replace("15# Records", table)) == [
        *("File name", "Purpose", "Procedure", "Procedure > Supplies", "Records")
    ]


@pytest.mark.parametrize("title", ["Section 2 - Procedure", "Policy 2: Procedure", "Procedure:"])
def test_a_title_may_have_another_form_than_the_rest(tmp_path, title):
    policy = POLICY.replace("Procedure", title)
    assert sections(tmp_path, policy) == ["File name", "Purpose", title, "Records"]


def test_parts_may_have_a_number_if_the_titles_have_none(tmp_path):
    parts = "**2.1 Weekdays**\nUse the sink.\n\n**2.2 Weekends**\n1. Wash"
    assert sections(tmp_path, POLICY.replace("1. Wash", parts)) == [
        *("File name", "Purpose", "Procedure > 2.1 Weekdays", "Procedure > 2.2 Weekends"),
        "Records",
    ]


@pytest.mark.parametrize("line", ["2 State rule 25.4", "NOTE FOR NEW STAFF"])
def test_a_line_that_looks_like_the_text_is_text(tmp_path, line):
    """It has the form of a title, but the titles of this file stand out."""
    policy = f"{POLICY}{line}\nAsk the manager for a copy."
    assert passages(tmp_path, policy)[3:] == [
        ("Records", f"{TEXTS[3]}\n\n{line}\n\nAsk the manager for a copy.")
    ]


@pytest.mark.parametrize(
    "titles",
    [
        ("15# 1 Purpose", "15# 2 Procedure", "15# 3 Records"),
        ("15# 1. Purpose", "15# 2. Procedure", "15# 3. Records"),
        ("15# PURPOSE", "15# PROCEDURE", "15# RECORDS"),
        ("15# I. PURPOSE", "15# II. PROCEDURE", "15# III. RECORDS"),
        ("15# Purpose:", "15# Procedure:", "15# Records:"),
        ("1 Purpose", "2 Procedure", "3 Records"),
        ("PURPOSE", "PROCEDURE", "RECORDS"),
        ("(A) Purpose", "(B) Procedure", "(C) Records"),
    ],
    ids=[
        *("numbers", "dots", "capitals", "roman", "colons"),
        *("plain numbers", "plain capitals", "plain letters"),
    ],
)
def test_other_titles_are_enough(tmp_path, titles):
    """In a file with titles of another kind, a line such as these may be a warning, or belong to
    the box at the top or the bottom of a policy.
    """
    box = "**Policy Number 12**\n**Effective date**\nMay 1, 2026\n**Owner**\nThe manager\n"
    policy = POLICY.replace("1. Wash", "**Take off your rings**\nPut them away.\n1. Wash")
    policy = policy.replace("20# Hand Hygiene\n", f"20# Hand Hygiene\n{box}")
    for plain, title in zip(("15# Purpose", "15# Procedure", "15# Records"), titles, strict=True):
        policy = policy.replace(plain, title)
    if not titles[0].startswith("15# "):
        policy = f"{policy}**Approved by**\nThe doctor\n**Next review**\nMay 1, 2028"
    assert sections(tmp_path, policy) == [
        *("File name", *(title.removeprefix("15# ") for title in titles))
    ]


def test_titles_that_the_contents_name_are_enough(tmp_path):
    contents = "Purpose ........ 2\nProcedure ........ 2\nRecords ........ 2"
    policy = POLICY.replace("1. Wash", "**Take off your**\n**rings**\nPut them away.\n1. Wash")
    assert passages(tmp_path, contents, policy) == [
        ("File name", "Hand Hygiene"),
        ("Purpose", TEXTS[1]),
        ("Procedure", "Take off your rings Put them away. 1. Wash your hands 2. Dry them"),
        ("Records", TEXTS[3]),
    ]


def test_two_lines_that_stand_out_are_no_titles(tmp_path):
    policy = f"20# Hand Hygiene\n{TEXTS[1]}\n\n**Take off your rings**\nPut them away."
    assert sections(tmp_path, policy) == ["File name"]


def with_header(text: str, size: int = 14, font: str = "Helvetica-Bold") -> Page:
    """The same page below the name of the clinic, which every page has at the top."""
    return {40: Text("Riverside Family Clinic", size, font), **page(text)}


def sections_of(folder: Path, *pages: Page) -> list[str]:
    blocks = extract(pdf_file(folder / "policy.pdf", *pages), "pdf")
    return [chunk.section_path for chunk in chunk_blocks(blocks, "File name")]


THREE_PAGES = [
    "PURPOSE\nTo keep our patients safe from what we carry from one room to the next.",
    "PROCEDURE\nStaff wash their hands before each patient and after each patient.",
    "RECORDS\nThe log hangs next to the door. The manager looks at it on Fridays.",
]


def test_the_header_of_every_page_is_no_title(tmp_path):
    pages = [with_header(text) for text in THREE_PAGES]
    assert sections_of(tmp_path, *pages) == ["PURPOSE", "PROCEDURE", "RECORDS"]


def test_numbered_titles_may_start_on_the_second_page_below_a_header(tmp_path):
    pages = [
        "Please read this policy once a year and ask the manager if you have a question.",
        "**1. Purpose**\nTo keep our patients safe from what we carry around.\n\n"
        "**2. Records**\nThe log hangs next to the door and the manager looks at it.",
        "Staff keep the log for two years and then throw it away.",
    ]
    found = sections_of(tmp_path, *(with_header(text, size=11) for text in pages))
    assert found[-2:] == ["1. Purpose", "2. Records"]


def test_numbered_titles_may_follow_the_contents(tmp_path):
    text = """
14# **Hand Hygiene**

This policy is for all staff. Read it once a year and ask if you have a question.

**Contents**
1. Purpose
2. Procedure
3. Gloves

**1. Purpose**
To keep our patients safe from what we carry from one room to the next.

**2. Procedure**
Staff wash their hands before each patient. The gel hangs next to the door.
**Take off your rings**
Put them in your pocket or in the locker.

**3. Gloves**
Staff wear gloves when they draw blood. They change them for each patient.
**Do not wash gloves**
Throw them in the bin and take new ones.
**Ask for your size**
The desk orders them for you each month.
"""
    rule = next(section for section, body in passages(tmp_path, text) if "draw blood" in body)
    assert rule == "3. Gloves"


def spaced(*lines: tuple[int, str]) -> Page:
    """Lines of 12 points, each this far below the one before. Stars stand around bold ones."""
    place, found = 90, {}
    for space, words in lines:
        place += space
        font = "Helvetica-Bold" if words.startswith("**") else "Helvetica"
        found[place] = Text(words.strip("*"), 12, font)
    return found


def test_a_little_space_ends_a_title(tmp_path):
    """Word leaves 6 points below each paragraph."""
    text = "To keep our patients safe from what we carry around."
    lines = [(20, "**Purpose**"), (20, text), (20, "**Procedure**"), (20, "**At the Desk**")]
    lines += [(20, text), (20, "**Records**"), (20, text)]
    assert "At the Desk" in sections_of(tmp_path, spaced(*lines))


@pytest.mark.parametrize(
    "title", ["24-hour phone line", "What to Do When a Patient Faints in the Waiting Room"]
)
def test_a_title_may_start_with_a_number_or_stand_above_lettered_steps(tmp_path, title):
    text = f"""
**Purpose**
To keep our patients safe from what we carry from one room to the next.

**{title}**
a. Call the nurse and stay with the patient.
b. Lay the patient on the floor.

**Records**
The log hangs next to the door. The manager looks at it on Fridays.

**Training**
Each person learns this in the first week and again every year.
"""
    assert title in sections(tmp_path, text)


def test_a_tall_header_does_not_go_on_in_the_title_below_it(tmp_path):
    header = {
        36: Text("Riverside Family Clinic", 11, "Helvetica-Bold"),
        50: Text("Staff Handbook", 11, "Helvetica-Bold"),
        64: Text("Revised May 2026", 11, "Helvetica-Bold"),
    }
    text = "the manager looks at the log on Fridays and signs it with a blue pen."
    pages = [
        {**header, 79: Text(first, 11, "Helvetica-Bold"), 93: Text(f"{first}: {text}")}
        | {130: Text(second, 11, "Helvetica-Bold"), 144: Text(f"{second}: {text}")}
        for first, second in (("Purpose", "Hours"), ("Refunds", "Records"), ("Falls", "Phones"))
    ]
    assert sections_of(tmp_path, *pages) == [
        *("Purpose", "Hours", "Refunds", "Records", "Falls", "Phones")
    ]


BOX = "**Policy Number 12**\n\n**Effective May 1, 2026**\n\n**Owner Dana Lee, RN**\n\n"
WARNINGS = ["Do not freeze", "Call us first", "Never recap"]


@pytest.mark.parametrize(
    ("titles", "size", "before", "warnings"),
    [
        (["POLICY", "PROCEDURE"], "", BOX, []),
        (["Policy:", "Procedure:"], "", "", WARNINGS),
        (["PURPOSE", "VACCINE", "SHARPS"], "16# ", "", WARNINGS),
    ],
    ids=["lines of a box", "bold warnings", "larger warnings"],
)
def test_a_few_bold_lines_do_not_replace_the_titles(tmp_path, titles, size, before, warnings):
    """The titles look like the text."""
    text = "The nurse writes it on the log, and the manager looks at it on Fridays.\n"
    notes = [f"{size}**{warning}**\n{text}" for warning in warnings]
    first, *others = titles
    policy = f"{before}{first}\n{text}{''.join(notes[:1])}\n"
    policy += "\n".join(f"{title}\n{text}" for title in others) + "".join(notes[1:])
    assert [s for s in sections(tmp_path, policy) if s != "File name"] == titles


def test_larger_names_do_not_replace_the_titles_below_them(tmp_path):
    text = "Ask the manager two weeks before, and bring a note from the doctor."
    chapters = {"Time Off": ("1.1 Vacation", "1.2 Sick Days"), "Pay": ("2.1 Days", "2.2 Overtime")}
    chapters["Conduct"] = ("3.1 Clothes", "3.2 Phones")
    policy = "\n".join(
        f"16# **{name}**\n" + "".join(f"{title}\n{text}\n\n" for title in titles)
        for name, titles in chapters.items()
    )
    found = sections(tmp_path, policy)
    assert [s for s in found if s != "File name"] == [t for pair in chapters.values() for t in pair]


def test_a_header_on_many_pages_does_not_replace_two_titles(tmp_path):
    text = "The manager looks at the log on Fridays, and the nurse signs it at noon."
    pages = [f"POLICY\n{text}", f"PROCEDURE\n{text}", f"{text} One.", f"{text} Two."]
    found = sections_of(tmp_path, *(with_header(page, size=11) for page in pages))
    assert found == ["POLICY", "PROCEDURE"]


def test_bold_warnings_below_numbered_titles_are_text_in_a_file_with_a_header(tmp_path):
    text = "The manager looks at the log on Fridays, and the nurse signs it at noon."
    pages = [text]
    for title, warning in (
        *(("1. Purpose", "Do not freeze"), ("2. Vaccine", "Call us first")),
        ("3. Sharps", "Never recap"),
    ):
        pages.append(f"\n**{title}**\n{text}\n**{warning}**\n{text}")
    found = sections_of(tmp_path, *(with_header(page, size=11) for page in pages))
    assert found == ["File name", "1. Purpose", "2. Vaccine", "3. Sharps"]
