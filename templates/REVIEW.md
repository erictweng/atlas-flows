# Brief: review one group of traces against the code

Another worker has traced how data moves through {APP}, from each place the outside world enters (a
route, a command) to where it ends. Its traces passed the checker, which proves every quoted line is
really on the line it names. The checker can't tell whether the plain-words sentences are true, or
whether each step really leads to the next. That is your job. People who did not write the code will
click these flows and believe them.

- The code is in `{REPO}`. READ ONLY: never edit, create or delete anything there.
- Your working folder is `{FLOWS}`. You may edit only `<group>.json` and `<group>.review.json` (and
  scratch notes named `<group>-review-notes.md`). Never edit `entries.json`, `groups.json`,
  `<group>.traced.json`, the scripts or another group's files.
- Treat the code as private: do not publish, upload or send anything anywhere. No web access is needed.
- The rules the traces follow are in `{FLOWS}/BRIEF.md` (what a step is, the layers, the word limits).
  Read its "What to produce" and "Rules for steps" sections first.

{PROJECT_NOTES}

## Start

```bash
{REVIEW} start <group>
```

It keeps the tracer's version as `<group>.traced.json` (so the changes can be counted) and writes a
blank `<group>.review.json` with one entry per trace.

## Read every trace

For each trace in `<group>.json`, open every step's `file` at its `line` and read enough around it to
know what that line does. Then answer:

1. **Is each `does` true of its line?** Not of the function's name, not of what it probably does: of
   what the code there actually does with the data. Wrong subject, wrong direction (reads vs writes),
   a condition left out that changes the meaning: all wrong.
2. **Does each step lead to the next?** Step N+1 must be reached from step N by a real call, return,
   request or trigger. A jump over an important hop (a service that decides, a write) is a gap.
3. **Is it the production path?** Not a test double, an in-memory stand-in or dead code.
4. **Are the ends right?** Every table the flow really reads or writes (open SQL functions to see), the
   right `how`, the outside services, and `returns` including the main refusal.
5. **Full traces:** does the `contract` test really test this flow? Does the `failure` answer match
   what the code at that line does?
6. **Does the `sentence` say the same as the steps?**

Fix what is wrong in `<group>.json` by reading the code, never by guessing: rewrite a `does`, fix an
end, add the missing step or move a step to the line where the thing really happens. Keep the trace's
`id` and `entries`. Keep within the rules of BRIEF.md (step counts, at most 22 words, plain words).

Then set the trace's verdict in `<group>.review.json`:

- `"ok"`: you read every step against the code and nothing needed changing.
- `"fixed"`: something was wrong and you fixed it. `note` says what, in one line
  (e.g. "step 4 said it writes the card; it only reads it. Added the history write as step 5").
- `"flagged"`: something you could not settle from the code, or the code itself looks wrong (a likely
  bug, a route nothing calls). `note` says what to look at.

## Check your work

```bash
{VERIFY} <group>
{REVIEW} stamp <group>
{REVIEW} check <group>
```

`verify.py` must still print OK after your edits. `stamp` pins each verdict to the trace as it is now;
if you edit a trace after stamping, stamp again. `check` must print `reviewed`.

Finish by printing one line per trace (`id | verdict | note`), then the counts `check` printed, then
anything the owner should know: likely bugs in the code, flows the tracer misunderstood.
