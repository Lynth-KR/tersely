# SPDX-License-Identifier: MIT
"""What Vale reads in the prose of files, and its findings there.
Tersely gives `tersely-vale` each segment of prose as a Markdown document, in one run.
`tersely-vale` reads each document as Vale does, and returns its blocks, sentences and lists, and the Vale alerts."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from tersely.comments.rules import SEVERITIES, TERMS, VALE_ALIASES, Finding, make_finding
from tersely.document import Segment, View, view_of

# A term and its other names match only whole words.
WORD_EDGE = r"\b"


def terms_rule(terms: dict[str, list[str]]) -> str:
    """Returns the Vale rule `Terms`, which asks for the term of the project in place of each other name of it."""
    pairs = [
        (WORD_EDGE + re.escape(other) + WORD_EDGE, term) for term, others in sorted(terms.items()) for other in others
    ]
    swap = "".join(f"  {json.dumps(pattern)}: {json.dumps(term)}\n" for pattern, term in pairs)
    return (
        "extends: substitution\n"
        "message: \"Use the term of the project, '%s', in place of '%s'.\"\n"
        "level: warning\nignorecase: true\nnonword: true\nswap:\n" + swap
    )


def vale_config(styles: Path) -> str:
    """Returns a `.vale.ini` that reports every Tersely rule at every level in a Markdown document.
    Tersely decides which severities it shows."""
    return f"StylesPath = {styles}\nMinAlertLevel = suggestion\n\n[*.md]\nBasedOnStyles = Tersely\n"


def replacement_of(match: str, terms: dict[str, list[str]] | None) -> str | None:
    """Returns the term of the project that replaces `match`, in the case of the first letter of `match`."""
    for term, others in (terms or {}).items():
        if match.lower() in (other.lower() for other in others):
            return term[:1].upper() + term[1:] if match[:1].isupper() else term
    return None


def run_vale(
    vale_bin: str, styles: Path, texts: list[str], terms: dict[str, list[str]] | None = None
) -> list[dict[str, Any]]:
    """Runs `tersely-vale` once on the Markdown documents, and returns what it read in each, in order.
    If `terms` holds terms, the rule `Terms` of the project runs beside the Tersely rules.
    Raise `RuntimeError` if `tersely-vale` fails."""
    if not texts:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if terms:
            # The rule of the project goes into a copy of the rules, so that runs of other projects do not see it.
            shutil.copytree(styles / "Tersely", folder / "styles" / "Tersely")
            (folder / "styles" / "Tersely" / "Terms.yml").write_text(terms_rule(terms), encoding="utf-8")
            styles = folder / "styles"
        (folder / ".vale.ini").write_text(vale_config(styles), encoding="utf-8")
        docs = [{"name": f"{index}.md", "text": text} for index, text in enumerate(texts)]
        proc = subprocess.run(
            [vale_bin, "--config", str(folder / ".vale.ini")],
            input=json.dumps(docs),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"tersely-vale failed with status {proc.returncode}: {proc.stderr.strip()}")
    found = json.loads(proc.stdout)
    if len(found) != len(texts):
        raise RuntimeError(f"tersely-vale read {len(found)} documents of {len(texts)}")
    return found


def alert_findings(segment: Segment, read: dict[str, Any], terms: dict[str, list[str]] | None) -> list[Finding]:
    """Returns the Vale alerts of the document of a segment as findings at their source places."""
    found = []
    for alert in read["alerts"]:
        check = alert["Check"]
        if alert["Severity"] not in SEVERITIES or not check.startswith("Tersely."):
            continue
        rule = check.removeprefix("Tersely.")
        rule = VALE_ALIASES.get(rule, rule)
        line = alert["Line"]
        if not 1 <= line <= len(segment.pieces):
            continue
        piece = segment.pieces[line - 1]
        index = alert["Span"][0] - 1
        known = [column for column in piece.columns[index:] if column is not None]
        column = known[0] if known else next((c for c in reversed(piece.columns) if c is not None), 0)
        match = alert.get("Match", "")
        replacement = replacement_of(match, terms) if rule == TERMS else None
        finding = make_finding(piece.line, rule, alert["Message"], alert["Severity"], column + 1)
        found.append(finding._replace(length=len(match), replacement=replacement))
    return found


def read_prose(
    vale: tuple[str, Path], segments: dict[str, list[Segment]], terms: dict[str, list[str]] | None = None
) -> tuple[dict[str, View], dict[str, list[Finding]]]:
    """Reads the segments of each file with `tersely-vale` in one run.
    Returns the view of each file, and its Vale findings at the severity that Vale reports.
    Raise `RuntimeError` if `tersely-vale` fails."""
    order = [(path, segment) for path, items in segments.items() for segment in items if segment.text().strip()]
    read = run_vale(*vale, [segment.text() for _, segment in order], terms)
    views: dict[str, View] = {path: View() for path in segments}
    alerts: dict[str, list[Finding]] = {path: [] for path in segments}
    for (path, segment), doc in zip(order, read, strict=True):
        view_of(segment, doc, views[path])
        alerts[path] += alert_findings(segment, doc, terms)
    for view in views.values():
        view.units.sort(key=lambda unit: unit.line_numbers()[:1] or [0])
    return views, alerts
