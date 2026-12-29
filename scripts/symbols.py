#!/usr/bin/env python3
"""Tag each trace step with the function it sits in, and join it to a graphify graph.

Usage: python symbols.py --repo <repo> --flows <flows> [--graph <graph.json>] [--sample 30] [--json <out>]

For every step with a file and line it finds the innermost named function, method or class around that line:
  - Python: the `ast` module (exact start and end lines; decorators count as part of their function);
  - TypeScript / JavaScript: the TypeScript parser, through ts_symbols.mjs (needs `cd checks && npm install`);
  - anything else, or when the TypeScript parser is missing: graphify's nearest preceding symbol, marked `nearest`.
Then it takes the symbol's id from graphify's graph.json when graphify has that symbol (it has none for handlers
inside React components, so those keep a name and an empty id).

Each step gets:
  symbol       "Handler.do_POST", "Home.submit", "build_problem", or "(module)" for code outside any function
  symbol_id    graphify's node id, or "" when graphify has no node for it (or no graph was given)
  symbol_conf  "exact" (from a parser) or "nearest" (graphify's nearest preceding symbol: a guess)
Steps in files with no symbols (SQL, JSON, shell, Markdown) get no tag.

The command line prints how many steps got a symbol and an id, and with --sample a random set of steps beside the
line they cite, for a person to check by hand. build_map.py calls tag() itself when a graph is there.
"""
from __future__ import annotations

import argparse
import ast
import bisect
import json
import pathlib
import random
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
PY = re.compile(r"\.pyi?$")
TS = re.compile(r"\.(ts|tsx|mts|cts|js|jsx|mjs|cjs)$")
MODULE = "(module)"


# ---------------------------------------------------------------- graphify

def load_graph(path: pathlib.Path | None) -> dict | None:
    """graphify's graph.json, checked for the fields this script reads. None when there's no file."""
    if not path or not path.is_file():
        return None
    graph = json.loads(path.read_text())
    if not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("links", graph.get("edges")), list):
        sys.exit(f"{path}: not a graphify graph (no nodes and links); graphify 0.9.x writes them")
    for node in graph["nodes"][:50]:
        if "id" not in node or "label" not in node:
            sys.exit(f"{path}: graph nodes have no id/label; is this graphify 0.9.x?")
    graph.setdefault("links", graph.get("edges", []))
    return graph


def bare(label: str) -> str:
    """graphify's label for a symbol, without its decorations: ".do_POST()" -> "do_POST"."""
    return label.strip().lstrip(".").removesuffix("()")


def line_of(node: dict) -> int | None:
    found = re.match(r"L(\d+)", str(node.get("source_location", "")))
    return int(found.group(1)) if found else None


class Graph:
    """graphify's symbols by file: for ids, and for the nearest-preceding fallback."""

    def __init__(self, graph: dict | None):
        self.by_file: dict[str, list[tuple[int, str, str]]] = {}
        if not graph:
            return
        for node in graph["nodes"]:
            line = line_of(node)
            if node.get("_callable") and node.get("source_file") and line:
                self.by_file.setdefault(node["source_file"], []).append((line, bare(node["label"]), node["id"]))
        for symbols in self.by_file.values():
            symbols.sort()

    def id_for(self, file: str, name: str, start: int) -> str:
        """The node for `name` in `file`: the one starting on `start` (or a line or two off, for decorators and
        `export`), else the only one with that name in the file."""
        same = [s for s in self.by_file.get(file, []) if s[1] == name]
        close = [s for s in same if abs(s[0] - start) <= 2]
        if close:
            return min(close, key=lambda s: abs(s[0] - start))[2]
        return same[0][2] if len(same) == 1 else ""

    def nearest(self, file: str, line: int) -> tuple[str, str] | None:
        symbols = self.by_file.get(file, [])
        at = bisect.bisect_right([s[0] for s in symbols], line) - 1
        return (symbols[at][1], symbols[at][2]) if at >= 0 else None


# ---------------------------------------------------------------- parsers

def python_scopes(text: str) -> list[tuple[int, int, list[str]]]:
    """(start, end, names from the outside in) for every def and class, decorators included."""
    scopes = []

    def visit(node: ast.AST, chain: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                scopes.append((start, child.end_lineno or child.lineno, chain + [child.name], child.lineno))
                visit(child, chain + [child.name])
            else:
                visit(child, chain)

    visit(ast.parse(text), [])
    return scopes


def python_enclosing(repo: pathlib.Path, file: str, lines: list[int]) -> dict[int, tuple[list[str], int, int]]:
    """line -> (names from the outside in, the def's line, its last line); ([], 0, 0) at module level."""
    try:
        scopes = python_scopes((repo / file).read_text())
    except (OSError, SyntaxError, ValueError):
        return {}
    answer = {}
    for line in lines:
        inside = [s for s in scopes if s[0] <= line <= s[1]]
        best = max(inside, key=lambda s: len(s[2]), default=None)
        answer[line] = (best[2], best[3], best[1]) if best else ([], 0, 0)
    return answer


def ts_enclosing(repo: pathlib.Path, wanted: dict[str, list[int]]) -> dict[str, dict[int, tuple[list[str], int, int]]] | None:
    """Every wanted file's lines through ts_symbols.mjs; None when node or the TypeScript parser isn't there."""
    if not wanted:
        return {}
    run = subprocess.run(["node", str(HERE / "ts_symbols.mjs")], input=json.dumps({"root": str(repo), "files": wanted}),
                         capture_output=True, text=True)
    if run.returncode:
        if "Cannot find module" in run.stderr:
            return None
        sys.exit(f"ts_symbols.mjs failed:\n{run.stderr[-2000:]}")
    found = json.loads(run.stdout)
    return {file: {int(line): (spot["path"], spot["start"], spot.get("end", spot["start"])) for line, spot in answer.items() if line != "error"}
            for file, answer in found.items() if "error" not in answer}


def enclosing(repo: pathlib.Path, wanted: dict[str, list[int]]) -> dict[str, dict[int, tuple[list[str], int, int]]]:
    """For each file's lines: (names from the outside in, the scope's first line, its last line), from a parser.
    Files with no parser here (or no TypeScript parser installed) are left out."""
    found = {f: python_enclosing(repo, f, ls) for f, ls in wanted.items() if PY.search(f)}
    ts = {f: ls for f, ls in wanted.items() if TS.search(f)}
    ts_found = ts_enclosing(repo, ts)
    if ts_found is None:
        print("symbols: no TypeScript parser (cd checks && npm install); TypeScript steps use graphify's nearest symbol",
              file=sys.stderr)
    else:
        found.update(ts_found)
    return found


# ---------------------------------------------------------------- tagging

def code_steps(traces: list[dict]):
    """Every step (and failure answer) with a file and a line."""
    for trace in traces:
        for step in trace.get("steps", []):
            if step.get("file") and isinstance(step.get("line"), int):
                yield trace, step
        failure = trace.get("failure")
        if isinstance(failure, dict) and failure.get("file") and isinstance(failure.get("line"), int):
            yield trace, failure


def tag(traces: list[dict], repo: pathlib.Path, graph: dict | None) -> dict:
    """Add symbol, symbol_id and symbol_conf to every step in place. Returns counts for a report."""
    index = Graph(graph)
    py: dict[str, set[int]] = {}
    ts: dict[str, set[int]] = {}
    for _, step in code_steps(traces):
        if PY.search(step["file"]):
            py.setdefault(step["file"], set()).add(step["line"])
        elif TS.search(step["file"]):
            ts.setdefault(step["file"], set()).add(step["line"])
    found = enclosing(repo, {f: sorted(ls) for f, ls in {**py, **ts}.items()})
    counts = {"steps": 0, "code steps": 0, "tagged": 0, "with id": 0, "nearest": 0, "module": 0}
    for _, step in code_steps(traces):
        counts["steps"] += 1
        for key in ("symbol", "symbol_id", "symbol_conf"):
            step.pop(key, None)
        file, line = step["file"], step["line"]
        parsed = found.get(file, {}).get(line)
        if PY.search(file) or TS.search(file):
            counts["code steps"] += 1
        if parsed is not None:
            chain, start, _ = parsed
            step["symbol"] = ".".join(chain) if chain else MODULE
            step["symbol_id"] = index.id_for(file, chain[-1], start) if chain else ""
            step["symbol_conf"] = "exact"
            counts["module"] += not chain
        elif (guess := index.nearest(file, line)):
            step["symbol"], step["symbol_id"], step["symbol_conf"] = guess[0], guess[1], "nearest"
            counts["nearest"] += 1
        else:
            continue
        counts["tagged"] += 1
        counts["with id"] += bool(step["symbol_id"])
    return counts


def load_traces(flows: pathlib.Path) -> list[dict]:
    groups = json.loads((flows / "groups.json").read_text())
    traces = []
    for group in (g for g in groups if not g.startswith("_")):
        path = flows / f"{group}.json"
        if path.exists():
            traces += json.loads(path.read_text())["traces"]
    return traces


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--graph", type=pathlib.Path, help="graphify's graph.json (default: <repo>/graphify-out/graph.json if it exists)")
    ap.add_argument("--sample", type=int, default=0, help="print this many random code steps for a hand check")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--json", type=pathlib.Path, help="write every tagged step here")
    args = ap.parse_args()
    repo = args.repo.resolve()
    graph = load_graph(args.graph or repo / "graphify-out/graph.json")
    traces = load_traces(args.flows)
    counts = tag(traces, repo, graph)
    code = counts["code steps"] or 1
    print(f"symbols: {counts['tagged']} of {counts['steps']} steps tagged ({counts['code steps']} in code files, "
          f"{100 * min(counts['tagged'], counts['code steps']) / code:.0f}% of those); {counts['with id']} with a graphify id; "
          f"{counts['module']} at module level; {counts['nearest']} by graphify's nearest symbol (a guess)"
          + ("" if graph else "; no graph, so no ids"))
    rows = [{"trace": t["id"], "file": s["file"], "line": s["line"], "symbol": s.get("symbol"), "symbol_id": s.get("symbol_id"),
             "symbol_conf": s.get("symbol_conf"), "text": s.get("text", "")} for t, s in code_steps(traces)]
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1))
    if args.sample:
        picks = random.Random(args.seed).sample([r for r in rows if r["symbol"]], min(args.sample, sum(1 for r in rows if r["symbol"])))
        for r in picks:
            print(f"{r['file']}:{r['line']}  ->  {r['symbol']}  [{r['symbol_conf']}{', ' + r['symbol_id'] if r['symbol_id'] else ', no id'}]")
            print(f"    {r['text'][:110]}")


if __name__ == "__main__":
    main()
