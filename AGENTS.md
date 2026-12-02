# tersely

- `ai/` holds the source of the skills and the agents.
  The skills and the agents share text through `ai/shared/`: a line `{{include:NAME}}` takes the text of `ai/shared/NAME.md`, and an included text can include another.
- `python3 scripts/sync-agents.py` generates `.claude/` and the `version` and the `agents` of `.claude-plugin/plugin.json` from `ai/`.
  Do not edit them by hand.
- `.claude-plugin/marketplace.json` lists the plugin of this repository.
  It holds no version, so the `version` of `plugin.json` is the only one.
- `vale/Tersely/` holds the Vale style rules.
  A rule of Tersely in Python has no Vale rule file, so each rule has one implementation.
- `src/tersely/` holds the Python CLI (`cli.py`), the settings (`config.py`), the `check` command (`check.py`) and the output formats (`output.py`).
- Tersely decides once which text is prose, and every rule reads that decision:
  - `comments/extract.py` reads the comments of a file, and `comments/classify.py` decides which comment lines are prose.
  - `comments/prose.py` gives the prose of each comment block and each Markdown file to `tersely-vale` as a Markdown document, in one run.
    `tersely-vale` returns the blocks that Vale reads, the sentences of each block, the lists and the Vale alerts.
  - `document.py` turns each block into a unit, whose characters keep their source places.
  - `comments/checks.py` holds the rules of Tersely, which read the units, and `markdown.py` applies the rules of prose to Markdown files.
- `vendor/vale` is the submodule of Vale, and stays as it is.
  `vale-patch/` holds the files that Tersely adds to Vale, and `python3 scripts/build-vale.py --test` builds `build/tersely-vale` and runs their Go tests.
  The wheel of each platform holds its `tersely-vale` (`hatch_build.py`), and `python3 scripts/build-wheels.py` builds the wheels and the sdist of a release.
- The rules of prose apply to comments and to Markdown alike, and a test shows both.
  `LineLength`, `LineBreak`, `Banner`, `CommentedOutCode`, `CppLineComment` and `ExceptionReason` are about comments in code, so they apply to comments only.
  `tests/test_check.py` holds two invariants of prose:
  - No rule reads text that is not prose.
  - The same prose gets the same findings in each kind of comment and in Markdown.
- Run `python3 tests/run_tests.py`, `python3 -m unittest_parallel -s tests --level test`, and `python3 scripts/sync-agents.py --check` before committing.
