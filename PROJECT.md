# Atlas Flows

Every feature flow of a codebase, entry point to end, in one clickable offline HTML file.
Built on top of Atlas (papapitufo/atlas, MIT, tested at `1c027e4`).

- Repo: https://github.com/erictweng/atlas-flows (private) · local `~/projects/atlas-flows`
- Hermes skill: `atlas-flows` (`~/.hermes/skills/software-development/atlas-flows/SKILL.md`, a copy of this repo's `SKILL.md`; the repo copy is the source of truth)
- Discord thread: Project — Atlas Flows · `1583913286267838529`
- Origin: built during the Collection Feedback (botco) handoff, thread `1580106240711856152`, 2026-12-16/19.

## Pipeline
1. Atlas map of the repo (agent writes `.atlas/model.json`; `build.mjs` places files, derives arrows from imports, reads tables and git history). Big repos: `scripts/atlas_areas.py` + `templates/AREA.md`, a skeleton plus one worker per area, checked merge.
2. `scripts/list_entries.py` (runs while the map builds): every route and CLI command from the code (FastAPI/Flask/Typer/Click by AST, Express by pattern), front-end callers, OpenAPI cross-check.
3. `scripts/make_groups.py`: groups per worker; edit `groups.json` to pick the main ("full") flows; `--split-full` gives each its own worker; table/service names come from the map when it's done.
4. `scripts/make_brief.py` + `templates/BRIEF.md` / `templates/REVIEW.md`: a tracer per group (code-trace-reading), then a reviewer per group as soon as its tracer passes. `scripts/run_workers.py` runs both where agents may be launched; in this thread, Kanban cards (reviewer card `--parent` its tracer card).
5. `scripts/verify.py`: every quoted line must be on its line; every entry covered; table/service names real. `scripts/review.py check`: every trace has a second reader's verdict on its current text.
6. `scripts/build_map.py`: patches the Atlas viewer with `addon/` (search, code panel, flow player) and writes `<name>.html` + `<name>-flows.html`.
7. `checks/check-map.mjs`: opens the file offline in Chromium and plays every flow.

## Proven so far
- Run end to end on one repo only (botco: FastAPI + React + Typer). 71 entry points, 70 traces (10 full), six workers ~5 min each.
- A fresh clone of this repo + an unmodified Atlas rebuilt that map; the browser check passed (all 70 flows, every step's line shown).
- Flask and Express listers exist but have never been run on a real repo.
- v1.1 speed-ups (reviewer wave, full flows as own workers, groups before the map, Atlas model by area): measured on botco, numbers in STATUS.md.

## Privacy
Built maps contain the source code (and commit diffs unless `--no-history`). Never commit a map, flows or briefs of private code to this repo. botco material lives only under `~/projects/botco-maps/` and `~/projects/botco-handoff/` (on the botco deletion list).
