"""Second-reader review of trace files: a reviewer reads every trace against the code.

verify.py proves each quoted line is really there. It can't prove the plain-words `does` sentence is
right, or that a step really leads to the next. A reviewer (a second worker per group, started as soon
as the group's tracer passes verify.py) reads each trace against the code, fixes what is wrong in
<group>.json, and records a verdict per trace in <group>.review.json:

  {"traces": {"<trace id>": {"verdict": "ok" | "fixed" | "flagged", "note": "...", "sha": "..."}}}

  ok       read against the code, nothing to change
  fixed    something was wrong and is now fixed; the note says what
  flagged  could not be settled from the code (or looks like a bug in the code); the note says what to look at

Usage:
  python review.py --flows <flows dir> --repo <repo> start <group>   keep the tracer's copy, write a blank review
  python review.py --flows <flows dir> --repo <repo> stamp <group>   after reading: pin each verdict to the trace
  python review.py --flows <flows dir> --repo <repo> check <group> [<group> ...]   (or: all)

`stamp` pins each verdict to a fingerprint of the trace as it is now, so a trace edited after its review
shows as not reviewed. `check` passes when verify.py passes and every trace has a pinned verdict. It
also counts what the reviewer changed against the tracer's copy (<group>.traced.json).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import verify  # noqa: E402

VERDICTS = ("ok", "fixed", "flagged")


def fingerprint(trace: dict) -> str:
    """What the reviewer's verdict covers: the trace against the code. The `why` line is left out: it is grounded
    by its own quote (verify.py) or marked inferred, and adding one must not undo a verdict."""
    trace = {k: v for k, v in trace.items() if k != "why"}
    return hashlib.sha256(json.dumps(trace, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def traces_of(group: str) -> list[dict]:
    return json.loads((verify.HERE / f"{group}.json").read_text())["traces"]


def review_path(group: str) -> pathlib.Path:
    return verify.HERE / f"{group}.review.json"


def changes(group: str) -> dict:
    """What the reviewer changed against the tracer's copy: traces touched, step sentences rewritten."""
    before_path = verify.HERE / f"{group}.traced.json"
    if not before_path.exists():
        return {}
    before = {t.get("id"): t for t in json.loads(before_path.read_text())["traces"]}
    touched = sentences = 0
    for trace in traces_of(group):
        old = before.get(trace.get("id"))
        if old is None or fingerprint(old) != fingerprint(trace):
            touched += 1
        if old:
            pairs = zip(old.get("steps", []), trace.get("steps", []))
            sentences += sum(a.get("does") != b.get("does") for a, b in pairs)
            sentences += abs(len(old.get("steps", [])) - len(trace.get("steps", [])))
    return {"traces changed": touched, "step sentences changed": sentences}


def status(group: str) -> tuple[list[str], dict]:
    """(problems, summary). No problems = verify.py passes and every trace has a verdict pinned to it."""
    problems = verify.check(group)
    if problems:
        return [f"verify.py: {len(problems)} problems (run verify.py {group})"], {}
    path = review_path(group)
    if not path.exists():
        return ["not reviewed yet (no review file)"], {}
    try:
        review = json.loads(path.read_text())["traces"]
    except (ValueError, KeyError, TypeError) as error:
        return [f"{path.name} is not valid JSON with a top-level 'traces' object: {error}"], {}
    found, counts = [], dict.fromkeys(VERDICTS, 0)
    for trace in traces_of(group):
        tid, mark = trace.get("id"), review.get(trace.get("id")) or {}
        verdict = mark.get("verdict")
        if verdict not in VERDICTS:
            found.append(f"{tid}: no verdict (one of {', '.join(VERDICTS)})")
            continue
        if verdict != "ok" and not str(mark.get("note", "")).strip():
            found.append(f"{tid}: a '{verdict}' verdict needs a note saying what")
        if mark.get("sha") != fingerprint(trace):
            found.append(f"{tid}: changed after its review, or never stamped (run review.py stamp {group})")
        counts[verdict] += 1
    extra = sorted(set(review) - {t.get("id") for t in traces_of(group)})
    if extra:
        found.append(f"review names traces that don't exist: {extra}")
    return found, {**counts, **changes(group)}


def start(group: str) -> None:
    problems = verify.check(group)
    if problems:
        sys.exit(f"{group}: verify.py reports {len(problems)} problems; the tracer isn't done yet")
    traced = verify.HERE / f"{group}.traced.json"
    if not traced.exists():
        shutil.copy(verify.HERE / f"{group}.json", traced)
    path = review_path(group)
    if not path.exists():
        blank = {t["id"]: {"verdict": "", "note": ""} for t in traces_of(group)}
        path.write_text(json.dumps({"traces": blank}, indent=1))
    print(f"{group}: {len(traces_of(group))} traces to read. Tracer's copy: {traced.name}. Verdicts go in {path.name}:")
    for trace in traces_of(group):
        print(f"  {trace['id']} | {trace['level']} | {len(trace['steps'])} steps")


def stamp(group: str) -> None:
    problems = verify.check(group)
    if problems:
        sys.exit(f"{group}: verify.py reports {len(problems)} problems; fix them before stamping")
    path = review_path(group)
    review = json.loads(path.read_text()) if path.exists() else {"traces": {}}
    missing = [t["id"] for t in traces_of(group) if (review["traces"].get(t["id"]) or {}).get("verdict") not in VERDICTS]
    if missing:
        sys.exit(f"{group}: give these traces a verdict first ({', '.join(VERDICTS)}): {missing}")
    for trace in traces_of(group):
        review["traces"][trace["id"]]["sha"] = fingerprint(trace)
    path.write_text(json.dumps(review, indent=1))
    print(f"{group}: {len(traces_of(group))} verdicts stamped")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("action", choices=["start", "stamp", "check"])
    ap.add_argument("groups", nargs="+")
    args = ap.parse_args()
    verify.load(args.flows.resolve(), args.repo.resolve())
    names = [g for g in verify.GROUPS if not g.startswith("_")] if args.groups == ["all"] else args.groups
    if args.action != "check":
        for name in names:
            (start if args.action == "start" else stamp)(name)
        return
    bad = 0
    for name in names:
        problems, summary = status(name)
        bad += bool(problems)
        counts = ", ".join(f"{v} {k}" for k, v in summary.items())
        print(f"{name}: {'reviewed' if not problems else str(len(problems)) + ' problems'}" + (f" ({counts})" if counts else ""))
        for problem in problems:
            print("  -", problem)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
