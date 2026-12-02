#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run `tersely-vale` against positive and negative test cases for every Tersely rule."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tersely.cli import find_vale  # noqa: E402 # The path above makes the source of Tersely importable.
from tersely.comments.prose import run_vale  # noqa: E402 # The path above makes the source of Tersely importable.

CASES_PATH = Path(__file__).resolve().parent / "cases.json"
STYLE_DIR = ROOT / "vale" / "Tersely"


def main() -> int:
    vale_bin = find_vale()
    if vale_bin is None:
        print("error: tersely-vale not found: run `python3 scripts/build-vale.py`", file=sys.stderr)
        return 2
    cases: dict[str, dict[str, list[str]]] = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    rule_files = {p.stem for p in STYLE_DIR.glob("*.yml")}
    missing_cases = sorted(rule_files - cases.keys())
    unknown_cases = sorted(cases.keys() - rule_files)
    if missing_cases:
        print(f"ERROR: rules without test cases: {missing_cases}", file=sys.stderr)
        return 1
    if unknown_cases:
        print(f"ERROR: test cases for missing rules: {unknown_cases}", file=sys.stderr)
        return 1

    failures: list[str] = []
    found = [
        (rule, kind, idx, text)
        for rule, group in cases.items()
        for kind in ("positive", "negative")
        for idx, text in enumerate(group[kind])
    ]
    read = run_vale(vale_bin, STYLE_DIR.parent, [text + "\n" for _, _, _, text in found])
    for (rule, kind, idx, text), doc in zip(found, read, strict=True):
        matched = [a for a in doc["alerts"] if a.get("Check") == f"Tersely.{rule}"]
        if kind == "positive" and not matched:
            failures.append(f"MISS [{rule} positive #{idx}]: {text!r}")
        elif kind == "negative" and matched:
            msgs = [a.get("Message", "") for a in matched]
            failures.append(f"FALSE HIT [{rule} negative #{idx}]: {text!r} -> {msgs}")

    if failures:
        for f in failures:
            print(f, file=sys.stderr)
        print(f"\nFAILED: {len(failures)} check(s) failed.", file=sys.stderr)
        return 1

    total = sum(len(g["positive"]) + len(g["negative"]) for g in cases.values())
    print(f"OK: {len(cases)} rules, {total} test cases passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
