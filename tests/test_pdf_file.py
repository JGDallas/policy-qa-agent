"""Reading whole PDF files: what the place and the look of a line tell about it."""

import logging
from dataclasses import dataclass
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, FloatObject, NameObject, RectangleObject

from policyqa.ingest.extract import Block, extract
from policyqa.ingest.pdf_page import PdfLine, read_page


@dataclass(frozen=True)
class Text:
    words: str
    size: int = 12
    font: str = "Helvetica"


@dataclass(frozen=True)
class Picture:
    height: int
    width: int = 612


type Page = dict[int, str | Text | Picture]


def pdf_file(
    path: Path,
    *pages: Page,
    height: int = 792,
    turned: int = 0,
    from_a_mac: bool = False,
    nested: bool = False,
) -> Path:
    """A PDF with text and pictures at these places: points from the top edge, or from the bottom
    edge if negative. An inch has 72, a page 792, or 612 if it is `turned` on its side. Tabs stand
    between the cells of a table.

    A file `from_a_mac` has letters of size 1, which one matrix makes larger and another puts in
    their place. In a `nested` one each page is a single object, as if it was printed again.
    """
    fonts = sorted({t.font for page in pages for t in page.values() if isinstance(t, Text)})
    fonts = ["Helvetica", *(font for font in fonts if font != "Helvetica")]
    font_list = " ".join(
        f"/F{n} <</Type /Font /Subtype /Type1 /BaseFont /{font}>>" for n, font in enumerate(fonts)
    )
    kids = " ".join(f"{4 + 3 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<</Type /Catalog /Pages 2 0 R>>",
        f"<</Type /Pages /Kids [{kids}] /Count {len(pages)} /MediaBox [0 0 612 {height}]>>",
        "<</Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
        " /BitsPerComponent 8 /Length 1>> stream\n0\nendstream",
    ]
    resources = f"/Resources <</Font <<{font_list}>> /XObject <</Im1 3 0 R>>>>"
    for number, page in enumerate(pages):
        content = ""
        for place, thing in page.items():
            from_top = place if place >= 0 else place + (612 if turned else height)
            if isinstance(thing, Picture):
                w, h = thing.width, thing.height
                place_it = f"0 {w} -{h} 0 {from_top + h} 0" if turned else f"{w} 0 0 {h} 0"
                place_it += "" if turned else f" {height - from_top - h}"
                content += f"q {place_it} cm /Im1 Do Q\n"
                continue
            text = thing if isinstance(thing, Text) else Text(thing)
            font, size = f"/F{fonts.index(text.font)}", text.size
            for column, words in enumerate(text.words.split("\t")):
                x = 72 + 120 * column
                matrix = (
                    f"0 1 -1 0 {from_top} {x}" if turned else f"1 0 0 1 {x} {height - from_top}"
                )
                if from_a_mac:
                    inner = f"BT {font} 1 Tf {size} 0 0 {size} 0 0 Tm ({words}) Tj ET"
                    content += f"q {matrix} cm {inner} Q\n"
                else:
                    content += f"BT {font} {size} Tf {matrix} Tm ({words}) Tj ET\n"
        around = "/Fm1 Do" if nested else content
        uses = f"/Resources <</XObject <</Fm1 {6 + 3 * number} 0 R>>>>" if nested else resources
        objects += [
            f"<</Type /Page /Parent 2 0 R /Rotate {turned} /Contents {5 + 3 * number} 0 R {uses}>>",
            f"<</Length {len(around)}>> stream\n{around}endstream",
            f"<</Type /XObject /Subtype /Form /BBox [0 0 612 792] {resources}"
            f" /Length {len(content)}>> stream\n{content}endstream",
        ]
    file, starts = "%PDF-1.4\n", []
    for number, text in enumerate(objects, start=1):
        starts.append(f"{len(file):010} 00000 n \n")
        file += f"{number} 0 obj {text} endobj\n"
    count = len(objects) + 1
    table = f"xref\n0 {count}\n0000000000 65535 f \n{''.join(starts)}"
    end = f"trailer <</Root 1 0 R /Size {count}>>\nstartxref\n{len(file)}\n%%EOF"
    path.write_text(file + table + end)
    return path


def texts(blocks: list[Block]) -> list[str]:
    return [block.text for block in blocks]


@pytest.mark.parametrize("from_a_mac", [False, True])
@pytest.mark.parametrize("turned", [0, 90])
def test_pdf_header_and_footer_are_told_by_their_place_on_the_page(tmp_path, turned, from_a_mac):
    page = {46: "Riverside Clinic", 90: "Give by mouth.", 110: "60-71 lbs 10 mL", -40: "Orders"}
    file = pdf_file(tmp_path / "orders.pdf", page, page, turned=turned, from_a_mac=from_a_mac)
    assert texts(extract(file, "pdf")) == [
        *["Give by mouth. 60-71 lbs 10 mL"] * 2,
        "Riverside Clinic",
        "Orders",
    ]


@pytest.mark.parametrize(
    "header",
    [
        {40: "Riverside Clinic", 54: "Policies", 68: "HAND HYGIENE", 82: "No. 12", 96: "MAY 2026"},
        {40: "Riverside Clinic", 62: "HAND HYGIENE", 84: "No. 12", 106: "MAY 2026"},
        {20: Picture(70, width=90), 110: "HAND HYGIENE", 124: "MAY 2026"},
    ],
    ids=["five lines", "a table", "below a logo"],
)
def test_pdf_a_header_may_be_taller_than_an_inch(tmp_path, header):
    """A line of it in capitals would be the section of everything after it on each page."""
    pages = [header | {150: f"Wash them {when}."} for when in ("before", "after", "at noon")]
    blocks = extract(pdf_file(tmp_path / "hygiene.pdf", *pages), "pdf")
    assert texts(blocks)[:3] == ["Wash them before.", "Wash them after.", "Wash them at noon."]
    lines = [line for line in header.values() if isinstance(line, str)]
    assert blocks[3:] == [Block(line, 3, None) for line in lines]


def test_pdf_a_line_below_the_header_that_repeats_is_text(tmp_path):
    """The head of a table that goes on is printed again on each page."""
    pages = [
        {40: "Riverside Clinic", 54: "Doses", 84: "Weight Dose", 98: f"{n} lbs {n} mL"}
        for n in (60, 72, 84)
    ]
    blocks = extract(pdf_file(tmp_path / "doses.pdf", *pages), "pdf")
    assert texts(blocks)[:3] == [f"Weight Dose {n} lbs {n} mL" for n in (60, 72, 84)]


def test_pdf_margins_of_pages_that_were_cut_are_measured_from_the_new_edges(tmp_path):
    page = {130: "Riverside Clinic", 190: "Give by mouth."}
    writer = PdfWriter(clone_from=pdf_file(tmp_path / "orders.pdf", page, page))
    for sheet in writer.pages:
        sheet.cropbox = RectangleObject((0, 90, 612, 702))
    writer.write(tmp_path / "cut.pdf")
    blocks = extract(tmp_path / "cut.pdf", "pdf")
    assert texts(blocks) == ["Give by mouth.", "Give by mouth.", "Riverside Clinic"]


@pytest.mark.parametrize("size", [34, 140])
@pytest.mark.parametrize("from_a_mac", [False, True])
def test_pdf_a_word_printed_across_every_page_is_no_title(tmp_path, from_a_mac, size):
    """The rest of the page would stand under it."""
    page = {400: Text("DRAFT", size), 100: "Wash your hands."}
    file = pdf_file(tmp_path / "hygiene.pdf", page, page, from_a_mac=from_a_mac)
    drafts = [block for block in extract(file, "pdf") if block.text == "DRAFT"]
    assert drafts == [Block("DRAFT", 2, None)]


SCAN = Picture(792)


def scans(caplog) -> list[int]:
    """The pages that the log names as scans."""
    return [page for r in caplog.records if r.message == "scanned_pages" for page in r.pages]


@pytest.mark.parametrize("nested", [False, True])
def test_pdf_page_that_is_a_scan_is_reported(tmp_path, caplog, nested):
    """Nobody would notice otherwise: the other pages of the file are answered from."""
    pages = [
        {100: "Wash your hands.", 20: Picture(50, width=90)},
        {},
        {0: SCAN},
        {0: SCAN, 46: "Riverside Clinic"},
        {0: SCAN, 300: "Received by the front desk"},
    ]
    file = pdf_file(tmp_path / "hygiene.pdf", *pages, nested=nested)
    with caplog.at_level(logging.WARNING):
        assert texts(extract(file, "pdf"))[0] == "Wash your hands."
    assert scans(caplog) == [3, 4, 5]
    assert caplog.records[0].file == "hygiene.pdf"


def test_pdf_page_with_more_than_a_few_words_is_no_scan(tmp_path, caplog):
    """A scan with recognised text, or a photo as the background of a page."""
    page = {0: SCAN} | {100 + 14 * n: "Wash your hands with soap." for n in range(5)}
    with caplog.at_level(logging.WARNING):
        extract(pdf_file(tmp_path / "hygiene.pdf", page), "pdf")
    assert scans(caplog) == []


def test_pdf_page_with_letters_nobody_can_read_is_reported_like_a_scan(tmp_path, caplog):
    """Some printer programs keep the shapes of the letters but not which letters they are."""
    garbage = Text("Wash your hands", font="ZapfDingbats")
    file = pdf_file(tmp_path / "hygiene.pdf", {100: "Wash your hands."}, {100: garbage})
    with caplog.at_level(logging.WARNING):
        extract(file, "pdf")
    assert scans(caplog) == [2]


def test_pdf_with_only_scans_has_no_text_even_if_they_have_a_typed_header(tmp_path):
    """Then the file is reported as failed. It used to count as loaded, with the header as text."""
    page = {0: SCAN, 46: "Riverside Clinic"}
    assert extract(pdf_file(tmp_path / "hygiene.pdf", page, page, {}), "pdf") == []


def test_pdf_sign_with_a_picture_is_read(tmp_path):
    """Its letters are as high as the margin of a page."""
    sign = {150: Text("WASH", 110), 260: Text("YOUR HANDS", 80), 300: Picture(400)}
    assert "WASH" in " ".join(texts(extract(pdf_file(tmp_path / "sign.pdf", sign), "pdf")))


def test_pdf_small_card_with_a_picture_is_read(tmp_path):
    """All of it stands within an inch of an edge."""
    card = {0: Picture(144), 50: "Poison control", 64: "1-800-555-0100"}
    file = pdf_file(tmp_path / "card.pdf", card, height=144)
    assert texts(extract(file, "pdf")) == ["Poison control 1-800-555-0100"]


def test_pdf_page_lying_on_its_side_is_read(tmp_path):
    """Its text starts within an inch of what is the upper edge on the screen."""
    writer = PdfWriter(
        clone_from=pdf_file(tmp_path / "sign.pdf", {0: SCAN, 300: "Wash your hands."})
    )
    writer.pages[0].cropbox = RectangleObject((20, 0, 612, 792))
    writer.pages[0].rotate(90)
    writer.write(tmp_path / "side.pdf")
    assert texts(extract(tmp_path / "side.pdf", "pdf")) == ["Wash your hands."]


@pytest.mark.parametrize(
    "boxes",
    [
        {"/MediaBox": [612, 792, 0, 0]},
        {"/CropBox": [0, 0, 0, 0]},
        {"/CropBox": [0, 0, 612]},
        {"/MediaBox": None},
    ],
    ids=["swapped corners", "empty", "three numbers", "missing"],
)
def test_pdf_with_odd_page_sizes_is_read(tmp_path, boxes):
    page = {0: Picture(500), 46: "Riverside Clinic", 300: "Wash your hands."}
    writer = PdfWriter(clone_from=pdf_file(tmp_path / "hygiene.pdf", page, page))
    for sheet in writer.pages:
        for name, box in boxes.items():
            if box is None:
                sheet.pop(NameObject(name), None)
                sheet["/Parent"].pop(NameObject(name), None)
            else:
                sheet[NameObject(name)] = ArrayObject(map(FloatObject, box))
    writer.write(tmp_path / "odd.pdf")
    blocks = extract(tmp_path / "odd.pdf", "pdf")
    assert texts(blocks) == ["Wash your hands.", "Wash your hands.", "Riverside Clinic"]


BOLD = "Helvetica-Bold"


@pytest.mark.parametrize("look", [{"font": BOLD}, {"size": 14}], ids=["bold", "large"])
def test_pdf_title_is_known_by_its_letters(tmp_path, look):
    """Word makes its headings larger, not bold. The steps have the same numbers."""
    page = {
        120: Text("1. Purpose", **look),
        140: "To keep our patients safe.",
        160: Text("2. Procedure", **look),
        180: "1. Wash your hands",
        194: "2. Dry them",
        214: Text("3. Records", **look),
        234: "The log is kept for two years, and the manager checks it.",
    }
    blocks = extract(pdf_file(tmp_path / "hygiene.pdf", page), "pdf")
    headings = [block.text for block in blocks if block.heading_level is not None]
    assert headings == ["1. Purpose", "2. Procedure", "3. Records"]


def test_pdf_with_mostly_bold_text_is_read_by_the_words_alone(tmp_path):
    page = {
        120: Text("HAND HYGIENE", font=BOLD),
        140: "1 Purpose",
        160: Text("To keep our patients safe.", font=BOLD),
        180: Text("NOTE:", font=BOLD),
        200: Text("The rules for visitors are on the wall next to the door.", font=BOLD),
        220: Text("ALSO:", font=BOLD),
        240: Text("Ask the nurse.", font=BOLD),
    }
    blocks = extract(pdf_file(tmp_path / "hygiene.pdf", page), "pdf")
    assert Block("1 Purpose", 1, 1) in blocks


def test_pdf_text_is_no_title_because_a_table_has_small_letters(tmp_path):
    steps = ["Do this at each visit:", "1. Wash your hands", "Use the soap.", "2. Dry them"]
    page = {100 + 14 * i: Text(step, size=11) for i, step in enumerate(steps)}
    page |= {200 + 10 * i: Text(f"{i} mL twice a day for a child", size=8) for i in range(9)}
    blocks = extract(pdf_file(tmp_path / "doses.pdf", page), "pdf")
    assert all(block.heading_level is None for block in blocks)


def test_pdf_line_with_slightly_larger_letters_is_no_title(tmp_path):
    """Text pasted from another file. The steps would be sections."""
    page = {100: Text("PROCEDURE", 14), 120: "Do this:", 140: Text("1. Wash your hands", 13)}
    page |= {160: "Use the soap at the sink. It is new, and it does not dry out the skin."}
    page |= {180: Text("2. Dry them", 13), 200: "Use a paper towel, and throw it away at once."}
    blocks = extract(pdf_file(tmp_path / "hygiene.pdf", page), "pdf")
    assert [block.text for block in blocks if block.heading_level is not None] == ["PROCEDURE"]


def test_pdf_letter_sizes_that_a_scanner_guessed_say_nothing(tmp_path):
    lines = {
        "1 Purpose": 10.1,
        "To keep our patients safe.": 9.4,
        "2 Scope": 12.3,
        "All of our staff.": 10.6,
        "3 Procedure": 9.9,
        "Wash your hands before each visit.": 10.3,
        "4 Records": 10.2,
        "The log is kept for two years.": 11.2,
        "5 Training": 12.1,
        "Each year, in May.": 9.7,
        "6 Questions": 12.8,
        "Ask the manager.": 10.4,
    }
    page = {100 + 20 * i: Text(words, size=size) for i, (words, size) in enumerate(lines.items())}
    blocks = extract(pdf_file(tmp_path / "hygiene.pdf", page), "pdf")
    headings = [block.text for block in blocks if block.heading_level is not None]
    assert headings == [line for line in lines if line[0].isdigit()]


@pytest.mark.parametrize("from_a_mac", [False, True])
@pytest.mark.parametrize("turned", [0, 90])
def test_pdf_head_of_a_table_is_not_a_title(tmp_path, turned, from_a_mac):
    """All that came after it was filed under "STEP ACTION WHO"."""
    page = {
        100: "PROCEDURE",
        120: "Act at once.",
        140: "STEP\tACTION\tWHO",
        155: "Call 911\tby phone\tNurse",
        175: "Never leave the patient alone.",
    }
    file = pdf_file(tmp_path / "steps.pdf", page, turned=turned, from_a_mac=from_a_mac)
    blocks = extract(file, "pdf")
    assert [block.text for block in blocks if block.heading_level is not None] == ["PROCEDURE"]
    assert "STEP | ACTION | WHO" in blocks[1].text


@pytest.mark.parametrize("head", ["QUANTITY\tITEM", "Quantity\tItem", "#\tItem"])
def test_pdf_rows_below_the_head_of_a_table_are_not_titles(tmp_path, head):
    """ "10 Gloves" has the form of a title, but stands in the columns of the table."""
    page = {
        100: "1 Supplies",
        120: "Check them on Monday.",
        140: head,
        155: "2\tAirways",
        170: "\tof each size",
        185: "10\tGloves",
        200: "a few\tMasks",
        220: "Sign the log.",
        240: "2\tRecords",
        260: "Two years.",
    }
    blocks = extract(pdf_file(tmp_path / "cart.pdf", page), "pdf")
    titles = [block.text for block in blocks if block.heading_level is not None]
    assert titles == ["1 Supplies", "2 Records"]
    assert blocks[1].text.endswith("2 | Airways of each size 10 | Gloves a few Masks Sign the log.")


@pytest.mark.parametrize(
    "line",
    [
        "\x95\tForms",  # a bullet
        "(a)\tForms",
        "All of us do it so\tCall us",
    ],
)
def test_pdf_line_with_a_gap_is_not_always_the_head_of_a_table(tmp_path, line):
    page = {100: line, 120: "1\tRecords", 140: "Two years."}
    blocks = extract(pdf_file(tmp_path / "list.pdf", page), "pdf")
    assert [block.text for block in blocks if block.heading_level is not None] == ["1 Records"]


def test_pdf_table_goes_on_on_the_next_page(tmp_path):
    first = {40: "Crash cart", 100: "CART", 120: "QUANTITY\tITEM", 135: "2\tAirways"}
    second = {40: "Crash cart", 100: "10\tGloves", 115: "4\tMasks", 135: "Sign the log."}
    blocks = extract(pdf_file(tmp_path / "cart.pdf", first, second), "pdf")
    titles = [block.text for block in blocks if block.heading_level is not None]
    assert titles == ["CART"]


def test_pdf_table_may_start_at_the_edge_of_a_page_with_narrow_margins(tmp_path):
    first = {100: "1 Supplies", 120: "Check them on Monday."}
    second = {30: "QUANTITY\tITEM", 45: "2\tAirways", 60: "10\tGloves", 90: "Sign the log."}
    blocks = extract(pdf_file(tmp_path / "cart.pdf", first, second), "pdf")
    titles = [block.text for block in blocks if block.heading_level is not None]
    assert titles == ["1 Supplies"]


def test_pdf_words_without_a_gap_are_one_cell():
    """Some programs write each word, and even each space, as a text of its own."""
    head = PdfLine(letter_size=10, pieces=[(0, "DOSE"), (60, "HOW"), (82, " "), (85, "OFTEN")])
    row = PdfLine(letter_size=10, pieces=[(0, "1 mL"), (60, "Daily,"), (85, "at 9")])
    assert head.cells(row) == ["DOSE", "HOW OFTEN"]


def test_pdf_line_consists_of_its_pieces(tmp_path):
    file = pdf_file(tmp_path / "steps.pdf", {100: "STEP\t \tWHO", 120: "1\tCall 911."})
    for line in read_page(PdfReader(file).pages[0]).lines:
        assert "".join(text for _, text in line.pieces) == line.text


@pytest.mark.parametrize(
    ("title", "text"),
    [
        ("IV.@PROCEDURE", "A.@Ask the manager first."),
        ("POLICY 12-3@DUTIES OF ALL STAFF", "1.@Ask the manager first."),
        ("SUBJECT:@SICK LEAVE", "Owner:@The manager"),
        ("NAME: FALLS@OWNER: NURSE", "Valid from today@to Friday"),
        ("FALLS@POLICY TWELVE 12", "Valid from today@to Friday"),
        ("LAKESIDE CLINIC@POLICY MANUAL", "Ask the manager first."),
        ("LAKESIDE CLINIC@POLICY MANUAL", "Ask first.@ "),
        ("RECORDS@ ", "Keep:@All forms."),
        ("3.1 -@Paper charts", "a.@Ask the manager first."),
    ],
)
def test_pdf_title_may_have_a_gap(tmp_path, title, text):
    """After its number or a colon, or because its letters are wider than we think. The name of a
    policy may stand in a table, too.
    """
    page = {100: title.replace("@", "\t"), 120: text.replace("@", "\t")}
    title_block, text_block = extract(pdf_file(tmp_path / "leave.pdf", page), "pdf")
    assert title_block == Block(title.replace("@", " ").strip(), 1, title_block.heading_level)
    assert title_block.heading_level is not None
    assert text_block.heading_level is None


def protected_pdf(path: Path, password: str) -> Path:
    """As office programs protect a file. An empty password only forbids copying or printing."""
    writer = PdfWriter(clone_from=pdf_file(path, {100: "Wash your hands."}))
    writer.encrypt(password, owner_password="for changing the settings", algorithm="AES-256")
    writer.write(path)
    return path


def test_pdf_that_only_forbids_copying_is_read(tmp_path):
    assert texts(extract(protected_pdf(tmp_path / "leave.pdf", ""), "pdf")) == ["Wash your hands."]


def test_pdf_that_needs_a_password_is_reported_with_what_to_do(tmp_path):
    with pytest.raises(ValueError, match="needs a password"):
        extract(protected_pdf(tmp_path / "leave.pdf", "a password"), "pdf")
