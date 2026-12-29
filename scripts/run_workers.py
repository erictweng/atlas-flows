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

--patch runs patch jobs instead (patch.py): one worker per trace that stale.json lists, given only its stale
steps, then a reviewer for that trace alone. Needs PATCH.md and PATCH-REVIEW.md (make_brief.py writes them).
A patch is done when `patch.py apply` passes; its review when `patch.py accept` does.

Writes <flows>/run.json: every worker's start, end and result, the wall time, and what it would have
taken one after another. When a worker prints Claude Code's JSON result (`claude -p ... --output-format json`),
its tokens and cost are counted too.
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
import patch as patching  # noqa: E402
import review  # noqa: E402
import verify  # noqa: E402

PROMPTS = {
    "trace": "Read {flows}/BRIEF.md and follow it exactly. Your group is `{group}`. Write `{flows}/{group}.json`.",
    "review": "Read {flows}/REVIEW.md and follow it exactly. Your group is `{group}`. Its traces are in `{flows}/{group}.json`.",
    "patch": "Read {flows}/PATCH.md and follow it exactly. {jobs}",
    "patch-review": "Read {flows}/PATCH-REVIEW.md and follow it exactly. {jobs}",
}


def jobs_line(flows: pathlib.Path, batch: str) -> str:
    names = batch.split(",")
    if len(names) == 1:
        return f"Your job is `{names[0]}`: read `{flows}/patch/{names[0]}.md`."
    return (f"You have {len(names)} jobs; do them one after another, each fully (its own files, its own check): "
            + ", ".join(f"`{n}`" for n in names) + f". Each one's file is `{flows}/patch/<job>.md`.")
PATCHER: patching.Flows | None = None


def usage_in(text: str) -> dict:
    """Tokens and cost from Claude Code's JSON results (--output-format json) in a worker's log."""
    total = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "cost_usd": 0.0, "turns": 0}
    found = False
    for line in text.splitlines():
        line = line.strip()
        if not (line.startswith("{") and '"total_cost_usd"' in line):
            continue
        try:
            result = json.loads(line)
        except ValueError:
            continue
        found = True
        models = result.get("modelUsage") or {}
        rows = list(models.values()) or [result.get("usage") or {}]
        for row in rows:
            total["input"] += row.get("inputTokens", row.get("input_tokens", 0)) or 0
            total["cache_write"] += row.get("cacheCreationInputTokens", row.get("cache_creation_input_tokens", 0)) or 0
            total["cache_read"] += row.get("cacheReadInputTokens", row.get("cache_read_input_tokens", 0)) or 0
            total["output"] += row.get("outputTokens", row.get("output_tokens", 0)) or 0
        total["cost_usd"] += result.get("total_cost_usd") or 0
        total["turns"] += result.get("num_turns") or 0
    return total if found else {}


def weight(group: str) -> int:
    if "~" in group:
        return 1
    body = verify.GROUPS[group]
    return len(body["entries"]) + 4 * len(body["full"])


def problems_of(job: dict) -> list[str]:
    if job["role"] in ("patch", "patch-review"):
        act = PATCHER.apply if job["role"] == "patch" else PATCHER.accept
        return [f"{name}: {p}" for name in job["group"].split(",") for p in act(name)]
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
    ap.add_argument("--patch", action="store_true", help="patch the stale steps stale.json lists, not whole groups")
    ap.add_argument("--per-worker", type=int, default=4,
                    help="--patch: jobs one worker does in turn (each worker start costs a fixed ~20k tokens a turn)")
    args = ap.parse_args()
    flows = args.flows.resolve()
    verify.load(flows, args.repo.resolve())
    if verify.GROUPS.get("_names"):
        sys.exit(f"groups.json: {verify.GROUPS['_names']}")
    needed = ("PATCH.md", "PATCH-REVIEW.md") if args.patch else ("BRIEF.md",) + (("REVIEW.md",) if args.review else ())
    for name in needed:
        if not (flows / name).exists():
            sys.exit(f"{flows / name} is missing: run make_brief.py first")
    groups = [g for g in verify.GROUPS if not g.startswith("_")]
    if args.patch:
        global PATCHER
        PATCHER = patching.Flows(flows, args.repo)
        groups = PATCHER.jobs()
        if args.only:
            groups = [j for j in groups if j.split("~")[0] in args.only.split(",")]
        if not groups:
            print("nothing to patch")
            return
        args.only = None
        size = max(1, args.per_worker)
        groups = [",".join(groups[i:i + size]) for i in range(0, len(groups), size)]
    if args.only:
        wanted = args.only.split(",")
        if set(wanted) - set(groups):
            sys.exit(f"no such groups: {sorted(set(wanted) - set(groups))}")
        groups = wanted

    queue, skipped = [], []
    for group in groups if args.patch else []:
        queue.append({"group": group, "role": "patch", "attempt": 1, "note": ""})
    for group in groups if not args.patch else []:
        traced = not verify.check(group)
        if traced and (not args.review or not review.status(group)[0]):
            skipped.append(group)
        else:
            queue.append({"group": group, "role": "review" if traced else "trace", "attempt": 1, "note": ""})

    def command(job: dict) -> str:
        prompt = PROMPTS[job["role"]].format(flows=flows, group=job["group"],
                                             jobs=jobs_line(flows, job["group"]) if args.patch else "") + job["note"]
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
            log_name = job["group"] if "," not in job["group"] else f"batch-{abs(hash(job['group'])) % 10**6}"
            log_path = flows / "logs" / f"{log_name}.{job['role']}.log"
            job["log_from"] = log_path.stat().st_size if log_path.exists() else 0
            log = open(log_path, "a")
            job.update(started=clock(), log=log, log_path=str(log_path), proc=subprocess.Popen(command(job), shell=True, cwd=flows, stdout=log, stderr=subprocess.STDOUT))
            running.append(job)
            print(f"[{job['started']:7.1f}s] start {job['role']} {job['group']}" + (f" (try {job['attempt']})" if job["attempt"] > 1 else ""), flush=True)
        time.sleep(0.5)
        for job in [j for j in running if j["proc"].poll() is not None]:
            running.remove(job)
            job.pop("log").close()
            problems = problems_of(job)
            with open(job["log_path"]) as f:
                f.seek(job.pop("log_from"))
                spent = usage_in(f.read())
            job.update(ended=clock(), exit=job.pop("proc").returncode, ok=not problems, **({"tokens": spent} if spent else {}))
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
            elif not problems and job["role"] == "patch":
                rewalk = PATCHER.stale().get("rewalk", {})
                left = ",".join(n for n in job["group"].split(",") if n.replace("~", "/") not in rewalk)
                if left:
                    queue.append({"group": left, "role": "patch-review", "attempt": 1, "note": ""})
                queue.sort(key=lambda j: -weight(j["group"]))

    wall = clock()
    serial = round(sum(j["ended"] - j["started"] for j in done), 1)
    last = "patch-review" if args.patch else ("review" if args.review else "trace")
    rewalk = PATCHER.stale().get("rewalk", {}) if args.patch else {}
    names = lambda j: j["group"].split(",")  # noqa: E731
    finished = ({n for j in done if j["ok"] and j["role"] == last for n in names(j)}
                | {n for j in done for n in names(j) if n.replace("~", "/") in rewalk})
    failed = sorted({n for j in done for n in names(j)} - finished)
    spent = {}
    for j in done:
        for k, v in j.get("tokens", {}).items():
            spent[k] = round(spent.get(k, 0) + v, 4)
    report = {"wall_seconds": wall, "one_after_another_seconds": serial, "jobs": args.jobs, "workers": done,
              "skipped": skipped, "failed": failed, "tokens": spent,
              "rewalk": rewalk}
    (flows / "run.json").write_text(json.dumps(report, indent=1))
    longest = max(done, key=lambda j: j["ended"] - j["started"], default=None)
    print(f"\n{len(done)} worker runs in {wall:.0f}s wall time ({serial:.0f}s one after another)"
          + (f"; longest: {longest['role']} {longest['group']} {longest['ended'] - longest['started']:.0f}s" if longest else ""))
    if spent:
        print(f"tokens: {spent['input'] + spent['cache_write'] + spent['cache_read']:,} in "
              f"({spent['cache_read']:,} of them cache reads), {spent['output']:,} out, ${spent['cost_usd']:.2f}")
    if report["rewalk"]:
        print("need a full trace again (the flow changed shape): " + ", ".join(report["rewalk"]))
    print(f"not passing: {', '.join(failed)}" if failed else "every group passes")
    print(flows / "run.json")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
