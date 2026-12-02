# SPDX-License-Identifier: MIT
"""The findings of each file."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from tersely.comments.checks import (
    DIRECTIVE,
    RUST_ALLOW,
    SPAN,
    Tags,
    has_reason,
    line_breaks,
    long_lines,
    long_sentences,
    sentence_findings,
    word_findings,
)
from tersely.comments.classify import BANNER_LINE, COMMENTED_CODE, Classified, blocks, classify, mark_code
from tersely.comments.extract import Comment, comments_of, matches, ts_language_of
from tersely.comments.ignores import blank_ignored
from tersely.comments.prose import read_prose
from tersely.comments.rules import Finding, make_finding, with_severity
from tersely.comments.suppress import directive_lines, settle, suppressions
from tersely.config import Config
from tersely.document import View
from tersely.output import format_text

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
    """The comments and the lines of a file, with the text that the configuration skips blanked.
    It also holds which comment text is prose."""

    comments: dict[int, Comment]
    lines: list[str]
    directives: set[int]
    classified: Classified


def read_source(path: str, text: str, config: Config) -> Source | None:
    """Returns the comments of the file, or None if the file has no comments that Tersely reads."""
    comments = comments_of(config.kind(path), text)
    if comments is None:
        return None
    lines = text.splitlines()
    if config.kind(path).endswith("_test.go"):
        mark_example_output(comments)
    mark_code(comments)
    blank_ignored(comments, lines, config.block_ignores, config.token_ignores)
    directives = set(directive_lines(comments))
    tags = Tags(frozenset(config.line_tags), frozenset(config.paragraph_tags))
    classified = classify(lines, comments, directives, tags)
    return Source(comments, lines, directives, classified)


# In a Go example test, `go test` compares the comment lines after this line with the output of the example.
GO_OUTPUT = re.compile(r"\s*(?:Unordered output|Output):")


def mark_example_output(comments: dict[int, Comment]) -> None:
    """Marks the expected output of each Go example as code, from its `Output:` line to the end of the comment."""
    inside = False
    for number in sorted(comments):
        comment = comments[number]
        inside = (inside and number - 1 in comments) or bool(GO_OUTPUT.match(comment.text))
        if inside and not comment.after_code:
            comments[number] = replace(comment, code=True)


# The name that opens a Go doc comment, after an optional article, as in `// A Block holds a run of text.`.
FIRST_WORD = re.compile(r"\s*(?:(?:A|An|The)\s+)?(\w+)")


def go_doc_names(lines: list[str], comments: dict[int, Comment]) -> set[tuple[int, int]]:
    """Returns the line and the column, from 1, of each name that opens a Go doc comment.
    Go asks a doc comment to start with the name that the declaration below it declares, after an optional article.
    Its tools read that name.
    So the name is not a name of code outside backticks."""
    found = set()
    for block in blocks(lines, comments):
        first = comments[block[0]]
        if first.after_code or block[-1] >= len(lines):
            continue
        word = FIRST_WORD.match(first.text)
        declaration = lines[block[-1]]
        if word and re.search(rf"\b{re.escape(word.group(1))}\b", declaration):
            line = lines[block[0] - 1]
            column = line.find(word.group(1), line.find(first.marker) + len(first.marker))
            found.add((block[0], column + 1))
    return found


def source_findings(
    path: str, source: Source, view: View, config: Config, alerts: list[Finding] | None = None
) -> list[Finding]:
    """Returns the findings of the structural checks and the Vale findings `alerts` of a file.
    `view` is the prose of the file as Vale reads it.
    A directive, `select`, `ignore` and `per-file-ignores` apply to both."""
    comments, lines, directives, classified = source
    kind = config.kind(path)
    rust = ts_language_of(kind) == "rust"
    directive_list, problems = suppressions(comments, sorted(directives))
    # A directive is not prose and not a reason, so the checks below do not see it.
    seen = {number: comment for number, comment in comments.items() if number not in directives}
    found: list[Finding] = list(alerts or [])
    if ts_language_of(kind) == "go":
        names = go_doc_names(lines, comments)
        found = [f for f in found if not (f.rule == "CodeName" and (f.line, f.column) in names)]
    for number in range(1, len(lines) + 1):
        comment = comments.get(number)
        cpp_block = comment and comment.marker in ("/*", "/**", "/*!") and matches(kind, CPP)
        if cpp_block and block_alone(lines[number - 1]):
            found.append(
                make_finding(number, "CppLineComment", "a /* */ comment on lines of its own in C++: use // comments")
            )
        comment = seen.get(number)
        if comment:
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
    for number, reason in sorted(classified.not_prose.items()):
        if reason == BANNER_LINE:
            found.append(make_finding(number, "Banner", "a banner comment"))
        elif reason == COMMENTED_CODE:
            found.append(make_finding(number, "CommentedOutCode", "a comment that looks like commented-out code"))
    found += word_findings(view.units)
    found += long_sentences(view.units)
    found += line_breaks(view.units, lines, config.line_length, layout=True)
    found += long_lines(lines, seen, config.line_length)
    found += sentence_findings(view.units, view.lists, config.fragment_words)
    found = settle(found, directive_list, problems, lambda rule: config.rule_enabled(path, rule), config.use_directives)
    return sorted(set(found))


def source_view(path: str, source: Source, vale: tuple[str, Path] | None = None) -> View:
    """Returns the prose of the comments of a file as Vale reads it.
    Without `vale`, it finds the binary of `tersely-vale` and the rules.
    Raise `RuntimeError` if `tersely-vale` fails."""
    if vale is None:
        from tersely.check import vale_of

        vale = vale_of()
    return read_prose(vale, {path: source.classified.segments})[0][path]


def file_findings(path: str, text: str, config: Config | None = None) -> list[Finding]:
    """Returns the findings of the structural checks on a file."""
    config = config or Config()
    source = read_source(path, text, config)
    return [] if source is None else source_findings(path, source, source_view(path, source), config)


def file_problems(path: str, text: str, config: Config | None = None) -> list[str]:
    """Returns each finding of the structural checks on a file as a line of text output."""
    config = config or Config()
    return [format_text(path, with_severity(finding, config.severity)) for finding in file_findings(path, text, config)]


def check(
    root: Path,
    paths: Iterable[str],
    config: Config,
    vale: tuple[str, Path] | None = None,
    texts: dict[str, str] | None = None,
) -> list[tuple[str, Finding]]:
    """Returns the findings of the comments of the files, at the severities of the configuration.
    `vale` is the binary of `tersely-vale` and the `StylesPath` that holds the Tersely rules, or None to find them.
    `texts` gives the text of a path that Tersely does not read from disk, such as standard input.
    Raise `RuntimeError` if Vale fails."""
    sources: dict[str, Source] = {}
    for path in sorted(paths):
        if matches(path, config.exclude):
            continue
        text = (texts or {}).get(path)
        if text is None:
            file = root / path
            if not file.is_file():
                continue
            data = file.read_bytes()
            if b"\0" in data:
                continue
            text = data.decode("utf-8", "replace")
        source = read_source(path, text, config)
        if source is not None:
            sources[path] = source
    if vale is None:
        from tersely.check import vale_of

        vale = vale_of()
    views, alerts = read_prose(
        vale, {path: source.classified.segments for path, source in sources.items()}, config.terms
    )
    return [
        (path, with_severity(finding, config.severity))
        for path, source in sources.items()
        for finding in source_findings(path, source, views[path], config, alerts.get(path))
    ]
