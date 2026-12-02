# The skills

Each skill covers one case.
Other agents edit the comments, and the main agent judges each change.
At its first run in a session, a skill asks you which model and which effort each of its agents uses.
In Orca, a skill starts its agents as Orca workers, and in Claude Code alone, as subagents.

- With `tersely-review`, an agent reviews the comments of a change right before its commit.
  The agent first fixes each comment that the change of the code makes false, because the editor does not know the change.
  Then each editor edits a part of the comments in a git worktree of its own, and it gives no reasons.
  An editor deletes what the code already says, and it keeps the why: a reason, a constraint, a warning, or an outside fact.
  The agent judges each hunk of the diff from its old text and its new text, and it takes the hunks that it approves.
  At the end, `tersely check` reports no error in the files of the commit.
- With `tersely-audit`, an agent audits the comments of the files that a request names, together with you, and the code stays as it is.
  One run covers about 1,000 lines of comments, in regions of about 400 lines, because one person cannot review more at once.
  The skill refuses a larger run, and a request to finish the audit while you are away.
  It asks you at the end of each stage that changes comments, and it never commits.
  - First, two deleter agents judge each region on their own.
    A sentence goes only if both delete it, the agent agrees, and you agree or hand that agreement to the agent.
    The deleters report each comment that the code contradicts, and the audit leaves it for you to decide.
  - Then `tersely check --fix` fixes the layout.
  - Then a manager agent for each region, on the model of the main agent, splits the region into parts of about 100 lines.
    A rewriter agent fixes the form of each part by the rules, and it deletes no claim and adds none.
    The manager judges each hunk, keeps a verdict for each, and sends the agent only the hunks that need it.
  - At the end, `tersely check` reports no error in the scope, and `tersely check --comments-only` shows that only comments changed.

Each skill follows the rule documents that `AGENTS.md` or `CLAUDE.md` of the project imports with `@` or links to.
Without such a document, it uses the defaults of Tersely.
If the type of an agent is not available, the agent starts a general-purpose subagent that reads the agent file.
