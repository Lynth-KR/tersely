<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-dark.svg">
    <img alt="Tersely." src="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-light.svg">
  </picture>
</h1>

Tersely checks technical English for terse, unambiguous text in documents, code comments and commit messages.
It has five parts:

- The **Vale rules** in `vale/Tersely/` are 21 rules for phrasal verbs, passive voice, contractions, ambiguity, names of code, and the habits of generated text.
- **`tersely check`** is the linter.
  It checks the comments of code files and the Markdown files under one configuration.
  Each finding has a rule ID and a severity, and a directive can suppress it.
- **Skills and agents** (`ai/`): two skills tell an agent how to get its comments into shape.
  `tersely-review` reviews the comments of a change right before its commit, and `tersely-audit` audits the comments of existing code with you.
- The **pre-commit hook** blocks a commit while an error remains in its files.
- **`tersely check-msg`** checks a commit message with the Vale rules.

To bring Tersely into a project, follow the [guide](https://github.com/Lynth-KR/tersely/blob/main/docs/guide.md).

## Requirements

- Python 3.11 or later.
- `uv`, for `uvx tersely`.
- git, for `git interpret-trailers` in `check-msg`, and for the worktrees of `tersely-review`.
  In a git repository, `tersely check` also takes the files of a folder from git, so `.gitignore` applies.
- A wheel of Tersely for your platform: Linux (glibc), macOS 13 or later, or Windows, on x86-64 or ARM64.
  The wheel holds `tersely-vale`, the build of Vale 3.29.0 that Tersely reads prose with, so you install nothing else.
  On another platform, pip builds Tersely from the sdist without `tersely-vale`.
  Tersely does not run without it: `tersely check` and `check-msg` stop with exit status 2.

## Which setup to use

| You want | Use |
|---|---|
| The skills and the agents in Claude Code, with no file in your project | [Claude Code plugin](#claude-code-plugin) |
| The same files copied into your project | [`tersely init`](#tersely-init) |
| A check on each commit | [pre-commit](#pre-commit) |
| A check on each pull request | [GitHub Action](#github-action) |
| A check that you run by hand | [CLI](#cli) |

## Setups

The skills and the agents run in Claude Code and in Orca, with Opus 5.5 as the main model.
The project does not check other platforms or main models, and a contribution that adds one is welcome.

### Claude Code plugin

Install the plugin from the marketplace in this repository:

```text
/plugin marketplace add Lynth-KR/tersely
/plugin install tersely@tersely
```

Claude Code 2.1.275 and later also install in one step:

```text
/plugin install tersely --marketplace Lynth-KR/tersely
```

The plugin provides the skills `tersely:tersely-review` and `tersely:tersely-audit`, and the agents `tersely:comment-editor`, `tersely:comment-deleter`, `tersely:comment-manager` and `tersely:comment-rewriter`.
After `tersely init`, the agents have no prefix.

### tersely init

`tersely init` copies the skills and the agents into the current project, in `.claude/skills/` and `.claude/agents/`:

```sh
uvx tersely init
```

It does not overwrite a file that exists, unless you pass `--force`.

### pre-commit

```yaml
repos:
  - repo: https://github.com/Lynth-KR/tersely
    rev: v0.0.4
    hooks:
      - id: check
      - id: check-msg
        stages: [commit-msg]
```

Install both hook types:

```sh
pre-commit install
pre-commit install --hook-type commit-msg
```

`check` checks every line of the comments and the Markdown of the files that pre-commit passes to it.
It blocks the commit while an error remains in these files.
It skips the files that Tersely does not read or that the configuration excludes, and prints no note for them.
An error that the suppressions file records does not count (see [Suppressions file](https://github.com/Lynth-KR/tersely/blob/main/docs/cli.md#suppressions-file)).

### GitHub Action

```yaml
- uses: Lynth-KR/tersely@v0.0.4
  with:
    min-severity: warning
```

The action runs `tersely check --format github`, so each finding is an annotation of the pull request.
It installs the release of Tersely of its own version from PyPI, so use it at a release tag.
The inputs are `min-severity` (default `warning`) and `paths` (default: the repository).
Only a finding of the severity `error` fails the check.

### CLI

```sh
uvx tersely check
uvx tersely check --fix
uvx tersely rules PassiveVoice
uvx tersely check-msg .git/COMMIT_EDITMSG
```

`tersely check` checks the comments and the Markdown files under the paths that you name, or under the current folder.
It prints each finding as `path:line:column: severity: [Rule] message`, and it exits 1 while an error remains:

```text
demo.md:3:12: error: [Modals] the modal verb "might": use can, will or must
demo.py:2:22: error: [OneSentencePerLine] two sentences on one line: start the second on a line of its own
```

`--fix` fixes the line breaks of comments and of Markdown, and `tersely rules RULE` explains a rule with examples.

## The skills

At its first run in a session, a skill asks you which model and which effort each of its agents uses.

- With `tersely-review`, editor agents edit the comments of a change right before its commit, and the main agent judges each hunk.
- With `tersely-audit`, the main agent audits about 1,000 lines of comments of existing code with you, in four stages, and it never commits.

## Documentation

- The [guide](https://github.com/Lynth-KR/tersely/blob/main/docs/guide.md) brings Tersely into a project, step by step.
- [The command line](https://github.com/Lynth-KR/tersely/blob/main/docs/cli.md) describes the commands and their options, the output, the fixes, the directives and the suppressions file.
- [Configuration](https://github.com/Lynth-KR/tersely/blob/main/docs/configuration.md) lists the files that Tersely reads and the settings.
- [Rules](https://github.com/Lynth-KR/tersely/blob/main/docs/rules.md) describes each rule, and how Tersely decides which text is prose.
- [The skills](https://github.com/Lynth-KR/tersely/blob/main/docs/skills.md) describes how the two skills and their agents work.

To contribute, read [`CONTRIBUTING.md`](https://github.com/Lynth-KR/tersely/blob/main/CONTRIBUTING.md).
