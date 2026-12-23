"""Titles of a PDF that are bold or larger than the text, and numbered lines that are not."""

import pytest

from policyqa.ingest.chunk import chunk_blocks
from policyqa.ingest.extract import blocks_from_pdf_pages


def sections(*pages: str) -> list[tuple[str, str]]:
    """Section and text of each passage. Lines between stars, such as **1. Purpose**, stand out."""
    lines = [page.strip().splitlines() for page in pages]
    text = ["\n".join(line.strip("* ") for line in page) for page in lines]
    strong = [
        "\n".join(line.strip("* ") if "**" in line else " " for line in page) for page in lines
    ]
    chunks = chunk_blocks(blocks_from_pdf_pages(text, strong=strong), "Hand hygiene")
    return [(chunk.section_path, chunk.text) for chunk in chunks]


PURPOSE_AND_SCOPE = """
**Hand Hygiene**
**1. Purpose**
To keep our patients safe.
**2. Scope**
All of our staff.
"""


def test_titles_numbered_with_a_full_stop_are_sections_if_they_stand_out():
    """Word numbers titles like the steps of a list. Without a "2.1" only the look tells."""
    page = f"""{PURPOSE_AND_SCOPE}
**3. Procedure**
1. Wash your hands
2. Dry them
**4. Records**
The log is kept for two years.
"""
    assert sections(page) == [
        ("Hand hygiene", "Hand Hygiene"),
        ("1. Purpose", "To keep our patients safe."),
        ("2. Scope", "All of our staff."),
        ("3. Procedure", "1. Wash your hands 2. Dry them"),
        ("4. Records", "The log is kept for two years."),
    ]


@pytest.mark.parametrize(
    "steps",
    [
        "a. Wash your hands\nb. Dry them",
        "1. Wash your hands\nUse the soap at the sink.\n2. Dry them",
        "1. Wash your hands\n2. Dry them\n3. Throw the towel away",
        "5 Rights of medication\nare on the wall.",
    ],
    ids=["letters", "a note", "the number of the next title", "a number in a sentence"],
)
def test_what_stands_below_a_title_does_not_hide_the_next_ones(steps):
    page = f"{PURPOSE_AND_SCOPE}\n**2.1 Visitors**\nThey too.\n**3. Procedure**\n{steps}"
    page += "\n**4. Records**\nThe log is kept for two years."
    *_, procedure, records = [(path, text.split()) for path, text in sections(page)]
    assert procedure == ("3. Procedure", steps.split())
    assert records == ("4. Records", ["The", "log", "is", "kept", "for", "two", "years."])


@pytest.mark.parametrize("title", ["2. COVID-19 testing", "2. 24-hour coverage", "2. Procedure."])
def test_a_title_that_stands_out_may_have_any_shape(title):
    page = f"**1. Purpose**\nTo be safe.\n**{title}**\nCall us.\n**3. Records**\nIn the log."
    assert [path for path, _ in sections(page)] == ["1. Purpose", title, "3. Records"]


@pytest.mark.parametrize("dot", [".", ""])
def test_a_title_typed_like_the_text_is_known_by_its_number(dot):
    """Somebody forgot to make it bold. Its rules would seem to belong to the section before."""
    page = f"""
**1{dot} Purpose**
To keep our patients safe.
**2{dot} Scope**
1{dot} Doctors
2{dot} Nurses
3{dot} Cleaners
3{dot} Procedure
Wash your hands.
**4{dot} Records**
The log is kept for two years.
"""
    assert [path for path, _ in sections(page)] == [
        f"{number}{dot} {title}"
        for number, title in enumerate(("Purpose", "Scope", "Procedure", "Records"), start=1)
    ]


def test_bold_steps_are_not_titles_in_a_file_with_titles_in_capitals():
    page = """
**PURPOSE**
To keep our patients safe.
**PROCEDURE**
**1. Wash your hands**
Use the soap at the sink.
**2. Dry them**
Use a paper towel.
**RECORDS**
The log is kept for two years.
"""
    assert [path for path, _ in sections(page)] == ["PURPOSE", "PROCEDURE", "RECORDS"]


def test_numbered_lines_inside_a_section_of_a_manual_do_not_end_it():
    page = """
**70 - Services**
General rules.
**70.1 - Therapy**
This is for outpatients.
**1. Covered Services**
Group therapy.
**2. Noncovered Services**
Meals.
**80 - Payment**
Paid by the day.
"""
    paths = [path for path, _ in sections(page)]
    assert paths == ["70 - Services", "70 - Services > 70.1 - Therapy", "80 - Payment"]


TABLE = """
1 Call 911 Front desk
2 Start chest compressions and send someone for the defibrillator that hangs
next to the door Nurse
3 Write the report Nurse
"""
VERSIONS = """
1.0 First version
1.1 Added masks
1.2 Added gloves
1.3 New phone number
2.0 Yearly review
"""
STEPS_WITH_PARTS = """
1. Wash your hands
1.1 Take the soap
1.2 Rub for 20 seconds
2. Dry them
2.1 Take a towel
2.2 Throw it away
"""


@pytest.mark.parametrize("rows", [TABLE, VERSIONS, STEPS_WITH_PARTS])
@pytest.mark.parametrize(
    "titles",
    [
        ("PURPOSE", "SCOPE", "PROCEDURE", "RECORDS"),
        ("Purpose:", "Scope:", "Procedure:", "Records:"),
        ("I. Purpose", "II. Scope", "III. Procedure", "IV. Records"),
        ("1 Purpose", "2 Scope", "3 Procedure", "4 Records"),
        ("1. Purpose", "2. Scope", "3. Procedure", "4. Records"),
    ],
)
def test_rows_of_a_table_are_not_sections_if_titles_stand_out(rows, titles):
    first, second, third, fourth = titles
    page = f"**{first}**\nTo be safe.\n**{second}**\nAll of us.\n**{third}**\nDo this:{rows}"
    page += f"Then rest.\n**{fourth}**\nIn the log."
    assert [path for path, _ in sections(page)] == list(titles)


def test_parts_of_a_section_may_look_like_the_text():
    page = """
**1 Purpose**
To be safe.
**2 Scope**
2.1 Staff
All of them.
2.2 Visitors
They too.
**3 Records**
In the log.
"""
    assert [path for path, _ in sections(page)] == [
        "1 Purpose",
        "2 Scope > 2.1 Staff",
        "2 Scope > 2.2 Visitors",
        "3 Records",
    ]


@pytest.mark.parametrize(
    "page",
    [
        """
**HAND HYGIENE**
1 Purpose
To be safe.
**NOTE:**
This is new.
2 Scope
All of our staff.
**WARNING:**
The soap is strong.
3 Records
In the log.
""",
        """
**HAND HYGIENE**
Effective May 2026
1 Purpose
To be safe.
2 Records
In the log.
**SPILLS**
Effective May 2026
1 Purpose
To be clean.
2 Records
In the book.
**NEEDLES**
Effective May 2026
1 Purpose
To be careful.
2 Records
In the file.
""",
    ],
    ids=["bold notes", "bold names of policies"],
)
def test_numbered_titles_may_look_like_the_text_while_other_lines_stand_out(page):
    paths = [path for path, _ in sections(page)]
    assert sum("1 Purpose" in path for path in paths) == page.count("1 Purpose")
    assert sum("Records" in path for path in paths) == page.count("Records")


def test_numbered_titles_that_look_like_the_text_are_titles_in_a_file_without_others():
    page = "**HAND HYGIENE**\n1 Purpose\nTo be safe.\n2 Scope\nAll of us."
    assert [path for path, _ in sections(page)][-2:] == ["1 Purpose", "2 Scope"]


def test_a_single_bold_step_is_not_a_title():
    page = "Call the front desk.\n**1. Never go alone**\nTwo of us always go.\n2. Write it down"
    assert {path for path, _ in sections(page)} == {"Hand hygiene"}


def test_bold_steps_below_a_title_that_is_not_bold_are_no_titles():
    page = """
To keep our patients safe.
PROCEDURE
**1. Wash your hands**
Use the soap at the sink.
**2. Dry them**
Use a paper towel.
"""
    assert [path for path, _ in sections(page)] == ["Hand hygiene", "PROCEDURE"]


@pytest.mark.parametrize("introduction", ["", "Do this:\n"])
def test_bold_steps_are_not_titles_in_a_file_with_titles_numbered_the_same_way(introduction):
    page = f"""
**1. Procedure**
{introduction}**1. Wash your hands**
**2. Dry them**
**3. Throw the towel away**
**2. Records**
The log is kept for two years.
"""
    assert [path for path, _ in sections(page)] == ["1. Procedure", "2. Records"]


def test_a_bold_rule_with_a_number_is_not_a_title():
    rule = "2. Never leave a patient alone in the exam room, and never leave the door unlocked."
    page = f"**1. Purpose**\nTo be safe.\n**{rule}**\n**2. Records**\nIn the log."
    assert [path for path, _ in sections(page)] == ["1. Purpose", "2. Records"]


def test_the_second_policy_of_a_file_starts_at_1_below_its_name():
    """A date and an owner stand between. Its first title was the last rule of the first policy."""
    first = "**SPILLS**\n**1. Purpose**\nTo be clean.\n**2. Records**\nIn the log."
    second = "**1. Purpose**\nTo be fair.\n**2. Records**\nIn the book."
    page = f"{first}\n**Dress code**\nEffective May 2026\nOwner: Dana\n{second}"
    paths = [path.split(" > ")[-1] for path, _ in sections(page)]
    assert paths == ["Hand hygiene", *["1. Purpose", "2. Records"] * 2]


def test_a_title_typed_like_the_text_may_be_the_first_of_the_next_policy():
    policy = "{}**2 Scope**\nAll of us.\n**3 Records**\nIn the {} log.\n"
    first = policy.format("**1 Purpose**\nTo be clean.\n", "first")
    second = policy.format("**DRESS CODE**\n1 Purpose\nTo be fair.\n", "second")
    paths = [path.split(" > ")[-1] for path, _ in sections(first + second)]
    assert paths == ["1 Purpose", "2 Scope", "3 Records"] * 2


def test_heads_of_a_table_are_text_if_five_titles_have_a_number_even_with_nothing_below():
    page = """
**1 Purpose**
To be safe.
**2 Procedure**
**2.1 At the desk**
Ask for the name.
**2.2 In the room**
Close the door.
**3 Records**
NAME DATE
Kim May 2
"""
    *_, records = sections(page)
    assert records[0] == "3 Records"


@pytest.mark.parametrize("dot", [".", ""])
def test_a_step_is_not_the_missing_title_if_a_part_of_a_section_comes_next(dot):
    page = f"""
**PROCEDURE**
1{dot} Call the patient
2{dot} Lock the cabinet
The key hangs next to the door.
**SCOPE**
**2.1 Volunteers**
They too.
**RECORDS**
In the log.
"""
    assert [path for path, _ in sections(page)] == [
        "PROCEDURE",
        "SCOPE > 2.1 Volunteers",
        "RECORDS",
    ]


def test_a_step_is_not_the_title_of_a_bold_part_with_the_same_number():
    """The bold titles have no number here, only their parts, and "4." seems to go on from "3."."""
    page = """
**Who May Do This:**
1. Call the patient
Do this at once.
2. Put on gloves
3. Tell the nurse
Do this at once.
**Supplies:**
**3.1. Volunteers**
They too.
**3.2. Weekends**
As usual.
**Procedure:**
1. Sign the log
2. Put on gloves
3. Call again.
4. Wash your hands
If the soap is empty, ask the front desk.
"""
    assert [path for path, _ in sections(page)] == [
        "Who May Do This:",
        "Supplies: > 3.1. Volunteers",
        "Supplies: > 3.2. Weekends",
        "Procedure:",
    ]


def test_a_longer_introduction_may_stand_below_the_name_of_a_policy():
    page = """
**SPILLS**
**1. Purpose**
To be safe.
**2. Records**
In the log.
**LOST KEYS**
Every person who works here follows this policy without
exception. If you are not sure what it means for you, ask
the nurse in charge before you give a key to anybody, and
write down the name.
**1. Purpose**
To be sure.
**2. Records**
In the binder.
"""
    assert [path for path, _ in sections(page)][-3:] == [
        "LOST KEYS",
        "LOST KEYS > 1. Purpose",
        "LOST KEYS > 2. Records",
    ]


def test_bold_steps_below_a_section_are_not_the_sections_of_another_policy():
    page = """
**SPILLS**
**1. Purpose**
To be safe.
**2. Procedure**
Act at once.
**1. Put on gloves**
Use a new pair.
**2. Wipe the floor**
Use the blue wipes.
**3. Records**
In the log.
"""
    assert [path for path, _ in sections(page)][1:] == ["1. Purpose", "2. Procedure", "3. Records"]
