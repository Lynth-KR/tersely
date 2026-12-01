#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run Vale against positive and negative test cases for every Tersely rule."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = Path(__file__).resolve().parent / "cases.json"
STYLE_DIR = ROOT / "vale" / "Tersely"


def find_vale() -> str:
    env_vale = os.environ.get("VALE_BIN")
    if env_vale:
        return env_vale
    which_vale = shutil.which("vale")
    if which_vale:
        return which_vale
    cached = Path.home() / ".cache" / "tersely" / "vale" / "3.29.0" / "vale"
    if cached.is_file():
        return str(cached)
    raise FileNotFoundError("vale binary not found; set VALE_BIN or run `tersely vale sync`")


def run_vale(vale_bin: str, target_dir: Path) -> dict[str, list[dict]]:
    proc = subprocess.run(
        [vale_bin, "--config", str(ROOT / ".vale.ini"), "--output=JSON", str(target_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"vale failed ({proc.returncode}): {proc.stderr}")
    if not proc.stdout.strip():
        return {}
    return json.loads(proc.stdout)


def main() -> int:
    vale_bin = find_vale()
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
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        file_map: dict[Path, tuple[str, str, int, str]] = {}

        for rule, group in cases.items():
            for kind in ("positive", "negative"):
                for idx, text in enumerate(group[kind]):
                    f = tmp_dir / f"{rule}_{kind}_{idx}.md"
                    f.write_text(text + "\n", encoding="utf-8")
                    file_map[f.resolve()] = (rule, kind, idx, text)

        results = run_vale(vale_bin, tmp_dir)
        alerts_by_file = {Path(k).resolve(): v for k, v in results.items()}

        for path, (rule, kind, idx, text) in sorted(file_map.items()):
            expected_check = f"Tersely.{rule}"
            alerts = alerts_by_file.get(path, [])
            matched = [a for a in alerts if a.get("Check") == expected_check]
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
