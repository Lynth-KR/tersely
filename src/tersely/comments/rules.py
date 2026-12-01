# SPDX-License-Identifier: MIT
"""The rule IDs and the findings."""

from __future__ import annotations

from typing import NamedTuple

RULES: dict[str, str] = {
    "Modals": "A modal verb other than can, will or must.",
    "Semicolon": "A semicolon.",
    "British": "A British spelling.",
    "SentenceLength": "A sentence of more than 25 words.",
    "Ascii": "A character outside ASCII that is not in backticks.",
    "OneSentencePerLine": "Two sentences on one line.",
    "LineBreak": "A line that breaks inside a sentence before the line is full.",
    "LineLength": "A comment line longer than the line length.",
    "Banner": "A banner comment.",
    "CommentedOutCode": "A comment that looks like commented-out code.",
    "CppLineComment": "A /* */ comment on lines of its own in C++.",
    "ExceptionReason": "A linter exception with no reason next to it.",
    "Suppression": "An invalid Tersely directive. A finding of this rule cannot be suppressed.",
}
# A directive cannot name `Suppression`, so the rule has no off switch.
SUPPRESSIBLE = [rule for rule in RULES if rule != "Suppression"]


class Finding(NamedTuple):
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.line}: [{self.rule}] {self.message}"


def make_finding(line: int, rule: str, message: str) -> Finding:
    if rule not in RULES:
        raise ValueError(f"{rule} is not a rule ID")
    return Finding(line, rule, message)
