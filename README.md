# atlas-flows

**Every feature flow of a codebase, entry point to end, in one clickable file.**

atlas-flows takes an [Atlas](https://github.com/papapitufo/atlas) map of a repo and adds what a new
reader needs to find their way around:

- **Search** (`/`) across flows, boxes, tables, columns and every line of code.
- **A code panel** for any file: its code, what it uses, what uses it, and the flows that pass through it.
- **Traced flows for every entry point.** Each API route and CLI command is traced through the real
  code. Pick a flow and the map numbers the boxes it passes through, marks where it ends (tables,
  outside services), and steps through the actual lines with Next and Back.

The output is **one HTML file** that opens with a double-click. It needs no server and no internet.

## How it works

```mermaid
flowchart LR
  A["1 Atlas map<br/>of the repo<br/>(big repo: one worker per area)"] --> C
  B["2 list_entries.py<br/>every route and command"] --> C["3 make_groups.py<br/>one group per worker,<br/>one per full flow"]
  C --> D["4 tracer per group<br/>method: code-trace-reading"]
  D --> R["4b reviewer per group<br/>starts as its tracer passes"]
  R --> E["5 verify.py + review.py<br/>lines real, every trace reviewed"]
  E --> F["6 build_map.py<br/>one HTML file"]
  F --> G["7 check-map.mjs<br/>opened offline in a browser"]
```

Steps 1 and 2 run side by side: listing and grouping entry points needs only the code; only the
table and service names wait for the map.

1. **Find every entry point mechanically.** Entry points come from the code's own structure, never
   from memory:
   - FastAPI and Flask routes, and Typer and Click commands, by parsing Python;
   - Express-style JS routes, by pattern;
   - for each route, the front-end lines that call it.

   With an OpenAPI schema, the script refuses to continue if a route was missed.
2. **Trace them, in parallel.** One worker (an AI coding agent) per group follows
   [`templates/BRIEF.md`](templates/BRIEF.md). It uses the six-step *code-trace-reading* method:
   1. start at the entry point;
   2. read the tests first;
   3. follow the data;
   4. skip what doesn't change the path;
   5. read one failure path;
   6. say it in one sentence.

   Every step quotes the exact line it points at.
3. **Check every claim.** `verify.py` rejects a trace if any of these is wrong:
   - a quoted line is not on the line it names;
   - an entry point is left uncovered;
   - a named table or service doesn't exist.

   Then a **second reader** per group ([`templates/REVIEW.md`](templates/REVIEW.md)) reads every trace
   against the code, fixes wrong sentences, and records a verdict per trace (`review.py`). The map
   shows each verdict.
4. **Bake it in.** `build_map.py` patches the Atlas viewer, then packs the map, the code, the
   history and the flows into a single file.

## Quick start

You need Python 3.10+ (at least as new as the code you're mapping), Node 20+, and an Atlas map of your
repo (`<repo>/.atlas/model.json`, built with the Atlas plugin).

```bash
git clone https://github.com/erictweng/atlas-flows && cd atlas-flows
git clone https://github.com/papapitufo/atlas ../atlas && git -C ../atlas checkout 1c027e4

# 1. every entry point
python scripts/list_entries.py --repo ../myapp --out ../myapp-flows \
  --api server/routes --cli server/cli.py --web web/src --openapi openapi.json

# 2. groups (no map needed yet), then edit groups.json: pick the main flows ("full") and area titles
python scripts/make_groups.py --flows ../myapp-flows
# once the map is built: fill in its table and service names, one group per full flow
python scripts/make_groups.py --flows ../myapp-flows --atlas-html ../myapp/.atlas/atlas.html --split-full

# 3. the briefs for the workers (tracers and reviewers)
python scripts/make_brief.py --repo ../myapp --flows ../myapp-flows --app "a web app called MyApp"

# 4. run every tracer, and each group's reviewer as soon as its tracer passes
python scripts/run_workers.py --flows ../myapp-flows --repo ../myapp --review --jobs 6 \
  --launcher 'claude -p {prompt} --permission-mode acceptEdits --add-dir ../myapp --allowedTools "Read,Grep,Glob,Bash,Write,Edit"'
```

Or give each group to a worker yourself (a Hermes subagent, a Kanban card). Tell each tracer:

> Read `../myapp-flows/BRIEF.md` and follow it exactly. Your group is `<group>`. Write
> `../myapp-flows/<group>.json`.

and, when its tracer is done, each reviewer:

> Read `../myapp-flows/REVIEW.md` and follow it exactly. Your group is `<group>`.

When the workers are done:

```bash
# 5. check every trace against the code, and that every trace has a review
python scripts/verify.py --flows ../myapp-flows --repo ../myapp all
python scripts/review.py --flows ../myapp-flows --repo ../myapp check all

# 6. build the files
python scripts/build_map.py --atlas ../atlas --repo ../myapp --flows ../myapp-flows --out dist --name myapp-map

# 7. open it offline in a real browser and play every flow
cd checks && npm install && npx playwright install chromium && node check-map.mjs ../dist/myapp-map-flows.html
```

## What's in here

| Path                         | What it is                                                                     |
| ---------------------------- | ------------------------------------------------------------------------------ |
| `SKILL.md`                   | The agent skill: when to use this and each step, for Hermes or Claude Code     |
| `scripts/list_entries.py`    | Every route and command, and who calls each route                              |
| `scripts/make_groups.py`     | Splits entry points into groups, records the tables and services a flow may end in |
| `scripts/make_brief.py`      | Fills in the tracer and reviewer briefs                                        |
| `scripts/verify.py`          | Checks traces against the code, line by line                                   |
| `scripts/review.py`          | Second-reader verdicts per trace, pinned to the trace's current text           |
| `scripts/run_workers.py`     | Runs tracers and reviewers in parallel, biggest first, with timings            |
| `scripts/atlas_areas.py`     | Big repos: Atlas model from a skeleton plus one worker per area, checked merge |
| `scripts/build_map.py`       | Patches Atlas, builds the map, writes the single-file HTML                     |
| `scripts/symbols.py`         | Tags each step with the function it sits in (Python `ast`, the TypeScript parser), and graphify's id for it |
| `scripts/ts_symbols.mjs`     | The TypeScript half of `symbols.py` (needs `cd checks && npm install`)         |
| `scripts/uncovered.py`       | What the map misses: unplaced files with a suggested box, new folders, busy functions no flow passes through |
| `scripts/atlas_query.py`     | Questions for agents, answered in under 4,000 characters: `flow`, `touches`, `step`, `who-calls`, `uncovered` |
| `scripts/repoint.py`         | After the code changes: moved steps follow their lines for free; the rest are listed as broken or changed |
| `scripts/patch.py`           | Patch runs: a worker rewrites only the stale steps of a trace, a reviewer checks just those (`run_workers.py --patch`) |
| `scripts/check_traces.py`    | The same-PR rule's check: fails when a branch leaves a trace it touches with a broken or unreread step |
| `scripts/calltree.py`        | graphify's calls for each entry point, which `make_brief.py` puts in the tracer brief |
| `scripts/hook.py`            | Installs a post-commit hook that runs `repoint.py --write` and `verify.py` (nothing paid, nothing posted) |
| `scripts/fold_pg_schema.py`  | Folds a `pg_dump` schema into plain `CREATE TABLE`s so Atlas shows real tables |
| `templates/BRIEF.md`         | The tracer brief: method, JSON format, rules                                   |
| `templates/REVIEW.md`        | The reviewer brief: what to check in each trace                                |
| `templates/AREA.md`          | The area brief for writing one container of the Atlas model                    |
| `tests/`                     | `python -m unittest discover -s tests` (set `ATLAS_CLONE` for the area tests)  |
| `addon/`                     | The search, code panel and flow player added to the Atlas viewer               |
| `checks/check-map.mjs`       | Opens a built file offline and plays every flow                                |

## Big repos: the Atlas model by area

On a big repo, writing Atlas's `model.json` (groups by meaning, a note per file) is the slow part, and
each container's groups don't depend on the others'. One agent sketches the top two levels as
`.atlas/skeleton.json`, marking each container to fill in `"area": true` with `"paths"` that claim its
files. `atlas_areas.py split` lists each area's files and writes the brief; one worker per area writes
its groups and notes and runs `atlas_areas.py check <area>`; `atlas_areas.py merge` builds everything
together, checks again (two areas' globs can only fight over a file once both are in) and writes
`model.json`.

## With a graphify graph

[graphify](https://pypi.org/project/graphifyy/) indexes every function in a repo for free (`graphify update .`, no
LLM). Atlas doesn't need it, but uses it when `<repo>/graphify-out/graph.json` is there (or `--graph <file>`):

- `build_map.py` tags every traced step with the function it sits in: `symbol` ("Handler.do_POST", "Home.submit",
  or "(module)"), `symbol_id` (graphify's id, empty when graphify has no node, e.g. a handler inside a React
  component), and `symbol_conf` (`exact` from a parser, `nearest` for graphify's guess in languages with no parser
  here). Without a graph the names are still found; only the ids are empty. `python scripts/symbols.py --repo ..
  --flows .. --sample 30` prints the counts and a random sample to check by hand.
- `python scripts/uncovered.py --atlas ../atlas --repo ../myapp --flows ../myapp-flows [--since <commit>]` lists
  files no box claims (as Atlas decides, with a box to paste in for each folder), folders that are new since a
  commit, and functions called from more than 3 other files (tests left out) that no traced step sits in or calls.
  It never edits the model.

Agents can ask the map instead of reading it (`--repo`, `--graph` and `--atlas` are remembered after the first time):

```bash
python scripts/atlas_query.py --flows ../myapp-flows --repo ../myapp flow "how does submit work"
python scripts/atlas_query.py --flows ../myapp-flows touches run_submission      # or a file, or file:line
python scripts/atlas_query.py --flows ../myapp-flows step app/api/run/route.ts:64
python scripts/atlas_query.py --flows ../myapp-flows who-calls execute_case --depth 3
```

Each step shows how sure it is: `confirmed` (its line is there), `re-pointed`, `changed` (the code around it was
edited: reread it) or `broken`, and each flow its reviewer's verdict.

## Keeping the traces current

When the code changes, most steps only move. `repoint.py --since <commit the traces were good at> --write` follows
each step's line through the diff, or finds it again inside the same function (also when the function moved to
another file), and saves the new line. It only moves a step when exactly one place fits, never guesses, and keeps
the trace's review when every step in it only moved. What's left is written to `<flows>/stale.json`: steps that are
`broken` (their line is gone) and steps that are `changed` (their function was edited, so what they `do` may no
longer be true). Those are the only ones that need a person, the coding agent that made the change, or a worker.
`hook.py install --repo .. --flows ..` runs this after every commit; it remembers where it got to in
`<flows>/atlas.config.json`.

The steps left over don't need a whole group traced again. A **patch run** gives a worker only those steps of one
trace, the step on either side, and the diff around them, then a reviewer checks just that trace:

```bash
python scripts/run_workers.py --flows ../myapp-flows --repo ../myapp --patch --launcher '<as for tracers>'
```

A worker can also answer "this flow changed shape" (`rewalk`), which leaves the trace for a full tracer. Measured on
a Quest Coder replay (Dec 21 traces, Dec 26 code: 8 changed steps in 4 traces), a patch run cost 16% of the tokens
(20% of the cost) of tracing and reviewing the same 3 groups again. On a change that rewrote most traced functions
(this repo's own map across M1 to M3: 47 of 164 steps stale), it cost 62% of the tokens (55% of the cost): patch
runs pay off when a change is local.

**Same-PR rule.** Better still, the coding agent that changes the code fixes the traces in its own PR: it already
knows why the code changed. `make_brief.py` writes `<flows>/AGENTS-traces.md`, the rule to paste into the repo's
`AGENTS.md` or `CLAUDE.md`; `check_traces.py --base origin/main` is its check (`--markdown` prints the PR section),
and `hook.py install --pre-push` runs it before each push.

With a graphify graph, `make_brief.py` also writes `<flows>/calls/<group>.md` (each entry point's plain calls, 3
levels down) and tells tracers to confirm those and spend their reading on the hops graphify can't see.

A refresh can reuse the entry-point options: every `list_entries.py` run saves them in `<flows>/atlas.config.json`,
and `list_entries.py --repo .. --out .. --again` runs with them.

## A trace

```json
{
  "id": "approve-proposal",
  "title": "Approve a proposal",
  "level": "full",
  "entries": ["POST /api/proposals/{proposal_id}/approve"],
  "sentence": "A reviewer approves; with enough votes the change is written into master.",
  "steps": [
    { "layer": "screen", "file": "web/src/Proposals.tsx", "line": 180,
      "text": "onClick={() => void run(\"approve\")}", "does": "A reviewer presses Approve." }
  ],
  "ends": { "tables": [{ "name": "proposals", "how": "writes" }], "outside": [], "returns": "The proposal." },
  "data": "the proposal row",
  "contract": { "says": "input -> output, from the happy-path test" },
  "failure": { "question": "What if master changed first?", "answer": "It is marked outdated.",
               "file": "...", "line": 443, "text": "..." },
  "skipped": ["the session check (can block with 401)"]
}
```

Short traces have 3–8 steps. Full traces (the main flows) have 6–16, plus the test's contract, one
failure path, and what was skipped.

## Limits

- **`verify.py` checks the lines, not the descriptions.** It proves every quoted line exists. It
  can't prove the plain-words description of a step is right. The reviewer wave is a second AI
  reader, not proof: read some full flows and every flagged note yourself.
- **Traces are pinned to one version of the code.** After a change, rerun `verify.py` (a shifted
  line fails it) and rebuild.
- **Front-end callers are a hint.** They're found by matching strings, and the workers confirm each one.
- **Some frameworks aren't read yet.** For another framework, add a lister to `list_entries.py`.
- **A newer Atlas may break the patch.** The viewer is patched by anchor strings and is tested
  against Atlas `1c027e4`. If the anchors move, `build_map.py` stops and names the one it
  couldn't find.

## Privacy

**The built file contains the source code**, and the diff of every commit unless you pass
`--no-history`. For private code:
- keep everything local;
- set Atlas `"publish": false`;
- share the file only through the owner's channels;
- give the workers a read-only copy of the repo.

Never commit maps, flows or briefs of private code to this repo.

## Credits

[Atlas](https://github.com/papapitufo/atlas) by Robi Moller (MIT) draws the map. The code-trace-reading
method is adapted from a short on reading code in the AI era. Licensed MIT.
