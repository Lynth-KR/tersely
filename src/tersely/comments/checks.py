# SPDX-License-Identifier: MIT
"""The prose and structure checks of the comments of a file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise

from tersely.comments.extract import Comment
from tersely.comments.rules import Finding, make_finding
from tersely.document import Unit

MAX_WORDS = 25

LICENSE = re.compile(r"SPDX-License-Identifier:|SPDX-FileCopyrightText:|REUSE-Ignore(Start|End)")
SPAN = re.compile(r"`[^`]*`")
MODAL = re.compile(r"\b(?:[Ss]hould|[Ww]ould|may|[Mm]ight|[Cc]ould|[Ss]hall)\b")
BRITISH = re.compile(
    r"\b(\w*(colour|flavour|behaviour|favour|honour|labour|neighbour|harbour)\w*"
    r"|centres?|fibres?|metres?|litres?|licences?|analys(e|ed|es|ing)|catalogues?|greys?|artefacts?"
    r"|model(led|ling)|label(led|ling)|travel(led|ling)|cancel(led|ling)|programmes?"
    r"|(initiali|normali|seriali|deseriali|optimi|organi|recogni|reali|minimi|maximi|utili|summari|customi"
    r"|prioriti|visuali|synchroni|categori|emphasi|standardi|tokeni|parameteri)s(e|ed|es|ing|ation|ations|er|ers))\b",
    re.IGNORECASE,
)
# A word with an underscore or a capital after a small letter is an identifier, not a spelling.
IDENTIFIER = re.compile(r"\w*(?:_|[a-z][A-Z])\w*")
BANNER = re.compile(r"\s*([=\-*#/~_+])\1{4,}\s*|\s*([=\-*#~_+])\2{2,}.*\2{3,}\s*")
CODE_LIKE = re.compile(r"[{}]\s*$|\)\s*;\s*$|^\s*(fn|pub fn|def|let mut|#include|from \S+ import)\s|^\s*import \w+$")
LIST_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s")
# A line break must not split a unit, which is a word or a whole span in backticks.
# A span that does not close on its line runs to the end of the line.
UNIT = re.compile(r"(?:[^\s`]|`[^`]*`?)+")
# The pattern includes the codes that follow a directive, so the rest of the comment is its reason.
DIRECTIVE = re.compile(
    r"\bnoqa(?::\s*[A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*)?"
    r"|\btype:\s*ignore(?:\[[^\]]*\])?|\bpyright:\s*ignore(?:\[[^\]]*\])?"
    r"|\bNOLINT(?:NEXTLINE|BEGIN)?(?:\([^)]*\))?"
    r"|\beslint-disable(?:-next-line|-line)?(?:\s+[\w@/-]+(?:\s*,\s*[\w@/-]+)*)?"
    r"|@ts-(?:ignore|expect-error|nocheck)|\bprettier-ignore|\bclang-format off|\bfmt:\s*(?:off|skip)"
    r"|\bshellcheck disable=[\w,]+|\bhadolint ignore=[\w,]+|\bsvelte-ignore(?:\s+[\w-]+)?"
    r"|\bpylint:\s*disable(?:-next)?=[\w,-]+|\bnolint(?::[\w,-]+)?|\blint:(?:ignore|file-ignore)\s+\S+"
    r"|#nosec\b(?:\s+G\d+(?:,G\d+)*)?|\brubocop:(?:disable|todo)\s+[\w/,\s]+?(?=\s--|$)"
    r"|\b(?:istanbul|c8)\s+ignore(?:\s+(?:next|else|if|file|start|stop))?|\bswiftlint:disable(?::\w+)?(?:\s+[\w ]+)?"
    r"|\bnoinspection\s+\w+|\bdeno-lint-ignore(?:-file)?(?:\s+[\w-]+)*|\bbiome-ignore\s+\S+"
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
)  # fmt: skip # One row holds many tag names, so the formatter must not put one on each line.
LINE_TAGS = frozenset(
    {
        "file", "class", "struct", "union", "namespace", "fn", "var", "def", "enum", "typedef", "package",
        "interface", "ingroup", "defgroup", "addtogroup", "weakgroup", "name", "section", "subsection",
        "subsubsection", "page", "subpage", "anchor", "ref", "overload", "internal", "endinternal", "cond", "endcond",
        "author", "authors", "version", "since", "date", "copyright", "see", "sa", "serial", "serialField",
        "inheritDoc", "hidden", "provides", "uses",
    }
)  # fmt: skip # One row holds many tag names, so the formatter must not put one on each line.
# The first word after these tags names what the paragraph is about, such as the parameter.
# That word is not prose.
NAMING_TAGS = frozenset({"param", "tparam", "retval", "throw", "throws", "exception"})


@dataclass(frozen=True)
class Tags:
    """The tags of a project, beside the tags of Doxygen and Javadoc.
    A tag that ends with a colon, such as `Returns:`, is a label: it starts the comment text without `@` or `\\`."""

    line: frozenset[str] = frozenset()
    paragraph: frozenset[str] = frozenset()


def label_of(text: str, tags: Tags) -> tuple[str | None, str]:
    """Returns the kind of the label of the project that starts the text, "line" or "paragraph", and the text after it.
    The kind is None if no label starts the text.
    A label matches only in its own case, and a space, a tab or the end of the text follows it."""
    stripped = text.lstrip()
    for label in sorted(tag for tag in tags.line | tags.paragraph if tag.endswith(":")):
        if stripped.startswith(label) and stripped[len(label) : len(label) + 1] in ("", " ", "\t"):
            return ("line" if label in tags.line else "paragraph"), stripped[len(label) :].lstrip()
    return None, text


def tag_of(text: str, tags: Tags) -> tuple[str | None, str]:
    """Returns the kind of the tag that starts the comment text, "line" or "paragraph", and the text without the tag.
    The kind is None if no tag starts the text.
    A backslash starts a tag only if Tersely or the project knows the tag, because a backslash also escapes.
    The project's tags come first, then the paragraph tags of Doxygen and Javadoc.
    Any other tag is a line tag.
    A label of the project is a tag too, and it must match the case of the label.
    An annotation such as `TODO:` is a paragraph tag, unless the project names it as a label."""
    kind, rest = label_of(text, tags)
    if kind is not None:
        return kind, rest
    stripped = text.lstrip()
    annotation = ANNOTATION.match(stripped)
    if annotation:
        return "paragraph", stripped[annotation.end() :].lstrip()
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


def word_findings(units: list[Unit]) -> list[Finding]:
    """Reports the rules of words at each match in the text of each unit, as Vale reads it.
    Vale reads only prose, so these rules read no code, no tag and no line that a tool reads."""
    found = []

    def add(unit: Unit, index: int, rule: str, message: str) -> None:
        line, column = unit.place(index)
        if line > 0:
            found.append(make_finding(line, rule, message, column=column))

    for unit in units:
        for match in MODAL.finditer(unit.text):
            add(unit, match.start(), "Modals", f'the modal verb "{match.group()}": use can, will or must')
        for match in re.finditer(";", unit.text):
            add(unit, match.start(), "Semicolon", "a semicolon: write two sentences")
        for match in re.finditer(r"[^\x00-\x7f]+", unit.text):
            message = "a character outside ASCII: if the comment is about the character, put it in backticks"
            add(unit, match.start(), "Ascii", message)
        for match in BRITISH.finditer(unit.text):
            if not IDENTIFIER.fullmatch(match.group()):
                add(unit, match.start(), "British", f'the British spelling "{match.group()}"')
    return found


def word_count(text: str) -> int:
    """Counts the words of a sentence as Vale reads it.
    Vale fills code with `*`, so a span of code counts as one word."""
    return len([word for word in text.split() if re.search(r"[\w*]", word)])


def sentences(unit: Unit) -> list[tuple[int, int, str]]:
    """Returns each sentence of a unit, as Vale splits it: the source line and column where it starts, and its text."""
    found = []
    for start, end in unit.sentences:
        number, column = unit.place(start)
        found.append((number, column, unit.text[start:end]))
    return found


def long_sentences(units: list[Unit]) -> list[Finding]:
    found = []
    for unit in units:
        if not unit.holds_sentences():
            continue
        for number, column, text in sentences(unit):
            words = word_count(text)
            if words > MAX_WORDS:
                message = f"a sentence of {words} words, more than {MAX_WORDS}"
                found.append(make_finding(number, "SentenceLength", message, column=column))
    return found


# These marks end a sentence, and closing marks can follow them.
SENTENCE_STOP = re.compile(r"[.!?:][\"')\]`*_]*$")
# These marks end a sentence at the end of a line, for the rules of layout.
LINE_STOP = re.compile(r"[.!?][\"')\]`*_]*$")
# These marks can come before the first word of a sentence.
# A parenthesis can come there too, but `fragments` reads it as a sign of a fragment.
OPENING_MARKS = "[\"'*_<"
CONJUNCTION = re.compile(r"(?:And|Or|But|Nor|Yet)\b")
# A URL can end a sentence without a stop, because a stop after it looks like a part of the URL.
URL_END = re.compile(r"<?[a-z][a-z0-9+.-]*://\S+$")
# A tool reads an annotation such as `TODO(name):`, and the text after it is a paragraph of prose.
ANNOTATION = re.compile(r"(?:TODO|FIXME|XXX|HACK|OPTIMIZE|REVIEW|NOTE|BUG)(?:\([^)]*\))?:(?=\s|$)")
# A colon ends a phrase within a sentence.
COLON = re.compile(r":\s+")
# A tool reads these lines, such as the end of a region that a linter skips, or the marker of a snippet.
# A Go directive such as `go:generate` has no space after its colon.
TOOL_MARKER = re.compile(
    r"\s*(?:NOLINTEND\b|clang-format on\b|fmt:\s*on\b|eslint-enable\b|prettier-ignore-end\b|--8<--"
    r"|#?(?:end)?region\b|pragma: no cover\b|[a-z0-9]+:[a-z0-9]|\+build\b|eslint-env\b|jscs:|:nodoc:|:yields:"
    r"|@flow\b|-\*-.*-\*-|vim?:\s|cspell:|spell-checker:|line\s+\S+:\d+\s*$|(?:export|extern)\s+\w+\s*$"
    r"|(?:globals?|exported|jshint|jslint)\s+[\w:, ]+$|(?:falls?\s?through|fallthrough)\.?\s*$)"
)
# After this code, a tool writes or checks a label that names the block that the line closes.
CLOSING_CODE = re.compile(r"\s*(?:\}[\s;,)]*|#\s*(?:endif|else)\b.*)")
# After a pinned commit at the end of the code, a tool such as Dependabot writes the version in the comment.
PINNED = re.compile(r"\b[0-9a-f]{40}\s*$")
VERSION = re.compile(r"v?\d+(?:\.\d+)*\S*")


def tool_label(lines: list[str], number: int, comment: Comment) -> bool:
    """Tells whether a comment after code is a label that a tool writes or checks, or a part of the code.
    Such a comment can name the block that the line closes, give the version of a pinned commit, or name a parameter
    inside the code."""
    code = lines[number - 1][: comment.column]
    if TOOL_MARKER.match(comment.text) or CLOSING_CODE.fullmatch(code):
        return True
    if PINNED.search(code.rstrip()) and VERSION.fullmatch(comment.text.strip()):
        return True
    return comment.marker.startswith("/*") and code_after_close(lines, number, comment.column)


def code_after_close(lines: list[str], number: int, column: int = 0) -> bool:
    """Tells whether code follows the end of the /* */ comment that is open on the line `number` from `column`."""
    rest = lines[number - 1][column:]
    for line in lines[number:]:
        if "*/" in rest:
            break
        rest = line
    return "*/" in rest and bool(rest.split("*/", 1)[1].strip())


def sentence_findings(
    units: list[Unit], lists: list[tuple[Unit | None, list[Unit]]], fragment_words: int
) -> list[Finding]:
    """Reports a unit without a stop at its end, a list whose items end in two ways, and a short fragment.
    A list after a sentence that ends with a colon continues that sentence, so its items need no stop.
    A fragment of at most `fragment_words` words comes before a colon, or opens with a parenthesis or a conjunction."""
    found = []
    prose = [unit for unit in units if unit.holds_sentences() and unit.line_numbers()]
    stops = {id(unit): ends_with_stop(unit) for unit in prose}
    continued = set()
    for lead, listed in lists:
        items = [item for item in listed if id(item) in stops]
        if lead is None or not items or not lead.text.rstrip().endswith(":"):
            continue
        continued.update(id(item) for item in items)
        for item in items:
            if stops[id(item)] != stops[id(items[0])]:
                last = item.line_numbers()[-1]
                found.append(
                    make_finding(
                        last,
                        "Sentence",
                        "the items of this list end in two ways: end every item with a period, or none",
                        column=item.first_column(last),
                    )
                )
    for unit in prose:
        if not stops[id(unit)] and id(unit) not in continued:
            last = unit.line_numbers()[-1]
            found.append(
                make_finding(
                    last,
                    "Sentence",
                    "the text does not end with a period: end each sentence with one",
                    column=unit.first_column(last),
                )
            )
        for index, (number, column, text) in enumerate(sentences(unit)):
            if not (unit.opening and index == 0):
                found.extend(
                    make_finding(number, "Fragment", message, column=column)
                    for message in fragments(text, fragment_words)
                )
    return found


def ends_with_stop(unit: Unit) -> bool:
    """Tells whether a unit ends with a stop outside code, or with a URL in its source."""
    if SENTENCE_STOP.search(unit.text.rstrip()):
        return True
    raw, _ = unit.raw.get(unit.line_numbers()[-1], ("", 0))
    return bool(URL_END.search(raw.rstrip()))


def fragments(text: str, limit: int) -> list[str]:
    """Returns a message for each sign that a sentence of at most `limit` words is a fragment."""
    found = []
    opener = text.lstrip(OPENING_MARKS)
    if (opener.startswith("(") or CONJUNCTION.match(opener)) and word_count(text) <= limit:
        found.append("a short sentence opens with a parenthesis or a conjunction: join it to the sentence before it")
    colon = COLON.search(text)
    # A short clause can follow a colon.
    # Before a colon, a short text is a phrase.
    if colon and word_count(text[: colon.start()]) <= limit:
        found.append("the text before the colon is a short phrase: write a full sentence")
    return found


def ends_line_with_stop(unit: Unit, line: int) -> bool:
    """Tells whether the text of a unit on a source line ends with a stop.
    Vale does not end a sentence after a stop that ends a file name or a version, such as `problem.rs.`.
    The rules of layout take the end of such a line as the end of a sentence, so they do not join two sentences."""
    text = "".join(char for char, place in zip(unit.text, unit.places, strict=True) if place and place[0] == line)
    return bool(LINE_STOP.search(text.rstrip()))


def next_word(unit: Unit, line: int) -> str:
    """Returns the first word of a source line that continues a unit, as the source writes it.
    The unit continues at the first character of the line, so the word starts there."""
    raw, _ = unit.raw.get(line, ("", 0))
    match = UNIT.search(raw)
    return match.group() if match else ""


def line_breaks(units: list[Unit], lines: list[str], width: int, layout: bool) -> list[Finding]:
    """Reports two sentences on one line.
    With `layout`, for the comments of code, it also reports a sentence that breaks before its line is full."""
    found = []
    for unit in units:
        numbers = unit.line_numbers()
        if not unit.holds_sentences() or not numbers:
            continue
        tag_end = len(lines[unit.tag_line - 1].rstrip()) if unit.tag_line is not None else 0
        if layout and unit.tag_line is not None and tag_end + 1 + len(next_word(unit, numbers[0])) <= width:
            found.append(
                make_finding(
                    unit.tag_line,
                    "LineBreak",
                    "a sentence breaks before its line is full: join the next line to it",
                    column=tag_end + 1,
                )
            )
        spans = [(unit.place(start), unit.end_place(end)) for start, end in unit.sentences]
        pairs = list(pairwise(spans))
        reported = set()
        for (_, end), (start, _) in pairs:
            # One sentence ends on the line, and the next one starts on the same line.
            if end[0] == start[0] and start[0] not in reported:
                reported.add(start[0])
                message = "two sentences on one line: start the second on a line of its own"
                found.append(make_finding(start[0], "OneSentencePerLine", message, column=start[1]))
        if not layout:
            continue
        # A line break between two sentences is where a sentence ends.
        boundaries = {end[0] for (_, end), (start, _) in pairs if start[0] > end[0]}
        boundaries |= {number for number in numbers if ends_line_with_stop(unit, number)}
        for number, following in pairwise(numbers):
            if number in boundaries:
                continue
            if len(lines[number - 1].rstrip()) + 1 + len(next_word(unit, following)) <= width:
                found.append(
                    make_finding(
                        number,
                        "LineBreak",
                        "a sentence breaks before its line is full: join the next line to it",
                        column=unit.first_column(number),
                    )
                )
    return found


# The markers of comments that end at the end of their line, which a reflow can write again on each line.
LINE_MARKERS = ("//", "///", "//!", "#", "--", ";", ";;", "%")


def wrap(text: str, starts: list[int], first: str, rest: str, width: int) -> list[str]:
    """Returns the text as lines of at most `width` columns, one sentence a line.
    `starts` holds where each sentence after the first starts in the text.
    The first line starts with `first` and the others with `rest`.
    A line breaks only between units, and a unit longer than the line keeps a line of its own."""
    bounds = [0, *starts, len(text)]
    found: list[str] = []
    prefix = first
    for start, end in pairwise(bounds):
        line = ""
        for unit in UNIT.findall(text[start:end]):
            joined = f"{line} {unit}" if line else unit
            if line and len(prefix) + len(joined) > width:
                found.append(prefix + line)
                prefix, line = rest, unit
            else:
                line = joined
        if line:
            found.append(prefix + line)
            prefix = rest
    return found


DOCSTRING_OPEN = re.compile(r"(\s*)[rRbBuU]?(\"\"\"|\'\'\')")


def line_comment_shape(raw: list[str], marker: str) -> tuple[str, str, list[str], str] | None:
    """Returns the layout of a run of line comments, or None if a reflow cannot keep that layout.
    The layout is the prefix of the first line, the prefix of the other lines, the text of each line, and a suffix.
    An item of a list keeps its marker, and its other lines take the indent of its text.
    An unindented line after an item continues the item, as in Markdown."""
    lead = raw[0][: raw[0].find(marker)] + marker + " "
    if not raw[0].startswith(lead):
        return None
    item = LIST_ITEM.match(raw[0][len(lead) :])
    mark = item.group(0) if item else ""
    rest = lead + " " * len(mark)
    body = [raw[0][len(lead) + len(mark) :]]
    for line in raw[1:]:
        if line.startswith(rest) and not line[len(rest) :].startswith(" "):
            body.append(line[len(rest) :])
        elif item and line.startswith(lead) and not line[len(lead) :].startswith(" "):
            body.append(line[len(lead) :])
        else:
            return None
    return lead + mark, rest, body, ""


def docstring_shape(raw: list[str]) -> tuple[str, str, list[str], str] | None:
    """Returns the layout of a run of docstring lines as `line_comment_shape` does, or None.
    The opening quotes stay at the start of the first line, and the closing quotes stay at the end of the last line."""
    opening = DOCSTRING_OPEN.match(raw[0])
    indent = raw[0][: len(raw[0]) - len(raw[0].lstrip())]
    first = raw[0][: opening.end()] if opening else indent
    rest = raw[1][: len(raw[1]) - len(raw[1].lstrip())] if len(raw) > 1 else indent
    body = [raw[0][len(first) :]]
    for line in raw[1:]:
        if not line.startswith(rest) or line[len(rest) :].startswith(" "):
            return None
        body.append(line[len(rest) :])
    quote = opening.group(2) if opening else '"""'
    suffix = ""
    if body[-1].rstrip().endswith(quote) and (len(body) > 1 or not opening or body[-1].rstrip() != ""):
        body[-1] = body[-1].rstrip().removesuffix(quote)
        suffix = quote
    if quote in "".join(body):
        return None
    return first, rest, body, suffix


def reflow_runs(
    lines: list[str], comments: dict[int, Comment], units: list[Unit], width: int
) -> list[tuple[int, int, list[str]]]:
    """Returns the first line, the last line and the new lines of each unit of comment lines that a reflow changes.
    A reflow puts each sentence on a line of its own, and breaks a line only where the next unit does not fit.
    It changes only the spaces and the line breaks between units.
    It takes full-line comments of one line marker, and paragraphs of docstrings.
    It takes no unit that starts with a tag, holds a directive or shares a line with another unit."""
    found = []
    owners: dict[int, int] = {}
    for unit in units:
        for number in unit.line_numbers():
            owners[number] = owners.get(number, 0) + 1
    for unit in units:
        numbers = unit.line_numbers()
        if not unit.holds_sentences() or not numbers:
            continue
        first = comments.get(numbers[0])
        if unit.tagged or first is None or numbers != list(range(numbers[0], numbers[-1] + 1)):
            continue
        if any(owners[number] > 1 for number in numbers):
            continue
        if any(
            number not in comments or comments[number].marker != first.marker or comments[number].after_code
            for number in numbers
        ):
            continue
        if any(DIRECTIVE.search(comments[number].text) for number in numbers):
            continue
        raw = [lines[number - 1] for number in numbers]
        if first.marker in LINE_MARKERS:
            shape = line_comment_shape(raw, first.marker)
        elif first.marker == '"""':
            shape = docstring_shape(raw)
        else:
            shape = None
        if shape is None:
            continue
        head, rest, body, suffix = shape
        if any(not part.strip() for part in body):
            continue
        # The source column where the text of each line starts, and where it starts in the joined text.
        columns = [
            len(head if index == 0 else rest) + len(part) - len(part.lstrip()) for index, part in enumerate(body)
        ]
        offsets = [0]
        for part in body[:-1]:
            offsets.append(offsets[-1] + len(part.strip()) + 1)
        joined = " ".join(part.strip() for part in body)
        # The unit must start at the first word of these lines: a list marker before it stays in `head`.
        first_word = UNIT.match(joined)
        if first_word is None or unit.first_column(numbers[0]) - 1 > columns[0] + len(first_word.group()):
            continue
        starts = []
        for start, _ in unit.sentences[1:]:
            number, column = unit.place(start)
            index = numbers.index(number)
            at = offsets[index] + column - 1 - columns[index]
            # A sentence can open with code, which has no place: the sentence starts after the space before it.
            while 0 < at < len(joined) and not joined[at - 1].isspace():
                at -= 1
            starts.append(at)
        starts += [offsets[index + 1] for index, number in enumerate(numbers[:-1]) if ends_line_with_stop(unit, number)]
        new = wrap(joined, sorted(set(starts) - {0}), head, rest, width)
        if suffix:
            if len(new[-1]) + len(suffix) > width:
                continue
            new[-1] += suffix
        new_body = [new[0][len(head) :], *(line[len(rest) :] for line in new[1:])]
        new_body[-1] = new_body[-1].removesuffix(suffix)
        if new != raw and UNIT.findall(joined) == UNIT.findall(" ".join(new_body)):
            found.append((numbers[0], numbers[-1], new))
    return found


def long_lines(lines: list[str], comments: dict[int, Comment], width: int) -> list[Finding]:
    """Reports each comment line that is longer than `width`.
    It does not report a line if a break before the unit that crosses the width does not help.
    That unit is the first unit of the comment, or it does not fit on a line of its own, such as a long URL.
    A unit is a word, and a span in backticks is a single unit.
    It does not report a line if its code alone reaches the width, because the comment is not the cause."""
    found = []
    for number, comment in sorted(comments.items()):
        line = lines[number - 1].rstrip()
        if len(line) <= width or comment.code:
            continue
        start = comment.column if comment.after_code else len(line) - len(line.lstrip())
        if start >= width:
            continue
        words = list(UNIT.finditer(line[start:]))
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
