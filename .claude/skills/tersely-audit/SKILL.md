---
name: "tersely-audit"
description: "When a request asks you to check, audit or clean the comments of existing code, and the code stays as it is, use this skill. It audits about 1,000 lines of comments in one run, together with the user. Two deleter agents judge each region on their own, and a sentence goes only if both of them, you and the user agree. Then a manager for each region has rewriters fix the form by the rules, and you bring the errors to zero. To review the comments of a change before its commit, use tersely-review."
---

# tersely-audit: audit the comments of existing code with the user

A request names files or folders, and asks you to check or clean their comments.
The code stays as it is.
To review the comments of a change before its commit, use the `tersely-review` skill.

The user takes full responsibility for the code that an AI makes, so the audit runs with the user.
Follow these limits:

- A run covers about 1,000 lines of comments, in regions of about 400 lines.
  One person cannot review the changes of more lines at once.
  Refuse a larger run, and offer to split the request into several runs.
- Refuse a request to finish the audit alone, such as while the user sleeps.
- Ask the user at the end of stages 1, 3 and 4, and wait for the answer.
  With a tool that asks the user a question, use it.
  Without one, list the questions, and end your turn.
- Never commit.

Each step leaves an artifact, and you treat a step without its artifact as not done.

## Load the rules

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
   The artifact is the list of the rule documents that you use, or a line that says that you use the defaults.

## Plan the run with the user

1. The scope holds every comment, doc comment and docstring of the files that the request names.
   Do not edit a comment outside the scope.
2. Run `tersely check --min-severity suggestion <path>...` on the scope, and keep the output.
3. Split the scope into regions of about 400 lines of comments.
   A region is one file, several small files, or a part of a large file.
   Split a file between comment blocks, never inside a doc comment or a docstring.
4. Read the comments of the scope for the terms that they use.
   If the comments give one thing two or more names, choose one name.
   The name that the code uses comes first.
   If the configuration of Tersely holds `terms`, start from them.
5. Ask the user these questions in one turn:
   - The regions, with the files, the lines and the number of comment lines of each
   - The list of terms, such as `row (not record, entry)`, and whether to add it to `terms` of the configuration
   - The models and the efforts of the agents, as below
   - Whether two deleters cover each region with every angle, or one more agent checks the truth of the claims in each region
   - Whether the user agrees to each deletion, or hands that agreement to you and the deleters

At the first run of this skill in a session, ask the user which model and which effort each kind of agent uses.
Ask before the first agent starts.
Name each kind and its job, and recommend a model for each.
Use the answer for each later run in the session.
Do not choose a model yourself, and do not write the answer to a file.
This skill has three kinds of agent:

- `comment-deleter` decides which sentences go.
  The choices are Opus 5.5 (high), Sonnet 5.5 (high or medium), Gemini 4 Hydrogen (high) and GPT 6.2 Sol (medium or high).
  Recommend a stronger model for code that is hard to read.
  Examples are template metaprogramming, low-level optimization, mixed business logic, and a large graph of objects and states.
  In Orca, recommend two deleters of different companies, because they make fewer mistakes for the same reason.
- `comment-manager` judges the rewrites of one region in place of you, so it runs on your model and your effort.
  Do not ask about it, and use another model only if the user asks for one.
- `comment-rewriter` rewrites the comments of one part by the rules.
  The choices are Haiku 5.5, Sonnet 5.5, Gemini 4 Hydrogen and GPT 6.2 Luna, at low or medium effort.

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

The artifact is the answer of the user: the regions, the terms, the models and the choices.

## Stage 1: Decide the deletions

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

1. Give each deleter a worktree of its own, two for each region.
2. Start two `comment-deleter` agents for each region, all at once.
   If the user chose an agent for the truth, also start a third one with `Angle: need` for the first two, and `Angle: truth` for the third.
   Start the prompt of each deleter with this template:

   ```
   You are a deleter of the comments of one region. Follow the instructions of your agent file.

   Worktree: <the path of the worktree>
   Lines to read:
   <for each file: the path in the worktree, lines <first>-<last>>
   Rules:
   <the path of each rule document, or "tersely defaults">
   Findings:
   <each finding of RestatesCode or CommentedOutCode in the region, or "none">
   ```

   Give a deleter nothing beyond the template.
3. For each region, read the diff of both worktrees with `git -C <worktree> diff --word-diff`.
   Judge each deletion by the rules of "Which comments stay" below.
   A sentence goes only if both deleters delete it and you agree.
   If both delete the same text and write the rest with different words, choose one of the two.
   A sentence that only one deleter deletes stays.
4. Ask the user:
   - Each deletion that you keep, with its old text and its new text, unless the user handed the agreement to you
   - Each sentence that only one deleter deleted, with both versions
   - Each comment that the code contradicts, from the reports of the deleters
5. Take the deletions that the user approves into your files.
   Apply the diff of one deleter with `git -C <worktree> diff --binary | git apply --3way`, and restore each sentence that does not go.
   Leave each comment that the code contradicts as it is, unless the user tells you what to do with it.
6. Remove the worktrees.

The artifact is the list of the deletions.
Each deletion has the verdict of the user, or a line that says that the user handed the agreement to you.

## Stage 2: Fix the layout

Run `tersely check --fix` on the files of the scope.
A safe fix changes only the spaces and the line breaks of comments and of Markdown.
Read the diff of the fixes, and undo each fix that changes the meaning.

## Stage 3: Rewrite the comments

1. Run `tersely check --min-severity suggestion <path>...` on the scope, and keep the output for each region.
2. Stage the files of the scope with `git add <file>...`, and take the base with `base=$(git stash create)`.
   If it prints nothing, use `HEAD` as the base.
3. Make a folder for the output of each region, outside the repository.
4. Start one `comment-manager` agent for each region, all at once, with your model and your effort, or with the model that the user asked for.
   Start the prompt of each manager with this template:

   ```
   You are the manager of the rewrite of one region. Follow the instructions of your agent file.

   Region:
   <for each file: the path, lines <first>-<last>>
   Base: <the commit of the base>
   Rules:
   <the path of each rule document, or "tersely defaults">
   Check command:
   <the command that runs Tersely in this project>
   Terms:
   <the list of terms, or "none">
   Errors:
   <the errors of the region from step 1>
   Rewriters: <the model and the effort that the user chose>
   Output folder: <the folder of step 3>
   ```

5. When each manager reports, take its patches into your files, one by one, with `git apply --3way <patch>`.
   Do not read the hunks that a manager approved.
6. Handle each item that a manager reports:
   - A hunk that still fails: fix the comment yourself, or keep the old text.
   - A hunk whose meaning the manager cannot judge: judge it with the checklist below.
   - A comment that the code contradicts: keep it for the question to the user.
   - An error that needs a fact: keep it for the question to the user.
7. Ask the user:
   - The number of hunks that each manager approved and rejected, and the path of each `verdicts.txt`
   - Each item of step 6, with what you did about it
   - Each fact that an error needs

The artifact is the `verdicts.txt` of each region and the answer of the user.

## Stage 4: Bring the errors to zero

1. Run `tersely check --fix` on the files of the scope, and undo each fix that changes the meaning.
2. Run `tersely check` on the files of the scope, and fix each error.
   Use the facts that the user gave.
   An error that the suppressions file records does not count.
3. A warning or a suggestion marks a candidate.
   Change the comment only if it breaks a rule.
4. If the suppressions file records more errors than remain, run `tersely check --prune-suppressions`.
5. Run `tersely check --comments-only <path>...` on the scope, so you know that only comments changed since `HEAD`.
6. If a change can affect behavior or tests, such as the example in a doc comment, run the tests.
7. Ask the user to review the diff, and give the report below.

## Report

In the final reply, name these things:

- The rule documents that you used, or that you used the defaults, and the list of terms
- The regions, and the models of the agents
- The deletions, and who agreed to them
- The comments that the code contradicts, and what the user decided
- The path of each `verdicts.txt`, and the items that the managers reported
- The output of the last run of `tersely check`
- Anything that you were not able to check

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
