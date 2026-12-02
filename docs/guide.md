# Guide

This guide brings Tersely into a project, at its start or later.
After that, the rules of Tersely are the rules of the comments and the documents of the project.
The steps take a project with many old comments, and a new project skips the steps for old errors.

## 1. Look at the findings

Run the check on the whole repository:

```sh
uvx tersely check --statistics
uvx tersely check --min-severity suggestion
```

- `--statistics` prints the number of findings of each rule, so you see which rules the project breaks most.
- The output shows errors and warnings by default.
  A suggestion marks a candidate, and `--min-severity suggestion` shows it.
- `tersely rules RULE` explains a rule, with examples that it reports and examples that it does not.

## 2. Choose the settings

Write the settings in `.tersely.toml` at the root of the repository (see [Configuration](configuration.md)).
Start with these keys:

- `exclude` for the files that the project does not write, such as vendored code and generated files.
- `line-length` for the width of the code formatter of the project, 120 by default.
- `line-tags` and `paragraph-tags` for the tags and the labels of the doc comments, such as `@contract` or `Returns:`.
- `block-ignores` for a license text in comments (see [Skip a license notice](configuration.md#skip-a-license-notice)).
  `token-ignores` takes a line of a Markdown dialect, such as an admonition of mkdocs.
- `terms` for the names of the project, such as `row` in place of `record`.
- `required-version` for the version of Tersely that the project uses.

`select` brings in the rules one at a time.
To take all rules at once, keep `select` empty, and record the old errors in step 4.

## 3. Fix the layout

```sh
uvx tersely check --fix
git diff
```

A safe fix changes only the spaces and the line breaks of comments and of Markdown (see [Fixes](cli.md#fixes)).
Read the diff, and commit it on its own, so a review of a later change does not hold it.

## 4. Record the old errors

```sh
uvx tersely check --suppress-all
```

The check records the number of errors of each rule in each file in `tersely-suppressions.json`.
Commit the file, and the check then reports only new errors.
When the number of errors of a file drops, the check stops with exit status 2.
Run `tersely check --prune-suppressions` then, and commit the file again (see [Suppressions file](cli.md#suppressions-file)).

## 5. Check each commit and each pull request

Add the pre-commit hooks and the GitHub Action, as the [README](../README.md#pre-commit) shows.
The hook `check` blocks a commit while an error remains in its files, and `check-msg` checks the commit message.
The Action shows each finding as an annotation of the pull request.
To fail a check on warnings too, run `tersely check --max-warnings 0` in CI.

## 6. Give the rules to the agents

Install the skills with the Claude Code plugin or with `tersely init` (see the [README](../README.md#setups)).
If the project has its own rule documents for comments, import them in `AGENTS.md` or `CLAUDE.md` with `@`, or link to them.
The skills follow these documents, and without them they follow the defaults of Tersely.

An agent runs `tersely-review` right before each commit.
The skill keeps the comments of each change in line, so later commits add no old kind of comment.

## 7. Audit the old comments

Ask an agent to audit a folder or a set of files, and the agent runs `tersely-audit` with you (see [The skills](skills.md)).
One run covers about 1,000 lines of comments, so split a large project into several runs.
After each run, run `tersely check --prune-suppressions`, and commit the comments and the suppressions file.

## Clear a finding

- Fix the text, and run `tersely rules RULE` if the remedy is not clear.
- `tersely check --fix` fixes the findings of the layout, such as `LineBreak` and `OneSentencePerLine`.
- A warning or a suggestion marks a candidate.
  Change the text only if it breaks the rule.
- If a finding is wrong, suppress it with a directive that holds a reason of at least three words:

  ```python
  # tersely: ignore-next-line[Modals] the next line quotes a style guide
  ```

  See [Inline suppression](cli.md#inline-suppression) for the other forms.
