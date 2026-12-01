# SPDX-License-Identifier: MIT
"""Unit tests for tersely lint_comments and CLI helpers."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tersely import cli, lint_comments

ROOT = Path(__file__).resolve().parent.parent
# The linter reads a Rust attribute on any line, so the tests build the text of one at run time.
ALLOW = "allow"


def load_sync_agents() -> object:
    spec = importlib.util.spec_from_file_location("sync_agents", ROOT / "scripts" / "sync-agents.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def init_args(tmp: str, **overrides: object) -> object:
    values: dict[str, object] = {
        "dir": tmp,
        "agent": "all",
        "reviewer_model": None,
        "no_vale_ini": False,
        "no_hook": False,
        "force": False,
    }
    values.update(overrides)
    return type("Args", (), values)()


def run_lint_comments(
    cwd: str, *argv: str, stdin: str = "", env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **(env_extra or {})}
    return subprocess.run(
        [sys.executable, "-m", "tersely.lint_comments", *argv],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


class LintCommentsTests(unittest.TestCase):
    def test_raw_strings_and_heredocs_ignored(self) -> None:
        cases = {
            "a.rs": 'let s = r#"// should not trigger;"#;\n',
            "a.cpp": 'auto s = R"(// should not trigger;)";\n',
            "a.go": "s := `// should not trigger;`\n",
            "a.sh": "cat << 'EOF'\n# should not trigger;\nEOF\n",
            "a.lua": "--[[ Valid block comment. ]]\n-- Valid line comment.\n",
        }
        for name, text in cases.items():
            self.assertEqual(lint_comments.file_problems(name, text, None), [], name)

    def test_svelte_script_comments_checked(self) -> None:
        text = "<script>\n// This should trigger.\n</script>\n"
        probs = lint_comments.file_problems("App.svelte", text, None)
        self.assertTrue(any("modal verb" in p for p in probs), probs)

    def test_marker_change_breaks_runs(self) -> None:
        text = '# Header note\n"""Module docstring."""\n'
        self.assertEqual(lint_comments.file_problems("mod.py", text, None), [])

    def test_sentence_end_before_digit_or_bracket(self) -> None:
        text = "// Wait for the response.\n// 20 ms is the upper bound.\n// *Note* follows.\n"
        self.assertEqual(lint_comments.file_problems("a.rs", text, None), [])

    def test_multiline_rust_expect_reason_accepted(self) -> None:
        text = '#[expect(\n    clippy::too_many_lines,\n    reason = "single parser loop"\n)]\nfn f() {}\n'
        self.assertEqual(lint_comments.file_problems("a.rs", text, None), [])

    def test_month_may_not_flagged_as_modal(self) -> None:
        text = "// Released in May 2026.\n"
        self.assertEqual(lint_comments.file_problems("a.rs", text, None), [])

    def test_sql_comment_statement_is_not_a_comment(self) -> None:
        text = "COMMENT ON TABLE t IS 'This should not trigger.';\n-- This should trigger.\n"
        probs = lint_comments.file_problems("a.sql", text, None)
        self.assertEqual([p.split(":")[1] for p in probs], ["2"], probs)

    def test_comment_nodes_of_each_language_are_found(self) -> None:
        cases = {
            "a.rs": "// This should trigger.\n/// This should trigger.\n/* This should trigger. */\nfn f() {}\n",
            "a.go": "// This should trigger.\n/* This should trigger. */\npackage a\n",
            "a.java": "// This should trigger.\n/* This should trigger. */\nclass A {}\n",
            "a.kt": "// This should trigger.\n/* This should trigger. */\nclass A\n",
            "a.swift": "// This should trigger.\n/* This should trigger. */\nlet x = 1\n",
            "a.dart": "// This should trigger.\n/// This should trigger.\nvoid f() {}\n",
            "a.lua": "-- This should trigger.\nlocal x = 1\n",
            "a.sql": "-- This should trigger.\nSELECT 1;\n",
            "a.scss": "// This should trigger.\n/* This should trigger. */\na {}\n",
            "a.rb": "# This should trigger.\nx = 1\n",
            "a.c": "// This should trigger.\nint x;\n",
        }
        for name, text in cases.items():
            found = lint_comments.comments_of(name, text) or {}
            probs = lint_comments.file_problems(name, text, None)
            self.assertTrue(found, name)
            self.assertEqual(len(probs), len(found), (name, probs))

    def test_c_block_comment_in_h_file_is_not_reported(self) -> None:
        text = "/* A block comment on lines of its own. */\nint x;\n"
        self.assertEqual(lint_comments.file_problems("a.h", text, None), [])
        self.assertEqual(len(lint_comments.file_problems("a.hpp", text, None)), 1)

    def test_rust_allow_accepts_a_reason_on_its_line(self) -> None:
        attribute = f"#[{ALLOW}(dead_code)]"
        text = f"{attribute} // Kept for the FFI layer that loads it.\nfn f() {{}}\n"
        self.assertEqual(lint_comments.file_problems("a.rs", text, None), [])
        bare = f"{attribute}\nfn f() {{}}\n"
        self.assertEqual(len(lint_comments.file_problems("a.rs", bare, None)), 1)

    def test_license_and_doc_comments_above_are_not_a_reason(self) -> None:
        cases = {
            "a.py": ["# SPDX-License-Identifier: MIT\nx = 1  # noqa\n", '"""Module doc."""\nx = 1  # noqa\n'],
            "a.rs": [
                f"/// Documents the function.\n#[{ALLOW}(dead_code)]\nfn f() {{}}\n",
                f"//! Docs.\n#[{ALLOW}(dead_code)]\n",
            ],
        }
        for name, texts in cases.items():
            for text in texts:
                self.assertEqual(len(lint_comments.file_problems(name, text, None)), 1, text)
        ok = "# Kept for the old API.\nx = 1  # noqa\n"
        self.assertEqual(lint_comments.file_problems("a.py", ok, None), [])

    def test_rust_allow_check_runs_only_on_rust_files(self) -> None:
        text = f'x = "#[{ALLOW}(dead_code)]"\n'
        self.assertEqual(lint_comments.file_problems("a.py", text, None), [])
        self.assertEqual(lint_comments.file_problems("a.sh", text, None), [])
        self.assertEqual(len(lint_comments.file_problems("a.rs", f"#[{ALLOW}(dead_code)]\nfn f() {{}}\n", None)), 1)

    def test_block_doc_comments_are_doc_comments_and_not_a_reason(self) -> None:
        directive = "eslint-disable-next-line"
        attribute = f"#[{ALLOW}(dead_code)]"
        cases = {
            "a.ts": [
                f"/** Documents the function. */\n// {directive}\nf();\n",
                f"/**\n * Documents the function.\n */\n// {directive}\nf();\n",
                f"/*! Documents the function. */\n// {directive}\nf();\n",
            ],
            "a.rs": [
                f"/** Documents the function. */\n{attribute}\nfn f() {{}}\n",
                f"/*! Documents the function. */\n{attribute}\n",
            ],
            "a.cpp": ["/** Documents the function. */\nint x; // NOLINT\n"],
        }
        for name, texts in cases.items():
            for text in texts:
                probs = lint_comments.file_problems(name, text, None)
                self.assertTrue(any("no reason" in p for p in probs), (name, text, probs))
        for name, text in {
            "a.ts": f"/* Kept for the old API. */\n// {directive}\nf();\n",
            "a.rs": f"/* Kept for the old API. */\n{attribute}\nfn f() {{}}\n",
            "a.ts ": f"/*** Kept for the old API. */\n// {directive}\nf();\n",
        }.items():
            self.assertEqual(lint_comments.file_problems(name.strip(), text, None), [], name)

    def test_block_doc_comments_get_a_doc_marker_on_every_path(self) -> None:
        cases = {
            "a.ts": ("/** Docs. */\n/*! Docs. */\n/**/\n/* Docs. */\n", ["/**", "/*!", "/*"]),
            "a.jsonc": ("/** Docs. */\n/*! Docs. */\n/**/\n/* Docs. */\n", ["/**", "/*!", "/*"]),
        }
        for name, (text, markers) in cases.items():
            found = lint_comments.comments_of(name, text) or {}
            self.assertEqual([found[n].marker for n in sorted(found) if found[n].text.strip()], markers, name)
            self.assertEqual(found[1].text, "Docs.", name)

    def test_cpp_block_comment_on_lines_of_its_own_is_reported_with_a_doc_marker_too(self) -> None:
        for text in ("/** Docs. */\nint x;\n", "/*! Docs. */\nint x;\n", "/* Docs. */\nint x;\n"):
            probs = lint_comments.file_problems("a.cpp", text, None)
            self.assertEqual(len(probs), 1, (text, probs))
            self.assertIn("use // comments", probs[0])
        self.assertEqual(lint_comments.file_problems("a.cpp", "int f(/** x */ int y);\n", None), [])

    def test_diff_path_strips_tab_and_unquotes(self) -> None:
        self.assertEqual(lint_comments.diff_path("b/a b.py\t"), "a b.py")
        self.assertEqual(lint_comments.diff_path('"b/a\\"b.py"'), 'a"b.py')
        self.assertEqual(lint_comments.diff_path('"b/\\303\\251.py"'), "\u00e9.py")
        self.assertIsNone(lint_comments.diff_path("/dev/null"))

    def test_readable_covers_treesitter_languages_and_skips_markdown(self) -> None:
        for ext in ("a.go", "a.c", "a.tsx", "a.java", "a.lua", "a.py"):
            self.assertTrue(lint_comments.readable(ext), ext)
        self.assertFalse(lint_comments.readable("README.md"))
        self.assertFalse(lint_comments.readable("package.json"))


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

    def test_configured_trailers_read_the_pyproject_of_the_repository(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            pyproject = Path(tmp) / "pyproject.toml"
            old = Path.cwd()
            self.addCleanup(os.chdir, old)
            os.chdir(tmp)
            self.assertEqual(cli.configured_trailers(), frozenset())
            pyproject.write_text('[tool.tersely]\ntrailers = ["Jira", "Team"]\n', encoding="utf-8")
            self.assertEqual(cli.configured_trailers(), frozenset({"jira", "team"}))
            pyproject.write_text('[tool.tersely]\ntrailers = "Jira"\n', encoding="utf-8")
            message = Path(tmp) / "msg.txt"
            message.write_text("feat: add x\n", encoding="utf-8")
            stderr = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr):
                self.assertEqual(cli.cmd_check_msg(type("Args", (), {"file": str(message)})()), 2)
            self.assertIn("trailers", stderr.getvalue())
            self.assertIn("list of strings", stderr.getvalue())

    def test_configured_trailers_outside_a_repository_are_empty(self) -> None:
        with mock.patch.object(lint_comments, "git_root", return_value=None):
            self.assertEqual(cli.configured_trailers(), frozenset())

    def test_clean_commit_message_strips_nothing_without_git(self) -> None:
        raw = "feat: add x\n\nBody line.\n\nSigned-off-by: A <a@b.c>\n"
        with mock.patch.object(cli.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIn("Signed-off-by", cli.clean_commit_message(raw))

    def test_install_vale_stages_the_binary_next_to_its_destination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bin" / "vale"
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode="w:gz") as tf:
                info = tarfile.TarInfo("vale")
                info.size = 3
                tf.addfile(info, io.BytesIO(b"abc"))
            data = archive.getvalue()
            seen: list[object] = []
            real = tempfile.TemporaryDirectory

            def spy(*args: Any, **kwargs: Any) -> tempfile.TemporaryDirectory[str]:
                seen.append(kwargs.get("dir"))
                return real(*args, **kwargs)

            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = data
            with (
                mock.patch.object(cli, "cached_vale_bin", return_value=dest),
                mock.patch.object(cli, "vale_platform_asset", return_value=("vale.tar.gz", "tar.gz")),
                mock.patch.object(cli, "VALE_SHA256", {"vale.tar.gz": hashlib.sha256(data).hexdigest()}),
                mock.patch.object(cli.urllib.request, "urlopen", return_value=response),
                mock.patch.object(cli.tempfile, "TemporaryDirectory", spy),
            ):
                self.assertEqual(cli.install_vale(), dest)
            self.assertEqual(seen, [dest.parent])
            self.assertEqual(dest.read_bytes(), b"abc")
            self.assertEqual([child.name for child in dest.parent.iterdir()], ["vale"])

    def test_init_creates_skills_agents_hook_and_vale_ini(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp)), 0)
            root = Path(tmp)
            self.assertTrue((root / ".vale.ini").is_file())
            self.assertTrue((root / ".claude/skills/tersely/SKILL.md").is_file())
            self.assertTrue((root / ".claude/agents/comment-reviewer.md").is_file())
            self.assertTrue((root / ".agents/skills/tersely/SKILL.md").is_file())
            self.assertTrue((root / ".agents/agents/comment-reviewer.md").is_file())
            self.assertTrue((root / ".claude/settings.json").is_file())
            self.assertTrue((root / ".codex/agents/comment-reviewer.toml").is_file())

    def test_init_antigravity_writes_shared_skill_and_inherit_agent_with_no_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="antigravity")), 0)
            root = Path(tmp)
            text = (root / ".agents/agents/comment-reviewer.md").read_text(encoding="utf-8")
            self.assertIn("\nmodel: inherit\n", text)
            self.assertNotIn("tools:", text)
            self.assertTrue((root / ".agents/skills/tersely/SKILL.md").is_file())
            self.assertFalse((root / ".claude").exists())
            self.assertFalse((root / ".codex").exists())

    def test_init_codex_writes_shared_skill_and_a_toml_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="codex")), 0)
            root = Path(tmp)
            self.assertTrue((root / ".agents/skills/tersely/SKILL.md").is_file())
            self.assertFalse((root / ".agents/agents").exists())
            self.assertFalse((root / ".claude").exists())
            agent = tomllib.loads((root / ".codex/agents/comment-reviewer.toml").read_text(encoding="utf-8"))
            template = (ROOT / "ai/agents/comment-reviewer.md").read_text(encoding="utf-8")
            keys, body = cli.split_agent_template(template)
            self.assertEqual(
                agent,
                {
                    "name": "comment-reviewer",
                    "description": keys["description"],
                    "model": "gpt-6-luna",
                    "model_reasoning_effort": "low",
                    "developer_instructions": body,
                },
            )
            self.assertIn("Never edit a file.", agent["developer_instructions"])

    def test_init_codex_reviewer_model_sets_the_codex_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="codex", reviewer_model="gpt-6")), 0)
            agent = tomllib.loads((Path(tmp) / ".codex/agents/comment-reviewer.toml").read_text(encoding="utf-8"))
            self.assertEqual(agent["model"], "gpt-6")

    def test_init_all_writes_the_shared_skill_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out):
                self.assertEqual(cli.cmd_init(init_args(tmp, agent="all", force=True)), 0)
            lines = [line for line in out.getvalue().splitlines() if line.startswith(".agents/skills/")]
            self.assertEqual(lines, [".agents/skills/tersely/SKILL.md: written"])

    def test_toml_strings_round_trip_any_text(self) -> None:
        text = 'a "quoted" \\ back\\slash\n"""\ttab\r\x01\x7f \u00e9 \U0001f600 end"'
        doc = f"one = {cli.toml_basic_string(text)}\nmany = {cli.toml_multiline_string(text)}\n"
        self.assertEqual(tomllib.loads(doc), {"one": text, "many": text})

    def test_init_creates_settings_with_stop_hook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="claude")), 0)
            settings = json.loads((Path(tmp) / ".claude/settings.json").read_text(encoding="utf-8"))
            command = cli.stop_hook_command(cli.pkg_version())
            self.assertEqual(settings, {"hooks": {"Stop": [cli.stop_hook_entry(cli.pkg_version())]}})
            self.assertTrue(command.endswith("lint comments --hook claude"))

    def test_init_merges_settings_keeps_keys_and_adds_no_duplicate(self) -> None:
        existing = {
            "permissions": {"allow": ["Bash(ls)"]},
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": "echo other"}]}],
                "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude/settings.json"
            path.parent.mkdir()
            path.write_text(json.dumps(existing), encoding="utf-8")
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="claude")), 0)
            first = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(first["permissions"], existing["permissions"])
            self.assertEqual(first["hooks"]["PreToolUse"], existing["hooks"]["PreToolUse"])
            self.assertEqual(first["hooks"]["Stop"][0], existing["hooks"]["Stop"][0])
            self.assertEqual(len(first["hooks"]["Stop"]), 2)
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="claude")), 0)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), first)

    def test_init_no_hook_skips_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli.cmd_init(init_args(tmp, no_hook=True)), 0)
            self.assertFalse((Path(tmp) / ".claude/settings.json").exists())

    def test_init_refuses_invalid_settings_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude/settings.json"
            path.parent.mkdir()
            path.write_text("{ not json", encoding="utf-8")
            self.assertNotEqual(cli.cmd_init(init_args(tmp, agent="claude")), 0)
            self.assertEqual(path.read_text(encoding="utf-8"), "{ not json")

    def test_init_updates_hook_of_another_version_in_place(self) -> None:
        old = {"type": "command", "command": f"uvx tersely@0.0.0 {cli.STOP_HOOK_ARGS}"}
        existing = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo other"}, old]}]}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps(existing), encoding="utf-8")
            self.assertEqual(cli.merge_stop_hook(path, "9.9.9"), "updated")
            stops = json.loads(path.read_text(encoding="utf-8"))["hooks"]["Stop"]
            commands = [h["command"] for g in stops for h in g["hooks"]]
            self.assertEqual(commands, ["echo other", cli.stop_hook_command("9.9.9")])
            self.assertEqual(cli.merge_stop_hook(path, "9.9.9"), "skipped (hook exists)")

    def test_merge_stop_hook_never_leaves_two_tersely_hooks(self) -> None:
        def entry(v: str) -> dict[str, object]:
            return {"hooks": [{"type": "command", "command": cli.stop_hook_command(v)}]}

        existing = {"hooks": {"Stop": [entry("1.0.0"), entry("2.0.0")]}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(json.dumps(existing), encoding="utf-8")
            self.assertEqual(cli.merge_stop_hook(path, "2.0.0"), "updated")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"hooks": {"Stop": [entry("2.0.0")]}})

    def test_merge_stop_hook_keeps_indent_and_non_ascii(self) -> None:
        for indent, text in (("\t", "\t"), ("    ", "    "), ("  ", "  ")):
            with self.subTest(indent=indent), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "settings.json"
                path.write_text(json.dumps({"note": "한글"}, indent=text, ensure_ascii=False), encoding="utf-8")
                cli.merge_stop_hook(path, "1.0.0")
                written = path.read_text(encoding="utf-8")
                self.assertIn(f'\n{indent}"note": "한글"', written)

    def test_merge_stop_hook_default_indent_is_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text("{}", encoding="utf-8")
            cli.merge_stop_hook(path, "1.0.0")
            self.assertIn('\n  "hooks"', path.read_text(encoding="utf-8"))

    def test_merge_stop_hook_names_bad_hooks_value(self) -> None:
        for value in ("null", "[]"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "settings.json"
                path.write_text(f'{{"hooks": {value}}}', encoding="utf-8")
                with self.assertRaises(ValueError) as ctx:
                    cli.merge_stop_hook(path, "1.0.0")
                self.assertIn('"hooks" of', str(ctx.exception))
                self.assertNotIn("hooks.Stop", str(ctx.exception))

    def test_pkg_version_falls_back_to_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pyproject.toml").write_text('[project]\nversion = "9.8.7"\n', encoding="utf-8")
            with (
                mock.patch.object(cli, "version", side_effect=cli.PackageNotFoundError),
                mock.patch.object(cli, "data_root", return_value=Path(tmp)),
            ):
                self.assertEqual(cli.pkg_version(), "9.8.7")

    def test_init_without_a_version_skips_hook_and_writes_other_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cli, "pkg_version", side_effect=RuntimeError("no version")):
                self.assertEqual(cli.cmd_init(init_args(tmp, agent="claude")), 1)
            self.assertFalse((Path(tmp) / ".claude/settings.json").exists())
            self.assertTrue((Path(tmp) / ".claude/skills/tersely/SKILL.md").is_file())

    def test_pkg_version_raises_without_version(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(cli, "version", side_effect=cli.PackageNotFoundError),
            mock.patch.object(cli, "data_root", return_value=Path(tmp)),
            self.assertRaises(RuntimeError),
        ):
            cli.pkg_version()

    def test_init_reviewer_model_with_all_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotEqual(cli.cmd_init(init_args(tmp, agent="all", reviewer_model="opus")), 0)
            self.assertFalse((Path(tmp) / ".claude").exists())
            self.assertEqual(cli.cmd_init(init_args(tmp, agent="claude", reviewer_model="opus")), 0)

    def test_init_rejects_agents_as_a_platform(self) -> None:
        with (
            self.assertRaises(SystemExit),
            mock.patch.object(sys, "argv", ["tersely", "init", "--agent", "agents"]),
            mock.patch.object(sys, "stderr", io.StringIO()),
        ):
            cli.main()

    def test_lint_all_hook_preserves_exit_code_and_skips_vale(self) -> None:
        ns = type("Args", (), {"hook": "claude", "no_vale": False})()
        with (
            mock.patch.object(cli, "run_lint_comments", return_value=2),
            mock.patch.object(cli, "run_lint_vale") as mock_vale,
        ):
            self.assertEqual(cli.cmd_lint_all(ns), 2)
            mock_vale.assert_not_called()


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
            with mock.patch.object(module, "GENERATED_ROOTS", [base / ".claude/skills", base / "hooks"]):
                self.assertEqual(module.unexpected_files({keep}), [stale])


class PluginManifestTests(unittest.TestCase):
    TEXT = (
        '{\n  "name": "tersely",\n  "version": "0.0.0",\n  "description": "A \\"version\\": \\"x\\".",\n'
        '  "agents": ["./a.md"]\n}\n'
    )

    def test_sync_writes_only_the_version_field(self) -> None:
        module = load_sync_agents()
        written = module.plugin_manifest(self.TEXT, "1.2.3")
        self.assertEqual(written, self.TEXT.replace('"version": "0.0.0"', '"version": "1.2.3"'))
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
                self.assertEqual(module.expected_files()[plugin], module.plugin_manifest(self.TEXT, cli.pkg_version()))
            self.assertIn("OUT OF SYNC: .claude-plugin/plugin.json", stderr.getvalue())

    def test_unexpected_codex_agent_is_flagged(self) -> None:
        module = load_sync_agents()
        self.assertIn(ROOT / ".codex/agents", module.GENERATED_ROOTS)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            keep = base / ".codex/agents/comment-reviewer.toml"
            stale = base / ".codex/agents/stray.toml"
            for path in (keep, stale):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")
            roots = [base / g.relative_to(ROOT) for g in module.GENERATED_ROOTS]
            with mock.patch.object(module, "GENERATED_ROOTS", roots):
                self.assertEqual(module.unexpected_files({keep}), [stale])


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

    def test_hooks_json_carries_pyproject_version(self) -> None:
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
        command = hooks["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertEqual(command, f"uvx tersely@{version} lint comments --hook claude")

    def test_plugin_manifest_carries_pyproject_version(self) -> None:
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], version)

    def test_antigravity_copy_of_reviewer_inherits_the_model(self) -> None:
        text = (ROOT / ".agents/agents/comment-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("\nmodel: inherit\n", text)
        self.assertNotIn("tools:", text)

    def test_codex_reviewer_matches_tersely_toml(self) -> None:
        config = tomllib.loads((ROOT / "tersely.toml").read_text(encoding="utf-8"))["agents"]
        self.assertEqual(config["targets"], ["claude", "codex", "antigravity"])
        agent = tomllib.loads((ROOT / ".codex/agents/comment-reviewer.toml").read_text(encoding="utf-8"))
        self.assertEqual(agent["model"], config["reviewer"]["codex"])
        self.assertEqual(agent["model_reasoning_effort"], config["reasoning_effort"]["codex"])
        self.assertEqual(config["reviewer"], cli.DEFAULT_REVIEWER_MODELS)
        self.assertEqual(config["reasoning_effort"], cli.DEFAULT_REASONING_EFFORT)


class LintCommentsCommandTests(unittest.TestCase):
    def test_hook_outside_git_repository_exits_zero_silently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}
            proc = run_lint_comments(tmp, "--hook", "claude", env_extra=ceiling)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout + proc.stderr, "")

    def test_outside_git_repository_without_hook_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}
            for argv in ((), ("--all",), ("--all", "x.py")):
                with self.subTest(argv=argv):
                    proc = run_lint_comments(tmp, *argv, env_extra=ceiling)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertEqual(proc.stderr.strip(), "error: not a git repository")

    def test_hook_config_error_is_a_finding_with_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, "[tool.tersely\n")
            first = run_lint_comments(tmp, "--hook", "claude", stdin="{}")
            self.assertEqual(first.returncode, 2, first.stderr)
            self.assertIn("not valid TOML", first.stderr)
            again = run_lint_comments(tmp, "--hook", "claude", stdin='{"stop_hook_active": true}')
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn("not valid TOML", again.stderr)

    def test_pyproject_tool_not_a_table_is_an_error(self) -> None:
        for text in ('tool = "x"\n', '[tool]\ntersely = "x"\n'):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                self.make_repo(tmp, text)
                proc = run_lint_comments(tmp, "--all")
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("must be a table", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_a_path_outside_or_without_a_file_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            self.make_repo(tmp, None)
            (Path(tmp) / "notes.md").write_text("# Notes\n", encoding="utf-8")
            (Path(other) / "x.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", tmp, "add", "notes.md"], check=True)
            for target in (str(Path(other) / "x.py"), "missing.py"):
                with self.subTest(target=target):
                    proc = run_lint_comments(tmp, "--all", target)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertTrue(proc.stderr.startswith("error: "), proc.stderr)
                    self.assertIn(target, proc.stderr)
            proc = run_lint_comments(tmp, "--all", "notes.md")
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_change_checks_files_with_a_space_or_a_quote_in_the_name(self) -> None:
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
            proc = run_lint_comments(tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            for name in names:
                self.assertIn(f"{name}:2:", proc.stderr)

    def make_repo(self, tmp: str, pyproject: str | None) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        (Path(tmp) / "bad.py").write_text("# This should trigger.\nx = 1\n", encoding="utf-8")
        if pyproject is not None:
            (Path(tmp) / "pyproject.toml").write_text(pyproject, encoding="utf-8")

    def test_pyproject_exclude_skips_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 1)
            (Path(tmp) / "pyproject.toml").write_text('[tool.tersely]\nexclude = ["bad.py"]\n', encoding="utf-8")
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_cli_exclude_and_pyproject_exclude_add_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely]\nexclude = ["other.py"]\n')
            (Path(tmp) / "other.py").write_text("# This should trigger.\n", encoding="utf-8")
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 1)
            self.assertEqual(run_lint_comments(tmp, "--all", "--exclude", "bad.py").returncode, 0)

    def test_pyproject_without_table_adds_no_excludes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[project]\nname = "x"\n')
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 1)

    def test_pyproject_exclude_with_bad_value_is_an_error(self) -> None:
        for value in ('"bad.py"', "[1, 2]"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                self.make_repo(tmp, f"[tool.tersely]\nexclude = {value}\n")
                proc = run_lint_comments(tmp, "--all")
                self.assertEqual(proc.returncode, 2)
                self.assertIn("exclude", proc.stderr)
                self.assertIn("list of strings", proc.stderr)


if __name__ == "__main__":
    unittest.main()
