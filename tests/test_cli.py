# SPDX-License-Identifier: MIT
"""The `init` and `check-msg` commands, and the other helpers of the CLI."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tersely import cli
from tersely import config as tersely_config
from tests.helpers import (
    ROOT,
    init_args,
    no_vale_env,
    parsed,
    run_cli,
)


class CliTests(unittest.TestCase):
    def test_clean_commit_message_keeps_note_in_body_and_strips_trailers(self) -> None:
        raw = (
            "chore(deps): update tree-sitter\n\n"
            "Update dependency.\n"
            "Note: keep this line in body.\n\n"
            "Reviewed-by: Someone <s@e.com>\n"
            "Signed-off-by: Lynth-KR <a@b.c>\n"
        )
        cleaned = cli.clean_commit_message(raw)
        self.assertEqual(cleaned, "update tree-sitter\n\nUpdate dependency.\nNote: keep this line in body.\n")

    def test_clean_commit_message_strips_only_trailers_that_git_reports(self) -> None:
        raw = "feat: add x\n\nBody line.\n\nBREAKING CHANGE: this should break.\n"
        self.assertIn("BREAKING CHANGE: this should break.", cli.clean_commit_message(raw))
        raw = "feat: add x\n\nBody line.\n\nSigned-off-by: A <a@b.c>\nCo-Authored-By: B <b@c.d>\n  and more\n"
        self.assertEqual(cli.clean_commit_message(raw), "add x\n\nBody line.\n")

    def test_clean_commit_message_checks_a_prose_line_that_looks_like_a_trailer(self) -> None:
        raw = "feat: add x\n\nBody line.\n\nReason: this should never happen; it could break.\n"
        self.assertIn("Reason: this should never happen", cli.clean_commit_message(raw))
        raw = "feat: add x\n\nBody line.\n\nReason: this should never happen.\nSigned-off-by: A <a@b>\n"
        self.assertEqual(cli.clean_commit_message(raw), "add x\n\nBody line.\n\nReason: this should never happen.\n")

    def test_clean_commit_message_strips_known_trailer_keys(self) -> None:
        for line in (
            "Signed-off-by: A <a@b>",
            "Reviewed-BY: A <a@b>",
            "Change-Id: I123",
            "fixes: #4",
            "See-also: #5",
            "Cc: A <a@b>",
        ):
            with self.subTest(line=line):
                self.assertEqual(cli.clean_commit_message(f"feat: add x\n\nBody.\n\n{line}\n"), "add x\n\nBody.\n")
        raw = "feat: add x\n\nBody.\n\nChange-Id: I123\nFixes: a long\n  title\n"
        self.assertEqual(cli.clean_commit_message(raw), "add x\n\nBody.\n")

    def test_clean_commit_message_strips_a_configured_key(self) -> None:
        raw = "feat: add x\n\nBody.\n\nJira: ABC-1\n"
        self.assertIn("Jira: ABC-1", cli.clean_commit_message(raw))
        self.assertEqual(cli.clean_commit_message(raw, frozenset({"jira"})), "add x\n\nBody.\n")

    def test_the_repository_configuration_reads_the_pyproject_of_the_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            pyproject = Path(tmp) / "pyproject.toml"
            old = Path.cwd()
            self.addCleanup(os.chdir, old)
            os.chdir(tmp)
            self.assertEqual(cli.repository_config().trailers, [])
            pyproject.write_text('[tool.tersely]\ntrailers = ["Jira", "Team"]\n', encoding="utf-8")
            self.assertEqual(cli.repository_config().trailers, ["Jira", "Team"])
            pyproject.write_text('[tool.tersely]\ntrailers = "Jira"\n', encoding="utf-8")
            message = Path(tmp) / "msg.txt"
            message.write_text("feat: add x\n", encoding="utf-8")
            stderr = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr):
                self.assertEqual(
                    cli.cmd_check_msg(
                        type(
                            "Args",
                            (),
                            {
                                "file": str(message),
                                "min_severity": None,
                                "format": "text",
                                "config": None,
                                "isolated": False,
                            },
                        )()
                    ),
                    2,
                )
            self.assertIn("trailers", stderr.getvalue())
            self.assertIn("list of strings", stderr.getvalue())

    def test_the_repository_configuration_outside_a_repository_is_the_default(self) -> None:
        # The folder holds no configuration, as the folders above a temporary folder do not.
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.chdir(tmp),
            mock.patch.object(tersely_config, "git_root", return_value=None),
        ):
            self.assertEqual(cli.repository_config(), tersely_config.Config())

    def test_clean_commit_message_strips_nothing_without_git(self) -> None:
        raw = "feat: add x\n\nBody line.\n\nSigned-off-by: A <a@b.c>\n"
        with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIn("Signed-off-by", cli.clean_commit_message(raw))

    def test_init_creates_skills_and_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
            root = Path(tmp)
            for skill in ("tersely-review", "tersely-audit"):
                self.assertTrue((root / f".claude/skills/{skill}/SKILL.md").is_file())
            self.assertTrue((root / ".claude/agents/comment-editor.md").is_file())
            self.assertEqual(sorted(p.name for p in root.iterdir()), [".claude"])

    def test_init_leaves_the_claude_settings_as_they_are(self) -> None:
        for text in ('{"hooks": {"Stop": []}}', "{ not json"):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / ".claude/settings.json"
                path.parent.mkdir()
                path.write_text(text, encoding="utf-8")
                self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
                self.assertEqual(path.read_text(encoding="utf-8"), text)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
            self.assertFalse((Path(tmp) / ".claude/settings.json").exists())

    def test_init_names_the_reviewer_of_an_earlier_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".claude/agents").mkdir(parents=True)
            (Path(tmp) / ".claude/agents/comment-reviewer.md").write_text("old\n", encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out):
                self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
            self.assertIn("note: .claude/agents/comment-reviewer.md is the reviewer of Tersely 0.0.3", out.getvalue())

    def test_init_names_the_skill_of_an_earlier_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".claude/skills/tersely").mkdir(parents=True)
            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out):
                self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
            notes = [line for line in out.getvalue().splitlines() if line.startswith("note: .claude/skills/tersely ")]
            self.assertEqual(len(notes), 1, out.getvalue())

    def test_a_skill_takes_the_shared_text_of_each_include(self) -> None:
        for skill in cli.skill_sources(ROOT / "ai"):
            text = cli.expand_includes(skill.read_text(encoding="utf-8"), ROOT / "ai" / "shared")
            self.assertNotIn("{{", text, skill)
            self.assertIn("A rewrite keeps the meaning of the old text.", text)
            self.assertIn("ORCA_CLI_COMMAND", text)

    def test_no_agent_file_holds_a_model(self) -> None:
        # The user chooses the model of each agent when a skill starts it.
        for agent in cli.agent_sources(ROOT / "ai"):
            front = agent.read_text(encoding="utf-8").split("---\n")[1]
            self.assertNotRegex(front, r"(?m)^model:", agent)

    def test_an_included_text_can_include_another(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp)
            (shared / "outer.md").write_text("outer\n{{include:inner}}\n", encoding="utf-8")
            (shared / "inner.md").write_text("inner", encoding="utf-8")
            self.assertEqual(cli.expand_includes("{{include:outer}}\n", shared), "outer\ninner")

    def test_pkg_version_falls_back_to_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pyproject.toml").write_text('[project]\nversion = "9.8.7"\n', encoding="utf-8")
            with (
                mock.patch.object(cli, "version", side_effect=cli.PackageNotFoundError),
                mock.patch.object(cli, "data_root", return_value=Path(tmp)),
            ):
                self.assertEqual(cli.pkg_version(), "9.8.7")

    def test_pkg_version_raises_without_version(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(cli, "version", side_effect=cli.PackageNotFoundError),
            mock.patch.object(cli, "data_root", return_value=Path(tmp)),
            self.assertRaises(RuntimeError),
        ):
            cli.pkg_version()

    def test_init_has_no_option_of_platform_or_model(self) -> None:
        for option in ("--agent", "--editor-model"):
            with (
                self.subTest(option=option),
                self.assertRaises(SystemExit),
                mock.patch.object(sys, "argv", ["tersely", "init", option, "claude"]),
                mock.patch.object(sys, "stderr", io.StringIO()),
            ):
                cli.main()


@unittest.skipUnless(cli.find_vale(), "tersely-vale is missing; run `python3 scripts/build-vale.py`")
class CheckMsgTests(unittest.TestCase):
    def message(self, text: str, config: str | None = None, *argv: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / "msg.txt").write_text(text, encoding="utf-8")
            if config is not None:
                (Path(tmp) / ".tersely.toml").write_text(config, encoding="utf-8")
            return run_cli(tmp, "check-msg", "msg.txt", *argv)

    def test_a_message_takes_the_settings_and_the_output_options_of_check(self) -> None:
        text = "feat: add x\n\nThe file is read by the loader.\n"
        self.assertEqual(self.message(text, None, "--max-warnings", "0").returncode, 1)
        self.assertEqual(self.message(text, 'ignore = ["PassiveVoice"]\n', "--max-warnings", "0").returncode, 0)
        self.assertEqual(self.message(text, 'ignore = ["PassiveVoice"]\n', "--isolated", "--exit-zero").returncode, 0)
        proc = self.message(text, None, "--statistics")
        self.assertEqual(proc.stdout, "     1  warning     PassiveVoice\n")

    def test_the_terms_of_the_project_apply_to_a_message(self) -> None:
        proc = self.message("feat: add x\n\nEach record holds one value.\n", '[terms]\nrow = ["record"]\n')
        self.assertEqual([item[3:5] for item in parsed(proc.stdout)], [("warning", "Terms")])

    def test_a_warning_is_shown_and_exit_is_zero(self) -> None:
        proc = self.message("feat: add x\n\nThe file is read by the loader.\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([item[3:5] for item in parsed(proc.stdout)], [("warning", "PassiveVoice")])

    def test_an_error_makes_exit_one_and_the_threshold_hides_the_warning(self) -> None:
        text = "feat: add x\n\nThe file is read by the loader. Do not leave out a step.\n"
        proc = self.message(text)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual([item[3] for item in parsed(proc.stdout)], ["warning", "error"])
        proc = self.message(text, None, "--min-severity", "error")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual([item[3] for item in parsed(proc.stdout)], ["error"])

    def test_severity_and_ignore_of_the_configuration_apply(self) -> None:
        text = "feat: add x\n\nThe file is read by the loader. Do not leave out a step.\n"
        proc = self.message(text, 'severity = {PhrasalVerbs = "warning"}\n')
        self.assertEqual((proc.returncode, [item[3] for item in parsed(proc.stdout)]), (0, ["warning", "warning"]))
        proc = self.message(text, 'ignore = ["PhrasalVerbs", "PassiveVoice"]\n')
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_a_finding_has_the_line_and_the_column_of_the_file(self) -> None:
        # A comment line and a blank line before the body, and the type prefix of the subject, move nothing.
        text = "\nfeat: you should add x\n# a comment line of git\n\nYou should add y.\n"
        found = [(item[1], item[2], item[4]) for item in parsed(self.message(text).stdout)]
        self.assertEqual(found, [(2, 11, "Modals"), (5, 5, "Modals")])

    def test_the_json_format_lists_the_findings(self) -> None:
        proc = self.message("feat: add x\n\nThe file is read by the loader.\n", None, "--format", "json")
        self.assertEqual([item["rule"] for item in json.loads(proc.stdout)], ["PassiveVoice"])

    def test_without_vale_check_msg_exits_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / "msg.txt").write_text("feat: add x\n\nBody.\n", encoding="utf-8")
            proc = run_cli(tmp, "check-msg", "msg.txt", env_extra=no_vale_env(tmp))
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("vale", proc.stderr)


if __name__ == "__main__":
    unittest.main()
