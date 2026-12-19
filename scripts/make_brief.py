"""Fill in the worker brief for one codebase.

Usage:
  python make_brief.py --repo <repo> --flows <flows dir> --app "a web app called X" [--notes notes.md]

Writes <flows dir>/BRIEF.md from templates/BRIEF.md. --notes adds project facts the workers need
(which store is production, where SQL functions live, what the login gate is), as a Markdown file.
"""

from __future__ import annotations

import argparse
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
    verify = f"{shlex.quote(args.python)} {shlex.quote(str(HERE / 'verify.py'))} --flows {shlex.quote(str(flows))} --repo {shlex.quote(str(repo))}"
    notes = "## About this codebase\n\n" + args.notes.read_text().strip() if args.notes else ""
    text = (HERE.parent / "templates/BRIEF.md").read_text()
    for key, value in {"{APP}": args.app, "{REPO}": str(repo), "{FLOWS}": str(flows), "{VERIFY}": verify, "{PROJECT_NOTES}": notes}.items():
        text = text.replace(key, value)
    (flows / "BRIEF.md").write_text(text)
    print(flows / "BRIEF.md")


if __name__ == "__main__":
    main()
