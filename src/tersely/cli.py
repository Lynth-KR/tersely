# SPDX-License-Identifier: MIT
"""The command line of Tersely.
It checks comments and Markdown, lists the rules, checks a commit message and initializes a project."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from tersely import config
from tersely.paths import data_root

VALE_VERSION = "3.29.0"
# Tersely 0.0.3 and earlier had this one skill, which `tersely-review` and `tersely-audit` replace.
OLD_SKILL = "tersely"
# Tersely 0.0.3 and earlier had this read-only reviewer, which the editor `comment-editor` replaces.
OLD_AGENT = "comment-reviewer"


def pkg_version() -> str:
    """Return the version of Tersely.
    If Tersely is not installed, read `[project] version` from the `pyproject.toml` of the source.
    Raise `RuntimeError` if neither gives a version."""
    try:
        return version("tersely")
    except PackageNotFoundError:
        pass
    path = data_root() / "pyproject.toml"
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
        raise RuntimeError(f"cannot find the version of tersely: it is not installed, and {path} has none") from err
    if not isinstance(found, str):
        raise RuntimeError(f"cannot find the version of tersely: [project] version in {path} is not a string")
    return found


def vale_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "tersely" / "vale" / VALE_VERSION


# This variable names the binary of `tersely-vale`, and then Tersely looks nowhere else.
VALE_BIN_ENV = "TERSELY_VALE"


def find_vale() -> str | None:
    """Returns the binary of `tersely-vale`, the Vale that Tersely reads prose with, or None.
    The first is the binary that `TERSELY_VALE` names, and the second is the binary in the wheel of Tersely.
    The last is the binary that `scripts/build-vale.py` built in a checkout of Tersely."""
    named = os.environ.get(VALE_BIN_ENV)
    if named is not None:
        return named if Path(named).is_file() else None
    exe = "tersely-vale.exe" if platform.system() == "Windows" else "tersely-vale"
    for found in (Path(__file__).resolve().parent / "bin" / exe, data_root() / "build" / exe):
        if found.is_file():
            return str(found)
    return None


def prepare_vale_styles(vale_bin: str) -> Path:
    """Returns a `StylesPath` that holds the Tersely rules."""
    styles = vale_cache_dir() / "styles"
    styles.mkdir(parents=True, exist_ok=True)
    install_rules(data_root() / "vale" / "Tersely", styles / "Tersely")
    return styles


def tree_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(path for path in folder.rglob("*") if path.is_file()):
        digest.update(file.relative_to(folder).as_posix().encode("utf-8") + b"\0" + file.read_bytes())
    return digest.hexdigest()


def install_rules(source: Path, rules: Path) -> None:
    """Put a copy of the Tersely rules at `rules`, if the copy there differs from `source`.
    Another run of Tersely can read `rules` at the same time.
    So this function stages the new copy next to `rules` and renames it to `rules`.
    It leaves an equal copy as it is."""
    digest = tree_digest(source)
    stamp = rules / ".digest"
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == digest:
        return
    rules.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".Tersely-new-", dir=rules.parent))
    shutil.copytree(source, staged, dirs_exist_ok=True)
    (staged / ".digest").write_text(digest, encoding="utf-8")
    retired = Path(tempfile.mkdtemp(prefix=".Tersely-old-", dir=rules.parent))
    with contextlib.suppress(FileNotFoundError):
        rules.rename(retired / rules.name)
    try:
        staged.rename(rules)
    except OSError:
        # Another run moved its own copy in first, and that copy is the same.
        shutil.rmtree(staged, ignore_errors=True)
    shutil.rmtree(retired, ignore_errors=True)


INCLUDE = re.compile(r"^\{\{include:([\w-]+)\}\}\n", re.MULTILINE)


def expand_includes(template: str, shared: Path) -> str:
    """Returns the template with each `{{include:NAME}}` line replaced by the text of `NAME.md` in the folder `shared`.
    An included text can include another text."""
    for _ in range(10):
        expanded = INCLUDE.sub(lambda m: (shared / f"{m.group(1)}.md").read_text(encoding="utf-8"), template)
        if expanded == template:
            return expanded
        template = expanded
    raise ValueError("the includes of a template nest more than 10 times")


def skill_sources(ai: Path) -> list[Path]:
    """Returns the `SKILL.md` of each skill under the folder `ai`."""
    return sorted((ai / "skills").glob("*/SKILL.md"))


def agent_sources(ai: Path) -> list[Path]:
    """Returns the file of each agent under the folder `ai`."""
    return sorted((ai / "agents").glob("*.md"))


def skill_dest(skill_name: str) -> Path:
    """Returns the path of a skill under the project root."""
    return Path(".claude") / "skills" / skill_name / "SKILL.md"


def agent_dest(agent_name: str) -> Path:
    """Returns the path of an agent file under the project root."""
    return Path(".claude") / "agents" / f"{agent_name}.md"


def cmd_check(args: argparse.Namespace) -> int:
    from tersely import check

    return check.main(args)


def vale_cases() -> dict[str, dict[str, list[str]]]:
    """Returns the examples of each Vale rule: the sentences that it reports, and the ones that it does not."""
    root = data_root()
    path = root / "cases.json" if (root / "cases.json").is_file() else root / "tests" / "cases.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def rule_text(rule: str, shown: str, default: str) -> str:
    """Returns the explanation of one rule: its kind, severity, description, examples and remedy."""
    from tersely.comments.docs import RULE_DOCS
    from tersely.comments.rules import RULES, TERMS, VALE_ALIASES, VALE_RULES
    from tersely.fix import LAYOUT_RULES

    kind = "structural" if rule in RULES else "Vale"
    note = "" if shown == default else f", default {default}"
    lines = [f"{rule} ({kind}, {shown}{note})", {**RULES, **VALE_RULES}[rule]]
    if rule in LAYOUT_RULES:
        lines.append("Fix: safe, with `tersely check --fix`.")
    elif rule == TERMS:
        lines.append("Fix: unsafe, with `tersely check --fix --unsafe-fixes`.")
    if rule in RULE_DOCS:
        doc = RULE_DOCS[rule]
        lines += ["", "Not this:", *("    " + line for line in doc.bad.splitlines())]
        lines += ["This:", *("    " + line for line in doc.good.splitlines()), "", doc.remedy]
        return "\n".join(lines) + "\n"
    files = [rule, *(alias for alias, target in VALE_ALIASES.items() if target == rule)]
    for name in files:
        path = data_root() / "vale" / "Tersely" / f"{name}.yml"
        if path.is_file():
            notes = [line[2:] for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("# ")]
            lines += [note for note in notes if not note.startswith("SPDX-")]
    cases = vale_cases()
    bad = [text for name in files for text in cases.get(name, {}).get("positive", [])]
    good = [text for name in files for text in cases.get(name, {}).get("negative", [])]
    if bad:
        lines += ["", "Not this:", *("    " + text for text in bad)]
    if good:
        lines += ["This:", *("    " + text for text in good)]
    return "\n".join(lines) + "\n"


def cmd_rules(args: argparse.Namespace) -> int:
    """Prints each rule with the severity that the configuration of the project gives, and its description.
    With rule IDs, it prints the explanation of each of these rules."""
    from tersely.comments.rules import RULES, VALE_RULES, default_severity

    try:
        severity = config.settings(config.project_root(), args.config, args.isolated).severity
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    known = {**RULES, **VALE_RULES}
    unknown = [rule for rule in args.rules if rule not in known]
    if unknown:
        print(f"error: {', '.join(unknown)}: not a rule ID: see `tersely rules`", file=sys.stderr)
        return 2
    if args.rules:
        texts = [
            rule_text(rule, severity.get(rule, default_severity(rule)), default_severity(rule)) for rule in args.rules
        ]
        sys.stdout.write("\n".join(texts))
        return 0
    for rule, description in sorted(known.items()):
        default = default_severity(rule)
        shown = severity.get(rule, default)
        note = "" if shown == default else f" (default {default})"
        print(f"{rule}: {shown}{note}: {description}")
    return 0


def write_if_missing(dest: Path, content: str, force: bool) -> str:
    if dest.exists() and not force:
        return "skipped (exists)"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return "written"


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    ai = data_root() / "ai"
    files = {skill_dest(path.parent.name): path for path in skill_sources(ai)}
    files.update({agent_dest(path.stem): path for path in agent_sources(ai)})
    for rel, source in files.items():
        content = expand_includes(source.read_text(encoding="utf-8"), ai / "shared")
        print(f"{rel}: {write_if_missing(root / rel, content, args.force)}")
    if (root / skill_dest(OLD_SKILL).parent).is_dir():
        print(f"note: {skill_dest(OLD_SKILL).parent} holds the skill of Tersely 0.0.3 or earlier: delete it")
    if (root / agent_dest(OLD_AGENT)).is_file():
        print(f"note: {agent_dest(OLD_AGENT)} is the reviewer of Tersely 0.0.3 or earlier: delete it")

    return 0


def git_trailers(lines: list[str]) -> set[str]:
    """Returns the trailers that git finds in the message, each unfolded onto one line.
    Returns no trailer if git is not available."""
    try:
        proc = subprocess.run(
            ["git", "interpret-trailers", "--parse"],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return set()
    if proc.returncode != 0:
        return set()
    return {line.rstrip() for line in proc.stdout.splitlines() if line.strip()}


DEFAULT_TRAILER_KEYS = frozenset(
    key.lower()
    for key in ("Change-Id", "Fixes", "Closes", "Resolves", "Refs", "See-also", "Cc", "Bug", "Link", "Issue", "Ticket")
)


def is_known_trailer_key(key: str, extra: frozenset[str]) -> bool:
    """Tersely knows a key if it ends in `-by`, or if the default list or the configured keys hold it.
    The comparison ignores case, and `extra` holds lower case keys."""
    lowered = key.strip().lower()
    return lowered.endswith("-by") or lowered in DEFAULT_TRAILER_KEYS or lowered in extra


def strip_trailers(lines: list[str], extra: frozenset[str] = frozenset()) -> list[str]:
    """Removes the trailers from the last paragraph of the message.
    A line is a trailer if git reports it as one and Tersely knows its key.
    A continuation line stays with its trailer."""
    if "" not in lines:
        return lines
    trailers = git_trailers(lines)
    if not trailers:
        return lines
    start = len(lines) - lines[::-1].index("")
    entries: list[list[str]] = []
    for line in lines[start:]:
        if line[:1] in (" ", "\t") and entries:
            entries[-1].append(line)
        else:
            entries.append([line])

    def is_trailer(entry: list[str]) -> bool:
        return " ".join(part.strip() for part in entry) in trailers and is_known_trailer_key(
            entry[0].partition(":")[0], extra
        )

    kept = [e for e in entries if not is_trailer(e)]
    rest = lines[:start] + [line for e in kept for line in e]
    while rest and not rest[-1].strip():
        rest.pop()
    return rest


TYPE_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,15}(?:\([^)]+\))?!?:\s*")


def message_lines(raw: str, extra_trailers: frozenset[str] = frozenset()) -> tuple[list[str], int, int]:
    """Returns the lines of a commit message that the rules check, with the line numbers of the file.
    A line that starts with `#` becomes blank, and the scissors line and the text after it go.
    The trailers of the last paragraph go, as `strip_trailers` says.
    The type prefix of the subject, such as `fix:`, goes.
    Also returns the index of the subject line and the length of the prefix, so a column maps back to the file."""
    lines: list[str] = []
    for line in raw.splitlines():
        if line.startswith("# ------------------------ >8 ------------------------"):
            break
        lines.append("" if line.startswith("#") else line)
    while lines and not lines[-1].strip():
        lines.pop()
    lines = strip_trailers(lines, extra_trailers)
    subject = next((index for index, line in enumerate(lines) if line.strip()), 0)
    prefix = TYPE_PREFIX.match(lines[subject]) if lines else None
    if prefix:
        lines[subject] = lines[subject][prefix.end() :]
    return lines, subject, prefix.end() if prefix else 0


def clean_commit_message(raw: str, extra_trailers: frozenset[str] = frozenset()) -> str:
    """Returns the text of a commit message that the rules check, without the blank lines at its ends."""
    return "\n".join(message_lines(raw, extra_trailers)[0]).strip() + "\n"


def repository_config() -> config.Config:
    """Returns the configuration of the project (`config.project_root`).
    Raise `ValueError` if the configuration is invalid."""
    return config.load_config(config.project_root())


def cmd_check_msg(args: argparse.Namespace) -> int:
    from tersely.check import UsageError, report, vale_of
    from tersely.comments.checks import long_sentences, word_findings
    from tersely.comments.prose import read_prose
    from tersely.comments.rules import with_severity
    from tersely.document import markdown_segment

    try:
        settings = config.settings(config.project_root(), args.config, args.isolated)
        vale = vale_of()
    except (ValueError, UsageError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    extra_trailers = frozenset(key.strip().lower() for key in settings.trailers)
    lines, subject, prefix = message_lines(Path(args.file).read_text(encoding="utf-8"), extra_trailers)
    if not any(line.strip() for line in lines):
        return 0
    # A commit message is prose, so it gets the rules of words and the length of a sentence.
    # Its subject has no stop, so the other rules of sentences do not apply.
    try:
        views, alerts = read_prose(vale, {args.file: [markdown_segment(lines)]}, settings.terms)
    except RuntimeError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    own = word_findings(views[args.file].units) + long_sentences(views[args.file].units)
    found = [
        (
            args.file,
            with_severity(f._replace(column=f.column + prefix) if f.line == subject + 1 else f, settings.severity),
        )
        for f in alerts.get(args.file, []) + own
        if settings.rule_enabled(args.file, f.rule)
    ]
    return report(found, args, settings)


def add_output_args(p: argparse.ArgumentParser) -> None:
    from tersely.comments.rules import SEVERITIES
    from tersely.output import FORMATS

    p.add_argument(
        "--min-severity",
        choices=SEVERITIES,
        help="Show findings of this severity and above (default: min-severity of the configuration, or warning).",
    )
    p.add_argument("--format", choices=FORMATS, default="text", help="The output format (default: text).")
    p.add_argument("--statistics", action="store_true", help="Show the number of findings of each rule.")
    p.add_argument("--output-file", metavar="PATH", help="Write the output to PATH in place of standard output.")
    p.add_argument(
        "--max-warnings",
        type=int,
        metavar="N",
        help="Exit 1 if more than N warnings remain, as an error does.",
    )
    p.add_argument("--exit-zero", action="store_true", help="Exit 0 even if findings remain.")


def add_settings_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", metavar="PATH", help="Read the settings from PATH in place of the configuration.")
    p.add_argument("--isolated", action="store_true", help="Read no configuration, and use the default settings.")


def main() -> int:
    parser = argparse.ArgumentParser(prog="tersely", description="Terse, unambiguous English linter and skills CLI.")
    try:
        shown_version = pkg_version()
    except RuntimeError:
        shown_version = "unknown"
    parser.add_argument("--version", action="version", version=f"%(prog)s {shown_version}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Check the comments of code files and the Markdown files.")
    p_check.add_argument(
        "paths", nargs="*", help="Files or folders to check, or - for standard input (default: the current folder)."
    )
    p_check.add_argument(
        "--exclude", action="append", default=[], metavar="GLOB", help="Skip the files that GLOB names."
    )
    p_check.add_argument(
        "--stdin-filename", metavar="PATH", help="With the path -, check standard input as the file PATH."
    )
    p_check.add_argument(
        "--select",
        action="append",
        default=[],
        metavar="RULES",
        help="Check only these rules, separated by commas, in place of select of the configuration.",
    )
    p_check.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="RULES",
        help="Do not check these rules, separated by commas, beside ignore of the configuration.",
    )
    p_check.add_argument(
        "--no-warn-ignored",
        action="store_true",
        help="Print no note for a named file that the check skips, nor for no file to check.",
    )
    p_check.add_argument(
        "--ignore-directives",
        action="store_true",
        help="Let no Tersely directive suppress a finding, and do not judge the directives.",
    )
    p_check.add_argument(
        "--fix",
        action="store_true",
        help="Fix the findings that a safe fix covers, such as the line breaks of comments.",
    )
    p_check.add_argument(
        "--unsafe-fixes",
        action="store_true",
        help="With --fix or --fix-dry-run, also apply the fixes that change words, such as the terms of the project.",
    )
    p_check.add_argument(
        "--fix-dry-run", action="store_true", help="Show the changes of the fixes as a diff, and change no file."
    )
    p_check.add_argument(
        "--suppress-all", action="store_true", help="Record every error of the checked files in the suppressions file."
    )
    p_check.add_argument(
        "--suppress-rule",
        action="append",
        default=[],
        metavar="RULES",
        help="Record the errors of these rules, separated by commas, in the suppressions file.",
    )
    p_check.add_argument(
        "--prune-suppressions",
        action="store_true",
        help="Lower each count of the suppressions file to the errors that remain.",
    )
    p_check.add_argument(
        "--suppressions-location",
        metavar="PATH",
        help="The suppressions file (default: tersely-suppressions.json at the root of the repository).",
    )
    p_check.add_argument(
        "--pass-on-unpruned-suppressions",
        action="store_true",
        help="Do not stop when the suppressions file records more errors than remain.",
    )
    p_check.add_argument(
        "--comments-only",
        action="store_true",
        help="Check that the working tree differs from HEAD only in comments, and check no rule.",
    )
    p_check.add_argument(
        "--show-settings", action="store_true", help="Show the settings that the check uses, and check nothing."
    )
    p_check.add_argument(
        "--show-files", action="store_true", help="Show the files that the check reads, and check nothing."
    )
    add_output_args(p_check)
    add_settings_args(p_check)
    p_check.set_defaults(func=cmd_check)

    p_rules = sub.add_parser("rules", help="List each rule with its severity and description, or explain rules.")
    p_rules.add_argument("rules", nargs="*", metavar="RULE", help="Explain these rules, with examples.")
    add_settings_args(p_rules)
    p_rules.set_defaults(func=cmd_rules)

    p_init = sub.add_parser("init", help="Install the tersely skills and agents into a project.")
    p_init.add_argument("--dir", default=".", help="Target project directory.")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing files.")
    p_init.set_defaults(func=cmd_init)

    p_msg = sub.add_parser(
        "check-msg", help="Check a commit message file against Tersely rules, except its known trailers."
    )
    p_msg.add_argument("file", help="Path to the commit message file (e.g., .git/COMMIT_EDITMSG).")
    add_output_args(p_msg)
    add_settings_args(p_msg)
    p_msg.set_defaults(func=cmd_check_msg)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
