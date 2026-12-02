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

{{include:load-rules}}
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

{{include:models}}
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

{{include:start-agents}}

The artifact is the answer of the user: the regions, the terms, the models and the choices.

## Stage 1: Decide the deletions

{{include:worktrees}}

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

{{include:need}}

## The meaning checklist

{{include:meaning}}
