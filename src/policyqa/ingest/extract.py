"""Turn a fetched file (PDF or HTML) into an ordered list of text blocks.

A block is one paragraph, list item, table row or heading. Headings are marked with a level
(1 is the outermost) so the chunker can build a section path such as "Chapter 13 > 60.1 Scope".
"""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from itertools import chain, groupby, pairwise, takewhile
from pathlib import Path
from typing import Literal, NamedTuple

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import PreformattedString
from pypdf import PdfReader

from policyqa.ingest.pdf_page import PdfLine, PdfPage, read_page
from policyqa.logs import get_logger

log = get_logger(__name__)

MAX_HEADING_CHARS = 120
MAX_LABEL_CHARS = 40
MAX_LETTERED_HEADING_CHARS = 60
# "3.2. Scope" is a heading; "411.404. Under these regulations, there is a presumption..." is not.
MAX_DOTTED_HEADING_CHARS = 60
MAX_SECTION_SIGN_CHARS = 100
MIN_TOC_LINES = 3
# Two procedures hardly have more steps in a row in common than this.
MAX_SHARED_STEPS = 9
# A document with this many numbered headings is "structured": its loose all-caps and label
# lines are table headers and list lead-ins, not sections.
MIN_NUMBERED_HEADINGS_FOR_STRUCTURE = 5
MAX_HEADING_LEVEL = 4
# A line in the margin of half of all pages is a running header or footer. A line on only the left
# or only the right pages has half as many pages to prove it, so it must be on almost all of them.
FURNITURE_SHARE = 0.5
ALMOST_ALL = 0.8
# A title wraps onto three more lines at most ("20.5.4 - Coverage of ..." in the CMS manuals).
MAX_TITLE_EXTRA_LINES = 3
# A date, an owner and an introduction may stand between the title of a policy and "1 Purpose".
MAX_BLOCKS_BELOW_A_POLICY_TITLE = 4
# Enough of a title to tell it from any other, and short enough to end before the first line does.
CONTENTS_KEY_CHARS = 40
# Between the cells of a table.
CELL_SEPARATOR = " | "
# "Quantity", "How often", but not "IV." or "SUBJECT:", which may have a gap before the title, nor
# "NAME: FALLS", a title in a table.
COLUMN_NAME = re.compile(r"(?!(?:[A-Z]|[IVXL]+)[.)]*$)[A-Z#][^\d:]*")
MAX_WORDS_OF_A_COLUMN_NAME = 4
# A line stands out if it is bold, or this much larger than most of the file. Word's smallest
# heading is 1.17 times as large as its text. A scanner takes letters of 10 points for 11.
LARGER = 1.15
# If more than this share of a file stands out, the look does not tell what is a title. In the
# library it is 0.3 at most.
MAX_SHARE_THAT_STANDS_OUT = 0.35
# A file has titles that stand out if this many do.
MIN_TITLES_THAT_STAND_OUT = 3
# So many titles in a row may look like the text, because somebody forgot to make them bold.
MAX_TITLES_LIKE_THE_TEXT = 2
# A title is a level above another if its letters are this much larger. Word's second and third
# heading have 13 and 12 points. In a manual of the library, titles of one level have 14 and 13.
NEXT_LEVEL = 1.08
# This many headings in a row, with no text between them, is a list (of contents, or of codes).
MIN_HEADINGS_IN_A_ROW_FOR_LIST = 5

# "60.1 - Incident To", "3.2 Scope", "3 Scope": number parts of up to three digits (so a year
# such as "2023 Annual" is not a heading), then a space or a dash, then a capital letter (so a
# code such as "71X 052X" is not a heading). A lone
# number followed by a dot ("1. Wash hands") is a list item, so group 2 catches that dot.
NUMBERED_HEADING = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)(\.?)(?:\s+|\s*[-\u2013\u2014]\s*)[A-Z]")
# "3. Children": a title in a file that numbers its sections "2." and "2.1", see `_dotted_titles`.
DOTTED_NUMBER = re.compile(r"^(\d{1,2})\.(?=\s+[A-Z])")
# "2. 24-hour coverage": the same for a line that stands out.
STRONG_DOTTED_NUMBER = re.compile(r"^(\d{1,2})\.\s+\S")
# The number that a row of a table or a title starts with.
FIRST_NUMBER = re.compile(r"\s*\d+(?:\.\d+)*")
# "42 CFR 482 and below for...", "86 FR 30048)": a legal citation that a PDF line break left at
# the start of a line. It is the middle of a sentence, never a section number.
LEGAL_CITATION = re.compile(
    r"^\d+\s+(?:CFR|C\.\s?F\.\s?R\.|FR|Fed\.|U\.?\s?S\.?\s?C\.?)(?![A-Za-z])"
)
# "...December 31, 2026. Specifically, RHCs...": one sentence ends and another starts. Four
# characters before the stop, so "vs. Diagnostic" and "St. John" in a title do not count.
SENTENCE_BREAK = re.compile(r"[a-z0-9)]{4}\.\s+[A-Z]")
# "(A) Policy statement": hospital policies often outline with a capital letter in parentheses.
# "(a)" and "(1)" are list items, so only capitals count.
LETTERED_HEADING = re.compile(r"^\([A-Z]\)\s+[A-Z]")
# "§ 491.5 Location of clinic.", "§ 491.5(a) Basic requirements." or "§489.24(a) - Applicability":
# a regulation section line. Group 1 holds any "(a)(3)" suffix; its presence makes the heading one
# level deeper.
SECTION_SIGN_HEADING = re.compile(
    r"^§\s*\d+\.\d+((?:\([a-z0-9]+\))*)(?:\s+|\s*[-\u2013\u2014]\s*)[A-Z][^.]*\.?$"
)
# "§489.20(l)" alone on a line: a section with no title.
BARE_SECTION_HEADING = re.compile(r"^§\s*\d+\.\d+(?:\([a-z0-9]+\))+$")
SECTION_SIGN_NUMBER = re.compile(r"^§\s*(\d+\.\d+(?:\([a-z0-9]+\))*)")
# "6. Write it in the chart.", "b) Sign the log.": one step of a list.
LIST_STEP = re.compile(r"^\(?(?:\d{1,2}|[a-z])[.)]\s")
# A bullet character at the start of a line begins a new paragraph.
BULLET_START = re.compile(r"^[\u2022\u25cf\u25aa\u25e6\u25a0]")
# "(Rev. 12832; Issued: 09-12-24; ...)": CMS revision note at the start of a line; not policy text.
# One note is misprinted "(Rev .4001", hence the optional space.
REVISION_NOTE = re.compile(r"^\(Rev\s?\.[^)]*\)\s*")
# "246 N. High Street": an address in a list of contacts, not section 246.
STREET_ADDRESS = re.compile(r"^\d+\s.*\b(?:Street|Avenue|Road|Boulevard|Drive|Lane|Parkway)$")
# The title over a table of contents. Its entries are dropped, so it is not a section.
CONTENTS_TITLE = re.compile(r"^(?:table of )?contents(?: \(continued\))?:?$", re.IGNORECASE)
# "20.5.1 - ... Services Incident to a", "Beneficiary Notice of Non-": a title that stops here goes
# on to the next line. Lower case only, because "Covered Under Part A" is a finished title.
UNFINISHED_TITLE = re.compile(
    r"(?:\b(?:a|an|and|as|at|by|for|from|in|into|of|on|or|the|to|with)|[a-z]-)$"
)
# "(B) A mock disaster drill; or": an item in a list, not a title.
LIST_ITEM_END = re.compile(r"[;,]\s+(?:and|or)$")
# A step of a list may be bold as well.
NOT_IN_A_PLAIN_TITLE = (LIST_STEP, BULLET_START, LIST_ITEM_END, CONTENTS_TITLE)
# "B. SECOND PART", "IV. PROCEDURE", "2. SCOPE": the marker shows that a new title starts here.
OUTLINE_MARKER = re.compile(r"^(?:[A-Z]|[IVX]+|\d+)\.\s")
# Words allowed to stay lower case in a label such as "Scope of Policy:".
LABEL_SMALL_WORDS = {"of", "and", "the", "for", "to", "in", "on", "or", "a", "an"}
# "IV. PROCEDURE": a roman numeral, a dot, then a word.
ROMAN_HEADING = re.compile(r"^[IVX]+\.\s+\S")
# "Purpose:" or "Scope of Policy:": a short label whose only colon is the last character.
LABEL_HEADING = re.compile(r"^[A-Z][^:]*:$")
# Four or more dots (or spaced dots) in a row, as in a table of contents or a price list.
DOT_LEADER = re.compile(r"\s*(?:\.\s?){4,}\s*")
# "3.2 Scope ........ 14": such a line of a table of contents, in groups its title and its page.
CONTENTS_ENTRY = re.compile(rf"^(.+?){DOT_LEADER.pattern}(\d+)$")
# "Page 3" or "Page 3 of 12", alone on a line.
PAGE_NUMBER_LINE = re.compile(r"^page\s+\d+(?:\s+of\s+\d+)?$", re.IGNORECASE)
# A number that may be the page: "7", or the last part of "Chapter 2.7", but not the 2.
MAYBE_PAGE = re.compile(r"\d+(?!\.?\d)")

# Page furniture that sits inside <main> on CDC and HHS pages: "Back to Top" links, an explanation
# of the "last updated" date, and lines that are only buttons. They say nothing about policy.
HTML_BOILERPLATE = re.compile(
    r"^(back to top|this page was last updated|the information on this page was last reviewed"
    r"|(sources and page info( print share)?|facebook linkedin twitter syndicate|content source"
    r"|about this page|(view larger )?download|get email updates|\u00d7)$)",
    re.IGNORECASE,
)

HTML_REMOVED_TAGS = ["script", "style", "noscript", "template", "svg", "select", "nav"]
# Removed if most of their words are links: a menu. If not, they may hold a warning or a date.
HTML_MENU_TAGS = ["header", "footer", "aside"]
HTML_TEXT_TAGS = ["p", "li", "blockquote", "pre"]
# Markup inside a sentence. Any other element starts a new block.
HTML_INLINE_TAGS = {
    *("a", "abbr", "b", "big", "br", "button", "cite", "code", "em", "font", "i", "ins", "kbd"),
    *("label", "mark", "q", "s", "small", "span", "strike", "strong", "sub", "sup", "time", "u"),
}
# Some sites build tables from <div role="row"> instead of <table>; read them the same way.
ARIA_CELL_ROLES = ["cell", "rowheader", "columnheader", "gridcell"]
# An h5 or h6 is text: it is often the title of a box, and nothing says where the box ends.
HTML_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}


@dataclass(frozen=True)
class Block:
    text: str
    page: int | None  # 1-based; PDFs only
    # 1-4 when the block is a heading; 0 for a title above all of them, which may be empty: the
    # sections after it have none.
    heading_level: int | None
    # True for a heading in a PDF that is bold or larger than the text.
    stands_out: bool = field(default=False, compare=False)


def heading_level(line: str) -> int | None:
    """Return the heading level of one PDF line, or None if it is ordinary text.

    Policies rarely mark headings with fonts we can read, so we guess from the line's shape.
    A final period rules a line out (headings are phrases, sentences and list items are not),
    except for regulation section lines that start with a section sign.
    """
    line = line.strip()
    if not line or len(line) > MAX_HEADING_CHARS or CELL_SEPARATOR in line:
        return None
    section = SECTION_SIGN_HEADING.match(line)
    if section and len(line) <= MAX_SECTION_SIGN_CHARS:
        return 2 if section.group(1) else 1
    if BARE_SECTION_HEADING.match(line):
        return 2
    if line.endswith((".", ";", ",")) or LIST_ITEM_END.search(line):
        return None
    return _outline_level(line)


def _outline_level(line: str) -> int | None:
    """The heading rules for lines with no final period or section sign."""
    numbered = NUMBERED_HEADING.match(line)
    if numbered:
        number = numbered.group(1)
        if "." not in number and numbered.group(2):
            return None  # "2. Dry hands" is a list item
        first_word = line[numbered.end(1) :].lstrip(". -\u2013\u2014").split(maxsplit=1)[0]
        if any(character.isdigit() for character in first_word):
            return None  # "771 G0010 - PS" is a billing-code row, not a section
        if _is_wrapped_sentence(line, numbered) or STREET_ADDRESS.match(line):
            return None
        parts = number.removesuffix(".0").count(".") + 1  # "3.0 Records" has a part "3.1 Paper"
        return min(parts, MAX_HEADING_LEVEL)
    if ROMAN_HEADING.match(line) and _mostly_capitalised(line.split(maxsplit=1)[1]):
        return 1
    if LETTERED_HEADING.match(line) and len(line) <= MAX_LETTERED_HEADING_CHARS:
        return 1
    if _is_all_caps_title(line) or _is_label(line):
        return 1
    return None


def _is_wrapped_sentence(line: str, numbered: re.Match[str]) -> bool:
    """True if a line that starts with a number is the middle of a sentence, not a heading.

    PDF lines break anywhere, so "...found at 42 CFR" / "411.404. Under these regulations, there
    is..." leaves a line that looks numbered. Taking it for a heading cuts the passage in two and
    files everything after it under a sentence.
    """
    title = line[numbered.end(1) :].lstrip(". -\u2013\u2014")
    dotted_reference = "." in numbered.group(1) and bool(numbered.group(2))
    closes_a_bracket_opened_earlier = title.count(")") > title.count("(")
    return bool(
        LEGAL_CITATION.match(line)
        or SENTENCE_BREAK.search(title)
        or closes_a_bracket_opened_earlier
        or (dotted_reference and len(line) > MAX_DOTTED_HEADING_CHARS)
    )


def _is_all_caps_title(line: str) -> bool:
    """`POLICY STATEMENT`: 3-80 characters, mostly letters, no lowercase.

    Requiring that letters make up most of the line keeps out dates, codes and citations
    that happen to have no lower-case letters. "STEP | ACTION | WHO" is the head of a table.
    """
    if CELL_SEPARATOR in line:
        return False
    letters = sum(character.isalpha() for character in line)
    visible = len(line.replace(" ", ""))
    mostly_letters = letters / visible >= 0.8
    return 3 <= len(line) <= 80 and letters >= 3 and mostly_letters and line == line.upper()


def _mostly_capitalised(phrase: str) -> bool:
    """True if at least half the words (ignoring small connectors) start with a capital.

    Separates the heading "II. Infection Control Training" from the list item
    "I. All sharps are disposed of in a container", which also starts with a roman numeral.
    """
    words = [word for word in phrase.split() if word.lower() not in LABEL_SMALL_WORDS]
    capitalised = sum(word[0].isupper() for word in words)
    return bool(words) and capitalised * 2 >= len(words)


def _is_label(line: str) -> bool:
    """`Purpose:` or `Scope of Policy:`: a short, title-case label ending in a colon.

    A lead-in such as "An FQHC must:" introduces a list and is not a heading, so every word
    other than small connectors must start with a capital letter or digit.
    """
    if len(line) > MAX_LABEL_CHARS or not LABEL_HEADING.match(line):
        return False
    words = line.rstrip(":").split()
    return all(
        word[0].isupper() or word[0].isdigit() or word in LABEL_SMALL_WORDS for word in words
    )


class _LineKey(NamedTuple):
    """What a line has in common with the header of another page: its words, or the words around a
    number and how far that number is from the number of the page.
    """

    words: str
    distance: int | None = None
    # The words after the page number in "2 Riverside Clinic", which starts again at 1 with every
    # policy of the file. The line would be a section otherwise.
    starts_again: bool = False


def _furniture(pages: list[list[str]], margins: list[list[str]]) -> list[dict[int, _LineKey]]:
    """For each page, where the lines of its header and footer stand, and what they share with those
    of other pages.
    """
    keys_on = [
        {
            position: _line_keys(line, page)
            for position, (line, in_margin) in enumerate(zip(lines, margin, strict=True))
            if in_margin
        }
        for page, (lines, margin) in enumerate(zip(pages, margins, strict=True), start=1)
    ]
    pages_with: dict[_LineKey, set[int]] = defaultdict(set)
    for page, keys in enumerate(keys_on, start=1):
        for key in chain(*keys.values()):
            pages_with[key].add(page)
    shared = {key: len(on) for key, on in pages_with.items() if _is_furniture(key, on, len(pages))}
    furniture: list[dict[int, _LineKey]] = []
    for keys_of in keys_on:
        found = {at: [key for key in keys if key in shared] for at, keys in keys_of.items()}
        # Of several keys the one of most pages, so that a footer is the same line on all of them.
        furniture.append(
            {at: max(keys, key=shared.__getitem__) for at, keys in found.items() if keys}
        )
    return furniture


def _is_furniture(key: _LineKey, stands_on: set[int], page_count: int) -> bool:
    """True if a line in the margin of these pages is a running header or footer.

    A journal prints one on its left pages and another on its right pages, so each side is checked
    on its own as well.
    """
    # On two pages a number may go up by chance: "kept for 2 years", "kept for 3 years".
    if len(stands_on) < (2 if key.distance is None and not key.starts_again else 3):
        return False
    # "2 Records" may be the first line of two pages of four.
    if key.starts_again or NUMBERED_HEADING.match(key.words):
        return len(stands_on) >= ALMOST_ALL * page_count
    left = sum(page % 2 == 0 for page in stands_on)
    right = len(stands_on) - left
    left_pages = page_count // 2
    return (
        len(stands_on) >= FURNITURE_SHARE * page_count
        or left >= ALMOST_ALL * left_pages
        or right >= ALMOST_ALL * (page_count - left_pages)
    )


def _line_keys(line: str, page: int) -> list[_LineKey]:
    """A number that does not count the pages makes it another line: "60-71 lbs 5 mL" and "60-71 lbs
    10 mL" are the last rows of two tables of doses, "2 Records" and "3 Records" are sections of two
    policies.
    """
    if line.isdecimal() and int(line) <= page:
        return [_LineKey("#")]  # a page number, even if every policy starts again at 1
    numbers = MAYBE_PAGE.finditer(line)
    keys = [_LineKey(line)]
    keys += [_LineKey(f"{line[: n.start()]}#{line[n.end() :]}", int(n[0]) - page) for n in numbers]
    numbered = NUMBERED_HEADING.match(line)
    if numbered and numbered[1].isdecimal() and int(numbered[1]) <= page:
        keys.append(_LineKey(line[numbered.end(1) :], starts_again=True))
    return keys


def _text_area(lines: list[str], furniture: Collection[int]) -> slice:
    """The lines of a page between its header and its footer.

    Those touch the edge of the page. Further in, a line that repeats is text: a step that comes in
    two lists, or the same words in every row of a table.
    """

    def is_margin(position: int) -> bool:
        line = lines[position]
        if REVISION_NOTE.match(line):
            return False  # it marks where a title ends
        if LIST_STEP.match(line) or BULLET_START.match(line):
            return False  # every procedure may end with the same step
        return not line or position in furniture or bool(PAGE_NUMBER_LINE.match(line))

    start, end = 0, len(lines)
    while start < end and is_margin(start):
        start += 1
    while end > start and is_margin(end - 1):
        end -= 1
    return slice(start, end)


@dataclass(frozen=True)
class _Contents:
    """The titles that need help to be found: those that the dotted table of contents names, without
    the numbered ones, and those known by their look, see `_plain_titles`.
    """

    pages: set[int]  # where it stands itself
    # Page of the file -> the titles there and their levels. For those in the table it is 0 if every
    # section is named, so all other headings are inside one; else 1. By their look: 1 to 4.
    titles_on: dict[int, list[tuple[str, int]]]

    def keys_on(self, page: int) -> dict[str, int]:
        return {_contents_key(title): level for title, level in self.titles_on.get(page, ())}

    def names(self, block: Block) -> bool:
        return _contents_key(block.text) in self.keys_on(block.page or 0)

    def open_title(self, page: int) -> str:
        """The title of the section that goes on at the top of this page, if there is one."""
        earlier = [p for p in self.titles_on if p < page]
        return self.titles_on[max(earlier)][-1][0] if earlier else ""


def _read_contents(pages: list[list[str]]) -> _Contents:
    """Find the table of contents and the sections it names.

    Printed page numbers differ from the pages of the file by a cover or two, by the same amount
    everywhere. A title counts only on the page this leads to; on any other it is a mention.
    """
    pages_with: dict[str, set[int]] = defaultdict(set)
    for page, lines in enumerate(pages, start=1):
        for position in range(len(lines)):
            for title in _possible_titles(lines, position):
                pages_with[_contents_key(title)].add(page)
    own_pages = {
        page
        for page, lines in enumerate(pages, start=1)
        if _has_dotted_contents(lines, set(pages_with), len(pages))
    }
    entries = [
        (match[1], int(match[2]))
        for page in sorted(own_pages)
        for line in pages[page - 1]
        if (match := CONTENTS_ENTRY.match(line))
    ]
    shifts = Counter(
        page - number
        for title, number in entries
        for page in pages_with.get(_contents_key(title), ())
    )
    shift = shifts.most_common(1)[0][0] if shifts else 0
    titles_on: dict[int, list[str]] = defaultdict(list)
    names_every_section = True
    for title, number in entries:
        page = number + shift
        is_there = page in pages_with.get(_contents_key(title), ())
        if is_there and not NUMBERED_HEADING.match(title):
            titles_on[page].append(title)
        else:
            names_every_section = False
    level = 0 if names_every_section else 1
    return _Contents(
        own_pages, {page: [(title, level) for title in found] for page, found in titles_on.items()}
    )


def _possible_titles(lines: list[str], position: int) -> Iterator[str]:
    """The line at `position`, then that line with the next one, and so on: a title may wrap."""
    title: list[str] = []
    for line in lines[position : position + 1 + MAX_TITLE_EXTRA_LINES]:
        if not line or DOT_LEADER.search(line):
            return
        title.append(line)
        yield _join_title(title)


def _lines_with_title(lines: list[str], title: str) -> int:
    """How many lines at the top of a page are this title and nothing else.

    Many handbooks print the title of a policy again on each of its pages.
    """
    for count, first_lines in enumerate(_possible_titles(lines, 0), start=1):
        if title and _title_letters(first_lines) == _title_letters(title):
            return count
    return 0


def _join_title(lines: list[str]) -> str:
    """A title that wrapped, in one line."""
    title = lines[0]
    for line in lines[1:]:
        title = f"{title}{line}" if title.endswith("-") else f"{title} {line}"
    return title


def _has_dotted_contents(lines: list[str], titles: set[str], page_count: int) -> bool:
    """True if most of the dotted lines on a page belong to a table of contents.

    The title of a contents entry comes again as a line of its own, and its number is a page of the
    document. "Missed visit ........ $35" and a quotation with an ellipsis are policy text.
    """
    dotted = [line for line in lines if DOT_LEADER.search(line)]
    entries = [match for line in dotted if (match := CONTENTS_ENTRY.match(line))]
    real = [m for m in entries if _contents_key(m[1]) in titles and int(m[2]) <= page_count]
    return len(real) * 2 > len(dotted)


def blocks_from_pdf_pages(
    pages: list[str],
    margins: list[str] | None = None,
    strong: list[str] | None = None,
    plain_titles: dict[int, list[tuple[str, int]]] | None = None,
) -> list[Block]:
    """Build blocks from the text of each PDF page (page 1 is pages[0]).

    `margins` are the same pages with nothing but the lines that stand in the top or bottom margin:
    the others are blank. Without it, no line is taken for a header or footer. In the same way,
    `strong` has the lines that are bold or larger than the text. `plain_titles` are those that
    `_plain_titles` finds on each page, with their levels. No other line is a title then.
    """
    pages_lines = [_clean_lines(page) for page in pages]
    margins_lines = [_clean_lines(margin) for margin in margins or ()]
    furniture_on = _furniture(pages_lines, margins_lines) if margins else [{} for _ in pages]
    strong_lines = [_clean_lines(page) for page in strong or map(_blank, pages)]
    contents = _read_contents(pages_lines)
    if plain_titles:
        contents = _Contents(contents.pages, plain_titles)
    pages_kept: list[list[str]] = []
    stand_out: list[list[bool]] = []
    furniture_kept: dict[_LineKey, Block] = {}
    for page_number, lines in enumerate(pages_lines, start=1):
        furniture = furniture_on[page_number - 1]
        for position, key in furniture.items():
            line = lines[position]
            if not (line.isdecimal() or PAGE_NUMBER_LINE.match(line)):
                furniture_kept[key] = Block(line, page_number, None)
        area = _text_area(lines, furniture)
        kept = [
            (DOT_LEADER.sub(" ... ", line).strip(), bool(look))
            for line, look in zip(lines[area], strong_lines[page_number - 1][area], strict=True)
            if not PAGE_NUMBER_LINE.match(line)
            and not CONTENTS_TITLE.match(line)
            and not (page_number in contents.pages and CONTENTS_ENTRY.match(line))
        ]
        kept = kept[
            _lines_with_title([line for line, _ in kept], contents.open_title(page_number)) :
        ]
        pages_kept.append([line for line, _ in kept])
        stand_out.append([look for _, look in kept])
    dotted_titles = _dotted_titles(pages_kept, stand_out)
    blocks: list[Block] = []
    for page_number, lines in enumerate(pages_kept, start=1):
        titles, looks = dotted_titles[page_number - 1], stand_out[page_number - 1]
        blocks.extend(_page_blocks(lines, page_number, contents, titles, looks))
    if plain_titles:
        blocks = [
            block
            if block.stands_out and contents.names(block)
            else Block(block.text, block.page, None)
            for block in blocks
        ]
    blocks = _drop_table_of_contents(_drop_section_contents(blocks))
    blocks = _demote_plain_numbers(blocks)
    blocks = _demote_loose_headings(_numbered_lists_to_text(blocks), contents)
    if not contents.titles_on:
        blocks = _with_policy_titles(blocks)
    # Each header and footer line once, unless the text says the same. It may be the only place
    # with a phone number or the date of the policy. After the last page it stands on, so that it
    # is never filed under a policy it does not belong to.
    everything = "".join(letters_and_digits(b.text) for b in blocks)
    blocks += [b for b in furniture_kept.values() if letters_and_digits(b.text) not in everything]
    return sorted(blocks, key=lambda block: block.page or 0)


def _clean_lines(page: str) -> list[str]:
    return [" ".join(line.split()) for line in page.splitlines()]


def _blank(page: str) -> str:
    """As many lines, with nothing in them."""
    return "\n" * len(page.splitlines())


def _dotted_titles(pages: list[list[str]], stand_out: list[list[bool]]) -> list[set[int]]:
    """For each page, where the lines such as "3. Children" stand that are titles, not steps.

    Word numbers titles "3." and "3.1", and the steps of a list "3." as well. Titles that stand out
    are known by that. Without them, only a file in which a line "3." is followed by a heading "3.1"
    of the same look has such titles. There a title goes on from the number of the last section,
    while a list starts at 1 and goes on from its last step.
    """
    places = [
        (page, at) for page, lines in enumerate(pages) for at, line in enumerate(lines) if line
    ]
    lines = [pages[page][at] for page, at in places]
    strong = [stand_out[page][at] for page, at in places]
    found: list[set[int]] = [set() for _ in pages]
    for index in _dotted_titles_that_stand_out(lines, strong):
        page, at = places[index]
        found[page].add(at)
    if any(found):
        return found
    titles: set[str] = set()
    section = step = 0
    title_above: int | None = None
    parts_that_fit = 0
    for index, (page, at) in enumerate(places):
        line = lines[index]
        if dotted := DOTTED_NUMBER.match(line):
            number = int(dotted.group(1))
            is_title = (
                number == section + 1
                or line in titles
                or (number == 1 and _starts_a_policy(lines, index))
            )
            if step and number == step + 1:
                is_title = is_title and _is_after_the_list(lines, strong, index, number, section)
            if is_title and _could_be_title(pages[page], at):
                found[page].add(at)
                titles.add(line)
                section, step, title_above = number, 0, index
            else:
                step = number
        elif heading_level(line) and (numbered := NUMBERED_HEADING.match(line)):
            if title_above is not None and numbered.group(1) == f"{section}.1":
                # A line that does not stand out may be a step, if the part below it does.
                parts_that_fit += 2 if strong[title_above] or not strong[index] else 1
            section = int(numbered.group(1).split(".")[0])
            step, title_above = 0, None
    return found if parts_that_fit >= 2 else [set() for _ in pages]


def _dotted_titles_that_stand_out(lines: list[str], strong: list[bool]) -> set[int]:
    """Where the lines such as "3. Children" are that are titles because they stand out.

    There are none if the file has no "1." and "2." like that, or if a section stands above the
    first one: then these are the steps or the parts of another section.
    """
    numbers = [int(m[1]) if (m := STRONG_DOTTED_NUMBER.match(line)) else 0 for line in lines]
    of_strong = [number * is_strong for number, is_strong in zip(numbers, strong, strict=True)]
    if 1 not in of_strong or 2 not in of_strong:
        return set()
    first = of_strong.index(1)
    if _has_sections(lines[:first], strong[:first]):
        return set()
    found: set[int] = set()
    titles: set[str] = set()
    section = 0
    step = {True: 0, False: 0}  # the last one that stands out, and the last one that does not
    for index, number in enumerate(numbers):
        if not number:
            continue
        is_next_step = step[strong[index]] and number == step[strong[index]] + 1
        if strong[index]:
            starts_again = number == 1 and (
                lines[index] in titles
                or _is_below_a_name(lines, strong, index)
                or _starts_a_policy(lines, index)
                or (index >= 2 and all(of_strong[index - 2 : index]))  # a list has ended
            )
            is_title = number > section or starts_again
            if is_title and is_next_step:
                is_after_the_list = _is_after_the_list(lines, strong, index, number, section)
                is_title = number == section + 1 and is_after_the_list
            is_title = is_title and _is_short(lines[index])
        else:  # somebody forgot to make it bold
            next_title = next(filter(None, of_strong[index + 1 :]), 0)
            is_title = (
                _fills_a_gap(section, number, next_title)
                and not is_next_step
                and _could_be_title(lines, index)
            )
        if is_title:
            found.add(index)
            titles.add(lines[index])
            section, step = number, {True: 0, False: 0}
        else:
            step[strong[index]] = number
    return found


def _fills_a_gap(section: int, number: int, next_title: int) -> bool:
    """True for title 3 if 2 stands above, and the next one that stands out is 4 or 5."""
    return number == section + 1 and 0 < next_title - number <= MAX_TITLES_LIKE_THE_TEXT


def _has_sections(lines: list[str], strong: list[bool]) -> bool:
    """True if a title comes after a sentence. The name of a policy may have a sentence below it."""
    sentences = [index for index, line in enumerate(lines) if _is_sentence(line)]
    after_sentence = sentences[0] if sentences else len(lines)
    return any(
        is_strong or heading_level(line) is not None
        for line, is_strong in zip(lines[after_sentence:], strong[after_sentence:], strict=True)
    )


def _is_sentence(line: str) -> bool:
    """True for "All staff.", but not for "Riverside Clinic of Texas, Inc." or "Dana Lee, M.D."."""
    words = line.split()
    return line.endswith(".") and 2 * sum(word[0].islower() for word in words) >= len(words)


def _is_below_a_name(lines: list[str], strong: list[bool], index: int) -> bool:
    """True for "1. Purpose" below the name of a policy. A date, an owner and an introduction may
    stand between, but no other line that stands out.
    """
    above = next((lines[i] for i in range(index - 1, -1, -1) if strong[i]), "")
    return bool(above) and not STRONG_DOTTED_NUMBER.match(above)


def _is_short(line: str) -> bool:
    """True if a line may be a title: "2. Procedure." too, but not a whole sentence."""
    return len(line) <= (MAX_LABEL_CHARS if line.endswith(".") else MAX_HEADING_CHARS)


def _starts_a_policy(lines: list[str], index: int) -> bool:
    """True for a line "1. Policy" under a title in capitals. A date and an owner may stand between
    them, but no other number. A list of steps may stand there too, and then its second step comes
    next.
    """
    is_step = index + 1 < len(lines) and lines[index + 1].startswith("2.")
    above = lines[max(0, index - 3) : index]
    until_a_number = takewhile(lambda line: not STRONG_DOTTED_NUMBER.match(line), reversed(above))
    return not is_step and any(map(_is_all_caps_title, until_a_number))


def _is_after_the_list(
    lines: list[str], strong: list[bool], index: int, number: int, section: int
) -> bool:
    """For a line that could be the next step of a list or the next title: is it the title?

    A title has something of its own below, not the next step or the name of the next policy, and
    no other line has its number after the steps that might follow. A step may have text below too,
    but then the title is still to come, or the `section` goes on that the list is in. Below a line
    that stands out, the numbers of plain steps say nothing.
    """
    below = lines[index + 1] if index + 1 < len(lines) else ""
    if not below or below.startswith(f"{number + 1}.") or _is_all_caps_title(below):
        return False
    last_step = number
    for line, is_strong in zip(lines[index + 1 :], strong[index + 1 :], strict=True):
        if numbered := NUMBERED_HEADING.match(line):
            first, *rest = map(int, numbered.group(1).split("."))
            if rest:
                return first != section
            if strong[index] and not is_strong:
                continue
            if first != last_step + 1:
                return first != number
            last_step = first
    return True


def _could_be_title(lines: list[str], position: int) -> bool:
    """True if a line "3. Children" would be a heading as "3 Children" and does not go on below."""
    goes_on = position + 1 < len(lines) and lines[position + 1][:1].islower()
    return not goes_on and heading_level(DOTTED_NUMBER.sub(r"\1", lines[position])) is not None


def _page_blocks(
    lines: list[str],
    page_number: int,
    contents: _Contents,
    dotted_titles: set[int],
    stand_out: list[bool],
) -> list[Block]:
    """The blocks of one page.

    Lines are joined into paragraphs; a blank line, a heading, a bullet or the page end closes one.
    """
    blocks: list[Block] = []
    paragraph: list[str] = []

    def close_paragraph() -> None:
        if paragraph:
            blocks.append(Block(" ".join(paragraph), page_number, None))
            paragraph.clear()

    titles = contents.keys_on(page_number)
    for line, level, stands_out in _with_heading_levels(lines, titles, dotted_titles, stand_out):
        if not line:
            close_paragraph()
        elif level is not None and not _ends_a_list(line, paragraph):
            close_paragraph()
            blocks.append(Block(line, page_number, level, stands_out))
        else:
            if BULLET_START.match(line):
                close_paragraph()
            paragraph.append(line)
    close_paragraph()
    return blocks


def _with_heading_levels(
    lines: list[str], titles: dict[str, int], dotted_titles: set[int], stand_out: list[bool]
) -> list[tuple[str, int | None, bool]]:
    """Each line with its heading level, revision notes removed and wrapped titles made whole, and
    whether it stands out.

    `titles` are the keys and levels of the titles on this page that need help, see `_Contents`,
    `dotted_titles` the positions of titles such as "3. Children". The level comes from a title's
    first line, because a whole title may be longer than one line is allowed to be and still count
    as a heading.
    """
    result: list[tuple[str, int | None, bool]] = []
    position = 0
    while position < len(lines):
        title, level = _lines_of_named_title(lines, position, titles)
        if not title:
            title = [REVISION_NOTE.sub("", lines[position])]
            level = 1 if position in dotted_titles else heading_level(title[0])
            if level is not None:
                title += _rest_of_title(title[0], lines[position + 1 :])
        result.append((_join_title(title), level, stand_out[position]))
        position += len(title)
    return result


def _lines_of_named_title(
    lines: list[str], position: int, titles: dict[str, int]
) -> tuple[list[str], int | None]:
    """The lines from `position` on that are one of these titles, and its level, or no lines."""
    for count, title in enumerate(_possible_titles(lines, position), start=1):
        level = titles.get(_contents_key(title))
        if level is not None:
            end = position + count
            is_whole = len(_contents_key(title)) < CONTENTS_KEY_CHARS
            rest = [] if is_whole else _rest_of_title(lines[end - 1], lines[end:])
            return lines[position:end] + rest, level
    return [], None


def _rest_of_title(first_line: str, following: list[str]) -> list[str]:
    """The lines after a title's first line that still belong to the title.

    A CMS manual prints a revision note straight under each title, so all lines above the note are
    title. Anywhere else a title goes on for as long as `_title_goes_on` says so.
    """
    candidates: list[str] = []
    for line in following[: MAX_TITLE_EXTRA_LINES + 1]:
        if REVISION_NOTE.match(line):
            return candidates
        if not line or line.endswith(".") or _starts_a_section(line):
            break
        candidates.append(line)
    rest: list[str] = []
    for line in candidates[:MAX_TITLE_EXTRA_LINES]:
        if not _title_goes_on(rest[-1] if rest else first_line, line):
            break
        rest.append(line)
    return rest


def _title_goes_on(line: str, next_line: str) -> bool:
    """True if a title line stops at a word such as "of", or both lines are in capitals."""
    both_in_capitals = _is_all_caps_title(line) and _is_all_caps_title(next_line)
    return both_in_capitals or bool(UNFINISHED_TITLE.search(line))


def _starts_a_section(line: str) -> bool:
    """True for a heading, except plain capitals: "MAC" may be the last word of a wrapped title."""
    if heading_level(line) is None:
        return False
    return bool(OUTLINE_MARKER.match(line)) or not _is_all_caps_title(line)


def _ends_a_list(line: str, paragraph: list[str]) -> bool:
    """True for a bare "§494.62(a)(4)" that ends a list of citations begun on the line above."""
    return bool(paragraph and paragraph[-1].endswith(",") and BARE_SECTION_HEADING.match(line))


def _numbered_lists_to_text(blocks: list[Block]) -> list[Block]:
    """Turn a list of numbered lines, such as the specialty codes in a billing manual, into text.

    Read as headings, its last line would become the section of everything after the list. The
    lines of a list are numbered in one way, so neither "4 Records" after "3.1" to "3.6" nor "3.0
    Records" after "1" to "5" is part of it. A table of contents looks the same, but its titles come
    again later: `_drop_table_of_contents`.
    """

    def way_of_numbering(block: Block) -> tuple[int | None, bool] | None:
        if not _is_numbered_heading(block):
            return None
        return block.heading_level, NUMBERED_HEADING.match(block.text)[1].endswith(".0")

    seen: Counter[str] = Counter(_contents_key(b.text) for b in blocks if _is_numbered_heading(b))
    kept: list[Block] = []
    for numbering, group in groupby(blocks, key=way_of_numbering):
        run = list(group)
        come_again = sum(seen[_contents_key(b.text)] > 1 for b in run)
        is_list = numbering is not None and len(run) >= MIN_HEADINGS_IN_A_ROW_FOR_LIST
        if is_list and come_again * 2 < len(run):
            run = [Block(b.text, b.page, None) for b in run]
        kept.extend(run)
    return kept


def _demote_plain_numbers(blocks: list[Block]) -> list[Block]:
    """In a file whose titles stand out, treat numbered headings that do not as text.

    They are rows of a table ("1 Call 911 Front desk", "1.0 First version") or steps. But "2.1" in
    section 2 is a part of it, and "3 Scope" between the titles 2 and 4 is one that somebody forgot
    to make bold.
    """
    if sum(block.stands_out for block in blocks) < MIN_TITLES_THAT_STAND_OUT:
        return blocks
    if _plain_numbers_are_titles(blocks):
        return blocks
    numbered = [block for block in blocks if _is_numbered_heading(block)]
    result: list[Block] = []
    section = plain = 0
    may_start_again = True
    for block in blocks:
        if _is_numbered_heading(block):
            numbered = numbered[1:]
            number, *parts = _numbers(block)
            next_title, *parts_of_next = next((_numbers(b) for b in numbered if b.stands_out), [0])
            above = 0 if number == 1 and may_start_again else section
            is_next_row = plain and number == plain + 1
            is_title = _fills_a_gap(above, number, next_title) and not is_next_row
            if block.stands_out or (is_title and not parts_of_next):
                section, plain, may_start_again = number, 0, False
            elif not parts or number != section:
                block = Block(block.text, block.page, None)
                plain = plain if parts else number
        elif block.stands_out:  # maybe the name of the next policy, or a note in this section
            may_start_again = True
        result.append(block)
    return result


def _plain_numbers_are_titles(blocks: list[Block]) -> bool:
    """True if numbered headings that do not stand out are the titles all the same: they go from 1
    to 3 or more with text below each and no other section above, their numbers go on from one line
    that stands out to the next, or the same title comes twice, in two policies.
    """
    above: list[tuple[Block, Block]] = []
    for stands_out, group in groupby(_with_next(blocks), key=lambda pair: pair[0].stands_out):
        if stands_out:
            above += group
        elif not _has_a_section(above) and _are_sections(list(group)):
            return True
    seen: set[str] = set()
    last = 0
    is_new_section = False
    for block in blocks:
        if block.heading_level is None:
            continue
        if block.stands_out or not _is_numbered_heading(block):
            is_new_section = True
            continue
        number, *parts = _numbers(block)
        if parts:
            continue
        if _contents_key(block.text) in seen or (is_new_section and number == last + 1 > 1):
            return True
        seen.add(_contents_key(block.text))
        last, is_new_section = number, False
    return False


def _with_next(blocks: list[Block]) -> Iterator[tuple[Block, Block]]:
    """Each block with the one after it. After the last one comes an empty one."""
    return pairwise([*blocks, Block("", None, None)])


def _has_a_section(headings: list[tuple[Block, Block]]) -> bool:
    """True if one of these headings, each with the block after it, has a sentence below, maybe
    without its full stop. A single heading may be the name of the policy, with an introduction.
    """
    return len(headings) > 1 and any(
        _is_sentence(below.text)
        or (not FIRST_NUMBER.match(below.text) and _is_sentence(f"{below.text}."))
        for _, below in headings
    )


def _are_sections(blocks: list[tuple[Block, Block]]) -> bool:
    """True if the numbered headings among these blocks, each with the block after it, go from 1 to
    3 or more, and have something of their own below. The rows of a table follow each other.
    """
    headings = [(block, below) for block, below in blocks if _is_numbered_heading(block)]
    numbers = [number for number, *parts in (_numbers(block) for block, _ in headings) if not parts]
    return (
        len(numbers) >= MIN_TITLES_THAT_STAND_OUT
        and numbers == list(range(1, len(numbers) + 1))
        and not any(
            _is_numbered_heading(below) and _numbers(below)[:-1] != _numbers(block)
            for block, below in headings
        )
    )


def _numbers(block: Block) -> list[int]:
    """[2, 1] for the heading "2.1 Staff", [2] for "2 Scope" and "2.0 Scope"."""
    return [int(n) for n in NUMBERED_HEADING.match(block.text)[1].removesuffix(".0").split(".")]


def _demote_loose_headings(blocks: list[Block], contents: _Contents) -> list[Block]:
    """In a document with an outline of numbered or section-sign headings, treat others as text.

    CMS manuals have a real numbered outline, but their tables have all-caps column heads
    (such as a code name) that would otherwise close the open section and lose its path. A title
    that the table of contents names is safe from this, and so is "RECORDS" after "5. Gloves" with
    text below, if no 6 comes later. (A manual with the sections 10, 20 and 30 does not count them.)
    "Note:" is a label there if all such lines above are labels. Numbered lines with nothing below
    are rows of a table or steps, no outline, unless they stand out.
    """
    outline = [
        (block, below)
        for block, below in pairwise(blocks)
        if _is_strong_heading(block) and (block.stands_out or below.heading_level is None)
    ]
    is_short = len(outline) < MIN_NUMBERED_HEADINGS_FOR_STRUCTURE
    if is_short and not _is_short_outline(blocks, outline):
        return blocks
    # With "2.1" and "3.1" but no "2" or "3", the titles above them are the ones without a number.
    # In chapter 3 of a manual, though, all sections start with a 3.
    sections = {_numbers(block)[0] for block, _ in outline if _is_numbered_heading(block)}
    if len(sections) > 1 and all(block.heading_level != 1 for block, _ in outline):
        return blocks
    result: list[Block] = []
    above: Block | None = None
    numbered = [block for block in blocks if _is_strong_heading(block)]
    counts = _is_numbered_heading(numbered[0]) and _numbers(numbered[0])[0] == 1
    with_colon: set[bool] = set()  # for each line such as "Note:" above, whether numbers end there
    for block, below in _with_next(blocks):
        if _is_strong_heading(block):
            above, numbered = block, numbered[1:]
        elif block.heading_level is not None and not contents.names(block):
            next_number = next(iter(numbered), None)
            ends = counts and _numbers_end(above, next_number)
            # In a longer file, one that looks like the text may be the head of a table.
            is_seen = block.stands_out or (is_short and above and not above.stands_out)
            is_label = block.text.endswith(":") and not next_number and with_colon == {False}
            if block.text.endswith(":") and above and next_number:
                with_colon.add(ends)
            if is_label or not (ends and is_seen and below.heading_level is None):
                block = Block(block.text, block.page, None)
        result.append(block)
    return result


def _is_short_outline(blocks: list[Block], outline: list[tuple[Block, Block]]) -> bool:
    """True if these headings, each with the block after it, are the sections of a short policy: 1,
    2, 3 and maybe 4, with no other section above them. The name of the policy may stand there, with
    a date or an introduction. A list of three key points has nothing below each.
    """
    if not _are_sections(outline):
        return False
    above = pairwise(blocks[: blocks.index(outline[0][0]) + 1])
    return not _has_a_section([pair for pair in above if pair[0].heading_level is not None])


def _numbers_end(above: Block | None, below: Block | None) -> bool:
    """True if the number of the heading `below` does not go on from that of the one `above`."""
    if not above or not _is_numbered_heading(above):
        return False
    return below is None or (_is_numbered_heading(below) and _numbers(below) <= _numbers(above))


def _with_policy_titles(blocks: list[Block]) -> list[Block]:
    """In a file with several numbered policies, put the sections of each under its title.

    That is a line in capitals above "1 Purpose", and there are at least two of them. Left where it
    stands, at the end of the policy before, it would seem to belong to the rule there. A policy
    without such a line gets an empty title, or its sections would stand under the title of the one
    before.
    """
    starts = [
        position
        for position, block in enumerate(blocks)
        if _is_numbered_heading(block)
        and NUMBERED_HEADING.match(block.text).group(1) in ("1", "1.0")
    ]
    title_of = {start: _policy_title(blocks, start) for start in starts}
    names = Counter(blocks[title].text for title in title_of.values() if title is not None)
    # "PROCEDURE" stands above the steps of every policy.
    titles = {t for t in title_of.values() if t is not None and names[blocks[t].text] == 1}
    if len(titles) < 2:
        return blocks
    result: list[Block] = []
    for position, block in enumerate(blocks):
        if position in starts and title_of[position] not in titles:
            result.append(Block("", block.page, 0))
        result.append(Block(block.text, block.page, 0) if position in titles else block)
    return result


def _policy_title(blocks: list[Block], start: int) -> int | None:
    """Where the title of the policy stands that has its first section at `start`: right above, or
    above a date, an owner and an introduction. But a page that starts with "1 Purpose" has none,
    and capitals at the end of the page before belong to another policy.
    """
    for position in range(start - 1, max(start - 2 - MAX_BLOCKS_BELOW_A_POLICY_TITLE, -1), -1):
        block = blocks[position]
        if _is_strong_heading(block):
            return None
        if _is_all_caps_title(block.text):
            starts_a_page = position == start - 1 and block.page != blocks[start].page
            return None if starts_a_page else position
    return None


def _is_strong_heading(block: Block) -> bool:
    """A heading that starts with a section number or a section sign."""
    if block.heading_level is None:
        return False
    return bool(NUMBERED_HEADING.match(block.text)) or _is_section_line(block)


def _is_section_line(block: Block) -> bool:
    """A heading that starts with a section sign, with or without a title."""
    return block.heading_level is not None and block.text.startswith("§")


def _drop_section_contents(blocks: list[Block]) -> list[Block]:
    """Remove a run of section lines that come again later.

    It is the table of contents. Kept, its last entry would become the section of everything up
    to the first real heading, and answers would cite the wrong section. The contents often word
    a title differently, so the section numbers are compared, and most of them is enough.
    """
    seen: Counter[str] = Counter(_section_sign_number(b) for b in blocks if _is_section_line(b))
    kept: list[Block] = []
    for is_section, group in groupby(blocks, key=_is_section_line):
        run = list(group)
        if is_section and len(run) >= MIN_HEADINGS_IN_A_ROW_FOR_LIST:
            come_again = sum(seen[_section_sign_number(b)] > 1 for b in run)
            if come_again * 2 > len(run):
                continue
        kept.extend(run)
    return kept


def _section_sign_number(block: Block) -> str:
    """ "489.24(a)" for "§489.24(a) - Applicability"."""
    match = SECTION_SIGN_NUMBER.match(block.text)
    return match.group(1) if match else block.text


def _drop_table_of_contents(blocks: list[Block]) -> list[Block]:
    """Remove a table of contents that has no dot leaders, for the reason given above.

    It is a run of lines that all come again later: numbered headings, and the short text left
    where a title wrapped. In a file of several policies the heading "1 Purpose" comes again
    too, but the text under it does not, and that ends the run. So what is dropped here can
    always be found further on.
    """
    headings: Counter[str] = Counter(
        _contents_key(b.text) for b in blocks if _is_numbered_heading(b)
    )
    everything = "".join(letters_and_digits(b.text) for b in blocks)
    position = 0  # in `everything`, where the block after this one starts
    kept: list[Block] = []
    run: list[Block] = []
    for block in blocks:
        words = letters_and_digits(block.text)
        position += len(words)
        if _is_numbered_heading(block):
            headings[_contents_key(block.text)] -= 1
            comes_again = headings[_contents_key(block.text)] > 0
        else:  # the rest of a title that wrapped; a sentence is no part of a contents list
            comes_again = (
                bool(run) and not block.text.endswith(".") and everything.find(words, position) >= 0
            )
        if comes_again:
            run.append(block)
            continue
        around = [*kept[-1:], block]
        if not _is_contents_list(run, around, later=everything[position:]):
            kept.extend(run)
        run = []
        kept.append(block)
    return kept  # nothing comes after the last block, so it has closed the last run


def _is_contents_list(run: list[Block], around: list[Block], later: str) -> bool:
    """True if these lines, which all come again, have other text in between when they do.

    Two procedures may share some steps, and dropping them would take them out of the first one.
    But those come again side by side, or a sentence stands right above or below them: `around`.
    """
    entries: list[list[Block]] = []
    for block in run:
        if _is_numbered_heading(block):
            entries.append([])
        entries[-1].append(block)
    side_by_side = sum(
        letters_and_digits("".join(block.text for block in [*entry, *following])) in later
        for entry, following in pairwise(entries)
        # "1.1 Staff" may stand right below "1 Purpose" in the text as well.
        if following[0].heading_level <= entry[0].heading_level
    )
    pages = {block.page for block in run}
    in_a_procedure = any(
        block.page in pages
        and block.text.endswith(".")
        and not NUMBERED_HEADING.match(block.text)  # another entry
        for block in around
    )
    if in_a_procedure and len(entries) <= MAX_SHARED_STEPS:
        return False
    return len(run) >= MIN_TOC_LINES and side_by_side * 10 < len(entries)


def _contents_key(title: str) -> str:
    """The start of a title, enough to recognise it. A contents entry and its section can wrap at
    different words.
    """
    return _title_letters(title)[:CONTENTS_KEY_CHARS]


def _title_letters(title: str) -> str:
    """The same if the title is written with another dash, or "&" for "and"."""
    return letters_and_digits(title.replace("&", "and"))


def letters_and_digits(text: str) -> str:
    """For comparing texts that differ in spaces, dashes or capitals."""
    return "".join(character for character in text.lower() if character.isalnum())


def _is_numbered_heading(block: Block) -> bool:
    return block.heading_level is not None and bool(NUMBERED_HEADING.match(block.text))


def blocks_from_html(html: str | bytes) -> list[Block]:
    """Build blocks from a web page: its headings, paragraphs, list items, table rows and all other
    text, such as the caption of a table or a line in a plain <div>.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(_is_outside_the_text):
        tag.decompose()
    main_parts = soup.find_all("main") or soup.find_all("article")
    root = main_parts[0] if len(main_parts) == 1 else soup.body or soup
    strings = [
        string
        for string in root.find_all(string=True)
        if string.strip() and not isinstance(string, PreformattedString)  # such as a comment
    ]
    blocks: list[Block] = []
    # By identity, because two list items with the same words are equal.
    for _, group in groupby(strings, key=lambda string: id(_element_of_block(string))):
        run = list(group)
        element = _element_of_block(run[0])
        level = None if element.find_parent("aside") else HTML_HEADING_TAGS.get(element.name)
        is_whole = level is not None or _is_text_tag(element)
        text = _html_text(element) if is_whole else " ".join(" ".join(run).split())
        if not HTML_BOILERPLATE.match(text):
            blocks.append(Block(text, None, level))
    return blocks


def _is_outside_the_text(tag: Tag) -> bool:
    """True for scripts, icons and menus."""
    if tag.name not in HTML_MENU_TAGS:
        return tag.name in HTML_REMOVED_TAGS or tag.get("role") == "navigation"
    links = "".join(
        link.get_text()
        for link in tag.find_all(["a", "button"])
        if not str(link.get("href")).startswith(("tel:", "mailto:"))  # a phone number, an address
    )
    return len(letters_and_digits(links)) * 2 > len(letters_and_digits(tag.get_text()))


def _element_of_block(string: NavigableString) -> Tag:
    """The element whose text belongs together with this string.

    That is the outermost list item, paragraph or table row around it, else its heading, else the
    closest element that is more than markup inside a sentence.
    """
    around = list(string.parents)
    whole = [tag for tag in around if _is_text_tag(tag)]
    headings = [tag for tag in around if tag.name in HTML_HEADING_TAGS]
    others = [tag for tag in around if tag.name not in HTML_INLINE_TAGS]
    return [*whole[-1:], *headings, *others][0]


def _is_row(tag: Tag) -> bool:
    return tag.name == "tr" or tag.get("role") == "row"


def _is_text_tag(tag: Tag) -> bool:
    """Elements whose whole text becomes one block: a paragraph, a list item, a table row.

    A row with a heading or a table inside is no row of data. Old sites lay out a page that way.
    """
    if _is_row(tag):
        return not tag.find([*HTML_HEADING_TAGS, "table"])
    return tag.name in HTML_TEXT_TAGS


def _html_text(tag: Tag) -> str:
    """The visible text of one element. Table rows join their cells with ' | '."""
    if _is_row(tag):
        cell_tags = tag.find_all(["th", "td"]) or tag.find_all(attrs={"role": ARIA_CELL_ROLES})
        cells = [" ".join(cell.get_text(" ").split()) for cell in cell_tags]
        return CELL_SEPARATOR.join(cell for cell in cells if cell)
    return " ".join(tag.get_text(" ").split())


def _mark_tables(pages: list[PdfPage]) -> None:
    """Write "QUANTITY | ITEM" for "QUANTITY ITEM", and below it "10 | Gloves" for "10 Gloves".

    Without the marks both would be titles.
    """
    lines = [line for page in pages for line in page.lines if line.place]
    head: PdfLine | None = None
    row: PdfLine | None = None
    numbers: set[tuple[str, bool]] = set()  # of the titles above, and whether they are bold
    for line, below in pairwise([*lines, PdfLine()]):
        starts_a_row = row and head and not line.in_margin and line.starts_a_row_below(head)
        if starts_a_row and _is_next_title(line, row, numbers):
            head = row = None
        if head and line.is_row_below(head):
            row = line if line.starts_a_row_below(head) else row
            cells = line.cells(head)
        elif _is_table_head(cells := line.cells(below)):
            head, row = line, None
        else:
            if not line.in_margin:  # a table goes on below the header of the next page
                head = row = None
                if numbered := NUMBERED_HEADING.match(line.text):
                    numbers.add((numbered[1].removesuffix(".0"), line.is_bold))
            continue
        if len(cells) > 1 and heading_level(" ".join(cells)) is not None:
            line.text = CELL_SEPARATOR.join(cells)


def _is_next_title(line: PdfLine, row: PdfLine, numbers: set[tuple[str, bool]]) -> bool:
    """True if a line right below a row of a table is a title, though it stands in the columns.

    It looks stronger than the row, or it has another kind of number, which goes on from one of the
    `numbers` above the table: "2.2 Weekends" after "2.1 Weekdays" and the rows 1 to 3. Somebody may
    have made a row bold, though. Then its number goes on from the row above or from nothing, like a
    quantity.
    """
    number, number_of_row = _first_number(line), _first_number(row)
    before = _number_before(number)
    if line.is_bold > row.is_bold or line.letter_size >= LARGER * row.letter_size:
        is_next_row = before and before == number_of_row
        goes_on = any(before == each for each, _ in numbers)
        return (before, line.is_bold) in numbers or not (before and (is_next_row or not goes_on))
    is_other_kind = number.count(".") != number_of_row.count(".")
    return is_other_kind and any(before == each for each, _ in numbers)


def _first_number(line: PdfLine) -> str:
    """ "2" for "2 | Gloves", "2.1" for "2.1 Weekends"."""
    match = FIRST_NUMBER.match(line.text)
    return match[0].strip() if match else ""


def _number_before(number: str) -> str:
    """ "2" for "3", "3.0" and "2.1", "3.2" for "3.3", nothing for "1"."""
    if not number:
        return ""
    *section, last = number.removesuffix(".0").split(".")
    return ".".join(section if last == "1" else [*section, str(int(last) - 1)])


def _is_table_head(cells: list[str]) -> bool:
    return len(cells) > 1 and all(
        COLUMN_NAME.fullmatch(cell) and len(cell.split()) <= MAX_WORDS_OF_A_COLUMN_NAME
        for cell in cells
    )


def _mark_lines_that_stand_out(pages: list[PdfPage]) -> None:
    """They are bold or larger than the text. None does if so much of the file would that the look
    says nothing.
    """
    letters: Counter[float] = Counter()
    sentences: Counter[float] = Counter()
    for line in chain(*(page.lines for page in pages)):
        size = round(line.letter_size, 1)
        letters[size] += _letters_in(line)
        if line.text.rstrip().endswith("."):
            sentences[size] += 1
    usual_size = max(letters, key=letters.__getitem__, default=0.0)
    if letters[usual_size] * 2 < letters.total():
        usual_size = math.inf  # a scanner guessed the size of each line
    # Most of a file may be a table in smaller letters than its text.
    usual_size = max(usual_size, max(sentences, key=sentences.__getitem__, default=0.0))

    lines = [line for page in pages for line in page.lines]
    for line in lines:
        line.is_larger = line.letter_size >= LARGER * usual_size
    strong = [line for line in lines if line.is_bold or line.is_larger]
    if sum(map(_letters_in, strong)) <= MAX_SHARE_THAT_STANDS_OUT * letters.total():
        for line in strong:
            line.stands_out = True


@dataclass(frozen=True)
class _PlainTitle:
    """A line that stands out and may be a title such as "Purpose", with those it goes on in."""

    page: int
    lines: list[PdfLine]
    below: PdfLine

    @property
    def text(self) -> str:
        return _join_title([line.clean_text for line in self.lines])

    @property
    def size(self) -> float:
        return self.lines[0].letter_size

    def is_title(self) -> bool:
        """False for a sentence, a step or the head of a table that somebody made bold."""
        text, first_letter = self.text, next(filter(str.isalpha, self.text), "")
        below = self.below.clean_text
        goes_on = text.endswith(":") or (below[:1].islower() and not LIST_STEP.match(below))
        return (
            (first_letter.isupper() or re.match(r"\d+-[a-z]", text))  # "24-hour phone line"
            and len(text) <= (MAX_LABEL_CHARS if goes_on else MAX_HEADING_CHARS)
            and not text.endswith((".", ";", ","))
            and not any(sign.search(text) for sign in NOT_IN_A_PLAIN_TITLE)
            and not any(line.has_cells for line in self.lines)
        )


def _plain_titles(pages: list[PdfPage]) -> dict[int, list[tuple[str, int]]]:
    """The titles such as "Purpose" on each page, and their levels: the larger, the higher.

    Word prints its headings like that, with neither a number nor capitals. In a file with enough
    titles of another kind there are none, because there such a line may be a warning or a name.
    """
    headers = _repeated_in_margin(pages)
    found = [
        title
        for number, page in enumerate(pages, start=1)
        for title in _lines_with_one_look(number, page, headers)
        if title.is_title()
    ]
    if _has_titles_of_another_kind(pages, found, headers):
        return {}
    sizes = _sizes_of_levels(found)
    upper = [title for title in found if _level(title, sizes) <= 2]
    if [_level(title, sizes) for title in upper].count(1) == 1 == _level(upper[0], sizes):
        found.remove(upper[0])  # the name of the only policy
        sizes = sizes[1:]
    titles_on: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for title in found:
        first, *rest = title.lines
        first.text = title.text
        for line in rest:
            line.text = ""
        titles_on[title.page].append((first.text, min(_level(title, sizes), MAX_HEADING_LEVEL)))
    return dict(titles_on)


def _lines_with_one_look(number: int, page: PdfPage, headers: set[str]) -> Iterator[_PlainTitle]:
    """The lines of a page that stand out. Those with little space in between go together, but a
    line of the header stands alone.
    """
    lines: list[PdfLine] = []
    for line in [*(line for line in page.lines if line.place), PdfLine()]:
        if lines and not (
            line.stands_out
            and line.goes_on(lines[-1])
            and not _is_header(line, headers)
            and not _is_header(lines[-1], headers)
        ):
            yield _PlainTitle(number, lines, below=line)
            lines = []
        if line.stands_out:
            lines.append(line)


def _has_titles_of_another_kind(
    pages: list[PdfPage], found: list[_PlainTitle], headers: set[str]
) -> bool:
    """True if the titles of a file are not the `found` ones, or if these are too few.

    Titles with a number, in capitals or with a colon may look like the text. But if there are
    more others in larger letters, they are something else: a footnote, a row of a table, a note.
    """
    found = [title for title in found if not _is_header(title.lines[0], headers)]
    lines = [
        line
        for page in pages
        for line in page.lines
        if line.place
        and not CONTENTS_TITLE.match(line.clean_text)
        and not _is_header(line, headers)
    ]
    texts = [line.clean_text for line in lines]
    if _dotted_titles_that_stand_out(texts, [line.stands_out for line in lines]):
        return True
    enough = MIN_TITLES_THAT_STAND_OUT
    plain = [title for title in found if heading_level(title.text) is None]
    # The lines on a cover follow each other.
    above_text = [title for title in plain if not title.below.stands_out]
    larger = sum(title.lines[0].is_larger for title in above_text)
    # Not those with a number such as "1", which may be steps.
    like_the_text = sum(
        _is_all_caps_title(text) or _is_label(text) or (heading_level(text) or 0) > 1
        for line, text in zip(lines, texts, strict=True)
        if not line.stands_out and not line.in_margin
    )
    has_larger = larger >= enough and larger > like_the_text
    others: set[str] = set()  # each once, because one may be the header of every page
    parts = 0
    for line, text in zip(lines, texts, strict=True):
        level = heading_level(text)
        if level is None or (not line.stands_out and (has_larger or line.in_margin)):
            continue
        if not line.stands_out or _is_all_caps_title(text) or _is_label(text):
            others.add("".join(filter(str.isalpha, text)))
        elif level == 1:
            return True
        else:
            parts += 1  # "2.1 Weekdays"
    if len(others) >= enough or len(above_text) < 2 * len(others):
        return True
    return len(plain) < max(enough, parts + 1) or _has_contents(pages)


def _repeated_in_margin(pages: list[PdfPage]) -> set[str]:
    """The letters of the lines that stand in the margin of more than one page."""
    on_pages = Counter(
        letters
        for page in pages
        for letters in {_letters(line) for line in page.lines if line.in_margin}
    )
    return {letters for letters, times in on_pages.items() if times > 1}


def _is_header(line: PdfLine, headers: set[str]) -> bool:
    return line.in_margin and _letters(line) in headers


def _letters(line: PdfLine) -> str:
    return "".join(filter(str.isalpha, line.clean_text))


def _has_contents(pages: list[PdfPage]) -> bool:
    """True if a table of contents names the titles."""
    return bool(_read_contents([[line.clean_text for line in p.lines] for p in pages]).titles_on)


def _sizes_of_levels(titles: list[_PlainTitle]) -> list[float]:
    """How large the letters are on each level, the largest first."""
    sizes: list[float] = []
    for size in sorted((title.size for title in titles), reverse=True):
        if not sizes or size * NEXT_LEVEL < sizes[-1]:
            sizes.append(size)
    return sizes


def _level(title: _PlainTitle, sizes: list[float]) -> int:
    return 1 + sum(title.size * NEXT_LEVEL < size for size in sizes)


def _letters_in(line: PdfLine) -> int:
    return sum(map(str.isalpha, line.text))


def extract(path: Path, format: Literal["pdf", "html"]) -> list[Block]:
    """Read a fetched file and return its blocks. An unreadable PDF raises; the caller logs it."""
    if format == "pdf":
        reader = PdfReader(path)
        # A file that only forbids copying or printing opens with an empty password.
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("It needs a password to open. Save a copy without one.")
        pages = [read_page(page) for page in reader.pages]
        _mark_tables(pages)
        _mark_lines_that_stand_out(pages)
        plain_titles = _plain_titles(pages)
        scans = [number for number, page in enumerate(pages, start=1) if page.is_scan]
        if scans:  # only a warning, because it may be a cover
            log.warning("scanned_pages", extra={"file": path.name, "pages": scans})
            if not any(page.words for page in pages):
                return []
        return blocks_from_pdf_pages(
            [page.text for page in pages],
            margins=[page.only(lambda line: line.in_margin) for page in pages],
            strong=[page.only(lambda line: line.stands_out) for page in pages],
            plain_titles=plain_titles,
        )
    return blocks_from_html(path.read_bytes())  # the page itself says how it is encoded
