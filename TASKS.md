# Tasks

## Speed-ups: built in v1.1 (botco measurements in STATUS.md)
1. ~~Reviewer wave.~~ `review.py` + `templates/REVIEW.md`; verdicts shown on the map; `--require-review`.
2. ~~Full flows as their own workers.~~ `make_groups.py --split-full`; `run_workers.py` starts the biggest first.
3. ~~List entry points while Atlas builds.~~ `make_groups.py` without `--atlas-html`; names filled in later.
4. ~~Split Atlas model writing by area.~~ `atlas_areas.py` + `templates/AREA.md`.

## Follow-ups
- Merge tiny short groups into one card by default (a `--batch` in the card helper), and lower the
  dispatcher's 60 s poll for reviewer cards.
- Time a whole run on a big repo: skeleton + all areas in parallel vs one Atlas agent, and the full
  trace + review wave with `run_workers.py` where launching agents is allowed.
- Split big short-trace groups too (lower `--max`, or split by weight): after `--split-full` the
  shorts are the long pole.
- Reviewers on every botco group, to get a real error rate for the tracers.

## Robustness
- ~~Try it on a second repo~~ (Quest Coder, Next.js: see STATUS.md). Still untried: Express, Flask.
- Pyright type nits in `list_entries.py` / `make_groups.py` (runtime fine).
- Test the built file in Safari and Firefox.
- Decide public vs private for the GitHub repo.
