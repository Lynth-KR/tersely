# SPDX-License-Identifier: MIT
"""The findings of Markdown files.
Vale reads a Markdown file as it reads the prose of comments, and the same rules of prose apply to it.
The rules about the form of comments in code do not apply to it."""

from __future__ import annotations

import re
from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path

from tersely.comments.checks import Tags, label_of, line_breaks, long_sentences, sentence_findings, word_findings
from tersely.comments.extract import Comment
from tersely.comments.ignores import blank
from tersely.comments.prose import read_prose
from tersely.comments.rules import Finding, with_severity
from tersely.comments.suppress import settle, suppressions
from tersely.config import Config
from tersely.document import Piece, Segment, Unit, View, markdown_segment
from tersely.paths import matches

MARKDOWN = ["*.md", "*.markdown"]
# A directive in Markdown is an HTML comment that is a block of its own.
DIRECTIVE = re.compile(r"^\s*<!--\s*(tersely:.*?)\s*-->\s*$")


def directive_comments(view: View) -> dict[int, Comment]:
    """Returns the directives of a Markdown file by line.
    Vale finds the HTML blocks, so a directive in a code block is not one."""
    found: dict[int, Comment] = {}
    for number, text in view.html.items():
        if match := DIRECTIVE.match(text.rstrip("\n")):
            found[number] = Comment(match.group(1), "<!--")
    return found


def is_markdown(path: str) -> bool:
    return matches(path, MARKDOWN)


def blanked(text: str, config: Config) -> str:
    """Returns the text with each match of `block-ignores` and `token-ignores` replaced by spaces.
    A pattern of `block-ignores` matches the whole file, and a pattern of `token-ignores` matches within a line.
    Each newline stays, so each position stays."""
    spans = [(m.start(), m.end()) for pattern in config.block_ignores for m in re.finditer(pattern, text)]
    text = blank(text, spans)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        found = [(m.start(), m.end()) for pattern in config.token_ignores for m in re.finditer(pattern, line)]
        lines[index] = blank(line, found)
    return "\n".join(lines)


def segment_of_file(lines: list[str], config: Config) -> Segment:
    """Returns a Markdown file as one segment, with the text that the configuration skips blanked.
    A line that starts with a label of the project, such as `Returns:`, loses the label, as a comment line does.
    The text after a line label is not prose either, so the line is empty for Vale."""
    tags = Tags(frozenset(config.line_tags), frozenset(config.paragraph_tags))
    segment = markdown_segment(blanked("\n".join(lines), config).split("\n"))
    for index, piece in enumerate(segment.pieces):
        kind, rest = label_of(piece.text, tags)
        if kind == "line":
            segment.pieces[index] = Piece(piece.line, "", ())
        elif kind == "paragraph":
            indent = len(piece.text) - len(piece.text.lstrip())
            start = len(piece.text) - len(rest)
            columns = piece.columns[:indent] + piece.columns[start:]
            segment.pieces[index] = Piece(piece.line, piece.text[:indent] + rest, columns)
    return segment


# The marks that open a line of a paragraph, a list item or a quote: the quote marks and a list marker.
LINE_LEAD = re.compile(r"[ \t]*(?:>[ \t]?)*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?")
# A line that starts with one of these opens another block, so a split does not put a sentence there.
BLOCK_START = re.compile(r"(?:[-+*](?:[ \t]|$)|>|#{1,6}(?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|[=|<]|`{3}|~{3})")


def file_view(lines: list[str], config: Config, vale: tuple[str, Path] | None = None) -> View:
    """Returns the prose of a Markdown file as Vale reads it.
    Without `vale`, it finds the binary of `tersely-vale` and the rules."""
    if vale is None:
        from tersely.check import vale_of

        vale = vale_of()
    return read_prose(vale, {"": [segment_of_file(lines, config)]}, config.terms)[0][""]


def sentence_splits(lines: list[str], units: list[Unit], rows: set[int]) -> list[tuple[int, int, int, str]]:
    """Returns where a sentence on a line of `rows` starts a line of its own, because it shares the line.
    A split holds the line and two columns from 0: the start of the space before the sentence, and the sentence.
    It also holds the marks that start the new line: the quote marks of the line, and an indent for a list marker.
    No split puts a sentence at the start of a line where it opens another block, such as a list item."""
    found = []
    for unit in units:
        if not unit.holds_sentences():
            continue
        for (_, end), (start, _) in pairwise(unit.sentences):
            end_line, end_column = unit.end_place(end)
            line_number, column = unit.place(start)
            if line_number != end_line or line_number not in rows:
                continue
            line = lines[line_number - 1]
            # A sentence can open with code or with emphasis, which has no place: it starts after the space before it.
            at = column - 1
            while at > 0 and not line[at - 1].isspace():
                at -= 1
            space = len(line[:at].rstrip())
            lead = LINE_LEAD.match(line)
            if space < end_column or space <= (lead.end() if lead else 0) or BLOCK_START.match(line[at:]):
                continue
            marks = re.sub(r"[^>\s]", " ", lead.group() if lead else "")
            found.append((line_number, space, at, marks))
    return found


def file_findings(path: str, lines: list[str], view: View, alerts: list[Finding], config: Config) -> list[Finding]:
    """Returns the findings of the rules of prose in a Markdown file, with the Vale findings `alerts`.
    It also returns the findings of its invalid directives.
    A directive, `ignore` and `per-file-ignores` apply to all of them."""
    directives = directive_comments(view)
    directive_list, problems = suppressions(directives, sorted(directives))
    found = list(alerts)
    found += word_findings(view.units)
    found += long_sentences(view.units)
    found += line_breaks(view.units, lines, config.line_length, layout=False)
    found += sentence_findings(view.units, view.lists, config.fragment_words)
    found = [f for f in found if f.line not in directives]
    found = settle(found, directive_list, problems, lambda rule: config.rule_enabled(path, rule), config.use_directives)
    return sorted(set(found))


def check(
    root: Path,
    paths: Iterable[str],
    config: Config,
    vale: tuple[str, Path] | None,
    given: dict[str, str] | None = None,
) -> list[tuple[str, Finding]]:
    """Returns the findings of the Markdown files, at the severities of the configuration.
    `given` gives the text of a path that Tersely does not read from disk, such as standard input.
    Raise `RuntimeError` if Vale fails."""
    texts: dict[str, list[str]] = {}
    for path in sorted(paths):
        if not is_markdown(config.kind(path)) or matches(path, config.exclude):
            continue
        text = (given or {}).get(path)
        if text is None:
            file = root / path
            if not file.is_file():
                continue
            text = file.read_text(encoding="utf-8", errors="replace")
        # `read_text` reads each line ending as a newline, so a text in memory does the same.
        texts[path] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not texts:
        return []
    if vale is None:
        from tersely.check import vale_of

        vale = vale_of()
    segments = {path: [segment_of_file(lines, config)] for path, lines in texts.items()}
    views, alerts = read_prose(vale, segments, config.terms)
    return [
        (path, with_severity(finding, config.severity))
        for path, lines in texts.items()
        for finding in file_findings(path, lines, views[path], alerts.get(path, []), config)
    ]
