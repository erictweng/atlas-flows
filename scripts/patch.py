#!/usr/bin/env python3
"""Patch runs: rewrite only the steps that went stale, instead of tracing whole groups again. Used by
run_workers.py --patch; each command also runs on its own.

Usage:
  python patch.py --flows <flows> --repo <repo> jobs              # one job per trace with broken/changed steps
  python patch.py --flows <flows> --repo <repo> apply <job>       # a patch worker's edits, into <group>.json
  python patch.py --flows <flows> --repo <repo> accept <job>      # a patch reviewer's verdict, stamped on that trace

`jobs` reads <flows>/stale.json (from repoint.py) and writes, in <flows>/patch/:
  <job>.md          what a worker needs and nothing more: the stale steps, the step on either side of each, and
                    the diff of the code around them since the traces were last good
  <job>.trace.json  the trace, which the worker edits in place
A job is named <group>~<trace id>.

The worker edits only the listed steps (replace, split, drop, or keep one whose words are still true) and writes
<job>.result.json: {"result": "patched" | "rewalk", "note": "..."}. "rewalk" means the flow changed shape and needs a
full trace; nothing is applied. `apply` refuses edits to steps that weren't listed (every other step must come
back word for word, in order), then runs verify.py on the trace.

The reviewer reads the patched steps against the code, may fix them in <job>.trace.json, and writes
<job>.review.json: {"verdict": "ok" | "fixed" | "flagged", "note": "..."}. `accept` copies the trace into the
group, records the verdict, and stamps that trace alone (the rest of the group keeps its own reviews). The
handled steps leave stale.json.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review  # noqa: E402
import verify  # noqa: E402

AROUND = 15      # diff lines kept either side of a stale step
DIFF_CAP = 90    # diff lines per step at most


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout


def spot_of(trace: dict, where: str) -> dict | None:
    if where == "failure":
        return trace.get("failure")
    if where == "contract":
        return trace.get("contract")
    number = int(where.split()[1])
    return trace["steps"][number - 1] if 0 < number <= len(trace["steps"]) else None


def short(spot: dict | None) -> str:
    if not spot:
        return "(none)"
    return json.dumps({k: spot[k] for k in ("layer", "file", "line", "text", "does") if k in spot}, ensure_ascii=False)


def hunks_near(repo: pathlib.Path, since: str, files: list[str], line: int) -> list[str]:
    """The diff's hunks (new side) that come within AROUND lines of `line` in the step's file now."""
    diff = git(repo, "diff", "-U3", "-M", since, "HEAD", "--", *files)
    out, hunk, keep = [], [], False
    for row in diff.split("\n"):
        head = re.match(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
        if head:
            if keep:
                out += hunk
            start, size = int(head.group(1)), int(head.group(2) or 1)
            keep = start - AROUND <= line <= start + size + AROUND
            hunk = [row]
        elif hunk:
            hunk.append(row)
    if keep:
        out += hunk
    if len(out) > DIFF_CAP:
        out = out[:DIFF_CAP] + [f"... ({len(out) - DIFF_CAP} more diff lines: git diff {since[:12]} HEAD -- {' '.join(files)})"]
    return out


class Flows:
    def __init__(self, flows: pathlib.Path, repo: pathlib.Path):
        self.flows, self.repo = flows.resolve(), repo.resolve()
        verify.load(self.flows, self.repo)
        self.folder = self.flows / "patch"

    def stale(self) -> dict:
        path = self.flows / "stale.json"
        if not path.exists():
            sys.exit(f"{path} is missing: run repoint.py first")
        return json.loads(path.read_text())

    def group_traces(self, group: str) -> list[dict]:
        return json.loads((self.flows / f"{group}.json").read_text())["traces"]

    def save_group(self, group: str, traces: list[dict]) -> None:
        path = self.flows / f"{group}.json"
        data = json.loads(path.read_text())
        data["traces"] = traces
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False))

    # ------------------------------------------------------------ jobs
    def jobs(self) -> list[str]:
        report = self.stale()
        since = report.get("since") or ""
        todo: dict[tuple[str, str], list[dict]] = {}
        for row in report["steps"]:
            if row["status"] == "broken" or row.get("changed"):
                todo.setdefault((row["group"], row["trace"]), []).append(row)
        self.folder.mkdir(exist_ok=True)
        names = []
        for (group, tid), rows in sorted(todo.items()):
            trace = next((t for t in self.group_traces(group) if t["id"] == tid), None)
            if not trace:
                continue
            name = f"{group}~{tid}"
            (self.folder / f"{name}.trace.json").write_text(json.dumps(trace, indent=1, ensure_ascii=False))
            (self.folder / f"{name}.before.json").write_text(json.dumps(trace, indent=1, ensure_ascii=False))
            for old in ("result", "review"):
                (self.folder / f"{name}.{old}.json").unlink(missing_ok=True)
            (self.folder / f"{name}.md").write_text(self.job_text(name, group, trace, rows, since))
            (self.folder / f"{name}.rows.json").write_text(json.dumps(rows, indent=1))
            names.append(name)
        return names

    def job_text(self, name: str, group: str, trace: dict, rows: list[dict], since: str) -> str:
        out = [f"# Patch job `{name}`", "",
               f"Flow: **{trace['title']}** ({trace['level']}, {len(trace['steps'])} steps, entries: {', '.join(trace.get('entries', []))})",
               f"What it does: {trace.get('sentence', '')}", "",
               f"The code changed since `{since[:12] or 'the last check'}`. Only these steps need you:", ""]
        for row in rows:
            spot = spot_of(trace, row["where"])
            why = (f"BROKEN: {row.get('why', 'its line is gone')}" if row["status"] == "broken"
                   else f"CHANGED: {row['changed']}; its line is still there, but what it does may not be true any more")
            out += [f"## {row['where']}: {why}", "", "Now:", "```json", short(spot), "```"]
            if row["where"].startswith("step "):
                n = int(row["where"].split()[1])
                before = trace["steps"][n - 2] if n > 1 else None
                after = trace["steps"][n] if n < len(trace["steps"]) else None
                out += ["The step before and after it (don't change these unless they're listed too):", "```json",
                        f"before: {short(before)}", f"after:  {short(after)}", "```"]
            if since and spot:
                files = [spot["file"]] + ([row["moved_from"].rsplit(":", 1)[0]] if row.get("moved_from") else [])
                diff = hunks_near(self.repo, since, sorted(set(files)), int(spot.get("line") or 0))
                out += ["The diff around it:", "```diff", *(diff or ["(no diff lines near it)"]), "```"]
            out.append("")
        return "\n".join(out)

    # ------------------------------------------------------------ apply / accept
    def load_job(self, name: str) -> tuple[str, str, list[dict], dict, dict]:
        group, tid = name.split("~", 1)
        read = lambda kind: json.loads((self.folder / f"{name}.{kind}.json").read_text())  # noqa: E731
        return group, tid, read("rows"), read("trace"), read("before")

    def allowed(self, original: dict, edited: dict, rows: list[dict]) -> list[str]:
        """Steps that weren't listed must come back word for word and in order; the id and entries stay."""
        problems = []
        listed = {int(r["where"].split()[1]) - 1 for r in rows if r["where"].startswith("step ")}
        keep = [json.dumps(s, sort_keys=True) for i, s in enumerate(original["steps"]) if i not in listed]
        new = [json.dumps(s, sort_keys=True) for s in edited.get("steps", [])]
        it = iter(new)
        if not all(any(k == n for n in it) for k in keep):
            problems.append("steps that weren't listed were changed, dropped or reordered; edit only the listed steps")
        for key in ("id", "entries", "level"):
            if edited.get(key) != original.get(key):
                problems.append(f"the trace's {key} changed; keep it")
        for key in ("failure", "contract"):
            if key not in {r["where"] for r in rows} and edited.get(key) != original.get(key):
                problems.append(f"{key} wasn't listed; keep it as it was")
        return problems

    def trace_problems(self, group: str, tid: str) -> list[str]:
        return [p for p in verify.check(group) if p.startswith(tid + ":") or p.startswith(tid + " ")]

    def apply(self, name: str) -> list[str]:
        group, tid, rows, edited, before = self.load_job(name)
        result_path = self.folder / f"{name}.result.json"
        if not result_path.exists():
            return [f"no {result_path.name}: write it when you're done"]
        result = json.loads(result_path.read_text())
        if result.get("result") == "rewalk":
            self.mark_rewalk(group, tid, result.get("note", ""))
            return []
        traces = self.group_traces(group)
        at = next(i for i, t in enumerate(traces) if t["id"] == tid)
        problems = self.allowed(before, edited, rows)
        if problems:
            return problems
        backup = traces[at]
        traces[at] = edited
        self.save_group(group, traces)
        problems = self.trace_problems(group, tid)
        if problems:  # leave the group as it was; the worker fixes its copy and tries again
            traces[at] = backup
            self.save_group(group, traces)
        return problems

    def accept(self, name: str) -> list[str]:
        group, tid, rows, edited, before = self.load_job(name)
        path = self.folder / f"{name}.review.json"
        if not path.exists():
            return [f"no {path.name}: write the verdict when you're done"]
        mark = json.loads(path.read_text())
        if mark.get("verdict") not in review.VERDICTS:
            return [f"{path.name}: verdict must be one of {', '.join(review.VERDICTS)}"]
        if mark["verdict"] != "ok" and not str(mark.get("note", "")).strip():
            return [f"{path.name}: a '{mark['verdict']}' verdict needs a note saying what"]
        traces = self.group_traces(group)
        at = next(i for i, t in enumerate(traces) if t["id"] == tid)
        problems = self.allowed(before, edited, rows)  # the reviewer may fix the listed steps further, not the others
        if problems:
            return problems
        backup = traces[at]
        traces[at] = edited
        self.save_group(group, traces)
        problems = self.trace_problems(group, tid)
        if problems:
            traces[at] = backup
            self.save_group(group, traces)
            return problems
        rpath = review.review_path(group)
        marks = json.loads(rpath.read_text()) if rpath.exists() else {"traces": {}}
        marks["traces"][tid] = {"verdict": mark["verdict"], "note": mark.get("note", ""),
                                "sha": review.fingerprint(edited),
                                "patched": f"{len(rows)} stale steps patched ({name})"}
        rpath.write_text(json.dumps(marks, indent=1, ensure_ascii=False))
        self.drop_stale(group, tid, rows)
        return []

    def drop_stale(self, group: str, tid: str, rows: list[dict]) -> None:
        report = self.stale()
        done = {(group, tid, r["where"]) for r in rows}
        report["steps"] = [r for r in report["steps"] if (r["group"], r["trace"], r["where"]) not in done]
        still = {r["group"] for r in report["steps"] if r["status"] == "broken" or r.get("changed")}
        report["patch"] = sorted(still)
        (self.flows / "stale.json").write_text(json.dumps(report, indent=1))

    def mark_rewalk(self, group: str, tid: str, note: str) -> None:
        report = self.stale()
        report.setdefault("rewalk", {})[f"{group}/{tid}"] = note
        (self.flows / "stale.json").write_text(json.dumps(report, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("action", choices=["jobs", "apply", "accept"])
    ap.add_argument("job", nargs="?")
    args = ap.parse_args()
    f = Flows(args.flows, args.repo)
    if args.action == "jobs":
        names = f.jobs()
        print("\n".join(names) if names else "nothing to patch")
        return
    if not args.job:
        sys.exit(f"{args.action} needs a job name (patch.py jobs lists them)")
    problems = (f.apply if args.action == "apply" else f.accept)(args.job)
    for p in problems:
        print("-", p)
    print("OK" if not problems else f"{len(problems)} problems")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
