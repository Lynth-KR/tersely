# SPDX-License-Identifier: MIT
"""Which text of the comments of a file is prose.
Tersely decides it here once, and every rule reads the result.
A line that is not prose gets a reason, and the prose goes into segments for the Markdown parse."""

from __future__ import annotations

from dataclasses import dataclass, field

from tersely.comments.checks import (
    BANNER,
    BLOCK_MARKERS,
    CODE_LIKE,
    DIRECTIVE,
    DOC_MARKERS,
    LICENSE,
    LIST_ITEM,
    SPAN,
    TOOL_MARKER,
    Tags,
    code_after_close,
    tag_of,
    tool_label,
)
from tersely.comments.extract import Comment
from tersely.comments.ignores import align
from tersely.document import Piece, Segment

# The reasons why a comment line is not prose.
CODE = "code"
LICENSE_LINE = "license"
DIRECTIVE_LINE = "directive"
TOOL = "tool"
BANNER_LINE = "banner"
COMMENTED_CODE = "commented-code"
# A line tag, such as `@see`, names code or structure, and a tag whose text is prose is a paragraph tag.
LINE_TAG = "line-tag"
# An indented line that continues no list item and no tag holds aligned text, such as a table or a usage line.
ALIGNED = "aligned"


@dataclass
class Classified:
    """The prose of the comments of a file, and the reason for each comment line that is not prose."""

    segments: list[Segment] = field(default_factory=list)
    not_prose: dict[int, str] = field(default_factory=dict)


def mark_code(comments: dict[int, Comment]) -> None:
    """Marks the lines of each comment block that hold code by the conventions of doc comments.
    A fence of three backticks or tildes opens and closes code, and a fence does not reach past its block.
    A line indented by four spaces, or a line that starts with `>>>` or `$ `, holds code."""
    fenced = False
    previous: int | None = None
    previous_marker = ""
    for number in sorted(comments):
        comment = comments[number]
        if previous is None or number != previous + 1 or comment.marker != previous_marker or comment.after_code:
            fenced = False
        previous, previous_marker = number, comment.marker
        if comment.text.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            comment.code = True
            continue
        indented = comment.text.startswith("    ") or comment.text.lstrip().startswith((">>>", "$ "))
        comment.code = comment.code or fenced or indented


def still_open(lines: list[str], number: int, comment: Comment) -> bool:
    """Tells whether a /* */ comment that starts after code on the line `number` continues on the next line."""
    return comment.marker.startswith("/*") and "*/" not in lines[number - 1][comment.column + 2 :]


def blocks(lines: list[str], comments: dict[int, Comment]) -> list[list[int]]:
    """Returns the lines of each comment block: full-line comments of one marker that follow each other.
    A comment after code on its line is a block of its own.
    A /* */ comment after code that continues on the next lines is one block with them."""
    found: list[list[int]] = []
    for number in sorted(comments):
        comment = comments[number]
        last = found[-1][-1] if found else None
        previous = comments[last] if last is not None else None
        joins = (
            last == number - 1
            and previous is not None
            and not comment.after_code
            and previous.marker == comment.marker
            and (not previous.after_code or still_open(lines, last, previous))
        )
        if joins:
            found[-1].append(number)
        else:
            found.append([number])
    return found


def text_of(lines: list[str], number: int, comment: Comment) -> tuple[str, tuple[int | None, ...]]:
    """Returns the text of a comment line, with the source column of each character.
    A full-line comment of a line marker keeps its indent after the marker, which Markdown reads."""
    line = lines[number - 1]
    if comment.marker not in BLOCK_MARKERS and not comment.after_code:
        stripped = line.lstrip()
        if stripped.startswith(comment.marker):
            start = len(line) - len(stripped) + len(comment.marker)
            if line[start : start + 1] == " ":
                start += 1
            return line[start:], tuple(range(start, len(line)))
    columns = tuple(align(comment.text, line, comment.column if comment.after_code else 0))
    if comment.after_code:
        # A comment after code is one line, so the spaces before its text mean nothing to Markdown.
        lead = len(comment.text) - len(comment.text.lstrip())
        return comment.text[lead:], columns[lead:]
    return comment.text, columns


def reason_of(lines: list[str], number: int, comment: Comment, directives: set[int]) -> str | None:
    """Returns why a comment line is not prose, or None if it can hold prose."""
    text = comment.text
    if comment.code:
        return CODE
    if LICENSE.search(text):
        return LICENSE_LINE
    if number in directives or (DIRECTIVE.match(text) and not DIRECTIVE.sub("", text).strip()):
        return DIRECTIVE_LINE
    if TOOL_MARKER.match(text) or (comment.after_code and tool_label(lines, number, comment)):
        return TOOL
    # A /* */ comment with code after it on its line is a part of the code, such as the name of a parameter.
    if comment.marker.startswith("/*") and not comment.after_code and code_after_close(lines, number):
        return TOOL
    if BANNER.fullmatch(text):
        return BANNER_LINE
    if CODE_LIKE.search(SPAN.sub(" CODE ", text)):
        return COMMENTED_CODE
    return None


def blank_directives(text: str) -> str:
    """Returns the text with each linter directive replaced by spaces, because a directive is code."""
    return DIRECTIVE.sub(lambda match: " " * len(match.group()), text)


def classify(lines: list[str], comments: dict[int, Comment], directives: set[int], tags: Tags) -> Classified:
    """Returns the prose of the comments of a file, in segments for the Markdown parse.
    A paragraph tag, a linter directive with a reason, a line that is not prose and a new block each start a segment.
    The first segment before any code is the file header, and the start of a doc comment opens a segment too.
    Each of these two can start with a short phrase."""
    result = Classified()
    first_code = next(
        (
            number
            for number, line in enumerate(lines, 1)
            if line.strip() and not line.startswith("#!") and (number not in comments or comments[number].after_code)
        ),
        len(lines) + 1,
    )
    for block in blocks(lines, comments):
        segment: Segment | None = None
        # Whether the line before is a list item or a tag paragraph, which an indented line can continue.
        in_item = in_tag = False

        def close() -> None:
            nonlocal segment
            if segment is not None and any(piece.text.strip() for piece in segment.pieces):
                result.segments.append(segment)
            segment = None

        for number in block:
            comment = comments[number]
            reason = reason_of(lines, number, comment, directives)
            text, columns = text_of(lines, number, comment)
            if reason is None and text.startswith(" ") and not comment.after_code:
                continues = (in_item and text.startswith("  ")) or in_tag
                reason = None if continues else ALIGNED
            if reason is not None or not text.strip():
                in_item = in_tag = False
            if reason is not None:
                result.not_prose[number] = reason
                close()
                continue
            kind, rest = tag_of(text, tags)
            if kind is None and DIRECTIVE.match(text.lstrip()):
                # The text after a linter directive is its reason, which is prose.
                kind, rest = "paragraph", DIRECTIVE.sub("", text.lstrip(), count=1).lstrip(" #:-")
            if kind == "line":
                result.not_prose[number] = LINE_TAG
                in_item = in_tag = False
                close()
                continue
            if text.strip() and not text.startswith(" "):
                in_item = bool(LIST_ITEM.match(text)) or (in_item and not kind)
                in_tag = kind == "paragraph" or (in_tag and not LIST_ITEM.match(text))
            starts = number == block[0]
            if kind == "paragraph":
                close()
                offset = len(text) - len(rest)
                text, columns = rest, columns[offset:]
            if segment is None:
                opening = (starts and comment.marker in DOC_MARKERS) or (
                    not result.segments and number < first_code and not comment.after_code
                )
                segment = Segment([], opening=opening, tagged=kind == "paragraph")
                if kind == "paragraph" and not text.strip():
                    # The text of the tag starts on the next line, which can join the line of the tag.
                    segment.tag_line = number
            segment.pieces.append(Piece(number, blank_directives(text), columns))
        close()
    return result
