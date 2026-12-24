"""Group extracted blocks into passages (chunks) that remember which section they came from.

Each chunk is small enough for the embedding model (which reads about 512 tokens) and carries a
section path such as "Chapter 13 > 60.1 - Incident To" so an answer can cite where it was found.
"""

import re
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from policyqa.ingest.extract import MAX_HEADING_LEVEL, Block, letters_and_digits

MAX_CHARS = 1500  # bge-small reads 512 tokens; this stays inside that
MIN_CHARS = 200
SEPARATOR = "\n\n"
PATH_JOINER = " > "

SECTION_NUMBER = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\.?(?=[\s\-\u2013\u2014])")
# A sentence end: . ! or ? followed by whitespace. The lookbehind keeps the punctuation.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    ordinal: int  # 0-based position in the document
    section_path: str  # "Chapter 13 > 60.1 - Incident To"; never empty
    section_title: str | None  # the innermost heading
    page: int | None  # page of the chunk's first block
    text: str


@dataclass
class _Piece:
    """A bit of body text no longer than MAX_CHARS, and the page it started on."""

    text: str
    page: int | None


def split_long_text(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Split text into parts of at most `limit` characters, preferring sentence ends.

    A single sentence longer than the limit, such as a table, is cut between two words.
    """
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for sentence in SENTENCE_END.split(text.strip()):
        while len(sentence) > limit:  # no sentence break to use
            if current:
                parts.append(current)
                current = ""
            end = sentence.rfind(" ", 1, limit + 1)
            if end < 0:  # a single word
                end = limit
            parts.append(sentence[:end])
            sentence = sentence[end:].lstrip()
        if current and len(current) + 1 + len(sentence) > limit:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    if current:
        parts.append(current)
    return parts


def _pack_pieces(pieces: list[_Piece]) -> list[_Piece]:
    """Join consecutive pieces until the next one would pass MAX_CHARS."""
    packed: list[_Piece] = []
    for piece in pieces:
        if packed and len(packed[-1].text) + len(SEPARATOR) + len(piece.text) <= MAX_CHARS:
            packed[-1] = _Piece(packed[-1].text + SEPARATOR + piece.text, packed[-1].page)
        else:
            packed.append(piece)
    return packed


def _merge_short_tail(packed: list[_Piece]) -> list[_Piece]:
    """Fold a last chunk under MIN_CHARS into the one before it, if the result still fits.

    Tiny chunks embed poorly (little context), so it is worth joining them to a neighbour.
    """
    if len(packed) >= 2 and len(packed[-1].text) < MIN_CHARS:
        merged = packed[-2].text + SEPARATOR + packed[-1].text
        if len(merged) <= MAX_CHARS:
            return [*packed[:-2], _Piece(merged, packed[-2].page)]
    return packed


def _section_chunks(blocks: list[Block]) -> list[_Piece]:
    """Turn the body blocks of one section into packed pieces."""
    pieces = [_Piece(part, block.page) for block in blocks for part in split_long_text(block.text)]
    return _merge_short_tail(_pack_pieces(pieces))


@dataclass(frozen=True, eq=False)  # two sections may have the same title
class _Heading:
    level: int
    title: str
    page: int | None

    def number(self) -> str | None:
        """ "10.8" for "10.8 - Specialty Codes", "3" for "3.0 Records". None if the title has no
        section number.

        A number that does not fit the level is something else: "5 Moments for Hand Hygiene".
        """
        match = SECTION_NUMBER.match(self.title)
        number = match.group(1).removesuffix(".0") if match else ""
        fits = min(number.count(".") + 1, MAX_HEADING_LEVEL) == self.level
        return number if number and fits else None

    def can_hold(self, inner: "_Heading") -> bool:
        """True if a section that starts with `inner` is part of this one."""
        if inner.level <= self.level:
            return False
        ours, theirs = self.number(), inner.number()
        return ours is None or theirs is None or theirs.startswith(f"{ours}.")


def _same_words(one: str, other: str) -> bool:
    return letters_and_digits(one) == letters_and_digits(other)


@dataclass(frozen=True)
class _Placed:
    """A text and the headings above it, outermost first."""

    headings: tuple[_Heading, ...]
    block: Block


def _place(blocks: list[Block]) -> list[_Placed]:
    """Put each text under its headings.

    A heading with nothing under it becomes text of the section around it, unless that section
    has it already. It may be a rule or a step that only looks like a heading ("2.1 Tell the
    nurse"), and then it counts in every procedure that has it.
    """
    placed: list[_Placed] = []
    open_headings: list[tuple[_Heading, int]] = []  # and how much was placed when it opened

    def close_until(heading: _Heading | None) -> None:
        while open_headings and not (heading and open_headings[-1][0].can_hold(heading)):
            closed, placed_before = open_headings.pop()
            around = tuple(outer for outer, _ in open_headings)
            if len(placed) == placed_before and not any(
                item.headings == around and _same_words(item.block.text, closed.title)
                for item in placed
            ):
                placed.append(_Placed(around, Block(closed.title, closed.page, None)))

    for block in blocks:
        if block.heading_level is None:
            placed.append(_Placed(tuple(heading for heading, _ in open_headings), block))
            continue
        heading = _Heading(block.heading_level, block.text, block.page)
        close_until(heading)
        open_headings.append((heading, len(placed)))
    close_until(None)
    return placed


def chunk_blocks(blocks: list[Block], doc_title: str) -> list[Chunk]:
    """Split a document's blocks into chunks, each tagged with its section path.

    A heading closes every open heading that cannot hold it: one of its own level or deeper, or
    one with another section number. Text before the first heading (or in a document with no
    headings) is filed under `doc_title`.

    Every heading ends up in some chunk, in its path or in its text, so that no line of a policy
    is out of reach of a search.
    """
    chunks: list[Chunk] = []
    for headings, group in groupby(_place(blocks), key=lambda item: item.headings):
        titles = [heading.title for heading in headings if heading.title]
        path = PATH_JOINER.join(titles) if titles else doc_title
        innermost = titles[-1] if titles else None
        for piece in _section_chunks([item.block for item in group]):
            chunks.append(Chunk(len(chunks), path, innermost, piece.page, piece.text))
    return chunks


def repeated_titles(chunks: list[Chunk]) -> list[str]:
    """The sections of which nobody can tell which policy they belong to, in a file with several:
    "Records" stands in more than one place, and the name of the policy is missing above it.
    """
    titled = (chunk.section_path for chunk in chunks if chunk.section_title)
    places = Counter(path for path, _ in groupby(titled))
    return [
        path
        for path, times in places.items()
        if times > 1 or any(other.endswith(PATH_JOINER + path) for other in places)
    ]
