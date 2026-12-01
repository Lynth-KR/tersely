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

Edit `ai/`, not the generated copies in `.claude/`, `.agents/`, `.codex/` and `hooks/hooks.json`.
Then generate the copies with `python3 scripts/sync-agents.py`.

Run these checks:

```sh
python3 scripts/sync-agents.py --check
python3 -m unittest discover -s tests
python3 tests/run_tests.py
tersely lint comments --all src scripts tests vale
tersely lint vale README.md
```

[dco]: https://developercertificate.org/
