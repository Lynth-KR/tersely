# SPDX-License-Identifier: MIT
"""The text that the configuration tells the linter to skip."""

from __future__ import annotations

import re

from tersely.comments.extract import Comment


def align(text: str, line: str, begin: int = 0) -> list[int | None]:
    """Returns the column in `line` of each character of the comment `text`, or None where the text has no source.
    The text is a part of the line, except that the extractor can join parts, strip quotes and trim spaces."""
    at = line.find(text, begin) if text else -1
    if at >= 0:
        return list(range(at, at + len(text)))
    columns: list[int | None] = [None] * len(text)
    position = begin
    for word in re.finditer(r"\S+", text):
        found = line.find(word.group(), position)
        if found < 0:
            continue
        for offset in range(len(word.group())):
            columns[word.start() + offset] = found + offset
        position = found + len(word.group())
    return columns


def blank(text: str, spans: list[tuple[int, int]]) -> str:
    """Returns `text` with the characters in `spans` replaced by spaces.
    A newline stays."""
    chars = list(text)
    for start, end in spans:
        for index in range(start, end):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def blocks(comments: dict[int, Comment]) -> list[list[int]]:
    """Returns the lines of each comment block: comment lines that follow each other.
    A comment after code on its line is a block of its own."""
    found: list[list[int]] = []
    for number in sorted(comments):
        if comments[number].after_code:
            found.append([number])
        elif found and found[-1][-1] == number - 1 and not comments[found[-1][-1]].after_code:
            found[-1].append(number)
        else:
            found.append([number])
    return found


def blank_ignored(
    comments: dict[int, Comment], lines: list[str], block_ignores: list[str], token_ignores: list[str]
) -> None:
    """Replaces each match of `block_ignores` and `token_ignores` with spaces of the same length.
    The comments and `lines` change, so no check sees the match, and each position stays.
    A pattern of `block_ignores` matches the text of a comment block, with a newline after each line.
    A pattern of `token_ignores` matches within a comment line."""
    if not block_ignores and not token_ignores:
        return
    block_patterns = [re.compile(pattern) for pattern in block_ignores]
    token_patterns = [re.compile(pattern) for pattern in token_ignores]

    def apply(number: int, new: str) -> None:
        comment = comments[number]
        if new == comment.text:
            return
        line = lines[number - 1]
        columns = align(comment.text, line, comment.column if comment.after_code else 0)
        chars = list(line)
        for column, old, now in zip(columns, comment.text, new, strict=True):
            if old != now and column is not None:
                chars[column] = " "
        lines[number - 1] = "".join(chars)
        comment.text = new

    for block in blocks(comments):
        joined = "\n".join(comments[number].text for number in block)
        spans = [(m.start(), m.end()) for pattern in block_patterns for m in pattern.finditer(joined)]
        for number, new in zip(block, blank(joined, spans).split("\n"), strict=True):
            apply(number, new)
    for number in sorted(comments):
        text = comments[number].text
        apply(number, blank(text, [(m.start(), m.end()) for pattern in token_patterns for m in pattern.finditer(text)]))
