# SPDX-License-Identifier: MIT
"""The findings of Markdown files.
The Vale rules of Tersely check them under the configuration and the directives that comments have."""

from __future__ import annotations

import re
from pathlib import Path

from tersely.comments.extract import Comment
from tersely.comments.ignores import blank
from tersely.comments.prose import Prose, vale_findings
from tersely.comments.rules import Finding, with_severity
from tersely.comments.suppress import suppressions
from tersely.config import Config
from tersely.paths import matches

MARKDOWN = ["*.md", "*.markdown"]
# A directive in Markdown is an HTML comment on a line of its own.
DIRECTIVE = re.compile(r"^\s*<!--\s*(tersely:.*?)\s*-->\s*$")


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


def file_findings(
    path: str, lines: list[str], alerts: list[Finding], added: set[int] | None, config: Config
) -> list[Finding]:
    """Returns the Vale findings `alerts` of a Markdown file and the findings of its invalid directives.
    A directive, `ignore`, `per-file-ignores` and `added` apply to both."""
    directives = {
        number: Comment(m.group(1), "<!--") for number, line in enumerate(lines, 1) if (m := DIRECTIVE.match(line))
    }
    suppressed, problems = suppressions(directives, sorted(directives))
    ignored = set(config.ignore) | {
        rule for glob, rules in config.per_file_ignores.items() if matches(path, [glob]) for rule in rules
    }
    found = [
        f
        for f in alerts
        if f.line not in directives and f.rule not in ignored and f.rule not in suppressed.get(f.line, ())
    ]
    found += problems
    return sorted({f for f in found if added is None or f.line in added})


def check(
    root: Path,
    paths: dict[str, set[int] | None],
    config: Config,
    vale: tuple[str, Path] | None,
    given: dict[str, str] | None = None,
) -> list[tuple[str, Finding]]:
    """Returns the findings of the Markdown files, at the severities of the configuration.
    `given` gives the text of a path that Tersely does not read from disk, such as standard input.
    Without Vale, only the invalid directives are findings.
    Raise RuntimeError if Vale fails."""
    texts: dict[str, list[str]] = {}
    for path, added in sorted(paths.items()):
        if not is_markdown(path) or matches(path, config.exclude) or added == set():
            continue
        text = (given or {}).get(path)
        if text is None:
            file = root / path
            if not file.is_file():
                continue
            text = file.read_text(encoding="utf-8", errors="replace")
        texts[path] = text.split("\n")
    alerts: dict[str, list[Finding]] = {}
    if vale is not None and texts:
        prose = {
            path: Prose(blanked("\n".join(lines), config).split("\n"), [0] * len(lines))
            for path, lines in texts.items()
        }
        alerts = vale_findings(*vale, prose, structural_off=False)
    return [
        (path, with_severity(finding, config.severity))
        for path, lines in texts.items()
        for finding in file_findings(path, lines, alerts.get(path, []), paths[path], config)
    ]
