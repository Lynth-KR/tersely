# SPDX-License-Identifier: MIT
"""The output formats of the findings."""

from __future__ import annotations

import json
from collections import Counter

from tersely.comments.rules import Finding

FORMATS = ("text", "json", "github", "sarif")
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


# SARIF names the severities error, warning and note.
SARIF_LEVELS = {"error": "error", "warning": "warning", "suggestion": "note"}


def render_sarif(found: list[tuple[str, Finding]], version: str) -> str:
    """Returns the findings as a SARIF 2.1.0 log, which code scanning of GitHub and GitLab reads."""
    from tersely.comments.rules import RULES, VALE_RULES

    descriptions = {**RULES, **VALE_RULES}
    rules = sorted({f.rule for _, f in found})
    log = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "tersely",
                        "version": version,
                        "informationUri": "https://github.com/Lynth-KR/tersely",
                        "rules": [
                            {"id": rule, "shortDescription": {"text": descriptions.get(rule, rule)}} for rule in rules
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": f.rule,
                        "level": SARIF_LEVELS[f.severity],
                        "message": {"text": f.message},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": path},
                                    "region": {"startLine": f.line, "startColumn": f.column},
                                }
                            }
                        ],
                    }
                    for path, f in found
                ],
            }
        ],
    }
    return json.dumps(log, indent=2, ensure_ascii=False) + "\n"


def render_statistics(found: list[tuple[str, Finding]], form: str) -> str:
    """Returns the number of findings of each rule, the most frequent first.
    The format `json` gives a list, and every other format gives one line for each rule."""
    counts = Counter((f.rule, f.severity) for _, f in found)
    rows = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    if form == "json":
        items = [{"rule": rule, "severity": severity, "count": count} for (rule, severity), count in rows]
        return json.dumps(items, indent=2) + "\n"
    return "".join(f"{count:>6}  {severity:<10}  {rule}\n" for (rule, severity), count in rows)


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
    if form == "sarif":
        from tersely.cli import pkg_version

        return render_sarif(found, pkg_version())
    line = format_github if form == "github" else format_text
    return "".join(line(path, finding) + "\n" for path, finding in found)
