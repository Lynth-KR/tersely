# SPDX-License-Identifier: MIT
"""The prose and structure checks of the comments of a file."""

from __future__ import annotations

import re
from dataclasses import dataclass

from tersely.comments.extract import Comment
from tersely.comments.rules import Finding, make_finding

MAX_WORDS = 25

LICENSE = re.compile(r"SPDX-License-Identifier:|SPDX-FileCopyrightText:|REUSE-Ignore(Start|End)")
SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r'"[^"]*"')
MODAL = re.compile(r"\b(?:[Ss]hould|[Ww]ould|may|[Mm]ight|[Cc]ould|[Ss]hall)\b")
BRITISH = re.compile(
    r"\b(\w*(colour|flavour|behaviour|favour|honour|labour|neighbour|harbour)\w*"
    r"|centres?|fibres?|metres?|litres?|licences?|analys(e|ed|es|ing)|catalogues?|greys?|artefacts?"
    r"|model(led|ling)|label(led|ling)|travel(led|ling)|cancel(led|ling)|programmes?"
    r"|(initiali|normali|seriali|deseriali|optimi|organi|recogni|reali|minimi|maximi|utili|summari|customi"
    r"|prioriti|visuali|synchroni|categori|emphasi|standardi|tokeni|parameteri)s(e|ed|es|ing|ation|ations|er|ers))\b",
    re.IGNORECASE,
)
BANNER = re.compile(r"\s*([=\-*#/~_+])\1{4,}\s*|\s*([=\-*#~_+])\2{2,}.*\2{3,}\s*")
CODE_LIKE = re.compile(r"[{}]\s*$|\)\s*;\s*$|^\s*(fn|pub fn|def|let mut|#include|from \S+ import)\s|^\s*import \w+$")
LIST_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s")
# A period after `e.g.`, `i.e.`, `etc.` or `vs.` ends no sentence.
# The next word can start with a lowercase letter, such as a code name.
SENTENCE_END = re.compile(r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\betc\.)(?<!\bvs\.)(?<=[.!?])\s+(?=[A-Za-z0-9\"'(\[`*_<>])")
# The pattern includes the codes that follow a directive, so the rest of the comment is its reason.
DIRECTIVE = re.compile(
    r"\bnoqa(?::\s*[A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*)?"
    r"|\btype:\s*ignore(?:\[[^\]]*\])?|\bpyright:\s*ignore(?:\[[^\]]*\])?"
    r"|\bNOLINT(?:NEXTLINE|BEGIN)?(?:\([^)]*\))?"
    r"|\beslint-disable(?:-next-line|-line)?(?:\s+[\w@/-]+(?:\s*,\s*[\w@/-]+)*)?"
    r"|@ts-(?:ignore|expect-error|nocheck)|\bprettier-ignore|\bclang-format off|\bfmt:\s*(?:off|skip)"
    r"|\bshellcheck disable=[\w,]+|\bsvelte-ignore(?:\s+[\w-]+)?"
)
RUST_ALLOW = re.compile(r"#!?\[(allow|expect)\(")

# A tag of a doc comment, such as `@param` or `\brief`, with an optional option list such as `[in]`.
TAG = re.compile(r"^\s*([@\\])([A-Za-z][\w-]*)(\[[^\]]*\])?(?=\s|$)")
# A paragraph tag starts a paragraph of prose, which continues on the next lines.
# Any other tag is a line tag: its line is a unit of its own.
PARAGRAPH_TAGS = frozenset(
    {
        "brief", "short", "details", "param", "tparam", "return", "returns", "result", "retval", "throw", "throws",
        "exception", "pre", "post", "invariant", "note", "warning", "attention", "remark", "remarks", "todo", "bug",
        "deprecated", "test", "apiNote", "implNote", "implSpec",
    }
)  # fmt: skip # one row holds many tag names, so the formatter must not put one on each line
LINE_TAGS = frozenset(
    {
        "file", "class", "struct", "union", "namespace", "fn", "var", "def", "enum", "typedef", "package",
        "interface", "ingroup", "defgroup", "addtogroup", "weakgroup", "name", "section", "subsection",
        "subsubsection", "page", "subpage", "anchor", "ref", "overload", "internal", "endinternal", "cond", "endcond",
        "author", "authors", "version", "since", "date", "copyright", "see", "sa", "serial", "serialField",
        "inheritDoc", "hidden", "provides", "uses",
    }
)  # fmt: skip # one row holds many tag names, so the formatter must not put one on each line
# The first word after these tags names what the paragraph is about, such as the parameter.
# That word is not prose.
NAMING_TAGS = frozenset({"param", "tparam", "retval", "throw", "throws", "exception"})


@dataclass(frozen=True)
class Tags:
    """The tags of a project, beside the tags of Doxygen and Javadoc."""

    line: frozenset[str] = frozenset()
    paragraph: frozenset[str] = frozenset()


def tag_of(text: str, tags: Tags) -> tuple[str | None, str]:
    """Returns the kind of the tag that starts the comment text, "line" or "paragraph", and the text without the tag.
    The kind is None if no tag starts the text.
    A backslash starts a tag only if Tersely or the project knows the tag, because a backslash also escapes.
    The project's tags come first, then the paragraph tags of Doxygen and Javadoc.
    Any other tag is a line tag."""
    found = TAG.match(text)
    if not found:
        return None, text
    name = found.group(2)
    known = tags.line | tags.paragraph | PARAGRAPH_TAGS | LINE_TAGS
    if found.group(1) == "\\" and name not in known:
        return None, text
    rest = text[found.end() :].lstrip()
    if name in NAMING_TAGS and name not in tags.line:
        rest = rest.split(" ", 1)[1] if " " in rest else ""
    if name in tags.line:
        return "line", rest
    if name in tags.paragraph or name in PARAGRAPH_TAGS:
        return "paragraph", rest
    return "line", rest


def prose(text: str) -> str:
    return QUOTED.sub(" QUOTE ", SPAN.sub(" CODE ", text))


def line_problems(comment: Comment) -> list[tuple[str, str]]:
    """Returns the (rule, message) pairs for the prose checks of one comment line."""
    if comment.code or LICENSE.search(comment.text):
        return []
    found = []
    text = prose(comment.text)
    if BANNER.fullmatch(comment.text):
        return [("Banner", "a banner comment")]
    if CODE_LIKE.search(SPAN.sub(" CODE ", comment.text)):
        return [("CommentedOutCode", "a comment that looks like commented-out code")]
    found.extend(("Modals", f'the modal verb "{modal}": use can, will or must') for modal in MODAL.findall(text))
    if ";" in text:
        found.append(("Semicolon", "a semicolon: write two sentences"))
    if re.search(r"[^\x00-\x7f]", SPAN.sub("", comment.text)):
        found.append(("Ascii", "a character outside ASCII: if the comment is about the character, put it in backticks"))
    found.extend(("British", f'the British spelling "{british.group()}"') for british in BRITISH.finditer(text))
    return found


def runs(comments: dict[int, Comment], tags: Tags) -> list[list[int]]:
    groups: list[list[int]] = []
    last = None
    last_marker = None
    for number in sorted(comments):
        comment = comments[number]
        if comment.code or not comment.text.strip() or LICENSE.search(comment.text):
            last = None
            last_marker = None
            continue
        kind, _ = tag_of(comment.text, tags)
        if comment.after_code or kind == "line":
            groups.append([number])
            last = None
            last_marker = None
            continue
        new = last is None or number != last + 1 or comment.marker != last_marker
        if new or LIST_ITEM.match(comment.text) or kind == "paragraph":
            groups.append([])
        groups[-1].append(number)
        last = number
        last_marker = comment.marker
    return groups


def long_sentences(comments: dict[int, Comment], added: set[int] | None, tags: Tags) -> list[Finding]:
    found = []
    for group in runs(comments, tags):
        joined = ""
        ranges = []
        for number in group:
            start = len(joined)
            _, text = tag_of(comments[number].text, tags)
            joined += LIST_ITEM.sub("", prose(text), count=1).strip() + " "
            ranges.append((start, len(joined), number))
        begin = 0
        for sentence in SENTENCE_END.split(joined):
            begin = joined.index(sentence, begin)
            end = begin + len(sentence)
            spanned = [number for start, stop, number in ranges if start < end and begin < stop]
            words = len([word for word in sentence.split() if re.search(r"\w", word)])
            if words > MAX_WORDS and (added is None or set(spanned) & added):
                found.append(
                    make_finding(spanned[0], "SentenceLength", f"a sentence of {words} words, more than {MAX_WORDS}")
                )
            begin = end
    return found


def full_line_runs(lines: list[str], comments: dict[int, Comment], tags: Tags) -> list[list[tuple[int, str]]]:
    found: list[list[tuple[int, str]]] = []
    last: int | None = None
    last_marker: str | None = None
    in_item = False
    in_tag = False
    for number in sorted(comments):
        comment = comments[number]
        if comment.marker in BLOCK_MARKERS:
            text, alone = comment.text, not comment.after_code
        else:
            stripped = lines[number - 1].lstrip()
            alone = stripped.startswith(comment.marker)
            text = stripped[len(comment.marker) :].removeprefix(" ")
        verbatim = not alone or comment.code or not text.strip() or LICENSE.search(text)
        verbatim = verbatim or text.lstrip().startswith(("|", "#", "```"))
        # A linter directive alone on its line, such as NOLINTEND, is not prose.
        verbatim = verbatim or bool(DIRECTIVE.match(text) and not DIRECTIVE.sub("", text).strip())
        adjacent = last == number - 1 and comment.marker == last_marker
        indented = text.startswith("  ") and not text.startswith("    ")
        continues = adjacent and ((in_item and indented) or (in_tag and text.startswith(" ")))
        if verbatim or (text.startswith(" ") and not continues):
            last, last_marker, in_item, in_tag = None, None, False, False
            continue
        kind, rest = tag_of(text, tags)
        if continues:
            found[-1].append((number, text.strip()))
        elif kind == "line":
            # A line tag is a run of its own, so the next line starts a run too.
            found.append([(number, rest)])
            last, last_marker, in_item, in_tag = None, None, False, False
            continue
        elif not adjacent or LIST_ITEM.match(text) or DIRECTIVE.match(text) or kind == "paragraph":
            found.append([(number, rest if kind else text)])
            in_item = bool(LIST_ITEM.match(text))
            in_tag = kind == "paragraph"
        else:
            found[-1].append((number, text))
        last = number
        last_marker = comment.marker
    return found


def line_breaks(
    lines: list[str], comments: dict[int, Comment], added: set[int] | None, width: int, tags: Tags
) -> list[Finding]:
    found = []
    for run in full_line_runs(lines, comments, tags):
        joined = ""
        ends = []
        for number, text in run:
            # A placeholder without spaces joins the spans in `a`..`b`, so the second span does not start a sentence.
            spans = QUOTED.sub("QUOTE", SPAN.sub("CODE", text))
            joined += LIST_ITEM.sub("", spans, count=1).strip() + " "
            ends.append((len(joined) - 1, number))
        boundaries = {match.start() for match in SENTENCE_END.finditer(joined)}
        start = 0
        for (end, number), (at, _) in zip(ends, [*ends[1:], (None, None)], strict=True):
            if any(start <= boundary < end for boundary in boundaries):
                found.append(
                    make_finding(
                        number, "OneSentencePerLine", "two sentences on one line: start the second on a line of its own"
                    )
                )
            if at is not None and end not in boundaries:
                following = run[[n for _, n in ends].index(number) + 1][1]
                word = following.split()[0] if following.split() else ""
                if len(lines[number - 1].rstrip()) + 1 + len(word) <= width:
                    found.append(
                        make_finding(
                            number, "LineBreak", "a sentence breaks before its line is full: join the next line to it"
                        )
                    )
            start = end + 1
    return [finding for finding in found if added is None or finding.line in added]


def long_lines(lines: list[str], comments: dict[int, Comment], added: set[int] | None, width: int) -> list[Finding]:
    """Reports each comment line that is longer than `width`.
    It does not report a line if a break before the word that crosses the width does not help.
    That word is the first word of the comment, or it does not fit on a line of its own, such as a long URL.
    It does not report a line if its code alone reaches the width, because the comment is not the cause."""
    found = []
    for number, comment in sorted(comments.items()):
        line = lines[number - 1].rstrip()
        if len(line) <= width or comment.code or (added is not None and number not in added):
            continue
        start = comment.column if comment.after_code else len(line) - len(line.lstrip())
        if start >= width:
            continue
        words = list(re.finditer(r"\S+", line[start:]))
        crossing = next(index for index, word in enumerate(words) if start + word.end() > width)
        # The first word holds the marker, such as `//` or `#`, unless a space follows the marker.
        first = 0 if words[0].group() not in MARKERS else 1
        if crossing <= first:
            continue
        marker = words[0].group() if words[0].group() in MARKERS else ""
        if start + len(marker) + 1 + len(words[crossing].group()) > width:
            continue
        found.append(make_finding(number, "LineLength", f"a line of {len(line)} columns, more than {width}: break it"))
    return found


DOC_MARKERS = ("///", "//!", "/**", "/*!", '"""')
# The marker of a block comment as one comment, doc or not.
BLOCK_MARKERS = ('"""', "/*", "/**", "/*!", "--[[", "<!--")
# The markers that a comment line can start with, as a word of its own.
MARKERS = ("//", "///", "//!", "#", "--", "*", "/*", "/**", "/*!", "--[[", "<!--", '"""', ";", ";;", "%")


def has_words(text: str) -> bool:
    """A reason has at least three words of two or more letters."""
    return len(re.findall(r"[A-Za-z]{2,}", text)) >= 3


def has_reason(comments: dict[int, Comment], number: int, own: str) -> bool:
    if has_words(own):
        return True
    above = comments.get(number - 1)
    # A license line or a doc comment above the line belongs to something else.
    return bool(
        above
        and above.text.strip()
        and not DIRECTIVE.search(above.text)
        and not above.code
        and not LICENSE.search(above.text)
        and above.marker not in DOC_MARKERS
    )
