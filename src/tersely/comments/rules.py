# SPDX-License-Identifier: MIT
"""The rule IDs and the findings."""

from __future__ import annotations

from typing import NamedTuple

from tersely.paths import data_root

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
# The structural linter checks these Vale rules in comments, more precisely than Vale, so Vale does not run them there.
STRUCTURAL_VALE_RULES = ("SentenceLength", "Semicolon", "British", "Modals")


# The description of each Vale rule that checks comments.
VALE_DESCRIPTIONS: dict[str, str] = {
    "Ambiguity": "An ambiguous shorthand, such as and/or, etc. or e.g.",
    "Anthropomorphism": "Code with intentions, such as wants to.",
    "Assistant": "Chat-assistant voice.",
    "Ceremony": "A frame before the point, such as Note that.",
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
    "Tricolon": "Three adverbs or three comparatives in a row.",
    "VagueReasons": "A reason without the reason.",
    "Vocabulary": "A phrase that marks generated text.",
}


def vale_rules() -> dict[str, str]:
    """Returns each Vale rule of Tersely that checks comments, with its description.
    The rule files name the rules.
    A rule that the structural linter checks is not in the result."""
    found: dict[str, str] = {}
    for file in sorted((data_root() / "vale" / "Tersely").glob("*.yml")):
        if file.stem not in RULES and file.stem not in STRUCTURAL_VALE_RULES:
            found[file.stem] = VALE_DESCRIPTIONS.get(file.stem, "A Vale rule of Tersely.")
    return found


VALE_RULES: dict[str, str] = vale_rules()
# A directive cannot name `Suppression`, so the rule has no off switch.
SUPPRESSIBLE = [*(rule for rule in RULES if rule != "Suppression"), *VALE_RULES]


class Finding(NamedTuple):
    line: int
    rule: str
    message: str
    # Vale reports the rule at the level `warning`.
    warning: bool = False

    def __str__(self) -> str:
        return f"{self.line}: [{self.rule}] {self.message}"


def make_finding(line: int, rule: str, message: str, warning: bool = False) -> Finding:
    if rule not in RULES and rule not in VALE_RULES:
        raise ValueError(f"{rule} is not a rule ID")
    return Finding(line, rule, message, warning)
