#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the release: a wheel for each platform, each with its binary of `tersely-vale`, and the sdist.

Go builds every binary on this machine, because `tersely-vale` needs no C compiler.
The minimum macOS of a wheel is the minimum of the Go of `vendor/vale/go.mod`."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Each target of Go, and the platform tag of its wheel.
TARGETS = {
    ("linux", "amd64"): "manylinux_2_17_x86_64",
    ("linux", "arm64"): "manylinux_2_17_aarch64",
    ("darwin", "amd64"): "macosx_13_0_x86_64",
    ("darwin", "arm64"): "macosx_13_0_arm64",
    ("windows", "amd64"): "win_amd64",
    ("windows", "arm64"): "win_arm64",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "dist"), help="the folder of the wheels and the sdist")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    for (goos, goarch), tag in TARGETS.items():
        exe = "tersely-vale.exe" if goos == "windows" else "tersely-vale"
        binary = ROOT / "build" / "dist" / f"{goos}-{goarch}" / exe
        env = {**os.environ, "GOOS": goos, "GOARCH": goarch}
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build-vale.py"), "--out", str(binary)], env=env, check=True
        )
        env = {**os.environ, "TERSELY_VALE_BINARY": str(binary), "TERSELY_WHEEL_PLATFORM": tag}
        subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(out)], cwd=ROOT, env=env, check=True)
    # The sdist holds no binary, and a wheel built from it holds none either.
    env = {key: value for key, value in os.environ.items() if not key.startswith("TERSELY_")}
    subprocess.run([sys.executable, "-m", "build", "--sdist", "--outdir", str(out)], cwd=ROOT, env=env, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
