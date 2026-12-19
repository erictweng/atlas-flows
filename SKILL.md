---
name: atlas-flows
description: "Use when mapping a codebase's every feature flow. Atlas + traces."
version: 1.0.0
author: Eric Weng
license: MIT
metadata:
  hermes:
    tags: [code-reading, atlas, code-map, flows, onboarding, handoff, eric]
    related_skills: [code-trace-reading]
---

# Atlas flows: every feature flow of a codebase, in one clickable file

Turns a repo into one HTML file that opens with a double-click (no server, no internet): an Atlas map
of its structure, plus search, a code panel, and a traced flow for **every** entry point. Picking a
flow numbers the boxes it passes through, entry to end, and steps through the real lines of code.

How it works, in one line: list every entry point mechanically, trace each one by reading the code
(one worker per group, method = code-trace-reading), check every quoted line against the source,
then bake it all into the map.

Repo: https://github.com/erictweng/atlas-flows (local clone: `~/projects/atlas-flows`). Scripts below
are relative to the clone.

## When to use
- Handing a codebase to someone ("how does X work, where does it start, where does it end").
- Onboarding into an unfamiliar repo, or reviewing AI-written code by flow rather than by file.
- Not for one flow explained to one person: Walkthrough or a plain code-trace-reading write-up is quicker.

## Privacy first
The output file **contains the source code** (and every commit's diff unless `--no-history`).
- Company or private code: confirm the repo, keep everything local, set Atlas `"publish": false`,
  send the file only through the owner's channels, and put every copy on the cleanup list.
- Workers get a read-only copy of the repo and no web access.

## Steps

### 1. Atlas map of the repo
Clone Atlas (MIT, https://github.com/papapitufo/atlas; tested at commit `1c027e4`) and build the map
in a **copy** of the repo with Atlas's skill (`claude --plugin-dir <atlas clone>`, then `/atlas local`),
which writes `<repo>/.atlas/model.json`. Set `"publish": false`. For a database, fold migrations into
one schema snapshot and exclude the migrations folder (see code-trace-reading's
`references/interactive-map-tools.md`, "Cleaning up an Atlas map").

### 2. List every entry point
```bash
python scripts/list_entries.py --repo <repo> --out <flows> \
  --api <route folder> --cli <cli file> --web <front-end src> [--openapi <openapi.json>]
```
FastAPI/Flask routes and Typer/Click commands by AST, Express-style JS routes by pattern, and for each
route the front-end lines that call it. **Pass `--openapi` when there is one**: the script stops if a
route in the schema was missed, which is the "nothing left out" check. Read the summary: routes with no
caller are findings in themselves. Other frameworks: add a lister; don't hand-type entries.

### 3. Group them
```bash
python scripts/make_groups.py --flows <flows> --atlas-html <repo>/.atlas/atlas.html
```
One group per route file (small files pooled into `other`, big ones split). Then edit `groups.json`:
- `"full"` per group: the main flows that get the full six-step trace (aim for ~10 in total; ask the
  owner which flows matter if unsure). A full flow may span several entry points.
- `"_areas"`: a readable title per group.
- Check `_outside` (from the map's external boxes) names every service a flow can end in.

### 4. Trace them, in parallel
```bash
python scripts/make_brief.py --repo <repo> --flows <flows> --app "a web app called X" --notes notes.md
```
`notes.md` carries what a worker can't guess: which store is production (vs test doubles), where SQL
functions live, what the auth gate is. Then one worker per group, each told: "Read `<flows>/BRIEF.md`
and follow it exactly. Your group is `<g>`. Write `<flows>/<g>.json`." Use whatever fan-out the
setting allows (Kanban cards, `delegate_task`, background `claude -p`). ~70 entry points took six
workers about five minutes each. Each worker must finish with `verify.py <group>` printing OK.

### 5. Check the traces yourself
```bash
python scripts/verify.py --flows <flows> --repo <repo> all
```
It proves every step's `text` is really on that line of that file, every entry point is covered,
every full flow exists, and every table/service named is real. It cannot prove the plain-words `does`
is right: read at least one full flow end to end against the code, and spot-check a few more. Say how
many you read when you report.

### 6. Build the files
```bash
python scripts/build_map.py --atlas <atlas clone> --repo <repo> --flows <flows> --out <dir> --name <name>
```
Writes `<name>.html` (search only) and `<name>-flows.html`. `--no-history` leaves out the commit
timeline and its diffs (use it when the recipient must not get history). Groups that fail `verify.py`
are left out and listed, never shipped half-checked.

### 7. Check it in a browser
```bash
cd checks && npm install && npx playwright install chromium && node check-map.mjs <dir>/<name>-flows.html
```
Opens the file from disk with the network off: map draws, code is inside, search opens a file, every
flow plays and every step shows the line it quotes, no page errors. Look at the screenshots too.

## What the reader gets
- **Search** (`/`): flows, boxes, tables, columns and any text in the code; "Show all on the map".
- **Flows** button: every flow, main ones first. A flow numbers its boxes, marks "ends here" on the
  tables and services, lists the steps in plain words; Next/Back or arrow keys walk it, and the map
  follows. Full flows add the test's contract, one failure path, and what was skipped.
- **Code panel**: any file's code, what it uses and what uses it, and the flows that pass through it.
- Right-click a box: "View the code".

## Pitfalls
- Traces are pinned to one version of the code: after any change, rerun `verify.py all` (a shifted
  line fails it) and rebuild. Pull the map's repo copy first.
- Front-end callers are found by matching strings: a route nothing calls may still be used by another
  service or a script. Workers confirm each.
- The Atlas viewer is patched by anchor strings; a newer Atlas may move them. `build_map.py` stops with
  the anchor it couldn't find; check out the tested commit or update the anchor.
- Steps in files the map leaves out (migrations, tests) carry their own ±14 lines, so they still show code.
- Write outputs outside the repo copy. Don't commit maps, flows or briefs of private code to this repo.
