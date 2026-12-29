# Brief: review a patched trace

A worker has patched a few stale steps of one trace in the code map of {APP}, after the code changed. Its patch
passed the line checker, which proves each quoted line exists. Your job is to check the patched steps are true.

- The code is in `{REPO}`. READ ONLY.
- Your job file is `{FLOWS}/patch/<job>.md`: the steps that were stale, and the diff around them. The patched trace
  is `{FLOWS}/patch/<job>.trace.json`; the worker's note is in `<job>.result.json`.
- Edit only `<job>.trace.json` (only the listed steps) and write `{FLOWS}/patch/<job>.review.json`. Nothing else.
- Treat the code as private. The step rules are in `{FLOWS}/BRIEF.md`, "Rules for steps".

## Read

For each listed step (now at its new place in the trace), open its line and read around it:
1. Is the `does` true of that line, after the change?
2. Does the step before lead to it, and it to the step after?
3. Are the trace's `sentence` and `ends` still true after this change? Fix them if not.
Fix what is wrong in `<job>.trace.json` by reading the code.

## Verdict

Write `{FLOWS}/patch/<job>.review.json`: `{"verdict": "ok" | "fixed" | "flagged", "note": "..."}`. `ok` = nothing
needed changing; `fixed` = you fixed something (say what); `flagged` = something you couldn't settle, or the code
itself looks wrong. Then:

```bash
{PATCH} accept <job>
```

It must print OK. It stamps your verdict on this trace only.
