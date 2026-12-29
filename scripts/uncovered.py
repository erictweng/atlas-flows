#!/usr/bin/env python3
"""What the map doesn't cover: unplaced files (with a suggested box for each folder), new folders, and busy
functions no flow passes through. Prints a short report; changes nothing.

Usage: python uncovered.py --atlas <atlas> --repo <repo> [--model <model.json>] [--flows <flows>] [--graph <graph.json>]
                           [--since <commit>] [--busy 3] [--all] [--json <out>]

  unplaced      code files no box's `paths` claim, as Atlas's own build decides (it already applies the model's
                `exclude`). Files matching the ignore list below are counted but not listed; --all lists them.
  suggestions   for each folder of unplaced files, a leaf box to paste into the model: an id, a name (from graphify's
                community for those files when a graph is given, else the folder's name), `paths`, and the box it
                most likely belongs in (the one holding the folder's nearest neighbours). Never written to the model.
  new folders   with --since: folders that hold code now and held none at that commit (the shallowest of each).
  busy          with --graph and --flows: functions called from more than --busy other files (tests left out) that no
                traced step sits in (symbols.py tags the steps) or calls. Shared code a flow may be missing.

--model defaults to <repo>/.atlas/model.json; pass an older one to see what it misses on today's code.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import symbols  # noqa: E402

# Not worth a box on a flow map: configs, migrations, CI, hooks, docs and tests (Atlas's own exclude may miss them).
IGNORE = [re.compile(p) for p in (
    r"(^|/)migrations?/", r"^supabase/", r"(^|/)\.[^/]+/",                       # migrations, dot-folders (.github, .husky)
    r"(^|/)[^/]*\.config\.[^/]+$", r"(^|/)(package(-lock)?|tsconfig[^/]*|vercel|compose)\.(json|ya?ml)$",
    r"(^|/)next-env\.d\.ts$", r"(^|/)(docs?|examples?)/", r"\.md$",
)]
TEST = re.compile(r"(^|/)(tests?|__tests__|e2e|spec)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.(test|spec)\.[^/]+$")
CODE = re.compile(r"\.(ts|tsx|mts|cts|js|jsx|mjs|cjs|py|java|kt|go|rs|c|cc|cpp|h|hpp|cls|trigger)$")


def is_test(path: str) -> bool:
    return bool(TEST.search(path))


def ignored(path: str) -> bool:
    return is_test(path) or any(p.search(path) for p in IGNORE)


def walk(node: dict, parents: tuple = ()):
    yield node, parents
    for child in node.get("children", []):
        yield from walk(child, parents + (node,))


def atlas_index(atlas: pathlib.Path, model: dict, repo: pathlib.Path) -> tuple[dict[str, str], list[str]]:
    """Build the model against the repo in a scratch folder: (file -> box, unplaced files), as Atlas decides."""
    with tempfile.TemporaryDirectory() as scratch:
        folder = pathlib.Path(scratch)
        (folder / "model.json").write_text(json.dumps(dict(model, repo=str(repo))))
        run = subprocess.run(["node", str(atlas / "skills/atlas/build.mjs"), str(folder / "model.json"), "--no-history",
                              "--no-source", "--summary", "--out", str(folder / "atlas.html")], capture_output=True, text=True)
        if run.returncode:
            sys.exit(f"the Atlas build failed:\n{run.stderr or run.stdout}")
        unplaced, current = [], None
        for line in run.stdout.split("\n"):
            if line.startswith("  ") and current == "unplaced":
                unplaced.append(line.strip())
            elif not line.startswith("  "):
                current = "unplaced" if line.startswith("unplaced") else None
        return json.loads((folder / "index.json").read_text()), unplaced


def folder_of(path: str) -> str:
    return str(pathlib.PurePosixPath(path).parent)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def suggest(unplaced: list[str], index: dict[str, str], model: dict, graph: dict | None) -> list[dict]:
    """One leaf box per folder of unplaced files."""
    boxes = {n["id"]: (n, parents) for n, parents in walk(model["root"])}
    community: dict[str, list[str]] = collections.defaultdict(list)
    for node in (graph or {}).get("nodes", []):
        if node.get("source_file") and node.get("community_name"):
            community[node["source_file"]].append(node["community_name"])
    out = []
    by_folder: dict[str, list[str]] = collections.defaultdict(list)
    for file in unplaced:
        by_folder[folder_of(file)].append(file)
    for folder, files in sorted(by_folder.items()):
        # The neighbours: placed files under the nearest ancestor folder that has any. Their boxes' parent is the
        # container this folder most likely belongs in.
        parent_box, near = None, folder
        while True:
            prefix = "" if near in ("", ".") else near + "/"
            owners = collections.Counter(box for f, box in index.items() if f.startswith(prefix) and f not in unplaced)
            if owners:
                parents = boxes.get(owners.most_common(1)[0][0], (None, ()))[1]
                parent_box = parents[-1]["id"] if parents else None
                break
            if near in ("", "."):
                break
            near = folder_of(near)
        # graphify's community names are often a file or symbol name ("import_pylearn.py"): use one only when it reads
        # like words, else the folder's name.
        names = [n for n, _ in collections.Counter(n for f in files for n in community.get(f, [])).most_common()
                 if re.fullmatch(r"[A-Za-z]+( [A-Za-z]+)+", n)]
        name = names[0] if names else pathlib.PurePosixPath(folder).name.replace("_", " ").replace("-", " ").title()
        name = " ".join(name.split()[:3])
        out.append({"folder": folder, "files": files, "parent": parent_box,
                    "box": {"id": slug(pathlib.PurePosixPath(folder).name) or "root-files", "name": name,
                            "summary": "TODO: what these files do, in 10 words or fewer", "paths": [f"{folder}/*"]}})
    return out


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def new_folders(repo: pathlib.Path, since: str) -> list[str]:
    """Folders holding code now that held none at `since`; only the shallowest of each new subtree."""
    def code_folders(ref: str) -> set[str]:
        found = set()
        for path in git(repo, "ls-tree", "-r", "--name-only", ref).split("\n"):
            if CODE.search(path) and not ignored(path):
                parts = path.split("/")[:-1]
                found.update("/".join(parts[: i + 1]) for i in range(len(parts)))
        return found
    then, now = code_folders(since), code_folders("HEAD")
    fresh = sorted(now - then)
    return [f for f in fresh if folder_of(f) in then or folder_of(f) in ("", ".")]


def busy_untraced(graph: dict, traces: list[dict], limit: int) -> list[dict]:
    """Functions called from more than `limit` other files (tests left out) that no traced step sits in or calls.

    Counted by file, not by call: a helper called 15 times inside its own file is local detail, while one called from
    six files is shared machinery a flow probably passes through. Classes and types are left out (graphify counts
    `raise SomeError(...)` and type uses as calls), and so are names under three letters."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    files: dict[str, set[str]] = collections.defaultdict(set)
    for link in graph["links"]:
        if link.get("relation") not in ("calls", "indirect_call"):
            continue
        source, target = nodes.get(link["source"]), nodes.get(link["target"])
        if source and target and source.get("source_file") and not is_test(source["source_file"]) \
                and source["source_file"] != target.get("source_file"):
            files[link["target"]].add(source["source_file"])
    steps = [step for trace in traces for step in trace.get("steps", [])]
    traced = {step["symbol_id"] for step in steps if step.get("symbol_id")}
    # A step in Outer.inner sits in Outer too, whether or not graphify has a node for inner.
    inside = {(step["file"], part) for step in steps if step.get("symbol") for part in step["symbol"].split(".")}
    said = " ".join(step.get("text", "") for step in steps)
    out = []
    for target, callers in files.items():
        node = nodes[target]
        name = symbols.bare(node["label"])
        if len(callers) <= limit or target in traced or (node.get("source_file"), name) in inside or not node.get("_callable") or node.get("_callable_class") \
                or len(name) < 3 or ignored(node.get("source_file", "")):
            continue
        if re.search(rf"(?<![\w.]){re.escape(name)}\s*\(|<{re.escape(name)}\b|\.{re.escape(name)}\s*\(", said):
            continue  # a traced step calls it
        out.append({"symbol": name, "id": target, "file": node["source_file"], "line": symbols.line_of(node),
                    "caller_files": len(callers)})
    return sorted(out, key=lambda r: (-r["caller_files"], r["file"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--atlas", required=True, type=pathlib.Path, help="the Atlas clone (the folder holding skills/atlas)")
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--model", type=pathlib.Path, help="default: <repo>/.atlas/model.json")
    ap.add_argument("--flows", type=pathlib.Path)
    ap.add_argument("--graph", type=pathlib.Path, help="graphify's graph.json (default: <repo>/graphify-out/graph.json if it exists)")
    ap.add_argument("--since", help="a commit: list folders that hold code now and didn't then")
    ap.add_argument("--busy", type=int, default=3, help="'busy' means called from more than this many other files (tests left out)")
    ap.add_argument("--top", type=int, default=15, help="list at most this many busy functions")
    ap.add_argument("--all", action="store_true", help="also list unplaced files the ignore list hides")
    ap.add_argument("--json", type=pathlib.Path, help="write the whole report here")
    args = ap.parse_args()
    repo = args.repo.resolve()
    model = json.loads((args.model or repo / ".atlas/model.json").read_text())
    model.pop("repo", None)
    graph = symbols.load_graph(args.graph or repo / "graphify-out/graph.json")
    if not shutil.which("node"):
        sys.exit("needs node (Atlas's build)")
    index, unplaced = atlas_index(args.atlas.resolve(), model, repo)
    shown = [f for f in unplaced if args.all or not ignored(f)]
    report = {"unplaced": shown, "unplaced_hidden": len(unplaced) - len(shown), "suggestions": suggest(shown, index, model, graph)}

    print(f"unplaced: {len(unplaced)} of {len(index) + len(unplaced)} files are in no box"
          + (f" ({report['unplaced_hidden']} configs, tests, docs or migrations not listed; --all lists them)" if report["unplaced_hidden"] else ""))
    for s in report["suggestions"]:
        where = f"inside {s['parent']}" if s["parent"] else "at the top level"
        print(f"  {s['folder']}/  ({len(s['files'])} files: {', '.join(pathlib.PurePosixPath(f).name for f in s['files'][:4])}"
              f"{' …' if len(s['files']) > 4 else ''})")
        print(f"    suggested box, {where}: {json.dumps(s['box'])}")

    if args.since:
        report["new_folders"] = new_folders(repo, args.since)
        print(f"new folders since {args.since[:12]}: {len(report['new_folders'])}" + "".join(f"\n  {f}/" for f in report["new_folders"]))
    else:
        print("new folders: pass --since <commit> (the commit the map was last built from)")

    if graph and args.flows:
        traces = symbols.load_traces(args.flows)
        symbols.tag(traces, repo, graph)
        report["busy"] = busy_untraced(graph, traces, args.busy)
        print(f"busy functions no flow passes through (called from more than {args.busy} other files, tests left out): {len(report['busy'])}"
              + "".join(f"\n  {b['symbol']}  {b['file']}:{b['line']}  (called from {b['caller_files']} files)" for b in report["busy"][: args.top])
              + (f"\n  … {len(report['busy']) - args.top} more (--json has them all)" if len(report["busy"]) > args.top else ""))
    else:
        print("busy functions: needs --flows and a graphify graph")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
