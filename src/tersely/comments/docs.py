# SPDX-License-Identifier: MIT
"""The examples and the remedy of each structural rule, which `tersely rules <ID>` shows."""

from __future__ import annotations

from typing import NamedTuple


class RuleDoc(NamedTuple):
    # The file name sets the comment syntax of the examples.
    name: str
    bad: str
    good: str
    remedy: str


LONG = " ".join(["word"] * 26)
RULE_DOCS: dict[str, RuleDoc] = {
    "Modals": RuleDoc(
        "a.py",
        "# The index should never be negative here.\n",
        "# `parse` rejects a negative index, so the index cannot be negative here.\n",
        "Use can, will or must. A `should` becomes `must` only if it states a requirement."
        " For an expectation or advice, state the fact behind it, with its reason or its condition.",
    ),
    "Semicolon": RuleDoc(
        "a.py", "# Read the file; then parse it.\n", "# Read the file.\n# Then parse it.\n", "Write two sentences."
    ),
    "British": RuleDoc("a.py", "# Normalise the colour.\n", "# Normalize the color.\n", "Use the American spelling."),
    "SentenceLength": RuleDoc(
        "a.py",
        f"# {LONG}.\n",
        "# The parser reads the header.\n# Then it reads each table.\n",
        "Split the sentence, one fact in each, at most 25 words in each.",
    ),
    "Ascii": RuleDoc(
        "a.py",
        "# The café is open.\n",
        "# The name `café` has an accent.\n",
        "Write the text in ASCII, or put the text about a character in backticks.",
    ),
    "OneSentencePerLine": RuleDoc(
        "a.py",
        "# Read the file. Then parse it.\n",
        "# Read the file.\n# Then parse it.\n",
        "Start each sentence on a line of its own. `tersely check --fix` does it.",
    ),
    "LineBreak": RuleDoc(
        "a.py",
        "# The cache holds\n# one entry.\n",
        "# The cache holds one entry.\n",
        "Break a sentence only where the line is full. `tersely check --fix` does it.",
    ),
    "LineLength": RuleDoc(
        "a.py",
        "# " + " ".join(["abcd"] * 25) + ".\n",
        "# " + " ".join(["abcd"] * 23) + "\n# abcd abcd.\n",
        "Break the line at a word, before the line length. `tersely check --fix` does it, but not after code.",
    ),
    "Sentence": RuleDoc(
        "a.py",
        "x = 1  # the count\n",
        "x = 1  # The count of rows starts at one.\n",
        "Write a full sentence, and end it with a period.",
    ),
    "Fragment": RuleDoc(
        "a.py",
        "x = 1\n# No message: the runner reports it.\n",
        "x = 1\n# The test prints no message, because the runner reports the failure.\n",
        "Write a full sentence in place of the phrase.",
    ),
    "Banner": RuleDoc(
        "a.py",
        "# =========\n# The parser\n# =========\n",
        "# The parser reads the header first.\n",
        "Delete the banner. A comment says what the code cannot say.",
    ),
    "CommentedOutCode": RuleDoc(
        "a.py",
        "# fn main() {\n",
        "x = 1\n",
        "Delete the code. The history of git keeps it.",
    ),
    "CppLineComment": RuleDoc(
        "a.cpp",
        "/* The cache holds one entry. */\nint x;\n",
        "// The cache holds one entry.\nint x;\n",
        "Use // comments in C++.",
    ),
    "ExceptionReason": RuleDoc(
        "a.py",
        "x = 1  # noqa: E501\n",
        "x = 1  # noqa: E501 The URL is longer than a line.\n",
        "Give the reason for the exception next to it.",
    ),
    "Suppression": RuleDoc(
        "a.py",
        "# tersely: ignore-next-line[Modals]\n# You may go.\n",
        "# tersely: ignore-next-line[Modals] the line quotes a style guide\n# You may go.\n",
        "Name the rules in brackets, and give a reason of at least three words.",
    ),
    "UnusedSuppression": RuleDoc(
        "a.py",
        "# tersely: ignore-next-line[Modals] the line quotes a style guide\n# You can go.\n",
        "# You can go.\n",
        "Delete the directive, or the rules of it that suppress nothing.",
    ),
}
