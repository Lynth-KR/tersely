# SPDX-License-Identifier: MIT
"""The directives that suppress findings."""

from __future__ import annotations

import re

from tersely.comments.checks import has_words
from tersely.comments.extract import Comment
from tersely.comments.rules import SUPPRESSIBLE, Finding, make_finding

DIRECTIVE_START = re.compile(r"\s*tersely:")
DIRECTIVE_FORM = re.compile(r"\s*tersely:\s*(?P<kind>[A-Za-z-]+)\s*(?:\[(?P<rules>[^\]]*)\])?\s*(?P<reason>.*)")
DIRECTIVE_KINDS = ("ignore", "ignore-next-line", "off", "on")


def directive_lines(comments: dict[int, Comment]) -> list[int]:
    """Returns the lines of the comments that are Tersely directives.
    A docstring line or a line of code in a doc comment is not a directive."""
    return [
        number
        for number, comment in sorted(comments.items())
        if not comment.code and comment.marker != '"""' and DIRECTIVE_START.match(comment.text)
    ]


def directive_error(text: str) -> str | None:
    """Returns why the directive in `text` is invalid, or None if it is valid."""
    form = DIRECTIVE_FORM.match(text)
    if form is None or form["kind"] not in DIRECTIVE_KINDS:
        return f"an unknown Tersely directive: use {', '.join(DIRECTIVE_KINDS)}"
    if form["kind"] == "on":
        if form["rules"] is not None or form["reason"].strip():
            return "tersely: on takes no rule list and no reason"
        return None
    if form["rules"] is None or not form["rules"].strip():
        return f"tersely: {form['kind']} needs a rule list in brackets, such as [Modals]"
    for name in (item.strip() for item in form["rules"].split(",")):
        if name == "Suppression":
            return "a Suppression finding cannot be suppressed"
        if name not in SUPPRESSIBLE:
            return f'tersely: {form["kind"]} names "{name}", which is not a rule ID: see `tersely rules`'
    if not has_words(form["reason"]):
        return f"tersely: {form['kind']} needs a reason of at least three words"
    return None


def suppressions(comments: dict[int, Comment], lines: list[int]) -> tuple[dict[int, set[str]], list[Finding]]:
    """Reads the directives on `lines`.
    Returns the rules that each line suppresses, and a Suppression finding for each invalid directive.
    An invalid directive suppresses nothing."""
    suppressed: dict[int, set[str]] = {}
    problems: list[Finding] = []
    open_offs: list[tuple[int, set[str]]] = []
    for number in lines:
        text = comments[number].text
        error = directive_error(text)
        if error:
            problems.append(make_finding(number, "Suppression", error))
            continue
        form = DIRECTIVE_FORM.match(text)
        assert form is not None
        names = {item.strip() for item in (form["rules"] or "").split(",")}
        match form["kind"]:
            case "ignore":
                suppressed.setdefault(number, set()).update(names)
            case "ignore-next-line":
                suppressed.setdefault(number + 1, set()).update(names)
            case "off":
                open_offs.append((number, names))
            case _:
                if not open_offs:
                    problems.append(make_finding(number, "Suppression", "tersely: on has no tersely: off before it"))
                for start, off_names in open_offs:
                    for covered in range(start, number + 1):
                        suppressed.setdefault(covered, set()).update(off_names)
                open_offs = []
    problems += [
        make_finding(start, "Suppression", "tersely: off has no tersely: on before the end of the file")
        for start, _ in open_offs
    ]
    return suppressed, problems
