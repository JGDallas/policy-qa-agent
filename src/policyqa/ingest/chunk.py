"""Group extracted blocks into passages (chunks) that remember which section they came from.

Each chunk is small enough for the embedding model (which reads about 512 tokens) and carries a
section path such as "Chapter 13 > 60.1 - Incident To" so an answer can cite where it was found.
"""

import re
from dataclasses import dataclass

from policyqa.ingest.extract import Block

MAX_CHARS = 1500  # bge-small reads 512 tokens; this stays inside that
MIN_CHARS = 200
SEPARATOR = "\n\n"
PATH_JOINER = " > "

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

    A single sentence longer than the limit is cut hard, since that beats losing text.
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
            parts.append(sentence[:limit])
            sentence = sentence[limit:]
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


def chunk_blocks(blocks: list[Block], doc_title: str) -> list[Chunk]:
    """Split a document's blocks into chunks, each tagged with its section path.

    A heading at level L closes any open heading at level L or deeper. Text before the first
    heading (or in a document with no headings) is filed under `doc_title`.
    """
    chunks: list[Chunk] = []
    open_headings: list[tuple[int, str]] = []  # (level, title), outermost first
    section_body: list[Block] = []

    def finish_section() -> None:
        titles = [title for _, title in open_headings]
        path = PATH_JOINER.join(titles) if titles else doc_title
        innermost = titles[-1] if titles else None
        for piece in _section_chunks(section_body):
            chunks.append(Chunk(len(chunks), path, innermost, piece.page, piece.text))
        section_body.clear()

    for block in blocks:
        if block.heading_level is None:
            section_body.append(block)
            continue
        finish_section()
        while open_headings and open_headings[-1][0] >= block.heading_level:
            open_headings.pop()
        open_headings.append((block.heading_level, block.text))
    finish_section()
    return chunks
