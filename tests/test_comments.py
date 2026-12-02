# SPDX-License-Identifier: MIT
"""The structural checks of comments."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tersely import config as tersely_config
from tersely.comments import changes, docs, extract, findings, rules
from tersely.config import Config
from tests.helpers import (
    ALLOW,
    APACHE_BLOCK,
    APACHE_HEAD,
    COPYRIGHT_LINE,
    FINDING,
    MIT_BLOCK,
    MIT_HEAD,
    ROOT,
    RULE_CASES,
    run_check,
    run_cli,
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
            self.assertEqual(findings.file_problems(name, text), [], name)

    def test_svelte_script_comments_checked(self) -> None:
        text = "<script>\n// This should trigger.\n</script>\n"
        probs = findings.file_problems("App.svelte", text)
        self.assertTrue(any("modal verb" in p for p in probs), probs)

    def test_marker_change_breaks_runs(self) -> None:
        text = '# The header note.\n"""Module docstring."""\n'
        self.assertEqual(findings.file_problems("mod.py", text), [])

    def test_sentence_end_before_digit_or_bracket(self) -> None:
        text = "// Wait for the response.\n// 20 ms is the upper bound.\n// *Note* follows.\n"
        self.assertEqual(findings.file_problems("a.rs", text), [])

    def test_multiline_rust_expect_reason_accepted(self) -> None:
        text = '#[expect(\n    clippy::too_many_lines,\n    reason = "single parser loop"\n)]\nfn f() {}\n'
        self.assertEqual(findings.file_problems("a.rs", text), [])

    def test_an_identifier_is_not_a_british_spelling(self) -> None:
        for name in ("ordered_neighbour_is_there", "neighbourCount", "ColourMap"):
            self.assertEqual(findings.file_problems("a.rs", f"// Call {name} first.\n"), [], name)
        self.assertEqual(len(findings.file_problems("a.rs", "// The Colour is red.\n")), 1)

    def test_month_may_not_flagged_as_modal(self) -> None:
        text = "// Released in May 2026.\n"
        self.assertEqual(findings.file_problems("a.rs", text), [])

    def test_sql_comment_statement_is_not_a_comment(self) -> None:
        text = "COMMENT ON TABLE t IS 'This should not trigger.';\n-- This should trigger.\n"
        probs = findings.file_problems("a.sql", text)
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
            probs = findings.file_problems(name, text)
            self.assertTrue(found, name)
            self.assertEqual(len(probs), len(found), (name, probs))

    def test_c_block_comment_in_h_file_is_not_reported(self) -> None:
        text = "/* A block comment on lines of its own. */\nint x;\n"
        self.assertEqual(findings.file_problems("a.h", text), [])
        self.assertEqual(len(findings.file_problems("a.hpp", text)), 1)

    def test_rust_allow_accepts_a_reason_on_its_line(self) -> None:
        attribute = f"#[{ALLOW}(dead_code)]"
        text = f"{attribute} // Kept for the FFI layer that loads it.\nfn f() {{}}\n"
        self.assertEqual(findings.file_problems("a.rs", text), [])
        bare = f"{attribute}\nfn f() {{}}\n"
        self.assertEqual(len(findings.file_problems("a.rs", bare)), 1)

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
                self.assertEqual(len(findings.file_problems(name, text)), 1, text)
        ok = "# Kept for the old API.\nx = 1  # noqa\n"
        self.assertEqual(findings.file_problems("a.py", ok), [])

    def test_rust_allow_check_runs_only_on_rust_files(self) -> None:
        text = f'x = "#[{ALLOW}(dead_code)]"\n'
        self.assertEqual(findings.file_problems("a.py", text), [])
        self.assertEqual(findings.file_problems("a.sh", text), [])
        self.assertEqual(len(findings.file_problems("a.rs", f"#[{ALLOW}(dead_code)]\nfn f() {{}}\n")), 1)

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
                probs = findings.file_problems(name, text)
                self.assertTrue(any("no reason" in p for p in probs), (name, text, probs))
        for name, text in {
            "a.ts": f"/* Kept for the old API. */\n// {directive}\nf();\n",
            "a.rs": f"/* Kept for the old API. */\n{attribute}\nfn f() {{}}\n",
            "a.ts ": f"/*** Kept for the old API. */\n// {directive}\nf();\n",
        }.items():
            self.assertEqual(findings.file_problems(name.strip(), text), [], name)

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
            probs = findings.file_problems("a.cpp", text)
            self.assertEqual(len(probs), 1, (text, probs))
            self.assertIn("use // comments", probs[0])
        self.assertEqual(findings.file_problems("a.cpp", "int f(/** x */ int y);\n"), [])

    def test_cpp_block_comment_before_code_on_its_line_is_not_reported(self) -> None:
        call = "void f() {\n  g(1,\n    /*required=*/{}, /*blocked=*/{});\n}\n"
        self.assertEqual(findings.file_problems("a.cpp", call), [])
        self.assertEqual(findings.file_problems("a.cpp", "/* A. */ int x;\n"), [])
        self.assertEqual(findings.file_problems("a.cpp", "int y = g(/* a\n   b */ 2);\n"), [])

    def test_cpp_block_comment_of_several_lines_is_reported_on_each_line(self) -> None:
        text = "/*\n * A block.\n */\nint x;\n"
        lines = [p.split(":")[1] for p in findings.file_problems("a.cpp", text) if "CppLineComment" in p]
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


class RuleDocTests(unittest.TestCase):
    def test_the_examples_of_each_structural_rule_are_true(self) -> None:
        self.assertEqual(set(docs.RULE_DOCS), set(rules.RULES))
        for rule, doc in docs.RULE_DOCS.items():
            with self.subTest(rule=rule):
                bad = {finding.rule for finding in findings.file_findings(doc.name, doc.bad)}
                self.assertIn(rule, bad)
                self.assertEqual(findings.file_findings(doc.name, doc.good), [])

    def test_rules_explains_a_structural_rule_and_a_vale_rule(self) -> None:
        proc = run_cli(".", "rules", "Sentence", "PassiveVoice")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Sentence (structural, error)", proc.stdout)
        self.assertIn("    x = 1  # the count", proc.stdout)
        self.assertIn("PassiveVoice (Vale, warning)", proc.stdout)
        self.assertIn("    The test gets run twice.", proc.stdout)
        self.assertEqual(run_cli(".", "rules", "NoSuchRule").returncode, 2)


class RuleIdTests(unittest.TestCase):
    def test_each_rule_has_a_case_and_the_case_reports_it(self) -> None:
        self.assertEqual(set(RULE_CASES), set(rules.RULES))
        for rule, (name, text) in RULE_CASES.items():
            with self.subTest(rule=rule):
                found = findings.file_problems(name, text)
                self.assertTrue(any(f"[{rule}]" in line for line in found), found)

    def test_every_finding_has_one_known_rule_id(self) -> None:
        for rule, (name, text) in RULE_CASES.items():
            for line in findings.file_problems(name, text):
                with self.subTest(rule=rule, line=line):
                    match = FINDING.match(line)
                    self.assertIsNotNone(match, line)
                    assert match is not None
                    self.assertIn(match.group(1), rules.RULES)

    def test_a_finding_needs_a_known_rule_id(self) -> None:
        with self.assertRaises(ValueError):
            rules.make_finding(1, "NoSuchRule", "message")

    def test_the_messages_keep_their_texts(self) -> None:
        found = findings.file_problems("a.py", "# One; two may.\n")
        self.assertEqual(
            found,
            [
                'a.py:1:12: error: [Modals] the modal verb "may": use can, will or must',
                "a.py:1:6: error: [Semicolon] a semicolon: write two sentences",
            ],
        )


class WordRuleCaseTests(unittest.TestCase):
    """Each rule of words reports its positive cases and none of its negative cases, in a comment."""

    def test_the_cases_of_each_rule_of_words(self) -> None:
        cases = json.loads((Path(__file__).parent / "word_cases.json").read_text(encoding="utf-8"))
        for rule, case in cases.items():
            for kind, expected in (("positive", True), ("negative", False)):
                for text in case[kind]:
                    with self.subTest(rule=rule, text=text):
                        found = findings.file_findings("a.py", f"x = 1\n# {text}\n")
                        self.assertEqual(any(f.rule == rule for f in found), expected)


class DirectiveTests(unittest.TestCase):
    def problems(self, text: str, name: str = "a.py") -> list[str]:
        return findings.file_problems(name, text)

    def unused_free(self, text: str) -> list[str]:
        """Returns the findings of the text, except the findings of directives that suppress nothing."""
        return [line for line in self.problems(text) if "[UnusedSuppression]" not in line]

    def test_a_directive_that_suppresses_nothing_is_reported(self) -> None:
        text = "# tersely: ignore-next-line[Modals, Semicolon] the sample quotes a style guide\n# This may be here.\n"
        self.assertEqual(
            self.problems(text),
            [
                (
                    "a.py:1:1: warning: [UnusedSuppression] tersely: ignore-next-line names Semicolon,"
                    " which has no finding here: remove it"
                )
            ],
        )
        off = Config(ignore=["Modals"])
        found = findings.file_problems(
            "a.py", "# tersely: ignore-next-line[Modals] it quotes a guide\n# This may be.\n", off
        )
        self.assertEqual(len(found), 1)
        self.assertIn("which the configuration disables", found[0])
        self.assertEqual(findings.file_problems("a.py", text, Config(ignore=["UnusedSuppression"])), [])

    def test_ignore_file_suppresses_its_rules_in_the_whole_file(self) -> None:
        text = (
            "x = 1\n# This may be here.\n# tersely: ignore-file[Modals] the file quotes a style guide\n# It might be.\n"
        )
        self.assertEqual(self.problems(text), [])
        self.assertEqual(len(self.problems(text.replace("Modals", "Semicolon"))), 3)

    def test_the_directives_can_be_turned_off(self) -> None:
        text = "# tersely: ignore-next-line[Modals] it quotes a style guide\n# This may be here.\n"
        self.assertEqual(self.problems(text), [])
        found = findings.file_problems("a.py", text, Config(use_directives=False))
        self.assertEqual([line.split("] ")[0].split("[")[1] for line in found], ["Modals"])

    def test_ignore_suppresses_its_rules_on_its_own_line_only(self) -> None:
        text = (
            "x = 1  # tersely: ignore[Modals] the sample quotes a style guide\n"
            "# tersely: ignore[Modals, Semicolon] the sample quotes a style guide\n"
            "# This may be; here.\n"
            "# This may be; here too.\n"
        )
        found = [line for line in self.problems(text) if "[UnusedSuppression]" not in line]
        self.assertEqual([line.split(" ")[0] for line in found], ["a.py:3:8:", "a.py:3:14:", "a.py:4:8:", "a.py:4:14:"])
        text = "# tersely: ignore[Modals] the sample quotes a style guide\n"
        self.assertEqual(self.unused_free(text), [])
        text = "x = 1  # tersely: ignore[Modals] the sample quotes a style guide\n"
        self.assertEqual(self.unused_free(text), [])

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
                "a.py:2:14: error: [Semicolon] a semicolon: write two sentences",
                'a.py:3:8: error: [Modals] the modal verb "may": use can, will or must',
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
        self.assertEqual([line.split(" ")[0] for line in found], ["a.py:1:8:", "a.py:3:14:", "a.py:6:8:"])
        self.assertIn("[Semicolon]", found[1])

    def test_on_closes_every_open_off(self) -> None:
        text = (
            "# tersely: off[Modals] the block quotes a style guide\n"
            "# tersely: off[Semicolon] the block quotes a style guide\n"
            "# This may be; here.\n"
            "# tersely: on\n"
            "# This may be; here.\n"
        )
        self.assertEqual([line.split(" ")[0] for line in self.problems(text)], ["a.py:5:8:", "a.py:5:14:"])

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
        self.assertTrue(found[0].startswith("a.py:2:1: error: [Suppression] "), found)

    def test_a_directive_is_not_checked_by_the_prose_rules(self) -> None:
        reason = "this may be wrong; it has colour and a caf\u00e9 and is long " + " ".join(["ab"] * 30)
        self.assertEqual(self.unused_free(f"# tersely: ignore[Banner] {reason}\n"), [])
        text = f"# tersely: ignore[Modals] {reason}\n# This is one.\n# Two is here.\n"
        self.assertEqual(self.unused_free(text), [])

    def test_a_directive_is_not_a_linter_exception_and_not_a_reason(self) -> None:
        self.assertEqual(self.unused_free("# tersely: ignore[Modals] the noqa sample quotes a tool\n"), [])
        text = "# tersely: ignore-next-line[Modals] the sample quotes a style guide\nx = 1  # noqa\n"
        found = self.unused_free(text)
        self.assertEqual(len(found), 1)
        self.assertIn("[ExceptionReason]", found[0])

    def test_the_exceptions_of_other_linters_need_a_reason(self) -> None:
        cases = {
            "a.py": "x = 1  # pylint: disable=invalid-name\n",
            "a.go": "var a = f() //nolint:errcheck\n",
            "b.go": "var b = g() // #nosec G104\n",
            "a.rb": "x = 1 # rubocop:disable Style/Foo\n",
            "a.js": "// istanbul ignore next\nf();\n",
        }
        for name, text in cases.items():
            found = findings.file_problems(name, text)
            self.assertTrue(any("[ExceptionReason]" in line for line in found), (name, found))
        reasoned = "x = 1  # pylint: disable=invalid-name the name follows the paper.\n"
        self.assertEqual(findings.file_problems("a.py", reasoned), [])

    def test_a_directive_can_suppress_the_exception_rule(self) -> None:
        text = "# tersely: ignore-next-line[ExceptionReason] the tool wants no reason here\nx = 1  # noqa\n"
        self.assertEqual(self.problems(text), [])

    def test_a_docstring_line_is_not_a_directive(self) -> None:
        text = '"""Header.\ntersely: ignore[Modals]\n"""\n'
        self.assertEqual([p for p in self.problems(text) if "[Suppression]" in p], [])


class LineLengthTests(unittest.TestCase):
    def long(self, text: str, name: str = "a.py", config: Config | None = None) -> list[str]:
        return [p for p in findings.file_problems(name, text, config) if "[LineLength]" in p]

    def test_a_comment_line_longer_than_the_width_is_reported(self) -> None:
        self.assertEqual(self.long("# " + "a" * 118 + "\n"), [])
        found = self.long("# " + "ab " * 40 + "\n")
        self.assertEqual(found, ["a.py:1:1: error: [LineLength] a line of 121 columns, more than 120: break it"])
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

    def test_a_span_in_backticks_is_one_unit(self) -> None:
        span = "`Ordered<IndexSet<cMachine, cPeriod>, cMachine>`."
        # The first word of the span fits on the first line, but the whole span does not.
        lines = ["# " + "ab " * 3 + "so its type is", "# " + span]
        broken = "\n".join(lines) + "\n"
        self.assertLess(len(lines[0]) + 1 + len(span.split()[0]), 60)
        self.assertGreater(len(lines[0]) + 1 + len(span), 60)
        self.assertEqual(findings.file_problems("a.py", broken, Config(line_length=60)), [])
        # A span that does not fit on a line of its own needs no break before it.
        joined = "# " + "ab " * 5 + span + "\n"
        self.assertEqual(self.long(joined, config=Config(line_length=45)), [])
        self.assertEqual(len(self.long(joined, config=Config(line_length=60))), 1)

    def test_the_line_length_applies_to_line_length_and_line_break(self) -> None:
        self.assertEqual(len(self.long("# " + "ab " * 15 + "\n", config=Config(line_length=40))), 1)
        broken = "# One two three\n# four.\n"
        self.assertEqual(
            findings.file_problems("a.py", broken),
            ["a.py:1:3: error: [LineBreak] a sentence breaks before its line is full: join the next line to it"],
        )
        self.assertEqual(findings.file_problems("a.py", broken, Config(line_length=15)), [])


class SentenceTests(unittest.TestCase):
    def rules_of(self, name: str, text: str, config: Config | None = None) -> list[tuple[int, str]]:
        found = findings.file_findings(name, text, config)
        return [(f.line, f.rule) for f in found if f.rule in ("Sentence", "Fragment")]

    def test_a_comment_ends_with_a_stop_after_code_too(self) -> None:
        self.assertEqual(self.rules_of("a.py", "x = 1  # the count\n"), [(1, "Sentence")])
        self.assertEqual(self.rules_of("a.py", "x = 1  # The count is one.\n"), [])
        self.assertEqual(self.rules_of("a.py", "x = 1\n# The count\n# is one\n"), [(3, "Sentence")])
        for stop in (".", "?", "!", ":", ".)", '."'):
            self.assertEqual(self.rules_of("a.py", f"x = 1\n# The count is one{stop}\n"), [], stop)

    def test_the_first_letter_can_be_small(self) -> None:
        self.assertEqual(self.rules_of("a.rs", "fn f() {}\n// fontTools reads the table.\n"), [])

    def test_a_stop_in_code_or_in_a_quotation(self) -> None:
        self.assertEqual(self.rules_of("a.py", "x = 1\n# Call `f.`\n"), [(2, "Sentence")])
        self.assertEqual(self.rules_of("a.py", 'x = 1\n# The rule matches "It is a rewrite."\n'), [])

    def test_the_reason_of_a_linter_exception_is_a_sentence(self) -> None:
        self.assertEqual(self.rules_of("a.py", "x = 1  # noqa: E501 the URL is long\n"), [(1, "Sentence")])
        self.assertEqual(self.rules_of("a.py", "x = 1  # noqa: E501 the URL is long.\n"), [])

    def test_a_list_after_a_colon_continues_the_sentence(self) -> None:
        lead = "fn f() {}\n// The header holds these fields:\n"
        self.assertEqual(self.rules_of("a.rs", lead + "// - The version\n// - The offset of the axes\n"), [])
        self.assertEqual(self.rules_of("a.rs", lead + "// - The version.\n// - The offset.\n"), [])
        mixed = lead + "// - The version\n// - The offset.\n// - The count\n"
        self.assertEqual(self.rules_of("a.rs", mixed), [(4, "Sentence")])

    def test_a_list_without_a_lead_in_holds_sentences(self) -> None:
        text = "fn f() {}\n// - The version\n// - The offset.\n"
        self.assertEqual(self.rules_of("a.rs", text), [(2, "Sentence")])

    def test_a_line_that_a_tool_reads_is_not_a_sentence(self) -> None:
        markers = [
            "//go:generate stringer -type=Pill",
            "//go:build linux",
            "// +build linux",
            "//line a.go:10",
            "//export Run",
            "/* eslint-env node */",
            "/* globals window, document */",
            "// falls through",
            "// -*- coding: utf-8 -*-",
            "// cspell:ignore tersely",
        ]
        for marker in markers:
            self.assertEqual(self.rules_of("a.go", f"var a = 1\n{marker}\nvar b = 2\n"), [], marker)
        self.assertEqual(self.rules_of("a.go", "var a = 1 // falls through\n"), [])
        self.assertEqual(self.rules_of("a.go", "var a = 1\n// Export the data\nvar b = 2\n"), [(2, "Sentence")])
        self.assertEqual(
            self.rules_of("a.go", "var a = 1\n// The case falls through to the next one\n"), [(2, "Sentence")]
        )

    def test_a_line_that_ends_with_a_stop_ends_a_sentence_for_the_layout(self) -> None:
        # Vale reads `problem.rs. A stretch` as one sentence, and the layout must not join the two lines.
        text = "x = 1\n# The bound is in src/fit/problem.rs.\n# A stretch is narrow.\n"
        self.assertEqual(findings.file_problems("a.py", text), [])
        self.assertEqual(len(findings.file_problems("a.py", "x = 1\n# The bound is\n# in a file.\n")), 1)

    def test_a_line_that_a_tool_reads_breaks_no_line_of_prose(self) -> None:
        text = "int a;\n// --8<-- [start:entities]\nint b;\n// The cache holds one entry.\n// --8<-- [end:entities]\n"
        self.assertEqual(findings.file_problems("a.cpp", text), [])

    def test_a_url_can_end_a_sentence_without_a_stop(self) -> None:
        self.assertEqual(self.rules_of("a.py", "x = 1\n# See https://example.com/a\n"), [])
        self.assertEqual(self.rules_of("a.py", "x = 1\n# See <https://example.com/a>\n"), [])
        self.assertEqual(self.rules_of("a.py", "x = 1\n# See the site example.com\n"), [(2, "Sentence")])

    def test_an_annotation_is_a_paragraph_tag(self) -> None:
        for note in ("TODO: fix the parser", "TODO(lynth): fix the parser", "FIXME: the parser is slow"):
            self.assertEqual(self.rules_of("a.py", f"x = 1\n# {note}\n"), [(2, "Sentence")], note)
            self.assertEqual(self.rules_of("a.py", f"x = 1\n# {note}.\n"), [], note)
        self.assertEqual(self.rules_of("a.py", "x = 1\n# Todo: fix it.\n"), [(2, "Fragment")])
        line = Config(line_tags=["TODO:"])
        self.assertEqual(self.rules_of("a.py", "x = 1\n# TODO: fix the parser\n", line), [])

    def test_the_output_of_a_go_example_is_code(self) -> None:
        text = "package a\n\nfunc ExampleRun() {\n\tRun()\n\t// Output:\n\t// hello world\n}\n"
        self.assertEqual(self.rules_of("a_test.go", text), [])
        self.assertNotEqual(self.rules_of("a.go", text), [])

    def test_a_label_that_a_tool_writes_or_reads_is_not_a_sentence(self) -> None:
        cases = {
            "a.cpp": "namespace x {\nint y;\n}  // namespace x\n#ifdef A\n#endif  // A\n",
            "a.yml": "steps:\n  - uses: a/b@" + "0" * 40 + "  # v1.2.3\n",
            "b.cpp": "void f(int /*count*/);\nint g(/* a\n   b */ 2);\n",
            "c.cpp": "int y;\n// --8<-- [start:y]\nint z;\n// NOLINTEND(rule)\n",
        }
        for name, text in cases.items():
            self.assertEqual(self.rules_of(name, text), [], name)
        self.assertEqual(self.rules_of("a.cpp", "int y;  /* the count */\n"), [(1, "Sentence")])

    def test_a_fragment_before_a_colon_or_after_a_parenthesis_or_a_conjunction(self) -> None:
        code = "x = 1\n"
        self.assertEqual(self.rules_of("a.py", code + "# No message: the runner reports it.\n"), [(2, "Fragment")])
        self.assertEqual(self.rules_of("a.py", code + "# The range is borrowed.\n# (A view) too.\n"), [(3, "Fragment")])
        self.assertEqual(self.rules_of("a.py", code + "# The range is borrowed. And contiguous.\n"), [(2, "Fragment")])
        clause = code + "# This is not state: the views read it.\n"
        self.assertEqual(self.rules_of("a.py", clause), [])
        self.assertEqual(self.rules_of("a.py", clause, Config(fragment_words=4)), [(2, "Fragment")])

    def test_the_opening_phrase_of_a_doc_comment_or_a_file_header_can_be_a_fragment(self) -> None:
        self.assertEqual(self.rules_of("a.rs", "fn f() {}\n/// Contract: ref_not_empty.\nfn g() {}\n"), [])
        self.assertEqual(self.rules_of("a.py", "# Usage: run it.\nx = 1\n"), [])
        self.assertEqual(self.rules_of("a.py", "x = 1\n# Usage: run it.\n"), [(2, "Fragment")])

    def test_a_fragment_is_a_suggestion_and_the_rest_are_errors(self) -> None:
        found = findings.file_findings("a.py", "x = 1  # no message: the runner reports it\n")
        self.assertEqual(
            sorted((f.rule, f.severity) for f in found), [("Fragment", "suggestion"), ("Sentence", "error")]
        )

    def test_the_configuration_sets_the_words_of_a_fragment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".tersely.toml").write_text("fragment-words = 4\n")
            self.assertEqual(tersely_config.load_config(root).fragment_words, 4)
            for wrong in ("-1", "true", '"4"'):
                (root / ".tersely.toml").write_text(f"fragment-words = {wrong}\n")
                with self.assertRaises(ValueError):
                    tersely_config.load_config(root)

    def test_markdown_gets_the_sentence_check_and_a_heading_is_no_sentence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text("# A heading\n\n- An item\n", encoding="utf-8")
            Path(tmp, "a.py").write_text("x = 1  # the count\n", encoding="utf-8")
            proc = run_check(tmp, "--min-severity", "suggestion")
            self.assertEqual(
                [line.split(" ")[0] for line in proc.stdout.splitlines() if "[Sentence]" in line],
                ["a.md:3:3:", "a.py:1:10:"],
            )


class TagTests(unittest.TestCase):
    def rules_of(self, text: str, config: Config | None = None) -> list[tuple[int, str]]:
        return [(finding.line, finding.rule) for finding in findings.file_findings("a.hpp", text, config)]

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

    def test_the_terms_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".tersely.toml").write_text('[terms]\nrow = ["record", "entry"]\n')
            self.assertEqual(tersely_config.load_config(root).terms, {"row": ["record", "entry"]})
            wrong = (
                'terms = ["row"]\n',
                '[terms]\nrow = "record"\n',
                '[terms]\nrow = ["record"]\ncell = ["Record"]\n',
                '[terms]\nrow = ["record"]\nrecord = ["entry"]\n',
                '[terms]\nrow = [" "]\n',
            )
            for text in wrong:
                (root / ".tersely.toml").write_text(text)
                with self.assertRaises(ValueError, msg=text):
                    tersely_config.load_config(root)

    def test_the_tags_in_the_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".tersely.toml").write_text('line-tags = ["@exposed"]\nparagraph-tags = ["contract"]\n')
            config = tersely_config.load_config(root)
            self.assertEqual((config.line_tags, config.paragraph_tags), (["exposed"], ["contract"]))
            (root / ".tersely.toml").write_text('line-tags = "exposed"\n')
            with self.assertRaises(ValueError):
                tersely_config.load_config(root)
            (root / ".tersely.toml").write_text('line-tags = ["Guide:"]\nparagraph-tags = ["cause:"]\n')
            config = tersely_config.load_config(root)
            self.assertEqual((config.line_tags, config.paragraph_tags), (["Guide:"], ["cause:"]))
            for wrong in ("Two words:", "Guide::", ":"):
                (root / ".tersely.toml").write_text(f'line-tags = ["{wrong}"]\n')
                with self.assertRaises(ValueError, msg=wrong):
                    tersely_config.load_config(root)

    def test_a_label_that_ends_with_a_colon_is_a_tag_of_its_case(self) -> None:
        config = Config(line_tags=["Guide:"], paragraph_tags=["cause:", "Returns:"])
        lines = [
            "int x;",
            "/// Returns the size.",
            "/// Guide: guide/x.md",
            "int size();",
            "// cause: An interval is the source of a column",
            "// that does not hold an integer",
            "/// Returns: A reference to this expression.",
            "int z();",
        ]
        text = "\n".join(lines) + "\n"
        self.assertEqual(self.rules_of(text, config), [(5, "LineBreak"), (6, "Sentence")])
        found = self.rules_of("int x;\n// guide: guide/x.md\nint y;\n", config)
        self.assertIn((2, "Sentence"), found)


class IgnoreTests(unittest.TestCase):
    def rules_of(self, name: str, text: str, config: Config | None = None) -> list[tuple[int, str]]:
        return [(finding.line, finding.rule) for finding in findings.file_findings(name, text, config)]

    def test_a_license_header_has_findings_without_a_block_ignore_and_none_with_one(self) -> None:
        for name, head, block in (("a.py", MIT_HEAD, MIT_BLOCK), ("a.cpp", APACHE_HEAD, APACHE_BLOCK)):
            with self.subTest(name=name):
                self.assertNotEqual(self.rules_of(name, head), [])
                config = Config(block_ignores=[block], token_ignores=[COPYRIGHT_LINE])
                self.assertEqual(self.rules_of(name, head, config), [])

    def test_the_examples_of_the_documents_are_the_patterns_that_these_tests_use(self) -> None:
        readme = (ROOT / "docs" / "configuration.md").read_text(encoding="utf-8")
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

    def test_an_invalid_pattern_is_a_configuration_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / ".tersely.toml").write_text("block-ignores = ['(a']\n")
            proc = run_check(tmp)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn('invalid regular expression "(a" in block-ignores', proc.stderr)


if __name__ == "__main__":
    unittest.main()
