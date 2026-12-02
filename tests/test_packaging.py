# SPDX-License-Identifier: MIT
"""The generated agent files, the plugin manifest and the layout of the repository."""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from tersely import cli
from tersely import config as tersely_config
from tersely.comments import extract, rules, suppress
from tersely.output import FORMATS
from tests.helpers import (
    ROOT,
    load_sync_agents,
    run_cli,
)


class SyncAgentsTests(unittest.TestCase):
    def test_unexpected_files_listed_only_under_generated_roots(self) -> None:
        module = load_sync_agents()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            keep = base / ".claude/skills/a/SKILL.md"
            stale = base / ".claude/skills/old/SKILL.md"
            other = base / ".claude/settings.json"
            for path in (keep, stale, other):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")
            with mock.patch.object(module, "GENERATED_ROOTS", [base / ".claude/skills"]):
                self.assertEqual(module.unexpected_files({keep}), [stale])


class PluginManifestTests(unittest.TestCase):
    TEXT = (
        '{\n  "name": "tersely",\n  "version": "0.0.0",\n  "description": "A \\"version\\": \\"x\\".",\n'
        '  "agents": ["./a.md"]\n}\n'
    )

    def test_sync_writes_only_the_version_and_the_agents(self) -> None:
        module = load_sync_agents()
        written = module.plugin_manifest(self.TEXT, "1.2.3", ["./a.md", "./b.md"])
        expected = self.TEXT.replace('"version": "0.0.0"', '"version": "1.2.3"').replace(
            '["./a.md"]', '["./a.md", "./b.md"]'
        )
        self.assertEqual(written, expected)
        self.assertEqual(list(json.loads(written)), list(json.loads(self.TEXT)))

    def test_sync_check_fails_when_the_version_differs(self) -> None:
        module = load_sync_agents()
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / ".claude-plugin" / "plugin.json"
            plugin.parent.mkdir()
            plugin.write_text(self.TEXT, encoding="utf-8")
            with (
                mock.patch.object(module, "PLUGIN_PATH", plugin),
                mock.patch.object(module, "ROOT", Path(tmp)),
                mock.patch.object(module, "GENERATED_ROOTS", []),
                mock.patch.object(sys, "argv", ["sync-agents.py", "--check"]),
                mock.patch.object(sys, "stderr", io.StringIO()) as stderr,
            ):
                self.assertEqual(module.main(), 1)
                agents = [f"./.claude/agents/{agent.stem}.md" for agent in cli.agent_sources(ROOT / "ai")]
                self.assertEqual(
                    module.expected_files()[plugin], module.plugin_manifest(self.TEXT, cli.pkg_version(), agents)
                )
            self.assertIn("OUT OF SYNC: .claude-plugin/plugin.json", stderr.getvalue())

    def test_unexpected_agent_is_flagged(self) -> None:
        module = load_sync_agents()
        self.assertIn(ROOT / ".claude/agents", module.GENERATED_ROOTS)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            keep = base / ".claude/agents/comment-editor.md"
            stale = base / ".claude/agents/stray.md"
            for path in (keep, stale):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")
            roots = [base / g.relative_to(ROOT) for g in module.GENERATED_ROOTS]
            with mock.patch.object(module, "GENERATED_ROOTS", roots):
                self.assertEqual(module.unexpected_files({keep}), [stale])


class DocumentationTests(unittest.TestCase):
    """The README and `docs/` name each feature that a user can reach, so a new feature cannot miss it."""

    documents = "\n".join(
        path.read_text(encoding="utf-8") for path in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
    )

    def test_the_documents_name_each_option_of_each_command(self) -> None:
        for command in (["check"], ["rules"], ["init"], ["check-msg"]):
            proc = run_cli(".", *command, "--help")
            options = set(re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", proc.stdout)) - {"--help"}
            for option in sorted(options):
                with self.subTest(command=command, option=option):
                    self.assertIn(f"`{option}", self.documents)

    def test_the_documents_name_each_key_rule_directive_and_format(self) -> None:
        names = [
            *(f"`{key}`" for key in tersely_config.CONFIG_KEYS),
            *(f"`{rule}`" for rule in {**rules.RULES, **rules.VALE_RULES}),
            *(f"`--format {form}`" for form in FORMATS if form != "text"),
        ]
        for name in names:
            with self.subTest(name=name):
                self.assertIn(name, self.documents)
        for kind in suppress.DIRECTIVE_KINDS:
            with self.subTest(directive=kind):
                self.assertRegex(self.documents, rf"`{re.escape(kind)}(\[|`)")

    def test_the_documents_name_each_kind_of_file_that_tersely_reads(self) -> None:
        page = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
        table = page[page.index("## Files that Tersely reads") : page.index("## Settings")]
        patterns = {p for found, _ in [*extract.SYNTAXES, *extract.TS_LANGUAGES] for p in found} | {"*.py"}
        for pattern in sorted(patterns):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern.removeprefix("*/").removeprefix("*"), table)


class RepositoryLayoutTests(unittest.TestCase):
    def test_plugin_manifest_lists_existing_agent_files(self) -> None:
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["skills"], "./.claude/skills")
        self.assertTrue(manifest["agents"])
        for entry in manifest["agents"]:
            self.assertTrue(entry.startswith("./"), entry)
            self.assertTrue(entry.endswith(".md"), entry)
            self.assertTrue((ROOT / entry).is_file(), entry)

    def test_marketplace_lists_the_plugin_of_this_repository(self) -> None:
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(market["owner"]["name"], "Lynth-KR")
        self.assertEqual(len(market["plugins"]), 1)
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], manifest["name"])
        self.assertEqual(entry["source"], "./")
        # plugin.json holds the version, and sync-agents.py writes it there, so the entry must not hold a second one.
        self.assertNotIn("version", entry)

    def test_plugin_manifest_carries_pyproject_version(self) -> None:
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], version)

    def test_plugin_manifest_lists_each_agent(self) -> None:
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        names = [f"./.claude/agents/{agent.stem}.md" for agent in cli.agent_sources(ROOT / "ai")]
        self.assertEqual(manifest["agents"], names)


if __name__ == "__main__":
    unittest.main()
