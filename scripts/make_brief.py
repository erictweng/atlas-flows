"""Fill in the worker briefs for one codebase.

Usage:
  python make_brief.py --repo <repo> --flows <flows dir> --app "a web app called X" [--notes notes.md]

Writes <flows dir>/BRIEF.md (tracers) and <flows dir>/REVIEW.md (reviewers, the second reader of each
group) from templates/, PATCH.md / PATCH-REVIEW.md for patch runs (run_workers.py --patch), and
AGENTS-traces.md: the same-PR rule, to paste into the repo's AGENTS.md or CLAUDE.md. --notes adds project facts the workers need (which store is production, where
SQL functions live, what the login gate is), as a Markdown file.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shlex
import sys

HERE = pathlib.Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--app", required=True, help='what the code is, e.g. "a web app called Acme Orders"')
    ap.add_argument("--notes", type=pathlib.Path)
    ap.add_argument("--python", default=sys.executable, help="python the workers use to run the checker")
    args = ap.parse_args()
    repo, flows = args.repo.resolve(), args.flows.resolve()
    where = f"--flows {shlex.quote(str(flows))} --repo {shlex.quote(str(repo))}"
    run = lambda script: f"{shlex.quote(args.python)} {shlex.quote(str(HERE / script))} {where}"  # noqa: E731
    notes = "## About this codebase\n\n" + args.notes.read_text().strip() if args.notes else ""
    values = {"{APP}": args.app, "{REPO}": str(repo), "{FLOWS}": str(flows), "{VERIFY}": run("verify.py"),
              "{REVIEW}": run("review.py"), "{PATCH}": run("patch.py"), "{SCRIPTS}": str(HERE), "{PROJECT_NOTES}": notes}
    for name in ("BRIEF.md", "REVIEW.md", "PATCH.md", "PATCH-REVIEW.md", "AGENTS-traces.md"):
        text = (HERE.parent / "templates" / name).read_text()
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
