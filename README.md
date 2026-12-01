<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-dark.svg">
    <img alt="Tersely." src="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-light.svg">
  </picture>
</h1>

Tersely checks technical English for terse, unambiguous text in documents, code comments and commit messages.
It has five parts:

- **Vale rules** (`vale/Tersely/`): 24 rules for modal verbs, phrasal verbs, passive voice, contractions, ambiguity, American spelling, and the habits of generated text.
- **Comment linter** (`src/tersely/comments/`): reads the comments of source files once.
  It checks the rules that a program can check, and it runs the Vale rules on the prose of the comments.
  Each finding has a rule ID, and a directive in a comment can suppress it (see [Comment linter rules](#comment-linter-rules) and [Inline suppression](#inline-suppression)).
- **Skill and reviewer** (`ai/`): the skill tells an agent to audit the comments that it writes.
  The reviewer subagent `comment-reviewer` checks the form of a batch of comments.
- **Stop hook**: when a Claude Code turn ends, it runs the comment linter.
- **`tersely check-msg`**: checks a commit message with the Vale rules.

## Requirements

- Python 3.11 or later.
- `uv`, for `uvx tersely` and for the Stop hook, which runs `uvx`.
- git.
  The comment linter works only in a git repository.
  `check-msg` also uses `git interpret-trailers` to find trailers.
- Vale, on `PATH` or in the cache of Tersely.
  `tersely vale sync` downloads Vale 3.29.0 into `~/.cache/tersely/vale/3.29.0` and checks its SHA-256.
  If `vale` is on `PATH`, it does nothing.
  Without Vale, the comment linter runs its structural checks only.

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

The `.vale.ini` that `init` writes loads the rules from the release package, and it names the Markdown files only.
The comment linter reads the comments of code files itself, so the file has no section for them.
Run `uvx tersely vale sync` after `init` to download Vale and the rules.

### pre-commit

```yaml
repos:
  - repo: https://github.com/Lynth-KR/tersely
    rev: v0.0.1
    hooks:
      - id: lint-comments
      - id: check-msg
        stages: [commit-msg]
```

Install both hook types:

```sh
pre-commit install
pre-commit install --hook-type commit-msg
```

`lint-comments` checks every comment of the files that pre-commit passes to it.
It runs Vale on the prose of the comments if Vale is available.
`check-msg` needs Vale.

### GitHub Action

```yaml
- uses: Lynth-KR/tersely@v0.0.1
  with:
    min-alert-level: error
```

The action runs `tersely lint all --all`.
If `vale` is not on `PATH`, it installs Vale.
It runs `tersely vale sync` to download the packages of your `.vale.ini`, if you have one.
It needs no `.vale.ini`.
The inputs are `min-alert-level` (default `error`), `paths` (default: the repository), `no-vale` (default `false`) and `vale-version`.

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
This setup enables every rule in comments, because no comment linter of Tersely runs beside it.
Tersely does not run in this setup, so its controls and its ignores do not apply.
The directives, `ignore`, `per-file-ignores`, `warn`, `exclude`, `block-ignores` and `token-ignores` have no effect.
Vale's own `vale off`, `BlockIgnores` and `TokenIgnores` have no effect in code files.
So you cannot skip a license notice in a comment, and you must drop the whole file.
Use `tersely lint comments` for code files if you need these controls.

### CLI

```sh
uvx tersely vale sync
uvx tersely lint comments --all
uvx tersely lint vale
uvx tersely lint all --all
uvx tersely check-msg .git/COMMIT_EDITMSG
```

- `lint comments` checks the lines that the change adds between `HEAD` and the working tree.
  `--all` checks every comment of the tracked and new files, or of the paths that you name.
  `--base REF` checks the change since the merge base with `REF`.
  `--exclude GLOB` excludes files.
  `--list-rules` prints each rule ID with a description and exits 0.
  The list has the structural rules and the Vale rules.
  It prints one finding per line to stderr.
  A finding of a rule in `warn` of the configuration is a warning, with the form `path:line: warning: [Rule] message`.
  If it finds a problem that is not a warning, it exits 1.
  Outside a git repository, it exits 2.
- `lint comments` also runs Vale once on the prose of all the comments (see [Vale rules in comments](#vale-rules-in-comments)).
  If no Vale is available, it runs the structural checks only and prints one note.
  `--no-vale` runs the structural checks only.
- `lint vale` checks documents with Vale.
  It runs Vale on the paths that you name, or on the current folder.
  If `.vale.ini` in the current folder names `Tersely`, Vale uses it.
  Otherwise, Tersely uses its own rules with the level `error` on Markdown files.
  Code files are the work of `lint comments`.
  If your `.vale.ini` has a section for code files, Vale reads them without the controls of Tersely.
  `--min-alert-level suggestion|warning|error` sets the level.
- `lint all` runs both.
  `--no-vale` skips Vale in both.
  If no Vale is available, `lint all` runs only the structural checks of the comment linter.
  `check` is another name for `lint all`.
- `vale sync` finds or downloads Vale.
  If `.vale.ini` exists in the current folder, it also runs `vale sync` to download the packages of that file.
  `--force` downloads Vale again.
- `check-msg` checks a commit message file with the Vale rules.
  It ignores lines that start with `#`, the text after a scissors line, and a type prefix such as `fix:` on the first line.
  In the last paragraph, it skips a line if git reports the line as a trailer and the key is in the list below.
  The rules check a line such as `Reason: this should never happen.`, because `Reason` is not in the list.

The list of trailer keys has these entries:

- Each key that ends in `-by`, such as `Signed-off-by` or `Co-authored-by`.
- These keys: `Change-Id`, `Fixes`, `Closes`, `Resolves`, `Refs`, `See-also`, `Cc`, `Bug`, `Link`, `Issue` and `Ticket`.
- The keys in `trailers` of the configuration (see [Configuration](#configuration)).

Outside a repository, or without a configuration, only the first two entries apply.

## Configuration

Write the settings in `.tersely.toml` at the root of the repository, with the keys at the top level:

```toml
exclude = ["vendor/*", "*.generated.py"]
ignore = ["British"]
warn = ["SentenceLength"]
line-length = 100
block-ignores = ['(?s)Permission is hereby granted.*?DEALINGS IN\s+THE\s+SOFTWARE\.']
token-ignores = ['Copyright (\(c\) )?\d{4}.*']
trailers = ["Jira", "Reviewed-on"]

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

- `exclude` is a list of globs for the comment linter.
  A glob matches the path from the repository root, and `*` also matches `/`.
  The linter skips the matching files for every rule.
  These globs add to each `--exclude` glob.
- `ignore` is a list of rule IDs that do not apply to any file.
  The IDs are the structural rules and the Vale rules that check comments (see [Comment linter rules](#comment-linter-rules)).
  `Suppression` cannot be in the list.
- `warn` is a list of rule IDs whose findings are warnings.
  The linter prints a warning, but the exit status is not 1.
  The `--hook` mode does not print warnings, so an agent fixes only the other findings.
  If a rule is in `ignore` and in `warn`, the rule does not apply.
  `Suppression` cannot be in the list.
- `line-length` is the number of columns of a full line, 120 by default.
  `LineLength` and `LineBreak` use it.
- `per-file-ignores` is a table from a glob to a list of rule IDs.
  The rules do not apply to the files that the glob matches.
  The globs work as the globs of `exclude` do.
- `block-ignores` is a list of regular expressions.
  Tersely matches each expression against the text of each comment block of a file.
  A comment block is the comment lines that follow each other, joined with newlines, in source order.
  A comment after code on its line is a block of its own.
  The expressions use Python `re` with no flags.
  Write `(?s)` at the start of an expression to let `.` match a newline.
- `token-ignores` is a list of regular expressions.
  Tersely matches each expression within each comment line.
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

The comment linter skips the lines that hold `SPDX-License-Identifier:`, `SPDX-FileCopyrightText:`, `REUSE-IgnoreStart` or `REUSE-IgnoreEnd`.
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

### Vale in documents

To disable one Vale rule in a document, set it to `NO` in `.vale.ini`:

```ini
[*.md]
BasedOnStyles = Tersely
Tersely.Hedging = NO
```

## Comment linter rules

The comment linter prints a finding with the ID of its rule.
`lint-comments --list-rules` prints the structural rules below and the Vale rules.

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

The comment linter reads the comments of a file once, and it runs Vale once on the prose of all of them.
It gives Vale a plain-text copy of each file.
Each line of the copy keeps the comment text at its column of the source, and every other character is a space.
So a Vale finding has the path, the line and the message of the source.
The rule ID is the Vale rule name without the prefix `Tersely.`, such as `PhrasalVerbs`.
The table in [Vale rules](#vale-rules) lists the rules.

- The comment linter does not run `SentenceLength`, `Semicolon`, `British` and `Modals` in Vale, because the structural checks cover them.
- Vale does not see code in a comment, a Tersely directive, a license line, or a line that is not a comment.
- Vale does not see text in backticks or in double quotes, or a linter exception such as `NOLINT(...)` or `noqa: ...`.
  The reason after an exception stays.
- A Vale rule at the level `error` makes a finding.
  A rule at the level `warning` makes a warning.
  A rule at the level `suggestion` shows nothing.
- Directives, `ignore`, `per-file-ignores`, `warn`, `exclude`, `block-ignores`, `token-ignores` and the change mode apply to these findings as to the others.
- In the `--hook` mode, only the findings of added lines count.

## Inline suppression

If a finding is wrong, suppress it with a directive.
A directive is a comment, in any comment syntax that the linter reads:

```python
x = f(a)  # tersely: ignore[Modals] the sample quotes a style guide
# tersely: ignore-next-line[Modals, Semicolon] the next line quotes a style guide
# tersely: off[British] this block quotes a document in British English
# tersely: on
```

- `ignore[Rule, Rule] <reason>` suppresses the rules on the line of the comment.
- `ignore-next-line[Rule, Rule] <reason>` suppresses the rules on the next line.
- `off[Rule, Rule] <reason>` suppresses the rules from its line to the line of the next `on`.
- `on` closes each open `off`.
- The rule list can name each structural rule and each Vale rule that checks comments.
- A directive needs a rule list and a reason of at least three words.
  No form disables every rule.
- An empty rule list, an unknown rule, a missing reason, an `on` with no `off`, and an `off` with no `on` before the end of the file are `Suppression` findings.
  An invalid directive suppresses nothing.
- The prose rules skip a directive, and a directive is not a linter exception.
- Directives work in every mode.

## Vale rules

Vale shows a finding only at the level `MinAlertLevel` or above.
`tersely lint comments` runs the rules on the comments of code files (see [Vale rules in comments](#vale-rules-in-comments)).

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

The comment linter prints `path:line: [Rule] message` for each finding:

```text
demo.py:2: [British] the British spelling "colour"
demo.py:2: [Modals] the modal verb "may": use can, will or must
demo.py:2: [OneSentencePerLine] two sentences on one line: start the second on a line of its own
demo.py:2: [Semicolon] a semicolon: write two sentences
demo.py:6: [Suppression] tersely: ignore needs a reason of at least three words
demo.py:8: [PhrasalVerbs] An idiomatic phrasal verb: 'leave out'. Use the one verb that states the action.
demo.py:9: warning: [PassiveVoice] STE: passive voice. Name the agent and use the active voice.
```

For a document, Vale prints the position, the level, the message and the rule:

```text
 demo.md
 1:3   suggestion  Templated header: 'Understanding the cache'. Say what the section actually covers.  Tersely.Headers
 3:14  suggestion  Overused in generated prose: 'robust'. Is it earning its place?                     Tersely.Overused
 3:25  error       The modal verb 'might': use can, will or must.                                      Tersely.Modals
 3:31  warning     STE: passive voice. Name the agent and use the active voice.                        Tersely.PassiveVoice
 3:57  warning     STE: passive voice. Name the agent and use the active voice.                        Tersely.PassiveVoice
```

## The Stop hook and the reviewer

When a turn ends, the Stop hook runs `uvx tersely@<version> lint comments --hook claude`.
It needs `uv` on `PATH`.

- The hook checks the comments that the change adds, with the structural checks and with Vale.
  If no Vale is available, the hook prints a note and runs the structural checks only.
  If a comment breaks a rule, the hook prints the findings and exits 2, and Claude Code asks Claude to fix them.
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
  If the file is not valid JSON, `init` does not change it and exits with an error.

The skill has the agent write comments freely, then audit each comment that it touched, and then call the reviewer.
If no `comment-reviewer` subagent exists, the skill tells the agent to do a second full pass itself.
The reviewer checks the form of the comments that the prompt gives it.
If the prompt lacks the code that it needs, it reads a file.
It never edits a file.
It does not find a comment that only repeats its code, so the main model judges that.

## Local development

Edit `ai/` for the skill and the reviewer, and `tersely.toml` to choose the platforms and the reviewer models.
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
tersely lint comments --all src scripts tests vale
tersely lint vale README.md
```
