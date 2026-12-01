# SPDX-License-Identifier: MIT
"""The output formats of the findings."""

from __future__ import annotations

import json

from tersely.comments.rules import Finding

FORMATS = ("text", "json", "github")
# GitHub shows a suggestion as a notice, because its annotations have no level of that name.
GITHUB_LEVELS = {"error": "error", "warning": "warning", "suggestion": "notice"}


def format_text(path: str, finding: Finding) -> str:
    return f"{path}:{finding.line}:{finding.column}: {finding.severity}: [{finding.rule}] {finding.message}"


def github_escape(text: str, property_value: bool = False) -> str:
    """Escapes text for a GitHub workflow command, as the toolkit of GitHub Actions escapes it."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


def format_github(path: str, finding: Finding) -> str:
    properties = ",".join(
        [
            f"file={github_escape(path, True)}",
            f"line={finding.line}",
            f"col={finding.column}",
            f"title={github_escape(f'tersely {finding.rule}', True)}",
        ]
    )
    return f"::{GITHUB_LEVELS[finding.severity]} {properties}::{github_escape(finding.message)}"


def render(found: list[tuple[str, Finding]], form: str) -> str:
    """Returns the findings in the output format `form`.
    JSON gives an empty list for no finding, so a program can read the output of every run."""
    if form == "json":
        items = [
            {
                "path": path,
                "line": f.line,
                "column": f.column,
                "severity": f.severity,
                "rule": f.rule,
                "message": f.message,
            }
            for path, f in found
        ]
        return json.dumps(items, indent=2, ensure_ascii=False) + "\n"
    line = format_github if form == "github" else format_text
    return "".join(line(path, finding) + "\n" for path, finding in found)
