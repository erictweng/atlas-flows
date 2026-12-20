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

## Next (proposed, waiting on Eric)
See TASKS.md.
