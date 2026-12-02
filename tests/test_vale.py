# SPDX-License-Identifier: MIT
"""The prose that Tersely gives Vale, and the Vale rules in comments."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tersely import check, cli
from tersely.comments import findings, prose, rules, suppress
from tersely.config import Config
from tests.helpers import (
    APACHE_BLOCK,
    APACHE_HEAD,
    COPYRIGHT_LINE,
    MIT_BLOCK,
    MIT_HEAD,
    ROOT,
    no_vale_env,
    parsed,
    run_check,
)


@unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
class ProseViewTests(unittest.TestCase):
    """Vale reads only prose, and each character of the text that Vale reads keeps its source place."""

    def units_of(self, name: str, text: str, config: Config | None = None) -> list[tuple[str, tuple[int, int]]]:
        source = findings.read_source(name, text, config or Config())
        assert source is not None
        return [(unit.text, unit.place(0)) for unit in findings.source_view(name, source).units]

    def test_a_line_that_a_tool_reads_is_not_prose(self) -> None:
        text = "package a\n\n//go:generate stringer -type=Pill\n// Do the work.\nvar a = 1\n"
        self.assertEqual(self.units_of("a.go", text), [("Do the work.", (4, 4))])

    def test_each_character_keeps_its_source_place(self) -> None:
        text = "x = 1  # Do the work.\ny = 2\n# More text.\n"
        self.assertEqual(self.units_of("a.py", text), [("Do the work.", (1, 10)), ("More text.", (3, 3))])
        source = findings.read_source("a.cpp", "int x;  /* Do\n   * more. */\n", Config())
        assert source is not None
        (unit,) = findings.source_view("a.cpp", source).units
        self.assertEqual((unit.text, unit.place(0), unit.place(3)), ("Do\nmore.", (1, 12), (2, 6)))

        second = "Use the diff of the change, and keep each file and each range of lines of the scope in one list."
        files = {"a.md": f"- **Collect the scope.** {second}\n", "a.py": f"x = 1\n# **Collect it.** {second}\n"}
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
            proc = run_check(tmp, "--select", "OneSentencePerLine,SentenceLength", *files)
        found = [(line.split(":")[0], line.split("[")[1].split("]")[0]) for line in proc.stdout.splitlines()]
        self.assertEqual(found, [("a.md", "OneSentencePerLine"), ("a.py", "OneSentencePerLine")])

    def test_vale_reads_each_block_alone_so_no_pattern_matches_across_blocks(self) -> None:
        # Read as one text, `hand` and `over` join across the blank line, as a phrasal verb.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text("## Take the entity at hand\n\nA loop over the rows reads it.\n")
            proc = run_check(tmp, "a.md")
        self.assertNotIn("PhrasalVerbs", proc.stdout)

    def test_three_backticks_in_a_line_open_a_code_span(self) -> None:
        self.assertEqual(
            self.units_of("a.py", "# The ```cpp block, then the ```text block.\n"),
            [("The " + "*" * 19 + "text block.", (1, 3))],
        )

    def test_a_block_ignore_is_not_prose(self) -> None:
        text = "# Skip this.\n# Keep this.\n"
        self.assertEqual(self.units_of("a.py", text, Config(block_ignores=["Skip this."])), [("Keep this.", (2, 3))])


@unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
class ValeColumnTests(unittest.TestCase):
    def alerts_of(self, name: str, text: str) -> list[rules.Finding]:
        source = findings.read_source(name, text, Config())
        assert source is not None
        return prose.read_prose(check.vale_of(), {name: source.classified.segments})[1][name]

    def test_the_column_of_an_alert_is_the_column_of_the_match_in_the_source(self) -> None:
        text = (
            "# Do not leave out a step.\n"
            "x = 1  # Do not leave out a step.\n"
            "def f():\n"
            '    """Do not leave out a step."""\n'
            "    # A `code` span, then leave out.\n"
            "        # Do not leave out a step.\n"
            "é = 1  # Do not leave out a step.\n"
        )
        lines = text.splitlines()
        alerts = self.alerts_of("a.py", text)
        self.assertEqual([alert.line for alert in alerts], [1, 2, 4, 5, 6, 7])
        for alert in alerts:
            with self.subTest(line=alert.line):
                start = alert.column - 1
                self.assertEqual(lines[alert.line - 1][start : start + len("leave out")], "leave out")


@unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
class ValeCommentTests(unittest.TestCase):
    def repo(self, tmp: str, files: dict[str, str]) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")

    def lint(self, tmp: str, *argv: str, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
        self.repo(tmp, files)
        return run_check(tmp, *argv)

    def test_a_vale_finding_has_the_rule_id_the_path_and_the_line_of_the_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = "x = 1\ny = 2\nz = 3  # Do not leave out a step.\n"
            proc = self.lint(tmp, files={"a.py": text})
            self.assertEqual(proc.returncode, 1, proc.stderr)
            message = "An idiomatic phrasal verb: 'leave out'. Use the one verb that states the action."
            self.assertEqual(proc.stdout.splitlines(), [f"a.py:3:17: error: [PhrasalVerbs] {message}"])

    def test_the_level_warning_is_a_warning_and_a_suggestion_is_not_shown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": "# The file is read by the loader.\n# This is robust.\n"})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                proc.stdout.splitlines(),
                ["a.py:1:12: warning: [PassiveVoice] STE: passive voice. Name the agent and use the active voice."],
            )

    def test_backticks_code_and_license_lines_are_not_checked(self) -> None:
        text = (
            "# SPDX-License-Identifier: MIT\n"
            "# Do not `leave out` a step.\n"
            "# ```\n"
            "# leave out a step\n"
            "# ```\n"
            "x = 1  # noqa: E501 Do not read this.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": text})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")

    def test_vale_reads_the_text_in_double_quotes_as_prose(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": 'x = 1\n# Do not "leave out" a step.\n'})
            self.assertEqual([item[4] for item in parsed(proc.stdout)], ["PhrasalVerbs"])

    def test_a_directive_the_ignore_keys_and_severity_control_a_vale_finding(self) -> None:
        text = "# tersely: ignore-next-line[PhrasalVerbs] the sample quotes a phrase\n# Do not leave out a step.\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.lint(tmp, files={"a.py": text}).returncode, 0)
        bad = "# Do not leave out a step.\n"
        cases = (
            ('ignore = ["PhrasalVerbs"]\n', 0, ""),
            ('[per-file-ignores]\n"a.*" = ["PhrasalVerbs"]\n', 0, ""),
            ('exclude = ["a.py"]\n', 0, ""),
            ('severity = {PhrasalVerbs = "warning"}\n', 0, "a.py:1:10: warning: [PhrasalVerbs]"),
            ('per-file-ignores = {"b.*" = ["PhrasalVerbs"]}\n', 1, "a.py:1:10: error: [PhrasalVerbs]"),
        )
        for config, status, shown in cases:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                proc = self.lint(tmp, files={"a.py": bad, ".tersely.toml": config})
                self.assertEqual(proc.returncode, status, proc.stderr)
                self.assertIn(shown, proc.stdout)
                self.assertEqual(proc.stdout == "", shown == "")

    def test_a_block_ignore_skips_a_license_header_for_the_structural_checks_and_for_vale(self) -> None:
        # The semicolon is a structural finding, and `leave out` is a Vale finding.
        head = "# Permission; you may leave out this notice.\n# The authors; and so on.\nx = 1\n"
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": head})
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("[PhrasalVerbs]", proc.stdout)
            self.assertIn("[Semicolon]", proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(
                tmp, files={"a.py": head, ".tersely.toml": "block-ignores = ['(?s)Permission.*authors.*?\\.']\n"}
            )
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))

    def test_a_license_header_has_findings_without_config_and_none_with_the_block_ignore(self) -> None:
        for name, head, block in (("a.py", MIT_HEAD, MIT_BLOCK), ("a.cpp", APACHE_HEAD, APACHE_BLOCK)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self.lint(tmp, files={name: head}).returncode, 1)
            with self.subTest(name=name, config=True), tempfile.TemporaryDirectory() as tmp:
                config = f"block-ignores = ['{block}']\ntoken-ignores = ['{COPYRIGHT_LINE}']\n"
                proc = self.lint(tmp, files={name: head, ".tersely.toml": config})
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""))

    def test_the_vale_rules_are_known_to_directives_and_the_configuration(self) -> None:
        for rule in rules.VALE_RULES:
            self.assertIsNone(suppress.directive_error(f"tersely: ignore[{rule}] the sample quotes a phrase"))
        self.assertIsNotNone(suppress.directive_error("tersely: ignore[NoSuchRule] the sample quotes a phrase"))
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {".tersely.toml": 'severity = {NoSuchRule = "warning"}\n'})
            self.assertEqual(run_check(tmp).returncode, 2)

    def test_without_vale_check_exits_two_and_names_the_remedy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": "# Do not leave out a step; here.\n"})
            proc = run_check(tmp, env_extra=no_vale_env(tmp))
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertIn("tersely-vale not found", proc.stderr)
            self.assertNotEqual(run_check(tmp, "--no-vale").returncode, 0)


class ValeSetupTests(unittest.TestCase):
    def test_inline_script_metadata_is_not_prose(self) -> None:
        long_value = "x" * 130
        block = (
            "# /// script\n"
            '# requires-python = ">=3.11"\n'
            '# dependencies = ["fonttools", "uharfbuzz"]\n'
            f'# url = "{long_value}"\n'
            "# ///\n"
            "x = 1\n"
        )
        self.assertEqual(findings.file_problems("a.py", block), [])
        unclosed = "# /// script\n# dependencies = [\n#   'a',\n# ]\nx = 1\n"
        self.assertNotEqual(findings.file_problems("a.py", unclosed), [])

    def test_check_leaves_out_the_files_that_exclude_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "docs").mkdir()
            for name in ("README.md", "docs/guide.md", "docs/LICENSE.md", "LICENSE"):
                (root / name).write_text("Text.\n", encoding="utf-8")
            here = Path.cwd()
            os.chdir(root)
            self.addCleanup(os.chdir, here)
            exclude = ["*LICENSE*"]
            self.assertEqual(sorted(check.targets(root, True, [], exclude)), ["README.md", "docs/guide.md"])
            self.assertEqual(sorted(check.targets(root, True, ["docs"], exclude)), ["docs/guide.md"])

    def test_install_rules_keeps_an_equal_copy_and_replaces_a_stale_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source, rules = Path(tmp) / "src", Path(tmp) / "styles" / "Tersely"
            source.mkdir()
            (source / "A.yml").write_text("one\n", encoding="utf-8")
            cli.install_rules(source, rules)
            self.assertEqual((rules / "A.yml").read_text(encoding="utf-8"), "one\n")
            marker = rules / "kept"
            marker.write_text("", encoding="utf-8")
            cli.install_rules(source, rules)
            self.assertTrue(marker.is_file())
            (source / "A.yml").write_text("two\n", encoding="utf-8")
            cli.install_rules(source, rules)
            self.assertEqual((rules / "A.yml").read_text(encoding="utf-8"), "two\n")
            self.assertFalse(marker.exists())
            self.assertEqual(sorted(p.name for p in rules.parent.iterdir()), ["Tersely"])


class ValeRuleNameTests(unittest.TestCase):
    def test_the_vale_rules_are_the_rule_files_less_the_aliases_and_no_rule_has_two_implementations(self) -> None:
        stems = {file.stem for file in (ROOT / "vale" / "Tersely").glob("*.yml")}
        self.assertFalse(stems & set(rules.RULES))
        self.assertLessEqual(set(rules.VALE_ALIASES), stems)
        self.assertLessEqual(set(rules.VALE_ALIASES.values()), set(rules.VALE_RULES))
        files = stems - set(rules.VALE_ALIASES)
        self.assertEqual(set(rules.VALE_RULES), files | {rules.TERMS})
        self.assertEqual(set(rules.VALE_DESCRIPTIONS), set(rules.VALE_RULES))
        self.assertFalse(set(rules.VALE_RULES) & set(rules.RULES))

    def test_directives_and_the_configuration_take_the_names_of_the_vale_rules(self) -> None:
        self.assertEqual(
            rules.SUPPRESSIBLE, [*(rule for rule in rules.RULES if rule != "Suppression"), *rules.VALE_RULES]
        )


if __name__ == "__main__":
    unittest.main()
