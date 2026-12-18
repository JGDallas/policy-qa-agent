import pytest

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
    toc = "10 Scope\n20 Billing\nwrapped line of the contents\n"
    body = "10 Scope\nReal scope text, long enough to matter.\n20 Billing\nReal billing text."
    blocks = blocks_from_pdf_pages([toc, body])
    assert [b.text for b in blocks].count("10 Scope") == 1
    assert all("wrapped line" not in b.text for b in blocks)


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
