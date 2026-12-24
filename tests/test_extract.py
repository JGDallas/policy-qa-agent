import pytest

from policyqa.ingest.chunk import chunk_blocks
from policyqa.ingest.extract import (
    DOTTED_NUMBER,
    Block,
    blocks_from_html,
    blocks_from_pdf_pages,
    extract,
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
    pages = ["Scope .... 1\nPurpose ........ 2\n\nSCOPE\nAll staff.", "PURPOSE\nTo be safe."]
    assert texts(blocks_from_pdf_pages(pages)) == ["SCOPE", "All staff.", "PURPOSE", "To be safe."]


def test_pdf_drops_a_contents_entry_that_is_worded_differently_in_the_text():
    pages = [
        "Scope & Aim .... 1\nPurpose ........ 2\nFees ........ 2\n\nSCOPE AND AIM\nAll staff.",
        "PURPOSE\nTo be safe.\n\nFEES\nNone.",
    ]
    assert not [text for text in texts(blocks_from_pdf_pages(pages)) if "&" in text]


@pytest.mark.parametrize(
    "dotted",
    [
        "New visit ................ $150\nMissed visit ............. $35",
        # Each name is a heading further on, but the numbers are not pages.
        "Front Desk ............... 101\nBilling .................. 204",
        # These numbers could be pages, but the names are no headings.
        "Boxes of gloves .......... 2\nThermometers ............. 1",
        "Filling in a school, camp or sports physical form for a child .... 2",
        "(2) Laboratory. These rules apply to clinics . . . . The clinic gives basic tests.",
    ],
)
def test_pdf_keeps_dotted_lines_that_are_not_a_table_of_contents(dotted):
    pages = [f"{dotted}\n\nFRONT DESK\nOpens at 8.", "BILLING\nOpens at 9."]
    everything = " ".join(texts(blocks_from_pdf_pages(pages)))
    for line in dotted.splitlines():
        assert " ".join(line.replace(".", " ").split()) in " ".join(
            everything.replace(".", " ").split()
        )


def test_pdf_shortens_the_dots_of_a_price_list():
    blocks = blocks_from_pdf_pages([f"Missed visit {'.' * 60} $35"])
    assert texts(blocks) == ["Missed visit ... $35"]


WORDS = ["alpha", "bravo", "charlie", "delta"]


def edges(pages: list[str]) -> list[str]:
    """Pages with narrow margins: only the first and the last line of each stand in them."""
    split = [page.splitlines() for page in pages]
    return [
        "\n".join(line if n in (1, len(lines)) else " " for n, line in enumerate(lines, start=1))
        for lines in split
    ]


def test_pdf_keeps_a_repeated_footer_only_once():
    """Somebody may ask for the number at the bottom of every page, but once is enough."""
    pages = [f"Body about {word}.\nQuestions? Call extension 204" for word in WORDS]
    assert blocks_from_pdf_pages(pages, edges(pages)) == [
        Block("Body about alpha.", 1, None),
        Block("Body about bravo.", 2, None),
        Block("Body about charlie.", 3, None),
        Block("Body about delta.", 4, None),
        Block("Questions? Call extension 204", 4, None),
    ]


def test_pdf_header_does_not_come_between_two_pages_of_one_sentence():
    pages = [f"Dress code\nBadges are worn in {word}," for word in WORDS]
    assert texts(blocks_from_pdf_pages(pages, edges(pages)))[-1] == "Dress code"


def test_pdf_a_footer_is_kept_with_the_last_page_it_stands_on():
    """At the end of the file it would seem to be the date of the last policy."""
    pages = [f"Rules for {word}.\nRevised May 2025" for word in WORDS] + ["LOCKERS\nBring a lock."]
    assert blocks_from_pdf_pages(pages, edges(pages))[-3:] == [
        Block("Revised May 2025", 4, None),
        Block("LOCKERS", 5, 1),
        Block("Bring a lock.", 5, None),
    ]


def test_pdf_a_line_that_does_not_stand_in_a_margin_is_no_footer():
    """One medicine on each page: the last row of the table of doses was dropped as a footer."""
    names = ["ACETAMINOPHEN", "CETIRIZINE", "IBUPROFEN", "LORATADINE"]
    pages = [f"Clinic\n{name}\nGive by mouth, once.\n60-71 lbs 10 mL" for name in names]
    margins = ["Clinic\n\n\n "] * 4
    assert [path for path, text in passages(pages, margins) if "10 mL" in text] == names


def test_pdf_a_number_right_above_the_page_number_is_kept():
    """The last row of a table: one tablet for children, two for adults."""
    pages = ["Children\n1\n1", "Adults\n2\n2"]
    assert texts(blocks_from_pdf_pages(pages, ["\n\n1", "\n\n2"])) == ["Children 1", "Adults 2"]


@pytest.mark.parametrize("years", ["30 3 7", "2 3", "1 2 1 3 4"])
def test_pdf_last_lines_that_differ_in_a_number_are_not_one_footer(years):
    """They were: "30 years" was in no passage, and "7 years" stood under the last policy. On two
    pages a number may go up by one without being a page number."""
    names = ["SHARPS INJURIES", "REFRIGERATOR LOG", "REFILLS", "VISITORS", "LOST KEYS"]
    pages = [f"{n}\nKept for {y} years." for n, y in zip(names, years.split(), strict=False)]
    assert passages(pages, edges(pages)) == [tuple(page.split("\n")) for page in pages]


def test_pdf_section_titles_at_the_top_of_a_page_are_not_one_header():
    """ "2 Records" on one page and "3 Records" on the next are not page numbers."""
    pages = [
        "SPILLS\n1 Policy\nUse the kit.",
        "2 Records\nKept for 3 years.",
        "LOST KEYS\n1 Policy\nTell us.\n2 Fees\nNone.",
        "3 Records\nKept for 1 year.",
    ]
    assert passages(pages, edges(pages))[1] == ("SPILLS > 2 Records", "Kept for 3 years.")


def test_pdf_a_section_that_starts_at_the_top_of_two_pages_is_not_a_header():
    """Two policies, two pages each."""
    pages = [
        "SPILLS\n1 Policy\nUse the kit.",
        "2 Records\nKept for 3 years.",
        "LOST KEYS\n1 Policy\nTell us.",
        "2 Records\nKept for 1 year.",
    ]
    assert passages(pages, edges(pages))[1::2] == [
        ("SPILLS > 2 Records", "Kept for 3 years."),
        ("LOST KEYS > 2 Records", "Kept for 1 year."),
    ]


def test_pdf_a_name_that_starts_with_a_number_can_be_a_header():
    pages = [f"24 Hour Clinic\nBody about {word}." for word in WORDS]
    blocks = blocks_from_pdf_pages(pages, edges(pages))
    assert blocks[-1] == Block("24 Hour Clinic", 4, None)


def test_pdf_header_of_a_file_with_two_pages_is_dropped():
    """The rest of the procedure would stand under the name of the clinic."""
    pages = [
        "RIVERSIDE CLINIC\n1 Procedure\nWash the wound.",
        "RIVERSIDE CLINIC\nTell the manager.",
    ]
    assert passages(pages, edges(pages)) == [
        ("1 Procedure", "Wash the wound.\n\nTell the manager.\n\nRIVERSIDE CLINIC")
    ]


def test_pdf_header_below_the_page_number_is_dropped():
    pages = [f"Page {n} of 2\nRiverside Clinic\nRules for {w}." for n, w in enumerate("ab", 1)]
    margins = [f"Page {n} of 2\nRiverside Clinic\n " for n in (1, 2)]
    assert texts(blocks_from_pdf_pages(pages, margins)) == [
        "Rules for a.",
        "Rules for b.",
        "Riverside Clinic",
    ]


def test_pdf_page_numbers_that_start_again_with_every_policy_are_dropped():
    """Or a rule that goes on overleaf would read "Records are kept for 2 7 years"."""
    pages = [f"Rules for {word}.\n{number}" for word, number in zip(WORDS, "1212", strict=True)]
    assert texts(blocks_from_pdf_pages(pages, edges(pages))) == [f"Rules for {w}." for w in WORDS]


def test_pdf_footer_with_a_page_number_that_starts_again_is_dropped():
    """Each policy of the file has its own pages 1 and 2. "2 Riverside Clinic" was a section."""
    pages = [f"Rules for {w}.\n{n} Riverside Clinic" for w, n in zip(WORDS, "1212", strict=True)]
    assert texts(blocks_from_pdf_pages(pages, edges(pages))) == [
        *[f"Rules for {word}." for word in WORDS],
        "2 Riverside Clinic",
    ]


def test_pdf_footer_with_a_date_is_kept_only_once():
    """The 2 is no page number, though it could be from page 2 on."""
    pages = [f"Rules for {letter},\nRevised 2/11/2026" for letter in "abcdef"]
    assert texts(blocks_from_pdf_pages(pages, edges(pages)))[1:3] == [
        "Rules for b,",
        "Rules for c,",
    ]
    assert texts(blocks_from_pdf_pages(pages, edges(pages))).count("Revised 2/11/2026") == 1


@pytest.mark.parametrize(
    "last_lines",
    [
        ["30 Tablets in all", "20 Tablets in all", "10 Tablets in all"],  # numbers of no page
        ["1 Records", "2 Records"],
        ["Ask us.", "Call us.", "2 Records", "1 Records", "2 Records"],
    ],
)
def test_pdf_last_lines_that_start_with_a_number_are_not_one_footer(last_lines):
    pages = [f"Rules for {w}.\n{line}" for w, line in zip("abcdef", last_lines, strict=False)]
    found = " ".join(texts(blocks_from_pdf_pages(pages, edges(pages))))
    assert [line for line in last_lines if line not in found] == []


def test_pdf_footer_is_kept_only_once_even_if_its_number_starts_again_on_the_last_page():
    pages = [
        f"Rules for {w}.\n{n} Riverside Clinic" for w, n in zip("abcdef", "123451", strict=True)
    ]
    found = texts(blocks_from_pdf_pages(pages, edges(pages)))
    assert sum("Riverside Clinic" in text for text in found) == 1


def test_pdf_a_step_that_has_the_number_of_its_page_is_not_a_footer():
    """The third step of sections 1 to 4, each at the bottom of a page. They were in no passage."""
    pages = [f"{n} In {word}\nBe quick.\n{n}.3 Tell the nurse" for n, word in enumerate(WORDS, 1)]
    assert [text for _, text in passages(pages, edges(pages))] == [
        f"Be quick.\n\n{n}.3 Tell the nurse" for n in range(1, 5)
    ]


def test_pdf_page_numbers_that_start_with_the_chapter_are_dropped():
    pages = [f"Rules for {word}.\nChapter 7.{n}" for n, word in enumerate(WORDS, start=1)]
    assert texts(blocks_from_pdf_pages(pages, edges(pages))) == [
        *[f"Rules for {word}." for word in WORDS],
        "Chapter 7.4",
    ]


def test_pdf_a_number_at_the_edge_that_cannot_be_the_page_is_kept():
    """A price list printed with narrow margins, one price on each line."""
    pages = [
        f"Copies of {w}\n{price}" for w, price in zip(WORDS, ("25", "40", "15", "9"), strict=True)
    ]
    held = " ".join(text for _, text in passages(pages, edges(pages)))
    assert held.split()[3::4] == ["25", "40", "15", "9"]


def test_pdf_drops_a_header_that_says_nothing_new():
    pages = [f"DRESS CODE\nBody about {word}." for word in WORDS]
    pages[0] = "Acme Health\nThis dress code is for all staff.\nBody about alpha."
    blocks = blocks_from_pdf_pages(pages, edges(pages))
    assert not [text for text in texts(blocks) if "DRESS" in text]


def test_pdf_revision_note_at_the_end_of_every_page_still_marks_the_end_of_a_title():
    pages = [
        f"Body about {word}.\n20.{n} - Services Given\nIn {word}\n(Rev. 1, Issued: 01-01-24)"
        for n, word in enumerate(WORDS, start=1)
    ]
    blocks = blocks_from_pdf_pages(pages, edges(pages))
    assert [b.text for b in blocks if b.heading_level] == [
        f"20.{n} - Services Given In {word}" for n, word in enumerate(WORDS, start=1)
    ]


def test_pdf_header_that_is_kept_is_not_a_section():
    pages = [f"ACME HEALTH CLINIC\nBody about {word}." for word in WORDS]
    blocks = blocks_from_pdf_pages(pages, edges(pages))
    assert [b for b in blocks if b.heading_level is not None] == []


def test_pdf_drops_all_lines_of_a_header_and_a_footer():
    pages = [
        f"Acme Health\n\nPolicy {n}-3\nBody about {word}.\n\nInternal use\nPage {n} of 4\n"
        for n, word in enumerate(WORDS, start=1)
    ]
    margins = [f"Acme Health\n\nPolicy {n}-3\n\n\nInternal use\nPage {n} of 4" for n in range(1, 5)]
    result = texts(blocks_from_pdf_pages(pages, margins))
    assert [text for text in result if "about" in text] == [f"Body about {w}." for w in WORDS]
    assert [text for text in result if "about" not in text] == [
        "Acme Health",
        "Policy 4-3",
        "Internal use",
    ]


def test_pdf_keeps_a_step_that_repeats_inside_the_pages():
    """A header or footer touches the edge of the page. This step was in the list for inpatients
    and again in the one for outpatients, on two of four pages, and was in no passage."""
    step = "a. Confirm the order for the specimen."
    pages = [f"Patient Identification {n}\nIn {word}:\n{step}" for n, word in enumerate(WORDS)]
    pages = [f"{page}\nb. Label it, {word}." for page, word in zip(pages, WORDS, strict=True)]
    assert sum(step in text for text in texts(blocks_from_pdf_pages(pages, margins=pages))) == 4


@pytest.mark.parametrize("page", ["Leave\nPage 2 of 9\nAsk first.", "Leave\nAsk first.\nPage 2"])
def test_pdf_drops_page_number_lines(page):
    """Some forms have them in a box together with the subject and the date."""
    assert texts(blocks_from_pdf_pages([page])) == ["Leave Ask first."]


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


def test_html_keeps_text_that_is_in_no_paragraph():
    """A small heading or a caption can say who a rule is for."""
    html = """
        <main><h2>Leave</h2><h5>Part-time staff only</h5><p>Two days a year.</p>
        <table><caption>Full-time staff</caption><tr><th>1 year</th><td>10 days</td></tr></table>
        <dl><dt>Lost badge</dt><dd>Front desk</dd></dl>
        <details><summary>May we leave a message?</summary><p>Yes.</p></details>
        <div>Call <b>before 7 am</b> on the day.</div><div>A note is needed.</div></main>
    """
    assert texts(blocks_from_html(html)) == [
        "Leave",
        "Part-time staff only",
        "Two days a year.",
        "Full-time staff",
        "1 year | 10 days",
        "Lost badge",
        "Front desk",
        "May we leave a message?",
        "Yes.",
        "Call before 7 am on the day.",
        "A note is needed.",
    ]


def test_html_small_headings_and_headings_in_a_box_open_no_section():
    """Nothing says where such a section ends, so the rest of the page would be filed under it."""
    html = """
        <main><h2>Oxygen</h2><h5>See also</h5><p>The price list.</p>
        <aside><h3>Warning</h3>Never near an open flame.</aside><p>Use 2 liters.</p></main>
    """
    result = blocks_from_html(html)
    assert [b.text for b in result if b.heading_level is not None] == ["Oxygen"]
    assert texts(result)[1:] == [
        "See also",
        "The price list.",
        "Warning",
        "Never near an open flame.",
        "Use 2 liters.",
    ]


@pytest.mark.parametrize("link", ["tel:+15550100", "mailto:desk@example.org"])
def test_html_phone_number_or_address_in_a_footer_is_no_menu(link):
    html = f'<body><p>Sign in.</p><footer><a href="{link}">Call or write</a></footer></body>'
    assert texts(blocks_from_html(html)) == ["Sign in.", "Call or write"]


def test_html_title_in_the_header_of_an_article_is_a_heading():
    html = "<main><header><h1>Opioid safety</h1></header><p>Offer naloxone.</p></main>"
    assert blocks_from_html(html)[0] == Block("Opioid safety", None, 1)


def test_html_text_around_a_paragraph_stays_in_order():
    html = "<main><div>Before<p>Inside.</p>After<!-- a note to the web team --></div></main>"
    assert texts(blocks_from_html(html)) == ["Before", "Inside.", "After"]


def test_html_file_without_any_markup_is_read():
    assert texts(blocks_from_html("Sign in at the front desk.")) == ["Sign in at the front desk."]


def test_html_items_with_the_same_words_are_all_kept():
    html = "<main><div>Same day</div><div>Same day</div><ul><li>Yes</li><li>Yes</li></ul></main>"
    assert texts(blocks_from_html(html)) == ["Same day", "Same day", "Yes", "Yes"]


def test_html_list_item_with_a_list_inside_is_one_block():
    html = "<main><ul><li>Bring <ul><li>a photo ID</li><li>the form</li></ul></li></ul></main>"
    assert texts(blocks_from_html(html)) == ["Bring a photo ID the form"]


def test_html_keeps_a_warning_box_and_drops_a_menu():
    html = """
        <main><aside><h2>On this page</h2><a href="#a">Doses and storage</a></aside>
        <p>Use 2 liters.</p><aside>Never near an open flame. <a href="x">More</a></aside></main>
    """
    assert texts(blocks_from_html(html)) == ["Use 2 liters.", "Never near an open flame. More"]


def test_html_page_that_is_one_big_form_is_read():
    """Older intranet systems wrap the whole page in a form."""
    html = """
        <body><form><select><option>English</option></select>
        <h1>Visitors</h1><p>Sign in.</p></form></body>
    """
    assert texts(blocks_from_html(html)) == ["Visitors", "Sign in."]


def test_html_only_the_article_of_a_page_is_read():
    html = "<body><ul><li>Lunch menu</li></ul><article><p>Shoes.</p></article></body>"
    assert texts(blocks_from_html(html)) == ["Shoes."]


def test_html_menu_that_is_no_nav_element_is_dropped():
    html = '<body><div role="navigation"><p>Staff site</p></div><p>Sign in.</p></body>'
    assert texts(blocks_from_html(html)) == ["Sign in."]


def test_html_heading_made_of_several_elements_is_one_heading():
    html = "<main><h2><div>Late</div><div>arrivals</div></h2></main>"
    assert blocks_from_html(html) == [Block("Late arrivals", None, 2)]


def test_html_page_with_several_articles_is_read_to_the_end():
    html = "<body><article><p>Shoes.</p></article><article><p>Phones.</p></article></body>"
    assert texts(blocks_from_html(html)) == ["Shoes.", "Phones."]


def test_html_header_and_footer_of_a_plain_page_are_kept_unless_they_are_menus():
    html = """
        <body><header><a href="/">Home</a> <a href="/f">Forms</a></header>
        <header><h1>Visitors</h1>Effective May 1</header><p>Sign in.</p>
        <footer>Approved by Dr. Lee</footer></body>
    """
    result = texts(blocks_from_html(html))
    assert result == ["Visitors", "Effective May 1", "Sign in.", "Approved by Dr. Lee"]


def test_html_table_used_for_the_layout_of_a_page_keeps_its_headings():
    html = """
        <body><table><tr><td>Staff site</td><td><h2>Visitors</h2><p>Sign in.</p>
        <table><tr><td>Monday</td><td>9 to 5</td></tr></table></td></tr></table></body>
    """
    result = blocks_from_html(html)
    assert texts(result) == ["Staff site", "Visitors", "Sign in.", "Monday | 9 to 5"]
    assert result[1].heading_level == 2


def test_html_file_saved_by_an_older_word_keeps_its_symbols(tmp_path):
    """Read as UTF-8 it would say "Give \ufffd tablet"."""
    html = """
        <html><head><meta http-equiv=Content-Type content="text/html; charset=windows-1252"></head>
        <body><p>Keep at 36\u00b0F to 46\u00b0F. Give \u00bd tablet.</p></body></html>
    """
    path = tmp_path / "medicine.html"
    path.write_bytes(html.encode("windows-1252"))
    assert texts(extract(path, "html")) == ["Keep at 36\u00b0F to 46\u00b0F. Give \u00bd tablet."]


def test_html_drops_back_to_top_and_last_updated_boilerplate():
    html = (
        "<main><p>Real content.</p><p>Back to Top</p>"
        "<p>This page was last updated on some date.</p></main>"
    )
    assert texts(blocks_from_html(html)) == ["Real content."]


def test_html_drops_the_buttons_of_a_page_and_keeps_its_dates():
    html = """
        <main><p>Real content.</p><div><button>View Larger</button> <a>Download</a></div>
        <div>Facebook LinkedIn Twitter Syndicate</div><div>Updated: October 7, 2026</div>
        <h2>Get Email Updates</h2><p>Staff get email updates about recalls.</p>
        <div>Download the consent form and sign it.</div></main>
    """
    assert texts(blocks_from_html(html)) == [
        "Real content.",
        "Updated: October 7, 2026",
        "Staff get email updates about recalls.",
        "Download the consent form and sign it.",
    ]


def test_pdf_loose_headings_become_text_in_a_numbered_document():
    sections = [f"{n} Section {chr(64 + n)}\nSome body text." for n in range(1, 6)]
    numbered = "\n".join(sections)
    blocks = blocks_from_pdf_pages([numbered + "\nHCPCS\nA table row of codes."])
    assert Block("HCPCS", 1, 1) not in blocks
    assert any(block.text.startswith("HCPCS") and block.heading_level is None for block in blocks)


@pytest.mark.parametrize("titles", [["SCOPE", "RECORDS"], ["Scope:", "Records:"]])
def test_pdf_titles_without_a_number_stay_headings_if_only_their_parts_are_numbered(titles):
    """No "2 Scope" stands above "2.1 Staff", so the line in capitals is the title."""
    parts = [["2.1 Staff", "2.2 Patients", "2.3 Visitors"], ["3.1 Paper", "3.2 Fax"]]
    lines = ["PURPOSE", "To be safe."]
    for title, names in zip(titles, parts, strict=True):
        lines += [title, *(line for name in names for line in (name, "See the list."))]
    assert [path for path, _ in passages(["\n".join(lines)])] == [
        "PURPOSE",
        *(f"{titles[0]} > {name}" for name in parts[0]),
        *(f"{titles[1]} > {name}" for name in parts[1]),
    ]


def test_pdf_loose_headings_are_text_in_a_chapter_whose_number_is_in_front_of_all_sections():
    """As in the program integrity manual: "3.1", "3.2" and no "3", which is the whole file."""
    sections = "\n".join(f"3.{n} Section {letter}\nText." for n, letter in enumerate("ABCDE", 1))
    found = passages([f"{sections}\nHCPCS\nA table of codes."])
    assert found[-1] == ("3.5 Section E", "Text.\n\nHCPCS\n\nA table of codes.")


def test_pdf_loose_headings_stay_headings_without_a_numbered_outline():
    blocks = blocks_from_pdf_pages(["POLICY STATEMENT\nBody text."])
    assert blocks[0].heading_level == 1


@pytest.mark.parametrize(
    "rows",
    [
        "1.0 First version\n1.1 New numbers\n1.2 Gloves added\n1.3 New address\n1.4 Review",
        "1. Call\n1.1 Use the script\n1.2 Leave no message\n2. Look\n2.1 Name\n2.2 Birthday\n"
        "2.3 Doctor",
    ],
    ids=["versions", "steps"],
)
def test_pdf_loose_headings_stay_headings_if_the_numbers_are_those_of_a_table_or_of_steps(rows):
    """Such rows have no text of their own below."""
    found = passages([f"PURPOSE\nTo be safe.\nPROCEDURE\n{rows}\nRECORDS\nKeep the log."])
    assert (found[0], found[-1]) == (("PURPOSE", "To be safe."), ("RECORDS", "Keep the log."))


def test_pdf_table_of_contents_entries_without_dot_leaders_are_dropped():
    toc = "10 Scope\n20 Billing\n30 Services Given in the Home of the Patient by a Visiting\nNurse"
    body = [
        *("10 Scope", "Real scope text.", "20 Billing", "Real billing text."),
        *("30 Services Given in the Home of the Patient by a Visiting Nurse", "Nursing text."),
    ]
    assert texts(blocks_from_pdf_pages([toc, "\n".join(body)])) == body


def passages(pages: list[str], margins: list[str] | None = None) -> list[tuple[str, str]]:
    """What a search can find: the section path and the text of each passage."""
    chunks = chunk_blocks(blocks_from_pdf_pages(pages, margins), "Policy")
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


SHARPS = "SHARPS INJURIES\n1 Purpose\nSafety.\n2 Records\nKeep reports for 30 years."
VISITORS = "1 Purpose\nTo know who is here.\n2 Records\nKeep the book for 1 year."


def test_pdf_sections_of_a_file_with_several_policies_are_filed_under_their_title():
    """The title of the next policy at the end of the one before would turn its rule around:
    "Keep reports for 30 years. VISITOR SIGN-IN"."""
    assert passages([f"{SHARPS}\nVISITOR SIGN-IN\n{VISITORS}"]) == [
        ("SHARPS INJURIES > 1 Purpose", "Safety."),
        ("SHARPS INJURIES > 2 Records", "Keep reports for 30 years."),
        ("VISITOR SIGN-IN > 1 Purpose", "To know who is here."),
        ("VISITOR SIGN-IN > 2 Records", "Keep the book for 1 year."),
    ]


@pytest.mark.parametrize(
    "introduction",
    [
        "They keep a book.",
        "Effective May 2026\n\nThey keep a book.\n\nIt is at the front desk.",
        "---They keep a book.",
    ],
    ids=["one paragraph", "three paragraphs", "on the next page"],
)
def test_pdf_the_introduction_of_a_policy_is_filed_under_its_title(introduction):
    """It was filed under the last section of the policy before, together with the title."""
    pages = f"{SHARPS}\nVISITOR SIGN-IN\n{introduction}\n{VISITORS}".split("---")
    assert passages(pages)[1:-1] == [
        ("SHARPS INJURIES > 2 Records", "Keep reports for 30 years."),
        ("VISITOR SIGN-IN", introduction.strip("-")),
        ("VISITOR SIGN-IN > 1 Purpose", "To know who is here."),
    ]


@pytest.mark.parametrize("above", ["Visitor sign-in", "", None])
def test_pdf_a_policy_without_a_title_in_capitals_is_not_filed_under_the_one_before(above):
    """None: it starts on the next page, and the capitals above are the end of the one before."""
    spills = "SPILLS\n1 Purpose\nTo keep the floor dry.\n2 Records\nWrite it in the log."
    first = f"{spills}\n{SHARPS}\n{'NEVER RECAP A NEEDLE' if above is None else above}"
    found = passages([first, VISITORS] if above is None else [f"{first}\n{VISITORS}"])
    assert [section for section, _ in found] == [
        "SPILLS > 1 Purpose",
        "SPILLS > 2 Records",
        "SHARPS INJURIES > 1 Purpose",
        "SHARPS INJURIES > 2 Records",
        "1 Purpose",
        "2 Records",
    ]
    assert not [text for _, text in found if text != text.strip()]


def test_pdf_a_line_in_capitals_far_above_a_section_is_not_the_title_of_its_policy():
    notice = "\n\n".join(["NOTICE", *(f"Rule {letter} is new." for letter in "abcdef")])
    spills = "SPILLS\n1 Purpose\nTo keep the floor dry.\n2 Records\nWrite it in the log."
    found = passages([f"{spills}\n{SHARPS}\n{notice}\n{VISITORS}"])
    assert [section for section, _ in found][-2:] == ["1 Purpose", "2 Records"]


def test_pdf_a_section_with_steps_is_not_the_title_of_the_policy():
    """ "PROCEDURE" stands above a line 1 as well, but in every policy of the file."""
    page = "\n".join(
        f"PROCEDURE\n1 Call {who} Nurse\n2 Write it down Nurse\nRECORDS\nKeep the {who} log."
        for who in ("Kim", "Lee")
    )
    assert [path for path, _ in passages([page])] == ["Policy", "RECORDS"] * 2


def test_pdf_policies_whose_sections_are_numbered_1_0_are_filed_under_their_title():
    names = ["SPILLS", "VISITORS", "LOST KEYS"]
    page = "\n".join(f"{n}\n1.0 Purpose\nWhy {n}.\n2.0 Records\nKeep {n}." for n in names)
    assert [section for section, _ in passages([page])] == [
        f"{name} > {section}" for name in names for section in ("1.0 Purpose", "2.0 Records")
    ]


def test_pdf_parts_of_a_section_numbered_1_0_are_filed_under_it():
    page = "1.0 Records\nTwo years.\n1.1 Sign the log\n2.0 Procedure\n2.1 At the desk\nLock it."
    assert passages([page]) == [
        ("1.0 Records", "Two years.\n\n1.1 Sign the log"),
        ("2.0 Procedure > 2.1 At the desk", "Lock it."),
    ]


def test_pdf_a_title_named_by_the_contents_stands_even_if_it_is_not_right_above_the_sections():
    contents = "Contents\nSPILLS ........ 2\nSHARPS INJURIES ........ 3\nVISITOR SIGN-IN ........ 4"
    spills = "SPILLS\n1 Purpose\nTo keep the floor dry.\n2 Records\nWrite it in the log."
    found = passages(
        [contents, spills, SHARPS, f"VISITOR SIGN-IN\nIn force since May.\n{VISITORS}"]
    )
    assert [section for section, _ in found][-3:] == [
        "VISITOR SIGN-IN",
        "VISITOR SIGN-IN > 1 Purpose",
        "VISITOR SIGN-IN > 2 Records",
    ]


@pytest.mark.parametrize("codes", ["", "\nCodes for the form:\n1 Medical care\n2 Surgery"])
def test_pdf_one_line_in_capitals_over_a_first_section_does_not_make_several_policies(codes):
    """As in the billing manual, where the end of a column heading stands above such a list."""
    found = passages([SHARPS + codes])
    assert not [section for section, _ in found if "SHARPS" in section]
    assert "SHARPS INJURIES" in found[0][1]


def test_pdf_steps_that_two_procedures_share_are_not_a_contents_list():
    """They come again in one piece. Between the entries of a contents list there is text later."""
    shared = ["2.2 Tell the charge nurse", "2.3 Fill in an incident report"]
    procedures = [
        ("Someone is on the floor.", "2.1 Do not move the patient", "Keep the form for 7 years."),
        ("A used needle breaks the skin.", "2.1 Wash the wound", "Keep the log for 5 years."),
    ]
    pages = [
        "\n".join(["1 When", when, "2 What to do", first, *shared, "3 Records", records])
        for when, first, records in procedures
    ]
    assert passages(pages) == [
        passage
        for when, first, records in procedures
        for passage in (
            ("1 When", when),
            ("2 What to do", "\n\n".join([first, *shared])),
            ("3 Records", records),
        )
    ]


CALL, FORM = "She calls the exposure line.\n", "Use the blue form.\n"


@pytest.mark.parametrize(("after_1_2", "after_1_3"), [(CALL, ""), ("", FORM), (CALL, FORM)])
def test_pdf_shared_steps_stay_in_the_first_procedure_if_the_second_has_remarks(
    after_1_2, after_1_3
):
    """They were dropped as a contents list, with the title "2 Records" that comes after them. No
    entry of a contents list has a sentence under it, and none stand side by side later on."""
    fall = (
        "1 What to do\n1.1 Call for help\n1.2 Tell the charge nurse\n"
        "1.3 Fill in an incident report\n2 Records\nThe form is kept for 7 years."
    )
    needle = (
        f"1 What to do\n1.1 Wash the wound\n1.2 Tell the charge nurse\n{after_1_2}"
        f"1.3 Fill in an incident report\n{after_1_3}2 Records\nThe log is kept for 5 years."
    )
    assert passages([fall, needle])[:2] == [
        (
            "1 What to do",
            "1.1 Call for help\n\n1.2 Tell the charge nurse\n\n1.3 Fill in an incident report",
        ),
        ("2 Records", "The form is kept for 7 years."),
    ]


def test_pdf_shared_steps_right_before_the_next_section_stay_in_the_first_procedure():
    steps = ["1.1 Call the patient", "1.2 Wash your hands", "1.3 Sign the log"]
    first = "\n".join(["1 Visits", "Be on time.", *steps, "2 Records", "Two years."])
    with_remarks = "\n".join(f"{step}\nSee the poster." for step in steps)
    assert passages([first, f"1 Calls\nBe kind.\n{with_remarks}\n2 Hours\nNone."])[:2] == [
        ("1 Visits", "\n\n".join(["Be on time.", *steps])),
        ("2 Records", "Two years."),
    ]


def test_pdf_ten_steps_that_two_procedures_share_are_not_a_contents_list():
    steps = "\n".join(f"1.{n} {word}" for n, word in enumerate(["Rinse", "Dry"] * 5, start=1))
    pages = [f"1 {title}\nBe quick.\n{steps}\n2 Records\nNone." for title in ("Falls", "Burns")]
    assert [text.count("Rinse") for _, text in passages(pages)] == [5, 0, 5, 0]


def test_pdf_shared_steps_stay_if_only_some_of_them_come_again_side_by_side():
    steps = ["1.1 Call the patient", "1.2 Wash your hands", "1.3 Sign the log"]
    pages = [
        "1 Visits\nBe on time.",
        "\n".join([*steps, "2 Records", "Kept for two years"]),
        "\n".join(["1 Calls", "Be kind.", *steps[:2], "Use soap.", steps[2], "2 Hours", "None."]),
    ]
    assert passages(pages)[0] == ("1 Visits", "\n\n".join(["Be on time.", *steps]))


def test_pdf_a_long_contents_list_is_dropped_even_if_a_sentence_introduces_it():
    titles = [f"{n} {word}" for n, word in enumerate(["Care", "Costs"] * 5, start=1)]
    contents = "\n".join(["This manual has ten parts.", *titles])
    body = "\n".join(f"{title}\nRules." for title in titles)
    assert passages([contents, body])[0] == ("Policy", "This manual has ten parts.")


def test_pdf_a_long_contents_list_is_dropped_even_if_a_section_has_no_text():
    """Its title and the next stand side by side in the text as well."""
    titles = [f"{n} {word}" for n, word in enumerate(["Care", "Costs"] * 6, start=1)]
    body = [f"{title}\nRules." for title in titles]
    body[4] = titles[4]
    assert passages(["\n".join(titles), "\n".join(body)])[0] == ("1 Care", "Rules.")


def test_pdf_contents_list_with_an_entry_that_ends_with_a_full_stop_is_dropped():
    """It is not a sentence next to the steps of a procedure."""
    titles = [
        "1 Purpose",
        "2 Scope",
        "3 Training",
        "4 Requests (ADR)",
        "5 Fees",
        "6 Forms",
        "7 Keys",
    ]
    contents = "\n".join(titles).replace("(ADR)", "(ADR).")
    found = passages([contents, "\n".join(f"{title}\nRules." for title in titles)])
    assert found == [("Policy", "4 Requests (ADR)."), *[(title, "Rules.") for title in titles]]


def test_pdf_contents_list_is_dropped_if_every_section_has_one_part():
    """ "1 Purpose" and "1.1 Staff" stand side by side in the text as well."""
    contents = "1 Purpose\n1.1 Staff\n2 Records\n2.1 Paper"
    body = "This is new.\n1 Purpose\n1.1 Staff\nAll of us.\n2 Records\n2.1 Paper\nKeep it."
    assert passages([contents, body]) == [
        ("Policy", "This is new."),
        ("1 Purpose > 1.1 Staff", "All of us."),
        ("2 Records > 2.1 Paper", "Keep it."),
    ]


def test_pdf_two_headings_in_a_row_are_not_a_contents_list():
    """Another policy may have a sentence between the same two."""
    needles = "2 Procedure\n2.1 Reporting\n\u2022 Tell us about needles"
    badges = "2 Procedure\nFor all staff.\n2.1 Reporting\nTell us about badges."
    assert passages([needles, badges]) == [
        ("2 Procedure > 2.1 Reporting", "\u2022 Tell us about needles"),
        ("2 Procedure", "For all staff."),
        ("2 Procedure > 2.1 Reporting", "Tell us about badges."),
    ]


def test_pdf_the_same_sentences_in_every_policy_of_a_file_are_not_a_contents_list():
    policy = "1 Purpose\nTo keep everyone safe.\n2 Scope\nThis applies to all staff."
    assert len(passages([policy, policy])) == 4


def test_pdf_sentences_that_another_policy_has_too_stay_in_the_first_one():
    first = "1 Purpose\nTo keep everyone safe.\n2 Scope\nAll staff."
    second = "1 Purpose\nFor patients.\nTo keep everyone safe.\n2 Scope\nAlso cleaners.\nAll staff."
    assert passages([first, second])[:2] == [
        ("1 Purpose", "To keep everyone safe."),
        ("2 Scope", "All staff."),
    ]


def test_pdf_a_section_continued_on_the_next_page_keeps_its_first_part():
    title = "2.1 Responsibilities of the Infection Control Committee"
    pages = [f"{title}\nReport every needlestick.", f"{title} (continued)\nMeet every month."]
    assert passages(pages) == [
        (title, "Report every needlestick."),
        (f"{title} (continued)", "Meet every month."),
    ]


def test_pdf_titles_numbered_as_word_does_are_headings():
    """ "3. Children" after 2.2 is a section of its own, or its rules would stand under 2.2."""
    page = [
        *("1. Purpose", "To keep everyone safe.", "2. Visiting hours"),
        *("2.1 Weekdays", "From 9 am to 7 pm.", "2.2 Weekends", "From 10 am to 4 pm."),
        *("3. Children", "They come with an adult.", "4. ANIMALS", "Service animals only."),
    ]
    assert passages(["\n".join(page)]) == [
        ("1. Purpose", "To keep everyone safe."),
        ("2. Visiting hours > 2.1 Weekdays", "From 9 am to 7 pm."),
        ("2. Visiting hours > 2.2 Weekends", "From 10 am to 4 pm."),
        ("3. Children", "They come with an adult."),
        ("4. ANIMALS", "Service animals only."),
    ]


STEPS = ["1. Put on gloves", "2. Cover the spill", "3. Throw the towel away"]


@pytest.mark.parametrize(
    ("lines", "titles"),
    [
        # A list starts at 1 and goes on from its own last step, a title from the last section.
        (
            ["2.1 Small", *STEPS, "3. Records", "Keep them.", "4. Questions", "Ask us."],
            ["2.1 Small", "3. Records", "4. Questions"],
        ),
        (
            ["2.1 Small", *STEPS[:2], "2.2 Large", "Call us.", "3. Records", "Keep them."],
            ["2.1 Small", "2.2 Large", "3. Records"],
        ),
        # "3. Records" could be the third step here, but no other section 3 comes after it.
        (
            ["2.1 Small", *STEPS[:2], "3. Records", "Keep them.", "4. Questions", "Ask us."],
            ["2.1 Small", "3. Records", "4. Questions"],
        ),
        (
            ["2.1 Small", *STEPS[:2], "3. Records", "3.1 Paper", "Keep it."],
            ["2.1 Small", "3. Records", "3.1 Paper"],
        ),
        (
            ["2.1 Small", *STEPS[:2], "3. Records", "Two lists:", "1. Falls", "2. Burns"],
            ["2.1 Small", "3. Records"],
        ),
        (
            ["2.1 Small", *STEPS[:2], "3. Records", "1. Sign the log", "2. File it"],
            ["2.1 Small", "3. Records"],
        ),
        # The third step has a remark. The section with its number is still to come, or section 2
        # goes on.
        (
            ["2.1 Small", *STEPS, "Use the red bin.", "3. Records", "Keep them."],
            ["2.1 Small", "3. Records"],
        ),
        (
            ["2.1 Small", *STEPS, "Use the red bin.", "4. Wash", "2.2 Large", "Call us."],
            ["2.1 Small", "2.2 Large"],
        ),
        (
            ["2.1 Small", *STEPS, "In a bag.", "4. Wash", "5. Dry", "3. Records", "Keep them."],
            ["2.1 Small", "3. Records"],
        ),
        # The last steps of the last section.
        (["2.1 Small", *STEPS], ["2.1 Small"]),
        (["2.1 Small", *STEPS, "4. Wash your hands"], ["2.1 Small"]),
        # The last step of the last section, right before the next policy in the file.
        (
            ["2.1 Small", *STEPS, "VISITORS", "1. Policy", "Ask for the badge."],
            ["2.1 Small", "VISITORS", "1. Policy"],
        ),
        # A remark in capitals does not make the next step the first section of a policy.
        (
            ["2.1 Small", *STEPS, "NO BLEACH", "4. Wash", "With soap.", "3. Records", "Keep them."],
            ["2.1 Small", "NO BLEACH", "3. Records"],
        ),
    ],
)
def test_pdf_steps_of_a_list_are_not_titles_in_a_file_that_numbers_titles_the_same_way(
    lines, titles
):
    blocks = blocks_from_pdf_pages(["\n".join(["1. Scope", "All rooms.", "2. Spills", *lines])])
    assert [b.text for b in blocks if b.heading_level] == ["1. Scope", "2. Spills", *titles]


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [*STEPS, "4. Wash your hands"],
        [*STEPS[:2], "2.1 Large", "Call us."],
    ],
)
def test_pdf_a_title_with_nothing_under_it_is_not_a_step(lines):
    """No list comes before it, or one that went further, or a section has begun since."""
    page = ["1. Scope", *STEPS[:1], "2. Dry the floor", "2. Spills", "Be quick.", *lines]
    page += ["3. Reserved", "4. Records", "4.1 Paper", "Keep it."]
    assert passages(["\n".join(page)])[-1] == ("4. Records > 4.1 Paper", "Keep it.")


def test_pdf_a_step_with_the_words_of_an_earlier_title_is_a_step_if_its_section_goes_on():
    page = [
        *(
            "1. Scope",
            "1.1 Who",
            "All.",
            "2. Sign the log",
            "Daily.",
            "VISITORS",
            "1. Policy",
            "Ask.",
        ),
        *(
            "2. Badges",
            "2.1 Day",
            "Blue.",
            "1. Write the name",
            "2. Sign the log",
            "2.2 Night",
            "Red.",
        ),
    ]
    assert passages(["\n".join(page)])[-2:] == [
        ("2. Badges > 2.1 Day", "Blue. 1. Write the name 2. Sign the log"),
        ("2. Badges > 2.2 Night", "Red."),
    ]


def test_pdf_a_section_goes_on_from_its_part_if_its_title_was_not_recognised():
    page = [
        *("1. Scope", "1.1 Who", "All staff.", "2. Records of the clinic, on paper."),
        *("2.1 Charts", "Seven years.", "3. Forms", "Use the blue ones."),
    ]
    assert passages(["\n".join(page)])[-1] == ("3. Forms", "Use the blue ones.")


def test_pdf_a_step_that_goes_on_in_the_next_line_is_not_a_title():
    page = [
        *("1. Scope", "All rooms.", "2. Spills", "2.1 Small spills", "Use a towel."),
        *("3. Large spills are left to the people who", "clean the building."),
    ]
    assert passages(["\n".join(page)])[-1] == (
        "2. Spills > 2.1 Small spills",
        "Use a towel. 3. Large spills are left to the people who clean the building.",
    )


def test_pdf_the_next_policy_in_a_file_starts_with_the_same_numbered_title():
    pages = [
        "1. Purpose\nSafety.\n2. Hours\n2.1 Weekdays\nFrom 9 to 7.",
        "1. Purpose\nPrivacy.\n2. Calls\nAsk for the date of birth.",
    ]
    assert passages(pages) == [
        ("1. Purpose", "Safety."),
        ("2. Hours > 2.1 Weekdays", "From 9 to 7."),
        ("1. Purpose", "Privacy."),
        ("2. Calls", "Ask for the date of birth."),
    ]


@pytest.mark.parametrize(
    ("below_the_title", "policy"),
    [
        ("\n", "REFRIGERATOR LOG > "),
        ("\nMay 2026\nOwner: Dana\n", "REFRIGERATOR LOG > "),
        ("\f", ""),
    ],
)
def test_pdf_the_next_policy_in_a_file_starts_at_1_under_its_title_in_capitals(
    below_the_title, policy
):
    """Its first section has another name here. The whole policy was text of "3. Records". If the
    title is the last line of a page, the policy at least does not get the name of the first."""
    sharps = (
        "SHARPS INJURIES\n1. Purpose\n1.1 Who\nAll.\n2. Procedure\nWash.\n3. Records\n30 years."
    )
    log = "1. Policy\nRead the thermometer.\n2. Records\nThree years."
    found = passages(f"{sharps}\nREFRIGERATOR LOG{below_the_title}{log}".split("\f"))
    assert found[-2:] == [
        (f"{policy}1. Policy", "Read the thermometer."),
        (f"{policy}2. Records", "Three years."),
    ]


def test_pdf_steps_under_a_word_in_capitals_do_not_start_a_policy():
    page = [
        *("1. Purpose", "1.1 Who", "All staff.", "2. Procedure", "Be quick.", "RIGHT AWAY"),
        *("1. Wash the wound", "2. Tell the charge nurse", "3. Records", "Keep the log."),
    ]
    assert [section for section, _ in passages(["\n".join(page)])] == [
        "1. Purpose > 1.1 Who",
        "2. Procedure",
        "RIGHT AWAY",
        "3. Records",
    ]


def test_pdf_a_list_further_down_under_a_word_in_capitals_does_not_start_a_policy():
    page = [
        *("1. Purpose", "1.1 Who", "All staff.", "2. Procedure", "Be quick.", "RIGHT AWAY"),
        *("Stop.", "Look.", "Ask.", "1. Wash the wound", "Use soap.", "2. Dry it", "3. Records"),
    ]
    found = passages(["\n".join([*page, "Keep the log."])])
    assert [section for section, _ in found][2:] == ["RIGHT AWAY", "3. Records"]


@pytest.mark.parametrize(
    "lines",
    [
        ["2 Spills", "2.1 Small spills", "Use a towel.", "3. Large spills", "Call for help."],
        ["1. Read this first", "1 Purpose", "Safety.", "2 Spills", "Use a towel."],
        ["1. Read this first", "1 Purpose", "1.1 Staff", "All.", "2 Spills", "Use a towel."],
    ],
)
def test_pdf_a_numbered_list_is_text_in_a_file_without_such_titles(lines):
    """Nothing here says that "3." is more than the third step."""
    blocks = blocks_from_pdf_pages(["\n".join(lines)])
    assert not [b.text for b in blocks if b.heading_level and DOTTED_NUMBER.match(b.text)]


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
    result = texts(blocks_from_pdf_pages(pages, edges(pages)))
    assert [text for text in result if "Title Here" in text] == ["Policy 12-3 Title Here Page 4"]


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
    """The contents may word a title differently, so only the section numbers are compared. One
    entry may even be missing further on."""
    contents = "\n".join(f"§489.24({letter}) Standard: Rule {letter}" for letter in "abcdef")
    sections = [(f"§489.24({letter}) Rule {letter}", f"Do {letter}.") for letter in "abcde"]
    body = "\n".join(f"{title}\n{text}" for title, text in sections)
    pages = [contents, f"Surveyors visit the hospital.\n\n{body}"]
    assert passages(pages) == [("Policy", "Surveyors visit the hospital."), *sections]


def test_pdf_a_list_of_regulations_that_is_no_table_of_contents_is_kept():
    """Even if one of them has a section as well."""
    rules = [f"§164.50{n} Privacy rule {n}" for n in range(1, 7)]
    page = "\n".join([*rules, "", "Read them all.", "", rules[0], "Protect the records."])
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
    blocks = blocks_from_pdf_pages(pages, edges(pages))
    assert [b.page for b in blocks if "Weekly Report" in b.text] == [8, 9]  # one for each side
    assert [b for b in blocks if b.heading_level] == []


@pytest.mark.parametrize(
    ("stands_on", "page_count", "is_footer"),
    [
        ({1, 2}, 4, True),  # half of all pages
        ({1, 2}, 5, False),
        ({2, 4, 6}, 7, True),  # all left pages
        ({2, 4, 6}, 10, False),
        ({3, 5, 7, 9}, 9, True),  # all right pages but the cover
        ({5, 7, 9}, 9, False),
        ({3, 5}, 5, False),
    ],
)
def test_pdf_a_line_at_the_edge_is_a_footer_if_enough_pages_have_it(
    stands_on, page_count, is_footer
):
    line = "See the consent form"
    pages = [
        f"Body of page {name}.\n{line if number in stands_on else 'End of ' + name}"
        for number, name in enumerate("abcdefghij"[:page_count], start=1)
    ]
    result = texts(blocks_from_pdf_pages(pages, edges(pages)))
    assert sum(line in text for text in result) == (1 if is_footer else len(stands_on))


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


def test_pdf_a_section_right_below_a_list_of_numbered_lines_is_not_part_of_it():
    items = ["1 Stethoscope", "2 Masks", "3 Airways", "4 Syringes", "5 Blankets"]
    page = ["2.0 Supplies", "Check these:", *items, "3.0 Records", "Keep the checklist."]
    assert passages(["\n".join(page)]) == [
        ("2.0 Supplies", "\n\n".join(["Check these:", *items])),
        ("3.0 Records", "Keep the checklist."),
    ]


def test_pdf_list_of_numbered_codes_stays_text_when_one_of_them_is_also_a_section():
    page = "\n".join(
        ["10.8 - Specialty Codes", "Use them.", *CODES, "End.", CODES[0], "Family care."]
    )
    blocks = blocks_from_pdf_pages([page])
    assert [b.text for b in blocks if b.heading_level] == ["10.8 - Specialty Codes", CODES[0]]


def test_pdf_four_numbered_titles_in_a_row_are_not_yet_a_list():
    page = "1 Purpose\n2 Scope\n3 Definitions\n4 Records\nKeep the sheets."
    assert passages([page])[-1] == ("4 Records", "Keep the sheets.")


def test_pdf_contents_list_is_dropped_when_one_entry_is_worded_differently():
    sections = [(f"{n} Topic {letter}", f"About {letter}.") for n, letter in enumerate("ABCDEF", 1)]
    contents = ["1 Another name", *(title for title, _ in sections[1:])]
    body = [line for section in sections for line in section]
    assert passages(["\n".join(contents), "\n".join(body)]) == [
        ("Policy", "1 Another name"),
        *sections,
    ]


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
    bodies = [f"{title}\nText about {title[-7:]}." for title in contents]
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


def headings(pages: list[str]) -> list[tuple[str, int | None, int]]:
    blocks = blocks_from_pdf_pages(pages)
    return [(b.text, b.page, b.heading_level) for b in blocks if b.heading_level is not None]


def test_pdf_titles_named_by_the_contents_are_headings():
    pages = [
        "Contents\nLate Arrivals ........ 2\nMedication Refills ........ 3",
        "Late Arrivals\nAsk the patient to rebook.",
        "Medication Refills\nAnswered in two days.",
    ]
    assert headings(pages) == [("Late Arrivals", 2, 0), ("Medication Refills", 3, 0)]


def test_pdf_title_is_a_heading_only_on_the_page_the_contents_name():
    """The cover shifts all printed numbers by the same amount. Elsewhere it is a mention."""
    pages = [
        "Staff Handbook",
        "Late Arrivals .... 1\nMedication Refills .... 2\nDress Code .... 3",
        "Late Arrivals\nAsk the patient to rebook. See also\nMedication Refills\nand the schedule.",
        "Medication Refills\nAnswered in two days.",
        "Dress Code\nBadges are worn.",
    ]
    assert headings(pages) == [
        ("Late Arrivals", 3, 0),
        ("Medication Refills", 4, 0),
        ("Dress Code", 5, 0),
    ]


def test_pdf_sections_of_a_handbook_are_filed_under_the_policy_the_contents_name():
    policies = ["Late Arrivals", "Medication Refills", "Dress Code"]
    contents = "\n".join(f"{name} ........ {n}" for n, name in enumerate(policies, start=2))
    pages = [contents] + [
        f"{name}\n1 Purpose\nWhy we have {name}.\n2 Policy\nWhat to do about {name}."
        for name in policies
    ]
    assert passages(pages) == [
        passage
        for name in policies
        for passage in (
            (f"{name} > 1 Purpose", f"Why we have {name}."),
            (f"{name} > 2 Policy", f"What to do about {name}."),
        )
    ]


def test_pdf_sections_stay_side_by_side_when_a_title_of_the_contents_is_not_found():
    """FEES could be a part of Dress Code or the missing "Prices", so nothing is said about it."""
    pages = [
        "Late Arrivals .... 2\nDress Code .... 3\nPrices .... 4",
        "Late Arrivals\nAsk the patient to rebook.",
        "Dress Code\nBadges are worn.",
        "FEES AND CHARGES\nCopies are free.",
    ]
    assert headings(pages) == [
        ("Late Arrivals", 2, 1),
        ("Dress Code", 3, 1),
        ("FEES AND CHARGES", 4, 1),
    ]


def test_pdf_numbered_titles_of_the_contents_keep_their_levels():
    pages = [
        "1 Scope ........ 2\n1.1 Staff ........ 2\n2 Policy ........ 3",
        "1 Scope\nEverybody.\n1.1 Staff\nPaid or not.",
        "2 Policy\nWear a badge.\nEXCEPTIONS\nNone.",
    ]
    assert headings(pages) == [
        ("1 Scope", 2, 1),
        ("1.1 Staff", 2, 2),
        ("2 Policy", 3, 1),
        ("EXCEPTIONS", 3, 1),
    ]


def test_pdf_title_named_by_the_contents_ends_where_the_contents_say():
    """Two lines in capitals are read as one wrapped title, unless we know better."""
    pages = [
        "DRESS CODE ........ 2\nFEES ........ 3",
        "DRESS CODE\nSCOPE\nAll staff.",
        "FEES\nCopies are free.",
    ]
    assert headings(pages)[:2] == [("DRESS CODE", 2, 0), ("SCOPE", 2, 1)]


def test_pdf_contents_may_write_an_ampersand_for_and():
    pages = [
        "Fees & Charges ........ 2\nDress Code ........ 3",
        "Fees and Charges\nFree.",
        "Dress Code\nBadges.",
    ]
    assert headings(pages) == [("Fees and Charges", 2, 0), ("Dress Code", 3, 0)]


def test_pdf_title_named_by_the_contents_may_wrap():
    """Missed, its text would be filed under the section before it."""
    pages = [
        "Late Arrivals ........ 2\nCopies of Medical Records for Patients ........ 2",
        "Late Arrivals\nAsk the patient to rebook.\nCopies of Medical\nRecords for Patients\nFree.",
    ]
    assert passages(pages) == [
        ("Late Arrivals", "Ask the patient to rebook."),
        ("Copies of Medical Records for Patients", "Free."),
    ]


def test_pdf_long_title_named_by_the_contents_is_made_whole():
    """The contents name it by its first words, and its last line has no mark of its own."""
    title = "RETURN TO WORK AFTER AN ILLNESS OR AN ACCIDENT AND WORKERS COMPENSATION"
    pages = [
        f"{title} ........ 2\nDRESS CODE ........ 3",
        "RETURN TO WORK AFTER AN ILLNESS OR AN ACCIDENT AND\nWORKERS COMPENSATION\nBring a note.",
        "DRESS CODE\nBadges are worn.",
    ]
    assert headings(pages) == [(title, 2, 0), ("DRESS CODE", 3, 0)]


def test_pdf_title_named_by_the_contents_is_text_in_a_table_of_a_numbered_manual():
    """FEES on page 2 is a column head. Only the FEES on page 3 is the appendix."""
    numbered = "\n".join(f"{n} Part {n}\nText {n}." for n in range(1, 6))
    pages = [
        "1 Part 1 ........ 2\n5 Part 5 ........ 2\nFEES ........ 3",
        f"{numbered}\nFEES\nCopies are free.",
        "FEES\nForms cost $10.",
    ]
    assert headings(pages)[-2:] == [("5 Part 5", 2, 1), ("FEES", 3, 1)]


def test_pdf_title_printed_again_on_the_next_page_does_not_interrupt_its_section():
    pages = [
        "Lockers ........ 2\nDRESS CODE ........ 2\nFees ........ 4",
        "Lockers\nBring your own lock.\nDRESS CODE\nBADGES\nBadges are worn above",
        "DRESS CODE\nthe waist.\nSHOES\nClosed toes only.",
        "Fees\nCopies are free.",
        "Fees\nForms cost $10.",
    ]
    assert passages(pages) == [
        ("Lockers", "Bring your own lock."),
        ("DRESS CODE > BADGES", "Badges are worn above\n\nthe waist."),
        ("DRESS CODE > SHOES", "Closed toes only."),
        ("Fees", "Copies are free.\n\nForms cost $10."),
    ]


def test_pdf_title_printed_again_may_wrap():
    title = "Reporting of Communicable Diseases\nto the County"
    contents = "Reporting of Communicable Diseases to the County ........ 2\nFees ........ 4"
    pages = [contents, f"{title}\nCall within a day.", f"{title}\nOr write.", "Fees\nNone."]
    assert passages(pages)[0][1] == "Call within a day.\n\nOr write."


def test_pdf_box_to_tick_at_the_top_of_a_page_is_kept():
    assert texts(blocks_from_pdf_pages(["\u2610\nGloves\n\u2610\nMask"])) == [
        "\u2610 Gloves \u2610 Mask"
    ]


def test_pdf_sentence_at_the_top_of_a_page_may_start_with_the_title_of_its_section():
    title = "Reporting of Communicable Diseases to the County"
    pages = [
        f"{title} ........ 2\nFees ........ 4",
        f"{title}\nCall within a day.",
        f"{title} is the job of the nurse.",
        "Fees\nNone.",
    ]
    assert passages(pages)[0] == (
        title,
        f"Call within a day.\n\n{title} is the job of the nurse.",
    )


def test_pdf_phone_numbers_on_a_contents_page_are_kept():
    pages = [
        "Scope ........ 2\nFees ........ 2\nFront desk ........ 555-0100",
        "Scope\nAll.\nFees\n0.",
    ]
    assert passages(pages)[0] == ("Policy", "Front desk ... 555-0100")


def test_pdf_a_price_list_is_kept_even_if_one_line_looks_like_a_contents_entry():
    """Two visits, not page 2."""
    pages = ["Copies ........ $5\nForms ........ $10\nVisits ........ 2", "VISITS\nTwo are free."]
    assert passages(pages)[0] == ("Policy", "Copies ... $5 Forms ... $10 Visits ... 2")


def test_pdf_title_of_another_section_at_the_top_of_a_page_is_text():
    pages = [
        "Dress Code ........ 2\nRefills ........ 4\nLockers ........ 5",
        "Dress Code\nBadges are worn. For fees, see",
        "Lockers\nand the price list.",
        "Refills\nAnswered in two days.",
        "Lockers\nBring your own lock.",
    ]
    assert passages(pages)[0] == (
        "Dress Code",
        "Badges are worn. For fees, see\n\nLockers and the price list.",
    )


@pytest.mark.parametrize("step", ["6. Write it in the chart.", "f) Sign the log.", "\u2022 Sign."])
def test_pdf_last_step_of_every_procedure_is_not_a_footer(step):
    pages = [f"Procedure {name}\nWash your hands.\n{step}" for name in ("A", "B", "C", "D")]
    assert "".join(texts(blocks_from_pdf_pages(pages, edges(pages)))).count(step) == 4
