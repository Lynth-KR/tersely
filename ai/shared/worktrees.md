Each agent that edits works in a worktree of its own, so the parts of one file can go at the same time.

Stage the files of the scope with `git add <file>...`, and take a snapshot of the index as the base:

```sh
base=$(git stash create)
```

`git stash create` writes the snapshot as a commit, and it changes neither the index nor the files.
If it prints nothing, the index holds no change, so use `HEAD` as the base.

- In Claude Code alone, make each worktree with `git worktree add --detach <folder outside the repository>/<part> "$base"`.
- In Orca, `worker-start` makes the worktree of each worker.
  Pass `--worktree new-child --base-branch "$base"`, and take the path of the worktree from the receipt.
