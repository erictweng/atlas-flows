# Tasks

## Speed-ups (parallel work), in recommended order
1. **Reviewer wave.** A second worker per group reads every trace against the code as soon as its tracer finishes, and fixes or flags wrong `does` sentences. verify.py proves lines exist, not that the plain words are right (on botco only 1 of 70 flows was read fully by a person).
2. **Full flows as their own workers.** The ~10 main flows (6–16 steps) each get a worker, separate from the short traces, so one heavy group doesn't set the finish time.
3. **List entry points while Atlas builds.** `list_entries.py` needs only the code; only `make_groups.py` needs the map. Run them side by side.
4. **Split Atlas model writing by area.** Agent sketches the top two levels, workers write each area's groups and file notes, then merge and build. Pays off on large repos.

## Robustness
- Try it on a second, public repo (ideally one Express and one Flask app) and fix what breaks.
- Pyright type nits in `list_entries.py` / `make_groups.py` (runtime fine).
- Test the built file in Safari and Firefox.
- Decide public vs private for the GitHub repo.
