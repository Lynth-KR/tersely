# Configuration

This page describes which files Tersely reads and the settings of a project.

## Files that Tersely reads

Tersely reads the comments of code files, and the whole text of Markdown files (`*.md`, `*.markdown`).
In a code file, it reads only the comments, docstrings and doc comments, never the code or its strings.

| Kind | Files |
|---|---|
| C and C++ | `*.c`, `*.h`, `*.cpp`, `*.cc`, `*.cxx`, `*.hpp`, `*.hh`, `*.hxx` |
| Rust, Go, Zig | `*.rs`, `*.go`, `*.zig` |
| Python | `*.py`, with docstrings |
| JavaScript and TypeScript | `*.js`, `*.mjs`, `*.cjs`, `*.jsx`, `*.ts`, `*.mts`, `*.cts`, `*.tsx`, `*.svelte` |
| JVM and .NET | `*.java`, `*.kt`, `*.kts`, `*.scala`, `*.cs` |
| Other languages | `*.swift`, `*.dart`, `*.rb`, `*.lua`, `*.jl`, `*.sql`, `*.sh`, `*.bash`, `*.zsh` |
| Styles | `*.css`, `*.scss` |
| Configuration | `*.toml`, `*.yml`, `*.yaml`, `*.jsonc`, `.vscode/*.json`, `.devcontainer/devcontainer.json`, `CMakeLists.txt`, `Dockerfile`, `*.Containerfile`, `.clang-format`, `.clang-tidy`, `.clangd` |
| Ignore lists | `.gitignore`, `.dockerignore`, `.prettierignore`, `.vscodeignore`, `_headers` |
| TeX | `*.tex`, only its `%` comments |

`extensions` in the configuration reads another extension as one of these (see [Settings](#settings)).

## Settings

Write the settings in `.tersely.toml` at the root of the repository, with the keys at the top level.
Outside a git repository, Tersely reads them from the nearest folder at or above the current folder that holds `.tersely.toml` or `pyproject.toml`.

```toml
exclude = ["vendor/*", "*.generated.py"]
ignore = ["British"]
min-severity = "warning"
line-length = 100
required-version = ">=0.0.4"
line-tags = ["Guide:"]
paragraph-tags = ["@contract", "Returns:"]
block-ignores = ['(?s)Permission is hereby granted.*?DEALINGS IN\s+THE\s+SOFTWARE\.']
token-ignores = ['Copyright (\(c\) )?\d{4}.*']
trailers = ["Jira", "Reviewed-on"]

[severity]
SentenceLength = "warning"
Overused = "warning"

[per-file-ignores]
"tests/*" = ["SentenceLength"]

[terms]
row = ["record", "entry"]
"time slot" = ["period"]
```

If `.tersely.toml` does not exist, Tersely reads the same keys from `[tool.tersely]` in `pyproject.toml` at the root:

```toml
[tool.tersely]
exclude = ["vendor/*", "*.generated.py"]

[tool.tersely.per-file-ignores]
"tests/*" = ["SentenceLength"]
```

If `.tersely.toml` exists, Tersely does not read `pyproject.toml`.

A folder below the root can hold its own configuration, as in ruff:

- Each file takes the configuration of the nearest folder at or above it, up to the root of the repository.
  A configuration is `.tersely.toml`, or a `pyproject.toml` with a table `[tool.tersely]`.
- A configuration stands alone: a key that it does not hold has its default.
- `extend = "../.tersely.toml"` takes the settings of another file, a path from the folder of the configuration.
  Each key of the configuration replaces the same key of that file.
- A glob of `exclude` and `per-file-ignores` matches the path from the folder of its configuration.
- `--config PATH` and `--isolated` apply one configuration to every file.
- `min-severity` of the configuration at the root sets the output, and `rules` and `check-msg` read the configuration at the root.

- `exclude` is a list of globs.
  A glob matches the path from the folder of the configuration, and `*` also matches `/`.
  `tersely check` skips the matching files for every rule.
  These globs add to each `--exclude` glob.
- `select` is a list of rule IDs, and only these rules apply.
  If the list is empty, which is the default, every rule applies.
  A project can bring in the rules one at a time with it.
- `ignore` is a list of rule IDs that do not apply to any file.
  The IDs are the structural rules and the Vale rules (see [Rules](rules.md)).
  `Suppression` cannot be in the list.
- `severity` is a table from a rule ID to a severity: `suggestion`, `warning` or `error`.
  It replaces the default severity of the rule (see [Severity and exit status](cli.md#severity-and-exit-status)).
  If a rule is in `ignore`, the rule does not apply, whatever its severity.
  `Suppression` cannot be in the table.
- `min-severity` is the lowest severity that the output shows, `warning` by default.
- `line-length` is the number of columns of a full line, 120 by default.
  `LineLength` and `LineBreak` use it.
- `fragment-words` is the number of words up to which `Fragment` reports a phrase, 3 by default.
- `extensions` is a table from an extension to an extension that Tersely reads, such as `inc = "cpp"` or `mdx = "md"`.
  Tersely reads a file of the first extension as a file of the second.
  The globs of `exclude` and `per-file-ignores` still match the real path.
- `required-version` is a version specifier, such as `">=0.0.4"` or `">=0.0.4,<0.1"`, that the version of Tersely must meet.
  It takes the comparisons `==`, `!=`, `>=`, `<=`, `>` and `<`.
  If the version does not meet it, every command that reads the configuration stops with exit status 2.
- `line-tags` and `paragraph-tags` name the tags of the project, beside the tags of Doxygen and Javadoc.
  A tag is a name, with or without `@` or `\`, such as `@contract`, or a label that ends with a colon, such as `Returns:`.
  A label starts the comment text without `@` or `\`, and it matches only in its own case.
  In a Markdown file, a label starts a line in the same way, and a tag with `@` or `\` is text.
  The text of a line tag, such as `Guide: guide/model.md`, names code or structure, so it is not prose, and no rule reads it.
  A tag whose text is prose is a paragraph tag.
  The text after a paragraph tag, such as `cause: The set has no such column.`, is prose that can continue on the next lines.
  So `Sentence` asks for a stop at its end, and `Fragment` does not count the label as a phrase before a colon.
  Each other tag that starts with `@` is a line tag, and a backslash starts only a tag that Tersely or the project knows.
- `extend` is the path of another configuration file, from the folder of the configuration.
  The configuration takes the settings of that file, and each of its own keys replaces the same key of that file.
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
- `terms` is a table from a term of the project to a list of other names of the same thing.
  The rule `Terms` reports each other name, in comments, in Markdown files and in commit messages, and it names the term.
  It matches whole words and ignores case, so list each form, such as a plural, that the project does not want.
  A name can be in one place only: as a term, or as another name of one term.
- `trailers` is a list of trailer keys that `check-msg` does not check.
  The comparison ignores case.
- A missing file, table or key adds nothing.
  An unknown key, a value of the wrong type, an invalid regular expression or an unknown rule ID is an error.
  The command prints the error and exits 2.

## Skip a license notice

In comments, Tersely skips the lines that hold `SPDX-License-Identifier:`, `SPDX-FileCopyrightText:`, `REUSE-IgnoreStart` or `REUSE-IgnoreEnd`.
It checks the other lines of a license notice, such as the text of the MIT license.
Name the notice in `block-ignores`, and a copyright line in `token-ignores`:

```toml
block-ignores = [
  # The MIT license, from its title to its last line.
  '(?s)MIT License.*?DEALINGS IN\s+THE\s+SOFTWARE\.',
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
