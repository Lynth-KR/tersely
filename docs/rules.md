# Rules

`tersely check` prints each finding with the ID of its rule.
`tersely rules` prints the rules of Tersely below and the Vale rules, with their severities.

## Rules of Tersely

`LineLength`, `LineBreak`, `Banner`, `CommentedOutCode`, `CppLineComment` and `ExceptionReason` are about comments in code, so they check comments only.
The other rules check the prose of comments and of Markdown files alike.
Each one is an `error` unless `severity` changes it, except `Fragment`, a `suggestion`, and `UnusedSuppression`, a `warning`.

`Sentence` holds every comment to one form, a full sentence with a stop, also a short comment at the end of a line of code.
Other linters and style guides allow a phrase there, such as `# Compensate for border` in PEP 8.
Tersely does not, on purpose: one form in every comment is its aim.
If a project does not want that form, Tersely does not suit the project.

| Rule | Flags |
|---|---|
| `Modals` | `should`, `would`, `may`, `might`, `could` and `shall` |
| `Semicolon` | A semicolon |
| `British` | A British spelling, outside an identifier such as `snake_case` or `camelCase` |
| `SentenceLength` | A sentence of more than 25 words |
| `Ascii` | A character outside ASCII, unless it is in backticks |
| `OneSentencePerLine` | Two sentences on one line |
| `LineBreak` | A line that breaks inside a sentence before it is full (`line-length`, 120 columns by default) |
| `LineLength` | A comment line longer than `line-length`. The rule does not flag a line if a line break does not make it shorter, such as a line with a long URL. The rule also does not flag a line if the code before the comment reaches the limit |
| `Sentence` | A paragraph or a list item without a stop (`.`, `?`, `!` or `:`) at its end, also a comment after code. A list after a sentence that ends with a colon continues that sentence, even across a blank line. Its items need no stop, but they must all end in the same way. Text that ends with a URL needs no stop. An annotation such as `TODO:`, `TODO(name):` or `FIXME:` starts a paragraph, and the text after it needs a stop. A heading and a table cell are not sentences |
| `Fragment` | A phrase of at most `fragment-words` words, 3 by default, before a colon, or a short sentence that opens with a parenthesis or with `And`, `Or`, `But`, `Nor` or `Yet`. The opening phrase of a doc comment or a file header can be a fragment |
| `Banner` | A banner comment |
| `CommentedOutCode` | A comment that looks like commented-out code |
| `CppLineComment` | A `/* */` comment on lines of its own in C++. A `.h` file counts as C |
| `ExceptionReason` | A linter exception with no reason next to it, such as `noqa`, `NOLINT`, `pylint: disable`, `nolint`, `#nosec`, `rubocop:disable`, `istanbul ignore` or a Rust `allow` attribute |
| `Suppression` | An invalid Tersely directive. Nothing can suppress this rule |
| `UnusedSuppression` | A rule of a Tersely directive that suppresses no finding. It is a `warning` by default |

## Vale rules

The level of a rule file is the default severity of the rule.
`severity` in the configuration changes it (see [Severity and exit status](cli.md#severity-and-exit-status)).

| Rule | Level | Flags |
|---|---|---|
| `Ambiguity` | error | `and/or`, `etc.`, `e.g.`, `i.e.`, `and so on`, and `if necessary` |
| `Anthropomorphism` | suggestion | Code with intentions, such as `wants to` and `knows about` |
| `Assistant` | error | Chat-assistant voice, such as `I hope this helps` |
| `Ceremony` | suggestion | Frames before the point, such as `Note that` and `Under the hood` |
| `CodeName` | suggestion | A name of code outside backticks: a word with an underscore or a capital after a small letter, a `::` path or a call such as `run()`. Product names such as `GitHub` and `macOS` are exceptions, and a project adds its own to `token-ignores`. The name that opens a Go doc comment, as Go asks, is no finding |
| `Contractions` | error | Contractions, such as `don't`, `it's` and `we're`. A possessive `'s` is not a contraction |
| `EmDash` | error | The em dash |
| `EmptyQualifiers` | error | Adjectives that narrow nothing, such as `the appropriate handler` and `as needed` |
| `Headers` | suggestion | Headings of a template, such as `Understanding ...` and `Key Takeaways` |
| `Hedging` | suggestion | Hedges, such as `arguably` and `in most cases` |
| `Metaphor` | error | Analogy in place of mechanism, such as `acts as a`, `think of this as` and `akin to` |
| `NegativeParallelism` | error | The pattern `It is not just X, it is Y` |
| `Overused` | suggestion | Words that generated text overuses, such as `robust`, `seamless` and `comprehensive` |
| `PassiveVoice` | warning | A be-verb followed by a past participle, and a get-passive such as `gets run` |
| `PhrasalVerbs` | error | Idiomatic phrasal verbs, such as `leave out` and `set up`. The rule file names the verb to use |
| `RestatesCode` | error | Comments that repeat the code, such as `This function returns` and `Loop through the` |
| `SelfPraise` | error | Comments that rate the code, such as `for readability` and `gracefully` |
| `Transitions` | suggestion | Stock connectives, such as `Moreover,` and `Ultimately,` |
| `Terms` | warning | A name that `terms` of the configuration replaces with the term of the project. Without `terms`, the rule finds nothing |
| `Tricolon` | suggestion | Three adverbs or three comparatives in a row |
| `VagueReasons` | error | A reason without the reason, such as `for various reasons` and `this is by design` |
| `Vocabulary` | error | Phrases that mark generated text, such as `delve`, `tapestry` and `in conclusion` |

## How Tersely reads prose

Tersely decides once which text is prose, and every rule of Tersely and of Vale reads that decision.

- In a code file, Tersely reads the comments, the doc comments and the docstrings.
  A comment line is not prose if it holds code, a Tersely directive, a linter exception alone, or a license line.
  A line tag, a banner and commented-out code are not prose either.
  Nor is a line that a tool writes or reads, such as `//go:generate`, `// +build`, `// falls through` or the expected output of a Go example.
  A label after code, such as `}  // namespace x`, `#endif  // X` or the version after a pinned commit, is not prose.
  A `/* */` comment inside code is not prose.
  A fence of three backticks, a line indented by four spaces, and a line that starts with `>>>` or `$ ` hold code.
- Tersely gives the prose of each comment block, and each Markdown file, to Vale as a Markdown document.
  `tersely-vale`, the build of Vale that Tersely uses, reads each document and returns its blocks, the sentences of each block and its lists.
  Every rule of Tersely and of Vale reads these blocks, so all of them read the same text with the same structure.
- Code, math such as `$x_1$` and URLs are not prose, and Vale fills them with `*` in a block.
  Vale drops the address of a link, the delimiters of emphasis and HTML from a block.
  The text in double quotes is prose, so put an example phrase in backticks.
  In front matter, each string value, such as `title` or `description`, is prose, and the keys are not.
  Vale reads a pair of angle brackets as HTML, so in `Vec<T> is generic` it reads `Vec` and `is generic` as two blocks.
- Vale reads a Markdown file as standard Markdown, so it reads a line of another dialect as a paragraph.
  An example is the first line of an admonition of mkdocs, such as `!!! note "Read this first"`.
  Name such lines in `token-ignores`, such as `'^[!?]{3}\+? .*'` for the admonitions of mkdocs.
- The rules of sentences read paragraphs, list items and quotes, with the sentences as Vale splits them.
  Vale does not end a sentence after a name such as `problem.rs.`.
  So `LineBreak` and its fix also end a sentence at a line that ends with `.`, `?` or `!`.
  A list continues the paragraph right before it.
- Each character of a block keeps its place in the source, so a finding has the path, the line and the column of the source.
  The rule ID of a Vale rule is its name without the prefix `Tersely.`, such as `PhrasalVerbs`.
- `tersely check` does not read a `.vale.ini` of the repository.
