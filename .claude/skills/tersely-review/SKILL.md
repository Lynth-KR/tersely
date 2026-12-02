---
name: "tersely-review"
description: "Use this skill right before each commit of a change, also a small one. Editor subagents edit the comments of the change in separate git worktrees: they delete what the code already says and keep the why. You judge each hunk of their diffs, and then `tersely check` reports no error. To review the comments of existing code without a commit, use the tersely-audit skill."
---

# tersely-review: review the comments of a change before its commit

Load this skill right before each commit, after the code passes its tests.
If the code changes after the review, review the changed parts again before the commit.
The pre-commit hook of Tersely blocks a commit with an error.
It cannot tell whether a comment is needed, true, or still means what it meant.
This review judges that first, and then it brings the errors to zero.

## 1. Set the scope

The scope holds each comment, doc comment and docstring that the change adds or edits.
It also holds each existing comment over code that the change edits, and the header comment of each changed file.
If the request sets the scope, or if the scope is unclear, agree on it with the user.
If the scope is clear, set it alone.
Do not edit a comment outside the scope.

## 2. Load the rules

   The instruction files of the project, such as `AGENTS.md` and `CLAUDE.md`, name its rule documents: each document that they import with `@` or link to.
   Use each rule document that sets rules for comments or for prose, and each section that it points to.
   Read a rule document only if its text is not in your context.
   A platform can load an imported document when the session starts, and a summary of the session can drop a document that you read.
   Do not search for rule documents by file name.
   If no instruction file points to such a document, use the defaults of Tersely, and say so in the report.
   The project's rules take precedence over the defaults.
   The defaults hold for each point that the project's rules do not cover.
   Find the command that runs Tersely in this project: `tersely` on the PATH, or the command of the project's hook or CI, such as `uvx tersely@0.0.4`.
   Below, `tersely check` means that command, and each editor gets it in its prompt.

## 3. Check what the comments claim

You know what the change of the code does, and an editor does not.
Read each comment of the scope, and fix each claim that the code does not make true.

Then run `tersely check --fix` on the files of the scope.
Read the diff of the fixes, and undo each fix that changes the meaning.

## 4. Make a worktree for each part

Split the scope into parts of at most 100 lines of comments.
Do not split one comment block, such as a doc comment or a docstring, between two parts.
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

## 5. Send an editor to each worktree

Start the prompt of each editor with this template, and complete each field.
Give the editor nothing beyond the template, such as what a change does or why a comment is there.
The editor reads the comments as the next reader does, with the code and nothing else.

```
You are the editor of the comments of one region. Follow the instructions of your agent file.

Worktree: <the path of the worktree>
Lines to read:
<for each file: the path in the worktree, lines <first>-<last>>
Rules:
<the path of each rule document, or "tersely defaults">
Check command:
<the command that runs Tersely in this project>
```

In a second round, add the rejections at the end:

```
Rejections:
<for each rejected hunk: file:line, the rejected new text, and the reason>
```

Start one `comment-editor` agent for each part, with the prompt of the template.

At the first run of this skill in a session, ask the user which model and which effort each kind of agent uses.
Ask before the first agent starts.
Name each kind and its job, and recommend a model for each.
Use the answer for each later run in the session.
Do not choose a model yourself, and do not write the answer to a file.
This skill has one kind of agent, `comment-editor`, which edits comments by the rules.
Recommend Haiku 5.5 at low effort for it.

Find the runtime of the session before you start an agent.
The session runs in Orca if it has the environment variable `ORCA_CLI_COMMAND` or `ORCA_TERMINAL_HANDLE`.
Otherwise it runs in Claude Code alone.

In Orca, follow the `orchestration` skill of Orca, and start each agent as a worker:

- Pass `--agent`, `--model` and `--effort` for the kind of the agent.
- Begin the spec with `Read .claude/agents/<agent>.md and follow it.`, and then give the prompt.
- A worker sends its report with `worker_done`.

In Claude Code alone, start each agent as a subagent:

- Start a subagent of the type `<agent>`, or `tersely:<agent>` if you installed Tersely as a plugin.
  Pass the model and the effort for the kind of the agent.
- Start the agents that can go at the same time in one message.
  Run them in the foreground (`run_in_background: false`), because the next step reads their work.
- If the type is not available, start a general-purpose subagent with the same model and effort.
  Begin its prompt with `Read .claude/agents/<agent>.md and follow it.`.
  Claude Code reads a new or edited agent file in the running session, but not in a folder that `--add-dir` added.

## 6. Judge each hunk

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

If a deleted text holds a reason that the project must keep, put it in the commit message.

## 7. Bring the errors to zero

The hook checks whole files, so check each file of the commit.

1. Run `tersely check --fix` on the files of the commit, and undo each fix that changes the meaning.
2. Run `tersely check` on the files of the commit, and fix each error.
   An editor leaves an error that needs a fact that its code does not show, such as the reason of an expectation.
   An error that the suppressions file records does not count.
3. If an error lies outside the scope, ask the user whether to widen the scope.
   The other choice is to record the old errors with `tersely check --suppress-all`.
4. If an approved change can affect behavior or tests, such as the example in a doc comment, run the tests again.

A warning or a suggestion marks a candidate.
Change the comment only if it breaks a rule.

## 8. Report

In the reply before the commit, name these things:

- The rule documents that you used, or that you used the defaults
- The verdict of each hunk, with the reason of each rejection
- The output of the last run of `tersely check`
- What went into the commit message

## Which comments stay

In an inline comment, delete each sentence that says what the code does or how it does it, and keep the why.
The why is what the code cannot say: a reason, a constraint, a warning, or an outside fact.

- A sentence that reads as how can hold a why.
  Take the why out of such a sentence, and write it again.
- Delete a history of the code, unless it explains why the code is as it is.
  The history can be of the change that you commit now, such as `// Now uses a map.`.
  It can also be of earlier versions, such as `// This was a list before 0.3.`.
  However, keep a rejected alternative and its reason, the measurement behind a choice, and an attempt that failed.
  They stop the next reader from a return to the obvious way.
  A measurement keeps its conditions or its source.
- The reader of a doc comment is a caller who does not read the code, so what the item does is its content.
  A doc comment first says what its item is or what it does.
  Delete a doc comment whose item says enough with its name and its signature.
- A test whose name says which case it checks needs no doc comment.
  Otherwise, its doc comment says only what the name cannot say, such as why the test takes its input.
- A file header comment stays only for the usage of a script, the source of ported code, or a caution for the file.
- If the decision is unclear, keep the comment, because a deleted warning costs more than a redundant line.

| Old text | New text |
|---|---|
| `// Loop over the rows and add up the widths.` | (deleted) |
| `// Copy the buffer before the call, because the callback can free it.` | `// The callback can free the buffer.` |
| `// Retry up to 3 times. The server drops the first request after a restart.` | `// The server drops the first request after a restart.` |
| `// The server closes an idle connection after 30 s.` | (stays) |

## The meaning checklist

A rewrite keeps the meaning of the old text.
Each of these things stays as it was:

- A condition, a purpose and a cause.
  "So that" states a purpose, and "so" states a result.
  The cause and the effect do not change places.
- A hypothesis.
  If the old text uses `would`, state its hidden condition with "If" or "Without".
  Do not turn a hypothesis into a fact or into a possibility.
- The strength of each claim.
  A possibility stays a possibility, a requirement stays a requirement, and a fact stays a fact.
  A word of frequency or likelihood, such as `usually`, `rarely` or `probably`, stays.
  A `should` about what a person or a caller does states a requirement.
  A `should` about the state of the program states an expectation.
  A `should` becomes `must` only if it states a requirement.
  If it states an expectation, such as `This should never happen`, state the reason or the condition that makes it true.
  If it states advice, state the fact behind the advice.
  Do not turn an expectation or advice into a bare fact or a requirement.
- Each word of quantity, such as "every", "each", "all" and "only", and each negation.
- The relation between the parts of a sentence that you split.
  A connective, such as "because" or "so", keeps it.
  No piece of the old sentence stays behind as a fragment.

Two changes look like fixes but change the meaning:

- A relative clause, such as `where two columns share their type`, narrows a noun.
  It is not a condition, so it stays after its noun.
- A sentence that states one relation between several things states one fact.
  Do not split it.
