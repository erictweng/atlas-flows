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
  A["1 Atlas map<br/>of the repo"] --> B["2 list_entries.py<br/>every route and command"]
  B --> C["3 make_groups.py<br/>one group per worker"]
  C --> D["4 workers trace each group<br/>method: code-trace-reading"]
  D --> E["5 verify.py<br/>every quoted line is real"]
  E --> F["6 build_map.py<br/>one HTML file"]
  F --> G["7 check-map.mjs<br/>opened offline in a browser"]
```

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

# 2. groups, then edit groups.json: pick the main flows ("full") and area titles
python scripts/make_groups.py --flows ../myapp-flows --atlas-html ../myapp/.atlas/atlas.html

# 3. the brief for the workers
python scripts/make_brief.py --repo ../myapp --flows ../myapp-flows --app "a web app called MyApp"
```

Next, give each group to a worker (Claude Code, a Hermes subagent, a Kanban card). Tell each one:

> Read `../myapp-flows/BRIEF.md` and follow it exactly. Your group is `<group>`. Write
> `../myapp-flows/<group>.json`.

When the workers are done:

```bash
# 4. check every trace against the code
python scripts/verify.py --flows ../myapp-flows --repo ../myapp all

# 5. build the files
python scripts/build_map.py --atlas ../atlas --repo ../myapp --flows ../myapp-flows --out dist --name myapp-map

# 6. open it offline in a real browser and play every flow
cd checks && npm install && npx playwright install chromium && node check-map.mjs ../dist/myapp-map-flows.html
```

## What's in here

| Path                         | What it is                                                                     |
| ---------------------------- | ------------------------------------------------------------------------------ |
| `SKILL.md`                   | The agent skill: when to use this and each step, for Hermes or Claude Code     |
| `scripts/list_entries.py`    | Every route and command, and who calls each route                              |
| `scripts/make_groups.py`     | Splits entry points into groups, records the tables and services a flow may end in |
| `scripts/make_brief.py`      | Fills in the worker brief                                                      |
| `scripts/verify.py`          | Checks traces against the code, line by line                                   |
| `scripts/build_map.py`       | Patches Atlas, builds the map, writes the single-file HTML                     |
| `scripts/fold_pg_schema.py`  | Folds a `pg_dump` schema into plain `CREATE TABLE`s so Atlas shows real tables |
| `templates/BRIEF.md`         | The worker brief: method, JSON format, rules                                   |
| `addon/`                     | The search, code panel and flow player added to the Atlas viewer               |
| `checks/check-map.mjs`       | Opens a built file offline and plays every flow                                |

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
  can't prove the plain-words description of a step is right. Read some full flows yourself.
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
