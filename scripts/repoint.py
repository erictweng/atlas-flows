#!/usr/bin/env python3
"""Free re-pointing: after the code changes, find every traced step's line again. No LLM, nothing guessed.

Usage: python repoint.py --flows <flows> --repo <repo> [--since <commit>] [--write] [--json <report>]

For each step (and failure answer) of every trace:
  confirmed    its `text` is still on its line.
  re-pointed   its line moved: the same text was found again, and only one place fits. With --since, an unchanged
               line is followed through the diff of its file (and through a rename). A line in an edited stretch
               "fits" inside the same function the step sat in at that commit (followed into another file if the
               function moved), at the same offset within it when the text occurs more than once there.
               Without --since, the text must be on exactly one line of the step's file and in no other code file.
  broken       the text is gone, or more than one place fits: left alone for a patch run or a person.
  changed      (with --since) the text is still there (or was re-pointed), but the code around it was edited since:
               the step's function reads differently (compared by text, so moving a function isn't an edit), or the
               10 lines either side do when that function is long (over 80 lines) or the step is outside any
               function. What it `does` may no longer be true; a patch run or the PR's coding agent should reread it.

--since is the commit the traces were last known good at. It defaults to "checked_at" in <flows>/atlas.config.json,
which a --write run (or a run that finds nothing moved or broken) sets to the repo's HEAD. A step that was already
broken at --since gets the text-only rule.

With --write, re-pointed steps get their new file and line in <group>.json. A trace whose review was current and
that has no broken step keeps its review: its stamp moves to the new text, with a note of what moved. (A pure move
doesn't change what the reviewer read.) Broken and changed steps are never edited.

Always writes <flows>/stale.json: every step that isn't plainly confirmed, and the groups that need a patch run.
A step flagged changed stays in it, run after run, until its `does` is rewritten (or it breaks).
Exit code 1 when any step is broken.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import json
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review  # noqa: E402
import symbols  # noqa: E402
import verify  # noqa: E402

LONG = 80   # a function longer than this counts as changed only near the step
NEAR = 10   # "near": this many lines either side


def digest(text: str) -> str:
    return __import__("hashlib").sha256(squash(text).encode()).hexdigest()[:12]


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def git(repo: pathlib.Path, *args: str, check: bool = True) -> str:
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and run.returncode:
        sys.exit(f"git {' '.join(args)}: {run.stderr.strip()}")
    return run.stdout


def spots(traces_by_group: dict[str, list[dict]]):
    """(group, trace, where, spot) for every step and failure answer with a file, a line and a text."""
    for group, traces in traces_by_group.items():
        for trace in traces:
            for i, step in enumerate(trace.get("steps", [])):
                if step.get("file") and isinstance(step.get("line"), int) and squash(step.get("text", "")):
                    yield group, trace, f"step {i + 1}", step
            failure = trace.get("failure")
            if isinstance(failure, dict) and failure.get("file") and isinstance(failure.get("line"), int) and squash(failure.get("text", "")):
                yield group, trace, "failure", failure
            why = trace.get("why")
            source = re.fullmatch(r"(.+):(\d+)", str(why.get("source", ""))) if isinstance(why, dict) else None
            if source and squash(why.get("quote", "")):
                # its quote follows its line like a step's text does (a doc moves too); written back as "source"
                yield group, trace, "why", {"file": source.group(1), "line": int(source.group(2)), "text": why["quote"]}


class Code:
    """The repo now (working tree) and at --since, with line lookups and function ranges for both."""

    def __init__(self, repo: pathlib.Path, since: str | None):
        self.repo, self.since = repo, since
        self.now: dict[str, list[str] | None] = {}
        self.then: dict[str, list[str] | None] = {}
        self.renames: dict[str, str] = {}
        self.maps: dict[tuple[str, str], dict[int, int]] = {}
        self.old_root = pathlib.Path(tempfile.mkdtemp())
        if since:
            for line in git(repo, "diff", "-M", "--name-status", since, "--").split("\n"):
                parts = line.split("\t")
                if parts[0].startswith("R") and len(parts) == 3:
                    self.renames[parts[1]] = parts[2]

    def lines_now(self, file: str) -> list[str] | None:
        if file not in self.now:
            path = self.repo / file
            self.now[file] = path.read_text(errors="replace").split("\n") if path.is_file() else None
        return self.now[file]

    def lines_then(self, file: str) -> list[str] | None:
        if file not in self.then:
            run = subprocess.run(["git", "-C", str(self.repo), "show", f"{self.since}:{file}"], capture_output=True, text=True)
            self.then[file] = run.stdout.split("\n") if run.returncode == 0 else None
            if self.then[file] is not None:
                (self.old_root / file).parent.mkdir(parents=True, exist_ok=True)
                (self.old_root / file).write_text(run.stdout)
        return self.then[file]

    def follow(self, file: str, line: int) -> tuple[str, int] | None:
        """Where an unchanged line went: the old file against the new one (through a rename), line by line.
        None when the line sits in an edited stretch, or the file is gone."""
        target = self.renames.get(file, file)
        old, new = self.lines_then(file), self.lines_now(target)
        if old is None or new is None:
            return None
        key = (file, target)
        if key not in self.maps:
            matcher = difflib.SequenceMatcher(None, [squash(x) for x in old], [squash(x) for x in new], autojunk=False)
            self.maps[key] = {a + i + 1: b + i + 1 for a, b, size in matcher.get_matching_blocks() for i in range(size)}
        at = self.maps[key].get(line)
        return (target, at) if at else None

    def code_files(self) -> list[str]:
        return [f for f in git(self.repo, "ls-files").split("\n") if symbols.PY.search(f) or symbols.TS.search(f)]


def edited(code: Code, spot: dict, old_scope, new: tuple[str, int], scopes_now) -> str | None:
    """Was the code around the step edited between --since and now? Compares the step's function then and now
    (by text, so a function moved to another file isn't "edited"), or the lines either side of it when the
    function is long or the step is outside any function."""
    old_lines, new_lines = code.lines_then(spot["file"]) or [], code.lines_now(new[0]) or []
    chain, start, end = old_scope
    has_parser = symbols.PY.search(new[0]) or symbols.TS.search(new[0])
    now_chain, now_start, now_end = scopes_now(*new) if has_parser else ([], 0, 0)
    if chain and end - start <= LONG and now_chain == chain:
        then = [squash(x) for x in old_lines[start - 1: end]]
        now = [squash(x) for x in new_lines[now_start - 1: now_end]]
        return None if then == now else f"{'.'.join(chain)} was edited"
    then = [squash(x) for x in old_lines[max(0, spot["line"] - 1 - NEAR): spot["line"] + NEAR]]
    now = [squash(x) for x in new_lines[max(0, new[1] - 1 - NEAR): new[1] + NEAR]]
    return None if then == now else f"lines within {NEAR} of it were edited"


def find(code: Code, file: str, text: str) -> list[int]:
    lines = code.lines_now(file) or []
    return [i + 1 for i, line in enumerate(lines) if text in squash(line)]


def relocate(code: Code, spot: dict, old_scope: tuple[list[str], int, int] | None, scopes_now) -> tuple[str, int] | str:
    """(file, line) when exactly one place fits, else why not (a string)."""
    text, file = squash(spot["text"]), spot["file"]
    target = code.renames.get(file, file)
    hits = [(target, n) for n in find(code, target, text)]
    if old_scope is None:  # no --since: the text must be on one line of the file, and nowhere else in the repo's code
        if len(hits) != 1:
            return f"the text is on {len(hits)} lines of {target}" if hits else f"the text is no longer in {target}"
        elsewhere = [f for f in code.code_files() if f != target and find(code, f, text)]
        return hits[0] if not elsewhere else f"the text is also in {elsewhere[0]}: can't tell which without --since"
    chain, start, _ = old_scope
    if chain:
        fits = [h for h in hits if scopes_now(h[0], h[1])[0] == chain]
        if not fits:  # the function may have moved to another file
            name = chain[-1]
            for other in code.code_files():
                if other == target or other.rsplit(".", 1)[-1] != file.rsplit(".", 1)[-1]:
                    continue
                for n in find(code, other, text):
                    if scopes_now(other, n)[0][-1:] == [name]:
                        fits.append((other, n))
        if len(fits) > 1:  # same function, several equal lines: keep the step's place within the function
            offset = spot["line"] - start
            fits = [h for h in fits if h[1] - scopes_now(h[0], h[1])[1] == offset] or fits
        if len(fits) == 1:
            return fits[0]
        return (f"{len(fits)} places in {'.'.join(chain)} hold the text" if fits else
                f"the text is no longer in {'.'.join(chain)}" + (" (the function is gone)" if not hits else ""))
    # outside any function at --since: stay outside any function now
    fits = [h for h in hits if not scopes_now(h[0], h[1])[0]]
    if len(fits) > 1:
        old_lines = code.lines_then(file) or []
        before = squash(old_lines[spot["line"] - 2]) if spot["line"] >= 2 and len(old_lines) >= spot["line"] - 1 else None
        fits = [h for h in fits if before is not None and h[1] >= 2 and squash((code.lines_now(h[0]) or [""])[h[1] - 2]) == before] or fits
    return fits[0] if len(fits) == 1 else (f"the text is on {len(fits)} module-level lines" if fits else "the text is no longer at module level")


def run(flows: pathlib.Path, repo: pathlib.Path, since: str | None, write: bool) -> dict:
    verify.load(flows, repo)
    groups = [g for g in verify.GROUPS if not g.startswith("_") and (flows / f"{g}.json").exists()]
    traces_by_group = {g: json.loads((flows / f"{g}.json").read_text())["traces"] for g in groups}
    code = Code(repo, since)
    found = list(spots(traces_by_group))

    # Function ranges, then and now, in one parser pass each.
    then_wanted: dict[str, set[int]] = {}
    if since:
        for _, _, _, spot in found:
            if code.lines_then(spot["file"]) is not None:
                then_wanted.setdefault(spot["file"], set()).add(spot["line"])
    then_scopes = symbols.enclosing(code.old_root, {f: sorted(ls) for f, ls in then_wanted.items()}) if since else {}
    now_cache: dict[str, dict[int, tuple[list[str], int, int]]] = {}

    def scopes_now(file: str, line: int) -> tuple[list[str], int, int]:
        if line not in now_cache.get(file, {}):
            lines = code.lines_now(file) or []
            # one parser pass per file covering every line it has, cached
            now_cache[file] = symbols.enclosing(repo, {file: list(range(1, len(lines) + 1))}).get(file, {}) if lines else {}
            now_cache[file].setdefault(line, ([], 0, 0))
        return now_cache[file].get(line, ([], 0, 0))

    results = []
    for group, trace, where, spot in found:
        file, line, text = spot["file"], spot["line"], squash(spot["text"])
        lines = code.lines_now(file)
        old_scope = then_scopes.get(file, {}).get(line) if since else None
        if since and old_scope is None and code.lines_then(file) is not None and not (symbols.PY.search(file) or symbols.TS.search(file)):
            old_scope = ([], 0, 0)  # SQL, JSON...: no functions; module level
        old_lines = code.lines_then(file) if since else None
        if since and not (old_lines and 1 <= line <= len(old_lines) and text in squash(old_lines[line - 1])):
            old_scope = None  # the step wasn't good at --since either (still broken from before): text-only rule
        row = {"group": group, "trace": trace["id"], "where": where, "file": file, "line": line}
        mapped = code.follow(file, line) if since and old_scope is not None else None
        if mapped and mapped != (file, line):
            row.update(status="re-pointed", file=mapped[0], line=mapped[1], moved_from=f"{file}:{line}")
            new = mapped
        elif mapped or (not since or old_scope is None) and lines and 1 <= line <= len(lines) and text in squash(lines[line - 1]):
            row["status"] = "confirmed"
            new = (file, line)
        else:
            got = relocate(code, spot, old_scope, scopes_now if (symbols.PY.search(file) or symbols.TS.search(file)) else (lambda f, n: ([], 0, 0)))
            if isinstance(got, str):
                row.update(status="broken", why=got)
                results.append(row)
                continue
            new = got
            if new == (file, line):
                row["status"] = "confirmed"
            else:
                row.update(status="re-pointed", file=new[0], line=new[1], moved_from=f"{file}:{line}")
        if since and old_scope is not None and where != "why":  # a why is a quote, not a claim about the code
            row_changed = edited(code, spot, old_scope, new, scopes_now)
            if row_changed:
                row["changed"] = row_changed
        results.append(row)

    if write:
        moved = [r for r in results if r["status"] == "re-pointed"]
        broken_traces = {(r["group"], r["trace"]) for r in results if r["status"] == "broken"}
        for group in sorted({r["group"] for r in moved}):
            traces = traces_by_group[group]
            marks_path = review.review_path(group) if (verify.HERE / f"{group}.review.json").exists() else None
            marks = json.loads(marks_path.read_text()) if marks_path else None
            current = {t["id"] for t in traces if marks and (marks["traces"].get(t["id"]) or {}).get("sha") == review.fingerprint(t)}
            by_trace = {}
            for r in (r for r in moved if r["group"] == group):
                by_trace.setdefault(r["trace"], []).append(r)
            for trace in traces:
                rows = by_trace.get(trace["id"])
                if not rows:
                    continue
                for r in rows:
                    if r["where"] == "why":
                        trace["why"]["source"] = f"{r['file']}:{r['line']}"
                        continue
                    spot = trace["failure"] if r["where"] == "failure" else trace["steps"][int(r["where"].split()[1]) - 1]
                    spot["file"], spot["line"] = r["file"], r["line"]
                if trace["id"] in current and (group, trace["id"]) not in broken_traces:
                    mark = marks["traces"][trace["id"]]
                    mark["sha"] = review.fingerprint(trace)
                    mark["repointed"] = (f"{len(rows)} line{'s' if len(rows) > 1 else ''} moved by repoint.py on "
                                         f"{datetime.date.today().isoformat()}; the text the reviewer read is unchanged")
            (flows / f"{group}.json").write_text(json.dumps({"traces": traces}, indent=1, ensure_ascii=False) + "\n")
            if marks:
                marks_path.write_text(json.dumps(marks, indent=1, ensure_ascii=False))

    # Steps flagged "changed" by an earlier run stay flagged until someone rewrites what they `does`.
    previous = json.loads((flows / "stale.json").read_text()) if (flows / "stale.json").exists() else {}
    by_key = {(r["trace"], r["where"]): r for r in results}
    spot_of = {(trace["id"], where): spot for _, trace, where, spot in found}
    for old in previous.get("steps", []):
        key = (old["trace"], old["where"])
        row, spot = by_key.get(key), spot_of.get(key)
        if old.get("changed") and row and spot and not row.get("changed") and row["status"] != "broken" \
                and old.get("does") == digest(spot.get("does", "")):
            row["changed"] = old["changed"] + ("" if old["changed"].endswith("(an earlier run)") else " (an earlier run)")
        # Reread by a person or the PR's agent (check_traces.py --reread) and still true: not flagged again for the
        # same edit, as long as the step's words are the ones that were reread.
        if old.get("reread") and row and spot and row["status"] != "broken" and old.get("does") == digest(spot.get("does", "")):
            row.pop("changed", None)
            row.update(reread=old["reread"], does=old["does"])
    for row in results:
        if row.get("changed"):
            row["does"] = digest(spot_of[(row["trace"], row["where"])].get("does", ""))

    head = git(repo, "rev-parse", "HEAD").strip()
    counts = {s: sum(r["status"] == s for r in results) for s in ("confirmed", "re-pointed", "broken")}
    counts["changed"] = sum(bool(r.get("changed")) for r in results)
    need = sorted({r["group"] for r in results if r["status"] == "broken" or r.get("changed")})
    report = {"at": head, "since": since, "written": write, "counts": counts, "patch": need,
              "steps": [r for r in results if r["status"] != "confirmed" or r.get("changed") or r.get("reread")]}
    (flows / "stale.json").write_text(json.dumps(report, indent=1) + "\n")
    config_path = flows / "atlas.config.json"
    # The traces are good at HEAD when nothing is broken, and every move is saved. After a --write, the re-pointed
    # steps are at HEAD too, so the next run starts from here; steps still broken fall back to the text-only rule.
    if write or (not counts["broken"] and not counts["re-pointed"]):
        config = json.loads(config_path.read_text()) if config_path.exists() else {}
        config["checked_at"] = head
        config_path.write_text(json.dumps(config, indent=1) + "\n")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--since", help="the commit the traces were last good at (default: checked_at in atlas.config.json)")
    ap.add_argument("--write", action="store_true", help="save re-pointed steps (and carry their traces' reviews)")
    ap.add_argument("--json", type=pathlib.Path, help="also write the full report here")
    ap.add_argument("--list", type=int, default=12, help="list at most this many broken and changed steps")
    args = ap.parse_args()
    flows, repo = args.flows.resolve(), args.repo.resolve()
    config_path = flows / "atlas.config.json"
    since = args.since or (json.loads(config_path.read_text()).get("checked_at") if config_path.exists() else None)
    if since:
        since = git(repo, "rev-parse", since).strip()
    report = run(flows, repo, since, args.write)
    c = report["counts"]
    print(f"repoint{' (since ' + since[:12] + ')' if since else ' (no --since: text matches only, no edit check)'}: "
          f"{c['confirmed']} confirmed, {c['re-pointed']} re-pointed{'' if args.write else ' (not saved: --write)'}, "
          f"{c['broken']} broken, {c['changed']} changed")
    for status in ("broken", "changed"):
        rows = [r for r in report["steps"] if (r["status"] == "broken" if status == "broken" else r.get("changed"))]
        for r in rows[: args.list]:
            print(f"  {status}: {r['trace']} {r['where']} at {r['file']}:{r['line']}: {r.get('why') or r.get('changed')}")
        if len(rows) > args.list:
            print(f"  … {len(rows) - args.list} more {status} (stale.json has them all)")
    print(f"groups needing a patch run: {', '.join(report['patch']) or 'none'} -> {flows / 'stale.json'}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1))
    sys.exit(1 if c["broken"] else 0)


if __name__ == "__main__":
    main()
