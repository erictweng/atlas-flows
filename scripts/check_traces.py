#!/usr/bin/env python3
"""The same-PR rule's check: a change that touches traced code must leave its traces right. Free, no LLM.

Usage:
  python check_traces.py --flows <flows> --repo <repo> [--base origin/main] [--markdown]
  python check_traces.py --flows <flows> --repo <repo> --reread "<trace id>:step 3" [...]

Run it before opening a PR (or as a pre-push hook or CI step: `hook.py install --pre-push`). It runs repoint.py's
check (not --write) from the commit the traces were last good at, and fails when a trace the branch touches (a step
in a file changed since --base; every trace without --base) has a step that is:
  broken      its line is gone: point it at the new line, or rewrite or drop it
  moved       repoint.py found where it went but it isn't saved: run repoint.py --write
  changed     its function was edited: reread it; rewrite its `does` if it's no longer true. If it still is,
              say so with --reread "<trace>:<step>" (that clears the flag; it's recorded in stale.json).
Steps in traces the branch doesn't touch are left to the next repoint + patch run.

--markdown prints a section for the PR description: the traces the change touches and what happened to them.
Exit 1 when a touched trace has a step to fix.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repoint  # noqa: E402


def git(repo: pathlib.Path, *args: str) -> str:
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if run.returncode:
        sys.exit(f"git {' '.join(args)}: {run.stderr.strip()}")
    return run.stdout


def traces(flows: pathlib.Path) -> dict[str, dict]:
    groups = json.loads((flows / "groups.json").read_text())
    found = {}
    for group in groups:
        path = flows / f"{group}.json"
        if not group.startswith("_") and path.exists():
            for t in json.loads(path.read_text())["traces"]:
                found[t["id"]] = dict(t, _group=group)
    return found


def files_of(trace: dict) -> set[str]:
    spots = list(trace.get("steps", [])) + [trace[k] for k in ("failure", "contract") if isinstance(trace.get(k), dict)]
    return {s["file"] for s in spots if s.get("file")}


def reread(flows: pathlib.Path, marks: list[str]) -> None:
    path = flows / "stale.json"
    report = json.loads(path.read_text()) if path.exists() else {"steps": []}
    for mark in marks:
        tid, _, where = mark.partition(":")
        rows = [r for r in report["steps"] if r["trace"] == tid and r["where"] == where.strip() and r.get("changed")]
        if not rows:
            sys.exit(f"{mark}: no changed step like that in stale.json (ids and steps: as check_traces.py prints them)")
        for r in rows:
            r["reread"] = r.pop("changed")
        print(f"{mark}: marked as reread, still true")
    report["patch"] = sorted({r["group"] for r in report["steps"] if r["status"] == "broken" or r.get("changed")})
    path.write_text(json.dumps(report, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--base", help="what the branch is compared with, e.g. origin/main (default: every trace)")
    ap.add_argument("--markdown", action="store_true", help="print a section for the PR description")
    ap.add_argument("--reread", action="append", metavar="TRACE:STEP", help='e.g. "submit-a-solution:step 3"')
    args = ap.parse_args()
    flows, repo = args.flows.resolve(), args.repo.resolve()
    if args.reread:
        reread(flows, args.reread)
        return
    config = flows / "atlas.config.json"
    since = json.loads(config.read_text()).get("checked_at") if config.exists() else None
    if args.base and not since:
        since = git(repo, "merge-base", args.base, "HEAD").strip()  # never checked: the branch point is the best guess
    report = repoint.run(flows, repo, since, write=False)
    everything = traces(flows)
    changed_files = None
    if args.base:
        changed_files = set(git(repo, "diff", "--name-only", "-M", f"{args.base}...HEAD").split())
    rows_by_trace: dict[str, list[dict]] = {}
    for row in report["steps"]:
        rows_by_trace.setdefault(row["trace"], []).append(row)
    touched = [tid for tid, t in everything.items() if changed_files is None or files_of(t) & changed_files
               or any(r["file"] in changed_files or r.get("moved_from", ":").rsplit(":", 1)[0] in changed_files
                      for r in rows_by_trace.get(tid, []))]
    todo, notes = [], []
    for tid in touched:
        for r in rows_by_trace.get(tid, []):
            spot = f"{tid}:{r['where']}"
            if r["status"] == "broken":
                todo.append(f"broken   {spot} ({r['file']}:{r['line']}): {r.get('why', 'its line is gone')}")
            elif r["status"] == "re-pointed" and not report.get("written"):
                todo.append(f"moved    {spot} {r['moved_from']} -> {r['file']}:{r['line']}: run repoint.py --write")
            elif r.get("changed"):
                todo.append(f"changed  {spot} ({r['file']}:{r['line']}): {r['changed']}; reread it, rewrite its `does` "
                            f"or --reread \"{spot}\"")
            elif r.get("reread"):
                notes.append(f"{spot}: reread, still true")
    if args.markdown:
        print("### Traces this change touches\n")
        for tid in touched:
            t = everything[tid]
            rows = rows_by_trace.get(tid, [])
            moved = sum(r["status"] == "re-pointed" for r in rows)
            left = [r for r in rows if r["status"] == "broken" or r.get("changed")]
            reread_n = sum(bool(r.get("reread")) for r in rows)
            said = [x for x in (f"{moved} re-pointed" if moved else "", f"{reread_n} reread, still true" if reread_n else "",
                                f"{len(left)} still to fix" if left else "") if x]
            print(f"- **{t['title']}** (`{tid}`, {len(t['steps'])} steps): {', '.join(said) or 'no step moved or changed'}")
        if not touched:
            print("None: no traced step is in a changed file.")
        print()
    for line in todo:
        print(line)
    print(f"{len(touched)} traces touched{' since ' + args.base if args.base else ''}; "
          + (f"{len(todo)} steps to fix" if todo else "their traces are right (verify.py passes on them)"))
    sys.exit(1 if todo else 0)


if __name__ == "__main__":
    main()
