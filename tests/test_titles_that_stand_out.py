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
LONG_ROWS = """
1 Call 911 Front desk
and wait for them.
2 Start chest compressions Nurse
at once.
3 Write the report Nurse
on paper.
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


@pytest.mark.parametrize("rows", [TABLE, LONG_ROWS, VERSIONS, STEPS_WITH_PARTS])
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


@pytest.mark.parametrize(
    "clinic", ["**Riverside Medical Associates, P.A.**", "Riverside Clinic of Texas, Inc."]
)
def test_the_name_of_a_clinic_is_not_a_sentence(clinic):
    """Bold lines with a number are steps if a title and a sentence stand above them."""
    page = f"{clinic}\n{PURPOSE_AND_SCOPE}"
    assert [path for path, _ in sections(page)][1:] == ["1. Purpose", "2. Scope"]


@pytest.mark.parametrize("stars", ["**", ""], ids=["bold parts", "plain parts"])
def test_titles_with_a_number_may_come_after_others_if_they_have_parts(stars):
    page = f"""
**Staff Handbook**
**Welcome**
We are glad that you work with us.
**About this handbook**
It is no contract.
**1. Working hours**
{stars}1.1 Opening{stars}
The first person opens the door at seven.
{stars}1.2 Breaks{stars}
You have an hour at noon.
**2. Leave**
Ask your manager two weeks ahead.
"""
    assert [path for path, _ in sections(page)] == [
        "Hand hygiene",
        "1. Working hours > 1.1 Opening",
        "1. Working hours > 1.2 Breaks",
        "2. Leave",
    ]


@pytest.mark.parametrize("label", ["Supplies:", "SUPPLIES", "**NOTE:**"])
def test_a_label_does_not_end_the_section_whose_parts_look_like_the_text(label):
    page = f"""
**1 Purpose**
To be safe.
**2 Procedure**
2.1 Arrival
Wash your hands.
{label}
Gloves and a mask.
2.2 Departure
Wash them again.
**3 Records**
In the log.
"""
    paths = [path for path, _ in sections(page)]
    assert paths[1] == "2 Procedure > 2.1 Arrival"
    assert paths[-2:] == ["2 Procedure > 2.2 Departure", "3 Records"]


@pytest.mark.parametrize("dot", [".", ""])
def test_two_titles_in_a_row_may_be_typed_like_the_text(dot):
    page = f"""
**1{dot} Purpose**
To be safe.
**2{dot} Scope**
All of us.
3{dot} Procedure
Wash your hands.
4{dot} Records
In the log.
**5{dot} Training**
Each year in May.
"""
    assert [path for path, _ in sections(page)] == [
        f"{number}{dot} {title}"
        for number, title in enumerate(
            ("Purpose", "Scope", "Procedure", "Records", "Training"), start=1
        )
    ]


@pytest.mark.parametrize(
    "above, below",
    [
        ("**Policy Number:**\n12\n**Effective Date:**\nMay 1, 2026\n**Owner:**\nDana Lee", ""),
        ("", "**REFERENCES**\nThe guideline.\n**HISTORY**\nNew in May.\n**APPROVAL**\nDana Lee"),
        (
            "This policy is for all of our staff.",
            "**HISTORY**\nNew in May.\n**APPROVAL**\nDana Lee",
        ),
    ],
    ids=["a box at the top", "titles without a number at the end", "an introduction"],
)
@pytest.mark.parametrize("dot", [".", ""])
def test_titles_with_a_number_may_look_like_the_text_if_others_stand_above_or_below(
    above, below, dot
):
    """They may be underlined, which a PDF does not tell."""
    page = f"""
**HAND HYGIENE**
{above}
1{dot} Purpose
To be safe.
2{dot} Procedure
2.1 Arrival
Wash your hands.
2.2 Departure
Wash them again.
3{dot} Records
In the log.
{below}
"""
    paths = [path for path, _ in sections(page)]
    assert [path for path in paths if path[0].isdecimal()] == [
        f"1{dot} Purpose",
        f"2{dot} Procedure > 2.1 Arrival",
        f"2{dot} Procedure > 2.2 Departure",
        f"3{dot} Records",
    ]


@pytest.mark.parametrize("name", ["DRESS CODE", "DRESS CODE\nEffective May 2026"])
def test_the_names_of_the_policies_may_look_like_the_text(name):
    policy = "{}\n**1. {}**\nTo be fair.\n**2. Records**\nIn the log.\n**3. Training**\nIn May.\n"
    page = policy.format("SPILLS", "Purpose") + policy.format(name, "Policy")
    assert [path for path, _ in sections(page) if " > " in path] == [
        *("SPILLS > 1. Purpose", "SPILLS > 2. Records", "SPILLS > 3. Training"),
        *("DRESS CODE > 1. Policy", "DRESS CODE > 2. Records", "DRESS CODE > 3. Training"),
    ]


@pytest.mark.parametrize("items", [("Purpose", "Scope", "Records"), ("Soap.", "Gel.", "Gloves.")])
def test_a_bold_list_above_the_sections_does_not_hide_them(items):
    """It may name them, or be a summary."""
    above = "".join(f"**{number}. {item}**\n" for number, item in enumerate(items, start=1))
    text = "**1. Purpose**\nTo be safe.\n**2. Scope**\nAll of us.\n**3. Records**\nIn the log."
    page = f"**Hand Hygiene**\n{above}{text}"
    assert [path for path, _ in sections(page)][1:] == ["1. Purpose", "2. Scope", "3. Records"]


@pytest.mark.parametrize("count", [3, 5])
def test_a_title_without_a_number_ends_the_parts_above_it(count):
    """Otherwise what stands below it would seem to belong to the last part."""
    parts = "".join(f"**{n}. Rule {n}**\nDo it like this.\n" for n in range(1, count + 1))
    page = f"**Safety**\n**PROCEDURE**\n{parts}**RECORDS**\nIn the log.\n**TRAINING**\nIn May."
    assert sections(page)[-3:] == [
        (f"{count}. Rule {count}", "Do it like this."),
        ("RECORDS", "In the log."),
        ("TRAINING", "In May."),
    ]


def test_a_bold_line_in_the_last_section_of_a_manual_is_text():
    """Its numbers do not count the sections, so nobody can tell whether they have ended."""
    page = "".join(f"**{n}0 - Title {n}**\nDo it like this.\n" for n in range(1, 6))
    page += "**SENSITIVE/CONTROVERSIAL**\nThe list of changes."
    assert [path for path, _ in sections(page)][-1] == "50 - Title 5"


def test_a_title_without_a_number_is_text_if_the_numbers_go_on_below():
    page = "".join(f"**{n} Title {n}**\nDo it like this.\n" for n in range(1, 6))
    page = page.replace("**5 ", "**CODE NAME**\nA1 Gloves\n**5 ")
    assert [path for path, _ in sections(page)] == [f"{n} Title {n}" for n in range(1, 6)]


def test_titles_may_look_like_the_text_if_their_parts_stand_out():
    """One such part may follow a step by chance, but not two."""
    page = """
**Hand Hygiene**
1. Purpose
To be safe.
2. Procedure
**2.1 Arrival**
Wash your hands.
**2.2 Departure**
Wash them again.
3. Records
**3.1 Log**
Next to the door.
"""
    assert [path for path, _ in sections(page)][1:] == [
        "1. Purpose",
        "2. Procedure > 2.1 Arrival",
        "2. Procedure > 2.2 Departure",
        "3. Records > 3.1 Log",
    ]


def test_steps_do_not_hide_which_bold_lines_are_the_parts_of_a_section():
    steps = "Do this:\n1. Wash your hands\n2. Dry them"
    page = f"""
**1. Procedure**
To be safe.
**1. At the desk**
{steps}
**2. In the room**
{steps}
**2. Records**
In the log.
"""
    assert [path for path, _ in sections(page)] == ["1. Procedure", "2. Records"]


@pytest.mark.parametrize("dot", [".", ""])
@pytest.mark.parametrize("label", ["Supplies:", "**NOTE:**", "**IMPORTANT**"])
@pytest.mark.parametrize("line", ["Effective May 2026", "This policy is for all of our staff."])
def test_a_label_is_part_of_a_section_with_a_number(label, dot, line):
    """What came after the label in the same section was filed under it."""
    page = f"""
**HAND HYGIENE**
{line}
**1{dot} Purpose**
To be safe.
**2{dot} Procedure**
Wash your hands.
{label}
Use the soap at the sink.
a. Dry them
**3{dot} Records**
In the log.
"""
    assert [path for path, _ in sections(page)][1:] == [
        f"1{dot} Purpose",
        f"2{dot} Procedure",
        f"3{dot} Records",
    ]


def test_three_numbers_below_another_title_do_not_make_it_text():
    page = """
PURPOSE
To be safe.
POLICY
1 Hands
Wash them.
2 Gloves
Use new ones.
3 Masks
Take one from the box.
RECORDS
In the log.
"""
    assert [path for path, _ in sections(page)] == [
        *("PURPOSE", "Hand hygiene", "1 Hands", "2 Gloves", "3 Masks", "RECORDS")
    ]


@pytest.mark.parametrize("stars", ["**", ""])
def test_a_title_after_three_numbers_is_no_part_of_the_last_one(stars):
    page = "".join(f"{stars}{n} Title {n}{stars}\nDo it like this.\n" for n in range(1, 4))
    page += f"{stars}REFERENCES{stars}\nThe guideline."
    assert [path for path, _ in sections(page)][-2:] == ["3 Title 3", "REFERENCES"]


def test_the_name_of_a_policy_is_above_its_first_title_only():
    """Not above the first part of that, which may be numbered the same way."""
    page = """
VISITOR ACCESS
**1. Purpose**
**1. New Staff**
They sign in.
**2. Volunteers**
They sign in too.
**2. Scope**
All of us.
**3. Records**
In the log.
"""
    assert [path for path, _ in sections(page)][1:] == ["1. Purpose", "2. Scope", "3. Records"]


def test_labels_in_the_last_section_are_text_if_others_have_them():
    page = """
**1. Purpose**
To be safe.
**2. Procedure**
Wash your hands.
**Note:**
Use the soap at the sink.
**3. Records**
In the log.
**Forms:**
Take one from the box.
**Equipment:**
A pen.
**REFERENCES**
The guideline.
"""
    assert [path for path, _ in sections(page)] == [
        *("1. Purpose", "2. Procedure", "3. Records", "REFERENCES")
    ]


def test_a_step_is_not_the_title_that_stands_out_below_it():
    page = """
**Introduction**
To be safe.
**How to Use This Policy**
Read it once a year.
**1. Definitions**
1.1 Night Shift
Do this:
1. Wash your hands
2. Take the log from the wall
Write your name.
3. Dry your hands
**2. Responsibilities**
1. Ask the manager
2.1 New Staff
Ask the manager.
"""
    assert [path for path, _ in sections(page)][-3:] == [
        "1. Definitions > 1.1 Night Shift",
        "2. Responsibilities",
        "2. Responsibilities > 2.1 New Staff",
    ]


def test_lines_with_a_colon_above_the_sections_are_not_labels_in_them():
    page = """
**Owner:**
Dana Lee
**1 Purpose**
To be safe.
**2 Procedure**
Wash your hands.
**3 Records**
In the log.
**References:**
The guideline.
"""
    paths = [path for path, _ in sections(page)]
    assert paths[-4:] == ["1 Purpose", "2 Procedure", "3 Records", "References:"]


@pytest.mark.parametrize("parts", [1, 2])
def test_a_title_with_a_colon_is_no_label(parts):
    """Its parts have numbers, with a note between them."""
    titles = ("Scope:", "Procedure:", "Supplies:", "Questions:", "Records:")
    text = "**1 Weekdays**\nCall us.\n"
    text += "**Note:**\nBe polite.\n**2 Weekends**\nWait.\n" if parts == 2 else ""
    page = "".join(f"**{title}**\nFor all of us.\n{text}" for title in titles)
    page += "**Training:**\nEach year in May."
    paths = [path for path, _ in sections(page)]
    assert [path for path in paths[1:] if path.endswith(":")] == [*titles[1:], "Training:"]


@pytest.mark.parametrize("contents", ["", "**Contents**\nPurpose:\nScope:\nRecords:\n"])
@pytest.mark.parametrize("title", ["PURPOSE", "**Purpose:**"])
def test_three_key_points_are_not_the_sections_of_a_policy(title, contents):
    page = f"""
**HAND HYGIENE**
**Key points**
**1. Wash your hands.**
**2. Wear gloves.**
**3. Report it.**
{contents}{title}
To be safe.
{title.replace("PURPOSE", "SCOPE").replace("Purpose", "Scope")}
All of us.
{title.replace("PURPOSE", "RECORDS").replace("Purpose", "Records")}
In the log.
"""
    paths = {text: path for path, text in sections(page)}
    titles = [paths[text] for text in ("To be safe.", "All of us.", "In the log.")]
    assert [t.upper().strip(":") for t in titles] == ["PURPOSE", "SCOPE", "RECORDS"]


def test_a_row_between_the_sections_10_and_20_is_not_a_title():
    page = """
**10 - Places**
There are many:
11 Office
12 Home
**20 - Payment**
By the day.
**30 - Records**
In the log.
"""
    assert [path for path, _ in sections(page)] == ["10 - Places", "20 - Payment", "30 - Records"]


def test_the_sections_10_and_20_may_look_like_the_text():
    page = "**CLINIC MANUAL**\n10 Places\nThere are many.\n20 Payment\nBy the day."
    assert [path for path, _ in sections(page)][-2:] == ["10 Places", "20 Payment"]


@pytest.mark.parametrize(
    "name, title", [("Dress Code", "Purpose"), ("**Dress Code**\n{}", "Rules")]
)
def test_the_second_policy_may_have_a_name_that_is_not_in_capitals(name, title):
    """Then its first title is known by its words, or the name by its letters."""
    policy = "{}\n**1. {}**\nTo be fair.\n**2. Records**\nIn the log.\n**3. Training**\nIn May.\n"
    introduction = "All of us help.\nThe rules are short.\nThey hold for guests too.\nAsk us."
    page = policy.format("**Spills**", "Purpose") + policy.format(name.format(introduction), title)
    paths = [path.split(" > ")[-1] for path, _ in sections(page)]
    assert [path for path in paths if path[0].isdecimal()] == [
        *("1. Purpose", "2. Records", "3. Training"),
        *(f"1. {title}", "2. Records", "3. Training"),
    ]


def test_the_steps_of_one_section_do_not_go_on_in_the_next():
    page = """
**1. Procedure**
1. Wash your hands
2. Dry them
**2. Scope**
All of us.
3. Records
In the log.
**4. Training**
Each year in May.
"""
    assert [path for path, _ in sections(page)] == [
        *("1. Procedure", "2. Scope", "3. Records", "4. Training")
    ]


def test_a_paragraph_with_a_number_is_not_the_title_that_is_missing():
    page = """
**1. Purpose**
To be safe.
**2. Scope**
All of us.
3. Everybody wears a badge, also on the
way to the car.
**4. Records**
In the log.
"""
    assert [path for path, _ in sections(page)] == ["1. Purpose", "2. Scope", "4. Records"]


def test_an_owner_is_not_a_sentence():
    page = """
**Hand Hygiene**
Owner: the office manager
**Policy 12**
**1. Purpose**
To be safe.
**2. Scope**
All of us.
"""
    assert [path for path, _ in sections(page)][-2:] == ["1. Purpose", "2. Scope"]


@pytest.mark.parametrize("head", ["", "\nSTEP ACTION WHO"])
def test_rows_of_a_table_in_the_first_section_are_not_titles(head):
    page = (
        f"**1 Procedure**\nDo this:{head}{TABLE}**2 Records**\nIn the log.\n**3 Training**\nIn May."
    )
    assert [path for path, _ in sections(page)] == ["1 Procedure", "2 Records", "3 Training"]


@pytest.mark.parametrize(
    "parts",
    [
        "1 Weekdays\nCall us.\n2 Weekends\nWait.",
        "2 Airways\nlarge\n10 Gloves\nsmall\n4 Masks\nblue",
    ],
    ids=["two parts", "rows of a table"],
)
def test_other_numbers_do_not_make_the_title_above_them_text(parts):
    page = f"CRASH CART\nWhat to do:\n{parts}\nRECORDS\nIn the log."
    paths = [path for path, _ in sections(page)]
    assert paths[0].startswith("CRASH CART") and paths[-1].endswith("RECORDS")


def test_a_word_in_capitals_that_looks_like_the_text_is_not_a_title_below_three_bold_ones():
    page = "".join(f"**{n} Title {n}**\nDo it like this.\n" for n in range(1, 4))
    page += "HCPCS\nA table of codes."
    assert [path for path, _ in sections(page)] == ["1 Title 1", "2 Title 2", "3 Title 3"]


def test_three_numbered_parts_are_not_the_outline_if_there_are_sections_above_them():
    """A rule above them may have no full stop."""
    page = "PURPOSE\nTo keep our staff safe from needlestick injuries\nPROCEDURE\n"
    page += "**1. Use**\nDo not recap a needle.\n**2. Disposal**\nPut it in the box at once.\n"
    page += "**3. Reporting**\nTell the supervisor the same day.\nRECORDS\nKept for six years."
    paths = [path for path, _ in sections(page)]
    assert paths[0] == "PURPOSE" and paths[-1] == "RECORDS"


def test_bold_steps_without_a_full_stop_are_no_sections_above_plain_titles():
    page = (
        "EMERGENCY PLAN\nIn an emergency do this first:\n**1 Put the needle in the sharps box**\n"
    )
    page += (
        "**2 Wash both hands with soap and water**\n**3 Call the poison center from the office**\n"
    )
    page += "".join(f"{n} Title {n}\nThe nurse does it like this.\n" for n in range(1, 5))
    paths = [path for path, _ in sections(page)]
    assert paths[-4:] == [f"{n} Title {n}" for n in range(1, 5)]
