# SPDX-License-Identifier: MIT
"""The `check` command: file selection, configuration, exit status and output."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tersely import cli
from tersely.comments import rules
from tests.helpers import (
    BOTH,
    PASSIVE,
    PHRASAL,
    parsed,
    run_check,
    run_cli,
)


class LintCommentsCommandTests(unittest.TestCase):
    def test_outside_git_repository_without_a_path_checks_the_current_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}
            proc = run_check(tmp, env_extra=ceiling)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr.strip(), "note: no file to check")
            (Path(tmp) / "bad.py").write_text("# This should trigger.\nx = 1\n", encoding="utf-8")
            proc = run_check(tmp, env_extra=ceiling)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("bad.py:1:8: error: [Modals]", proc.stdout)

    def test_pyproject_tool_not_a_table_is_an_error(self) -> None:
        for text in ('tool = "x"\n', '[tool]\ntersely = "x"\n'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                self.make_repo(tmp, text)
                proc = run_check(tmp)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("must be a table", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_a_path_without_a_file_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            (Path(tmp) / "notes.md").write_text("# Notes\n", encoding="utf-8")
            subprocess.run(["git", "-C", tmp, "add", "notes.md"], check=True)
            proc = run_check(tmp, "missing.py")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(proc.stderr.strip(), "error: missing.py does not exist")
            proc = run_check(tmp, "notes.md")
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_a_folder_yields_files_with_a_space_or_a_quote_in_the_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@e",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@e",
            }
            subprocess.run(["git", "init", "-q", tmp], check=True)
            names = ["a b.py", 'a"b.py']
            for name in names:
                (Path(tmp) / name).write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            subprocess.run(["git", "-C", tmp, "commit", "-qm", "init"], check=True, env={**os.environ, **env})
            for name in names:
                (Path(tmp) / name).write_text("x = 1\n# This should trigger.\n", encoding="utf-8")
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            for name in names:
                self.assertIn(f"{name}:2:", proc.stdout)

    def make_repo(self, tmp: str, pyproject: str | None) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        (Path(tmp) / "bad.py").write_text("# This should trigger.\nx = 1\n", encoding="utf-8")
        if pyproject is not None:
            (Path(tmp) / "pyproject.toml").write_text(pyproject, encoding="utf-8")

    def test_pyproject_exclude_skips_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            self.assertEqual(run_check(tmp).returncode, 1)
            (Path(tmp) / "pyproject.toml").write_text('[tool.tersely]\nexclude = ["bad.py"]\n', encoding="utf-8")
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_cli_exclude_and_pyproject_exclude_add_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely]\nexclude = ["other.py"]\n')
            (Path(tmp) / "other.py").write_text("# This should trigger.\n", encoding="utf-8")
            self.assertEqual(run_check(tmp).returncode, 1)
            self.assertEqual(run_check(tmp, "--exclude", "bad.py").returncode, 0)

    def test_pyproject_without_table_adds_no_excludes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[project]\nname = "x"\n')
            self.assertEqual(run_check(tmp).returncode, 1)

    def test_pyproject_exclude_with_bad_value_is_an_error(self) -> None:
        for value in ('"bad.py"', "[1, 2]"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                self.make_repo(tmp, f"[tool.tersely]\nexclude = {value}\n")
                proc = run_check(tmp)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("exclude", proc.stderr)
                self.assertIn("list of strings", proc.stderr)

    def write_repo_files(self, tmp: str, files: dict[str, str]) -> None:
        self.make_repo(tmp, None)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")

    def test_the_output_carries_rule_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('bad.py:1:8: error: [Modals] the modal verb "should"', proc.stdout)

    def test_a_directive_suppresses_the_finding_of_its_line(self) -> None:
        text = "# tersely: ignore[Modals] the sample quotes a style guide\n# This should trigger.\nx = 1\n"
        text = text.replace("# tersely: ignore[Modals]", "# tersely: ignore-next-line[Modals]")
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {"bad.py": text})
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")

    def test_per_file_ignores_apply_to_the_matching_files_only(self) -> None:
        config = '[per-file-ignores]\n"bad.py" = ["Modals"]\n"sub/*" = ["Modals", "Semicolon"]\n'
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": config, "other.py": "# This should trigger; here.\n"})
            (Path(tmp) / "sub").mkdir()
            (Path(tmp) / "sub" / "c.py").write_text("# This should trigger; here.\n", encoding="utf-8")
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("bad.py", proc.stdout)
            self.assertNotIn("sub/c.py", proc.stdout)
            self.assertIn("other.py:1:8: error: [Modals]", proc.stdout)
            self.assertIn("other.py:1:22: error: [Semicolon]", proc.stdout)

    def test_per_file_ignores_work_in_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely.per-file-ignores]\n"*.py" = ["Modals"]\n')
            self.assertEqual(run_check(tmp).returncode, 0)

    def test_a_tersely_toml_takes_precedence_over_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely]\nexclude = ["bad.py"]\n')
            self.assertEqual(run_check(tmp).returncode, 0)
            (Path(tmp) / ".tersely.toml").write_text("trailers = []\n", encoding="utf-8")
            self.assertEqual(run_check(tmp).returncode, 1)
            (Path(tmp) / ".tersely.toml").write_text('exclude = ["bad.py"]\n', encoding="utf-8")
            (Path(tmp) / "pyproject.toml").write_text("[tool.tersely\n", encoding="utf-8")
            self.assertEqual(run_check(tmp).returncode, 0)

    def test_the_configuration_has_one_loader_for_the_trailers_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / ".tersely.toml").write_text('trailers = ["Jira"]\n', encoding="utf-8")
            (Path(tmp) / "pyproject.toml").write_text('[tool.tersely]\ntrailers = ["Team"]\n', encoding="utf-8")
            old = Path.cwd()
            self.addCleanup(os.chdir, old)
            os.chdir(tmp)
            self.assertEqual(cli.repository_config().trailers, ["Jira"])
            (Path(tmp) / ".tersely.toml").write_text('per-file-ignores = {"*.py" = ["Nope"]}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                cli.repository_config()

    def test_a_bad_configuration_is_an_error(self) -> None:
        cases = {
            "unknown = 1\n": 'unknown key "unknown"',
            "exclude = 1\n": "exclude",
            "trailers = [1]\n": "trailers",
            'per-file-ignores = ["a"]\n': "per-file-ignores",
            'ignore = "Modals"\n': "list of strings",
            "ignore = [1]\n": "list of strings",
            'ignore = ["NoSuchRule"]\n': 'unknown rule "NoSuchRule"',
            'ignore = ["Suppression"]\n': 'unknown rule "Suppression"',
            'per-file-ignores = {"*.py" = "Modals"}\n': "per-file-ignores",
            'per-file-ignores = {"*.py" = ["NoSuchRule"]}\n': 'unknown rule "NoSuchRule"',
            'per-file-ignores = {"*.py" = ["Suppression"]}\n': 'unknown rule "Suppression"',
            'severity = ["Modals"]\n': "table of rule IDs",
            'severity = {NoSuchRule = "warning"}\n': 'unknown rule "NoSuchRule" in',
            'severity = {Suppression = "warning"}\n': 'unknown rule "Suppression"',
            "severity = {Modals = 1}\n": "must be one of suggestion, warning, error",
            'severity = {Modals = "fatal"}\n': "must be one of suggestion, warning, error",
            'min-severity = "fatal"\n': "min-severity",
            'warn = ["Modals"]\n': 'unknown key "warn"',
            'line-length = "120"\n': "line-length",
            "line-length = 0\n": "positive integer",
            "line-length = true\n": "positive integer",
            "line-length = 1.5\n": "positive integer",
        }
        for text, message in cases.items():
            for name, body in ((".tersely.toml", text), ("pyproject.toml", "[tool.tersely]\n" + text)):
                with self.subTest(file=name, text=text), tempfile.TemporaryDirectory() as tmp:
                    self.write_repo_files(tmp, {name: body})
                    proc = run_check(tmp)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertIn(message, proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)

    def test_ignore_turns_a_rule_off_everywhere_and_combines_with_the_other_ways(self) -> None:
        text = (
            "# This should trigger; here.\n"
            "# tersely: ignore-next-line[Semicolon] the sample quotes a style guide\n"
            "# One; two.\n"
        )
        for name, body in (
            (".tersely.toml", 'ignore = ["Modals"]\n'),
            ("pyproject.toml", '[tool.tersely]\nignore = ["Modals"]\n'),
        ):
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                self.write_repo_files(tmp, {name: body, "bad.py": text, "sub.py": "# This should trigger.\n"})
                proc = run_check(tmp)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertNotIn("[Modals]", proc.stdout)
                self.assertIn("bad.py:1:22: error: [Semicolon]", proc.stdout)
                self.assertNotIn("bad.py:3", proc.stdout)
                self.assertNotIn("sub.py", proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            config = 'ignore = ["Modals"]\n[per-file-ignores]\n"bad.py" = ["Semicolon"]\n'
            self.write_repo_files(tmp, {".tersely.toml": config, "bad.py": text})
            self.assertEqual(run_check(tmp).returncode, 0)

    def test_severity_reports_a_rule_as_a_warning_that_does_not_fail(self) -> None:
        for name, body in (
            (".tersely.toml", 'severity = {Modals = "warning"}\n'),
            ("pyproject.toml", '[tool.tersely.severity]\nModals = "warning"\n'),
        ):
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                self.write_repo_files(tmp, {name: body})
                proc = run_check(tmp)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn('bad.py:1:8: warning: [Modals] the modal verb "should"', proc.stdout)
                (Path(tmp) / "bad.py").write_text("# This should trigger; here.\n", encoding="utf-8")
                proc = run_check(tmp)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn("bad.py:1:22: error: [Semicolon]", proc.stdout)
                self.assertIn("bad.py:1:8: warning: [Modals]", proc.stdout)

    def test_ignore_wins_over_severity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": 'ignore = ["Modals"]\nseverity = {Modals = "error"}\n'})
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout + proc.stderr, "")

    def test_line_length_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(
                tmp, {".tersely.toml": "line-length = 30\n", "bad.py": "# One two three four five six seven.\n"}
            )
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("bad.py:1:1: error: [LineLength] a line of 36 columns, more than 30", proc.stdout)

    def test_rules_prints_each_rule_with_its_severity_and_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}
            proc = run_cli(tmp, "rules", env_extra=ceiling)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            lines = proc.stdout.splitlines()
            self.assertEqual([line.split(":", 1)[0] for line in lines], sorted([*rules.RULES, *rules.VALE_RULES]))
            for line in lines:
                rule, severity, description = line.split(": ", 2)
                self.assertEqual(severity, rules.default_severity(rule))
                self.assertTrue(description.strip())

    def test_rules_shows_a_changed_severity_with_its_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": 'severity = {Modals = "warning", Overused = "error"}\n'})
            lines = run_cli(tmp, "rules").stdout.splitlines()
            by_rule = {line.split(":", 1)[0]: line for line in lines}
            self.assertTrue(by_rule["Modals"].startswith("Modals: warning (default error): "), by_rule["Modals"])
            self.assertTrue(by_rule["Overused"].startswith("Overused: error (default suggestion): "))
            self.assertTrue(by_rule["Semicolon"].startswith("Semicolon: error: "), by_rule["Semicolon"])

    def test_rules_names_a_configuration_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": 'severity = {Modals = "fatal"}\n'})
            proc = run_cli(tmp, "rules")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("severity", proc.stderr)


class FileSelectionTests(unittest.TestCase):
    BAD = "# This should trigger.\nx = 1\n"

    def outside(self, tmp: str) -> dict[str, str]:
        return {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}

    def repo(self, tmp: str, files: dict[str, str]) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.files(tmp, files)

    def files(self, tmp: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_a_named_file_is_checked_even_if_git_ignores_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {".gitignore": "build/\n", "build/c.py": self.BAD})
            self.assertEqual(run_check(tmp).returncode, 0)
            proc = run_check(tmp, "build/c.py")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("build/c.py:1:8: error: [Modals]", proc.stdout)

    def test_a_named_file_outside_the_repository_is_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            self.repo(tmp, {})
            self.files(other, {"d.py": self.BAD})
            proc = run_check(tmp, str(Path(other) / "d.py"))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("error: [Modals]", proc.stdout)

    def test_outside_git_named_files_and_folders_are_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = self.outside(tmp)
            self.files(tmp, {"e.py": self.BAD, "src/f.py": self.BAD, ".hidden/g.py": self.BAD, "ok.py": "x = 1\n"})
            proc = run_check(tmp, "e.py", env_extra=ceiling)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual([line.split(":")[0] for line in proc.stdout.splitlines()], ["e.py"])
            proc = run_check(tmp, ".", env_extra=ceiling)
            self.assertEqual(sorted({line.split(":")[0] for line in proc.stdout.splitlines()}), ["e.py", "src/f.py"])
            proc = run_check(tmp, "src", env_extra=ceiling)
            self.assertEqual([line.split(":")[0] for line in proc.stdout.splitlines()], ["src/f.py"])

    def test_no_path_means_the_current_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": self.BAD, "sub/b.py": self.BAD})
            proc = run_check(str(Path(tmp) / "sub"))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual([line.split(":")[0] for line in proc.stdout.splitlines()], ["b.py"])

    def test_output_paths_are_relative_to_the_current_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": self.BAD, "sub/b.py": self.BAD})
            proc = run_check(str(Path(tmp) / "sub"), "../a.py", "b.py")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(sorted(line.split(":")[0] for line in proc.stdout.splitlines()), ["../a.py", "b.py"])

    def test_a_named_file_that_exclude_names_is_skipped_with_a_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {".tersely.toml": 'exclude = ["sub/*"]\n', "sub/b.py": self.BAD, "c.py": self.BAD})
            note = "note: the configuration excludes sub/b.py, so it is not checked"
            proc = run_check(tmp, "sub/b.py")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr.splitlines(), [note, "note: no file to check"])
            proc = run_check(tmp, "--exclude", "c.py", "c.py")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("note: the configuration excludes c.py, so it is not checked", proc.stderr)

    def test_a_named_file_of_an_unread_kind_is_skipped_with_a_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"notes.txt": "should\n"})
            proc = run_check(tmp, "notes.txt")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(
                proc.stderr.splitlines(),
                [
                    "note: Tersely does not read notes.txt: it is not Markdown and has no comments that Tersely knows",
                    "note: no file to check",
                ],
            )

    def test_no_warn_ignored_skips_the_notes_of_named_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"notes.txt": "should\n", "b.py": "x = 1\n"})
            proc = run_check(tmp, "--no-warn-ignored", "--exclude", "b.py", "notes.txt", "b.py")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr, "")

    def test_no_file_left_is_a_note_and_exit_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"notes.txt": "x\n"})
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(proc.stderr.strip(), "note: no file to check")

    def test_a_missing_path_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": self.BAD})
            proc = run_check(tmp, "a.py", "missing.py")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(proc.stderr.strip(), "error: missing.py does not exist")

    def test_standard_input_is_checked_as_the_named_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {})
            proc = run_check(tmp, "-", "--stdin-filename", "pkg/x.py", stdin=self.BAD)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertTrue(proc.stdout.startswith("pkg/x.py:1:8: error: [Modals]"), proc.stdout)
            proc = run_check(tmp, "-", "--stdin-filename", "x.py", stdin="x = 1\n")
            self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_standard_input_misuse_is_a_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {})
            cases = (
                (("-",), "error: reading standard input needs --stdin-filename"),
                (("--stdin-filename", "x.py"), None),
            )
            for argv, message in cases:
                with self.subTest(argv=argv):
                    proc = run_check(tmp, *argv, stdin=self.BAD)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertEqual(proc.stdout, "")
                    self.assertTrue(proc.stderr.startswith("error: "), proc.stderr)
                    if message:
                        self.assertEqual(proc.stderr.strip(), message)

    def test_standard_input_follows_the_configuration_of_its_name(self) -> None:
        cases = (
            ('ignore = ["Modals"]\n', "x.py", True),
            ('[per-file-ignores]\n"*.py" = ["Modals"]\n', "x.py", True),
            ('[per-file-ignores]\n"*.py" = ["Modals"]\n', "x.rs", False),
            ('exclude = ["gen/*"]\n', "gen/x.py", True),
            ('exclude = ["gen/*"]\n', "src/x.py", False),
        )
        for config, name, silent in cases:
            with self.subTest(config=config, name=name), tempfile.TemporaryDirectory() as tmp:
                self.repo(tmp, {".tersely.toml": config})
                text = self.BAD if name.endswith(".py") else self.BAD.replace("# ", "// ", 1)
                proc = run_check(tmp, "-", "--stdin-filename", name, stdin=text)
                self.assertEqual(proc.returncode, 0 if silent else 1, proc.stderr)
                self.assertEqual(proc.stdout == "", silent, proc.stdout)

    @unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
    def test_standard_input_works_for_a_markdown_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {})
            proc = run_check(tmp, "-", "--stdin-filename", "docs/a.md", stdin="Do not leave out a step.\n")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertTrue(proc.stdout.startswith("docs/a.md:1:"), proc.stdout)
            self.assertIn("[PhrasalVerbs]", proc.stdout)

    def test_markdown_from_standard_input_with_crlf_has_the_places_of_the_same_file_on_disk(self) -> None:
        text = "Read the file.\r\n\r\nRead the file. Parse it.\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.md": text})
            on_disk = run_check(tmp, "a.md")
            given = run_check(tmp, "-", "--stdin-filename", "a.md", stdin=text)
            self.assertEqual(given.stdout, on_disk.stdout)
            self.assertIn("a.md:3:16:", given.stdout)

    def test_the_configuration_applies_from_the_git_root_in_a_subfolder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {".tersely.toml": 'ignore = ["Modals"]\n', "sub/b.py": self.BAD})
            proc = run_check(str(Path(tmp) / "sub"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")

    def test_outside_git_the_nearest_pyproject_applies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = self.outside(tmp)
            self.files(
                tmp,
                {
                    "pyproject.toml": '[tool.tersely]\nignore = ["Modals"]\n',
                    "sub/deeper/b.py": self.BAD,
                },
            )
            deeper = str(Path(tmp) / "sub" / "deeper")
            proc = run_check(deeper, env_extra=ceiling)
            self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)
            self.files(tmp, {"sub/.tersely.toml": "line-length = 100\n"})
            proc = run_check(deeper, env_extra=ceiling)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("error: [Modals]", proc.stdout)

    def test_outside_git_rules_shows_the_severity_of_the_nearest_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.files(tmp, {"pyproject.toml": '[tool.tersely.severity]\nModals = "warning"\n', "sub/deeper/x.py": ""})
            proc = run_cli(str(Path(tmp) / "sub" / "deeper"), "rules", env_extra=self.outside(tmp))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            by_rule = {line.split(":", 1)[0]: line for line in proc.stdout.splitlines()}
            self.assertTrue(by_rule["Modals"].startswith("Modals: warning (default error): "), by_rule["Modals"])

    @unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
    def test_outside_git_check_msg_follows_the_nearest_pyproject(self) -> None:
        text = "feat: add x\n\nDo not leave out a step.\n"
        cases = (
            ('[tool.tersely.severity]\nPhrasalVerbs = "warning"\n', 0, ["warning"]),
            ('[tool.tersely]\nignore = ["PhrasalVerbs"]\n', 0, []),
            ("", 1, ["error"]),
        )
        for config, code, levels in cases:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                self.files(tmp, {"pyproject.toml": config, "sub/msg.txt": text})
                proc = run_cli(str(Path(tmp) / "sub"), "check-msg", "msg.txt", env_extra=self.outside(tmp))
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertEqual([item[3] for item in parsed(proc.stdout)], levels)


@unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
class OneSpecTests(unittest.TestCase):
    """A comment and a Markdown file follow one spec for output, severity, scope and suppression."""

    def repo(self, tmp: str, files: dict[str, str]) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")

    def check(self, *argv: str, files: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, BOTH if files is None else files)
            return run_check(tmp, *argv)

    def by_path(self, proc: subprocess.CompletedProcess[str], path: str) -> list[tuple[int, int, str, str, str]]:
        return [item[1:] for item in parsed(proc.stdout) if item[0] == path]

    def test_the_same_rule_has_the_same_output_in_a_comment_and_in_markdown(self) -> None:
        proc = self.check()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        for path in ("a.py", "a.md"):
            with self.subTest(path=path):
                found = self.by_path(proc, path)
                self.assertEqual(
                    [item[2:] for item in found],
                    [("error", "PhrasalVerbs", PHRASAL), ("warning", "PassiveVoice", PASSIVE)],
                )
                self.assertEqual([item[0] for item in found], [1, 2 if path == "a.py" else 3])
        comment, markdown = (self.by_path(proc, path)[0] for path in ("a.py", "a.md"))
        # The comment marker `# ` moves the match two columns to the right.
        self.assertEqual(comment[1], markdown[1] + 2)

    def test_severity_sets_the_same_level_in_a_comment_and_in_markdown(self) -> None:
        config = {".tersely.toml": 'severity = {PhrasalVerbs = "warning", PassiveVoice = "error"}\n'}
        proc = self.check(files={**BOTH, **config})
        self.assertEqual(proc.returncode, 1, proc.stderr)
        for path in ("a.py", "a.md"):
            with self.subTest(path=path):
                self.assertEqual(
                    [(item[2], item[3]) for item in self.by_path(proc, path)],
                    [("warning", "PhrasalVerbs"), ("error", "PassiveVoice")],
                )
        proc = self.check(
            files={
                **BOTH,
                ".tersely.toml": 'severity = {PhrasalVerbs = "warning"}\n[per-file-ignores]\n"*" = ["PassiveVoice"]\n',
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual({item[3] for item in parsed(proc.stdout)}, {"warning"})

    def test_ignore_and_per_file_ignores_act_the_same_on_a_comment_and_on_markdown(self) -> None:
        cases = (
            ('ignore = ["PhrasalVerbs"]\n', {"a.py": ["PassiveVoice"], "a.md": ["PassiveVoice"]}),
            (
                '[per-file-ignores]\n"*.md" = ["PhrasalVerbs"]\n',
                {"a.py": ["PhrasalVerbs", "PassiveVoice"], "a.md": ["PassiveVoice"]},
            ),
            ('[per-file-ignores]\n"a.*" = ["PhrasalVerbs", "PassiveVoice"]\n', {"a.py": [], "a.md": []}),
            ('exclude = ["*.md"]\n', {"a.py": ["PhrasalVerbs", "PassiveVoice"], "a.md": []}),
        )
        for config, expected in cases:
            with self.subTest(config=config):
                proc = self.check(files={**BOTH, ".tersely.toml": config})
                for path, rules_shown in expected.items():
                    self.assertEqual([item[3] for item in self.by_path(proc, path)], rules_shown)

    def test_exclude_of_the_command_line_skips_a_comment_file_and_a_markdown_file(self) -> None:
        proc = self.check("--exclude", "a.*")
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def code_names(self, files: dict[str, str]) -> list[tuple[str, int, str]]:
        proc = self.check("--min-severity", "suggestion", files=files)
        return [(item[0], item[1], item[3]) for item in parsed(proc.stdout) if item[4] == "CodeName"]

    def test_a_name_of_code_outside_backticks_is_a_suggestion_in_a_comment_and_in_markdown(self) -> None:
        files = {
            "a.py": "x = 1\n# Call ordered_neighbour first, not `ordered_row`.\n",
            "a.md": "Call ordered_neighbour first, not `ordered_row`.\n",
        }
        self.assertEqual(self.code_names(files), [("a.md", 1, "suggestion"), ("a.py", 2, "suggestion")])

    def code_name_matches(self, files: dict[str, str]) -> list[tuple[str, str]]:
        proc = self.check("--min-severity", "suggestion", files=files)
        return [(item[0], item[5].split("'")[1]) for item in parsed(proc.stdout) if item[4] == "CodeName"]

    def test_a_name_of_code_takes_the_paths_and_the_brackets_that_follow_it(self) -> None:
        names = ["index_set::set_builder", "cPeriod{two}", "getValues(IloNumArray, IloNumVarArray)", "primaryKey()"]
        text = "".join(f"Use {name} here.\n" for name in names)
        comments = "x = 1\n" + "".join(f"# Use {name} here.\n" for name in names)
        found = self.code_name_matches({"a.py": comments, "a.md": text})
        self.assertEqual(found, [("a.md", name) for name in names] + [("a.py", name) for name in names])

    def test_vale_reads_the_angle_brackets_of_a_generic_as_html(self) -> None:
        # Vale drops `<std::string>` as an HTML tag, so the name of code ends before it.
        source = (
            "int x = 1;\n// Wrap std::optional<std::string> and sumExpr<C> here.\n"
            "// Map std::map<int, std::vector<int>> now.\n"
        )
        found = self.code_name_matches({"a.cpp": source})
        self.assertEqual(
            found,
            [("a.cpp", "std::optional"), ("a.cpp", "sumExpr"), ("a.cpp", "std::map"), ("a.cpp", "std::vector")],
        )

    def test_the_name_that_opens_a_go_doc_comment_is_no_name_of_code(self) -> None:
        source = (
            "package a\n\n// isMask tells whether a token is a mask.\nfunc isMask() bool { return true }\n\n"
            "// A TerselyDoc is a document.\ntype TerselyDoc struct{}\n\n// Call isMask first.\nvar x = 1\n"
        )
        self.assertEqual(self.code_name_matches({"a.go": source}), [("a.go", "isMask")])

    def test_vale_skips_a_label_that_a_tool_writes_after_code(self) -> None:
        source = "namespace dreamor_case {\nint x = 1;\n}  // namespace dreamor_case\n#endif  // DREAMOR_CASE_x\n"
        self.assertEqual(self.code_name_matches({"a.cpp": source}), [])

    def test_token_ignores_adds_a_name_to_the_exceptions_of_code_name(self) -> None:
        files = {"a.py": "x = 1\n# Call MyLib first.\n", "a.md": "Call MyLib first.\n"}
        self.assertEqual(len(self.code_names(files)), 2)
        files[".tersely.toml"] = r"token-ignores = ['\bMyLib\b']" + "\n"
        self.assertEqual(self.code_names(files), [])

    def test_a_get_passive_is_a_passive_voice_in_a_comment_and_in_markdown(self) -> None:
        files = {"a.py": "x = 1\n# The test gets run twice.\n", "a.md": "The test gets run twice.\n"}
        found = [(item[0], item[4]) for item in parsed(self.check(files=files).stdout)]
        self.assertEqual(found, [("a.md", "PassiveVoice"), ("a.py", "PassiveVoice")])
        files[".tersely.toml"] = 'ignore = ["PassiveVoice"]\n'
        self.assertEqual(parsed(self.check(files=files).stdout), [])

    def test_the_terms_of_the_project_act_the_same_in_a_comment_and_in_markdown(self) -> None:
        files = {
            ".tersely.toml": '[terms]\nrow = ["record", "entry"]\n',
            "a.py": "x = 1\n# Each record is a recording of an `entry`.\n",
            "a.md": "Each Record is a recording of an `entry`.\n",
        }
        found = [(item[0], item[3], item[4], item[5]) for item in parsed(self.check(files=files).stdout)]
        message = "Use the term of the project, 'row', in place of"
        self.assertEqual(
            [(path, level, rule, text.startswith(message)) for path, level, rule, text in found],
            [("a.md", "warning", "Terms", True), ("a.py", "warning", "Terms", True)],
        )
        files[".tersely.toml"] = 'ignore = ["Terms"]\n[terms]\nrow = ["record", "entry"]\n'
        self.assertEqual(parsed(self.check(files=files).stdout), [])

    def test_select_ignore_and_the_directives_act_the_same_in_a_comment_and_in_markdown(self) -> None:
        reason = "the sample quotes a phrase"
        files = {
            "a.py": f"x = 1\n# tersely: ignore-file[PhrasalVerbs] {reason}\n# Do not leave out a step.\n# Go; now.\n",
            "a.md": f"<!-- tersely: ignore-file[PhrasalVerbs] {reason} -->\n\nDo not leave out a step.\n",
            "b.py": f"x = 1\n# tersely: ignore-next-line[Modals] {reason}\n# Do it now.\n",
            "b.md": f"<!-- tersely: ignore-next-line[Modals] {reason} -->\nDo it now.\n",
        }

        def rules_of(*argv: str) -> list[tuple[str, str]]:
            return [(item[0], item[4]) for item in parsed(self.check(*argv, files=files).stdout)]

        self.assertEqual(
            rules_of(),
            [("a.py", "Semicolon"), ("b.md", "UnusedSuppression"), ("b.py", "UnusedSuppression")],
        )
        self.assertEqual(rules_of("--select", "PhrasalVerbs"), [])
        turned_off = [("b.md", "UnusedSuppression"), ("b.py", "UnusedSuppression")]
        self.assertEqual(rules_of("--select", "PhrasalVerbs,UnusedSuppression"), turned_off)
        ignoring = rules_of("--ignore-directives")
        self.assertIn(("a.md", "PhrasalVerbs"), ignoring)
        self.assertIn(("a.py", "PhrasalVerbs"), ignoring)
        self.assertNotIn(("b.py", "UnusedSuppression"), ignoring)
        self.assertEqual(rules_of("--ignore", "Semicolon,UnusedSuppression"), [])
        self.assertEqual(run_check(".", "--select", "NoSuchRule").returncode, 2)

    def test_a_directive_in_a_fenced_code_block_of_markdown_is_code(self) -> None:
        text = "Text.\n\n```markdown\n<!-- tersely: ignore-next-line[Modals] -->\nYou should restart.\n```\n"
        self.assertEqual(parsed(self.check("--min-severity", "suggestion", files={"a.md": text}).stdout), [])

    def test_a_directive_acts_the_same_in_a_comment_and_in_markdown(self) -> None:
        reason = "the sample quotes a phrase"
        py = (
            f"# tersely: ignore-next-line[PhrasalVerbs] {reason}\n# Do not leave out a step.\n"
            f"# tersely: off[PhrasalVerbs] {reason}\n# Do not leave out a step.\n# tersely: on\n"
            "# Do not leave out a step.\n"
        )
        md = (
            f"<!-- tersely: ignore-next-line[PhrasalVerbs] {reason} -->\nDo not leave out a step.\n\n"
            f"<!-- tersely: off[PhrasalVerbs] {reason} -->\n\nDo not leave out a step.\n\n<!-- tersely: on -->\n\n"
            "Do not leave out a step.\n"
        )
        proc = self.check(files={"a.py": py, "a.md": md})
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual([(item[0], item[1]) for item in parsed(proc.stdout)], [("a.md", 10), ("a.py", 6)])

    def test_an_invalid_directive_is_a_suppression_error_in_a_comment_and_in_markdown(self) -> None:
        files = {"a.py": "# tersely: ignore[PhrasalVerbs]\n", "a.md": "<!-- tersely: ignore[PhrasalVerbs] -->\n"}
        proc = self.check(files=files)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(
            [(item[0], item[1], item[3], item[4]) for item in parsed(proc.stdout)],
            [("a.md", 1, "error", "Suppression"), ("a.py", 1, "error", "Suppression")],
        )

    def test_block_ignores_and_token_ignores_act_on_a_markdown_file_too(self) -> None:
        files = {
            "a.md": "Keep this.\n\nDo not leave out the license text.\n\nDo not leave out a step.\n",
            ".tersely.toml": "block-ignores = ['Do not leave out the license text\\.']\n",
        }
        proc = self.check(files=files)
        self.assertEqual([item[0] for item in self.by_path(proc, "a.md")], [5])
        files[".tersely.toml"] = "token-ignores = ['leave out']\n"
        self.assertEqual(self.check(files=files).stdout, "")

    def test_a_label_of_the_project_acts_the_same_in_a_comment_and_in_markdown(self) -> None:
        # A paragraph label is no phrase before a colon, and the text after a line label is no prose.
        prose = ["cause: The set has no such column.", "Guide: guide/model.md", "", "Cause: not a label"]
        files = {
            "a.md": "\n".join(prose) + "\n",
            "a.py": "".join(f"# {line}\n".replace("# \n", "\n") for line in prose) + "x = 1\n",
            ".tersely.toml": 'paragraph-tags = ["cause:"]\nline-tags = ["Guide:"]\n',
        }
        proc = self.check("--min-severity", "suggestion", files=files)
        for path in ("a.md", "a.py"):
            with self.subTest(path=path):
                found = [(item[0], item[3]) for item in self.by_path(proc, path)]
                self.assertEqual(found, [(4, "Fragment"), (4, "Sentence")])

    def test_the_structural_checks_do_not_run_on_markdown(self) -> None:
        text = "# A heading\n\n" + " ".join(["ab"] * 40) + " Ok.\n\n=====\n\n    fn main() {\n"
        proc = self.check(files={"a.md": text, "a.py": "# " + " ".join(["ab"] * 70) + "\n"})
        rules_by_path = {(item[0], item[4]) for item in parsed(proc.stdout)}
        self.assertIn(("a.py", "LineLength"), rules_by_path)
        self.assertFalse(
            {"LineLength", "Banner", "CommentedOutCode", "LineBreak"}
            & {rule for path, rule in rules_by_path if path == "a.md"}
        )

    def test_min_severity_hides_lower_findings_but_an_error_still_fails(self) -> None:
        proc = self.check("--min-severity", "error")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual({item[3:5] for item in parsed(proc.stdout)}, {("error", "PhrasalVerbs")})
        proc = self.check("--min-severity", "warning")
        self.assertEqual({item[3] for item in parsed(proc.stdout)}, {"error", "warning"})
        proc = self.check("--min-severity", "suggestion")
        self.assertEqual({item[3] for item in parsed(proc.stdout)}, {"error", "warning", "suggestion"})
        proc = self.check(files={**BOTH, ".tersely.toml": 'min-severity = "error"\n'})
        self.assertEqual({item[3] for item in parsed(proc.stdout)}, {"error"})

    def test_findings_below_the_threshold_make_exit_zero(self) -> None:
        files = {"a.py": "# The file is read by the loader.\n", "a.md": "The file is read by the loader.\n"}
        for argv, shown in (((), {"warning"}), (("--min-severity", "error"), set())):
            with self.subTest(argv=argv):
                proc = self.check(*argv, files=files)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual({item[3] for item in parsed(proc.stdout)}, shown)

    def test_a_suggestion_shows_only_with_the_suggestion_threshold_and_severity_can_raise_it(self) -> None:
        files = {"a.py": "# This is robust.\n", "a.md": "This is robust.\n"}
        self.assertEqual(self.check(files=files).stdout, "")
        proc = self.check("--min-severity", "suggestion", files=files)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([item[3:5] for item in parsed(proc.stdout)], [("suggestion", "Overused")] * 2)
        for level, status in (("warning", 0), ("error", 1)):
            with self.subTest(level=level):
                proc = self.check(files={**files, ".tersely.toml": f'severity = {{Overused = "{level}"}}\n'})
                self.assertEqual(proc.returncode, status, proc.stderr)
                self.assertEqual([item[3:5] for item in parsed(proc.stdout)], [(level, "Overused")] * 2)

    def test_the_json_format_lists_a_comment_finding_and_a_markdown_finding(self) -> None:
        files = {"a.py": "# Do not leave out a step.\n", "a.md": "Do not leave out a step.\n"}
        proc = self.check("--format", "json", files=files)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            [
                {
                    "path": "a.md",
                    "line": 1,
                    "column": 8,
                    "severity": "error",
                    "rule": "PhrasalVerbs",
                    "message": PHRASAL,
                },
                {
                    "path": "a.py",
                    "line": 1,
                    "column": 10,
                    "severity": "error",
                    "rule": "PhrasalVerbs",
                    "message": PHRASAL,
                },
            ],
        )
        clean = self.check("--format", "json", files={"a.py": "x = 1\n", "a.md": "Fine.\n"})
        self.assertEqual((clean.returncode, json.loads(clean.stdout)), (0, []))

    def test_the_github_format_has_a_command_for_each_finding(self) -> None:
        files = {"a.py": "# Do not leave out a step.\n", "a.md": "The file is read by the loader.\n"}
        proc = self.check("--format", "github", files=files)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(
            proc.stdout.splitlines(),
            [
                f"::warning file=a.md,line=1,col=10,title=tersely PassiveVoice::{PASSIVE}",
                f"::error file=a.py,line=1,col=10,title=tersely PhrasalVerbs::{PHRASAL}",
            ],
        )
        suggestion = self.check(
            "--format", "github", "--min-severity", "suggestion", files={"a.md": "This is robust.\n"}
        )
        self.assertTrue(suggestion.stdout.startswith("::notice file=a.md,line=1,col=9,"), suggestion.stdout)


class SurfaceTests(unittest.TestCase):
    """The options of the command line and the keys of the configuration that ruff and ESLint also have."""

    def run_in(self, files: dict[str, str], *argv: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            for name, text in files.items():
                (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            proc = run_check(tmp, *argv)
            out = Path(tmp) / "out.txt"
            if out.is_file():
                proc.stdout += out.read_text(encoding="utf-8")
            return proc

    def test_config_reads_the_named_file_and_isolated_reads_none(self) -> None:
        files = {
            ".tersely.toml": 'ignore = ["Semicolon"]\n',
            "other.toml": 'ignore = ["Modals"]\n',
            "a.py": "x = 1\n# This may be one; two.\n",
        }

        def rules_of(*argv: str) -> list[str]:
            return [item[4] for item in parsed(self.run_in(files, *argv).stdout)]

        self.assertEqual(rules_of(), ["Modals"])
        self.assertEqual(rules_of("--config", "other.toml"), ["Semicolon"])
        self.assertEqual(sorted(rules_of("--isolated")), ["Modals", "Semicolon"])
        self.assertEqual(self.run_in(files, "--config", "none.toml").returncode, 2)

    def test_show_settings_and_show_files_check_nothing(self) -> None:
        files = {
            ".tersely.toml": 'ignore = ["Semicolon"]\n',
            "a.py": "x = 1\n# This may be one; two.\n",
            "b.md": "Text.\n",
        }
        shown = json.loads(self.run_in(files, "--show-settings", "--ignore", "Modals").stdout)
        self.assertEqual((shown["file"].endswith(".tersely.toml"), shown["ignore"]), (True, ["Semicolon", "Modals"]))
        proc = self.run_in(files, "--show-files")
        self.assertEqual((proc.returncode, proc.stdout), (0, ".tersely.toml\na.py\nb.md\n"))

    def test_extensions_read_a_file_as_another_kind(self) -> None:
        files = {
            ".tersely.toml": 'extensions = { inc = "cpp", mdx = "md" }\n',
            "a.inc": "/* A block. */\nint x;\n",
            "b.mdx": "You should go.\n",
        }
        found = [(item[0], item[4]) for item in parsed(self.run_in(files).stdout)]
        self.assertEqual(found, [("a.inc", "CppLineComment"), ("b.mdx", "Modals")])
        self.assertEqual(self.run_in({**files, ".tersely.toml": 'extensions = { inc = "c++" }\n'}).returncode, 2)

    def test_required_version_stops_another_version(self) -> None:
        version = cli.pkg_version()
        files = {"a.py": "x = 1\n"}
        self.assertEqual(self.run_in({**files, ".tersely.toml": f'required-version = "=={version}"\n'}).returncode, 0)
        proc = self.run_in({**files, ".tersely.toml": 'required-version = ">=99"\n'})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("asks for Tersely >=99", proc.stderr)
        self.assertEqual(self.run_in({**files, ".tersely.toml": 'required-version = "~=1"\n'}).returncode, 2)

    def test_statistics_count_the_findings_of_each_rule(self) -> None:
        files = {"a.py": "x = 1\n# One; two.\n# Three; four.\n# This may be.\n"}
        self.assertEqual(
            self.run_in(files, "--statistics").stdout, "     2  error       Semicolon\n     1  error       Modals\n"
        )
        counted = json.loads(self.run_in(files, "--statistics", "--format", "json").stdout)
        self.assertEqual(counted[0], {"rule": "Semicolon", "severity": "error", "count": 2})

    def test_output_file_takes_the_output(self) -> None:
        proc = self.run_in({"a.py": "x = 1\n# One; two.\n"}, "--output-file", "out.txt")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("[Semicolon]", proc.stdout)

    def test_max_warnings_and_exit_zero_set_the_exit_status(self) -> None:
        files = {"a.py": "x = 1\n# The file is read by the loader.\n"}
        self.assertEqual(self.run_in(files).returncode, 0)
        self.assertEqual(self.run_in(files, "--max-warnings", "0").returncode, 1)
        self.assertEqual(self.run_in(files, "--max-warnings", "1").returncode, 0)
        self.assertEqual(self.run_in({"a.py": "x = 1\n# One; two.\n"}, "--exit-zero").returncode, 0)

    def test_sarif_names_each_finding_and_its_rule(self) -> None:
        log = json.loads(self.run_in({"a.py": "x = 1\n# One; two.\n"}, "--format", "sarif").stdout)
        run = log["runs"][0]
        self.assertEqual((log["version"], run["tool"]["driver"]["name"]), ("2.1.0", "tersely"))
        self.assertEqual([rule["id"] for rule in run["tool"]["driver"]["rules"]], ["Semicolon"])
        result = run["results"][0]
        self.assertEqual((result["ruleId"], result["level"]), ("Semicolon", "error"))
        location = result["locations"][0]["physicalLocation"]
        self.assertEqual((location["artifactLocation"]["uri"], location["region"]["startLine"]), ("a.py", 2))


class FixTests(unittest.TestCase):
    """The fixes of --fix, --unsafe-fixes and --fix-dry-run."""

    def fixed(
        self, files: dict[str, str], *argv: str, stdin: str = ""
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        """Runs `check` with the options on a new repository, and returns the run and the files after it."""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            for name, text in files.items():
                Path(tmp, name).write_bytes(text.encode("utf-8"))
            proc = run_check(tmp, *argv, stdin=stdin)
            return proc, {name: Path(tmp, name).read_bytes().decode("utf-8") for name in files}

    def test_fix_reflows_comments_and_docstrings_and_reports_what_remains(self) -> None:
        files = {
            "a.py": (
                "def f():\n"
                '    """The cache holds\n'
                '    one entry. It is small."""\n'
                "    return 1\n"
                "\n"
                "\n"
                "# - An item\n"
                "# that continues. This may be.\n"
            )
        }
        proc, after = self.fixed(files, "--fix")
        self.assertEqual(
            after["a.py"],
            "def f():\n"
            '    """The cache holds one entry.\n'
            '    It is small."""\n'
            "    return 1\n"
            "\n"
            "\n"
            "# - An item that continues.\n"
            "#   This may be.\n",
        )
        self.assertEqual([item[4] for item in parsed(proc.stdout)], ["Modals"])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("--fix changed 1 file", proc.stderr)
        again, _ = self.fixed(after, "--fix")
        self.assertIn("--fix changed 0 files", again.stderr)

    def test_fix_leaves_a_run_with_a_tag_or_a_directive(self) -> None:
        files = {
            "a.cpp": "int a;\n/// @param x the value that the call\n/// reads.\nint f(int x);\n",
            "b.py": "x = 1  # noqa: E501 the line\ny = 2\n# NOLINTNEXTLINE(rule): the macro\n# is needed.\n",
        }
        _, after = self.fixed(files, "--fix")
        self.assertEqual(after, files)

    def test_fix_dry_run_shows_a_diff_and_changes_nothing(self) -> None:
        files = {"a.py": "x = 1\n# The cache holds\n# one entry.\n"}
        proc, after = self.fixed(files, "--fix-dry-run")
        self.assertEqual(after, files)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("-# The cache holds\n-# one entry.\n+# The cache holds one entry.\n", proc.stdout)
        self.assertEqual(
            self.fixed({"a.py": "x = 1\n# The cache holds one entry.\n"}, "--fix-dry-run")[0].returncode, 0
        )

    def test_unsafe_fixes_put_the_terms_in_a_comment_and_in_markdown(self) -> None:
        files = {
            ".tersely.toml": '[terms]\nrow = ["record"]\n',
            "a.py": "x = 1\n# Each record holds one value.\n",
            "a.md": "Record each value in a record.\n",
        }
        _, safe = self.fixed(files, "--fix")
        self.assertEqual(safe, files)
        proc, after = self.fixed(files, "--fix", "--unsafe-fixes")
        self.assertEqual(after["a.py"], "x = 1\n# Each row holds one value.\n")
        self.assertEqual(after["a.md"], "Row each value in a row.\n")
        self.assertEqual(parsed(proc.stdout), [])

    def test_fix_starts_each_sentence_of_markdown_on_a_line_of_its_own_and_wraps_nothing(self) -> None:
        long = "Then a sentence that runs past the width of a line of code" + " and on" * 12 + "."
        before = [
            f"Read the file. {long}",
            "",
            "- Read the file. **Parse** it.",
            "10. Read the file. Parse it.",
            "",
            "> Read the file. Parse it.",
            "> - Read the file. Parse it.",
            "",
            "Read the file. - this dash stays.",
        ]
        after = [
            "Read the file.",
            long,
            "",
            "- Read the file.",
            "  **Parse** it.",
            "10. Read the file.",
            "    Parse it.",
            "",
            "> Read the file.",
            "> Parse it.",
            "> - Read the file.",
            ">   Parse it.",
            "",
            "Read the file. - this dash stays.",
        ]
        files = {"a.md": "\r\n".join(before) + "\r\n"}
        proc, fixed = self.fixed(files, "--fix")
        self.assertEqual(fixed["a.md"], "\r\n".join(after) + "\r\n")
        remaining = [(item[1], item[4]) for item in parsed(proc.stdout)]
        self.assertEqual(remaining, [(2, "SentenceLength"), (len(after), "OneSentencePerLine")])

    def test_fix_keeps_the_line_endings_of_a_file(self) -> None:
        _, after = self.fixed({"a.py": "x = 1\r\n# The cache holds\r\n# one entry.\r\n"}, "--fix")
        self.assertEqual(after["a.py"], "x = 1\r\n# The cache holds one entry.\r\n")

    def test_fix_of_standard_input_writes_the_text_to_standard_output(self) -> None:
        text = "x = 1\n# The cache holds\n# one entry. This may be.\n"
        proc, _ = self.fixed({}, "--fix", "--stdin-filename", "a.py", "-", stdin=text)
        self.assertEqual(proc.stdout, "x = 1\n# The cache holds one entry.\n# This may be.\n")
        self.assertIn("[Modals]", proc.stderr)

    def test_the_options_of_a_fix_need_each_other(self) -> None:
        self.assertEqual(self.fixed({"a.py": "x = 1\n"}, "--unsafe-fixes")[0].returncode, 2)


class NestedConfigTests(unittest.TestCase):
    """A configuration in a folder applies to the files under it, as in ruff."""

    def run_in(self, files: dict[str, str], *argv: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            for name, text in files.items():
                Path(tmp, name).parent.mkdir(parents=True, exist_ok=True)
                Path(tmp, name).write_text(text, encoding="utf-8")
            return run_check(tmp, *argv)

    def rules_by_path(self, files: dict[str, str], *argv: str) -> list[tuple[str, str]]:
        return [(item[0], item[4]) for item in parsed(self.run_in(files, *argv).stdout)]

    def test_the_nearest_configuration_applies_and_stands_alone(self) -> None:
        files = {
            ".tersely.toml": 'ignore = ["Semicolon"]\n',
            "a.py": "x = 1\n# One; it may be.\n",
            "sub/.tersely.toml": 'ignore = ["Modals"]\n',
            "sub/b.py": "x = 1\n# One; it may be.\n",
            "sub/deep/c.py": "x = 1\n# One; it may be.\n",
        }
        found = self.rules_by_path(files)
        self.assertEqual(found, [("a.py", "Modals"), ("sub/b.py", "Semicolon"), ("sub/deep/c.py", "Semicolon")])

    def test_extend_takes_the_settings_of_another_file(self) -> None:
        files = {
            ".tersely.toml": 'ignore = ["Semicolon"]\nline-length = 40\n',
            "sub/.tersely.toml": 'extend = "../.tersely.toml"\nline-length = 120\n',
            "sub/b.py": "x = 1\n# One; it may be, and the line is longer than forty columns.\n",
        }
        self.assertEqual(self.rules_by_path(files), [("sub/b.py", "Modals")])

    def test_a_glob_matches_from_the_folder_of_its_configuration(self) -> None:
        files = {
            "sub/.tersely.toml": 'exclude = ["gen/*"]\n[per-file-ignores]\n"tests/*" = ["Modals"]\n',
            "sub/gen/a.py": "x = 1\n# It may be.\n",
            "sub/tests/b.py": "x = 1\n# It may be.\n",
            "gen/c.py": "x = 1\n# It may be.\n",
        }
        self.assertEqual(self.rules_by_path(files), [("gen/c.py", "Modals")])

    def test_a_pyproject_without_a_table_of_tersely_is_no_configuration(self) -> None:
        files = {
            ".tersely.toml": 'ignore = ["Modals"]\n',
            "sub/pyproject.toml": '[project]\nname = "sub"\n',
            "sub/b.py": "x = 1\n# It may be.\n",
        }
        self.assertEqual(self.rules_by_path(files), [])

    def test_config_and_isolated_apply_one_configuration_to_every_file(self) -> None:
        files = {
            "sub/.tersely.toml": 'ignore = ["Modals"]\n',
            "sub/b.py": "x = 1\n# It may be.\n",
        }
        self.assertEqual(self.rules_by_path(files), [])
        self.assertEqual(self.rules_by_path(files, "--isolated"), [("sub/b.py", "Modals")])
        shown = json.loads(self.run_in(files, "--show-settings", "sub/b.py").stdout)
        self.assertEqual((shown["file"].endswith("sub/.tersely.toml"), shown["ignore"]), (True, ["Modals"]))

    def test_a_wrong_nested_configuration_stops_the_check(self) -> None:
        files = {"sub/.tersely.toml": 'ignore = ["NoSuchRule"]\n', "sub/b.py": "x = 1\n"}
        proc = self.run_in(files)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("NoSuchRule", proc.stderr)


class SuppressionsFileTests(unittest.TestCase):
    """The suppressions file, as the bulk suppressions of ESLint."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def check(self, *argv: str) -> subprocess.CompletedProcess[str]:
        return run_check(str(self.root), *argv)

    def table(self) -> dict[str, object]:
        return json.loads((self.root / "tersely-suppressions.json").read_text(encoding="utf-8"))

    def test_suppress_all_records_the_errors_and_hides_them(self) -> None:
        self.write("a.py", "x = 1\n# One; two.\n# Three; four. It may be.\n# The file is read by the loader.\n")
        recorded = self.check("--suppress-all")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        recorded_rules = {"Modals": {"count": 1}, "OneSentencePerLine": {"count": 1}, "Semicolon": {"count": 2}}
        self.assertEqual(self.table(), {"a.py": recorded_rules})
        self.assertEqual([item[4] for item in parsed(recorded.stdout)], ["PassiveVoice"])
        again = self.check()
        self.assertEqual((again.returncode, [item[4] for item in parsed(again.stdout)]), (0, ["PassiveVoice"]))

    def test_more_errors_than_recorded_show_all_of_them(self) -> None:
        self.write("a.py", "x = 1\n# One; two.\n")
        self.check("--suppress-all")
        self.write("a.py", "x = 1\n# One; two.\n# Three; four.\n")
        proc = self.check()
        self.assertEqual((proc.returncode, [item[1] for item in parsed(proc.stdout)]), (1, [2, 3]))

    def test_fewer_errors_than_recorded_stop_the_check_until_a_prune(self) -> None:
        self.write("a.py", "x = 1\n# One; two.\n# Three; four.\n")
        self.check("--suppress-all")
        self.write("a.py", "x = 1\n# One; two.\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 2)
        self.assertIn("records 2 Semicolon, and 1 remain", proc.stderr)
        self.assertEqual(self.check("--pass-on-unpruned-suppressions").returncode, 0)
        self.assertEqual(self.check("--prune-suppressions").returncode, 0)
        self.assertEqual(self.table(), {"a.py": {"Semicolon": {"count": 1}}})
        self.assertEqual(self.check().returncode, 0)

    def test_suppress_rule_records_only_its_rules(self) -> None:
        self.write("a.py", "x = 1\n# One; it may be.\n")
        proc = self.check("--suppress-rule", "Semicolon")
        self.assertEqual(self.table(), {"a.py": {"Semicolon": {"count": 1}}})
        self.assertEqual([item[4] for item in parsed(proc.stdout)], ["Modals"])

    def test_the_location_and_a_wrong_file(self) -> None:
        self.write("a.py", "x = 1\n# One; two.\n")
        self.check("--suppress-all", "--suppressions-location", "other.json")
        self.assertTrue((self.root / "other.json").is_file())
        self.assertEqual(self.check("--suppressions-location", "other.json").returncode, 0)
        self.write("tersely-suppressions.json", '{"a.py": {"Semicolon": 1}}')
        self.assertEqual(self.check().returncode, 2)

    def test_a_new_error_of_a_recorded_rule_shows_every_error_of_the_rule(self) -> None:
        self.write("a.py", "x = 1\n# One; two.\n")
        self.check("--suppress-all")
        self.write("a.py", "x = 1\n# One; two.\n# The line is new.\n")
        proc = self.check()
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        self.write("a.py", "x = 1\n# One; two.\n# The line; new.\n")
        proc = self.check()
        self.assertEqual([item[1] for item in parsed(proc.stdout)], [2, 3])


if __name__ == "__main__":
    unittest.main()


# The rules about the form of a comment in code, which do not apply to Markdown.
COMMENT_RULES = frozenset(
    {"LineLength", "LineBreak", "Banner", "CommentedOutCode", "CppLineComment", "ExceptionReason", "Suppression"}
)
# The rules that judge a sentence, which do not apply to a table cell or a heading.
SENTENCE_RULES = frozenset({"Sentence", "Fragment", "SentenceLength", "OneSentencePerLine", "LineBreak"})
# Words that break many rules if a rule reads them as prose.
BAIT = "colour; it should set up row_count"


class ProseInvariantTests(unittest.TestCase):
    """Tersely decides once which text of a comment is prose, and every rule follows that decision.
    The same prose gets the same findings of the prose rules in a comment of any language and in Markdown."""

    maxDiff = None

    def findings(self, files: dict[str, str]) -> list[tuple[str, int, int, str, str, str]]:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            for name, text in files.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            proc = run_check(tmp, "--min-severity", "suggestion", *files)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        return parsed(proc.stdout)

    def test_no_rule_reads_the_text_that_is_not_prose(self) -> None:
        # Each line that ends with a marker holds no prose, and the marker names the rules that can report it.
        none = "@none"
        cases = {
            "a.cpp": [
                ("int x = 1;", None),
                (f"// vim: set ts=4 {BAIT}", none),
                (f"// cspell:ignore {BAIT}", none),
                ("int y = 1;  // NOLINT(colour-should)", {"ExceptionReason"}),
                ("namespace colour_should {", None),
                ("}  // namespace colour_should", none),
                ("#if defined(COLOUR_SHOULD_H)", None),
                ("#endif  // COLOUR_SHOULD_H", none),
                ("int z = call(/*colour_should=*/1);", none),
                ("/* row_count should */ call();", none),
                (f"// ===== {BAIT} =====", {"Banner"}),
                ("// int w = colour_should(row_count);", {"CommentedOutCode"}),
                ("/// Reads the rows.", None),
                ("///", None),
                ("/// @see colour_should", none),
                ("/// @param row_count The number of rows.", none),
                ("///", None),
                ("/// ```", none),
                (f"/// {BAIT} é", none),
                ("/// ```", none),
                ("int g = 1;", None),
                ("// Call it like this:", None),
                (f"//     {BAIT}(x) é", none),
                ("int h = 1;", None),
                ("// The checks that are off:", None),
                (f"//   modernize-colour   {BAIT}", none),
                (f"//   misc-should        {BAIT}", none),
                ("int i = 1;", None),
            ],
            "a.go": [
                ("package a", None),
                (f"//go:generate {BAIT}", none),
                ("var x = 1", None),
            ],
            "a.py": [
                ("x = 1  # type: ignore[colour]", {"ExceptionReason"}),
                (f"# fmt: on {BAIT}", none),
            ],
        }
        files = {name: "\n".join(line for line, _ in rows) + "\n" for name, rows in cases.items()}
        found = self.findings(files)
        for name, rows in cases.items():
            for number, (line, allowed) in enumerate(rows, 1):
                if allowed is None:
                    continue
                rules_here = {item[4] for item in found if item[0] == name and item[1] == number}
                with self.subTest(file=name, line=line):
                    self.assertLessEqual(rules_here, set() if allowed == none else allowed)

    def test_a_table_and_a_heading_get_no_rule_of_a_sentence(self) -> None:
        text = (
            "int x = 1;\n/// Reads the rows.\n///\n/// # Colour of rows\n///\n"
            "/// | Name | Use |\n/// |---|---|\n/// | colour | should |\nint y;\n"
        )
        md = "Reads the rows.\n\n# Colour of rows\n\n| Name | Use |\n|---|---|\n| colour | should |\n"
        for name, text_of in (("a.cpp", text), ("a.md", md)):
            found = self.findings({name: text_of})
            with self.subTest(file=name):
                self.assertEqual({item[4] for item in found} & SENTENCE_RULES, set())
                self.assertIn("British", {item[4] for item in found})

    def sentences(self) -> list[str]:
        texts = []
        for name in ("cases.json", "word_cases.json"):
            cases = json.loads((Path(__file__).parent / name).read_text(encoding="utf-8"))
            texts += [text for case in cases.values() for kind in ("positive", "negative") for text in case[kind]]
        texts += [
            "the count",
            "No message: the runner reports it.",
            "One is here. Two is here.",
            "The café is open.",
            "The name `café` has an accent.",
        ]
        return [text for text in texts if "\n" not in text]

    def test_the_same_prose_gets_the_same_findings_in_every_kind_of_comment_and_in_markdown(self) -> None:
        texts = self.sentences()
        lead = "The cases follow."
        forms = {
            "a.md": ("", "", "", "\n"),
            "a.py": ("x = 1\n", "# ", "#", ""),
            "a.sh": ("x=1\n", "# ", "#", ""),
            "a.cpp": ("int x = 1;\n", "// ", "//", ""),
            "a.go": ("package a\n", "// ", "//", ""),
            "a.rs": ("fn f() {}\n", "/// ", "///", "fn g() {}\n"),
            "A.java": ("class A {}\n/**\n", " * ", " *", " */\nclass B {}\n"),
        }
        files: dict[str, str] = {}
        firsts: dict[str, int] = {}
        for name, (head, prefix, blank, tail) in forms.items():
            body = [prefix + lead, blank.rstrip()]
            for text in texts:
                body += [prefix + text, blank.rstrip()]
            files[name] = head + "\n".join(body) + "\n" + tail
            firsts[name] = head.count("\n") + 3
        found = self.findings(files)

        def shape(name: str) -> set[tuple[int, str, int]]:
            prefix = len(forms[name][1])
            return {
                ((line - firsts[name]) // 2, rule, column - prefix)
                for path, line, column, _, rule, _ in found
                if path == name and rule not in COMMENT_RULES and line >= firsts[name]
            }

        reference = shape("a.md")
        for name in forms:
            if name == "a.md":
                continue
            with self.subTest(file=name):
                got = shape(name)
                missing = sorted((texts[index], rule) for index, rule, _ in reference - got)
                extra = sorted((texts[index], rule) for index, rule, _ in got - reference)
                self.assertEqual((missing, extra), ([], []))


def committed_repo(tmp: str, files: dict[str, str]) -> Path:
    """Makes a git repository in `tmp` whose one commit holds the files."""
    root = Path(tmp)
    subprocess.run(["git", "init", "-q", tmp], check=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp, check=True)
    identity = ["-c", "user.name=t", "-c", "user.email=t@e"]
    subprocess.run(["git", *identity, "commit", "-q", "-m", "base"], cwd=tmp, check=True)
    return root


class CommentsOnlyTests(unittest.TestCase):
    PY = (
        '"""The module."""\n\n# Why the limit is 3.\nLIMIT = 3  # The server drops one request.\n\n\n'
        'def f():\n    """Return 1."""\n    return 1\n'
    )
    C = "/* The header. */\nint x = 1; // A label.\n/* A block\n * of two lines. */\nint y = 2;\n"

    def test_a_change_of_comments_passes(self) -> None:
        edited = {
            "a.py": (
                '"""The module, again."""\n\nLIMIT = 3  # The server drops the first request.\n\n\n'
                "def f():\n    return 1\n"
            ),
            "a.c": "int x = 1; // Another label.\n/* One line. */\nint y = 2;\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = committed_repo(tmp, {"a.py": self.PY, "a.c": self.C})
            for name, text in edited.items():
                (root / name).write_text(text, encoding="utf-8")
            proc = run_check(tmp, "--comments-only")
            self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)

    def test_a_change_of_code_is_reported_at_its_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = committed_repo(tmp, {"a.py": self.PY, "a.c": self.C})
            (root / "a.py").write_text(self.PY.replace("LIMIT = 3", "LIMIT = 4"), encoding="utf-8")
            (root / "a.c").write_text(self.C.replace("int y = 2;", "int y = 2; // Now 2."), encoding="utf-8")
            proc = run_check(tmp, "--comments-only")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(proc.stdout, "a.py:4: the change edits code, not only comments\n")

    def test_tokens_find_code_on_a_line_that_also_holds_a_comment(self) -> None:
        cases = {
            ("a.c", "/* A note. */ int x = 1;\n", "/* Another note. */ int x = 1;\n"): [],
            ("a.c", "/* A note. */ int x = 1;\n", "/* A note. */ int x = 2;\n"): [1],
            ("a.py", 'def f(): """Doc."""\n', 'def f(): """Another doc."""\n'): [],
            ("a.py", 'def f(): """Doc."""\n', 'def g(): """Doc."""\n'): [1],
            ("a.py", 'def f():\n    "A" "B"\n    return 1\n', "def f():\n    return 1\n"): [],
            ("a.py", "if x:\n    y = 1\nz = 2\n", "if x:\n    y = 1\n    z = 2\n"): [3, 4],
            ("a.toml", "# A note.\nkey = 1\n", "# Another note.\nkey = 1\n"): [],
            ("a.toml", "# A note.\nkey = 1\n", "# A note.\nkey = 2\n"): [2],
        }
        for (name, old, new), expected in cases.items():
            with self.subTest(name=name, new=new), tempfile.TemporaryDirectory() as tmp:
                root = committed_repo(tmp, {name: old})
                (root / name).write_text(new, encoding="utf-8")
                proc = run_check(tmp, "--comments-only")
                self.assertEqual([int(line.split(":")[1]) for line in proc.stdout.splitlines()], expected, proc.stderr)

    def test_a_deleted_docstring_that_breaks_python_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = committed_repo(tmp, {"a.py": 'def f():\n    """Doc."""\n'})
            (root / "a.py").write_text("def f():\n", encoding="utf-8")
            proc = run_check(tmp, "--comments-only")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("Python cannot parse the file after the change", proc.stdout)

    def test_a_new_file_and_a_file_without_comments_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = committed_repo(tmp, {"a.py": self.PY, "notes.txt": "a\n", "doc.md": "A text.\n"})
            (root / "notes.txt").write_text("b\n", encoding="utf-8")
            (root / "doc.md").write_text("Another text.\n", encoding="utf-8")
            (root / "b.py").write_text("x = 1\n", encoding="utf-8")
            proc = run_check(tmp, "--comments-only")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(
                [line.split(": ", 1)[0] for line in proc.stdout.splitlines()], ["b.py:1", "doc.md:1", "notes.txt:1"]
            )

    def test_the_path_names_the_repository_and_limits_the_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as elsewhere:
            root = committed_repo(tmp, {"a.py": self.PY, "sub/b.py": "x = 1\n"})
            (root / "sub/b.py").write_text("x = 2\n", encoding="utf-8")
            whole = run_check(elsewhere, "--comments-only", tmp)
            self.assertEqual(
                (whole.returncode, whole.stdout), (1, "sub/b.py:1: the change edits code, not only comments\n")
            )
            part = run_check(elsewhere, "--comments-only", str(root / "a.py"))
            self.assertEqual((part.returncode, part.stdout), (0, ""), part.stderr)

    def test_a_writing_option_and_a_repository_without_a_commit_are_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            committed_repo(tmp, {"a.py": self.PY})
            proc = run_check(tmp, "--comments-only", "--fix")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--comments-only does not go with --fix", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            proc = run_check(tmp, "--comments-only")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("has no commit to compare with", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_check(tmp, "--comments-only")
            self.assertEqual(proc.returncode, 2)
            self.assertIn("is not in a git repository", proc.stderr)
