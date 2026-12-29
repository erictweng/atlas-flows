# Brief: patch the stale steps of one trace

A code map of {APP} explains each feature as a trace: ordered steps, each pointing at one line of code with a plain
sentence (`does`) saying what happens there. The code has changed since the traces were written. Most steps were
moved to their new lines for free; the few listed in your job are the ones that may now be wrong. Fix only those.

- The code is in `{REPO}`. READ ONLY: never edit, create or delete anything there.
- Your job file is `{FLOWS}/patch/<job>.md`. It lists the stale steps, the step on either side of each, and the
  diff of the code around them. Read it first, then the code it points at. You don't need the rest of the flow.
- Edit only `{FLOWS}/patch/<job>.trace.json` (the trace) and write `{FLOWS}/patch/<job>.result.json`. Nothing else.
- Treat the code as private: do not publish, upload or send anything anywhere. No web access is needed.
- The rules for a step (layers, `text` copied from one line, `does` at most 22 plain words, no function names) are
  in `{FLOWS}/BRIEF.md`, section "Rules for steps". Read that section only.

## For each listed step

- **CHANGED** (its line is still there, the code around it was edited): read the line and the diff. If the `does`
  is still true, leave the step as it is. If not, rewrite the `does`, or move the step to the line where the
  thing now happens.
- **BROKEN** (its line is gone): find where that work happens now (follow the diff), and point the step at that
  line with its exact `text`. If the work is gone, drop the step. If it's now two things, it may become two steps.
- The steps before and after must still connect: step N must lead to step N+1 by a real call, return or request.
- Leave every other step exactly as it is, word for word, in the same order. The checker refuses any other edit.
- If the change makes the trace's `sentence`, `ends` or a `skipped` note untrue (a new option, a new table, a line
  number that moved), fix that too, in as few words as it needs. Its `id`, `entries` and `level` stay.
- If the flow no longer works the way the trace says (the path itself changed, not just a few lines), don't patch
  it: say `rewalk`.

## Finish

Write `{FLOWS}/patch/<job>.result.json`:

```json
{"result": "patched", "note": "step 11: rewrote does (now checks the run limit first); step 12: kept"}
```

or `{"result": "rewalk", "note": "why the flow changed shape"}`. Then check it:

```bash
{PATCH} apply <job>
```

It must print OK (it copies your trace into the map and runs the line checker). Fix what it reports and run it again.
