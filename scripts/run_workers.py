"""Run the tracers (and their reviewers) for every group, as many at a time as you allow.

Usage:
  python run_workers.py --flows <flows dir> --repo <repo> --launcher '<command>' [--jobs 6] [--review]
                        [--retries 1] [--only g1,g2] [--dry-run]

--launcher is the shell command that starts one worker, with placeholders:
  {prompt}  the worker's instructions, already shell-quoted        {group}  the group
  {role}    trace or review                                         {flows}  the flows folder
e.g. --launcher 'claude -p {prompt} --permission-mode acceptEdits --add-dir <repo> --allowedTools "Read,Grep,Glob,Bash,Write,Edit"'

Workers start in the flows folder; each one's output goes to <flows>/logs/<group>.<role>.log.

- Biggest groups start first (full flows count four times), so one heavy group doesn't set the finish time.
- A tracer is done when verify.py passes for its group. With --review its reviewer starts right then,
  without waiting for the other tracers; a reviewer is done when review.py check passes.
- A worker that exits without passing gets --retries more runs, told what is still wrong.
- Safe to run again: groups that already pass are skipped (a traced group still waiting for its
  reviewer gets only the reviewer).

Writes <flows>/run.json: every worker's start, end and result, the wall time, and what it would have
taken one after another.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shlex
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import review  # noqa: E402
import verify  # noqa: E402

PROMPTS = {
    "trace": "Read {flows}/BRIEF.md and follow it exactly. Your group is `{group}`. Write `{flows}/{group}.json`.",
    "review": "Read {flows}/REVIEW.md and follow it exactly. Your group is `{group}`. Its traces are in `{flows}/{group}.json`.",
}


def weight(group: str) -> int:
    body = verify.GROUPS[group]
    return len(body["entries"]) + 4 * len(body["full"])


def problems_of(job: dict) -> list[str]:
    return verify.check(job["group"]) if job["role"] == "trace" else review.status(job["group"])[0]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--launcher", required=True)
    ap.add_argument("--jobs", type=int, default=6, help="workers at a time")
    ap.add_argument("--review", action="store_true", help="start a reviewer for each group as soon as its tracer passes")
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--only", help="comma-separated groups (default: all)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and the commands, run nothing")
    args = ap.parse_args()
    flows = args.flows.resolve()
    verify.load(flows, args.repo.resolve())
    if verify.GROUPS.get("_names"):
        sys.exit(f"groups.json: {verify.GROUPS['_names']}")
    for name in ("BRIEF.md",) + (("REVIEW.md",) if args.review else ()):
        if not (flows / name).exists():
            sys.exit(f"{flows / name} is missing: run make_brief.py first")
    groups = [g for g in verify.GROUPS if not g.startswith("_")]
    if args.only:
        wanted = args.only.split(",")
        if set(wanted) - set(groups):
            sys.exit(f"no such groups: {sorted(set(wanted) - set(groups))}")
        groups = wanted

    queue, skipped = [], []
    for group in groups:
        traced = not verify.check(group)
        if traced and (not args.review or not review.status(group)[0]):
            skipped.append(group)
        else:
            queue.append({"group": group, "role": "review" if traced else "trace", "attempt": 1, "note": ""})

    def command(job: dict) -> str:
        prompt = PROMPTS[job["role"]].format(flows=flows, group=job["group"]) + job["note"]
        return args.launcher.format(prompt=shlex.quote(prompt), group=job["group"], role=job["role"], flows=shlex.quote(str(flows)))

    queue.sort(key=lambda job: -weight(job["group"]))
    if skipped:
        print(f"already done, skipped: {', '.join(skipped)}")
    if args.dry_run:
        for job in queue:
            print(f"{job['group']} ({job['role']}, weight {weight(job['group'])}): {command(job)}")
        return

    (flows / "logs").mkdir(exist_ok=True)
    start, running, done = time.time(), [], []
    clock = lambda: round(time.time() - start, 1)  # noqa: E731
    while queue or running:
        while queue and len(running) < args.jobs:
            job = queue.pop(0)
            log = open(flows / "logs" / f"{job['group']}.{job['role']}.log", "a")
            job.update(started=clock(), log=log, proc=subprocess.Popen(command(job), shell=True, cwd=flows, stdout=log, stderr=subprocess.STDOUT))
            running.append(job)
            print(f"[{job['started']:7.1f}s] start {job['role']} {job['group']}" + (f" (try {job['attempt']})" if job["attempt"] > 1 else ""), flush=True)
        time.sleep(0.5)
        for job in [j for j in running if j["proc"].poll() is not None]:
            running.remove(job)
            job.pop("log").close()
            problems = problems_of(job)
            job.update(ended=clock(), exit=job.pop("proc").returncode, ok=not problems)
            done.append(dict(job, problems=problems[:5]))
            took = job["ended"] - job["started"]
            print(f"[{job['ended']:7.1f}s] {'done ' if not problems else 'FAIL '} {job['role']} {job['group']} "
                  f"after {took:.0f}s" + (f" (worker exit {job['exit']})" if job["exit"] else "")
                  + (f": {len(problems)} problems, e.g. {problems[0]}" if problems else ""), flush=True)
            if problems and job["attempt"] <= args.retries:
                note = "\n\nAn earlier run left these problems. Fix them by re-reading the code:\n- " + "\n- ".join(problems[:20])
                queue.insert(0, {"group": job["group"], "role": job["role"], "attempt": job["attempt"] + 1, "note": note})
            elif not problems and job["role"] == "trace" and args.review:
                queue.append({"group": job["group"], "role": "review", "attempt": 1, "note": ""})
                queue.sort(key=lambda j: -weight(j["group"]))

    wall = clock()
    serial = round(sum(j["ended"] - j["started"] for j in done), 1)
    failed = sorted({j["group"] for j in done if not j["ok"]} - {j["group"] for j in done if j["ok"] and j["role"] == ("review" if args.review else "trace")})
    report = {"wall_seconds": wall, "one_after_another_seconds": serial, "jobs": args.jobs, "workers": done,
              "skipped": skipped, "failed": failed}
    (flows / "run.json").write_text(json.dumps(report, indent=1))
    longest = max(done, key=lambda j: j["ended"] - j["started"], default=None)
    print(f"\n{len(done)} worker runs in {wall:.0f}s wall time ({serial:.0f}s one after another)"
          + (f"; longest: {longest['role']} {longest['group']} {longest['ended'] - longest['started']:.0f}s" if longest else ""))
    print(f"not passing: {', '.join(failed)}" if failed else "every group passes")
    print(flows / "run.json")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
