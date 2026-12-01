# SPDX-License-Identifier: MIT
"""The findings of each file."""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from tersely.comments.checks import (
    DIRECTIVE,
    RUST_ALLOW,
    SPAN,
    Tags,
    has_reason,
    line_breaks,
    line_problems,
    long_lines,
    long_sentences,
)
from tersely.comments.extract import Comment, comments_of, matches, ts_language_of
from tersely.comments.ignores import blank_ignored
from tersely.comments.prose import prose_lines, vale_findings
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


class Source(NamedTuple):
    """The comments and the lines of a file, with the text that the configuration skips blanked."""

    comments: dict[int, Comment]
    lines: list[str]
    directives: set[int]


def read_source(path: str, text: str, config: Config) -> Source | None:
    """Returns the comments of the file, or None if the file has no comments that Tersely reads."""
    comments = comments_of(path, text)
    if comments is None:
        return None
    lines = text.splitlines()
    blank_ignored(comments, lines, config.block_ignores, config.token_ignores)
    return Source(comments, lines, set(directive_lines(comments)))


def source_findings(
    path: str, source: Source, added: set[int] | None, config: Config, alerts: list[Finding] | None = None
) -> list[Finding]:
    """Returns the findings of the structural checks and the Vale findings `alerts` of a file.
    A directive, `ignore`, `per-file-ignores` and `added` apply to both."""
    comments, lines, directives = source
    rust = ts_language_of(path) == "rust"
    numbers = range(1, len(lines) + 1) if added is None else sorted(added)
    suppressed, problems = suppressions(comments, sorted(directives))
    # A directive is not prose and not a reason, so the checks below do not see it.
    seen = {number: comment for number, comment in comments.items() if number not in directives}
    tags = Tags(frozenset(config.line_tags), frozenset(config.paragraph_tags))
    found: list[Finding] = [alert for alert in alerts or [] if added is None or alert.line in added]
    for number in numbers:
        if number > len(lines):
            continue
        comment = comments.get(number)
        cpp_block = comment and comment.marker in ("/*", "/**", "/*!") and matches(path, CPP)
        if cpp_block and block_alone(lines[number - 1]):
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
    found += long_sentences(seen, added, tags)
    found += line_breaks(lines, seen, added, config.line_length, tags)
    found += long_lines(lines, seen, added, config.line_length)
    ignored = set(config.ignore) | {
        rule for glob, rules in config.per_file_ignores.items() if matches(path, [glob]) for rule in rules
    }
    found = [f for f in found if f.rule not in ignored and f.rule not in suppressed.get(f.line, ())]
    found += [f for f in problems if added is None or f.line in added]
    return sorted(set(found))


def file_findings(path: str, text: str, added: set[int] | None, config: Config | None = None) -> list[Finding]:
    """Returns the findings of the structural checks on a file."""
    config = config or Config()
    source = read_source(path, text, config)
    return [] if source is None else source_findings(path, source, added, config)


def is_warning(finding: Finding, config: Config) -> bool:
    return finding.warning or finding.rule in config.warn


def format_finding(path: str, finding: Finding, config: Config) -> str:
    """A finding of a rule in `warn` of the configuration, or of a Vale rule at the level warning, is a warning."""
    if is_warning(finding, config):
        return f"{path}:{finding.line}: warning: [{finding.rule}] {finding.message}"
    return f"{path}:{finding}"


def file_problems(path: str, text: str, added: set[int] | None, config: Config | None = None) -> list[str]:
    config = config or Config()
    return [format_finding(path, finding, config) for finding in file_findings(path, text, added, config)]


def check(
    root: Path,
    paths: dict[str, set[int] | None],
    config: Config,
    vale: tuple[str, Path] | None = None,
) -> tuple[list[str], list[str]]:
    """Returns the errors and the warnings of the files.
    `vale` is the Vale binary and the StylesPath that holds the Tersely rules, or None to skip Vale.
    Raise RuntimeError if Vale fails."""
    sources: dict[str, Source] = {}
    for path, added in sorted(paths.items()):
        file = root / path
        if matches(path, config.exclude) or not file.is_file() or added == set():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        source = read_source(path, data.decode("utf-8", "replace"), config)
        if source is not None:
            sources[path] = source
    alerts: dict[str, list[Finding]] = {}
    if vale is not None:
        prose = {path: prose_lines(*source) for path, source in sources.items()}
        alerts = vale_findings(*vale, prose)
    errors: list[str] = []
    warnings: list[str] = []
    for path, source in sources.items():
        for finding in source_findings(path, source, paths[path], config, alerts.get(path)):
            (warnings if is_warning(finding, config) else errors).append(format_finding(path, finding, config))
    return errors, warnings
