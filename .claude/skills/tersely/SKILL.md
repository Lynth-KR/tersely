---
name: "tersely"
description: "Use this skill when you write or change code, and when a request asks you to check or clean the comments of existing code. While you draft code, comment freely. After you verify the code, or for the files that the request names, audit each comment in scope against the project's comment rules, or this skill's defaults, and fix it."
---

# tersely: write comments, then audit them

This skill covers two cases.

- **You write or change code.**
  Do Phase 1, Phase 2 and Phase 3 in order.
  The scope of Phase 3 is the comments that your change touches.
- **You audit the comments of existing code.**
  A request names files, folders or the whole repository, and asks you to check or clean their comments.
  The code stays as it is.
  Skip Phase 1 and Phase 2, and do Phase 3.
  The scope of Phase 3 is every comment of the files that the request names.

## Phase 1: Write the code

While you write code, write any comment that helps you think.
Do not polish comments yet, because the code can still change.

## Phase 2: Verify the code

Build, run the tests, and run the linters that apply to the changed files.
Do not start Phase 3 until the code passes.
If the code changes after the audit, audit the changed parts again.

## Phase 3: Audit the comments (mandatory)

In the first case, do this phase for every change, also for a small one.
In practice, a session often does not follow the rules that it read at its start or that project instructions hold.
So this phase loads the rules again and checks each comment one at a time.
Then a second reader checks the form of the result.

1. **Load the rules now.**
   Find the project's comment and writing rules, for example with `git ls-files | grep -iE '(^|/)(comments|writing|style|contributing|claude|agents)\.md$'`.
   Also read `.vale.ini` and the configuration files of the linters.
   Read every file that sets rules for comments, and every section that those files point to.
   For example, a comments document can say that a comment follows the "Form" section of a writing document.
   Even if you read these files earlier in this session, read them again.
   The project's rules take precedence over the conventions of the edited file.
   Both take precedence over the defaults below.
   If the project's rules cover only some points, the defaults hold for the other points.
   If you find no project rules, use the defaults and say so in the report.

2. **Collect the scope.**
   - If you changed code, use `git diff` and `git diff --cached`.
     The scope holds every comment, doc comment and docstring that you added or edited.
     It also holds every existing comment over code that you changed, and the header comment of each changed file.
   - If you audit existing comments, the scope holds every comment, doc comment and docstring of the files that the request names.
     Run `tersely check <path>...` on them first, to list the findings that a program can find.
     These findings are where the audit starts, not its scope, because a program finds only some breaks of the rules.
     If the scope holds many files, take them one folder at a time.
   - Do not rewrite comments outside this scope.

3. **Split the scope into batches.**
   A batch holds at most 100 lines of comments.
   - Do not split one comment block, such as a doc comment or a docstring, between two batches.
   - If a single block is longer than 50 lines, it is a batch of its own.
   - If the comments of one file fit in one batch, keep them in one batch.
     Otherwise, put them in consecutive batches.
   - Finish steps 4 to 7 for one batch before you start the next batch.
     Do not review the whole scope at once.

4. **Check each comment of the batch, one at a time.**
   For each comment, write down its location, a verdict and the number of the rule behind the verdict.
   The verdict is keep, rewrite, move or delete.
   Read the code under the comment.
   A comment must say what the code cannot say, and only the code shows what it already says.
   You make this judgment yourself, because the reviewer of step 7 does not see enough of the code to make it.
   Do not read the batch quickly and fix only the obvious problems.
   - Apply the rules to a draft note from Phase 1 as to any other comment.
   - A comment can hold design reasoning, alternatives, history or measurements.
     Before you remove them, ask whether they stop a reader from changing or removing the code without knowing why.
     If they do, keep that part, as the defaults say.
     Put the rest in the commit message draft.

5. **Check your own rewrites before you apply them.**
   A rewrite is new text.
   It must pass every rule, not only the rule that the old text broke.
   - Do this step so well that the reviewer of step 7 finds nothing.
     The reviewer is a cheap check after your own work, not a substitute for it.
   - For each new sentence, find the line of code that makes each of its claims true.
     Check every word of quantity, such as "every", "each", "all" and "only", against the code.
   - Search the file for the terms of each new sentence.
     One thing has one name in the whole file.
   - Check each new sentence against every rule of the rule files.
     These rules include the length of an opening phrase, one fact a sentence, the word limit and a condition before its statement.
     They also include the names that the code uses, no figure of speech, no fact that is already stated elsewhere, and the line width.
   - After you apply a rewrite, read it again in place, with the code under it.
   - If a rewrite fails a check, write it again and check it again.
   - The reviewer of step 7 does not check your rewrites for you.
     Do this step for every rewrite, and also for each fix that comes from the reviewer.

6. **Run the mechanical checks on the batch.**
   Run the project's comment, format, Vale and lint checkers on the changed files.
   Before step 7, fix every finding, and check each fix as step 5 says.
   The rules can ban words, characters or punctuation that no checker looks for.
   In that case, search the comment text of the added lines for them.
   For example, search added lines for characters outside ASCII with Python or `git diff -U0`.
   - Every checker must report no `error` finding before you call the reviewer.
   - If a finding of Tersely is wrong, suppress it with a directive, such as `tersely: ignore[Rule] <reason>`, and give the reason.
     Never twist a correct comment to satisfy a wrong finding.
   - A `PassiveVoice` warning marks a candidate, not a fault.
     If the project's rules say when a passive is correct, follow them.
     Otherwise, if the actor is unknown or does not matter, keep the passive.
     If the object matters more than the actor, also keep the passive.
     In every other case, name the actor and use the active voice.
     A past participle that states a state, such as `the key is required`, is not a passive.
   - Do not run a checker at the same time as the reviewer, or after it.
   - Run these checks in order, reading the result of each check before running the next one:
     - Run the project's formatter check (if configured).
     - Run `tersely check <file>...` on the changed files, for their comments and for the Markdown files.

7. **Have a reviewer check the form of the batch.**
   Do this step for every batch.
   - Start the `comment-reviewer` subagent with `model: haiku` and the template below.
     If you installed Tersely as a plugin, start `tersely:comment-reviewer` instead.
     Its cost is small, so it needs no separate approval.
   - The reviewer reads each comment and only the few lines of code under it.
     So it does not find a comment that only repeats its code.
     Step 4 finds such a comment.
   - Never call the reviewer in the same message as an edit or a check.
     Call it in a later message, after you have read the results of step 6 and done step 5 for every fix.
   - Call the reviewer at most 3 times for a batch.
     Each call has a fixed cost.
     So before the next call, fix every confirmed finding and check the fixes as step 5 says.
   - Judge each finding yourself against the rule that it names.
     Fix the findings that you confirm.
     In the report, say why you rejected the others.
   - If a call gives no finding that you confirm, stop.
     After the third call, also stop.
   - If the third call gives confirmed findings, fix them and check the fixes.
     Then say in the report that you reached the limit.
   - If no subagent tool is available, read the rule files again and do a second full pass over the batch.
     In the report, say that no reviewer was available.

   The template comes first.
   After it, write the scope: for each comment of the batch, the file, the line numbers, the comment and the code under it.
   If the scope is in the prompt, the reviewer needs no tool to read files.

   ```
   Judge each comment in the scope below against the project's comment and writing rules (or tersely defaults).
   Answer in English. List only the comments that break a rule. If all comments pass, reply PASS.
   Write each finding in this form:

   file:line | rule | fix

   ---

   Scope:
   <file path>
   <line numbers>: <the comment and the code under it>
   ```

8. **Run the tests again.**
   If the audit changed anything that can affect behavior or tests, run the tests again.
   If you audited existing comments, read the diff and make sure that only comments changed.
   A doc comment can hold an example that a test runs, so run the tests if such a comment changed.

9. **Report.**
   In the final reply, name these things:
   - The rule files that you used
   - The number of batches, and the number of comments that you checked
   - The case: a change to code, or an audit of existing comments and the files that it covered
   - What you rewrote, moved or deleted, and under which rule
   - Each finding of a checker that you kept, such as a passive that is correct, and the reason
   - The number of reviewer calls, what the reviewer found, and what you rejected
   - What went into the commit message
   - Anything that you were not able to check

## Defaults (when the project has no rule for a point)

A comment says what the code cannot say.
It explains one of these things:

- Why the code does not take the obvious way
- What the code assumes, or what must stay true
- Which problem a workaround avoids

A comment excludes these things:

- How to use the program belongs in the user documentation.
- Design reasoning, alternatives, history and measurements belong in the commit message.

One purpose comes before these exclusions.
A comment keeps a fact that stops the next reader from changing or removing the code without knowing why it is there.
For example, it keeps the measurement that shows why the obvious way is slower, or the alternative that failed.
Keep only the part that does this, and put the rest in the commit message.

These rules hold for every comment:

- The comment is true for the code as it now stands.
- The comment uses the names that the code uses.
- There is no commented-out code, and there are no banner comments.
- A linter exception has its reason next to it.
- A doc comment first says what its item is or what it does.
- An item whose name and signature say enough has no doc comment.
- A file has a header comment only for the usage of a script, the source of ported code, or a caution for the whole file.
- If the name of a test says which case the test checks, the test has no doc comment.
  Otherwise, the doc comment says only what the name cannot say.
  For example, it says why the test takes its input.

### Form

These rules hold for the text of every comment.
`tersely check` checks the rules that name a rule ID.

- Write full sentences, including the text after a colon.
  Only two kinds of text can be shorter.
  One kind is the opening phrase of a doc comment or a file header.
  The other kind is a one-word label at the end of a line, such as a unit.
- Write one fact in a sentence, and at most 25 words in a sentence (`SentenceLength`).
- Put a condition before the statement that it controls.
- Write one sentence on a line (`OneSentencePerLine`).
  If a sentence does not fit in the line length, 120 columns by default, break it at a word (`LineLength`, `LineBreak`).
- Use the active voice.
  If the actor is unknown or does not matter, the passive is correct.
  If the object matters more than the actor, the passive is also correct.
- Use only the modal verbs `can`, `will` and `must` (`Modals`).
- Use American spelling (`British`).
- Do not use a contraction, a semicolon or an em dash (`Contractions`, `Semicolon`, `EmDash`).
- Do not use an idiomatic phrasal verb (`PhrasalVerbs`).
- Write in English and in ASCII.
  Backticks can hold a character outside ASCII (`Ascii`).

| Not this | This |
|---|---|
| `// storage unavailable: no draft` | `// Storage is unavailable, so there is no draft to restore.` |
| `// Only an admin user asks the store for raw keys.` | `// If the user is not an admin, refuse raw keys.` |
