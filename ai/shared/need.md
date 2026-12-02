In an inline comment, delete each sentence that says what the code does or how it does it, and keep the why.
The why is what the code cannot say: a reason, a constraint, a warning, or an outside fact.

- A sentence that reads as how can hold a why.
  Take the why out of such a sentence, and write it again.
- Delete a history of the code, unless it explains why the code is as it is.
  The history can be of the change that you commit now, such as `// Now uses a map.`.
  It can also be of earlier versions, such as `// This was a list before 0.3.`.
  However, keep a rejected alternative and its reason, the measurement behind a choice, and an attempt that failed.
  They stop the next reader from a return to the obvious way.
  A measurement keeps its conditions or its source.
- The reader of a doc comment is a caller who does not read the code, so what the item does is its content.
  A doc comment first says what its item is or what it does.
  Delete a doc comment whose item says enough with its name and its signature.
- A test whose name says which case it checks needs no doc comment.
  Otherwise, its doc comment says only what the name cannot say, such as why the test takes its input.
- A file header comment stays only for the usage of a script, the source of ported code, or a caution for the file.
- If the decision is unclear, keep the comment, because a deleted warning costs more than a redundant line.

| Old text | New text |
|---|---|
| `// Loop over the rows and add up the widths.` | (deleted) |
| `// Copy the buffer before the call, because the callback can free it.` | `// The callback can free the buffer.` |
| `// Retry up to 3 times. The server drops the first request after a restart.` | `// The server drops the first request after a restart.` |
| `// The server closes an idle connection after 30 s.` | (stays) |
