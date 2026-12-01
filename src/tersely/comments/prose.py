# SPDX-License-Identifier: MIT
"""The prose of the comments of a file, and the Vale findings on it."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from tersely.comments.checks import DIRECTIVE, LICENSE, QUOTED, SPAN
from tersely.comments.extract import Comment
from tersely.comments.ignores import align, blank
from tersely.comments.rules import SEVERITIES, STRUCTURAL_VALE_RULES, Finding, make_finding

# Three backticks in a line open a code span that ends in a later line, so Vale skips the lines between.
FENCE = re.compile(r"`{3,}")


class Prose(NamedTuple):
    """The prose of a file for Vale: one Markdown line for each line of the source."""

    lines: list[str]
    # The number of leading spaces that each line lost, so a column of Vale maps to a column of the source.
    indents: list[int]


def quotes_to_backticks(text: str) -> str:
    """Returns `text` with each pair of double quotes outside backticks replaced by a pair of backticks.
    Vale skips the text between them as code, and no position changes.
    A backtick inside the pair becomes a space, because it ends the span early.
    A quote with no pair stays."""
    masked = blank(text, [(m.start(), m.end()) for m in SPAN.finditer(text)])
    chars = list(text)
    for match in QUOTED.finditer(masked):
        for index in range(match.start() + 1, match.end() - 1):
            if chars[index] == "`":
                chars[index] = " "
        chars[match.start()] = chars[match.end() - 1] = "`"
    return "".join(chars)


def prose_lines(comments: dict[int, Comment], lines: list[str], directives: set[int]) -> Prose:
    """Returns one line of Markdown prose for each line of the source.
    Each character of the comment text keeps its column of the source, and every other character is a space.
    A line loses its leading spaces, because Markdown reads four of them as code, and `indents` counts them.
    A line is blank if it is not a comment.
    A line is also blank if its comment is code, a Tersely directive, or a license line.
    Text in backticks stays, so Vale skips it as code, and a pair of double quotes becomes a pair of backticks.
    A run of three backticks or more is a space.
    A linter exception is blank, and the reason after an exception stays."""
    prose = [""] * len(lines)
    indents = [0] * len(lines)
    for number, comment in comments.items():
        if number in directives or comment.code or LICENSE.search(comment.text) or not comment.text.strip():
            continue
        original = FENCE.sub(lambda m: " " * len(m.group()), comment.text)
        spans = [(m.start(), m.end()) for pattern in (SPAN, QUOTED) for m in pattern.finditer(original)]
        masked = blank(original, spans)
        text = blank(quotes_to_backticks(original), [(m.start(), m.end()) for m in DIRECTIVE.finditer(masked)])
        line = lines[number - 1]
        row = [" "] * len(line)
        for column, char in zip(
            align(comment.text, line, comment.column if comment.after_code else 0), text, strict=True
        ):
            if column is not None and column < len(row):
                row[column] = char
        joined = "".join(row).rstrip()
        prose[number - 1] = joined.lstrip(" ")
        indents[number - 1] = len(joined) - len(prose[number - 1])
    return Prose(prose, indents)


def vale_config(styles: Path, structural_off: bool) -> str:
    """Returns a `.vale.ini` that reports every Tersely rule at every level.
    Tersely decides which severities it shows.
    If `structural_off` is true, the rules that the structural linter checks are off."""
    off = "".join(f"Tersely.{rule} = NO\n" for rule in STRUCTURAL_VALE_RULES) if structural_off else ""
    return f"StylesPath = {styles}\nMinAlertLevel = suggestion\n\n[*.md]\nBasedOnStyles = Tersely\n{off}"


class Alert(NamedTuple):
    """A Vale alert, with its position in the source file."""

    path: str
    line: int
    # The column in the source, from 0, of the first character of the match.
    column: int
    rule: str
    message: str
    severity: str


def vale_alerts(vale_bin: str, styles: Path, prose: dict[str, Prose], structural_off: bool = True) -> list[Alert]:
    """Runs Vale once on the prose of the files, and returns its alerts.
    Vale reports each line of a prose file as the same line of the source file.
    Vale counts the columns of a line from 1, and the prose lines lost their leading spaces.
    Raise RuntimeError if Vale fails."""
    texts = {path: "\n".join(item.lines) + "\n" for path, item in prose.items() if any(item.lines)}
    if not texts:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        names: dict[str, str] = {}
        for index, (path, text) in enumerate(texts.items()):
            name = f"{index}.md"
            (folder / name).write_text(text, encoding="utf-8")
            names[name] = path
        (folder / ".vale.ini").write_text(vale_config(styles, structural_off), encoding="utf-8")
        proc = subprocess.run(
            [vale_bin, "--config", str(folder / ".vale.ini"), "--output=JSON", str(folder)],
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"vale failed with status {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}")
    found: list[Alert] = []
    for name, alerts in json.loads(proc.stdout or "{}").items():
        path = names.get(Path(name).name)
        for alert in alerts:
            rule = alert["Check"].removeprefix("Tersely.")
            if path is None or alert["Severity"] not in SEVERITIES or not alert["Check"].startswith("Tersely."):
                continue
            if structural_off and rule in STRUCTURAL_VALE_RULES:
                continue
            line = alert["Line"]
            column = alert["Span"][0] - 1 + prose[path].indents[line - 1]
            found.append(Alert(path, line, column, rule, alert["Message"], alert["Severity"]))
    return found


def vale_findings(
    vale_bin: str, styles: Path, prose: dict[str, Prose], structural_off: bool = True
) -> dict[str, list[Finding]]:
    """Returns the Vale findings of each file, at the severity that Vale reports."""
    found: dict[str, list[Finding]] = {}
    for alert in vale_alerts(vale_bin, styles, prose, structural_off):
        finding = make_finding(alert.line, alert.rule, alert.message, alert.severity, alert.column + 1)
        found.setdefault(alert.path, []).append(finding)
    return found
