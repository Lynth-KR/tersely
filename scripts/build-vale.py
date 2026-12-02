#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build `tersely-vale`: Vale from the submodule `vendor/vale`, with the files of `vale-patch/` added.

The submodule stays as it is.
The build copies it to `build/vale-src`, puts the files of `vale-patch/` over the copy, applies `vale-patch/vale.patch`
if it exists, and runs `go build` there.
`GOOS` and `GOARCH` in the environment choose the platform, as for `go build`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor" / "vale"
PATCH = ROOT / "vale-patch"
WORK = ROOT / "build" / "vale-src"
# The copy skips the git data of Vale, which the build does not read.
SKIPPED = shutil.ignore_patterns(".git", ".github")


def vale_version() -> str:
    """Returns the tag of the commit of the submodule, such as `3.29.0`.
    A shallow clone of the submodule, such as the checkout of CI, has no tags, so the tags of the remote name it."""
    git = ["git", "-C", str(VENDOR)]
    found = subprocess.run([*git, "describe", "--tags", "--exact-match"], capture_output=True, text=True, check=False)
    if found.returncode == 0:
        return found.stdout.strip().removeprefix("v")
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    remote = subprocess.run([*git, "ls-remote", "--tags", "origin"], capture_output=True, text=True, check=False)
    for line in remote.stdout.splitlines():
        commit, _, ref = line.partition("\t")
        # An annotated tag lists its commit as the ref with `^{}`.
        if head and commit == head:
            return ref.removeprefix("refs/tags/").removesuffix("^{}").removeprefix("v")
    raise SystemExit("error: vendor/vale is not at a tag of Vale: run `git submodule update --init`")


def prepare() -> None:
    """Writes the copy of Vale with the patch in `build/vale-src`."""
    if not (VENDOR / "go.mod").is_file():
        raise SystemExit("error: vendor/vale is empty: run `git submodule update --init`")
    if WORK.exists():
        shutil.rmtree(WORK)
    shutil.copytree(VENDOR, WORK, ignore=SKIPPED)
    for source in sorted(PATCH.rglob("*")):
        if source.is_file() and source.name != "vale.patch":
            target = WORK / source.relative_to(PATCH)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    patch = PATCH / "vale.patch"
    if patch.is_file():
        subprocess.run(["git", "apply", str(patch)], cwd=WORK, check=True)


# The files of a Go module that hold its license and its notices.
LICENSE_FILES = ("LICENSE", "LICENCE", "COPYING", "NOTICE")


def write_licenses(binary: Path, env: dict[str, str]) -> Path:
    """Writes the licenses of Vale and of each Go module that the binary links into a file next to the binary.
    It returns the path of that file.
    The binary carries these modules, so a wheel that holds the binary carries their licenses too."""
    listed = subprocess.run(["go", "version", "-m", str(binary)], capture_output=True, text=True, env=env, check=True)
    modules = [line.split()[1:3] for line in listed.stdout.splitlines() if line.split()[:1] == ["dep"]]
    parts = [f"Vale {vale_version()}\n\n" + (VENDOR / "LICENSE").read_text(encoding="utf-8")]
    for name, version in modules:
        found = subprocess.run(
            ["go", "mod", "download", "-json", f"{name}@{version}"],
            cwd=WORK,
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        folder = Path(json.loads(found.stdout)["Dir"])
        files = sorted(path for path in folder.iterdir() if path.name.upper().startswith(LICENSE_FILES))
        if not files:
            raise SystemExit(f"error: no license file in the Go module {name}@{version}")
        parts += [f"{name} {version} ({path.name})\n\n" + path.read_text(encoding="utf-8") for path in files]
    out = binary.parent / "tersely-vale-licenses.txt"
    out.write_text(("\n" + "=" * 79 + "\n\n").join(parts), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "build" / "tersely-vale"), help="the path of the binary")
    parser.add_argument("--test", action="store_true", help="also run the Go tests of the patch")
    args = parser.parse_args()
    if shutil.which("go") is None:
        print("error: go not found", file=sys.stderr)
        return 2
    version = vale_version()
    prepare()
    env = {**os.environ, "CGO_ENABLED": os.environ.get("CGO_ENABLED", "0")}
    if args.test:
        subprocess.run(
            ["go", "test", "./internal/lint", "./internal/nlp", "-run", "Tersely", "-count=1"],
            cwd=WORK,
            env=env,
            check=True,
        )
    out = Path(args.out).resolve()
    ldflags = f"-s -w -X main.valeVersion={version}"
    subprocess.run(
        ["go", "build", "-trimpath", "-ldflags", ldflags, "-o", str(out), "./cmd/tersely-vale"],
        cwd=WORK,
        env=env,
        check=True,
    )
    print(out)
    print(write_licenses(out, env))
    return 0


if __name__ == "__main__":
    sys.exit(main())
