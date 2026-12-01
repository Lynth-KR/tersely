# SPDX-License-Identifier: MIT
"""The findings of each file."""

from __future__ import annotations

import re
from pathlib import Path

from tersely.comments.checks import (
    DIRECTIVE,
    RUST_ALLOW,
    SPAN,
    has_reason,
    line_breaks,
    line_problems,
    long_lines,
    long_sentences,
)
from tersely.comments.extract import comments_of, matches, ts_language_of
from tersely.comments.rules import Finding, make_finding
from tersely.comments.suppress import directive_lines, suppressions
from tersely.config import Config

CPP = ["*.hpp", "*.cpp", "*.cc", "*.cxx", "*.hh", "*.hxx"]


BLOCK_COMMENT = re.compile(r"/\*.*?\*/|/\*.*$")


def block_alone(raw: str) -> bool:
    """Tells whether a line of a /* */ comment holds no code.
    A /* */ comment inside a line of code, such as a parameter's name, has no // form.
    A line inside a comment of several lines holds code only after its closing */."""
    if "/*" not in raw:
        return "*/" not in raw or not raw.rsplit("*/", 1)[1].strip()
    return not BLOCK_COMMENT.sub("", raw).strip()


def file_findings(path: str, text: str, added: set[int] | None, config: Config | None = None) -> list[Finding]:
    config = config or Config()
    comments = comments_of(path, text)
    if comments is None:
        return []
    lines = text.splitlines()
    rust = ts_language_of(path) == "rust"
    numbers = range(1, len(lines) + 1) if added is None else sorted(added)
    suppressed, problems = suppressions(comments, directive_lines(comments))
    # A directive is not prose and not a reason, so the checks below do not see it.
    directives = set(directive_lines(comments))
    seen = {number: comment for number, comment in comments.items() if number not in directives}
    found: list[Finding] = []
    for number in numbers:
        if number > len(lines):
            continue
        comment = comments.get(number)
        if comment and comment.marker in ("/*", "/**", "/*!") and matches(path, CPP) and block_alone(lines[number - 1]):
            found.append(
                make_finding(number, "CppLineComment", "a /* */ comment on lines of its own in C++: use // comments")
            )
        comment = seen.get(number)
        if comment:
            found += [make_finding(number, rule, message) for rule, message in line_problems(comment)]
            clean_text = SPAN.sub(" CODE ", comment.text)
            directive = DIRECTIVE.search(clean_text)
            if directive and not has_reason(seen, number, DIRECTIVE.sub("", clean_text)):
                found.append(
                    make_finding(
                        number,
                        "ExceptionReason",
                        f'the linter exception "{directive.group()}" has no reason next to it',
                    )
                )
        line = lines[number - 1]
        if rust and RUST_ALLOW.search(line):
            attr_block = "\n".join(lines[number - 1 : min(len(lines), number + 5)]).split("]", 1)[0]
            if "reason" not in attr_block and not has_reason(seen, number, comment.text if comment else ""):
                found.append(
                    make_finding(number, "ExceptionReason", "a Rust allow or expect attribute has no reason next to it")
                )
    found += long_sentences(seen, added)
    found += line_breaks(lines, seen, added, config.line_length)
    found += long_lines(lines, seen, added, config.line_length)
    ignored = set(config.ignore) | {
        rule for glob, rules in config.per_file_ignores.items() if matches(path, [glob]) for rule in rules
    }
    found = [f for f in found if f.rule not in ignored and f.rule not in suppressed.get(f.line, ())]
    found += [f for f in problems if added is None or f.line in added]
    return sorted(set(found))


def format_finding(path: str, finding: Finding, config: Config) -> str:
    """A finding of a rule in `warn` of the configuration is a warning, and its line says so."""
    if finding.rule in config.warn:
        return f"{path}:{finding.line}: warning: [{finding.rule}] {finding.message}"
    return f"{path}:{finding}"


def file_problems(path: str, text: str, added: set[int] | None, config: Config | None = None) -> list[str]:
    config = config or Config()
    return [format_finding(path, finding, config) for finding in file_findings(path, text, added, config)]


def check(root: Path, paths: dict[str, set[int] | None], config: Config) -> tuple[list[str], list[str]]:
    """Returns the errors and the warnings of the files."""
    errors: list[str] = []
    warnings: list[str] = []
    for path, added in sorted(paths.items()):
        file = root / path
        if matches(path, config.exclude) or not file.is_file() or added == set():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        for finding in file_findings(path, data.decode("utf-8", "replace"), added, config):
            (warnings if finding.rule in config.warn else errors).append(format_finding(path, finding, config))
    return errors, warnings
