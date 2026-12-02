#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate `.claude/skills` and `.claude/agents` from the sources in `ai/`, with their includes.

The sync also deletes each file under the generated folders that no source produces, and --check reports it.
It also writes the version of tersely and the list of agents into `.claude-plugin/plugin.json`, and keeps every other
byte of that file."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
cli = importlib.import_module("tersely.cli")

AI_DIR = ROOT / "ai"
PLUGIN_PATH = ROOT / ".claude-plugin" / "plugin.json"
GENERATED_ROOTS = [ROOT / ".claude" / "skills", ROOT / ".claude" / "agents"]


def plugin_manifest(text: str, version: str, agents: list[str]) -> str:
    """Returns the manifest text with its `version` set to `version` and its `agents` set to `agents`."""
    fields = {
        "version": (re.compile(r'("version"\s*:\s*)"[^"]*"'), json.dumps(version)),
        "agents": (re.compile(r'("agents"\s*:\s*)\[[^\]]*\]'), json.dumps(agents)),
    }
    for name, (pattern, value) in fields.items():
        if not pattern.search(text):
            raise SystemExit(f"error: {PLUGIN_PATH.relative_to(ROOT)} has no {name} field")
        text = pattern.sub(lambda m, value=value: f"{m.group(1)}{value}", text, count=1)
    return text


def expected_files() -> dict[Path, str]:
    shared = AI_DIR / "shared"
    outputs: dict[Path, str] = {}
    for skill_md in cli.skill_sources(AI_DIR):
        outputs[ROOT / cli.skill_dest(skill_md.parent.name)] = cli.expand_includes(
            skill_md.read_text(encoding="utf-8"), shared
        )
    agents = cli.agent_sources(AI_DIR)
    for agent_md in agents:
        outputs[ROOT / cli.agent_dest(agent_md.stem)] = cli.expand_includes(
            agent_md.read_text(encoding="utf-8"), shared
        )
    if PLUGIN_PATH.is_file():
        listed = [f"./{cli.agent_dest(agent_md.stem).as_posix()}" for agent_md in agents]
        outputs[PLUGIN_PATH] = plugin_manifest(PLUGIN_PATH.read_text(encoding="utf-8"), cli.pkg_version(), listed)
    return outputs


def unexpected_files(expected: set[Path]) -> list[Path]:
    """List each file under a generated root that `expected_files()` does not name."""
    return sorted(
        p for root in GENERATED_ROOTS if root.is_dir() for p in root.rglob("*") if p.is_file() and p not in expected
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Exit non-zero if the generated files are out of sync.")
    args = parser.parse_args()

    outputs = expected_files()
    stale: list[Path] = []
    for path, content in sorted(outputs.items()):
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current != content:
            stale.append(path)
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")

    extra = unexpected_files(set(outputs))
    if not args.check:
        for path in extra:
            path.unlink()
    if args.check:
        if stale or extra:
            for p in stale:
                print(f"OUT OF SYNC: {p.relative_to(ROOT)}", file=sys.stderr)
            for p in extra:
                print(f"UNEXPECTED: {p.relative_to(ROOT)}", file=sys.stderr)
            return 1
        print(f"OK: {len(outputs)} generated files in sync.")
        return 0

    print(f"Synced {len(outputs)} generated files ({len(stale)} updated, {len(extra)} removed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
