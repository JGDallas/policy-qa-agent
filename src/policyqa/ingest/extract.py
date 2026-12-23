"""Turn a fetched file (PDF or HTML) into an ordered list of text blocks.

A block is one paragraph, list item, table row or heading. Headings are marked with a level
(1 is the outermost) so the chunker can build a section path such as "Chapter 13 > 60.1 Scope".
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby, pairwise
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import PreformattedString
from pypdf import PdfReader

from policyqa.logs import get_logger

log = get_logger(__name__)

MAX_HEADING_CHARS = 120
MAX_LABEL_CHARS = 40
MAX_LETTERED_HEADING_CHARS = 60
# "3.2. Scope" is a heading; "411.404. Under these regulations, there is a presumption..." is not.
MAX_DOTTED_HEADING_CHARS = 60
MAX_SECTION_SIGN_CHARS = 100
MIN_TOC_LINES = 3
# A document with this many numbered headings is "structured": its loose all-caps and label
# lines are table headers and list lead-ins, not sections.
MIN_NUMBERED_HEADINGS_FOR_STRUCTURE = 5
MAX_HEADING_LEVEL = 4
MIN_PAGES_FOR_FURNITURE_CHECK = 4
# A line on half of all pages is a running header or footer. A line on only the left or only the
# right pages has half as many pages to prove it, so it must be on nearly all of them.
FURNITURE_SHARE = 0.5
ONE_SIDE_FURNITURE_SHARE = 0.8
# A title wraps onto three more lines at most ("20.5.4 - Coverage of ..." in the CMS manuals).
MAX_TITLE_EXTRA_LINES = 3
# Enough of a title to tell it from any other, and short enough to end before the first line does.
CONTENTS_KEY_CHARS = 40
# This many headings in a row, with no text between them, is a list (of contents, or of codes).
MIN_HEADINGS_IN_A_ROW_FOR_LIST = 5

# "60.1 - Incident To", "3.2 Scope", "3 Scope": number parts of up to three digits (so a year
# such as "2023 Annual" is not a heading), then a space or a dash, then a capital letter (so a
# code such as "71X 052X" is not a heading). A lone
# number followed by a dot ("1. Wash hands") is a list item, so group 2 catches that dot.
NUMBERED_HEADING = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)(\.?)(?:\s+|\s*[-\u2013\u2014]\s*)[A-Z]")
# "3. Children": a title in a file that numbers its sections "2." and "2.1", see `_dotted_titles`.
DOTTED_NUMBER = re.compile(r"^(\d{1,2})\.(?=\s+[A-Z])")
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
DIGITS = re.compile(r"\d+")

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


def heading_level(line: str) -> int | None:
    """Return the heading level of one PDF line, or None if it is ordinary text.

    Policies rarely mark headings with fonts we can read, so we guess from the line's shape.
    A final period rules a line out (headings are phrases, sentences and list items are not),
    except for regulation section lines that start with a section sign.
    """
    line = line.strip()
    if not line or len(line) > MAX_HEADING_CHARS:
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
        parts = numbered.group(1).count(".") + 1
        if parts == 1 and numbered.group(2):
            return None  # "2. Dry hands" is a list item
        first_word = line[numbered.end(1) :].lstrip(". -\u2013\u2014").split(maxsplit=1)[0]
        if any(character.isdigit() for character in first_word):
            return None  # "771 G0010 - PS" is a billing-code row, not a section
        if _is_wrapped_sentence(line, numbered) or STREET_ADDRESS.match(line):
            return None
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
    that happen to have no lower-case letters.
    """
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


def _furniture_keys(pages: list[str]) -> set[str]:
    """Normalised lines that repeat across the pages: running headers and footers.

    Digits are collapsed so "Chapter 13 - 5" and "Chapter 13 - 6" count as the same line.
    A journal prints one header on its left pages and another on its right pages, so each side is
    checked on its own as well. Fewer than four pages are too few to tell furniture from content.
    """
    furniture = _keys_on_share(pages, FURNITURE_SHARE)
    for side in (pages[::2], pages[1::2]):
        furniture |= _keys_on_share(side, ONE_SIDE_FURNITURE_SHARE)
    return furniture


def _keys_on_share(pages: list[str], share: float) -> set[str]:
    """Keys of the lines that are on at least this share of the pages."""
    if len(pages) < MIN_PAGES_FOR_FURNITURE_CHECK:
        return set()
    page_counts: Counter[str] = Counter()
    for page in pages:
        page_counts.update({_line_key(line) for line in page.splitlines() if line.strip()})
    return {key for key, count in page_counts.items() if count >= share * len(pages)}


def _line_key(line: str) -> str:
    """A comparison key for a line: whitespace collapsed, digits replaced by '#'."""
    return DIGITS.sub("#", " ".join(line.split()))


def _text_area(lines: list[str], furniture: set[str]) -> slice:
    """The lines of a page between its header and its footer.

    Those are the repeated lines that touch the edge of the page. Further in, a line that repeats is
    text: a step that comes in two lists, or the same words in every row of a table.
    """

    def is_margin(line: str) -> bool:
        if REVISION_NOTE.match(line):
            return False  # it marks where a title ends
        if LIST_STEP.match(line) or BULLET_START.match(line):
            return False  # every procedure may end with the same step
        is_furniture = not line or _line_key(line) in furniture
        return is_furniture or bool(PAGE_NUMBER_LINE.match(line))

    start, end = 0, len(lines)
    while start < end and is_margin(lines[start]):
        start += 1
    while end > start and is_margin(lines[end - 1]):
        end -= 1
    return slice(start, end)


@dataclass(frozen=True)
class _Contents:
    """What the dotted table of contents says. Numbered titles are left out: they need no help."""

    pages: set[int]  # where it stands itself
    titles_on: dict[int, list[str]]  # page of the file -> `_contents_key` of each title there
    level: int  # 0 if every section is named, so all other headings are inside one; else 1

    def names(self, block: Block) -> bool:
        return _contents_key(block.text) in self.titles_on.get(block.page or 0, ())

    def open_title(self, page: int) -> list[str]:
        """The title of the section that goes on at the top of this page, if there is one."""
        earlier = [p for p in self.titles_on if p < page]
        return self.titles_on[max(earlier)][-1:] if earlier else []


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
        key, page = _contents_key(title), number + shift
        if page in pages_with.get(key, ()) and not NUMBERED_HEADING.match(title):
            titles_on[page].append(key)
        else:
            names_every_section = False
    return _Contents(own_pages, dict(titles_on), 0 if names_every_section else 1)


def _possible_titles(lines: list[str], position: int) -> Iterator[str]:
    """The line at `position`, then that line with the next one, and so on: a title may wrap."""
    title: list[str] = []
    for line in lines[position : position + 1 + MAX_TITLE_EXTRA_LINES]:
        if not line or DOT_LEADER.search(line):
            return
        title.append(line)
        yield _join_title(title)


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


def blocks_from_pdf_pages(pages: list[str]) -> list[Block]:
    """Build blocks from the text of each PDF page (page 1 is pages[0])."""
    furniture = _furniture_keys(pages)
    pages_lines = [[" ".join(line.split()) for line in page.splitlines()] for page in pages]
    contents = _read_contents(pages_lines)
    pages_kept: list[list[str]] = []
    margins: dict[str, Block] = {}
    for page_number, lines in enumerate(pages_lines, start=1):
        text_area = _text_area(lines, furniture)
        for line in lines[: text_area.start] + lines[text_area.stop :]:
            if not PAGE_NUMBER_LINE.match(line):
                margins[_line_key(line)] = Block(line, page_number, None)
        kept = [
            DOT_LEADER.sub(" ... ", line).strip()
            for line in lines[text_area]
            if not PAGE_NUMBER_LINE.match(line)
            and not CONTENTS_TITLE.match(line)
            and not (page_number in contents.pages and DOT_LEADER.search(line))
        ]
        # Many handbooks print the title of a policy again on each of its pages.
        printed_again = _lines_of_named_title(kept, 0, contents.open_title(page_number))
        pages_kept.append(kept[len(printed_again) :])
    dotted_titles = _dotted_titles(pages_kept)
    blocks: list[Block] = []
    for page_number, lines in enumerate(pages_kept, start=1):
        blocks.extend(_page_blocks(lines, page_number, contents, dotted_titles[page_number - 1]))
    blocks = _demote_loose_headings(_numbered_lists_to_text(blocks), contents)
    blocks = _drop_table_of_contents(_drop_section_contents(blocks))
    if not contents.titles_on:
        blocks = _with_policy_titles(blocks)
    # Each header and footer line once, at the end, unless the text says the same. It may be the
    # only place with a phone number or the date of the policy.
    everything = "".join(letters_and_digits(b.text) for b in blocks)
    return blocks + [m for m in margins.values() if letters_and_digits(m.text) not in everything]


def _dotted_titles(pages: list[list[str]]) -> list[set[int]]:
    """For each page, where the lines such as "3. Children" stand that are titles, not steps.

    Word numbers titles "3." and "3.1", and the steps of a list "3." as well. Only a file in which
    a line "3." is followed by a heading "3.1" has such titles. There a title goes on from the
    number of the last section, while a list starts at 1 and goes on from its last step. A line that
    fits both is taken for a step.
    """
    found: list[set[int]] = [set() for _ in pages]
    titles: set[str] = set()
    section = step = 0
    after_dotted_title = has_subsections = False
    for page, lines in enumerate(pages):
        for position, line in enumerate(lines):
            if dotted := DOTTED_NUMBER.match(line):
                number = int(dotted.group(1))
                is_next_step = step > 0 and number == step + 1
                is_next_title = number == section + 1 or line in titles
                if is_next_title and not is_next_step and _could_be_title(lines, position):
                    found[page].add(position)
                    titles.add(line)
                    section, step, after_dotted_title = number, 0, True
                else:
                    step = number
            elif heading_level(line) and (numbered := NUMBERED_HEADING.match(line)):
                has_subsections |= after_dotted_title and numbered.group(1) == f"{section}.1"
                section = int(numbered.group(1).split(".")[0])
                step, after_dotted_title = 0, False
    return found if has_subsections else [set() for _ in pages]


def _could_be_title(lines: list[str], position: int) -> bool:
    """True if a line "3. Children" would be a heading as "3 Children" and does not go on below."""
    goes_on = position + 1 < len(lines) and lines[position + 1][:1].islower()
    return not goes_on and heading_level(DOTTED_NUMBER.sub(r"\1", lines[position])) is not None


def _page_blocks(
    lines: list[str], page_number: int, contents: _Contents, dotted_titles: set[int]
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

    titles = contents.titles_on.get(page_number, [])
    for line, level in _with_heading_levels(lines, titles, contents.level, dotted_titles):
        if not line:
            close_paragraph()
        elif level is not None and not _ends_a_list(line, paragraph):
            close_paragraph()
            blocks.append(Block(line, page_number, level))
        else:
            if BULLET_START.match(line):
                close_paragraph()
            paragraph.append(line)
    close_paragraph()
    return blocks


def _with_heading_levels(
    lines: list[str], titles: list[str], title_level: int, dotted_titles: set[int]
) -> list[tuple[str, int | None]]:
    """Each line with its heading level, revision notes removed and wrapped titles made whole.

    `titles` are the keys of the titles that the table of contents names on this page,
    `dotted_titles` the positions of titles such as "3. Children". The level comes from a title's
    first line, because a whole title may be longer than one line is allowed to be and still count
    as a heading.
    """
    result: list[tuple[str, int | None]] = []
    position = 0
    while position < len(lines):
        title = _lines_of_named_title(lines, position, titles)
        level: int | None = title_level
        if not title:
            title = [REVISION_NOTE.sub("", lines[position])]
            level = 1 if position in dotted_titles else heading_level(title[0])
            if level is not None:
                title += _rest_of_title(title[0], lines[position + 1 :])
        position += len(title)
        result.append((_join_title(title), level))
    return result


def _lines_of_named_title(lines: list[str], position: int, titles: list[str]) -> list[str]:
    """The lines from `position` on that are one of these titles, or no lines."""
    for count, title in enumerate(_possible_titles(lines, position), start=1):
        if _contents_key(title) in titles:
            end = position + count
            is_whole = len(_contents_key(title)) < CONTENTS_KEY_CHARS
            rest = [] if is_whole else _rest_of_title(lines[end - 1], lines[end:])
            return lines[position:end] + rest
    return []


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
    lines of a list have one level, so "4 Records" after "3.1" to "3.6" is not part of it. A table
    of contents looks the same, but its titles come again later: `_drop_table_of_contents`.
    """
    seen: Counter[str] = Counter(_contents_key(b.text) for b in blocks if _is_numbered_heading(b))
    kept: list[Block] = []
    for level, group in groupby(
        blocks, key=lambda b: b.heading_level if _is_numbered_heading(b) else None
    ):
        run = list(group)
        come_again = sum(seen[_contents_key(b.text)] > 1 for b in run)
        is_list = level is not None and len(run) >= MIN_HEADINGS_IN_A_ROW_FOR_LIST
        if is_list and come_again * 2 < len(run):
            run = [Block(b.text, b.page, None) for b in run]
        kept.extend(run)
    return kept


def _demote_loose_headings(blocks: list[Block], contents: _Contents) -> list[Block]:
    """In a document with numbered or section-sign headings, treat other headings as text.

    CMS manuals have a real numbered outline, but their tables have all-caps column heads
    (such as a code name) that would otherwise close the open section and lose its path. A title
    that the table of contents names is safe from this.
    """
    strong = [b for b in blocks if _is_strong_heading(b)]
    if len(strong) < MIN_NUMBERED_HEADINGS_FOR_STRUCTURE:
        return blocks
    return [
        b
        if b.heading_level is None or _is_strong_heading(b) or contents.names(b)
        else Block(b.text, b.page, None)
        for b in blocks
    ]


def _with_policy_titles(blocks: list[Block]) -> list[Block]:
    """In a file with several numbered policies, put the sections of each under its title.

    That is a line in capitals right above "1 Purpose", and there are at least two of them. Left
    where it stands, at the end of the policy before, it would seem to belong to the rule there. A
    policy without such a line gets an empty title, or its sections would stand under the title of
    the one before.
    """
    starts = [
        position
        for position, block in enumerate(blocks)
        if _is_numbered_heading(block) and NUMBERED_HEADING.match(block.text).group(1) == "1"
    ]
    titles = {
        start - 1
        for start in starts
        if start
        and blocks[start - 1].page == blocks[start].page
        and _is_all_caps_title(blocks[start - 1].text)
    }
    if len(titles) < 2:
        return blocks
    result: list[Block] = []
    for position, block in enumerate(blocks):
        if position in starts and position - 1 not in titles:
            result.append(Block("", block.page, 0))
        result.append(Block(block.text, block.page, 0) if position in titles else block)
    return result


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
        if not _is_contents_list(run, later=everything[position:]):
            kept.extend(run)
        run = []
        kept.append(block)
    return kept  # nothing comes after the last block, so it has closed the last run


def _is_contents_list(run: list[Block], later: str) -> bool:
    """True if these lines, which all come again, have other text in between when they do.

    The steps that two procedures share come again side by side. Dropping them would take them
    out of the first procedure.
    """
    lines = [letters_and_digits(block.text) for block in run]
    side_by_side = sum(line + following in later for line, following in pairwise(lines))
    return len(run) >= MIN_TOC_LINES and side_by_side * 2 < len(run)


def _contents_key(title: str) -> str:
    """The start of a title, enough to recognise it.

    A contents entry and its section can wrap at different words, use a different dash or write
    "&" for "and".
    """
    return letters_and_digits(title.replace("&", "and"))[:CONTENTS_KEY_CHARS]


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
    links = "".join(link.get_text() for link in tag.find_all(["a", "button"]))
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
        return " | ".join(cell for cell in cells if cell)
    return " ".join(tag.get_text(" ").split())


def extract(path: Path, format: Literal["pdf", "html"]) -> list[Block]:
    """Read a fetched file and return its blocks. An unreadable PDF raises; the caller logs it."""
    if format == "pdf":
        reader = PdfReader(path)
        # A file that only forbids copying or printing opens with an empty password.
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("It needs a password to open. Save a copy without one.")
        pages = reader.pages
        texts = [page.extract_text() or "" for page in pages]
        scans = [
            number
            for number, (page, text) in enumerate(zip(pages, texts, strict=True), start=1)
            if not text.strip() and page.images
        ]
        if scans:  # only a warning, because it may be a cover
            log.warning("scanned_pages", extra={"file": path.name, "pages": scans})
        return blocks_from_pdf_pages(texts)
    return blocks_from_html(path.read_bytes())  # the page itself says how it is encoded
