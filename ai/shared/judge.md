An editor replies only that it finished, and it gives no reasons.
Judge each change from its old text and its new text alone, because a reason from the author of a change argues for the change.

1. Run `tersely check --comments-only <worktree>`, and undo each hunk that changes code.
   It names each line where the worktree differs from its base in more than comments.
2. Read the diff of the worktree with `git -C <worktree> diff --word-diff`.
3. Approve a hunk only if each of these holds:
   - The deleted text says only what the code does or how, or a history that does not explain why the code is as it is.
   - The new text keeps the meaning of the old text, as the checklist below says.
   - Each claim of the new text is true for the code.
   - No remaining sentence points to the deleted text, such as with `It` or `the rest`.
4. Write a verdict for each hunk: `file:line approve`, or `file:line reject: <reason>`.
   These verdicts are the record of the review, so do not skip one.
5. Undo each rejected hunk in the worktree.
   Then take the rest into your files with `git -C <worktree> diff --binary | git apply --3way`.
6. If 10 or fewer hunks fail, or at most a tenth of the hunks, fix their comments yourself.
   Otherwise, stage the files again, make a new worktree as above, and send the rejections to a new editor there.
   A part gets at most 2 rounds of rejections.
   After the second round, fix the comment yourself, or keep the old text.
7. Remove the worktree.
   In Claude Code alone, run `git worktree remove --force <worktree>`.
   In Orca, end the worker as the `orchestration` skill of Orca says.
