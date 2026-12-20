# Status

Updated 2026-12-19.

- **v1.0 shipped** to `main` (`e39be0c`): scripts, add-on, brief, checker, SKILL.md, README.
- **v1.1 speed-ups built** on branch `speedups`: all four from TASKS.md.
- Verified: verify.py all OK and browser check 9/9 PASS on the botco map, from a fresh clone (v1.0).
  v1.1 rebuilt the botco map from the new pieces (split groups, 2 reviewed groups, a model merged
  from areas): 70 traces, 71/71 entry points, browser check 9/9 PASS. Unit tests: 9 pass
  (`python -m unittest discover -s tests`, with `ATLAS_CLONE` set).
- Not yet verified: any repo other than botco; Flask and Express route listers; Safari/Firefox;
  `run_workers.py` with real agents. The Kanban guard refuses launching agents from the project
  thread, so it ran only with a stand-in worker in the tests; the botco proof ran as Kanban cards.

## v1.1 measured on botco (Kanban cards, af-worker, all started together)

- **Reviewer wave:** 2 reviewers, 133 s and 151 s. 12 traces read: 9 ok, 2 fixed, 1 flagged.
  - One full trace: a missing hop, a SQL step claiming more than its line does (that happens in a
    trigger elsewhere), a step that left out the main outcome, a refusal missing from `returns`.
    5 step sentences changed.
  - One short trace: `returns` missed a refusal.
  - Flagged: a route no screen calls (its client function is unused). Checked by grep: true.
  - All of the above checked against the code by the generalist. Details stay with the private
    botco material, not in this repo.
- **Full flows as their own workers** (one group: 13 entry points, 2 full flows):
  - one worker: 359 s.
  - split into 3: shorts 308 s, the two full flows 139 s and 115 s. So 308 s wall (-14%), but 562 s of
    worker time (+57%). The 10 short traces are now the long pole. It pays off when full flows
    dominate a group, and costs more agent time either way.
- **List entry points while Atlas builds:** not timed (Atlas wasn't rerun). Saves the listing and
  the full-flow picking: minutes of the owner's time at most.
- **Atlas model by area:** cutting the real botco model into skeleton + areas and merging back gives
  identical file placement (110 files, 350 edges). One real area worker (the web front end: 51 files,
  28 notes to write) took 114 s and passed its check first time, with 8 groups close to the original. The
  single-agent Atlas run on botco took 383 s; a full skeleton + all-areas run hasn't been timed.

## Second repo: Quest Coder (Next.js 16 + Python runner, public), 2026-12-19

All four speed-ups together, as 33 Kanban cards (5 area workers, 14 tracers, 14 reviewers each
started by its tracer's card finishing):
- 34 entry points: 24 routes, 3 pages, 7 commands; 31 traces (10 full). `verify.py all` OK,
  `review.py check all` reviewed, browser check 9/9.
- Wall time 654 s (about 11 min) from the first card to the last; 4,436 s of worker time.
  - Atlas model by area: 5 workers, 65–135 s each, every check passed first time; 230 files, 0 unplaced.
  - Tracers started 65 s after the area workers, using names from the skeleton build; 98–319 s each.
  - Reviewers started 5–70 s after their tracer finished (the dispatcher polls every 60 s); 74–232 s each.
- Review verdicts: 9 ok, 16 fixed, 6 flagged. Tracers on a new repo got about half the traces
  partly wrong (wrong table access, a missing condition, a misplaced step); verify.py caught none
  of these, because each quoted line was really there.
- What broke, now fixed:
  - No Next.js, http.server or npm-script lister: added to `list_entries.py`.
  - Callers matched every method of a path: fetch() now counts for the method it names.
  - `${base}/v1/runs` calls were missed: a template base in front of the path now matches.
  - Grouping by file name put every Next.js route in one group "route": framework file names now group by folder.
  - `app/page.tsx` (154 KB) is only an outline in Atlas's source, so its flow steps showed no code: they
    now carry their own lines.
- Likely bugs found in Quest Coder (the reviewers flagged them; the generalist read the code):
  - A failed save can overwrite a newer draft: after a refused stale save, the page takes the newer
    revision number but keeps its old text, and autosave sends it again.
  - If paying the boss reward throws, the party's fight stays in "grading" and nothing moves it out.
  - `/api/run` treats an error reading party rewards as "not yet rewarded" (`.catch(() => false)`).
  - Unused: `GET /api/packs/{slug}` and `/auth/confirm` (no caller in the app).

## Next (proposed, waiting on Eric)
See TASKS.md.
