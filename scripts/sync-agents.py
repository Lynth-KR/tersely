#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Sync vendor-neutral AI sources in ai/ to platform adapters configured in scripts/agents.toml.

The sync also deletes each file under the generated folders that no source produces, and --check reports it.
It also writes the version of tersely into `.claude-plugin/plugin.json`, and keeps every other byte of that file."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
cli = importlib.import_module("tersely.cli")

AI_DIR = ROOT / "ai"
CONFIG_PATH = ROOT / "scripts" / "agents.toml"
PLUGIN_PATH = ROOT / ".claude-plugin" / "plugin.json"
DEFAULT_TARGETS = list(cli.PLATFORMS)


def load_config() -> tuple[list[str], dict[str, str], dict[str, str]]:
    if not CONFIG_PATH.is_file():
        return DEFAULT_TARGETS, dict(cli.DEFAULT_REVIEWER_MODELS), dict(cli.DEFAULT_REASONING_EFFORT)
    data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    agents_cfg = data.get("agents", {})
    targets = list(agents_cfg.get("targets", DEFAULT_TARGETS))
    unknown = [t for t in targets if t not in cli.PLATFORMS]
    if unknown:
        raise SystemExit(f"error: unknown target in scripts/agents.toml: {', '.join(unknown)}")
    reviewer = {**cli.DEFAULT_REVIEWER_MODELS, **agents_cfg.get("reviewer", {})}
    effort = {**cli.DEFAULT_REASONING_EFFORT, **agents_cfg.get("reasoning_effort", {})}
    return targets, reviewer, effort


def plugin_manifest(text: str, version: str) -> str:
    """Return the manifest text with the value of its `version` field set to `version`."""
    pattern = re.compile(r'("version"\s*:\s*)"[^"]*"')
    if not pattern.search(text):
        raise SystemExit(f"error: {PLUGIN_PATH.relative_to(ROOT)} has no version field")
    return pattern.sub(lambda m: f"{m.group(1)}{json.dumps(version)}", text, count=1)


def expected_files() -> dict[Path, str]:
    targets, reviewer, effort = load_config()
    outputs: dict[Path, str] = {}
    skills_dir = AI_DIR / "skills"
    if skills_dir.is_dir():
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            skill_name = skill_md.parent.name
            template = skill_md.read_text(encoding="utf-8")
            for platform in targets:
                dest = ROOT / cli.skill_dest(platform, skill_name)
                outputs[dest] = cli.render_skill(template, platform, reviewer[platform])

    agents_dir = AI_DIR / "agents"
    if agents_dir.is_dir():
        for agent_md in sorted(agents_dir.glob("*.md")):
            template = agent_md.read_text(encoding="utf-8")
            for platform in targets:
                dest = ROOT / cli.agent_dest(platform, agent_md.stem)
                outputs[dest] = cli.render_agent(template, platform, reviewer[platform], effort.get(platform))

    if "claude" in targets:
        hooks = {"hooks": {"Stop": [cli.stop_hook_entry(cli.pkg_version())]}}
        outputs[ROOT / "hooks" / "hooks.json"] = json.dumps(hooks, indent=2) + "\n"

    if PLUGIN_PATH.is_file():
        outputs[PLUGIN_PATH] = plugin_manifest(PLUGIN_PATH.read_text(encoding="utf-8"), cli.pkg_version())

    return outputs


GENERATED_ROOTS = [
    ROOT / ".claude" / "skills",
    ROOT / ".claude" / "agents",
    ROOT / ".agents" / "skills",
    ROOT / ".agents" / "agents",
    ROOT / ".codex" / "agents",
    ROOT / "hooks",
]


def unexpected_files(expected: set[Path]) -> list[Path]:
    """List each file under a generated root that expected_files() does not name."""
    return sorted(
        p for root in GENERATED_ROOTS if root.is_dir() for p in root.rglob("*") if p.is_file() and p not in expected
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Exit non-zero if adapters are out of sync.")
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
        print(f"OK: {len(outputs)} adapter files in sync.")
        return 0

    print(f"Synced {len(outputs)} adapter files ({len(stale)} updated, {len(extra)} removed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
