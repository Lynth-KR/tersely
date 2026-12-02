# SPDX-License-Identifier: MIT
"""The directives that suppress findings."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from tersely.comments.checks import has_words
from tersely.comments.extract import Comment
from tersely.comments.rules import SUPPRESSIBLE, Finding, make_finding

DIRECTIVE_START = re.compile(r"\s*tersely:")
DIRECTIVE_FORM = re.compile(r"\s*tersely:\s*(?P<kind>[A-Za-z-]+)\s*(?:\[(?P<rules>[^\]]*)\])?\s*(?P<reason>.*)")
DIRECTIVE_KINDS = ("ignore", "ignore-next-line", "ignore-file", "off", "on")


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


@dataclass(frozen=True)
class Directive:
    """A valid directive and what it suppresses."""

    line: int
    kind: str
    rules: frozenset[str]
    # The lines that the directive covers, or None for every line of the file.
    covers: frozenset[int] | None


def suppressions(comments: dict[int, Comment], lines: list[int]) -> tuple[list[Directive], list[Finding]]:
    """Reads the directives on `lines`.
    Returns each valid directive, and a `Suppression` finding for each invalid directive.
    An invalid directive suppresses nothing."""
    found: list[Directive] = []
    problems: list[Finding] = []
    open_offs: list[tuple[int, frozenset[str]]] = []
    for number in lines:
        text = comments[number].text
        error = directive_error(text)
        if error:
            problems.append(make_finding(number, "Suppression", error))
            continue
        form = DIRECTIVE_FORM.match(text)
        assert form is not None
        names = frozenset(item.strip() for item in (form["rules"] or "").split(","))
        match form["kind"]:
            case "ignore":
                found.append(Directive(number, "ignore", names, frozenset({number})))
            case "ignore-next-line":
                found.append(Directive(number, "ignore-next-line", names, frozenset({number + 1})))
            case "ignore-file":
                found.append(Directive(number, "ignore-file", names, None))
            case "off":
                open_offs.append((number, names))
            case _:
                if not open_offs:
                    problems.append(make_finding(number, "Suppression", "tersely: on has no tersely: off before it"))
                found += [
                    Directive(start, "off", off_names, frozenset(range(start, number + 1)))
                    for start, off_names in open_offs
                ]
                open_offs = []
    problems += [
        make_finding(start, "Suppression", "tersely: off has no tersely: on before the end of the file")
        for start, _ in open_offs
    ]
    return found, problems


def settle(
    found: list[Finding],
    directives: list[Directive],
    problems: list[Finding],
    enabled: Callable[[str], bool],
    use_directives: bool = True,
) -> list[Finding]:
    """Returns the findings of the rules that are on, less the ones that a directive suppresses.
    It adds the `Suppression` findings.
    It also adds an `UnusedSuppression` finding for each rule of a directive that suppresses nothing.
    If `use_directives` is false, the directives suppress nothing and Tersely does not judge them."""
    found = [f for f in found if enabled(f.rule)]
    if not use_directives:
        return found
    used: set[tuple[int, str]] = set()
    kept = []
    for finding in found:
        covering = [d for d in directives if finding.rule in d.rules and (d.covers is None or finding.line in d.covers)]
        used.update((d.line, finding.rule) for d in covering)
        if not covering:
            kept.append(finding)
    for directive in directives:
        for rule in sorted(directive.rules):
            if (directive.line, rule) in used:
                continue
            if enabled(rule):
                message = f"tersely: {directive.kind} names {rule}, which has no finding here: remove it"
            else:
                message = f"tersely: {directive.kind} names {rule}, which the configuration disables: remove it"
            kept.append(make_finding(directive.line, "UnusedSuppression", message))
    kept = [f for f in kept if enabled(f.rule)]
    return kept + problems
