"""Check trace files against the real code.

Usage: python verify.py --flows <flows dir> --repo <repo> <group> [<group> ...]   (or: all)

A trace can't claim a line that isn't there: every step's `text` must be on that exact line of that
file. Also checks that every entry point of the group is covered, each listed full flow has a full
trace, and every table and outside service named is one the map knows.

A trace may say why its flow exists: `why: {text, source: "<repo path>:<line>", quote}` when the repo says so
(a doc, a docstring, a comment: the quote must be on that line), or `why: {text, inferred: "<what it was worked
out from>"}` when it doesn't. `text` is at most 12 words. --require-why makes every trace carry one.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = REPO = pathlib.Path(".")
ENTRIES: dict = {}
GROUPS: dict = {}
TABLES: set = set()
OUTSIDE: set = set()
LAYERS = {"screen", "client", "gate", "route", "service", "store", "database", "outside", "command"}


def load(flows: pathlib.Path, repo: pathlib.Path) -> None:
    """Point the checker at one flows folder and one repo (build_map.py calls this too)."""
    global HERE, REPO, ENTRIES, GROUPS, TABLES, OUTSIDE
    HERE, REPO = flows, repo
    ENTRIES = {e["id"]: e for e in json.loads((flows / "entries.json").read_text())}
    GROUPS = json.loads((flows / "groups.json").read_text())
    TABLES, OUTSIDE = set(GROUPS["_tables"]), set(GROUPS["_outside"])


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def line_problem(where: str, item: dict) -> str | None:
    file, line, text = item.get("file"), item.get("line"), item.get("text", "")
    path = REPO / str(file)
    if not file or not path.is_file():
        return f"{where}: no such file {file!r}"
    lines = path.read_text().split("\n")
    if not isinstance(line, int) or not 1 <= line <= len(lines):
        return f"{where}: {file} has no line {line}"
    if len(squash(text)) < 6:
        return f"{where}: `text` must be at least 6 characters copied from {file}:{line}"
    if squash(text) not in squash(lines[line - 1]):
        return f"{where}: {file}:{line} does not contain {text!r}. That line is: {lines[line - 1].strip()[:110]!r}"
    return None


REQUIRE_WHY = False


def why_problem(tid: str, why) -> str | None:
    """A why is one short line, and either its quote is on the repo line it names or it says it is inferred."""
    if not isinstance(why, dict) or not str(why.get("text", "")).strip():
        return f"{tid}: `why` needs `text`: one line on why this flow exists"
    if len([w for w in str(why["text"]).split() if any(c.isalnum() for c in w)]) > 12:
        return f"{tid}: why.text is at most 12 words"
    if "source" in why or "quote" in why:
        if "inferred" in why:
            return f"{tid}: a why is quoted (source + quote) or inferred, not both"
        file, _, line = str(why.get("source", "")).rpartition(":")
        if not line.isdigit():
            return f"{tid}: why.source is '<repo path>:<line>'"
        return line_problem(f"{tid} why", {"file": file, "line": int(line), "text": why.get("quote", "")})
    if len(str(why.get("inferred", "")).split()) < 3:
        return f"{tid}: a why with no source says what it was inferred from (`inferred`, a few words)"
    return None


def check(group: str) -> list[str]:
    path = HERE / f"{group}.json"
    if group not in GROUPS or group.startswith("_"):
        return [f"no group {group!r} in groups.json"]
    if not path.exists():
        return [f"{path.name} does not exist"]
    try:
        traces = json.loads(path.read_text())["traces"]
    except (ValueError, KeyError, TypeError) as error:
        return [f"{path.name} is not valid JSON with a top-level 'traces' list: {error}"]
    problems, covered, ids = [], set(), set()
    for trace in traces:
        tid = trace.get("id", "?")
        if tid in ids or not re.fullmatch(r"[a-z0-9-]+", str(tid)):
            problems.append(f"{tid}: id must be unique, lowercase letters, digits and dashes")
        ids.add(tid)
        for key in ("title", "sentence", "level", "entries", "steps", "ends"):
            if key not in trace:
                problems.append(f"{tid}: missing '{key}'")
        if "why" in trace or REQUIRE_WHY:
            problem = why_problem(tid, trace.get("why"))
            if problem:
                problems.append(problem)
        if trace.get("level") not in ("full", "short"):
            problems.append(f"{tid}: level must be 'full' or 'short'")
        for entry in trace.get("entries", []):
            if entry not in ENTRIES:
                problems.append(f"{tid}: unknown entry {entry!r} (copy ids from entries.json)")
            covered.add(entry)
        steps = trace.get("steps", [])
        low, high = (6, 16) if trace.get("level") == "full" else (3, 8)
        if not low <= len(steps) <= high:
            problems.append(f"{tid}: a {trace.get('level')} trace has {low} to {high} steps, this has {len(steps)}")
        for number, step in enumerate(steps, 1):
            where = f"{tid} step {number}"
            if step.get("layer") not in LAYERS:
                problems.append(f"{where}: layer must be one of {sorted(LAYERS)}")
            if not step.get("does") or len(step["does"].split()) > 22:
                problems.append(f"{where}: `does` is one plain sentence of at most 22 words")
            problem = line_problem(where, step)
            if problem:
                problems.append(problem)
        entry_files = {ENTRIES[e]["file"] for e in trace.get("entries", []) if e in ENTRIES}
        if entry_files - {s.get("file") for s in steps}:
            problems.append(f"{tid}: no step is in the entry's own file {sorted(entry_files)}")
        ends = trace.get("ends", {})
        for table in ends.get("tables", []):
            if table.get("name") not in TABLES or table.get("how") not in ("reads", "writes", "reads and writes"):
                problems.append(f"{tid}: bad table end {table} (name from groups.json _tables; how: reads / writes / reads and writes)")
        for service in ends.get("outside", []):
            if service.get("name") not in OUTSIDE:
                problems.append(f"{tid}: outside service must be one of {sorted(OUTSIDE)}, got {service.get('name')!r}")
        if not ends.get("returns"):
            problems.append(f"{tid}: ends.returns says what goes back to the caller")
        if trace.get("level") == "full":
            for key in ("data", "contract", "failure", "skipped"):
                if key not in trace:
                    problems.append(f"{tid}: a full trace needs '{key}'")
            skipped = trace.get("skipped", [])
            if not isinstance(skipped, list) or not all(isinstance(x, str) for x in skipped):
                problems.append(f"{tid}: skipped is a list of short strings (one per thing left out), not {type(skipped).__name__}")
            failure = trace.get("failure") or {}
            if not failure.get("question") or not failure.get("answer"):
                problems.append(f"{tid}: failure needs a question and an answer")
            else:
                problem = line_problem(f"{tid} failure", failure)
                if problem:
                    problems.append(problem)
            contract = trace.get("contract") or {}
            if not contract.get("says"):
                problems.append(f"{tid}: contract.says is 'input -> output' in plain words")
            if contract.get("file"):
                problem = line_problem(f"{tid} contract", contract)
                if problem:
                    problems.append(problem)
    if GROUPS.get("_names"):
        problems.append(f"table and service names can't be checked yet ({GROUPS['_names']})")
    missing = [e for e in GROUPS[group]["entries"] if e not in covered]
    if missing:
        problems.append(f"{len(missing)} entry points have no trace yet: {missing}")
    for flow in GROUPS[group]["full"]:
        if not any(t.get("level") == "full" and set(flow["entries"]) <= set(t.get("entries", [])) for t in traces):
            problems.append(f"no full trace covers {flow['title']!r} {flow['entries']}")
    return problems


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("groups", nargs="+")
    ap.add_argument("--require-why", action="store_true", help="every trace must say why its flow exists")
    args = ap.parse_args()
    REQUIRE_WHY = args.require_why
    load(args.flows.resolve(), args.repo.resolve())
    names = [g for g in GROUPS if not g.startswith("_")] if args.groups == ["all"] else args.groups
    bad = 0
    for name in names:
        found = check(name)
        bad += len(found)
        print(f"{name}: {'OK' if not found else str(len(found)) + ' problems'}")
        for problem in found:
            print("  -", problem)
    sys.exit(1 if bad else 0)
