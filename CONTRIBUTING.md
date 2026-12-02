# Contributing to Tersely

Tersely takes issues and pull requests on GitHub.

## Sign off your commits

Tersely uses version 1.1 of the [Developer Certificate of Origin][dco] (DCO).
With the DCO, you state that you have the right to submit your contribution under the license of Tersely, which is MIT.
To make this statement, add a `Signed-off-by` line with your name and email to each commit:

```sh
git commit -s
```

The line must name the author of the commit.
If a commit of a pull request has no such line, the check of the pull request fails.
To sign off the commits that you already made, run `git rebase --signoff main`, and then push again.

## Before you open a pull request

Edit `ai/`, not the generated copies in `.claude/`.
Then generate the copies with `python3 scripts/sync-agents.py`.
The script also writes the version and the agents of `.claude-plugin/plugin.json`.

Vale is the submodule `vendor/vale`, and `vale-patch/` holds the files that Tersely adds to it.
`scripts/build-vale.py` builds `build/tersely-vale` from them with Go, and a checkout of Tersely uses that binary.
`--test` also runs the Go tests of the patch.

Run these checks.
The checks need Go, which builds `tersely-vale` from the submodule `vendor/vale`.
The unit tests run in parallel with `unittest-parallel`, which `python3 -m pip install unittest-parallel` installs.

```sh
git submodule update --init
python3 scripts/build-vale.py --test
python3 scripts/sync-agents.py --check
python3 -m unittest_parallel -s tests --level test
python3 tests/run_tests.py
tersely check src scripts tests vale vale-patch README.md docs
```

[dco]: https://developercertificate.org/
