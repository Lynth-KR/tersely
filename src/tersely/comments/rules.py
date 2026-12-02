# SPDX-License-Identifier: MIT
"""The rule IDs and the findings."""

from __future__ import annotations

import re
from typing import NamedTuple

from tersely.paths import data_root

RULES: dict[str, str] = {
    "Modals": "A modal verb other than can, will or must.",
    "Semicolon": "A semicolon.",
    "British": "A British spelling outside an identifier.",
    "SentenceLength": "A sentence of more than 25 words.",
    "Ascii": "A character outside ASCII that is not in backticks.",
    "OneSentencePerLine": "Two sentences on one line.",
    "LineBreak": "A line that breaks inside a sentence before the line is full.",
    "Sentence": "Comment text without a stop at its end, or a list whose items end in two ways.",
    "Fragment": "A short phrase that is not a sentence, next to a colon or after a parenthesis or conjunction.",
    "LineLength": "A comment line longer than the line length.",
    "Banner": "A banner comment.",
    "CommentedOutCode": "A comment that looks like commented-out code.",
    "CppLineComment": "A /* */ comment on lines of its own in C++.",
    "ExceptionReason": "A linter exception with no reason next to it.",
    "Suppression": "An invalid Tersely directive. A finding of this rule cannot be suppressed.",
    "UnusedSuppression": "A rule in a Tersely directive that suppresses no finding.",
}


# The description of each Vale rule that checks comments.
VALE_DESCRIPTIONS: dict[str, str] = {
    "Ambiguity": "An ambiguous shorthand, such as and/or, etc. or e.g.",
    "Anthropomorphism": "Code with intentions, such as wants to.",
    "Assistant": "Chat-assistant voice.",
    "Ceremony": "A frame before the point, such as Note that.",
    "CodeName": "A name of code outside backticks.",
    "Contractions": "A contraction.",
    "EmDash": "The em dash.",
    "EmptyQualifiers": "An adjective that narrows nothing.",
    "Headers": "A heading of a template.",
    "Hedging": "A hedge, such as arguably.",
    "Metaphor": "An analogy in place of a mechanism.",
    "NegativeParallelism": "The pattern It is not just X, it is Y.",
    "Overused": "A word that generated text overuses.",
    "PassiveVoice": "A be-verb followed by a past participle.",
    "PhrasalVerbs": "An idiomatic phrasal verb.",
    "RestatesCode": "A comment that repeats the code.",
    "SelfPraise": "A comment that rates the code.",
    "Transitions": "A stock connective, such as Moreover.",
    "Terms": "A name that the project replaces with its own term.",
    "Tricolon": "Three adverbs or three comparatives in a row.",
    "VagueReasons": "A reason without the reason.",
    "Vocabulary": "A phrase that marks generated text.",
}


# Tersely reports a finding of a Vale rule in this table as the rule that it names.
# One Vale rule file holds one sequence, so a second file can carry a second sequence of the same rule.
VALE_ALIASES: dict[str, str] = {"PassiveGet": "PassiveVoice"}


def vale_rules() -> dict[str, str]:
    """Returns each Vale rule of Tersely that checks comments, with its description.
    The rule files name the rules."""
    found: dict[str, str] = {}
    for file in sorted((data_root() / "vale" / "Tersely").glob("*.yml")):
        if file.stem not in RULES and file.stem not in VALE_ALIASES:
            found[file.stem] = VALE_DESCRIPTIONS.get(file.stem, "A Vale rule of Tersely.")
    return found


# A Vale rule that Tersely writes from the configuration of the project, so it has no rule file.
TERMS = "Terms"
VALE_RULES: dict[str, str] = {**vale_rules(), TERMS: VALE_DESCRIPTIONS[TERMS]}
# A directive cannot name `Suppression`, so the rule has no off switch.
SUPPRESSIBLE = [*(rule for rule in RULES if rule != "Suppression"), *VALE_RULES]


# The severities from the lowest to the highest.
SEVERITIES = ("suggestion", "warning", "error")


def rank(severity: str) -> int:
    return SEVERITIES.index(severity)


def vale_level(rule: str) -> str | None:
    """Returns the `level` of the Vale rule file of `rule`, or None if Tersely has no such Vale rule.
    A rule file without a level has the default of Vale, `suggestion`."""
    file = data_root() / "vale" / "Tersely" / f"{rule}.yml"
    if not file.is_file():
        return None
    level = re.search(r"^level:\s*(\w+)", file.read_text(encoding="utf-8"), re.MULTILINE)
    return level.group(1) if level and level.group(1) in SEVERITIES else "suggestion"


# A structural rule here only finds candidates, so its default severity is lower than an error.
STRUCTURAL_SEVERITY = {"Fragment": "suggestion", "UnusedSuppression": "warning"}


def default_severity(rule: str) -> str:
    """Returns the severity of a rule when the configuration does not set one.
    Unless `STRUCTURAL_SEVERITY` gives a structural rule another severity, the rule is an error.
    A Vale rule has the level of its rule file."""
    if rule in RULES:
        return STRUCTURAL_SEVERITY.get(rule, "error")
    if rule == TERMS:
        return "warning"
    return vale_level(rule) or "error"


class Finding(NamedTuple):
    line: int
    rule: str
    message: str
    severity: str = "error"
    # The column, from 1, where the finding starts.
    column: int = 1
    # The number of characters that the finding covers, and the text that an unsafe fix puts in their place.
    length: int = 0
    replacement: str | None = None


def make_finding(line: int, rule: str, message: str, severity: str | None = None, column: int = 1) -> Finding:
    if rule not in RULES and rule not in VALE_RULES:
        raise ValueError(f"{rule} is not a rule ID")
    return Finding(line, rule, message, severity or default_severity(rule), column)


def with_severity(finding: Finding, severity: dict[str, str]) -> Finding:
    """Returns the finding at the severity that the configuration gives its rule, if it gives one."""
    return finding._replace(severity=severity.get(finding.rule, finding.severity))
