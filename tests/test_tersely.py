# SPDX-License-Identifier: MIT
"""Unit tests for the tersely comment linter and CLI helpers."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tersely import cli
from tersely import config as tersely_config
from tersely.comments import changes, extract, findings, prose, rules, suppress
from tersely.config import Config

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
    cwd: str, *argv: str, stdin: str = "", env_extra: dict[str, str] | None = None, vale: bool = False
) -> subprocess.CompletedProcess[str]:
    """Runs the comment linter in `cwd`, with the structural checks only unless `vale` is set."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **(env_extra or {})}
    return subprocess.run(
        [sys.executable, "-m", "tersely.comments.main", *([] if vale else ["--no-vale"]), *argv],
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
            self.assertEqual(findings.file_problems(name, text, None), [], name)

    def test_svelte_script_comments_checked(self) -> None:
        text = "<script>\n// This should trigger.\n</script>\n"
        probs = findings.file_problems("App.svelte", text, None)
        self.assertTrue(any("modal verb" in p for p in probs), probs)

    def test_marker_change_breaks_runs(self) -> None:
        text = '# Header note\n"""Module docstring."""\n'
        self.assertEqual(findings.file_problems("mod.py", text, None), [])

    def test_sentence_end_before_digit_or_bracket(self) -> None:
        text = "// Wait for the response.\n// 20 ms is the upper bound.\n// *Note* follows.\n"
        self.assertEqual(findings.file_problems("a.rs", text, None), [])

    def test_multiline_rust_expect_reason_accepted(self) -> None:
        text = '#[expect(\n    clippy::too_many_lines,\n    reason = "single parser loop"\n)]\nfn f() {}\n'
        self.assertEqual(findings.file_problems("a.rs", text, None), [])

    def test_month_may_not_flagged_as_modal(self) -> None:
        text = "// Released in May 2026.\n"
        self.assertEqual(findings.file_problems("a.rs", text, None), [])

    def test_sql_comment_statement_is_not_a_comment(self) -> None:
        text = "COMMENT ON TABLE t IS 'This should not trigger.';\n-- This should trigger.\n"
        probs = findings.file_problems("a.sql", text, None)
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
            found = extract.comments_of(name, text) or {}
            probs = findings.file_problems(name, text, None)
            self.assertTrue(found, name)
            self.assertEqual(len(probs), len(found), (name, probs))

    def test_c_block_comment_in_h_file_is_not_reported(self) -> None:
        text = "/* A block comment on lines of its own. */\nint x;\n"
        self.assertEqual(findings.file_problems("a.h", text, None), [])
        self.assertEqual(len(findings.file_problems("a.hpp", text, None)), 1)

    def test_rust_allow_accepts_a_reason_on_its_line(self) -> None:
        attribute = f"#[{ALLOW}(dead_code)]"
        text = f"{attribute} // Kept for the FFI layer that loads it.\nfn f() {{}}\n"
        self.assertEqual(findings.file_problems("a.rs", text, None), [])
        bare = f"{attribute}\nfn f() {{}}\n"
        self.assertEqual(len(findings.file_problems("a.rs", bare, None)), 1)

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
                self.assertEqual(len(findings.file_problems(name, text, None)), 1, text)
        ok = "# Kept for the old API.\nx = 1  # noqa\n"
        self.assertEqual(findings.file_problems("a.py", ok, None), [])

    def test_rust_allow_check_runs_only_on_rust_files(self) -> None:
        text = f'x = "#[{ALLOW}(dead_code)]"\n'
        self.assertEqual(findings.file_problems("a.py", text, None), [])
        self.assertEqual(findings.file_problems("a.sh", text, None), [])
        self.assertEqual(len(findings.file_problems("a.rs", f"#[{ALLOW}(dead_code)]\nfn f() {{}}\n", None)), 1)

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
                probs = findings.file_problems(name, text, None)
                self.assertTrue(any("no reason" in p for p in probs), (name, text, probs))
        for name, text in {
            "a.ts": f"/* Kept for the old API. */\n// {directive}\nf();\n",
            "a.rs": f"/* Kept for the old API. */\n{attribute}\nfn f() {{}}\n",
            "a.ts ": f"/*** Kept for the old API. */\n// {directive}\nf();\n",
        }.items():
            self.assertEqual(findings.file_problems(name.strip(), text, None), [], name)

    def test_block_doc_comments_get_a_doc_marker_on_every_path(self) -> None:
        cases = {
            "a.ts": ("/** Docs. */\n/*! Docs. */\n/**/\n/* Docs. */\n", ["/**", "/*!", "/*"]),
            "a.jsonc": ("/** Docs. */\n/*! Docs. */\n/**/\n/* Docs. */\n", ["/**", "/*!", "/*"]),
        }
        for name, (text, markers) in cases.items():
            found = extract.comments_of(name, text) or {}
            self.assertEqual([found[n].marker for n in sorted(found) if found[n].text.strip()], markers, name)
            self.assertEqual(found[1].text, "Docs.", name)

    def test_cpp_block_comment_on_lines_of_its_own_is_reported_with_a_doc_marker_too(self) -> None:
        for text in ("/** Docs. */\nint x;\n", "/*! Docs. */\nint x;\n", "/* Docs. */\nint x;\n"):
            probs = findings.file_problems("a.cpp", text, None)
            self.assertEqual(len(probs), 1, (text, probs))
            self.assertIn("use // comments", probs[0])
        self.assertEqual(findings.file_problems("a.cpp", "int f(/** x */ int y);\n", None), [])

    def test_cpp_block_comment_before_code_on_its_line_is_not_reported(self) -> None:
        call = "void f() {\n  g(1,\n    /*required=*/{}, /*blocked=*/{});\n}\n"
        self.assertEqual(findings.file_problems("a.cpp", call, None), [])
        self.assertEqual(findings.file_problems("a.cpp", "/* A. */ int x;\n", None), [])
        self.assertEqual(findings.file_problems("a.cpp", "int y = g(/* a\n   b */ 2);\n", None), [])

    def test_cpp_block_comment_of_several_lines_is_reported_on_each_line(self) -> None:
        text = "/*\n * A block.\n */\nint x;\n"
        lines = [p.split(":")[1] for p in findings.file_problems("a.cpp", text, None) if "CppLineComment" in p]
        self.assertEqual(lines, ["1", "2", "3"])

    def test_diff_path_strips_tab_and_unquotes(self) -> None:
        self.assertEqual(changes.diff_path("b/a b.py\t"), "a b.py")
        self.assertEqual(changes.diff_path('"b/a\\"b.py"'), 'a"b.py')
        self.assertEqual(changes.diff_path('"b/\\303\\251.py"'), "\u00e9.py")
        self.assertIsNone(changes.diff_path("/dev/null"))

    def test_readable_covers_treesitter_languages_and_skips_markdown(self) -> None:
        for ext in ("a.go", "a.c", "a.tsx", "a.java", "a.lua", "a.py"):
            self.assertTrue(changes.readable(ext), ext)
        self.assertFalse(changes.readable("README.md"))
        self.assertFalse(changes.readable("package.json"))


RULE_CASES = {
    "Modals": ("a.py", "# This may fail.\n"),
    "Semicolon": ("a.py", "# One; two.\n"),
    "British": ("a.py", "# The colour is red.\n"),
    "SentenceLength": ("a.py", "# " + " ".join(["ab"] * 26) + ".\n"),
    "Ascii": ("a.py", "# The caf\u00e9 is open.\n"),
    "OneSentencePerLine": ("a.py", "# One is here. Two is here.\n"),
    "LineBreak": ("a.py", "# One is\n# here.\n"),
    "LineLength": ("a.py", "# " + " ".join(["abcd"] * 25) + "\n"),
    "Banner": ("a.py", "# =====\n"),
    "CommentedOutCode": ("a.py", "# fn main() {\n"),
    "CppLineComment": ("a.cpp", "/* A block. */\nint x;\n"),
    "ExceptionReason": ("a.py", "x = 1  # noqa\n"),
    "Suppression": ("a.py", "# tersely: ignore[Modals]\n"),
}
FINDING = re.compile(r"^\S+:\d+: \[(\w+)\] \S")


class RuleIdTests(unittest.TestCase):
    def test_each_rule_has_a_case_and_the_case_reports_it(self) -> None:
        self.assertEqual(set(RULE_CASES), set(rules.RULES))
        for rule, (name, text) in RULE_CASES.items():
            with self.subTest(rule=rule):
                found = findings.file_problems(name, text, None)
                self.assertTrue(any(f"[{rule}]" in line for line in found), found)

    def test_every_finding_has_one_known_rule_id(self) -> None:
        for rule, (name, text) in RULE_CASES.items():
            for line in findings.file_problems(name, text, None):
                with self.subTest(rule=rule, line=line):
                    match = FINDING.match(line)
                    self.assertIsNotNone(match, line)
                    assert match is not None
                    self.assertIn(match.group(1), rules.RULES)

    def test_a_finding_needs_a_known_rule_id(self) -> None:
        with self.assertRaises(ValueError):
            rules.make_finding(1, "NoSuchRule", "message")

    def test_the_messages_keep_their_texts(self) -> None:
        found = findings.file_problems("a.py", "# One; two may.\n", None)
        self.assertEqual(
            found,
            [
                'a.py:1: [Modals] the modal verb "may": use can, will or must',
                "a.py:1: [Semicolon] a semicolon: write two sentences",
            ],
        )


class DirectiveTests(unittest.TestCase):
    def problems(self, text: str, added: set[int] | None = None, name: str = "a.py") -> list[str]:
        return findings.file_problems(name, text, added)

    def test_ignore_suppresses_its_rules_on_its_own_line_only(self) -> None:
        text = (
            "x = 1  # tersely: ignore[Modals] the sample quotes a style guide\n"
            "# tersely: ignore[Modals, Semicolon] the sample quotes a style guide\n"
            "# This may be; here.\n"
            "# This may be; here too.\n"
        )
        found = self.problems(text)
        self.assertEqual([line.split(" ")[0] for line in found], ["a.py:3:", "a.py:3:", "a.py:4:", "a.py:4:"])
        text = "# tersely: ignore[Modals] the sample quotes a style guide\n"
        self.assertEqual(self.problems(text), [])
        text = "x = 1  # tersely: ignore[Modals] the sample quotes a style guide\n"
        self.assertEqual(self.problems(text), [])

    def test_ignore_next_line_suppresses_only_the_named_rules_on_the_next_line(self) -> None:
        text = (
            "# tersely: ignore-next-line[Modals] the sample quotes a style guide\n"
            "# This may be; here.\n"
            "# This may be.\n"
        )
        found = self.problems(text)
        self.assertEqual(
            found,
            [
                "a.py:2: [Semicolon] a semicolon: write two sentences",
                'a.py:3: [Modals] the modal verb "may": use can, will or must',
            ],
        )

    def test_off_and_on_suppress_the_lines_between_them(self) -> None:
        text = (
            "# This may be.\n"
            "# tersely: off[Modals] the block quotes a style guide\n"
            "# This may be; here.\n"
            "# This may be.\n"
            "# tersely: on\n"
            "# This may be.\n"
        )
        found = self.problems(text)
        self.assertEqual([line.split(" ")[0] for line in found], ["a.py:1:", "a.py:3:", "a.py:6:"])
        self.assertIn("[Semicolon]", found[1])

    def test_on_closes_every_open_off(self) -> None:
        text = (
            "# tersely: off[Modals] the block quotes a style guide\n"
            "# tersely: off[Semicolon] the block quotes a style guide\n"
            "# This may be; here.\n"
            "# tersely: on\n"
            "# This may be; here.\n"
        )
        self.assertEqual([line.split(" ")[0] for line in self.problems(text)], ["a.py:5:", "a.py:5:"])

    def test_directives_work_in_each_comment_syntax(self) -> None:
        cases = {
            "a.rs": "// tersely: ignore-next-line[Modals] the sample quotes a style guide\n// This may be.\n",
            "a.cpp": "// tersely: ignore-next-line[Modals] the sample quotes a style guide\n// This may be.\n",
            "a.toml": "# tersely: ignore-next-line[Modals] the sample quotes a style guide\n# This may be.\n",
            "a.tex": "% tersely: ignore-next-line[Modals] the sample quotes a style guide\n% This may be.\n",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.problems(text, name=name), [])

    def test_directives_work_when_only_some_lines_are_in_the_change(self) -> None:
        text = "# tersely: off[Modals] the block quotes a style guide\n# This may be.\n# tersely: on\n# This may be.\n"
        found = self.problems(text, {2, 4})
        self.assertEqual([line.split(" ")[0] for line in found], ["a.py:4:"])

    def test_each_invalid_directive_is_a_suppression_finding_and_suppresses_nothing(self) -> None:
        reason = "the sample quotes a style guide"
        cases = [
            f"# tersely: ignore[] {reason}\n",
            f"# tersely: ignore {reason}\n",
            f"# tersely: ignore[Modals,] {reason}\n",
            f"# tersely: ignore[NoSuchRule] {reason}\n",
            f"# tersely: ignore[Modals, NoSuchRule] {reason}\n",
            "# tersely: ignore[Modals]\n",
            "# tersely: ignore[Modals] two words\n",
            f"# tersely: ignore-next-line {reason}\n",
            "# tersely: ignore-next-line[Modals]\n",
            "# tersely: off[Modals]\n# tersely: on\n",
            f"# tersely: off {reason}\n# tersely: on\n",
            f"# tersely: off[Modals] {reason}\n",
            "# tersely: on\n",
            "# tersely: on[Modals] because of the sample here\n",
            "# tersely: on and some words\n",
            f"# tersely: ignore[Suppression] {reason}\n",
            f"# tersely: skip[Modals] {reason}\n",
            f"# tersely: ignore[modals] {reason}\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                found = self.problems(text + "# This may be.\n")
                self.assertTrue(any("[Suppression]" in line for line in found), found)
                self.assertTrue(any("[Modals]" in line for line in found), found)

    def test_an_invalid_directive_reports_on_its_own_line(self) -> None:
        found = self.problems("x = 1\n# tersely: off[Modals] the block quotes a style guide\ny = 2\n")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("a.py:2: [Suppression] "), found)

    def test_a_directive_is_not_checked_by_the_prose_rules(self) -> None:
        reason = "this may be wrong; it has colour and a caf\u00e9 and is long " + " ".join(["ab"] * 30)
        self.assertEqual(self.problems(f"# tersely: ignore[Banner] {reason}\n"), [])
        text = f"# tersely: ignore[Modals] {reason}\n# This is one.\n# Two is here.\n"
        self.assertEqual(self.problems(text), [])

    def test_a_directive_is_not_a_linter_exception_and_not_a_reason(self) -> None:
        self.assertEqual(self.problems("# tersely: ignore[Modals] the noqa sample quotes a tool\n"), [])
        text = "# tersely: ignore-next-line[Modals] the sample quotes a style guide\nx = 1  # noqa\n"
        found = self.problems(text)
        self.assertEqual(len(found), 1)
        self.assertIn("[ExceptionReason]", found[0])

    def test_a_directive_can_suppress_the_exception_rule(self) -> None:
        text = "# tersely: ignore-next-line[ExceptionReason] the tool wants no reason here\nx = 1  # noqa\n"
        self.assertEqual(self.problems(text), [])

    def test_a_docstring_line_is_not_a_directive(self) -> None:
        text = '"""Header.\ntersely: ignore[Modals]\n"""\n'
        self.assertEqual(self.problems(text), [])


class LineLengthTests(unittest.TestCase):
    def long(self, text: str, name: str = "a.py", config: Config | None = None) -> list[str]:
        return [p for p in findings.file_problems(name, text, None, config) if "[LineLength]" in p]

    def test_a_comment_line_longer_than_the_width_is_reported(self) -> None:
        self.assertEqual(self.long("# " + "a" * 118 + "\n"), [])
        found = self.long("# " + "ab " * 40 + "\n")
        self.assertEqual(found, ["a.py:1: [LineLength] a line of 121 columns, more than 120: break it"])
        self.assertEqual(len(self.long("int x;\n/// " + "ab " * 40 + "\n", "a.cpp")), 1)
        self.assertEqual(len(self.long('def f():\n    """' + "ab " * 40 + '"""\n')), 1)

    def test_a_line_that_a_break_cannot_shorten_is_not_reported(self) -> None:
        self.assertEqual(self.long("# https://example.com/" + "a" * 120 + "\n"), [])
        self.assertEqual(self.long("# See " + "a" * 119 + "\n"), [])
        self.assertEqual(self.long("    //" + "a" * 120 + "\n", "a.cpp"), [])

    def test_a_word_that_fits_on_a_line_of_its_own_is_reported(self) -> None:
        self.assertEqual(len(self.long("# See " + "ab " * 30 + "https://example.com/" + "a" * 50 + "\n")), 1)

    def test_a_comment_after_code_is_reported_only_if_the_comment_crosses_the_width(self) -> None:
        code = "x = " + " + ".join(["1"] * 40)
        self.assertEqual(self.long(code + "  # one two\n"), [])
        self.assertEqual(len(self.long("x = 1  # " + "ab " * 40 + "\n")), 1)
        self.assertEqual(len(self.long("int x;  // " + "ab " * 40 + "\n", "a.cpp")), 1)
        self.assertEqual(len(self.long("int x;  // " + "ab " * 40 + "\n", "a.go")), 1)

    def test_the_line_length_applies_to_line_length_and_line_break(self) -> None:
        self.assertEqual(len(self.long("# " + "ab " * 15 + "\n", config=Config(line_length=40))), 1)
        broken = "# One two three\n# four.\n"
        self.assertEqual(
            findings.file_problems("a.py", broken, None),
            ["a.py:1: [LineBreak] a sentence breaks before its line is full: join the next line to it"],
        )
        self.assertEqual(findings.file_problems("a.py", broken, None, Config(line_length=15)), [])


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
        with mock.patch.object(tersely_config, "git_root", return_value=None):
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


class ValeSetupTests(unittest.TestCase):
    def test_ini_checks_documents_only(self) -> None:
        text = cli.vale_ini_text("styles", "warning", "https://example.org/Tersely.zip")
        self.assertEqual(
            text,
            "StylesPath = styles\nMinAlertLevel = warning\nPackages = https://example.org/Tersely.zip\n\n"
            "[*.md]\nBasedOnStyles = Tersely\n",
        )
        self.assertNotIn("Grammars", text)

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
        self.assertEqual(findings.file_problems("a.py", block, None), [])
        unclosed = "# /// script\n# dependencies = [\n#   'a',\n# ]\nx = 1\n"
        self.assertNotEqual(findings.file_problems("a.py", unclosed, None), [])

    def test_lint_vale_leaves_out_the_files_that_exclude_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "docs").mkdir()
            for name in ("README.md", "docs/guide.md", "docs/LICENSE.md", "LICENSE"):
                (root / name).write_text("Text.\n", encoding="utf-8")
            (root / ".tersely.toml").write_text('exclude = ["*LICENSE*"]\n', encoding="utf-8")
            here = Path.cwd()
            os.chdir(root)
            self.addCleanup(os.chdir, here)
            targets = sorted(cli.vale_targets([]))
            self.assertEqual(targets, [".tersely.toml", "README.md", "docs/guide.md"])
            self.assertEqual(cli.vale_targets(["docs"]), ["docs/guide.md"])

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

    def write_repo_files(self, tmp: str, files: dict[str, str]) -> None:
        self.make_repo(tmp, None)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")

    def test_the_output_carries_rule_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 1)
            self.assertIn('bad.py:1: [Modals] the modal verb "should"', proc.stderr)

    def test_the_hook_output_carries_rule_ids_and_the_suppression_advice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, None)
            proc = run_lint_comments(tmp, "--hook", "claude", stdin="{}")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("bad.py:1: [Modals]", proc.stderr)
            self.assertIn("tersely: ignore[Rule] <reason>", proc.stderr)
            self.assertNotIn("leave the comment", proc.stderr)

    def test_directives_work_in_each_mode(self) -> None:
        text = "# tersely: ignore[Modals] the sample quotes a style guide\n# This should trigger.\nx = 1\n"
        text = text.replace("# tersely: ignore[Modals]", "# tersely: ignore-next-line[Modals]")
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {"bad.py": text})
            for argv in (("--all",), (), ("--hook", "claude"), ("--hook", "generic")):
                with self.subTest(argv=argv):
                    proc = run_lint_comments(tmp, *argv, stdin="{}")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stderr, "")

    def test_per_file_ignores_apply_to_the_matching_files_only(self) -> None:
        config = '[per-file-ignores]\n"bad.py" = ["Modals"]\n"sub/*" = ["Modals", "Semicolon"]\n'
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": config, "other.py": "# This should trigger; here.\n"})
            (Path(tmp) / "sub").mkdir()
            (Path(tmp) / "sub" / "c.py").write_text("# This should trigger; here.\n", encoding="utf-8")
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("bad.py", proc.stderr)
            self.assertNotIn("sub/c.py", proc.stderr)
            self.assertIn("other.py:1: [Modals]", proc.stderr)
            self.assertIn("other.py:1: [Semicolon]", proc.stderr)

    def test_per_file_ignores_work_in_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely.per-file-ignores]\n"*.py" = ["Modals"]\n')
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 0)

    def test_a_tersely_toml_takes_precedence_over_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp, '[tool.tersely]\nexclude = ["bad.py"]\n')
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 0)
            (Path(tmp) / ".tersely.toml").write_text("trailers = []\n", encoding="utf-8")
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 1)
            (Path(tmp) / ".tersely.toml").write_text('exclude = ["bad.py"]\n', encoding="utf-8")
            (Path(tmp) / "pyproject.toml").write_text("[tool.tersely\n", encoding="utf-8")
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 0)

    def test_the_configuration_has_one_loader_for_the_trailers_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / ".tersely.toml").write_text('trailers = ["Jira"]\n', encoding="utf-8")
            (Path(tmp) / "pyproject.toml").write_text('[tool.tersely]\ntrailers = ["Team"]\n', encoding="utf-8")
            old = Path.cwd()
            self.addCleanup(os.chdir, old)
            os.chdir(tmp)
            self.assertEqual(cli.configured_trailers(), frozenset({"jira"}))
            (Path(tmp) / ".tersely.toml").write_text('per-file-ignores = {"*.py" = ["Nope"]}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                cli.configured_trailers()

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
            'warn = "Modals"\n': "list of strings",
            'warn = ["NoSuchRule"]\n': 'unknown rule "NoSuchRule" in',
            'warn = ["Suppression"]\n': 'unknown rule "Suppression"',
            'line-length = "120"\n': "line-length",
            "line-length = 0\n": "positive integer",
            "line-length = true\n": "positive integer",
            "line-length = 1.5\n": "positive integer",
        }
        for text, message in cases.items():
            for name, body in ((".tersely.toml", text), ("pyproject.toml", "[tool.tersely]\n" + text)):
                with self.subTest(file=name, text=text), tempfile.TemporaryDirectory() as tmp:
                    self.write_repo_files(tmp, {name: body})
                    proc = run_lint_comments(tmp, "--all")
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
                proc = run_lint_comments(tmp, "--all")
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertNotIn("[Modals]", proc.stderr)
                self.assertIn("bad.py:1: [Semicolon]", proc.stderr)
                self.assertNotIn("bad.py:3", proc.stderr)
                self.assertNotIn("sub.py", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            config = 'ignore = ["Modals"]\n[per-file-ignores]\n"bad.py" = ["Semicolon"]\n'
            self.write_repo_files(tmp, {".tersely.toml": config, "bad.py": text})
            self.assertEqual(run_lint_comments(tmp, "--all").returncode, 0)

    def test_a_bad_configuration_in_hook_mode_goes_through_the_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": "unknown = 1\n"})
            first = run_lint_comments(tmp, "--hook", "claude", stdin="{}")
            self.assertEqual(first.returncode, 2, first.stderr)
            self.assertIn('unknown key "unknown"', first.stderr)
            again = run_lint_comments(tmp, "--hook", "claude", stdin='{"stop_hook_active": true}')
            self.assertEqual(again.returncode, 0, again.stderr)

    def test_warn_reports_a_rule_as_a_warning_that_does_not_fail(self) -> None:
        for name, body in (
            (".tersely.toml", 'warn = ["Modals"]\n'),
            ("pyproject.toml", '[tool.tersely]\nwarn = ["Modals"]\n'),
        ):
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                self.write_repo_files(tmp, {name: body})
                proc = run_lint_comments(tmp, "--all")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn('bad.py:1: warning: [Modals] the modal verb "should"', proc.stderr)
                (Path(tmp) / "bad.py").write_text("# This should trigger; here.\n", encoding="utf-8")
                proc = run_lint_comments(tmp, "--all")
                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn("bad.py:1: [Semicolon]", proc.stderr)
                self.assertIn("bad.py:1: warning: [Modals]", proc.stderr)

    def test_a_hook_does_not_show_or_fail_on_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": 'warn = ["Modals"]\n'})
            for mode in ("claude", "generic"):
                with self.subTest(mode=mode):
                    proc = run_lint_comments(tmp, "--hook", mode, stdin="{}")
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stderr, "")

    def test_ignore_wins_over_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(tmp, {".tersely.toml": 'ignore = ["Modals"]\nwarn = ["Modals"]\n'})
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")

    def test_line_length_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.write_repo_files(
                tmp, {".tersely.toml": "line-length = 30\n", "bad.py": "# One two three four five six seven.\n"}
            )
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("bad.py:1: [LineLength] a line of 36 columns, more than 30", proc.stderr)

    def test_list_rules_prints_each_rule_and_exits_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}
            env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **ceiling}
            runs = (
                run_lint_comments(tmp, "--list-rules", env_extra=ceiling),
                subprocess.run(
                    [sys.executable, "-m", "tersely.cli", "lint", "comments", "--list-rules"],
                    cwd=tmp,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                ),
            )
            for proc in runs:
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stderr, "")
                ids = [line.split(":", 1)[0] for line in proc.stdout.splitlines()]
                self.assertEqual(ids, [*rules.RULES, *rules.VALE_RULES])
                self.assertTrue(all(line.split(": ", 1)[1].strip() for line in proc.stdout.splitlines()))


class TagTests(unittest.TestCase):
    def rules_of(self, text: str, config: Config | None = None) -> list[tuple[int, str]]:
        return [(finding.line, finding.rule) for finding in findings.file_findings("a.hpp", text, None, config)]

    def test_a_line_tag_is_a_unit_of_its_own(self) -> None:
        text = "/// @overload\n/// Returns the value.\nint f();\n"
        self.assertEqual(self.rules_of(text), [])

    def test_an_unknown_tag_is_a_line_tag(self) -> None:
        text = "/// @whatever value\n/// Returns the value.\nint f();\n"
        self.assertEqual(self.rules_of(text), [])

    def test_a_paragraph_tag_starts_a_paragraph_that_continues(self) -> None:
        text = (
            "/// Returns the value.\n/// @param x the value that the function reads\n/// in each call.\nint f(int x);\n"
        )
        self.assertEqual(self.rules_of(text), [(2, "LineBreak")])

    def test_a_paragraph_tag_takes_an_indented_continuation(self) -> None:
        text = "/// @param x the value that the function reads\n///   in each call.\nint f(int x);\n"
        self.assertEqual(self.rules_of(text), [(1, "LineBreak")])

    def test_the_name_after_a_naming_tag_is_not_prose(self) -> None:
        # Twenty-five words after the name, so the sentence is too long only if the name counts.
        words = " ".join(["a"] * 25)
        text = f"/// @param x {words}.\nint f(int x);\n"
        self.assertEqual(self.rules_of(text), [])
        self.assertEqual(self.rules_of(f"/// x {words}.\nint f(int x);\n"), [(1, "SentenceLength")])

    def test_the_project_names_its_own_tags(self) -> None:
        text = "/// @contract name: the thing that the code\n/// holds.\nint f();\n"
        self.assertEqual(self.rules_of(text), [])
        self.assertEqual(self.rules_of(text, Config(paragraph_tags=["contract"])), [(1, "LineBreak")])
        overload = "/// @overload\n/// Returns the value.\nint f();\n"
        self.assertEqual(self.rules_of(overload, Config(paragraph_tags=["overload"])), [(1, "LineBreak")])

    def test_a_backslash_starts_only_a_known_tag(self) -> None:
        for tag in ("brief", "unknown"):
            text = f"/// \\{tag} the thing that the code\n/// holds.\nint f();\n"
            self.assertEqual(self.rules_of(text), [(1, "LineBreak")])

    def test_the_tags_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".tersely.toml").write_text('line-tags = ["@exposed"]\nparagraph-tags = ["contract"]\n')
            config = tersely_config.load_config(root)
            self.assertEqual((config.line_tags, config.paragraph_tags), (["exposed"], ["contract"]))
            (root / ".tersely.toml").write_text('line-tags = "exposed"\n')
            with self.assertRaises(ValueError):
                tersely_config.load_config(root)


MIT_HEAD = """\
# MIT License
#
# Copyright (c) 2026 Someone
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

x = 1
"""
APACHE_HEAD = """\
// Copyright 2026 Someone
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

int x;
"""
MIT_BLOCK = r"(?s)Permission is hereby granted.*?DEALINGS IN\s+THE\s+SOFTWARE\."
APACHE_BLOCK = r"(?s)Licensed under the Apache License.*?limitations under the License\."
COPYRIGHT_LINE = r"Copyright (\(c\) )?\d{4}.*"


class IgnoreTests(unittest.TestCase):
    def rules_of(self, name: str, text: str, config: Config | None = None) -> list[tuple[int, str]]:
        return [(finding.line, finding.rule) for finding in findings.file_findings(name, text, None, config)]

    def test_a_license_header_has_findings_without_a_block_ignore_and_none_with_one(self) -> None:
        for name, head, block in (("a.py", MIT_HEAD, MIT_BLOCK), ("a.cpp", APACHE_HEAD, APACHE_BLOCK)):
            with self.subTest(name=name):
                self.assertNotEqual(self.rules_of(name, head), [])
                config = Config(block_ignores=[block], token_ignores=[COPYRIGHT_LINE])
                self.assertEqual(self.rules_of(name, head, config), [])

    def test_the_examples_of_the_readme_are_the_patterns_that_these_tests_use(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        block = readme.split("```toml\nblock-ignores = [", 1)[1].split("]\n```", 1)[0]
        for pattern in (MIT_BLOCK, APACHE_BLOCK, COPYRIGHT_LINE):
            self.assertIn(f"'{pattern}'", block)

    def test_a_match_keeps_the_positions_of_the_other_findings(self) -> None:
        text = "# Skip this; text.\n# Keep this; text.\n"
        self.assertEqual(self.rules_of("a.py", text), [(1, "Semicolon"), (2, "Semicolon")])
        self.assertEqual(self.rules_of("a.py", text, Config(block_ignores=["Skip this; text."])), [(2, "Semicolon")])

    def test_a_token_ignore_blanks_only_the_match(self) -> None:
        text = "# This should work; here.\n"
        self.assertEqual(self.rules_of("a.py", text), [(1, "Modals"), (1, "Semicolon")])
        self.assertEqual(self.rules_of("a.py", text, Config(token_ignores=[r"\bshould\b"])), [(1, "Semicolon")])

    def test_a_block_pattern_needs_the_dotall_flag_to_cross_a_line(self) -> None:
        text = "# One; two.\n# Three; four.\n"
        both = [(1, "Semicolon"), (2, "Semicolon")]
        self.assertEqual(self.rules_of("a.py", text), both)
        self.assertEqual(self.rules_of("a.py", text, Config(block_ignores=[r"One.*four\."])), both)
        self.assertEqual(self.rules_of("a.py", text, Config(block_ignores=[r"(?s)One.*four\."])), [])

    def test_a_block_is_the_comment_lines_that_follow_each_other(self) -> None:
        text = "# One; two.\nx = 1\n# Three; four.\n"
        both = [(1, "Semicolon"), (3, "Semicolon")]
        self.assertEqual(self.rules_of("a.py", text, Config(block_ignores=[r"(?s)One.*four\."])), both)
        self.assertEqual(self.rules_of("a.py", text, Config(block_ignores=[r"(?s)One.*"])), [(3, "Semicolon")])

    def test_a_match_in_a_comment_after_code_blanks_the_comment_only(self) -> None:
        text = "x = 'should'  # should; here.\n"
        self.assertEqual(self.rules_of("a.py", text, Config(token_ignores=["should"])), [(1, "Semicolon")])

    def test_the_blanked_line_has_the_length_of_the_source_line(self) -> None:
        text = "x = 1  # Keep it, skip this, keep it.\n"
        config = Config(token_ignores=["skip this"])
        source = findings.read_source("a.py", text, config)
        assert source is not None
        self.assertEqual(source.lines, ["x = 1  # Keep it," + " " * 10 + ", keep it."])
        self.assertEqual(source.comments[1].text, "Keep it," + " " * 10 + ", keep it.")

    def test_the_patterns_are_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".tersely.toml").write_text("block-ignores = ['(?s)a.*b']\ntoken-ignores = ['x+']\n")
            config = tersely_config.load_config(root)
            self.assertEqual((config.block_ignores, config.token_ignores), (["(?s)a.*b"], ["x+"]))
            for text in (
                'block-ignores = "a"\n',
                "token-ignores = [1]\n",
                "block-ignores = ['(a']\n",
                "token-ignores = ['[']\n",
            ):
                (root / ".tersely.toml").write_text(text)
                with self.subTest(text=text), self.assertRaises(ValueError):
                    tersely_config.load_config(root)

    def test_an_invalid_pattern_is_a_configuration_error_that_goes_through_the_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / ".tersely.toml").write_text("block-ignores = ['(a']\n")
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn('invalid regular expression "(a" in block-ignores', proc.stderr)
            first = run_lint_comments(tmp, "--hook", "claude", stdin="{}")
            self.assertEqual(first.returncode, 2, first.stderr)
            again = run_lint_comments(tmp, "--hook", "claude", stdin='{"stop_hook_active": true}')
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertIn("invalid regular expression", again.stderr)


class ProseTests(unittest.TestCase):
    def prose_of(self, name: str, text: str, config: Config | None = None) -> prose.Prose:
        source = findings.read_source(name, text, config or Config())
        assert source is not None
        return prose.prose_lines(*source)

    def lines_of(self, name: str, text: str, config: Config | None = None) -> list[str]:
        return self.prose_of(name, text, config).lines

    def test_a_line_loses_its_leading_spaces_and_the_indent_records_them(self) -> None:
        text = "x = 1  # Do the work.\ny = 2\n# More text.\n"
        result = self.prose_of("a.py", text)
        self.assertEqual(result.lines, ["Do the work.", "", "More text."])
        self.assertEqual(result.indents, [9, 0, 2])

    def test_a_block_comment_keeps_the_columns_of_its_lines_in_the_indents(self) -> None:
        result = self.prose_of("a.cpp", "int x;  /* Do\n   * more. */\n")
        self.assertEqual(result.lines, ["Do", "more."])
        self.assertEqual(result.indents, [11, 5])

    def test_a_docstring_and_a_comment_after_code_are_prose(self) -> None:
        text = 'def f():\n    """Do the work."""\n    return 1  # Done.\n'
        self.assertEqual(self.lines_of("a.py", text), ["", "Do the work.", "Done."])

    def test_code_a_directive_a_license_line_and_a_non_comment_are_blank(self) -> None:
        text = (
            "# SPDX-License-Identifier: MIT\n"
            "# tersely: ignore-next-line[Modals] the sample quotes a style guide\n"
            "x = 1\n"
            "# ```\n"
            "#     code here\n"
            "# ```\n"
            "# REUSE-IgnoreStart\n"
        )
        self.assertEqual(self.lines_of("a.py", text), [""] * 7)

    def test_backticks_stay_double_quotes_become_backticks_and_a_linter_exception_is_blank(self) -> None:
        text = 'x = 1  # Use `foo` and "bar", noqa: E501 the reason stays.\n'
        result = self.prose_of("a.py", text)
        self.assertEqual(result.lines, ["Use `foo` and `bar`," + " " * 12 + "the reason stays."])

    def test_quotes_to_backticks_keeps_every_position(self) -> None:
        cases = (
            ('Use "a b" and "c".', "Use `a b` and `c`."),
            ('Keep `"a"` and "b".', 'Keep `"a"` and `b`.'),
            ('An unpaired " quote.', 'An unpaired " quote.'),
            ('Three "a" and " b.', 'Three `a` and " b.'),
            ('A "quote with `code` inside" ends.', "A `quote with  code  inside` ends."),
            ("No quote here.", "No quote here."),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(prose.quotes_to_backticks(text), expected)
                self.assertEqual(len(expected), len(text))

    def test_three_backticks_in_a_line_are_spaces(self) -> None:
        self.assertEqual(
            self.lines_of("a.py", "# The ```cpp block, then the ```text block.\n"),
            ["The    cpp block, then the    text block."],
        )

    def test_a_block_ignore_is_blank(self) -> None:
        text = "# Skip this.\n# Keep this.\n"
        self.assertEqual(self.lines_of("a.py", text, Config(block_ignores=["Skip this."])), ["", "Keep this."])

    def test_the_prose_has_one_line_for_each_line_of_the_source(self) -> None:
        for name, text in (("a.py", MIT_HEAD), ("a.cpp", APACHE_HEAD)):
            with self.subTest(name=name):
                result = self.prose_of(name, text)
                self.assertEqual(len(result.lines), len(text.splitlines()))
                self.assertEqual(len(result.indents), len(text.splitlines()))


@unittest.skipUnless(cli.find_vale(), "Vale is missing; run `tersely vale sync`")
class ValeColumnTests(unittest.TestCase):
    def alerts_of(self, name: str, text: str) -> list[prose.Alert]:
        source = findings.read_source(name, text, Config())
        assert source is not None
        vale = cli.find_vale()
        assert vale is not None
        return prose.vale_alerts(vale, cli.prepare_vale_styles(vale), {name: prose.prose_lines(*source)})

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
                self.assertEqual(lines[alert.line - 1][alert.column : alert.column + len("leave out")], "leave out")


def no_vale_env(tmp: str) -> dict[str, str]:
    """An environment where only git is on PATH and the cache of Tersely is empty."""
    bin_dir = Path(tmp) / "bin"
    bin_dir.mkdir(exist_ok=True)
    if not (bin_dir / "git").exists():
        (bin_dir / "git").symlink_to(shutil.which("git") or "git")
    return {"PATH": str(bin_dir), "XDG_CACHE_HOME": str(Path(tmp) / "cache")}


@unittest.skipUnless(cli.find_vale(), "Vale is missing; run `tersely vale sync`")
class ValeCommentTests(unittest.TestCase):
    def repo(self, tmp: str, files: dict[str, str]) -> None:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")

    def lint(self, tmp: str, *argv: str, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
        self.repo(tmp, files)
        return run_lint_comments(tmp, "--all", *argv, vale=True)

    def test_a_vale_finding_has_the_rule_id_the_path_and_the_line_of_the_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = "x = 1\ny = 2\nz = 3  # Do not leave out a step.\n"
            proc = self.lint(tmp, files={"a.py": text})
            self.assertEqual(proc.returncode, 1, proc.stderr)
            message = "An idiomatic phrasal verb: 'leave out'. Use the one verb that states the action."
            self.assertEqual(proc.stderr.splitlines(), [f"a.py:3: [PhrasalVerbs] {message}"])

    def test_the_level_warning_is_a_warning_and_a_suggestion_is_not_shown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": "# The file is read by the loader.\n# This is robust.\n"})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(
                proc.stderr.splitlines(),
                ["a.py:1: warning: [PassiveVoice] STE: passive voice. Name the agent and use the active voice."],
            )

    def test_backticks_double_quotes_code_and_license_lines_are_not_checked(self) -> None:
        text = (
            "# SPDX-License-Identifier: MIT\n"
            '# Do not "leave out" or `leave out` a step.\n'
            "# ```\n"
            "# leave out a step\n"
            "# ```\n"
            "x = 1  # noqa: E501 Do not read this.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": text})
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")

    def test_a_directive_the_ignore_keys_and_warn_control_a_vale_finding(self) -> None:
        text = "# tersely: ignore-next-line[PhrasalVerbs] the sample quotes a phrase\n# Do not leave out a step.\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.lint(tmp, files={"a.py": text}).returncode, 0)
        bad = "# Do not leave out a step.\n"
        cases = (
            ('ignore = ["PhrasalVerbs"]\n', 0, ""),
            ('[per-file-ignores]\n"a.*" = ["PhrasalVerbs"]\n', 0, ""),
            ('exclude = ["a.py"]\n', 0, ""),
            ('warn = ["PhrasalVerbs"]\n', 0, "a.py:1: warning: [PhrasalVerbs]"),
            ('per-file-ignores = {"b.*" = ["PhrasalVerbs"]}\n', 1, "a.py:1: [PhrasalVerbs]"),
        )
        for config, status, shown in cases:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                proc = self.lint(tmp, files={"a.py": bad, ".tersely.toml": config})
                self.assertEqual(proc.returncode, status, proc.stderr)
                self.assertIn(shown, proc.stderr)

    def test_a_block_ignore_skips_a_license_header_for_the_structural_checks_and_for_vale(self) -> None:
        # The semicolon is a structural finding, and `leave out` is a Vale finding.
        head = "# Permission; you may leave out this notice.\n# The authors; and so on.\nx = 1\n"
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(tmp, files={"a.py": head})
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("[PhrasalVerbs]", proc.stderr)
            self.assertIn("[Semicolon]", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            proc = self.lint(
                tmp, files={"a.py": head, ".tersely.toml": "block-ignores = ['(?s)Permission.*authors.*?\\.']\n"}
            )
            self.assertEqual((proc.returncode, proc.stderr), (0, ""))

    def test_a_license_header_has_findings_without_config_and_none_with_the_block_ignore(self) -> None:
        for name, head, block in (("a.py", MIT_HEAD, MIT_BLOCK), ("a.cpp", APACHE_HEAD, APACHE_BLOCK)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self.lint(tmp, files={name: head}).returncode, 1)
            with self.subTest(name=name, config=True), tempfile.TemporaryDirectory() as tmp:
                config = f"block-ignores = ['{block}']\ntoken-ignores = ['{COPYRIGHT_LINE}']\n"
                proc = self.lint(tmp, files={name: head, ".tersely.toml": config})
                self.assertEqual((proc.returncode, proc.stderr), (0, ""))

    def test_only_the_added_lines_are_checked_in_change_mode(self) -> None:
        env = {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@e",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@e",
        }
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": "# Do not leave out a step.\n"})
            subprocess.run(["git", "-C", tmp, "add", "."], check=True)
            subprocess.run(["git", "-C", tmp, "commit", "-qm", "init"], check=True, env={**os.environ, **env})
            (Path(tmp) / "a.py").write_text("# Do not leave out a step.\n# Do not carry on.\n", encoding="utf-8")
            proc = run_lint_comments(tmp, vale=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual([line.split(" ", 1)[0] for line in proc.stderr.splitlines()], ["a.py:2:"])
            hook = run_lint_comments(tmp, "--hook", "claude", stdin="{}", vale=True)
            self.assertEqual(hook.returncode, 2, hook.stderr)
            self.assertIn("a.py:2: [PhrasalVerbs]", hook.stderr)
            self.assertNotIn("a.py:1:", hook.stderr)

    def test_no_vale_skips_vale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": "# Do not leave out a step.\n"})
            proc = run_lint_comments(tmp, "--all")
            self.assertEqual((proc.returncode, proc.stderr), (0, ""))

    def test_the_vale_rules_are_known_to_directives_and_the_configuration(self) -> None:
        for rule in rules.VALE_RULES:
            self.assertIsNone(suppress.directive_error(f"tersely: ignore[{rule}] the sample quotes a phrase"))
        self.assertIsNotNone(suppress.directive_error("tersely: ignore[NoSuchRule] the sample quotes a phrase"))
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {".tersely.toml": 'warn = ["NoSuchRule"]\n'})
            self.assertEqual(run_lint_comments(tmp, "--all", vale=True).returncode, 2)

    def test_without_vale_the_structural_checks_run_and_one_note_is_printed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, {"a.py": "# Do not leave out a step; here.\n"})
            proc = run_lint_comments(tmp, "--all", vale=True, env_extra=no_vale_env(tmp))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            lines = proc.stderr.splitlines()
            self.assertEqual(len([line for line in lines if line.startswith("note:")]), 1, proc.stderr)
            self.assertIn("a.py:1: [Semicolon]", proc.stderr)
            self.assertNotIn("PhrasalVerbs", proc.stderr)
            hook = run_lint_comments(tmp, "--hook", "claude", stdin="{}", vale=True, env_extra=no_vale_env(tmp))
            self.assertEqual(hook.returncode, 2, hook.stderr)


class ValeRuleNameTests(unittest.TestCase):
    def test_the_vale_rules_are_the_rule_files_less_the_structural_ones(self) -> None:
        stems = {file.stem for file in (ROOT / "vale" / "Tersely").glob("*.yml")}
        self.assertLessEqual(set(rules.STRUCTURAL_VALE_RULES), stems)
        self.assertEqual(set(rules.VALE_RULES), stems - set(rules.STRUCTURAL_VALE_RULES))
        self.assertEqual(set(rules.VALE_DESCRIPTIONS), set(rules.VALE_RULES))
        self.assertFalse(set(rules.VALE_RULES) & set(rules.RULES))

    def test_directives_and_the_configuration_take_the_names_of_the_vale_rules(self) -> None:
        self.assertEqual(
            rules.SUPPRESSIBLE, [*(rule for rule in rules.RULES if rule != "Suppression"), *rules.VALE_RULES]
        )


if __name__ == "__main__":
    unittest.main()
