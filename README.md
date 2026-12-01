<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-dark.svg">
    <img alt="Tersely." src="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-light.svg">
  </picture>
</h1>

Tersely checks technical English for terse, unambiguous text in documents, code comments and commit messages.
It has five parts:

- **Vale rules** (`vale/Tersely/`): 24 rules for modal verbs, phrasal verbs, passive voice, contractions, ambiguity, American spelling, and the habits of generated text.
- **`tersely check`**: the linter.
  It checks the comments of code files and the Markdown files under one configuration.
  In a comment, it checks the rules that a program can check, and it runs the Vale rules on the prose.
  In a Markdown file, it runs the Vale rules.
  Each finding has a rule ID and a severity, and a directive can suppress it (see [Rules](#rules) and [Inline suppression](#inline-suppression)).
- **Skill and reviewer** (`ai/`): the skill tells an agent to audit the comments that it writes, and the comments of existing code that a request names.
  The reviewer subagent `comment-reviewer` checks the form of a batch of comments.
- **Stop hook**: when a Claude Code turn ends, it runs `tersely check` on the change.
- **`tersely check-msg`**: checks a commit message with the Vale rules.

## Requirements

- Python 3.11 or later.
- `uv`, for `uvx tersely` and for the Stop hook, which runs `uvx`.
- git, for `tersely check --diff` and `--base`, and for `git interpret-trailers` in `check-msg`.
  In a git repository, `tersely check` also takes the files of a folder from git, so `.gitignore` applies.
- Vale, on `PATH` or in the cache of Tersely.
  `tersely vale sync` downloads Vale 3.29.0 into `~/.cache/tersely/vale/3.29.0` and checks its SHA-256.
  If `vale` is on `PATH`, it does nothing.
  Without Vale, `tersely check` stops with exit status 2, unless you pass `--no-vale`.

## Which setup to use

| You want | Use |
|---|---|
| The skill, the reviewer and the Stop hook in Claude Code, with no file in your project | [Claude Code plugin](#claude-code-plugin) |
| The same files copied into your project, or the skill and the reviewer for Codex or Antigravity | [`tersely init`](#tersely-init) |
| A check on each commit | [pre-commit](#pre-commit) |
| A check on each pull request | [GitHub Action](#github-action) |
| The Vale rules in your own Vale setup | [Vale only](#vale-only) |
| A check that you run by hand | [CLI](#cli) |

## Setups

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

The plugin provides the skill `tersely:tersely`, the reviewer subagent `tersely:comment-reviewer`, and the Stop hook.
After `tersely init`, the reviewer is `comment-reviewer`, with no prefix.
The Stop hook comes from the plugin or from `tersely init`.
Use one of them, because both run the same hook.

### tersely init

`tersely init` copies the skill, the reviewer and `.vale.ini` into the current project:

```sh
uvx tersely init --agent claude
uvx tersely init --agent codex
uvx tersely init --agent antigravity
uvx tersely init --agent all
```

- `--agent claude` writes `.claude/skills/tersely/SKILL.md` and `.claude/agents/comment-reviewer.md`, and adds the Stop hook to `.claude/settings.json`.
- `--agent codex` writes `.agents/skills/tersely/SKILL.md` and `.codex/agents/comment-reviewer.toml`.
  Codex reads skills from `.agents/skills/` and custom subagents from `.codex/agents/`.
  Codex reads `.codex/agents/` only in a project that you trust.
  The file of a Codex subagent cannot make the agent read-only, so the instructions of the reviewer forbid edits.
- `--agent antigravity` writes `.agents/skills/tersely/SKILL.md` and `.agents/agents/comment-reviewer.md`.
  Antigravity reads both from `.agents/`.
  The reviewer uses the model of the main session (`model: inherit`).
- `--agent all` writes all of these files.
  Codex and Antigravity share the skill file, so `init` writes it once.
- `--reviewer-model` sets the model of the reviewer.
  The defaults are `haiku` for `claude`, `gpt-6-luna` for `codex` and `inherit` for `antigravity`.
  The reviewer of `codex` also has the reasoning effort `low`.
  `--reviewer-model` does not work with `--agent all`.
- `--no-hook` does not touch `.claude/settings.json`, and `--no-vale-ini` does not write `.vale.ini`.
- `init` does not overwrite a file that exists, unless you pass `--force`.
- `--dir` sets the project folder.

The `.vale.ini` that `init` writes is for Vale itself, such as the Vale extension of an editor.
It loads the rules from the release package, and it names the Markdown files only.
`tersely check` does not read it.
Run `uvx tersely vale sync` after `init` to download Vale and the rules.

### pre-commit

```yaml
repos:
  - repo: https://github.com/Lynth-KR/tersely
    rev: v0.0.3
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
Both hooks need Vale.

### GitHub Action

```yaml
- uses: Lynth-KR/tersely@v0.0.3
  with:
    min-severity: warning
```

The action runs `tersely check --format github`, so each finding is an annotation of the pull request.
If `vale` is not on `PATH`, it installs Vale.
It needs no `.vale.ini`.
The inputs are `min-severity` (default `warning`), `paths` (default: the repository), `no-vale` (default `false`) and `vale-version`.
Only a finding of the severity `error` fails the check.

### Vale only

Add the release package and the grammars to `.vale.ini` and run `vale sync`:

```ini
StylesPath = styles
MinAlertLevel = warning
Packages = https://github.com/Lynth-KR/tersely/releases/latest/download/Tersely.zip
Grammars = python, cpp, c, rust, go, typescript, tsx, javascript, java, kotlin, csharp, ruby, lua

[formats]
hh = cpp
hxx = cpp

[*.md]
BasedOnStyles = Tersely

[*.{py,rs,c,h,cpp,hpp,cc,cxx,hh,hxx,go,ts,tsx,mts,cts,js,jsx,mjs,cjs,java,kt,kts,cs,rb,lua}]
BasedOnStyles = Tersely
```

In a code file, Vale reads only the comments.
It finds them through the grammars that `vale sync` downloads.
Without a grammar, Vale reads a string that holds `//` or `#` as a comment.
Vale has no grammar for Swift or Scala, so the section for code files does not list them.
`[formats]` maps `.hh` and `.hxx` to the C++ grammar, because Vale does not map them.
This setup enables every rule in comments, because no structural check of Tersely runs beside it.
Tersely does not run in this setup, so its configuration and its directives do not apply.
Vale's own `vale off`, `BlockIgnores` and `TokenIgnores` have no effect in code files.
So you cannot skip a license notice in a comment, and you must drop the whole file.
Use `tersely check` if you need these controls.

### CLI

```sh
uvx tersely vale sync
uvx tersely check
uvx tersely check --diff
uvx tersely rules
uvx tersely check-msg .git/COMMIT_EDITMSG
```

- `check` checks the comments of the code files and the Markdown files (`*.md`, `*.markdown`) under the paths that you name.
  - Without a path, it checks the current folder.
  - In a git repository, a folder yields the files that git tracks or lists as new.
    Outside one, a folder yields the files under it, except those in a folder whose name starts with a dot.
    A folder yields only the files that `exclude` does not name and that Tersely reads.
  - `check` checks a file that you name, even if git ignores it or it is outside the repository.
    If `exclude` names it, or Tersely does not read its kind, `check` skips it and prints a note.
  - If no file is left to check, `check` prints a note and exits 0.
  - `-` checks standard input as the file that `--stdin-filename PATH` names.
    The name sets the kind of the text, the globs of the configuration that apply, and the path in the output.
  - It checks every line of these files.
    `--diff` checks only the lines that the working tree adds or changes, against `HEAD`.
    `--base REV` checks only the lines that change since the merge base of `HEAD` and `REV`.
  - `--exclude GLOB` skips the files that the glob names, in addition to `exclude` of the configuration.
  - `--no-vale` runs the structural checks only, so a Markdown file has no finding except an invalid directive.
  - `--min-severity` and `--format` set the output (see [Severity and exit status](#severity-and-exit-status) and [What a finding looks like](#what-a-finding-looks-like)).
  - `--hook [claude|generic]` runs `check` as an agent hook (see [The Stop hook and the reviewer](#the-stop-hook-and-the-reviewer)).
- `rules` prints each rule ID with its severity and a description.
  The severity is the one that the configuration gives (see [Configuration](#configuration)), and a changed severity shows its default.
- `vale sync` finds or downloads Vale.
  If `.vale.ini` exists in the current folder, it also runs `vale sync` to download the packages of that file.
  `--force` downloads Vale again.
- `check-msg` checks a commit message file with the Vale rules.
  It ignores lines that start with `#`, the text after a scissors line, and a type prefix such as `fix:` on the first line.
  In the last paragraph, it skips a line if git reports the line as a trailer and the key is in the list below.
  The rules check a line such as `Reason: this should never happen.`, because `Reason` is not in the list.
  A finding has the line and the column of the file, as if the skipped text were still there.
  `severity`, `ignore`, `min-severity`, `--min-severity` and `--format` apply as they do to `check`.

The list of trailer keys has these entries:

- Each key that ends in `-by`, such as `Signed-off-by` or `Co-authored-by`.
- These keys: `Change-Id`, `Fixes`, `Closes`, `Resolves`, `Refs`, `See-also`, `Cc`, `Bug`, `Link`, `Issue` and `Ticket`.
- The keys in `trailers` of the configuration (see [Configuration](#configuration)).

Without a configuration, only the first two entries apply.

## Severity and exit status

Each rule has a severity: `suggestion`, `warning` or `error`.

- A structural rule is an `error`.
  A Vale rule has the level of its rule file (see [Vale rules](#vale-rules)).
- `severity` in the configuration changes the severity of a rule (see [Configuration](#configuration)).
- The output shows the findings of the severity `min-severity` and above.
  `min-severity` of the configuration sets it, `--min-severity` overrides it, and the default is `warning`.
- `check` and `check-msg` exit 1 if a finding of the severity `error` remains, whether the output shows it or not.
  A `warning` or a `suggestion` does not change the exit status.
- They exit 2 in these cases:
  - A path, the configuration or the command line is wrong.
  - Vale fails, or no Vale is available and you do not pass `--no-vale`.
  - A path that you name does not exist.
  - `--diff` or `--base` runs outside a git repository.
- Otherwise, they exit 0.

## Configuration

Write the settings in `.tersely.toml` at the root of the repository, with the keys at the top level.
Outside a git repository, Tersely reads them from the nearest folder at or above the current folder that holds `.tersely.toml` or `pyproject.toml`.

```toml
exclude = ["vendor/*", "*.generated.py"]
ignore = ["British"]
min-severity = "warning"
line-length = 100
block-ignores = ['(?s)Permission is hereby granted.*?DEALINGS IN\s+THE\s+SOFTWARE\.']
token-ignores = ['Copyright (\(c\) )?\d{4}.*']
trailers = ["Jira", "Reviewed-on"]

[severity]
SentenceLength = "warning"
Overused = "warning"

[per-file-ignores]
"tests/*" = ["SentenceLength"]
```

If `.tersely.toml` does not exist, Tersely reads the same keys from `[tool.tersely]` in `pyproject.toml` at the root:

```toml
[tool.tersely]
exclude = ["vendor/*", "*.generated.py"]

[tool.tersely.per-file-ignores]
"tests/*" = ["SentenceLength"]
```

If `.tersely.toml` exists, Tersely does not read `pyproject.toml`.

- `exclude` is a list of globs.
  A glob matches the path from the repository root, and `*` also matches `/`.
  `tersely check` skips the matching files for every rule.
  These globs add to each `--exclude` glob.
- `ignore` is a list of rule IDs that do not apply to any file.
  The IDs are the structural rules and the Vale rules (see [Rules](#rules)).
  `Suppression` cannot be in the list.
- `severity` is a table from a rule ID to a severity: `suggestion`, `warning` or `error`.
  It replaces the default severity of the rule (see [Severity and exit status](#severity-and-exit-status)).
  If a rule is in `ignore`, the rule does not apply, whatever its severity.
  `Suppression` cannot be in the table.
- `min-severity` is the lowest severity that the output shows, `warning` by default.
- `line-length` is the number of columns of a full line, 120 by default.
  `LineLength` and `LineBreak` use it.
- `per-file-ignores` is a table from a glob to a list of rule IDs.
  The rules do not apply to the files that the glob matches.
  The globs work as the globs of `exclude` do.
- `block-ignores` is a list of regular expressions.
  In a code file, Tersely matches each expression against the text of each comment block.
  A comment block is the comment lines that follow each other, joined with newlines, in source order.
  A comment after code on its line is a block of its own.
  In a Markdown file, Tersely matches each expression against the whole file.
  The expressions use Python `re` with no flags.
  Write `(?s)` at the start of an expression to let `.` match a newline.
- `token-ignores` is a list of regular expressions.
  Tersely matches each expression within each comment line, and within each line of a Markdown file.
- Tersely replaces each match of `block-ignores` and `token-ignores` with spaces of the same length, and it keeps the newlines.
  This happens before any check runs.
  So neither the structural checks nor Vale see the text, and the positions of the other findings stay the same.
  See [Skip a license notice](#skip-a-license-notice).
- `trailers` is a list of trailer keys that `check-msg` does not check.
  The comparison ignores case.
- A missing file, table or key adds nothing.
  An unknown key, a value of the wrong type, an invalid regular expression or an unknown rule ID is an error.
  The command prints the error and exits 2.

### Skip a license notice

In comments, Tersely skips the lines that hold `SPDX-License-Identifier:`, `SPDX-FileCopyrightText:`, `REUSE-IgnoreStart` or `REUSE-IgnoreEnd`.
It checks the other lines of a license notice, such as the text of the MIT license.
Name the notice in `block-ignores`, and a copyright line in `token-ignores`:

```toml
block-ignores = [
  # The MIT license, from its grant to its last line.
  '(?s)Permission is hereby granted.*?DEALINGS IN\s+THE\s+SOFTWARE\.',
  # The Apache License 2.0, from its first line to its last line.
  '(?s)Licensed under the Apache License.*?limitations under the License\.',
]
token-ignores = [
  # A copyright line, such as `Copyright (c) 2026 Name` or `Copyright 2026 Name`.
  'Copyright (\(c\) )?\d{4}.*',
]
```

Single quotes make a TOML literal string, so the backslashes need no escape.
The expressions match the text of the comment without its delimiters, such as `#` or `//`.
They match whatever line breaks the notice has.

## Rules

`tersely check` prints each finding with the ID of its rule.
`tersely rules` prints the structural rules below and the Vale rules, with their severities.

### Structural rules

The structural rules check comments only.
Each one is an `error` unless `severity` changes it.

| Rule | Flags |
|---|---|
| `Modals` | `should`, `would`, `may`, `might`, `could` and `shall` |
| `Semicolon` | A semicolon |
| `British` | A British spelling |
| `SentenceLength` | A sentence of more than 25 words |
| `Ascii` | A character outside ASCII, unless it is in backticks |
| `OneSentencePerLine` | Two sentences on one line |
| `LineBreak` | A line that breaks inside a sentence before it is full (`line-length`, 120 columns by default) |
| `LineLength` | A comment line longer than `line-length`. The rule does not flag a line if a line break does not make it shorter, such as a line with a long URL. The rule also does not flag a line if the code before the comment reaches the limit |
| `Banner` | A banner comment |
| `CommentedOutCode` | A comment that looks like commented-out code |
| `CppLineComment` | A `/* */` comment on lines of its own in C++. A `.h` file counts as C |
| `ExceptionReason` | A linter exception, such as `noqa`, `NOLINT` or a Rust `allow` attribute, with no reason next to it |
| `Suppression` | An invalid Tersely directive. Nothing can suppress this rule |

### Vale rules in comments

`tersely check` reads the comments of a file once, and it runs Vale once on the prose of all of them.
It gives Vale a plain-text copy of each file.
Each line of the copy keeps the comment text at its column of the source, and every other character is a space.
So a Vale finding has the path, the line, the column and the message of the source.
The rule ID is the Vale rule name without the prefix `Tersely.`, such as `PhrasalVerbs`.
The table in [Vale rules](#vale-rules) lists the rules.

- In comments, Vale does not run `SentenceLength`, `Semicolon`, `British` and `Modals`, because the structural checks cover them.
- Vale does not see code in a comment, a Tersely directive, a license line, or a line that is not a comment.
- Vale does not see text in backticks or in double quotes, or a linter exception such as `NOLINT(...)` or `noqa: ...`.
  The reason after an exception stays.

### Vale rules in Markdown

`tersely check` runs every Vale rule of Tersely on each Markdown file, through a copy with the text of `block-ignores` and `token-ignores` blank.
It does not read a `.vale.ini` of the repository.
The configuration, the directives, `--diff` and `--base` apply to a Markdown file as they apply to a comment.

## Inline suppression

If a finding is wrong, suppress it with a directive.
In a code file, a directive is a comment, in any comment syntax that Tersely reads:

```python
x = f(a)  # tersely: ignore[Modals] the sample quotes a style guide
# tersely: ignore-next-line[Modals, Semicolon] the next line quotes a style guide
# tersely: off[British] this block quotes a document in British English
# tersely: on
```

In a Markdown file, a directive is an HTML comment on a line of its own:

```markdown
<!-- tersely: ignore-next-line[Modals] the next line quotes a style guide -->
You should restart the server.
```

- `ignore[Rule, Rule] <reason>` suppresses the rules on the line of the directive.
- `ignore-next-line[Rule, Rule] <reason>` suppresses the rules on the next line.
- `off[Rule, Rule] <reason>` suppresses the rules from its line to the line of the next `on`.
- `on` closes each open `off`.
- The rule list can name each structural rule and each Vale rule.
- A directive needs a rule list and a reason of at least three words.
  No form disables every rule.
- An empty rule list, an unknown rule, a missing reason, an `on` with no `off`, and an `off` with no `on` before the end of the file are `Suppression` findings.
  An invalid directive suppresses nothing.
- The prose rules skip a directive, and a directive is not a linter exception.
- Directives work in every mode.

## Vale rules

The level of a rule file is the default severity of the rule.
`severity` in the configuration changes it (see [Severity and exit status](#severity-and-exit-status)).

| Rule | Level | Flags |
|---|---|---|
| `Ambiguity` | error | `and/or`, `etc.`, `e.g.`, `i.e.`, `and so on`, and `if necessary` |
| `Anthropomorphism` | suggestion | Code with intentions, such as `wants to` and `knows about` |
| `Assistant` | error | Chat-assistant voice, such as `I hope this helps` |
| `British` | error | British spelling, such as `colour`, `centre` and `analyse` |
| `Ceremony` | suggestion | Frames before the point, such as `Note that` and `Under the hood` |
| `Contractions` | error | Contractions, such as `don't`, `it's` and `we're`. A possessive `'s` is not a contraction |
| `EmDash` | error | The em dash |
| `EmptyQualifiers` | error | Adjectives that narrow nothing, such as `the appropriate handler` and `as needed` |
| `Headers` | suggestion | Headings of a template, such as `Understanding ...` and `Key Takeaways` |
| `Hedging` | suggestion | Hedges, such as `arguably` and `in most cases` |
| `Metaphor` | error | Analogy in place of mechanism, such as `acts as a`, `think of this as` and `akin to` |
| `Modals` | error | `should`, `would`, `may`, `might`, `could` and `shall` |
| `NegativeParallelism` | error | The pattern `It is not just X, it is Y` |
| `Overused` | suggestion | Words that generated text overuses, such as `robust`, `seamless` and `comprehensive` |
| `PassiveVoice` | warning | A be-verb followed by a past participle |
| `PhrasalVerbs` | error | Idiomatic phrasal verbs, such as `leave out` and `set up`. The rule file names the verb to use |
| `RestatesCode` | error | Comments that repeat the code, such as `This function returns` and `Loop through the` |
| `SelfPraise` | error | Comments that rate the code, such as `for readability` and `gracefully` |
| `Semicolon` | error | The semicolon |
| `SentenceLength` | error | A sentence of more than 25 words |
| `Transitions` | suggestion | Stock connectives, such as `Moreover,` and `Ultimately,` |
| `Tricolon` | suggestion | Three adverbs or three comparatives in a row |
| `VagueReasons` | error | A reason without the reason, such as `for various reasons` and `this is by design` |
| `Vocabulary` | error | Phrases that mark generated text, such as `delve`, `tapestry` and `in conclusion` |

## What a finding looks like

By default, `tersely check` prints `path:line:column: severity: [Rule] message` for each finding, on standard output.
The path is relative to the current folder:

```text
demo.md:3:25: error: [Modals] The modal verb 'might': use can, will or must.
demo.md:3:31: warning: [PassiveVoice] STE: passive voice. Name the agent and use the active voice.
demo.py:2:1: error: [British] the British spelling "colour"
demo.py:2:1: error: [OneSentencePerLine] two sentences on one line: start the second on a line of its own
demo.py:6:1: error: [Suppression] tersely: ignore needs a reason of at least three words
demo.py:8:12: error: [PhrasalVerbs] An idiomatic phrasal verb: 'leave out'. Use the one verb that states the action.
```

A structural finding has the column 1.

- `--format json` prints a JSON list with one object for each finding, with the keys `path`, `line`, `column`, `severity`, `rule` and `message`.
  With no finding, it prints an empty list.
- `--format github` prints a workflow command of GitHub Actions for each finding, so GitHub shows it as an annotation.
  A `suggestion` is a `notice`, because GitHub has no annotation of that name.

Notes and errors go to standard error.

## The Stop hook and the reviewer

When a turn ends, the Stop hook runs `uvx tersely@<version> check --diff --hook claude`.
It needs `uv` on `PATH`.

- The hook checks the lines that the change adds, in comments and in Markdown files, with the structural checks and with Vale.
  If no Vale is available, the hook prints a note and runs the structural checks only.
- The hook shows only the findings of the severity `error`, whatever `min-severity` is.
  So an agent does not change correct text to clear a warning.
  If an error remains, the hook prints the findings and exits 2, and Claude Code asks Claude to fix them.
  If a finding is wrong, Claude suppresses it with a directive and tells you.
- A loop guard stops a fix loop that a false finding causes.
  If Claude Code reports that the hook already ran in this turn, and the findings equal those of the last run, the hook exits 0.
  The hook keeps the last findings in the file `tersely-comments-hook` in the git directory.
- Outside a git repository, the hook exits 0 and prints nothing.
- `tersely init` merges the hook into `.claude/settings.json`.
  If the file is missing, `init` creates it.
  `init` keeps every other key and hook, and the indent of the file.
  If the same command is already there, `init` adds no hook.
  If the file holds a Tersely hook of another version, `init` replaces its command with the current one.
  This includes the hook of Tersely 0.0.1, which ran `lint comments --hook claude`.
  If the file is not valid JSON, `init` does not change it and exits with an error.

The skill covers two cases.
When an agent changes code, it writes comments freely, verifies the code, audits each comment that it touched, and then calls the reviewer.
When a request names existing code, the agent audits every comment of those files and calls the reviewer.
The code stays as it is.
If no `comment-reviewer` subagent exists, the skill tells the agent to do a second full pass itself.
The reviewer checks the form of the comments that the prompt gives it.
If the prompt lacks the code that it needs, it reads a file.
It never edits a file.
It does not find a comment that only repeats its code, so the main model judges that.

## Local development

Edit `ai/` for the skill and the reviewer, and `scripts/agents.toml` to choose the platforms and the reviewer models.
Then generate the copies, `hooks/hooks.json` and the version in `.claude-plugin/plugin.json`:

```sh
python3 scripts/sync-agents.py
python3 scripts/sync-agents.py --check
python3 -m unittest discover -s tests -v
python3 tests/run_tests.py
```

To contribute, read `CONTRIBUTING.md`.

Check Tersely with its own rules:

```sh
tersely check src scripts tests vale README.md
```
