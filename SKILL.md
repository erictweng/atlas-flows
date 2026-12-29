---
name: atlas-flows
description: "Use when mapping every flow in a repo. Build an Atlas map."
version: 1.1.0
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

Repo: https://github.com/erictweng/atlas-flows (public; local clone `~/projects/atlas-flows`). The repo's
SKILL.md is the source of truth: edit it there, commit, then copy it here. Scripts below are relative to
the clone. Run the Python scripts with a Python at least as new as the target code (for a uv project:
`cd <its python dir> && env -u PYTHONPATH uv run python ...`).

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

Steps 1 and 2–3 don't depend on each other: start the Atlas map, and list and group the entry points
while it builds. Only the table and service names in `groups.json` wait for the map.

### 1. Atlas map of the repo
Clone Atlas (MIT, https://github.com/papapitufo/atlas; tested at commit `1c027e4`) and build the map
in a **copy** of the repo with Atlas's skill (`claude --plugin-dir <atlas clone>`, then `/atlas local`),
which writes `<repo>/.atlas/model.json`. Set `"publish": false`. For a database, fold migrations into
one schema snapshot (`scripts/fold_pg_schema.py`) and exclude the migrations folder (see
code-trace-reading's `references/interactive-map-tools.md`, "Cleaning up an Atlas map").

**Big repo (a few hundred files or more): write the model by area, in parallel.** One agent writes only
the top two levels as `<repo>/.atlas/skeleton.json` (a normal Atlas model; each container a worker
should fill in gets `"area": true` and `"paths"` claiming its files; 0 unplaced). Then:
```bash
python scripts/atlas_areas.py split --atlas <atlas clone> --skeleton <repo>/.atlas/skeleton.json --work <areas>
# one worker per area: "Read <areas>/AREA.md and follow it exactly. Your area is <a>. Write <areas>/<a>.json."
python scripts/atlas_areas.py merge --atlas <atlas clone> --skeleton <repo>/.atlas/skeleton.json --work <areas>
```
Each worker's gate is `atlas_areas.py check ... <a>` (files stay in their area, nothing unplaced, no
empty groups, Atlas's word limits, a note for every file without an opening comment). `merge` builds
all areas together, checks again and writes `model.json`. Small repos: one agent is quicker.
The skeleton build (`<areas>/.build/skeleton/atlas.html`) already has every table and outside service,
so pass it to `make_groups.py --atlas-html` and start the tracers at the same time as the area workers.

### 2. List every entry point
```bash
python scripts/list_entries.py --repo <repo> --out <flows> \
  --api <route folder> --cli <cli file> --web <front-end src> [--openapi <openapi.json>] \
  [--next app] [--http-server <handler.py>] [--npm-scripts]
```
FastAPI/Flask routes and Typer/Click commands by AST, Express-style JS routes by pattern, Next.js App
Router `route.ts` handlers and `page.tsx` pages (`--next`), Python `http.server` handlers
(`--http-server`), and package.json scripts that run a repo file (`--npm-scripts`). For each route,
the front-end lines that call it; a `fetch()` with `method: "X"` counts only for X. **Pass `--openapi` when there is one**: the script stops if a
route in the schema was missed, which is the "nothing left out" check. Read the summary: routes with no
caller are findings in themselves. Other frameworks: add a lister; don't hand-type entries.
A refresh reuses the options: each run saves them in `<flows>/atlas.config.json`, and `--again` (with only `--repo`
and `--out`) runs with them.

### 3. Group them
```bash
python scripts/make_groups.py --flows <flows> [--atlas-html <repo>/.atlas/atlas.html] [--split-full]
```
One group per route file (small files pooled into `other`, big ones split). Then edit `groups.json`:
- `"full"` per group: the main flows that get the full six-step trace (aim for ~10 in total; ask the
  owner which flows matter if unsure). A full flow may span several entry points.
- `"_areas"`: a readable title per group.
- Check `_outside` (from the map's external boxes) names every service a flow can end in.

Without `--atlas-html` (map still building) the names are marked as waiting; run it again with
`--atlas-html` once the map is done. Reruns keep hand-edited groups (`--regroup` starts over).
`--split-full` (after picking the full flows) gives every full flow its own group `<group>--<flow>`,
filed under its area on the map, so one heavy group doesn't set the finish time. Use it whenever
there are full flows.

### 4. Trace them, then review them, in parallel
```bash
python scripts/make_brief.py --repo <repo> --flows <flows> --app "a web app called X" --notes notes.md
```
`notes.md` carries what a worker can't guess: which store is production (vs test doubles), where SQL
functions live, what the auth gate is. It writes two briefs:
- **Tracer**, one per group: "Read `<flows>/BRIEF.md` and follow it exactly. Your group is `<g>`. Write
  `<flows>/<g>.json`." Gate: `verify.py <g>` prints OK.
- **Reviewer**, one per group, started as soon as that group's tracer passes (not when all are done):
  "Read `<flows>/REVIEW.md` and follow it exactly. Your group is `<g>`." It reads every trace against
  the code, fixes wrong `does` sentences and ends in place, and records `ok` / `fixed` / `flagged` per
  trace. Gate: `review.py check <g>` prints `reviewed`.

Fan-out, whichever the setting allows:
- Where agents may be launched: `python scripts/run_workers.py --flows <flows> --repo <repo> --review
  --launcher 'claude -p {prompt} --permission-mode acceptEdits --add-dir <repo> --allowedTools "Read,Grep,Glob,Bash,Write,Edit"'`.
  Biggest groups first, reviewer as each tracer passes, one retry told what's still wrong, timings in
  `<flows>/run.json`. Safe to rerun (finished groups are skipped).
- In a Kanban-guarded project thread (launching agents is refused there): one tracer card per group
  for the project's worker (`--workspace dir:<flows>`, the gate in the body), and one reviewer card per
  group created with `--parent <its tracer card>` so it starts the moment that tracer is done.
  Notify-subscribe the thread.

On botco (~70 entry points): tracers took 2–6 min each, reviewers 2–2.5 min; a reviewer fixed 2 of
12 traces and flagged 1. On Quest Coder (34 entry points, 230 files) the whole run, map by area plus
every trace and review, took 11 min wall on 33 cards; reviewers fixed 16 of 31 traces and flagged 6.
Short groups can share one card ("your groups are a, b, c"), so there are fewer workers starting up. Read their completion notes for findings (unused routes, missing tests,
likely bugs) and pass them on.

### 5. Check the traces yourself
```bash
python scripts/verify.py --flows <flows> --repo <repo> all
python scripts/review.py --flows <flows> --repo <repo> check all
```
`verify.py` proves every step's `text` is really on that line of that file, every entry point is
covered, every full flow exists, and every table/service named is real. `review.py check` proves each
trace has a second reader's verdict made on its current text, and counts what the reviewers changed.
Neither proves the sentences are right: read at least one full flow end to end against the code
yourself, plus every `flagged` note. Say how many you read when you report.

### 6. Build the files
```bash
python scripts/build_map.py --atlas <atlas clone> --repo <repo> --flows <flows> --out <dir> --name <name> [--require-review]
```
Writes `<name>.html` (search only) and `<name>-flows.html`. `--no-history` leaves out the commit
timeline and its diffs (use it when the recipient must not get history). Groups that fail `verify.py`
are left out and listed, never shipped half-checked; `--require-review` also leaves out groups
without a review. The flow panel shows each trace's verdict ("Checked/Corrected/Flagged by a second
reader") and the Flows list marks flagged ones. Ship both files when the owner is still deciding.

With a graphify graph (`<repo>/graphify-out/graph.json`, or `--graph`), every step also gets `symbol`, `symbol_id`
and `symbol_conf` (the function it sits in; see `scripts/symbols.py`). Before a refresh, `scripts/uncovered.py` lists
files no box claims (with a box to paste in), folders new since a commit, and busy functions no flow passes through.

**After code changes, before paying for any re-trace:** `python scripts/repoint.py --flows <flows> --repo <repo>
--since <commit the traces were good at> --write`. Moved steps follow their lines (and keep their reviews); only the
`broken` and `changed` steps in `<flows>/stale.json` need rereading. `scripts/hook.py install` runs it after each
commit. Agents ask the map with `scripts/atlas_query.py` (`flow`, `touches`, `step`, `who-calls`, `uncovered`).
Then `run_workers.py --patch` rewrites only the broken and changed steps (a worker per 4 traces, a reviewer per
batch); it beats re-tracing when a change is local. A coding agent changing traced code follows
`<flows>/AGENTS-traces.md` and passes `check_traces.py --base origin/main` before its PR.

### 6b. Time-lapse (optional)
Add `--timelapse` to `build_map.py`: a **Time-lapse** button plays the repo growing, one step per
first-parent commit (one per merged PR), on today's map. Boxes appear with their first file; recent work
glows and fades over 8 steps, with NEW / +lines labels; arrows draw in and fade out. The camera follows the
work (Follow), with an overview every 25 steps. Each traced flow plays once when all its files exist (only
the full flows when there are more than 12). Changes (C) lists the PR's files. Keys: Space, ← →, Esc.
Authors are merged by email (GitHub noreply forms count as one person) under their latest name. `scripts/timeline.py` works out the steps and stops if replaying the history doesn't
add up to today's map exactly.

For a video: `node checks/record-timelapse.mjs <name>-flows.html --out <video>.mp4` (default 30 s of commits
at 1080p/30 fps, plus 2–3 s per flow replay; `--no-flows`, `--seconds`, `--size`, `--fps`). It steps every
animation frame by frame (no screen capture), so the result is the same on every run. Quest Coder:
149 steps and 10 flow replays came to 58 s, rendered in 2.5 min. Needs ffmpeg. A video of private code
shows its structure and file names: treat it like the map.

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
- Each flow shows whether a second reader checked, corrected or flagged it.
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
- `list_entries.py` parses the target with the running Python: macOS's /usr/bin/python3 (3.9) can't
  read 3.12 code (`def f[T]`) and stops with that message; use the project's Python.
- A fresh Playwright install needs `npx playwright install chromium` once, or every browser check fails.
- Write outputs outside the repo copy. Don't commit maps, flows or briefs of private code to the repo.
- In a Kanban-guarded thread, launching agents is refused on purpose, including through `run_workers.py`
  or a launcher held in a shell variable. Use cards there; never route around the guard.
- `--split-full` adds agent time (each worker reads the code again): on botco a 13-entry group went
  from 359 s to 308 s wall but 562 s of worker time, with the short traces as the new long pole.
- Atlas keeps files over 100 KB as outlines only. `build_map.py` gives a flow step in such a file its own
  ±14 lines; without that, the browser check fails with "its line isn't shown".
- Group names come from file names, except files a framework names (`route.ts`, `page.tsx`, `app.py`):
  those group by their first meaningful folder (`app/api/party/boss/route.ts` → `party`).
- A reviewer edit after `review.py stamp` makes that trace show as not reviewed (its fingerprint
  changed); stamp again after any fix. Editing `<g>.json` by hand later has the same effect, on purpose.
- `make_groups.py` used to rebuild groups on every run; it now keeps `groups.json`'s groups. Pass
  `--regroup` to start over from `entries.json` (hand-made groups are lost; full flows of groups whose
  names survive are kept, the rest are listed in a warning).
- `atlas_areas.py` builds with `--no-history --no-source` into `<work>/.build/`; it never writes the
  repo's `.atlas/` until `merge` (which writes `model.json` next to the skeleton unless `--out`).
