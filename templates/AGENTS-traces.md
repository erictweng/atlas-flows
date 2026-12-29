# Keep the code map's traces right (paste into AGENTS.md / CLAUDE.md / a worker brief)

This repo has an Atlas Flows map: traced flows whose steps point at lines of code, in `{FLOWS}`. When your change
touches code a flow passes through, update that flow's traces in the same change. You already know why the code
changed, so this takes a minute, and it saves a paid re-trace later.

1. See which flows your change passes through:
   `python {SCRIPTS}/atlas_query.py --flows {FLOWS} touches <file you changed>`
2. Move the steps whose lines only moved (free, never guesses):
   `python {SCRIPTS}/repoint.py --flows {FLOWS} --repo . --write`
3. Check what's left:
   `python {SCRIPTS}/check_traces.py --flows {FLOWS} --repo . --base origin/main`
   - **broken**: the step's line is gone. Point it at the line where that work happens now (copy `text` exactly from
     that one line), or rewrite or drop the step.
   - **changed**: the function around it was edited. Reread the step. If its `does` is no longer true, rewrite it
     (one plain sentence, at most 22 words, no function names). If it still is, run the command it prints with
     `--reread`.
4. Run it again until it passes, then add its `--markdown` output to the PR description.

Don't rewrite steps your change didn't touch, and don't loosen a step's words until a check passes.
