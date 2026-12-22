# Brief: trace one group of entry points

You are tracing how data moves through {APP}, from each place the outside world enters (a route, a
command) to where it ends (a table, an outside service, the reply). Your output is a JSON file that an
interactive code map loads. People who did not write the code will click a flow and step through it.

- The code is in `{REPO}`. READ ONLY: never edit, create or delete anything there.
- Your working folder is `{FLOWS}`. Write only `<group>.json` there (and scratch notes named
  `<group>-notes.md` if you need them). Never edit `entries.json`, `groups.json`, the checker or
  another group's file.
- Treat the code as private: do not publish, upload or send anything anywhere. No web access is needed.
- Your group's entry points, and which flows need a full trace, are in `groups.json` under your group's
  key. Details of each entry point (handler `file:line`, its docstring's first line, and the front-end
  lines that look like they call it) are in `entries.json`. The callers list is a starting hint found
  by matching strings: confirm each one by reading the code.

{PROJECT_NOTES}

## Method: code-trace-reading

Code is a graph of who calls what, not a story read top to bottom. Trace ONE flow from where the
outside world enters to what comes back out, then check one way it fails.

1. **Start at the entry point**, not the top of a file. Record its `file:line`, then follow calls outward.
2. **Read the tests before the source.** Find the happy-path test for this flow: it states the
   contract (what goes in, what must come out). Write it as `input -> output`. No test? Say so.
3. **Follow the data, not the functions.** Pick the one thing that matters (the order, the user, the
   proposal) and track it: where it is born, each change, where it leaves.
4. **Skip what doesn't change the path** on the first pass: helpers, loggers, metrics, formatting.
   Note what you skipped. Guards, validators and auth checks decide whether the handler runs at all:
   skip them while mapping the shape, then come back. Never skip them for good.
5. **Read exactly one failure path.** One specific way it goes wrong, and what the code does about it.
   Good defaults: duplicate or concurrent requests, missing or expired auth, partial failure halfway
   (what's left written?), input that passes validation but is wrong.
6. **Write the trace in one sentence.** If you can't, you looked at it but didn't understand it.

Every claim gets a `file:line`. Read the code; never infer behaviour from names. Don't open every
helper you meet (you lose the thread), and don't check several failure paths shallowly.

## What to produce

`<group>.json`:

```json
{"traces": [ <trace>, ... ]}
```

Every entry point of your group must appear in the `entries` of at least one trace.

- One **short** trace per entry point. Closely related entry points that share one path (for example
  remove and bring-back of the same thing) may share one trace listing both in `entries`, but only when
  the steps really are the same lines of code apart from one branch.
- One **full** trace for each flow listed under `full` in your group. A full trace may span more than
  one entry point (edit, then propose). An entry point covered by a full trace needs no short one.

### A trace

```json
{
  "id": "approve-proposal",
  "title": "Approve a proposal",
  "level": "short",
  "entries": ["POST /api/proposals/{proposal_id}/approve"],
  "sentence": "One sentence: what comes in, what happens to it, what goes out.",
  "why": {"text": "Who needs this and what for, 12 words at most.", "source": "docs/FILE.md:12", "quote": "words copied from that line"},
  "steps": [
    {"layer": "screen", "file": "web/src/components/Proposals.tsx", "line": 120,
     "text": "onClick={() => approve(proposal.id)}", "does": "The reviewer presses Approve on a proposal."}
  ],
  "ends": {
    "tables": [{"name": "proposals", "how": "writes"}],
    "outside": [{"name": "Realtime", "how": "tells open tabs that it changed"}],
    "returns": "The proposal with its new status, or 409 if it went stale."
  }
}
```

A **full** trace has the same fields with `"level": "full"`, 6 to 16 steps, plus:

```json
  "data": "The one thing you followed, e.g. 'the proposal row'.",
  "contract": {"says": "input -> output, from the happy-path test", "file": "tests/test_x.py", "line": 40, "text": "def test_..."},
  "failure": {"question": "One specific way this goes wrong.", "answer": "What the code does about it.",
              "file": "...", "line": 1, "text": "..."},
  "skipped": ["helpers and guards you walked past on the first pass, and which of them can block the flow"]
```

If there is no test for the flow, set `"contract": {"says": "No test found for this flow."}` with no file.

### Rules for steps

- Order the steps the way the data moves: where the person or program starts it, then inward, then
  where it ends. Short traces have 3 to 8 steps; full traces 6 to 16.
- `layer` is one of: `screen` (UI where the person acts), `client` (front-end code that calls the
  API), `gate` (auth middleware in front of the API), `route` (the HTTP handler), `service` (the
  rules), `store` (database or storage access code), `database` (SQL: a function, trigger or table
  definition), `outside` (the call to an outside service), `command` (a CLI command).
- For a route the front end calls, start at the screen: find the component and the line where the
  person triggers it (a button handler, a form submit, an effect that loads on open). Follow real calls
  to find it; do not guess from names. If nothing calls the route, start at the route and say so in
  `sentence`.
- Include the gate step only in the login trace and where the gate does something special for that path.
- Follow the production path, not test doubles or in-memory stand-ins.
- `file` is the path from the repo root. `line` is the line number. `text` is copied exactly from that
  one line (at least 6 characters, a distinctive part of it, not just a bracket). Pick the line where
  the thing happens (the call, the check, the write), not the top of the function.
- `does` is one plain sentence of at most 22 words. Write for a manager: say what happens to the data,
  in everyday words. No function names (the line shows those), no "handles", "processes", "manages".
- `title` is a short action in plain words ("Approve a proposal", "List the guidelines").
- `ends.tables[].name` must be one of `_tables` in `groups.json`; `how` is `reads`, `writes` or
  `reads and writes`. List only tables this flow really touches (open SQL functions to see which
  tables they use).
- `ends.outside[].name` must be one of `_outside` in `groups.json`. Leave the list empty when none.
- `ends.returns` says in plain words what goes back to the caller, including the main refusal.

## Check your work

Run this until it prints OK for your group. Fix what it reports by re-reading the code, never by
loosening a claim until it passes:

```bash
{VERIFY} <group>
```

Then re-read three of your traces against the code from start to end, as a reader who will click each
step: does each step really lead to the next? Fix anything that doesn't.

Finish by printing one line per trace (`id | level | number of steps`), then anything that surprised
you: a route nothing calls, a missing test, a step you could not confirm, a likely bug.
