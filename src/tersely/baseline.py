# SPDX-License-Identifier: MIT
"""The suppressions file, which records the errors that a project already has, as the bulk suppressions of ESLint do.
The file maps each path to the number of errors of each rule: `{"a.py": {"Modals": {"count": 2}}}`."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from tersely.comments.rules import Finding

DEFAULT_FILE = "tersely-suppressions.json"

Table = dict[str, dict[str, int]]


def load(path: Path) -> Table:
    """Reads the suppressions file, or returns an empty table if the file does not exist.
    Raise `ValueError` if the file is not a valid suppressions file."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise ValueError(f"{path} is not valid JSON: {err}") from err
    table: Table = {}
    valid = isinstance(data, dict)
    for key, rules in data.items() if valid else []:
        if not isinstance(rules, dict):
            valid = False
            break
        for rule, entry in rules.items():
            count = entry.get("count") if isinstance(entry, dict) else None
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                valid = False
                break
            table.setdefault(key, {})[rule] = count
    if not valid:
        raise ValueError(f'{path} must map each path to rules, such as {{"a.py": {{"Modals": {{"count": 2}}}}}}')
    return table


def save(path: Path, table: Table) -> None:
    """Writes the table in a stable order, and drops each empty entry."""
    data = {
        key: {rule: {"count": count} for rule, count in sorted(rules.items()) if count > 0}
        for key, rules in sorted(table.items())
    }
    data = {key: rules for key, rules in data.items() if rules}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def counts(found: list[tuple[str, Finding]]) -> Table:
    """Returns the number of errors of each rule in each file."""
    tally = Counter((path, f.rule) for path, f in found if f.severity == "error")
    table: Table = {}
    for (path, rule), count in tally.items():
        table.setdefault(path, {})[rule] = count
    return table


def record(table: Table, found: list[tuple[str, Finding]], checked: set[str], rules: set[str] | None) -> Table:
    """Returns the table with the errors of the checked files recorded.
    With `rules`, it records only these rules, and it keeps the other entries of a file."""
    now = counts(found)
    new = {key: dict(entry) for key, entry in table.items()}
    for key in checked:
        entry = new.setdefault(key, {})
        if rules is None:
            entry.clear()
        for rule, count in now.get(key, {}).items():
            if rules is None or rule in rules:
                entry[rule] = count
        if rules is not None:
            for rule in rules - set(now.get(key, {})):
                entry.pop(rule, None)
    return new


def prune(table: Table, found: list[tuple[str, Finding]], checked: set[str]) -> Table:
    """Returns the table with each count of a checked file lowered to the errors that remain."""
    now = counts(found)
    new = {key: dict(entry) for key, entry in table.items()}
    for key in checked & set(new):
        for rule in list(new[key]):
            new[key][rule] = min(new[key][rule], now.get(key, {}).get(rule, 0))
    return new


def apply(
    found: list[tuple[str, Finding]], table: Table, checked: set[str]
) -> tuple[list[tuple[str, Finding]], list[tuple[str, str, int, int]]]:
    """Returns the findings less the recorded errors, and each stale entry of a checked file.
    A file and a rule with no more errors than the table records lose those errors.
    With more errors than the table records, all of them stay, as ESLint does.
    A stale entry records more errors than remain: the path, the rule, the recorded number and the number now."""
    now = counts(found)
    kept = [
        (path, f)
        for path, f in found
        if not (f.severity == "error" and now[path][f.rule] <= table.get(path, {}).get(f.rule, 0))
    ]
    stale = [
        (key, rule, count, now.get(key, {}).get(rule, 0))
        for key in sorted(checked & set(table))
        for rule, count in sorted(table[key].items())
        if count > now.get(key, {}).get(rule, 0)
    ]
    return kept, stale
