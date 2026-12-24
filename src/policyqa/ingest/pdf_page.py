"""Read one page of a PDF: its lines, and how they look.

The look tells what the words do not. A header stands at the edge of the page, a watermark has large
letters, a title is often bold, and a scan is a picture with hardly any text.
"""

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pypdf import PageObject, Transformation

# An inch. Office programs keep that much free at the top and bottom of a page, for its header and
# footer. Those of the 52 PDFs in the library stand within 64 points of the edge. A small page, such
# as a card, has smaller margins.
MARGIN_POINTS = 72
MARGIN_SHARE = 1 / 8
# The lines of a taller header follow each other without a blank line in between. With one, the next
# line would be at least twice its letter size away.
LINE_SPACING = 1.9
# The same inside a title. Word leaves more below each paragraph.
TITLE_SPACING = 1.45
# DRAFT, printed across the page.
WATERMARK_POINTS = 30
# A page is a scan if pictures cover this much of it, and it has fewer words than this.
SCAN_SHARE = 0.3
SCAN_WORDS = 20
# US letter, for a page that does not say how large it is: left, lower, right and upper edge.
LETTER_PAPER = (0.0, 0.0, 612.0, 792.0)

# Letters of the same size: a program may write 12 as 11.96.
SAME_SIZE = 1.02
# In letter heights: wider than a space between two words, and how exactly the texts of a column
# stand below each other.
GAP = 0.5
SAME_COLUMN = 0.3
NARROW_LETTERS = frozenset(" .,:;'|!()-iljI")
BOLD_FONT = re.compile(r"bold|black|heavy|demi", re.IGNORECASE)
NOT_BLANK = re.compile(r"\S")


@dataclass(frozen=True)
class Place:
    """How far something is from the lower and from the upper edge of the page, in points: where it
    begins and where it ends.
    """

    from_bottom: tuple[float, float]
    from_top: tuple[float, float]


@dataclass
class PdfLine:
    text: str = ""
    place: Place | None = None  # of the foot of its first letter; None if it is blank
    letter_size: float = 0
    is_bold: bool = True  # has no letter that is not
    in_margin: bool = False  # may belong to a header, a footer or a watermark
    is_larger: bool = False  # than the text of the file
    stands_out: bool = False  # is bold or larger, in a file where most is not
    # The texts it is made of, and how far along the line each starts, in points.
    pieces: list[tuple[float, str]] = field(default_factory=list)

    @property
    def parts(self) -> list[tuple[float, str]]:
        """The same, with those pieces put together that have no gap in between."""
        parts: list[tuple[float, str]] = []
        end = -math.inf
        for start, text in self.pieces:
            if start > end and text.strip():
                parts.append((start, text))
            elif parts:
                parts[-1] = parts[-1][0], parts[-1][1] + text
            if text.strip():
                end = start + (_width(text.rstrip()) + GAP) * self.letter_size
        return parts

    def cells(self, other: "PdfLine") -> list[str]:
        """The text, divided into the columns of a table: where there is a gap, and text of the
        other line starts at the same place.
        """
        cells = [""]
        for start, text in self.parts:
            if any(self._is_at(start, column) for column, _ in other.parts):
                cells.append("")
            cells[-1] += text
        return [" ".join(cell.split()) for cell in cells if cell.strip()]

    def is_row_below(self, head: "PdfLine") -> bool:
        """True if it has text in the second or a later column of this head of a table."""
        return any(
            self._is_at(start, column) for start, _ in self.parts for column, _ in head.parts[1:]
        )

    def starts_a_row_below(self, head: "PdfLine") -> bool:
        """True if it has text in the first column too: it is not the second line of a cell."""
        return self.parts[0][0] < head.parts[1][0] - SAME_COLUMN * self.letter_size

    @property
    def clean_text(self) -> str:
        return " ".join(self.text.split())

    @property
    def has_cells(self) -> bool:
        """True if there is a gap between two words. "1.1   Weekdays" may have one."""
        return sum(any(map(str.isalpha, text)) for _, text in self.parts) > 1

    def goes_on(self, above: "PdfLine") -> bool:
        """True for the second line of a title: the same look, and little space in between."""
        if not (self.place and above.place and self.is_bold == above.is_bold) or self.has_cells:
            return False
        smaller, larger = sorted((self.letter_size, above.letter_size))
        distance = self.place.from_top[0] - above.place.from_top[0]
        return larger <= SAME_SIZE * smaller and 0 < distance <= TITLE_SPACING * larger

    def _is_at(self, start: float, column: float) -> bool:
        return abs(start - column) < SAME_COLUMN * self.letter_size


@dataclass(frozen=True)
class PdfPage:
    lines: list[PdfLine]
    # How many words stand between header and footer.
    words: int
    # There is something on the page that cannot be read: a picture, or signs that are no letters.
    is_scan: bool

    @property
    def text(self) -> str:
        return self.only(lambda _: True)

    def only(self, is_wanted: Callable[[PdfLine], bool]) -> str:
        """The text of the page. The other lines are there, but blank."""
        return "\n".join(
            line.text if is_wanted(line) else NOT_BLANK.sub(" ", line.text) for line in self.lines
        )


def read_page(page: PageObject) -> PdfPage:
    edges = left, low, right, high = _edges(page)
    lines = [PdfLine()]
    pictures: list[Place] = []
    covered = 0.0
    names = _picture_names(page)

    def see_text(text: str, around: list[float], own: list[float], font: Any, size: float) -> None:
        matrix = Transformation(own).transform(Transformation(around)).ctm
        for number, piece in enumerate(text.split("\n")):
            if number:
                lines.append(PdfLine())
            line = lines[-1]
            if piece.strip() and not line.place:
                line.place = _place(matrix, edges)
                line.letter_size = size * math.hypot(*matrix[2:4])
            if piece:
                line.pieces.append((_start(matrix), piece))
            line.text += piece
            line.is_bold &= _is_bold(font) or not any(map(str.isalpha, piece))

    def see_picture(operator: bytes, operands: Any, around: list[float], _: Any) -> None:
        nonlocal covered
        if operator == b"INLINE IMAGE" or (operator == b"Do" and operands and operands[0] in names):
            pictures.append(_place(around, edges, size=1))
            covered += abs(around[0] * around[3] - around[1] * around[2])

    page.extract_text(visitor_text=see_text, visitor_operand_before=see_picture)
    things = [(line.place, line.letter_size) for line in lines if line.place]
    things += [(picture, 0) for picture in pictures]
    margin = min(MARGIN_POINTS, (high - low) * MARGIN_SHARE)
    footer = _depth(margin, [(*place.from_bottom, size) for place, size in things])
    header = _depth(margin, [(*place.from_top, size) for place, size in things])
    text: list[str] = []
    for line in lines:
        if line.place:
            begins = line.place.from_bottom[0], line.place.from_top[0]
            line.in_margin = begins[0] <= footer or begins[1] <= header
            text += [] if line.in_margin else line.text.split()
            line.in_margin |= line.letter_size >= WATERMARK_POINTS
    words = sum(any(map(str.isalnum, word)) for word in text)
    is_picture = covered >= SCAN_SHARE * (high - low) * (right - left) and words < SCAN_WORDS
    is_picture |= bool(pictures) and not any(line.place for line in lines)
    return PdfPage(lines, words, is_scan=is_picture or (bool(text) and not words))


def _picture_names(page: PageObject) -> set[str]:
    try:
        ids = page.images.keys()
    except Exception:  # noqa: BLE001 - a damaged picture says nothing about the text
        return set()
    # For a picture inside of another object, a list with the names of both.
    return {name if isinstance(name, str) else name[-1] for name in ids}


def _place(matrix: Sequence[float], edges: tuple[float, ...], size: float = 0) -> Place:
    """Where something is that this matrix puts on a page with these edges. A picture has size 1,
    which the matrix makes larger. What lies on its side has the left and the right edge of the page
    below and above it.
    """
    a, b, c, d, x, y = matrix
    left, low, right, high = edges
    if abs(a) >= abs(b):
        near, far, start, across, up = low, high, y, b * size, d * size
    else:
        near, far, start, across, up = left, right, x, a * size, c * size
    corners = [start, start + across, start + up, start + across + up]
    lower, upper = min(corners), max(corners)
    return Place((lower - near, upper - near), (far - upper, far - lower))


def _start(matrix: Sequence[float]) -> float:
    """How far along its line a text starts, in points, also if the page is turned."""
    a, b, _, _, x, y = matrix
    return (a * x + b * y) / (math.hypot(a, b) or 1)


def _width(text: str) -> float:
    """About how wide a text is, in letter heights."""
    return sum(
        0.28 if letter in NARROW_LETTERS else 0.67 if letter.isupper() else 0.5 for letter in text
    )


def _is_bold(font: Any) -> bool:
    """True if the name of the font says so, as in "Calibri-Bold"."""
    return bool(font) and bool(BOLD_FONT.search(str(font.get("/BaseFont"))))


def _edges(page: PageObject) -> tuple[float, float, float, float]:
    """The left, lower, right and upper edge of what is shown of a page."""
    for name in ("cropbox", "mediabox"):
        try:
            x1, y1, x2, y2 = map(float, getattr(page, name))
        except (TypeError, ValueError):
            continue
        if x1 != x2 and y1 != y2:
            return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
    return LETTER_PAPER


def _depth(margin: float, things: list[tuple[float, float, float]]) -> float:
    """How far from the edge of the page its header reaches, or its footer.

    `things` are the lines and pictures of the page: where each begins and ends, and its letter
    size. All that begins in the margin counts, and what follows without a blank line, up to twice
    as far.
    """
    depth = -math.inf
    for begins, ends, letter_size in sorted(things):
        if ends > 2 * margin:
            continue  # such as a picture that fills the page
        if begins >= margin and begins - depth > LINE_SPACING * letter_size:
            break
        depth = max(depth, ends)
    return depth
