<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-dark.svg">
    <img alt="Tersely." src="https://raw.githubusercontent.com/Lynth-KR/tersely/main/assets/banner-light.svg">
  </picture>
</h1>

Tersely checks technical English for terse, unambiguous text in documents, code comments and commit messages.
It has five parts:

- **Vale rules** (`vale/Tersely/`): 24 rules for modal verbs, phrasal verbs, passive voice, contractions, ambiguity, American spelling, and the habits of generated text.
- **Structural comment linter** (`src/tersely/lint_comments.py`): checks the comments of source files for the rules that a program can check.
  Its rules:
  - One sentence per line, 120 columns, and 25 words per sentence at most.
  - ASCII, American spelling, no semicolons, and no modal verb but `can`, `will` and `must`.
  - No banner, no commented-out code, and a reason for each linter exception.
  - A C++ comment on lines of its own uses `//`.
    The rule covers the C++ file types, and a `.h` file counts as C.
- **Skill and reviewer** (`ai/`): the skill tells an agent to audit the comments that it writes.
  The reviewer subagent `comment-reviewer` checks the form of a batch of comments.
- **Stop hook**: when a Claude Code turn ends, it runs the structural linter.
- **`tersely check-msg`**: checks a commit message with the Vale rules.

## Requirements

- Python 3.11 or later.
- `uv`, for `uvx tersely` and for the Stop hook, which runs `uvx`.
- git.
  The structural linter works only in a git repository.
  `check-msg` also uses `git interpret-trailers` to find trailers.
- Vale, on `PATH` or in the cache of Tersely.
  `tersely vale sync` downloads Vale 3.29.0 into `~/.cache/tersely/vale/3.29.0` and checks its SHA-256.
  If `vale` is on `PATH`, it does nothing.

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

The `.vale.ini` that `init` writes loads the rules from the release package.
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
`check-msg` needs Vale.

### GitHub Action

```yaml
- uses: Lynth-KR/tersely@v0.0.1
  with:
    min-alert-level: error
```

The action runs `tersely lint all --all`.
If `vale` is not on `PATH`, it installs Vale.
It needs no `.vale.ini`.
The inputs are `min-alert-level` (default `error`), `paths` (default: the repository), `no-vale` (default `false`) and `vale-version`.

### Vale only

Add the release package to `.vale.ini` and run `vale sync`:

```ini
StylesPath = styles
MinAlertLevel = warning
Packages = https://github.com/Lynth-KR/tersely/releases/latest/download/Tersely.zip

[*.md]
BasedOnStyles = Tersely

[*.{py,rs,c,h,cpp,hpp,cc,cxx,hh,hxx,go,ts,tsx,mts,cts,js,jsx,mjs,cjs,java,kt,kts,cs,swift,scala,rb,lua}]
BasedOnStyles = Tersely
Tersely.SentenceLength = NO
Tersely.Semicolon = NO
Tersely.British = NO
Tersely.Modals = NO
```

The section for code files disables `SentenceLength`, `Semicolon`, `British` and `Modals`.
The structural comment linter checks the same four rules in comments.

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
  If it finds a problem, it prints one finding per line to stderr and exits 1.
  Outside a git repository, it exits 2.
- `lint vale` runs Vale on the paths that you name, or on the current folder.
  If `.vale.ini` in the current folder names `Tersely`, Vale uses it.
  Otherwise, Tersely uses its own rules with the level `error`.
  `--min-alert-level suggestion|warning|error` sets the level.
- `lint all` runs both.
  `--no-vale` skips Vale.
  If no Vale is available, `lint all` prints a note and runs only the comment linter.
  `check` is another name for `lint all`.
- `vale sync` finds or downloads Vale.
  If `.vale.ini` exists in the current folder, it also runs `vale sync` to download the packages.
  `--force` downloads Vale again.
- `check-msg` checks a commit message file with the Vale rules.
  It ignores lines that start with `#`, the text after a scissors line, and a type prefix such as `fix:` on the first line.
  In the last paragraph, it skips a line if git reports the line as a trailer and the key is in the list below.
  The rules check a line such as `Reason: this should never happen.`, because `Reason` is not in the list.

The list of trailer keys has these entries:

- Each key that ends in `-by`, such as `Signed-off-by` or `Co-authored-by`.
- These keys: `Change-Id`, `Fixes`, `Closes`, `Resolves`, `Refs`, `See-also`, `Cc`, `Bug`, `Link`, `Issue` and `Ticket`.
- The keys in `[tool.tersely] trailers` (see [Configuration](#configuration)).

Outside a repository, or without `pyproject.toml`, only the first two entries apply.

## Configuration

Write the settings in `pyproject.toml` at the root of the repository:

```toml
[tool.tersely]
exclude = ["vendor/*", "*.generated.py"]
trailers = ["Jira", "Reviewed-on"]
```

- `exclude` is a list of globs for the structural comment linter.
  A glob matches the path from the repository root, and `*` also matches `/`.
  These globs add to each `--exclude` glob.
- `trailers` is a list of trailer keys that `check-msg` does not check.
  The comparison ignores case.
- A missing file, table or key adds nothing.
  A value that is not a list of strings is an error.

To disable one Vale rule, set it to `NO` in `.vale.ini`:

```ini
[*.md]
BasedOnStyles = Tersely
Tersely.Hedging = NO
```

## Vale rules

Vale shows a finding only at the level `MinAlertLevel` or above.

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

The structural linter prints `path:line: message` for each finding:

```text
demo.py:2: a semicolon: write two sentences
demo.py:2: the British spelling "colour"
demo.py:2: the modal verb "may": use can, will or must
demo.py:2: two sentences on one line: start the second on a line of its own
```

Vale prints the position, the level, the message and the rule:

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

- The hook checks the comments that the change adds.
  If a comment breaks a rule, the hook prints the findings and exits 2, and Claude Code asks Claude to fix them.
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
