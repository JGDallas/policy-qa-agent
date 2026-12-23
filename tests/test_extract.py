import pytest

from policyqa.ingest.chunk import chunk_blocks
from policyqa.ingest.extract import (
    Block,
    blocks_from_html,
    blocks_from_pdf_pages,
    heading_level,
)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("60.1 - Incident To", 2),
        ("3 Scope", 1),
        ("1.2.3.4.5 Deep", 4),
        ("IV. PROCEDURE", 1),
        ("POLICY STATEMENT", 1),
        ("Purpose:", 1),
        ("1. Wash hands with soap and water.", None),
        ("The patient must be identified.", None),
        ("OK", None),
        ("71X 052X Care Coordination", None),
        ("2023 Annual Report", None),
        ("771 G0010 - PS", None),
        ("(A) Policy statement", 1),
        ("(a) Wash your hands", None),
        ("§ 491.5 Location of clinic.", 1),
        ("§ 491.5(a) Basic requirements.", 2),
        ("An FQHC must:", None),
        ("25 MME) among patients not experiencing fatal overdose", None),
        ("3.4 Services (Part B) and Supplies", 2),
        ("246 N. High Street", None),
        ("27 Outreach Site/Street (October 1, 2023)", 1),
        ("(B) A mock disaster drill; or", None),
        ("Scope of Policy:", 1),
        ("I. All sharps are disposed of in a puncture-resistant container", None),
        ("II. Training and Competency", 1),
        ("06/07/2024 N/A", None),
    ],
)
def test_heading_level(line, expected):
    assert heading_level(line) == expected


def texts(blocks: list[Block]) -> list[str]:
    return [block.text for block in blocks]


def test_pdf_drops_table_of_contents_dot_leaders():
    pages = ["Scope .... 3\nPurpose ........ 4\n\nReal body text here."]
    assert texts(blocks_from_pdf_pages(pages)) == ["Real body text here."]


def test_pdf_drops_a_footer_repeated_on_half_the_pages():
    words = ["alpha", "bravo", "charlie", "delta"]
    pages = [f"Body about {word}.\nAcme Health Confidential" for word in words]
    result = texts(blocks_from_pdf_pages(pages))
    assert all("Confidential" not in text for text in result)
    assert any("Body about alpha" in text for text in result)


def test_pdf_drops_page_number_lines():
    pages = ["Some text.\nPage 2 of 9"]
    assert texts(blocks_from_pdf_pages(pages)) == ["Some text."]


def test_pdf_blocks_carry_page_numbers_and_heading_levels():
    pages = ["POLICY STATEMENT\nFirst page text.", "More text on page two."]
    blocks = blocks_from_pdf_pages(pages)
    assert blocks[0] == Block("POLICY STATEMENT", 1, 1)
    assert blocks[1] == Block("First page text.", 1, None)
    assert blocks[2].page == 2


def test_pdf_joins_lines_into_paragraphs_and_blank_line_splits():
    pages = ["First line of a\nparagraph.\n\nSecond paragraph."]
    expected = ["First line of a paragraph.", "Second paragraph."]
    assert texts(blocks_from_pdf_pages(pages)) == expected


def test_pdf_numbered_list_item_is_text_not_heading():
    pages = ["1. Wash hands with soap and water.\n2. Dry them."]
    assert all(block.heading_level is None for block in blocks_from_pdf_pages(pages))


def test_html_ignores_navigation_and_scripts():
    html = (
        "<html><body><nav>Site menu</nav><script>var x = 1;</script>"
        "<main><h1>Title</h1><p>Body text.</p></main><footer>Footer</footer></body></html>"
    )
    result = blocks_from_html(html)
    assert texts(result) == ["Title", "Body text."]


def test_html_heading_levels():
    result = blocks_from_html("<main><h2>Section</h2><p>Text.</p></main>")
    assert result[0] == Block("Section", None, 2)
    assert result[1].heading_level is None


def test_html_table_row_joins_cells():
    html = "<main><table><tr><th>Item</th><td>Value</td></tr></table></main>"
    assert texts(blocks_from_html(html)) == ["Item | Value"]


def test_html_list_items_are_separate_blocks():
    result = blocks_from_html("<main><ul><li>One</li><li>Two</li></ul></main>")
    assert texts(result) == ["One", "Two"]


def test_html_div_table_rows_with_aria_roles_join_cells():
    html = (
        '<main><div role="table"><div role="row">'
        '<div role="rowheader">Item</div><div role="cell">Value</div>'
        "</div></div></main>"
    )
    assert texts(blocks_from_html(html)) == ["Item | Value"]


def test_html_drops_back_to_top_and_last_updated_boilerplate():
    html = (
        "<main><p>Real content.</p><p>Back to Top</p>"
        "<p>This page was last updated on some date.</p></main>"
    )
    assert texts(blocks_from_html(html)) == ["Real content."]


def test_pdf_loose_headings_become_text_in_a_numbered_document():
    sections = [f"{n} Section {chr(64 + n)}\nSome body text." for n in range(1, 6)]
    numbered = "\n".join(sections)
    blocks = blocks_from_pdf_pages([numbered + "\nHCPCS\nA table row of codes."])
    assert Block("HCPCS", 1, 1) not in blocks
    assert any(block.text.startswith("HCPCS") and block.heading_level is None for block in blocks)


def test_pdf_loose_headings_stay_headings_without_a_numbered_outline():
    blocks = blocks_from_pdf_pages(["POLICY STATEMENT\nBody text."])
    assert blocks[0].heading_level == 1


def test_pdf_table_of_contents_entries_without_dot_leaders_are_dropped():
    toc = "10 Scope\n20 Billing\n30 Services Given in the Home of the Patient by a Visiting\nNurse"
    body = [
        *("10 Scope", "Real scope text.", "20 Billing", "Real billing text."),
        *("30 Services Given in the Home of the Patient by a Visiting Nurse", "Nursing text."),
    ]
    assert texts(blocks_from_pdf_pages([toc, "\n".join(body)])) == body


def passages(pages: list[str]) -> list[tuple[str, str]]:
    """What a search can find: the section path and the text of each passage."""
    chunks = chunk_blocks(blocks_from_pdf_pages(pages), "Policy")
    return [(chunk.section_path, chunk.text) for chunk in chunks]


def test_pdf_text_after_the_contents_list_is_kept_and_not_filed_under_its_last_entry():
    contents = "1 Purpose\n2 Scope\n3 Procedure\nApproved by the medical director"
    body = "1 Purpose\nStay safe.\n2 Scope\nAll staff.\n3 Procedure\nWash your hands."
    assert passages([contents, body]) == [
        ("Policy", "Approved by the medical director"),
        ("1 Purpose", "Stay safe."),
        ("2 Scope", "All staff."),
        ("3 Procedure", "Wash your hands."),
    ]


def test_pdf_policies_with_the_same_headings_in_one_file_keep_all_their_rules():
    """Each heading comes again in the next policy, as in a contents list. Its text does not."""
    topics = ["visitors", "needles", "badges"]
    pages = [
        f"1 Purpose\nKeep {topic} safe.\n2 Procedure\n2.1 Reporting\nTell us about {topic}."
        for topic in topics
    ]
    assert passages(pages) == [
        passage
        for topic in topics
        for passage in (
            ("1 Purpose", f"Keep {topic} safe."),
            ("2 Procedure > 2.1 Reporting", f"Tell us about {topic}."),
        )
    ]


def test_pdf_the_same_sentences_in_every_policy_of_a_file_are_not_a_contents_list():
    policy = "1 Purpose\nTo keep everyone safe.\n2 Scope\nThis applies to all staff."
    assert len(passages([policy, policy])) == 4


def test_pdf_a_section_continued_on_the_next_page_keeps_its_first_part():
    title = "2.1 Responsibilities of the Infection Control Committee"
    pages = [f"{title}\nReport every needlestick.", f"{title} (continued)\nMeet every month."]
    assert passages(pages) == [
        (title, "Report every needlestick."),
        (f"{title} (continued)", "Meet every month."),
    ]


def test_pdf_numbered_rules_without_a_full_stop_are_text_of_their_section():
    rules = ["2.1 Keep the door locked at all times", "2.2 Count the drugs at every shift change"]
    page = "\n".join(["2 Medication room", *rules, "3 Records", "Keep the sheets."])
    assert passages([page]) == [
        ("2 Medication room", "\n\n".join(rules)),
        ("3 Records", "Keep the sheets."),
    ]


def test_pdf_a_long_list_of_numbered_rules_ends_where_the_next_section_starts():
    rules = [f"3.{n} Rule number {n}" for n in range(1, 7)]
    page = "\n".join(["3 Rules", *rules, "4 Records", "Keep the sheets."])
    assert passages([page]) == [
        ("3 Rules", "\n\n".join(rules)),
        ("4 Records", "Keep the sheets."),
    ]


@pytest.mark.parametrize(
    "lines",
    [
        ["1 Who this policy applies to", "All clinic staff and contractors", "2 Next", "Text."],
        ["PURPOSE", "NEVER LEAVE A PATIENT ALONE IN THE LIFT", "SCOPE:", "All staff."],
    ],
)
def test_pdf_a_line_taken_for_the_rest_of_a_title_is_still_in_a_passage(lines):
    held = " ".join(f"{path} {text}" for path, text in passages(["\n".join(lines)]))
    assert all(line in held for line in lines)


def test_pdf_bullets_start_new_paragraphs_and_revision_notes_are_removed():
    pages = ["(Rev. 12; Issued: 01-01-20) Intro line.\n\u2022 First point\n\u2022 Second point"]
    assert texts(blocks_from_pdf_pages(pages)) == [
        "Intro line.",
        "\u2022 First point",
        "\u2022 Second point",
    ]


def test_pdf_running_header_with_irregular_spacing_is_dropped():
    pages = [
        f"Policy 12-3    Title Here      Page {n}\nUnique body {word}."
        for n, word in enumerate(["a", "b", "c", "d"], start=1)
    ]
    assert all("Title Here" not in text for text in texts(blocks_from_pdf_pages(pages)))


@pytest.mark.parametrize(
    "line",
    [
        "42 CFR §§ 422.504(i)(2)(i) stipulates the requirement for plan sponsors and their",
        "42 CFR 482 and below for a description of independent lab approval requirements when",
        "45 C.F.R. §§ 164.502(a), 164.508",
        "86 FR 30048). After hearing additional CDC presentations on",
        "65 Fed. Reg. 80865",
        "411.404. Under these regulations, there is a presumption that the beneficiary knew, or",
        "491.2. The RHC’s NP and/or PA must meet the Medicare definition of an NP or PA and",
        "10.5. Identify the setting, using a place of service code, for each item used or service",
        "19 PHE through December 31, 2026. Specifically, RHCs and FQHCs can bill for RHC",
    ],
)
def test_a_wrapped_sentence_that_starts_with_a_number_is_not_a_heading(line):
    assert heading_level(line) is None


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("3.2. Scope of Services", 2),
        ("5 Free Clinics", 1),
        ("120.2 - Incident to Services vs. Diagnostic Services", 2),
        ("99 Other Place of Service", 1),
    ],
)
def test_real_numbered_headings_that_look_like_sentences_are_kept(line, expected):
    assert heading_level(line) == expected


def test_pdf_wrapped_citation_stays_in_its_paragraph_and_section():
    page = (
        "4.9 - Referrals\n"
        "Providers must hand over records, because\n"
        "42 CFR §§ 422.504(i)(2)(i) stipulates the requirement for plan sponsors and their\n"
        "associated providers."
    )
    assert [(b.text, b.heading_level) for b in blocks_from_pdf_pages([page])] == [
        ("4.9 - Referrals", 2),
        (
            "Providers must hand over records, because 42 CFR §§ 422.504(i)(2)(i) stipulates the "
            "requirement for plan sponsors and their associated providers.",
            None,
        ),
    ]


def test_pdf_bare_and_dashed_section_lines_are_headings():
    page = (
        "§489.20(l)\n\nPost a sign.\n\n§489.24(a) - Applicability of Provisions\n\nScreen everyone."
    )
    blocks = blocks_from_pdf_pages([page])
    assert [(b.text, b.heading_level) for b in blocks] == [
        ("§489.20(l)", 2),
        ("Post a sign.", None),
        ("§489.24(a) - Applicability of Provisions", 2),
        ("Screen everyone.", None),
    ]


def test_pdf_bare_section_number_ending_a_list_of_citations_is_text():
    page = "This applies to §485.920(a)(4), §491.12(a)(4),\n§494.62(a)(4)\n\nHave a plan."
    assert [b.heading_level for b in blocks_from_pdf_pages([page])] == [None, None]


def test_pdf_run_of_section_lines_at_the_front_is_a_table_of_contents():
    """The contents may word a title differently, so only the section numbers are compared."""
    contents = "\n".join(f"§489.24({letter}) Standard: Rule {letter}" for letter in "abcde")
    sections = [(f"§489.24({letter}) Rule {letter}", f"Do {letter}.") for letter in "abcde"]
    body = "\n".join(f"{title}\n{text}" for title, text in sections)
    pages = [contents, f"Surveyors visit the hospital.\n\n{body}"]
    assert passages(pages) == [("Policy", "Surveyors visit the hospital."), *sections]


def test_pdf_a_list_of_regulations_that_is_no_table_of_contents_is_kept():
    rules = [f"§164.50{n} Privacy rule {n}" for n in range(1, 7)]
    page = "\n".join([*rules, "", "Read them all."])
    held = " ".join(f"{path} {text}" for path, text in passages([page]))
    assert all(rule in held for rule in rules)


def test_pdf_a_few_adjacent_section_lines_are_kept():
    page = "§489.24 Special Duties\n§489.24(a) Screening\n§489.24(a)(1) Who\nScreen everyone."
    assert [b.heading_level for b in blocks_from_pdf_pages([page])] == [1, 2, 2, None]


def test_pdf_drops_a_header_that_differs_on_left_and_right_pages():
    """Each side's header is on just under half of all pages, because the cover has none."""
    pages = ["Cover page text."]
    for n in range(2, 10):
        header = f"{n} Weekly Report / Vol. 71" if n % 2 == 0 else f"Weekly Report / Vol. 71 {n}"
        pages.append(f"{header}\nBody of page {'abcdefghij'[n]}.")
    blocks = blocks_from_pdf_pages(pages)
    assert not [b for b in blocks if "Weekly Report" in b.text]
    assert [b for b in blocks if b.heading_level] == []


def test_pdf_keeps_a_line_that_repeats_on_only_some_left_pages():
    pages = [f"Body of page {word}." for word in "abcdefgh"]
    pages[1] += "\nSee the consent form"
    pages[3] += "\nSee the consent form"
    assert sum("See the consent form" in text for text in texts(blocks_from_pdf_pages(pages))) == 2


@pytest.mark.parametrize(
    ("lines", "title"),
    [
        (
            ["20.5.1 - Coverage of Outpatient Services Incident to a", "Physician’s Service"],
            "20.5.1 - Coverage of Outpatient Services Incident to a Physician’s Service",
        ),
        (
            ["V. Consequences Related to the Misuse of", "Social Media"],
            "V. Consequences Related to the Misuse of Social Media",
        ),
        (
            ["4.2 - Referral of Cases to the", "Office of the", "Inspector General"],
            "4.2 - Referral of Cases to the Office of the Inspector General",
        ),
    ],
)
def test_pdf_title_that_stops_at_a_small_word_goes_on_to_the_next_line(lines, title):
    blocks = blocks_from_pdf_pages(["\n".join([*lines, "", "Body text."])])
    assert [b.text for b in blocks] == [title, "Body text."]
    assert blocks[0].heading_level is not None


def test_pdf_title_runs_to_the_revision_note_under_it():
    page = (
        "50.2 - Billing for Services After a Claim Is Denied Because Records\nWere Not Sent\n"
        "(Rev. 1, 10-01-03)\nThe contractor reopens the claim."
    )
    blocks = blocks_from_pdf_pages([page])
    assert [b.text for b in blocks] == [
        "50.2 - Billing for Services After a Claim Is Denied Because Records Were Not Sent",
        "The contractor reopens the claim.",
    ]


def test_pdf_text_after_a_complete_title_stays_text():
    blocks = blocks_from_pdf_pages(["60.1 - Incident To\nThese services are covered.\nMore text."])
    assert [(b.text, b.heading_level) for b in blocks] == [
        ("60.1 - Incident To", 2),
        ("These services are covered. More text.", None),
    ]


def test_pdf_title_never_swallows_the_next_heading():
    blocks = blocks_from_pdf_pages(
        ["10 - Services Covered Under Part A\n10.1 - Hospital Stays\nText."]
    )
    assert [b.text for b in blocks] == [
        "10 - Services Covered Under Part A",
        "10.1 - Hospital Stays",
        "Text.",
    ]


def test_pdf_contents_entry_matches_its_heading_when_they_wrap_differently():
    contents = (
        "20.5 - Coverage of Services Furnished to\nPatients at Home\n30 - Other Topics\n40 - Forms"
    )
    body = (
        "20.5 Coverage of Services Furnished to Patients\nat Home\n(Rev. 1, 10-01-03)\nBody one.\n"
        "30 - Other Topics\n(Rev. 1, 10-01-03)\nBody two.\n40 - Forms\nBody three."
    )
    blocks = blocks_from_pdf_pages([contents, body])
    assert [b.text for b in blocks] == [
        "20.5 Coverage of Services Furnished to Patients at Home",
        "Body one.",
        "30 - Other Topics",
        "Body two.",
        "40 - Forms",
        "Body three.",
    ]


def test_pdf_contents_page_title_does_not_become_a_section():
    page = "Introduction .... 1\nCONTENTS\nMethods .... 9\nChoosing a Dose for\nPain .... 22"
    blocks = blocks_from_pdf_pages([page, "TABLE OF CONTENTS\nOpioids can be risky."])
    assert [b for b in blocks if b.heading_level] == []


def test_pdf_title_ends_at_the_revision_note_when_its_last_line_is_in_capitals():
    page = "4.7.6 - Liability, Coordination with the\nMAC\n(Rev. 11032; Issued: 09-30-21)\nText."
    assert texts(blocks_from_pdf_pages([page])) == [
        "4.7.6 - Liability, Coordination with the MAC",
        "Text.",
    ]


def test_pdf_revision_note_with_a_stray_space_is_still_a_revision_note():
    page = "130.4 - Services in a Noncertified\nHospital Bed\n(Rev .4001, Issued: 03-16-18)\nText."
    assert texts(blocks_from_pdf_pages([page])) == [
        "130.4 - Services in a Noncertified Hospital Bed",
        "Text.",
    ]


CODES = ["05 Anesthesiology", "06 Cardiology", "07 Dermatology", "08 Family Practice", "10 Surgery"]


def test_pdf_list_of_numbered_codes_stays_in_the_text_of_its_section():
    """Read as headings they would have no text, so no passage would hold them."""
    page = "10.8 - Specialty Codes\nUse these codes.\n" + "\n".join(CODES) + "\nEnd of list."
    blocks = blocks_from_pdf_pages([page])
    assert [b.text for b in blocks if b.heading_level] == ["10.8 - Specialty Codes"]
    assert set(CODES) <= set(texts(blocks))


def test_pdf_list_of_numbered_lines_does_not_hide_the_real_headings():
    """A list of appendices must not make the document count as one with numbered sections."""
    page = "POLICY NO. 1 SCOPE\nWho it covers.\n\nAppendices:\nSee below.\n" + "\n".join(CODES)
    blocks = blocks_from_pdf_pages([page])
    assert Block("POLICY NO. 1 SCOPE", 1, 1) in blocks
    assert set(CODES) <= {b.text for b in blocks if b.heading_level is None}


def test_pdf_title_in_capitals_goes_on_to_the_next_line_in_capitals():
    page = (
        "V. COMMUNICATION OF CHARITY CARE AND\nDISCOUNT POLICIES\nBills carry a notice.\n\n"
        "A. FIRST PART\nB. SECOND PART\nMore text."
    )
    assert [b.text for b in blocks_from_pdf_pages([page]) if b.heading_level] == [
        "V. COMMUNICATION OF CHARITY CARE AND DISCOUNT POLICIES",
        "A. FIRST PART",
        "B. SECOND PART",
    ]


def test_pdf_blank_line_separates_two_titles_in_capitals():
    blocks = blocks_from_pdf_pages(["ACME HEALTH\n\nPURPOSE\nTo help."])
    assert [b.text for b in blocks] == ["ACME HEALTH", "PURPOSE", "To help."]


def test_pdf_long_contents_list_is_dropped():
    """The longest CMS chapter in the corpus has eleven pages of contents."""
    contents = [f"{n}0 - Topic {chr(64 + n)}" for n in range(1, 12)]
    bodies = [f"{title}\nBody text about it." for title in contents]
    blocks = blocks_from_pdf_pages(contents + bodies)
    assert [b.page for b in blocks if b.heading_level] == list(range(12, 23))


def test_pdf_contents_entry_matches_even_when_only_its_first_line_is_known_to_be_title():
    """Nothing in the contents list says that "Indemnification Claims" belongs to the title."""
    first_line = "100.1 - Contractor and Social Security Office Rules When Paying"
    contents = f"{first_line}\nIndemnification Claims\n110 - Forms"
    body = f"{first_line}\nIndemnification Claims\n(Rev. 1, 10-01-03)\nBody.\n110 - Forms\nMore."
    assert texts(blocks_from_pdf_pages([contents, body])) == [
        f"{first_line} Indemnification Claims",
        "Body.",
        "110 - Forms",
        "More.",
    ]


def test_pdf_title_broken_at_a_hyphen_is_joined_without_a_space():
    page = "70 - Advance Beneficiary Notice of Non-\nCoverage (SNF ABN)\n(Rev. 1, 10-01-03)\nBody."
    assert texts(blocks_from_pdf_pages([page])) == [
        "70 - Advance Beneficiary Notice of Non-Coverage (SNF ABN)",
        "Body.",
    ]


def test_pdf_sentence_above_a_revision_note_is_text_not_title():
    page = "60.1 - Incident To\nThese services are covered.\n(Rev. 9, 01-01-20)\nMore text."
    assert texts(blocks_from_pdf_pages([page])) == [
        "60.1 - Incident To",
        "These services are covered.",
        "More text.",
    ]
