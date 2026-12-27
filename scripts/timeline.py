"""One frame per first-parent commit: how the repo's Atlas map looked after it, for the time-lapse player.

Usage:
  python timeline.py --atlas <atlas clone> --repo <repo> [--flows <flows dir>] [--out <dir>/timeline.json]

Reads the history Atlas's own build already places on the map (every changed file with its status and
box, and the import arrows each commit added or removed), from the first commit to today. Today's
layout stays fixed; each frame says which of today's boxes exist yet. Writes:

  {"repo": "...", "head": "<sha>", "frames": [
    {"i": 0, "sha": "1a2b3c4", "date": "...", "author": "...", "title": "<PR title or subject>", "pr": 57,
     "files_born": ["f:web/a.ts"], "files_gone": [], "alive": {"<leaf box>": 3},
     "changed": {"<leaf box>": {"add": 120, "del": 4, "files": 3}}, "born": ["<leaf box>"], "emptied": [],
     "arrows_add": [["f:a", "f:b"]], "arrows_del": [], "flows_born": ["<trace id>"],
     "files": 15, "lines": 2210, "boxes": 4}]}

`alive` counts code files per leaf box (the box that directly holds files). A file that no longer exists
counts in the box Atlas's globs give it. `arrows_*` are file-to-file and cumulative: the player keeps a
set. Arrows today's map has that no import explains (hand-drawn links, framework fetch arrows) appear
once both ends exist. With --flows, a trace is born at the first frame where every file its steps name
exists (any file, on the map or not); the trace still shows today's lines.

It checks itself: after the last frame, the files alive must be exactly today's files on the map, every
replayed arrow must be one of today's, and every file's line count must match. Any mismatch stops it.
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import subprocess
import sys
import tempfile

# Code files as Atlas counts them (it leaves out TypeScript declarations, and Apex outside classes/ and triggers/).
CODE = re.compile(r"\.(ts|tsx|mts|cts|js|jsx|mjs|cjs|py|java|kt|go|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|ipp|cls|trigger)$")
APEX = {".cls": "classes", ".trigger": "triggers"}


def is_code(path: str) -> bool:
    suffix = pathlib.PurePosixPath(path).suffix
    if not CODE.search(path) or path.endswith(".d.ts"):
        return False
    return suffix not in APEX or APEX[suffix] in path.split("/")[:-1]


PR = re.compile(r"^Merge pull request #(\d+)")


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def atlas_data(atlas: pathlib.Path, repo: pathlib.Path) -> dict:
    """Build the map with all of history into a scratch folder and read the page's data."""
    with tempfile.TemporaryDirectory() as scratch:
        out = pathlib.Path(scratch) / "atlas.html"
        run = subprocess.run(["node", str(atlas / "skills/atlas/build.mjs"), str(repo / ".atlas/model.json"), "--commits", "1000000",
                              "--no-diffs", "--no-source", "--out", str(out)], capture_output=True, text=True)
        if run.returncode:
            sys.exit(f"the Atlas build failed:\n{run.stderr or run.stdout}")
        found = re.search(r"const DATA=(\{.*?\})</script>", out.read_text(), re.S)
        if not found:
            sys.exit("no map data in Atlas's page; is this Atlas commit 1c027e4 or close to it?")
        return json.loads(found.group(1))


def first_parent_log(repo: pathlib.Path) -> list[dict]:
    """Oldest first: sha, PR title (the merge body's first line), and every path change, for file existence."""
    log = git(repo, "log", "--first-parent", "--diff-merges=first-parent", "-M", "--reverse", "--name-status",
              "--format=%x1e%H%x1f%aN%x1f%aE%x1f%s%x1f%b%x1f")
    commits = []
    for record in log.split("\x1e")[1:]:
        sha, name, email, subject, body, changes = record.split("\x1f", 5)
        match = PR.match(subject)
        title = next((line.strip() for line in body.split("\n") if line.strip()), "") if match else ""
        paths = [line.split("\t") for line in changes.strip().split("\n") if "\t" in line]
        commits.append({"sha": sha, "title": title or subject, "pr": int(match.group(1)) if match else None, "paths": paths,
                        "name": name, "who": person(email)})
    # One spelling per person: the name they used most recently (git's .mailmap is already applied by %aN).
    latest = {c["who"]: c["name"] for c in commits}
    for c in commits:
        c["author"] = latest[c["who"]]
    return commits


NOREPLY = re.compile(r"^(?:\d+\+)?([^@]+)@users\.noreply\.github\.com$", re.I)


def person(email: str) -> str:
    """Who an email belongs to: GitHub's noreply forms (123+user@... and user@...) are the same person."""
    found = NOREPLY.match(email.strip())
    return "github:" + found.group(1).lower() if found else email.strip().lower()


def trace_files(flows: pathlib.Path) -> dict[str, set[str]]:
    groups = json.loads((flows / "groups.json").read_text())
    files = {}
    for group in (g for g in groups if not g.startswith("_")):
        path = flows / f"{group}.json"
        if path.exists():
            for trace in json.loads(path.read_text())["traces"]:
                files[trace["id"]] = {s["file"] for s in trace["steps"]}
    return files


def glob_re(pattern: str) -> re.Pattern:
    """Atlas's glob: ** crosses folders, * and ? stay inside one."""
    text = re.sub(r"[.+^${}()|[\]\\]", lambda m: "\\" + m.group(0), pattern)
    text = re.sub(r"\*\*/?", "\0", text).replace("*", "[^/]*").replace("?", "[^/]").replace("\0", ".*")
    return re.compile("^" + text + "$")


THIRD_PARTY = {"node_modules", "venv", ".venv", "site-packages", "vendor", "Pods", ".gradle", "testdata"}


def skipper(model: dict):
    """The files Atlas leaves off the map, as its build decides (hidden or third-party folders, `exclude`)."""
    excludes = [glob_re(g) for g in model.get("exclude", [])]

    def skipped(path: str) -> bool:
        parts = path.split("/")
        for i, name in enumerate(parts):
            sub, last = "/".join(parts[: i + 1]), i == len(parts) - 1
            if name.startswith(".") or (not last and name in THIRD_PARTY):
                return True
            if any(r.match(sub) or (not last and r.match(sub + "/")) for r in excludes):
                return True
        return False
    return skipped


def build(data: dict, log: list[dict], traces: dict[str, set[str]], model: dict | None = None,
          repo: pathlib.Path | None = None) -> list[dict]:
    skipped = skipper(model or {})

    def lines_at(sha: str, path: str) -> int:
        """Lines of a file at a commit: for a file that arrives on the map by a rename from off the map."""
        if repo is None:
            return 0
        text = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{path}"], capture_output=True, text=True).stdout
        return text.count("\n") + (1 if text and not text.endswith("\n") else 0)
    commits = data["history"]["commits"]
    if [c["h"] for c in commits] != [c["sha"] for c in log]:
        sys.exit("Atlas's history and git's first-parent log disagree; is the repo shallow, or the map built from another clone?")
    nodes = {n["id"]: n for n in data["nodes"]}
    leaf = lambda node: nodes[node]["parent"] if nodes.get(node, {}).get("kind") == "file" else node  # noqa: E731
    # A box on today's map that holds files but no file boxes (Atlas draws no box for a stylesheet, say): the files
    # Atlas files under it, code or not, are what make it appear. A box that has file boxes still waits for its code.
    has_files = {n["parent"] for n in data["nodes"] if n["kind"] == "file"}
    bare = {n["id"] for n in data["nodes"] if n["kind"] not in ("file", "table", "external", "actor") and n["id"] not in has_files
            and not any(m.get("parent") == n["id"] for m in data["nodes"])}
    counted = lambda f: (is_code(f["p"]) or f["n"] in bare) and not skipped(f["p"])  # noqa: E731
    today = {(e["s"], e["t"]) for e in data["edges"] if e["s"].startswith("f:") and e["t"].startswith("f:")}
    alive: dict[str, str] = {}           # code file path -> the node it sits in
    lines: collections.Counter = collections.Counter()
    exists: set[str] = set()             # every path, code or not (for flows)
    arrows: set[tuple[str, str]] = set()
    counts_before: collections.Counter = collections.Counter()
    seen_boxes: set[str] = set()
    flows_left = dict(traces)
    frames = []
    for i, (c, g) in enumerate(zip(commits, log)):
        born_files, gone_files, changed = [], [], collections.defaultdict(lambda: {"add": 0, "del": 0, "files": 0})
        files = [f for f in c["files"] if counted(f)]
        # Renames and deletes first: a commit can move a.js away and add a new a.js in the same step.
        moved = {}
        for f in files:
            if f["st"] in ("R", "D"):
                old = f.get("from") or f["p"]
                gone = alive.pop(old, None)
                if gone and gone.startswith("f:"):
                    gone_files.append(gone)
                if old in lines:
                    moved[old] = lines.pop(old)
                elif f["st"] == "R":  # it was off the map until now: start from its size after the rename, minus this diff
                    moved[old] = lines_at(c["h"], f["p"]) - f["add"] + f["del"]
        for f in files:
            box = leaf(f["n"])
            changed[box]["add"] += f["add"]
            changed[box]["del"] += f["del"]
            changed[box]["files"] += 1
            if f["st"] == "D":
                continue
            if f["p"] not in alive and f["n"].startswith("f:"):
                born_files.append(f["n"])
            alive[f["p"]] = f["n"]
            if is_code(f["p"]):  # files and lines count code only: a stylesheet makes its box appear, nothing more
                lines[f["p"]] += (moved.get(f["from"], 0) if f["st"] == "R" else 0) + f["add"] - f["del"]
        for status, *paths in sorted(g["paths"], key=lambda row: not row[0].startswith(("R", "D"))):
            if status.startswith(("R", "D")):
                exists.discard(paths[0])
            if not status.startswith("D"):
                exists.add(paths[-1])
        is_file = lambda a: a[0].startswith("f:") and a[1].startswith("f:")  # noqa: E731  (arrows of removed files end in a box)
        added = [tuple(a) for a in c["edges"]["add"] if is_file(a) and tuple(a) not in arrows]
        removed = [tuple(a) for a in c["edges"]["del"] if is_file(a) and tuple(a) in arrows]
        arrows |= set(added)
        arrows -= set(removed)
        alive_nodes = set(alive.values())
        for edge in today - arrows:  # arrows imports don't explain: show once both ends exist
            if edge[0] in alive_nodes and edge[1] in alive_nodes:
                arrows.add(edge)
                added.append(edge)
        counts = collections.Counter(leaf(n) for n in alive.values())
        born = sorted(b for b in counts if b not in seen_boxes)
        seen_boxes |= set(counts)
        flows_born = sorted(t for t, files in flows_left.items() if files <= exists)
        for t in flows_born:
            del flows_left[t]
        frames.append({"i": i, "sha": c["sh"], "date": c["d"], "author": g.get("author", c["a"]), "title": g["title"], "pr": g["pr"],
                       "files_born": born_files, "files_gone": gone_files, "alive": dict(sorted(counts.items())),
                       "changed": dict(changed), "born": born, "emptied": sorted(b for b in counts_before if not counts[b]),
                       "arrows_add": [list(a) for a in added], "arrows_del": [list(a) for a in removed],
                       "flows_born": flows_born, "files": sum(1 for p in alive if is_code(p)), "lines": sum(lines.values()),
                       "boxes": len(counts)})
        counts_before = counts

    # Self-check against today's map.
    on_map = {n["path"] for n in data["nodes"] if n["kind"] == "file"}
    code_alive = {p for p in alive if is_code(p)}
    problems = []
    if code_alive != on_map:
        problems.append(f"files after the last frame differ from today's map: missing {sorted(on_map - code_alive)[:5]}, "
                        f"extra {sorted(code_alive - on_map)[:5]}")
    if arrows - today:
        problems.append(f"{len(arrows - today)} replayed arrows aren't on today's map, e.g. {sorted(arrows - today)[:3]}")
    if today - arrows:
        problems.append(f"{len(today - arrows)} of today's arrows never appeared, e.g. {sorted(today - arrows)[:3]}")
    off = [p for p in on_map if abs(lines[p] - nodes["f:" + p]["lines"]) > 1]
    if off:
        problems.append(f"{len(off)} files' line counts don't match today's, e.g. {off[:3]}")
    if flows_left:
        problems.append(f"flows whose files never all existed: {sorted(flows_left)}")
    if problems:
        sys.exit("timeline doesn't add up to today's map:\n  " + "\n  ".join(problems))
    return frames


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--atlas", required=True, type=pathlib.Path, help="the Atlas clone (the folder holding skills/atlas)")
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--flows", type=pathlib.Path, help="flows folder, to mark when each traced flow becomes possible")
    ap.add_argument("--out", type=pathlib.Path, help="default: <repo>/.atlas/timeline.json")
    args = ap.parse_args()
    repo = args.repo.resolve()
    data = atlas_data(args.atlas.resolve(), repo)
    model = json.loads((repo / ".atlas/model.json").read_text())
    frames = build(data, first_parent_log(repo), trace_files(args.flows) if args.flows else {}, model, repo)
    out = args.out or repo / ".atlas/timeline.json"
    out.write_text(json.dumps({"repo": data.get("name", repo.name), "head": frames[-1]["sha"] if frames else "", "frames": frames}))
    last = frames[-1] if frames else {"files": 0, "boxes": 0}
    emptied = sum(len(f["emptied"]) for f in frames)
    cameos = [(f["i"], len(f["flows_born"])) for f in frames if f["flows_born"]]
    print(f"{len(frames)} frames, 0 -> {last['files']} files in {last['boxes']} boxes, {emptied} boxes emptied on the way, "
          f"{sum(1 for f in frames if not f['changed'])} frames change nothing on the map"
          + (f", flows become possible at {cameos}" if cameos else "") + f" -> {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
