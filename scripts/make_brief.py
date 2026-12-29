"""Fill in the worker briefs for one codebase.

Usage:
  python make_brief.py --repo <repo> --flows <flows dir> --app "a web app called X" [--notes notes.md]

Writes <flows dir>/BRIEF.md (tracers) and <flows dir>/REVIEW.md (reviewers, the second reader of each
group) from templates/, PATCH.md / PATCH-REVIEW.md for patch runs (run_workers.py --patch), and
AGENTS-traces.md: the same-PR rule, to paste into the repo's AGENTS.md or CLAUDE.md. --notes adds project facts the workers need (which store is production, where
SQL functions live, what the login gate is), as a Markdown file.

With a graphify graph (<repo>/graphify-out/graph.json, or --graph), it also writes <flows>/calls/<group>.md: each
entry point's plain calls, 3 levels down, tests left out. The tracer brief then tells tracers those calls are known,
to confirm the ones they use, and to spend their reading on the hops graphify can't see. --no-graph leaves it out.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shlex
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import calltree  # noqa: E402
import symbols  # noqa: E402

GRAPH_NOTES = """## Calls already known (from graphify)

`{FLOWS}/calls/<group>.md` lists, for each of your entry points, the plain function calls graphify found by parsing
the code: 3 levels down, tests left out. Use it as your map of the direct calls; you don't need to search for who
calls what along them. Spend your reading on:

1. **Confirming** each call your trace uses: open the line you cite. The list says a call exists, not that this path
   takes it (a branch or a guard can skip it).
2. **The hops graphify can't see**, which is where traces go wrong: HTTP between the front end and a route or
   another service, subprocesses and worker processes, SQL functions and triggers, events, queues and callbacks.
   An entry point with "no calls from here", or a tree that stops short of a table or a reply, almost always
   continues through one of these.

The list can be incomplete. The code decides; never cite a line from the list without reading it."""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--app", required=True, help='what the code is, e.g. "a web app called Acme Orders"')
    ap.add_argument("--notes", type=pathlib.Path)
    ap.add_argument("--python", default=sys.executable, help="python the workers use to run the checker")
    ap.add_argument("--graph", type=pathlib.Path, help="graphify graph.json (default: <repo>/graphify-out/graph.json)")
    ap.add_argument("--no-graph", action="store_true", help="write the briefs without graphify's calls")
    args = ap.parse_args()
    repo, flows = args.repo.resolve(), args.flows.resolve()
    where = f"--flows {shlex.quote(str(flows))} --repo {shlex.quote(str(repo))}"
    run = lambda script: f"{shlex.quote(args.python)} {shlex.quote(str(HERE / script))} {where}"  # noqa: E731
    notes = "## About this codebase\n\n" + args.notes.read_text().strip() if args.notes else ""
    graph_notes = ""
    graph_path = None if args.no_graph else (args.graph or repo / "graphify-out" / "graph.json")
    graph = symbols.load_graph(graph_path) if graph_path else None
    if args.graph and not graph:
        sys.exit(f"{args.graph}: no such graph")
    if graph:
        built = str(graph.get("built_at_commit") or "")
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if built and head and not head.startswith(built[:12]) and not built.startswith(head[:12]):
            print(f"warning: the graph was built at {built[:12]}, the repo is at {head[:12]}: run graphify update first",
                  file=sys.stderr)
        written = calltree.write_all(flows, repo, graph)
        print(f"{flows / 'calls'}: graphify's calls for {len(written)} groups")
        graph_notes = GRAPH_NOTES.replace("{FLOWS}", str(flows))
    else:
        old = flows / "calls"
        if old.is_dir():
            shutil.rmtree(old)  # a brief without a graph must not point at stale call lists
    values = {"{APP}": args.app, "{REPO}": str(repo), "{FLOWS}": str(flows), "{VERIFY}": run("verify.py"),
              "{REVIEW}": run("review.py"), "{PATCH}": run("patch.py"), "{SCRIPTS}": str(HERE), "{PROJECT_NOTES}": notes, "{GRAPH_NOTES}": graph_notes}
    for name in ("BRIEF.md", "REVIEW.md", "PATCH.md", "PATCH-REVIEW.md", "AGENTS-traces.md"):
        text = (HERE.parent / "templates" / name).read_text()
        if graph_notes and name == "BRIEF.md" and "{GRAPH_NOTES}" not in text:
            text = text.replace("## Method: code-trace-reading", "{GRAPH_NOTES}\n\n## Method: code-trace-reading")
        for key, value in values.items():
            text = text.replace(key, value)
        (flows / name).write_text(text)
        print(flows / name)
    groups = flows / "groups.json"
    if groups.exists() and json.loads(groups.read_text()).get("_names"):
        print("note: groups.json is still waiting for the map's table and service names; "
              "run make_groups.py --atlas-html before starting the workers")


if __name__ == "__main__":
    main()
