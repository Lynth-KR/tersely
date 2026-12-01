# SPDX-License-Identifier: MIT
"""Checks the comments that a change adds, for the comment rules that a program can check.

    lint-comments               check the change in the working tree
    lint-comments --base main   check the change since main
    lint-comments --all [PATH]  check each comment of each file, or of the passed files and folders
    lint-comments --hook [MODE] check as an agent hook (claude or generic)
    lint-comments --list-rules  print each rule ID with a description, and exit

The linter reads each comment once and runs Vale on the prose of the comments.
If no Vale is available, it runs the structural checks only.
Each finding is a line of the form `path:line: [Rule] message`.
A finding of a rule in `warn` of the configuration has the form `path:line: warning: [Rule] message`.
Only the other findings make the exit status 1.
The globs of each --exclude name files to skip.
Run `lint-comments --list-rules` for the rules.
The README describes the directives that suppress findings and the configuration.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from tersely.comments.changes import change, expand, files, git
from tersely.comments.findings import check
from tersely.comments.rules import RULES, VALE_RULES
from tersely.config import git_root, load_config


def vale_of() -> tuple[str, Path] | None:
    """Returns the Vale binary and the StylesPath with the Tersely rules.
    Returns None, with a note, if no Vale is available."""
    from tersely import cli

    vale_bin = cli.find_vale()
    if vale_bin is None:
        print("note: vale not found, so only the structural checks run: run `tersely vale sync`.", file=sys.stderr)
        return None
    return vale_bin, cli.prepare_vale_styles(vale_bin)


def hook(root: Path, found: list[str], mode: str) -> int:
    """Avoid an infinite fix loop when a finding is a false positive.
    If the exact same findings repeat on consecutive hook runs, exit 0."""
    active = False
    if mode == "claude":
        try:
            active = bool(json.loads(sys.stdin.read() or "{}").get("stop_hook_active"))
        except json.JSONDecodeError:
            active = False
    state = root / git(root, "rev-parse", "--git-path", "tersely-comments-hook").strip()
    if not found:
        state.unlink(missing_ok=True)
        return 0
    report = "\n".join(found)
    if mode == "claude" and active and state.is_file() and state.read_text(encoding="utf-8") == report:
        print(report, file=sys.stderr)
        return 0
    state.write_text(report, encoding="utf-8")
    print(report, file=sys.stderr)
    print(
        "\nThese comments break the comment rules of this repository."
        "\nRead the comment rules again, fix each comment, and then end the turn."
        "\nIf a finding is wrong, suppress it with `tersely: ignore[Rule] <reason>` and say so to the user.",
        file=sys.stderr,
    )
    return 2 if mode == "claude" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", help="check the change since the merge base of HEAD and this commit")
    parser.add_argument("--all", action="store_true", help="check each comment, not only the added ones")
    parser.add_argument(
        "--hook",
        nargs="?",
        const="claude",
        choices=["claude", "generic"],
        help="run as an agent hook (claude or generic)",
    )
    parser.add_argument("--exclude", action="append", default=[], help="glob pattern to exclude")
    parser.add_argument("--no-vale", action="store_true", help="run the structural checks only, not Vale")
    parser.add_argument("--list-rules", action="store_true", help="print each rule ID with its description")
    parser.add_argument("paths", nargs="*", help="with --all, the files and folders to check")
    args = parser.parse_args()
    if args.list_rules:
        for rule, description in {**RULES, **VALE_RULES}.items():
            print(f"{rule}: {description}")
        return 0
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
        if args.all:
            paths: dict[str, set[int] | None] = (
                expand(root, args.paths, config.exclude) if args.paths else dict.fromkeys(files(root))
            )
        else:
            paths = change(root, args.base)
            if args.paths:
                wanted = set(expand(root, args.paths, config.exclude))
                paths = {k: v for k, v in paths.items() if k in wanted}
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    vale = None if args.no_vale else vale_of()
    try:
        errors, warnings = check(root, paths, config, vale)
    except RuntimeError as err:
        print(f"note: {err}, so only the structural checks run", file=sys.stderr)
        errors, warnings = check(root, paths, config)
    # A hook asks the agent to fix the errors only, so it does not show the warnings.
    if args.hook:
        return hook(root, errors, args.hook)
    if errors or warnings:
        print("\n".join([*errors, *warnings]), file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
