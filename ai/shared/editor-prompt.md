Start the prompt of each editor with this template, and complete each field.
Give the editor nothing beyond the template, such as what a change does or why a comment is there.
The editor reads the comments as the next reader does, with the code and nothing else.

```
You are the editor of the comments of one region. Follow the instructions of your agent file.

Worktree: <the path of the worktree>
Lines to read:
<for each file: the path in the worktree, lines <first>-<last>>
Rules:
<the path of each rule document, or "tersely defaults">
Check command:
<the command that runs Tersely in this project>
```

In a second round, add the rejections at the end:

```
Rejections:
<for each rejected hunk: file:line, the rejected new text, and the reason>
```

Start one `comment-editor` agent for each part, with the prompt of the template.

{{include:models}}
This skill has one kind of agent, `comment-editor`, which edits comments by the rules.
Recommend Haiku 5.5 at low effort for it.

{{include:start-agents}}
