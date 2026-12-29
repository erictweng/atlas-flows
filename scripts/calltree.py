#!/usr/bin/env python3
"""What graphify already knows about each entry point: the functions it calls, a few levels down, tests left out.

Usage: python calltree.py --flows <flows> --repo <repo> [--graph <graph.json>] [--depth 3] [--group g]

make_brief.py --graph uses this to write <flows>/calls/<group>.md for every group, so tracers start from the plain
calls (which a parser finds for free) and spend their reading on what graphify can't see: HTTP between the front end
and the server, subprocesses and workers, SQL functions and triggers, events. Prints one group's tree on its own.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import symbols  # noqa: E402
from uncovered import is_test  # noqa: E402

CALLS = ("calls", "indirect_call")
FAN = 12        # callees shown per function; the rest are counted
PER_ENTRY = 45  # lines per entry point


class Tree:
    def __init__(self, repo: pathlib.Path, graph: dict):
        self.repo, self.graph = repo, graph
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.index = symbols.Graph(graph)
        self.callees = collections.defaultdict(set)
        for link in graph["links"]:
            if link.get("relation") in CALLS and link["source"] in self.nodes and self.in_repo(link["target"]):
                self.callees[link["source"]].add(link["target"])

    def in_repo(self, node_id: str) -> bool:
        """A function or class in the repo's own code: not a module (json, threading) and not an exception class."""
        n = self.nodes.get(node_id)
        return bool(n and n.get("source_file") and symbols.line_of(n)
                    and not re.search(r"(Error|Exception)$", symbols.bare(n["label"])))

    def label(self, node_id: str) -> str:
        n = self.nodes[node_id]
        return f"{symbols.bare(n['label'])}  {n.get('source_file')}:{symbols.line_of(n)}"

    def start_of(self, file: str, line: int) -> str | None:
        """The graphify node for the function the entry point's line sits in."""
        scope = symbols.enclosing(self.repo, {file: [line]}).get(file, {}).get(line)
        if scope is not None:  # a parser read the file: trust it, even when the line is at module level
            return self.index.id_for(file, scope[0][-1], scope[1]) if scope[0] else None
        near = self.index.nearest(file, line)
        return near[1] if near else None

    def lines_for(self, start: str, depth: int) -> list[str]:
        out, seen = [], {start}

        def walk(node_id: str, level: int) -> None:
            mine = sorted((c for c in self.callees.get(node_id, ()) if not is_test(self.nodes[c].get("source_file", ""))),
                          key=lambda c: (self.nodes[c].get("source_file", ""), symbols.line_of(self.nodes[c]) or 0))
            for c in mine[:FAN]:
                if len(out) >= PER_ENTRY:
                    return
                again = c in seen
                out.append("  " * level + f"-> {self.label(c)}" + ("  (shown above)" if again else ""))
                if not again and level < depth:
                    seen.add(c)
                    walk(c, level + 1)
            if len(mine) > FAN:
                out.append("  " * level + f"-> and {len(mine) - FAN} more")

        walk(start, 1)
        if len(out) >= PER_ENTRY:
            out.append(f"  (cut at {PER_ENTRY} lines)")
        return out


def group_text(tree: Tree, flows: pathlib.Path, group: str, depth: int) -> str:
    entries = {e["id"]: e for e in json.loads((flows / "entries.json").read_text())}
    body = json.loads((flows / "groups.json").read_text())[group]
    out = [f"# Known calls for `{group}` (from graphify, depth {depth}, tests left out)", "",
           "Plain function calls a parser found. Confirm each one you use by reading its line; the hops listed as"
           " missing below are yours to find.", ""]
    for entry_id in body["entries"]:
        e = entries.get(entry_id)
        if not e or not e.get("file"):
            continue
        out.append(f"## {entry_id}  ({e['file']}:{e.get('line')})")
        start = tree.start_of(e["file"], int(e.get("line") or 1))
        tree_lines = tree.lines_for(start, depth) if start else []
        if not start:
            out.append("graphify has no function here.")
        else:
            out.append(tree.label(start))
            out += tree_lines or ["  graphify sees no calls from here (look for HTTP, subprocess, SQL or events)"]
        out.append("")
    return "\n".join(out)


def write_all(flows: pathlib.Path, repo: pathlib.Path, graph: dict, depth: int = 3) -> list[pathlib.Path]:
    tree = Tree(repo, graph)
    folder = flows / "calls"
    folder.mkdir(exist_ok=True)
    groups = [g for g in json.loads((flows / "groups.json").read_text()) if not g.startswith("_")]
    written = []
    for group in groups:
        path = folder / f"{group}.md"
        path.write_text(group_text(tree, flows, group, depth))
        written.append(path)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--graph", type=pathlib.Path)
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--group")
    args = ap.parse_args()
    repo = args.repo.resolve()
    graph = symbols.load_graph(args.graph or repo / "graphify-out" / "graph.json")
    if not graph:
        sys.exit("no graphify graph (graphify update . in the repo, or --graph)")
    if args.group:
        print(group_text(Tree(repo, graph), args.flows.resolve(), args.group, args.depth))
    else:
        for path in write_all(args.flows.resolve(), repo, graph, args.depth):
            print(path)


if __name__ == "__main__":
    main()
