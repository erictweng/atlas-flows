#!/usr/bin/env python3
"""Ask a code map questions from the command line: short plain-text answers for agents, no HTML read.

Usage: python atlas_query.py --flows <flows> [--repo <repo>] [--graph <graph.json>] [--atlas <atlas>] <command> ...

  flow "<name or words>"        the best-matching flow, step by step: layer, file:line, the function, what it does,
                                how it ends, what happens when it fails, what was skipped, and how sure each step is
  touches <symbol | file[:line]>  every flow that passes through a function (sits in it, or calls it) or a file
  step <file:line>              the traced steps at or near that line, with the step before and after each
  who-calls <symbol> [--depth N]  graphify's callers (tests counted apart), plus the hops only Atlas sees (a step in
                                another file or process that leads into it, like an HTTP call or a subprocess)
  uncovered                     uncovered.py's report: unplaced files, new folders, busy functions no flow touches
  list                          every flow: id, title, entries

--repo, --graph and --atlas are saved in <flows>/atlas.config.json ("query") the first time, so later questions need
only --flows. The graph defaults to <repo>/graphify-out/graph.json. Without one, who-calls can't run and the steps
still get function names, just no ids.

How sure each step is (R6):
  confirmed     its quoted line is on that line now (verify.py's check)
  re-pointed    repoint.py moved it to where its line went (the last repoint run, if it ran at this commit)
  moved to …    repoint.py found where it went, but wasn't run with --write: the step still names the old line
  changed       the code around it was edited since the traces were last good (same): reread what it `does`
  broken        its line is gone: don't rely on this step
and per flow, the second reader's verdict: ok, reviewer-fixed or flagged (with the reviewer's note), or "not
reviewed" / "changed after its review".
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review  # noqa: E402
import symbols  # noqa: E402
import verify  # noqa: E402

LIMIT = 4000
VERDICT_WORDS = {"ok": "ok", "fixed": "reviewer-fixed", "flagged": "flagged"}


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


class Map:
    def __init__(self, flows: pathlib.Path, repo: pathlib.Path, graph_path: pathlib.Path | None):
        self.flows, self.repo = flows, repo
        verify.load(flows, repo)
        self.traces: list[dict] = []
        for group in (g for g in verify.GROUPS if not g.startswith("_")):
            path = flows / f"{group}.json"
            if not path.exists():
                continue
            marks = {}
            if (flows / f"{group}.review.json").exists():
                marks = json.loads((flows / f"{group}.review.json").read_text()).get("traces", {})
            for trace in json.loads(path.read_text())["traces"]:
                mark = marks.get(trace["id"]) or {}
                if mark.get("verdict") in VERDICT_WORDS:
                    current = mark.get("sha") == review.fingerprint(trace)
                    trace["_review"] = (VERDICT_WORDS[mark["verdict"]] if current else "changed after its review") \
                        + (f": {squash(mark.get('note'))}" if mark.get("note") and current else "")
                else:
                    trace["_review"] = "not reviewed"
                trace["_group"] = group
                self.traces.append(trace)
        self.graph = symbols.load_graph(graph_path)
        symbols.tag(self.traces, repo, self.graph)
        self.status_of_steps()

    def status_of_steps(self) -> None:
        """confirmed / broken from the code now; re-pointed / changed from stale.json when it is for this commit."""
        head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        stale = {}
        path = self.flows / "stale.json"
        if path.exists():
            report = json.loads(path.read_text())
            if report.get("at") == head:
                stale = {(r["trace"], r["where"]): r for r in report.get("steps", [])}
        for trace in self.traces:
            for where, spot in self.spots(trace):
                problem = verify.line_problem(where, spot) if spot.get("file") else None
                row = stale.get((trace["id"], where), {})
                if problem and not (spot.get("file") and spot.get("line")):
                    spot["_status"] = ""
                elif problem and row.get("status") == "re-pointed":
                    spot["_status"] = f"moved to {row['file']}:{row['line']} (repoint.py found it; run it with --write to save)"
                elif problem:
                    spot["_status"] = "broken"
                elif row.get("changed"):
                    spot["_status"] = f"changed ({row['changed']})"
                elif row.get("status") == "re-pointed":
                    spot["_status"] = f"re-pointed from {row['moved_from']}"
                else:
                    spot["_status"] = "confirmed"

    @staticmethod
    def spots(trace: dict):
        for i, step in enumerate(trace.get("steps", [])):
            yield f"step {i + 1}", step
        if isinstance(trace.get("failure"), dict):
            yield "failure", trace["failure"]


def where(spot: dict) -> str:
    if not spot.get("file"):
        return "(no code line)"
    name = spot.get("symbol")
    if spot.get("_status", "").startswith(("broken", "moved")):
        name = None  # the line it names is out of date, and so is the function found there
    return f"{spot['file']}:{spot['line']}" + (f" in {name}" if name and name != symbols.MODULE else "")


def cut(text, limit: int) -> str:
    text = squash(str(text or ""))
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def clip(text: str, limit: int | None = None) -> str:
    limit = max(limit or 0, LIMIT)
    if len(text) <= limit:
        return text
    cut = text[: limit - 80].rsplit("\n", 1)[0]
    return cut + f"\n… cut at {limit} characters ({len(text)} in all); --full shows everything"


# ---------------------------------------------------------------- commands

WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> set[str]:
    found = set(WORD.findall(text.lower()))
    return found | {w[:-1] for w in found if w.endswith("s") and len(w) > 3}


def score(trace: dict, query: str) -> float:
    if query.strip().lower() == trace["id"].lower():
        return 1000
    q = words(query)
    title, entries, sentence = words(trace.get("title", "")), words(" ".join(trace.get("entries", []))), words(trace.get("sentence", ""))
    hits = 4 * len(q & title) + 2 * len(q & entries) + len(q & sentence)
    return hits + (2 if trace.get("level") == "full" else 0) * bool(hits)


def cmd_flow(m: Map, query: str) -> str:
    ranked = sorted(m.traces, key=lambda t: -score(t, query))
    if not ranked or score(ranked[0], query) == 0:
        return f"no flow matches {query!r}. `list` shows them all."
    t = ranked[0]
    others = [o for o in ranked[1:4] if score(o, query) > 0]
    statuses = collections.Counter(s.get("_status", "").split(" ")[0] for s in t["steps"] if s.get("_status"))
    out = [f"{t['title']}  [{t['level']}, id {t['id']}; {len(t['steps'])} steps: {', '.join(f'{n} {k}' for k, n in statuses.items())}]",
           f"review: {cut(t['_review'], 160)}",
           f"entries: {', '.join(t.get('entries', []))}",
           cut(t.get("sentence", ""), 220)]
    for i, step in enumerate(t["steps"], 1):
        mark = "" if step.get("_status", "confirmed") == "confirmed" else f"  [{step['_status']}]"
        out.append(f"{i:2}. {step.get('layer', '')} {where(step)}{mark}: {squash(step.get('does', ''))}")
    ends = t.get("ends") or {}
    how = collections.defaultdict(list)
    for x in ends.get("tables", []):
        how[x.get("how", "uses")].append(x.get("name"))
    tables = cut("; ".join(f"{k} {', '.join(v)}" for k, v in how.items()), 200)
    outside = ", ".join(x.get("name", str(x)) if isinstance(x, dict) else str(x) for x in ends.get("outside", []))
    out.append("ends: " + "; ".join(p for p in (f"tables {tables}" if tables else "", f"outside {outside}" if outside else "",
                                                f"returns {cut(ends.get('returns', ''), 130)}" if ends.get("returns") else "") if p))
    f = t.get("failure")
    if isinstance(f, dict):
        out.append(f"if it fails: {cut(f.get('question'), 110)} {cut(f.get('answer'), 170)} ({where(f)})")
    if t.get("skipped"):
        out.append("skipped: " + "; ".join(cut(s, 70) for s in t["skipped"][:2])
                   + (f"; and {len(t['skipped']) - 2} more" if len(t["skipped"]) > 2 else ""))
    if others:
        out.append("other matches: " + ", ".join(f"{o['title']} ({o['id']})" for o in others))
    return clip("\n".join(out))


def parse_spot(text: str) -> tuple[str, int | None]:
    found = re.fullmatch(r"(.+?):(\d+)", text)
    return (found.group(1), int(found.group(2))) if found else (text, None)


def cmd_touches(m: Map, what: str) -> str:
    file, line = parse_spot(what)
    rows = []
    if (m.repo / file).is_file() or any(s.get("file") == file for t in m.traces for s in t["steps"]):
        for t in m.traces:
            for i, s in enumerate(t["steps"], 1):
                if s.get("file") == file and (line is None or abs(s["line"] - line) <= 15):
                    rows.append((t, i, s, "at"))
        head = f"{what}: {len(rows)} steps in {len({r[0]['id'] for r in rows})} flows" + (" (within 15 lines)" if line else "")
    else:
        name = what.split(".")[-1].removesuffix("()")
        call = re.compile(rf"(?<![\w]){re.escape(name)}\s*\(|<{re.escape(name)}\b")
        for t in m.traces:
            for i, s in enumerate(t["steps"], 1):
                parts = (s.get("symbol") or "").split(".")
                if s.get("symbol_id") == what or name in parts or s.get("symbol") == what:
                    rows.append((t, i, s, "in"))
                elif call.search(s.get("text", "")):
                    rows.append((t, i, s, "calls"))
        head = f"{what}: {len(rows)} steps in {len({r[0]['id'] for r in rows})} flows (\"in\" = the step sits in it, \"calls\" = its line calls it)"
    if not rows:
        return head + ". No traced flow passes through it" + ("; `who-calls` shows graphify's callers." if line is None else ".")
    out, last = [head], None
    for t, i, s, how in rows:
        if t["id"] != last:
            out.append(f"{t['title']} ({t['id']}, {t['level']}):")
            last = t["id"]
        mark = "" if s.get("_status") == "confirmed" else f" [{s.get('_status')}]"
        out.append(f"  step {i} {how}: {s.get('layer', '')} {where(s)}{mark}: {squash(s.get('does', ''))}")
    return clip("\n".join(out))


def cmd_step(m: Map, spot: str) -> str:
    file, line = parse_spot(spot)
    if line is None:
        return "give file:line"
    hits = [(t, i) for t in m.traces for i, s in enumerate(t["steps"]) if s.get("file") == file and abs(s["line"] - line) <= 10]
    if not hits:
        near = sorted({s["line"] for t in m.traces for s in t["steps"] if s.get("file") == file})
        return f"no traced step within 10 lines of {spot}" + (f"; steps in {file} are at lines {', '.join(map(str, near[:20]))}" if near else
                                                              f"; no flow has a step in {file}")
    hits.sort(key=lambda h: (abs(h[0]["steps"][h[1]]["line"] - line), h[0]["id"]))
    out = []
    for t, i in hits[:6]:
        out.append(f"{t['title']} ({t['id']}), step {i + 1} of {len(t['steps'])}  [review: {t['_review'].split(':')[0]}]")
        for j in (i - 1, i, i + 1):
            if 0 <= j < len(t["steps"]):
                s = t["steps"][j]
                mark = "" if s.get("_status") == "confirmed" else f" [{s.get('_status')}]"
                out.append(f"  {'->' if j == i else '  '} {j + 1}. {s.get('layer', '')} {where(s)}{mark}: {squash(s.get('does', ''))}")
    if len(hits) > 6:
        out.append(f"… {len(hits) - 6} more steps near there")
    return clip("\n".join(out))


def cmd_who_calls(m: Map, name: str, depth: int) -> str:
    if not m.graph:
        return "who-calls needs a graphify graph (graphify update . in the repo, or --graph)"
    nodes = {n["id"]: n for n in m.graph["nodes"]}
    bare = name.split(".")[-1].removesuffix("()")
    targets = [n for n in m.graph["nodes"] if n["id"] == name or (symbols.bare(n["label"]) == bare and n.get("_callable"))]
    if not targets:
        return f"graphify has no function called {name!r}"
    callers = collections.defaultdict(set)
    links = {(link["source"], link["target"]) for link in m.graph["links"] if link.get("relation") in ("calls", "indirect_call", "method")}
    for link in m.graph["links"]:
        if link.get("relation") in ("calls", "indirect_call") and link["source"] in nodes:
            callers[link["target"]].add(link["source"])
    is_test = __import__("uncovered").is_test
    out = []

    def label(n: dict) -> str:
        return f"{symbols.bare(n['label'])}  {n.get('source_file')}:{symbols.line_of(n)}"

    for target in targets[:3]:
        out.append(f"{label(target)}  (defined here)")
        seen = {target["id"]}

        def walk(node_id: str, level: int) -> None:
            mine = sorted(callers.get(node_id, ()), key=lambda c: (nodes[c].get("source_file", ""), symbols.line_of(nodes[c]) or 0))
            prod = [c for c in mine if not is_test(nodes[c].get("source_file", ""))]
            tests = len(mine) - len(prod)
            for c in prod:
                out.append("  " * level + f"<- {label(nodes[c])}")
                if c not in seen and level < depth:
                    seen.add(c)
                    walk(c, level + 1)
            if tests:
                out.append("  " * level + f"<- and {tests} test{'s' if tests > 1 else ''}")
        walk(target["id"], 1)
        if len(out) == 1 or out[-1].endswith("(defined here)"):
            out.append("  no callers in graphify's graph")
        out += reaching(m, target, bare, links)
    return clip("\n".join(out))


def ids_of(index: symbols.Graph, step: dict) -> set[str]:
    """graphify ids for the step's function and the functions around it."""
    names = set((step.get("symbol") or "").split("."))
    found = {step["symbol_id"]} if step.get("symbol_id") else set()
    return found | {node_id for _, name, node_id in index.by_file.get(step.get("file"), []) if name in names}


def reaching(m: Map, target: dict, bare: str, links: set) -> list[str]:
    """How traced flows get into the function: the steps leading to the first step in it (back to the last step
    graphify could have followed, at most 4), each hop marked when graphify has no call for it (an HTTP call, a
    subprocess, a worker, a browser-to-server request)."""
    index = symbols.Graph(m.graph)
    out = []
    for t in m.traces:
        steps = t["steps"]
        k = next((i for i, s in enumerate(steps) if bare in (s.get("symbol") or "").split(".")
                  and s.get("file") == target.get("source_file")), None)
        if not k:
            continue
        start = max(0, k - 4)
        chain = []
        for i in range(start, k + 1):
            s = steps[i]
            hop = ""
            if i > start:
                a, b = ids_of(index, steps[i - 1]), ids_of(index, s)
                if a & b:
                    hop = ""
                elif any((x, y) in links or (y, x) in links for x in a for y in b):
                    hop = " (a call graphify sees)"  # either way: a step can also be the callee handing back
                else:
                    hop = " (graphify sees no call here)"
            chain.append(f"    {i + 1}. {s.get('layer', '')} {where(s)}{hop}: {squash(s.get('does'))}")
        out.append(f"  {t['title']} ({t['id']}), steps {start + 1}-{k + 1}:\n" + "\n".join(chain))
    return ["how traced flows reach it:" + ("\n" + "\n".join(out) if out else " no traced flow has a step in it")]


def cmd_list(m: Map) -> str:
    return clip("\n".join(f"{t['id']}  [{t['level']}]  {t['title']}  ({', '.join(t.get('entries', []))})" for t in m.traces), 8000)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--repo", type=pathlib.Path)
    ap.add_argument("--graph", type=pathlib.Path)
    ap.add_argument("--atlas", type=pathlib.Path, help="the Atlas clone (only `uncovered` needs it)")
    ap.add_argument("command", choices=["flow", "touches", "step", "who-calls", "uncovered", "list"])
    ap.add_argument("what", nargs="*")
    ap.add_argument("--depth", type=int, default=2, help="who-calls: how many levels of callers")
    ap.add_argument("--full", action="store_true", help="don't cut answers at 4,000 characters")
    args = ap.parse_args()
    if args.full:
        globals()["LIMIT"] = 10**9
    flows = args.flows.resolve()
    config_path = flows / "atlas.config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    saved = config.get("query", {})
    for key in ("repo", "graph", "atlas"):
        if getattr(args, key):
            saved[key] = str(getattr(args, key).resolve())
    if saved != config.get("query"):
        config["query"] = saved
        config_path.write_text(json.dumps(config, indent=1) + "\n")
    if "repo" not in saved:
        sys.exit("give --repo once (it is saved in atlas.config.json)")
    repo = pathlib.Path(saved["repo"])
    graph = pathlib.Path(saved["graph"]) if saved.get("graph") else repo / "graphify-out/graph.json"
    what = " ".join(args.what)
    if args.command == "uncovered":
        if "atlas" not in saved:
            sys.exit("uncovered needs --atlas <Atlas clone> once")
        cmd = [sys.executable, str(HERE / "uncovered.py"), "--atlas", saved["atlas"], "--repo", str(repo), "--flows", str(flows)]
        if graph.is_file():
            cmd += ["--graph", str(graph)]
        if config.get("checked_at"):
            cmd += ["--since", config["checked_at"]]
        run = subprocess.run(cmd, capture_output=True, text=True)
        print(clip(run.stdout + run.stderr))
        sys.exit(run.returncode)
    if args.command != "list" and not what:
        sys.exit(f"{args.command} needs something to look up")
    m = Map(flows, repo, graph)
    answer = {"flow": lambda: cmd_flow(m, what), "touches": lambda: cmd_touches(m, what), "step": lambda: cmd_step(m, what),
              "who-calls": lambda: cmd_who_calls(m, what, args.depth), "list": lambda: cmd_list(m)}[args.command]()
    print(answer)


if __name__ == "__main__":
    main()
