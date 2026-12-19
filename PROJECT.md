# Atlas Flows

Every feature flow of a codebase, entry point to end, in one clickable offline HTML file.
Built on top of Atlas (papapitufo/atlas, MIT, tested at `1c027e4`).

- Repo: https://github.com/erictweng/atlas-flows (private) · local `~/projects/atlas-flows`
- Hermes skill: `atlas-flows` (`~/.hermes/skills/software-development/atlas-flows/SKILL.md`, a copy of this repo's `SKILL.md`; the repo copy is the source of truth)
- Discord thread: Project — Atlas Flows · `1583913286267838529`
- Origin: built during the Collection Feedback (botco) handoff, thread `1580106240711856152`, 2026-12-16/19.

## Pipeline
1. Atlas map of the repo (agent writes `.atlas/model.json`; `build.mjs` places files, derives arrows from imports, reads tables and git history).
2. `scripts/list_entries.py`: every route and CLI command from the code (FastAPI/Flask/Typer/Click by AST, Express by pattern), front-end callers, OpenAPI cross-check.
3. `scripts/make_groups.py`: groups per worker; edit `groups.json` to pick the main ("full") flows.
4. `scripts/make_brief.py` + `templates/BRIEF.md`: workers trace each group in parallel with the code-trace-reading method.
5. `scripts/verify.py`: every quoted line must be on its line; every entry covered; table/service names real.
6. `scripts/build_map.py`: patches the Atlas viewer with `addon/` (search, code panel, flow player) and writes `<name>.html` + `<name>-flows.html`.
7. `checks/check-map.mjs`: opens the file offline in Chromium and plays every flow.

## Proven so far
- Run end to end on one repo only (botco: FastAPI + React + Typer). 71 entry points, 70 traces (10 full), six workers ~5 min each.
- A fresh clone of this repo + an unmodified Atlas rebuilt that map; the browser check passed (all 70 flows, every step's line shown).
- Flask and Express listers exist but have never been run on a real repo.

## Privacy
Built maps contain the source code (and commit diffs unless `--no-history`). Never commit a map, flows or briefs of private code to this repo. botco material lives only under `~/projects/botco-maps/` and `~/projects/botco-handoff/` (on the botco deletion list).
