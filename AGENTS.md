# tersely

- `ai/` holds the vendor-neutral source for skills and agents.
- `python3 scripts/sync-agents.py` generates `.claude/`, `.agents/`, `.codex/`, `hooks/hooks.json` and the `version` of `.claude-plugin/plugin.json`, from `ai/` and `scripts/agents.toml`. Do not edit them by hand.
- `.claude-plugin/marketplace.json` lists the plugin of this repository. It holds no version, so the `version` of `plugin.json` is the only one.
- `vale/Tersely/` holds the Vale style rules.
- `src/tersely/` holds the Python CLI (`cli.py`), the settings (`config.py`), the `check` command (`check.py`), the output formats (`output.py`), the Markdown checks (`markdown.py`), and the comment checks (`comments/`).
  The comment checks read each comment once, check the structural rules, and run Vale on the prose of the comments (`comments/prose.py`).
  `markdown.py` runs Vale on the Markdown files through the same runner.
- A change to a rule, the configuration, a directive or the output applies to comments and to Markdown alike, and a test shows both.
- Run `python3 tests/run_tests.py`, `python3 -m unittest discover -s tests`, and `python3 scripts/sync-agents.py --check` before committing.
