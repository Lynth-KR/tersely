# SPDX-License-Identifier: MIT
"""The prose of a file as Vale reads it, which every rule reads.
Tersely gives Vale the prose of each comment block and each Markdown file as a Markdown document.
`tersely-vale` reads each document as Vale does.
It returns the blocks of the document, the sentences of each block and the lists.
So the rules of Tersely and the rules of Vale read the same text with the same structure.

In the text of a block, Vale fills code, math and autolinks with `*`.
It drops the delimiters of emphasis and the address of a link.
Each character of the text keeps its place in the source file."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, NamedTuple


class Piece(NamedTuple):
    """One line of a document.
    `columns` holds the source column of each character of `text`, or None where a character has no source."""

    line: int
    text: str
    columns: tuple[int | None, ...]


@dataclass
class Segment:
    """A run of lines that Vale reads as one document, such as the prose of a comment block, or a Markdown file."""

    pieces: list[Piece]
    # The first paragraph can be a short phrase: the opening phrase of a doc comment or of a file header.
    opening: bool = False
    # A tag, such as `@param`, started the first line, and the document holds the text after it.
    tagged: bool = False
    # The line of a tag with no text after it, whose text starts on the next line.
    tag_line: int | None = None

    def text(self) -> str:
        return "\n".join(piece.text for piece in self.pieces)


# The scopes of the blocks that hold sentences: a paragraph, a list item and a quote.
# A heading and a table cell hold no sentence, so only the rules of words read them.
SENTENCE_SCOPES = frozenset({"text", "text.list", "text.blockquote"})
# Vale ends a scope with the extension of the document.
EXTENSION = re.compile(r"\.md$")


@dataclass
class Unit:
    """A block of prose that Vale gives its rules, such as a paragraph, a list item or a heading.
    `text` is the text of the block as Vale reads it.
    `places` holds the source line and the source column, from 0, of each character of `text`, or None.
    `sentences` holds where each sentence of `text` starts and ends, as Vale splits it."""

    scope: str
    text: str
    places: list[tuple[int, int] | None]
    sentences: list[tuple[int, int]]
    # The text of each source line of the segment, without the marker of a comment, and the column of its first
    # character.
    raw: dict[int, tuple[str, int]] = field(default_factory=dict)
    opening: bool = False
    tagged: bool = False
    # The line of the tag of the unit, if the tag has no text on its own line.
    tag_line: int | None = None

    def holds_sentences(self) -> bool:
        return EXTENSION.sub("", self.scope) in SENTENCE_SCOPES

    def place(self, index: int) -> tuple[int, int]:
        """Returns the source line and the source column, from 1, of a character of `text`.
        A character without a place takes the place of the next character that has one, or of the last one."""
        for place in self.places[index:]:
            if place is not None:
                return place[0], place[1] + 1
        known = [place for place in self.places if place is not None]
        return (known[-1][0], known[-1][1] + 2) if known else (0, 1)

    def end_place(self, index: int) -> tuple[int, int]:
        """Returns the source line and the source column, from 1, of the last character before `index` with a place."""
        for place in reversed(self.places[:index]):
            if place is not None:
                return place[0], place[1] + 1
        return self.place(index)

    def line_numbers(self) -> list[int]:
        """Returns the source lines that hold a character of the unit, in order."""
        return sorted({place[0] for place in self.places if place is not None})

    def first_column(self, line: int) -> int:
        """Returns the source column, from 1, of the first character of the unit on a source line."""
        return min(place[1] for place in self.places if place is not None and place[0] == line) + 1

    def last_column(self, line: int) -> int:
        """Returns the source column, from 1, of the last character of the unit on a source line."""
        return max(place[1] for place in self.places if place is not None and place[0] == line) + 1


@dataclass
class View:
    """The prose of a file as Vale reads it."""

    units: list[Unit] = field(default_factory=list)
    # Each list, as the unit right before it and the first unit of each item.
    # The unit right before a list is the last block of the paragraph right before it, even across a blank line.
    lists: list[tuple[Unit | None, list[Unit]]] = field(default_factory=list)
    # The text of each HTML block by its first source line, where a Markdown file holds its directives.
    html: dict[int, str] = field(default_factory=dict)


def byte_chars(text: str) -> list[int]:
    """Returns the index of the character at each byte of the UTF-8 form of `text`, and the length of `text` last."""
    found: list[int] = []
    for index, char in enumerate(text):
        found += [index] * len(char.encode("utf-8"))
    found.append(len(text))
    return found


def char_places(segment: Segment) -> list[tuple[int, int] | None]:
    """Returns the source place of each character of the text of a segment, or None for a newline."""
    found: list[tuple[int, int] | None] = []
    for index, piece in enumerate(segment.pieces):
        for offset in range(len(piece.text)):
            column = piece.columns[offset] if offset < len(piece.columns) else None
            found.append(None if column is None else (piece.line, column))
        if index < len(segment.pieces) - 1:
            found.append(None)
    return found


def unit_of(block: dict[str, Any], doc_chars: list[int], doc_places: list[tuple[int, int] | None]) -> Unit:
    """Returns a block of `tersely-vale` as a unit, with the source place of each character."""
    text: str = block["text"]
    chars = byte_chars(text)
    places: list[tuple[int, int] | None] = [None] * len(text)
    for at, src, length in block["map"]:
        for step in range(length):
            byte = at + step
            if byte > 0 and chars[byte] == chars[byte - 1]:
                continue
            doc_byte = src + step
            if doc_byte < len(doc_chars) - 1:
                places[chars[byte]] = doc_places[doc_chars[doc_byte]]
    fill_masks(text, places)
    sentences = [(chars[start], chars[end]) for start, end in block["sentences"]]
    return Unit(block["scope"], text, places, sentences)


def fill_masks(text: str, places: list[tuple[int, int] | None]) -> None:
    """Gives a place to the characters of code, to which Vale gives no place.
    These are the `*` with which Vale fills the code, and the spaces around it.
    A space takes the place after the character before it, or the place before the character after it.
    The code sits between delimiters, such as the backticks of `x`.
    So the `*` take the middle of the gap between the places around them on their line.
    A run of `*` at the start or at the end of a line skips one delimiter."""
    index = 0
    while index < len(text):
        if places[index] is not None or text[index] == "\n":
            index += 1
            continue
        end = index
        while end < len(text) and places[end] is None and text[end] != "\n":
            end += 1
        start, stop = index, end
        while start < stop and text[start] == " " and start > 0 and (previous := places[start - 1]) is not None:
            places[start] = (previous[0], previous[1] + 1)
            start += 1
        while stop > start and text[stop - 1] == " " and stop < len(text) and (following := places[stop]) is not None:
            places[stop - 1] = (following[0], following[1] - 1)
            stop -= 1
        before = places[start - 1] if start > 0 else None
        after = places[stop] if stop < len(text) else None
        count = stop - start
        if count and before is not None and after is not None and before[0] == after[0]:
            line, first = before[0], before[1] + 1 + max(after[1] - before[1] - 1 - count, 0) // 2
        elif count and after is not None:
            line, first = after[0], after[1] - 1 - count
        elif count and before is not None:
            line, first = before[0], before[1] + 2
        else:
            index = end
            continue
        for step in range(count):
            places[start + step] = (line, max(first + step, 0))
        index = end


def view_of(segment: Segment, read: dict[str, Any], view: View | None = None) -> View:
    """Adds what `tersely-vale` read in the document of a segment to a view, and returns the view."""
    view = view or View()
    text = segment.text()
    doc_chars = byte_chars(text)
    doc_places = char_places(segment)
    raw = {piece.line: (piece.text, next((c for c in piece.columns if c is not None), 0)) for piece in segment.pieces}
    units = [unit_of(block, doc_chars, doc_places) for block in read["blocks"]]
    first = next((unit for unit in units if unit.holds_sentences()), None)
    for unit in units:
        unit.raw = raw
        if unit is first:
            unit.opening, unit.tagged, unit.tag_line = segment.opening, segment.tagged, segment.tag_line
    view.units += units
    for found in read["lists"]:
        lead = units[found["lead"]] if found["lead"] >= 0 else None
        view.lists.append((lead, [units[index] for index in found["items"] if index >= 0]))
    for start, end in read["html"]:
        first_char, last_char = doc_chars[start], doc_chars[end]
        place = next((p for p in doc_places[first_char:last_char] if p is not None), None)
        if place is not None:
            view.html[place[0]] = text[first_char:last_char]
    return view


def markdown_segment(lines: list[str]) -> Segment:
    """Returns a Markdown file as one segment, each character at its own column."""
    return Segment([Piece(number, line, tuple(range(len(line)))) for number, line in enumerate(lines, 1)])
