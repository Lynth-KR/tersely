# SPDX-License-Identifier: MIT
"""The `check` command.
It checks the comments of code files and the Markdown files under one configuration."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from tersely import markdown
from tersely.comments import findings as comment_findings
from tersely.comments.changes import change, git, readable
from tersely.comments.rules import Finding, rank
from tersely.config import Config, git_root, load_config
from tersely.output import render
from tersely.paths import files, matches

HOOK_ADVICE = (
    "\nThese comments break the comment rules of this repository."
    "\nRead the comment rules again, fix each comment, and then end the turn."
    "\nIf a finding is wrong, suppress it with `tersely: ignore[Rule] <reason>` and say so to the user."
)


class UsageError(Exception):
    """A wrong path, configuration or setup, which makes the exit status 2."""


def checked(path: str, exclude: list[str]) -> bool:
    return (readable(path) or markdown.is_markdown(path)) and not matches(path, exclude)


def targets(root: Path, given: list[str], exclude: list[str]) -> dict[str, set[int] | None]:
    """Returns each file that the passed files and folders name, with None for "every line".
    No path means the whole repository.
    Raise UsageError for a path outside the repository, and for a path with no tracked or new file."""
    found: dict[str, set[int] | None] = {}
    for raw in given or [str(root)]:
        resolved = (Path.cwd() / raw).resolve()
        try:
            relative = resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            raise UsageError(f"{raw} is outside the repository") from None
        named = files(root, relative) if relative != "." else files(root)
        if not named:
            raise UsageError(f"{raw} names no file that git tracks or lists as new")
        found.update(dict.fromkeys(name for name in named if checked(name, exclude)))
    return found


def changed(root: Path, base: str | None, given: list[str], exclude: list[str]) -> dict[str, set[int] | None]:
    """Returns the files of the change and the lines that it adds, within the passed paths if there are any."""
    paths = {path: lines for path, lines in change(root, base).items() if checked(path, exclude)}
    if given:
        wanted = targets(root, given, exclude)
        paths = {path: lines for path, lines in paths.items() if path in wanted}
    return paths


def vale_of(required: bool) -> tuple[str, Path] | None:
    """Returns the Vale binary and the StylesPath with the Tersely rules.
    If no Vale is available, raise UsageError if `required`, or else return None with a note."""
    from tersely import cli

    vale_bin = cli.find_vale()
    if vale_bin is None:
        if required:
            raise UsageError("vale not found: run `tersely vale sync`, or pass --no-vale")
        print("note: vale not found, so only the structural checks run: run `tersely vale sync`.", file=sys.stderr)
        return None
    return vale_bin, cli.prepare_vale_styles(vale_bin)


def run(
    root: Path, paths: dict[str, set[int] | None], config: Config, vale: tuple[str, Path] | None
) -> list[tuple[str, Finding]]:
    """Returns every finding of the files.
    Raise RuntimeError if Vale fails."""
    found = comment_findings.check(root, paths, config, vale) + markdown.check(root, paths, config, vale)
    return sorted(found, key=lambda item: (item[0], item[1].line, item[1].column, item[1].rule))


def hook(root: Path, errors: list[str], mode: str) -> int:
    """Reports the errors to an agent.
    If the same errors repeat on consecutive runs of a Claude Code hook, exit 0, so a wrong finding cannot loop."""
    active = False
    if mode == "claude":
        try:
            active = bool(json.loads(sys.stdin.read() or "{}").get("stop_hook_active"))
        except json.JSONDecodeError:
            active = False
    state = root / git(root, "rev-parse", "--git-path", "tersely-comments-hook").strip()
    if not errors:
        state.unlink(missing_ok=True)
        return 0
    report = "\n".join(errors)
    print(report, file=sys.stderr)
    if mode == "claude" and active and state.is_file() and state.read_text(encoding="utf-8") == report:
        return 0
    state.write_text(report, encoding="utf-8")
    print(HOOK_ADVICE, file=sys.stderr)
    return 2 if mode == "claude" else 1


def main(args: argparse.Namespace) -> int:
    root = git_root()
    if root is None:
        if args.hook:
            return 0
        print("error: not a git repository", file=sys.stderr)
        return 2
    try:
        config = load_config(root)
    except ValueError as err:
        if args.hook:
            return hook(root, [f"error: {err}"], args.hook)
        print(f"error: {err}", file=sys.stderr)
        return 2
    config = replace(config, exclude=[*config.exclude, *args.exclude])
    try:
        if args.diff or args.base:
            paths = changed(root, args.base, args.paths, config.exclude)
        else:
            paths = targets(root, args.paths, config.exclude)
        vale = None if args.no_vale else vale_of(required=not args.hook)
        try:
            found = run(root, paths, config, vale)
        except RuntimeError as err:
            if not args.hook:
                raise UsageError(str(err)) from err
            print(f"note: {err}, so only the structural checks run", file=sys.stderr)
            found = run(root, paths, config, None)
    except (UsageError, subprocess.CalledProcessError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    errors = [(path, f) for path, f in found if f.severity == "error"]
    if args.hook:
        # A hook asks the agent to fix the errors only, so it shows no other severity.
        return hook(root, render(errors, "text").splitlines(), args.hook)
    floor = rank(args.min_severity or config.min_severity)
    shown = render([(path, f) for path, f in found if rank(f.severity) >= floor], args.format)
    sys.stdout.write(shown)
    return 1 if errors else 0
