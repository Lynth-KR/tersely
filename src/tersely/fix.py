# SPDX-License-Identifier: MIT
"""The fixes of the findings.
A safe fix changes only the spaces and the line breaks of comments and of Markdown.
In Markdown, a new line of a quote also takes the `>` of the quote.
An unsafe fix changes words, such as the term of the project in place of another name."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from tersely import markdown
from tersely.comments import findings as comment_findings
from tersely.comments.checks import reflow_runs
from tersely.comments.rules import Finding
from tersely.config import Config

# A reflow of the comment lines fixes these rules.
LAYOUT_RULES = frozenset({"LineBreak", "OneSentencePerLine", "LineLength"})


class Edit(NamedTuple):
    """A replacement of the characters from `start` up to `end` of a text by new text."""

    start: int
    end: int
    text: str


def line_starts(text: str) -> list[int]:
    """Returns the offset of the start of each line of the text, from line 1."""
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def edits_of(
    path: str, text: str, found: list[Finding], config: Config, unsafe: bool, vale: tuple[str, Path] | None = None
) -> list[Edit]:
    """Returns the edits that fix the findings of one file.
    A reflow fixes a layout finding in a comment.
    In a Markdown file, a sentence that shares a line with the sentence before it starts a line of its own.
    If `unsafe` is true, a finding with a replacement also gets its edit."""
    starts = line_starts(text)
    lines = text.split("\n")
    # A line of `lines` keeps its carriage return, so a file with CRLF keeps it in the lines of a reflow.
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = [line.removesuffix("\r") for line in lines]
    edits: list[Edit] = []
    layout = {f.line for f in found if f.rule in LAYOUT_RULES}
    if layout:
        source = comment_findings.read_source(path, text, config)
        if source is not None:
            units = comment_findings.source_view(path, source, vale).units
            for first, last, new in reflow_runs(source.lines, source.comments, units, config.line_length):
                if layout & set(range(first, last + 1)):
                    end = starts[last - 1] + len(lines[last - 1])
                    edits.append(Edit(starts[first - 1], end, newline.join(new)))
    if "OneSentencePerLine" in {f.rule for f in found} and markdown.is_markdown(config.kind(path)):
        rows = {f.line for f in found if f.rule == "OneSentencePerLine"}
        units = markdown.file_view(lines, config, vale).units
        for number, space, start, marks in markdown.sentence_splits(lines, units, rows):
            edits.append(Edit(starts[number - 1] + space, starts[number - 1] + start, newline + marks))
    if unsafe:
        for f in found:
            if f.replacement is None or f.length == 0 or f.line > len(lines):
                continue
            start = starts[f.line - 1] + f.column - 1
            # The fix applies only if the text at the position is another name of the term that replaces it.
            other = text[start : start + f.length].lower()
            names = [
                name.lower()
                for term, others in config.terms.items()
                if term.lower() == f.replacement.lower()
                for name in others
            ]
            if other in names:
                edits.append(Edit(start, start + f.length, f.replacement))
    return edits


def apply(text: str, edits: list[Edit]) -> str:
    """Returns the text with the edits applied.
    An edit that overlaps an earlier edit waits, and a later round of fixes can apply it."""
    kept: list[Edit] = []
    for edit in sorted(set(edits)):
        if kept and edit.start < kept[-1].end:
            continue
        kept.append(edit)
    for start, end, new in reversed(kept):
        text = text[:start] + new + text[end:]
    return text
