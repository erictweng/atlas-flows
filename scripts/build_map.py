"""Build an Atlas code map with search, a code panel and traced flows, as single HTML files.

Patches a local Atlas clone's viewer with the add-on in ../addon, rebuilds the repo's map, then writes
files that open with a double-click (no server, no internet; only web fonts need the network):

  <out>/<name>.html          search only
  <out>/<name>-flows.html    search + every traced flow in <flows>/<group>.json   (with --flows)

Usage:
  python build_map.py --atlas <atlas clone> --repo <repo with .atlas/model.json> --out <dir>
                      [--flows <flows dir>] [--name code-map] [--no-history] [--require-review]

Needs Python 3.10+ and node. Safe to run again: the viewer is always patched from a saved original.
Groups whose traces don't pass verify.py are left out (and listed), never shipped half-checked.
A trace with a second reader's verdict (review.py) shows it in the flow panel; --require-review also
leaves out groups that haven't been reviewed.
"""

from __future__ import annotations

import argparse
import json
import re
import pathlib
import shutil
import subprocess
import sys
import urllib.request

ADDON = pathlib.Path(__file__).resolve().parent.parent / "addon"
ELK_URL = "https://cdn.jsdelivr.net/npm/elkjs@0.9.3/lib/elk.bundled.js"
ELK_TAG = f'<script src="{ELK_URL}"></script>'


def patch_viewer(tool: pathlib.Path) -> None:
    viewer, backup = tool / "viewer.html", tool / "viewer.before-flows.html"
    if not backup.exists():
        shutil.copy(viewer, backup)
    html = backup.read_text()

    def swap(old: str, new: str) -> None:
        nonlocal html
        if html.count(old) != 1:
            sys.exit(f"Atlas viewer changed: expected this once, found {html.count(old)}: {old[:70]!r}. "
                     "Check out the Atlas commit named in the README, or update the anchors in build_map.py.")
        html = html.replace(old, new)

    swap("</style>", (ADDON / "search.css").read_text() + "</style>")
    swap(
        '<div id="tip"></div>',
        '<div id="tip"></div>\n<div id="find" role="search"><div class="bar"><input id="findI" type="search" autocomplete="off" '
        'spellcheck="false" placeholder="Search flows, boxes, tables and code   ( / )" aria-label="Search the map and the code">'
        '<button id="flowsB" type="button" hidden>Flows</button></div>'
        '<div id="findR" role="listbox" aria-label="Search results"></div></div>\n'
        '<div id="code" role="dialog" aria-label="Details and code"><header><b id="codeT"></b>'
        '<button id="codeX" type="button" aria-label="Close">×</button></header><div id="codeM"></div><div id="codeN"></div>'
        '<div id="codeB"></div></div>',
    )
    swap("Double-click a box to open it. Drag to move.", "Press / to search. Double-click a box to open it. Drag to move.")
    swap("<script>const DATA=/*__DATA__*/null</script>", "<script>const FLOWS=/*__FLOWS__*/null</script>\n"
         "<script>const TIMELINE=/*__TIMELINE__*/null</script>\n<script>const PROPOSALS=/*__PROPOSALS__*/null</script>\n"
         "<script>const DATA=/*__DATA__*/null</script>")
    swap("  renderEdges();\n}\nfunction fitTo(", "  renderEdges(); markFound();\n}\nfunction fitTo(")
    swap('+ btn("Copy for Claude Code", "copy");', '+ btn(isFile ? "View the code" : "Details and connections", "view") + btn("Copy for Claude Code", "copy");')
    swap('if (act === "diff") { showDiff', 'if (act === "view") { viewCode(id); return; }\n  if (act === "diff") { showDiff')
    # Words fit inside their boxes (addon/fit.js): closed boxes grow to their name and summary, open boxes get
    # header room for their wrapped summary, and boxes joined by a labelled arrow leave room for the label.
    swap("  return [214, 76];\n}", "  return leafSize(n);\n}")
    swap("const top = id === D.root ? 20 : 50;", "const top = id === D.root ? 20 : headTop(id);")
    # an open box is never narrower than its own name
    swap('"elk.padding": `[top=${top},left=18,bottom=18,right=18]`,',
         '"elk.padding": `[top=${top},left=18,bottom=18,right=18]`, "elk.nodeSize.constraints": "MINIMUM_SIZE", "elk.nodeSize.minimum": `(${headMin(id)},0)`,')
    swap("const top = isOpen(n.id) && n.id !== D.root ? 50 : 20;", "const top = isOpen(n.id) && n.id !== D.root ? headTop(n.id) : 20;")
    swap("async function layout() { raw = await elk.layout(graph()); return place(); }",
         "async function layout() { headTops.clear(); raw = await elk.layout(graph()); if (fitHeads(raw)) raw = await elk.layout(graph()); return place(); }")
    swap("    for (const r of rs) { w = Math.max(w, r.x + r.w + 18); h = Math.max(h, r.y + r.h + 18); }",
         "    labelGap(n.children || [], rs);\n    for (const r of rs) { w = Math.max(w, r.x + r.w + 18); h = Math.max(h, r.y + r.h + 18); }")
    # Boxes of a proposal (planned, not built) are drawn dashed.
    swap('${sel === id ? " sel" : ""}`;', '${sel === id ? " sel" : ""}${proposalOf(id) ? " prop" : ""}`;')
    swap("(async () => {\n  pos = await layout();", "\n".join((ADDON / f).read_text() for f in ("fit.js", "map-addon.js", "proposals.js", "timelapse.js"))
         + "\n(async () => {\n  pos = await layout();")
    viewer.write_text(html)

    # The build copies only fields it knows: let boxes carry `direction` (layout), `ref` (file:line) and
    # `proposal` (the name of the planned, not-built proposal they belong to).
    build = tool / "build.mjs"
    text = build.read_text()
    anchor = "  if (n.quiet)"
    fields = {"direction": "per-box layout direction", "ref": "file:line this box points at",
              "proposal": "planned, not built: the proposal this box belongs to"}
    missing = [f for f in fields if f"n.{f}" not in text]
    if missing:
        if text.count(anchor) != 1:
            sys.exit(f"Atlas build.mjs changed: can't find where to add {', '.join(missing)}.")
        lines = text.split("\n")
        at = next(i for i, line in enumerate(lines) if line.startswith(anchor))
        lines[at + 1 : at + 1] = [f"  if (n.{f}) nodes.get(n.id).{f} = n.{f}; // atlas-flows: {fields[f]}" for f in missing]
        build.write_text("\n".join(lines))
    if '"elk.direction": "RIGHT"' in viewer.read_text():
        viewer.write_text(viewer.read_text().replace('"elk.direction": "RIGHT"', '"elk.direction": n.direction || "RIGHT"', 1))


def load_flows(flows: pathlib.Path, repo: pathlib.Path, require_review: bool = False) -> list[dict]:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import review  # noqa: E402
    import verify  # noqa: E402

    verify.load(flows, repo)
    source = json.loads((repo / ".atlas/source.json").read_text())
    areas = verify.GROUPS.get("_areas", {})

    def with_lines(spot: dict) -> None:
        """A step in a file the map doesn't carry in full (a migration, a test, or a file over Atlas's size
        limit that it keeps only as an outline) brings its own few lines."""
        if spot.get("file") and not (source.get(spot["file"]) or {}).get("t"):
            lines = (repo / spot["file"]).read_text().split("\n")
            start = max(1, spot["line"] - 14)
            spot["near"] = {"from": start, "lines": lines[start - 1 : spot["line"] + 14]}

    traces, waiting, unreviewed = [], [], []
    tally = dict.fromkeys(review.VERDICTS, 0)
    for group in [g for g in verify.GROUPS if not g.startswith("_")]:
        problems = verify.check(group)
        if problems:
            waiting.append(f"{group} ({len(problems)} problems)")
            continue
        not_reviewed, _ = review.status(group)
        if not_reviewed:
            unreviewed.append(group)
            if require_review:
                continue
        marks = {}
        if review.review_path(group).exists() and not not_reviewed:
            marks = json.loads(review.review_path(group).read_text())["traces"]
        for trace in json.loads((flows / f"{group}.json").read_text())["traces"]:
            area = verify.GROUPS[group].get("area", group)
            trace["area"] = areas.get(area, area)
            mark = marks.get(trace["id"])
            if mark:
                trace["review"] = {"verdict": mark["verdict"], "note": mark.get("note", "")}
                tally[mark["verdict"]] += 1
            for step in trace["steps"]:
                with_lines(step)
            if trace.get("failure"):
                with_lines(trace["failure"])
            traces.append(trace)
    covered = {entry for trace in traces for entry in trace["entries"]}
    print(f"flows: {len(traces)} traces ({sum(t['level'] == 'full' for t in traces)} full), covering {len(covered)} of "
          f"{len(verify.ENTRIES)} entry points" + (f"; left out, not passing verify.py: {', '.join(waiting)}" if waiting else ""))
    print(f"reviewed by a second reader: {sum(tally.values())} of {len(traces)} traces "
          f"({', '.join(f'{v} {k}' for k, v in tally.items())})"
          + (f"; {'left out' if require_review else 'not reviewed'}: {', '.join(unreviewed)}" if 0 < len(unreviewed) < 12 else
             f"; {len(unreviewed)} groups {'left out' if require_review else 'not reviewed'}" if unreviewed else ""))
    return traces


def tag_symbols(traces: list[dict], repo: pathlib.Path, graph_path: pathlib.Path | None) -> None:
    """Each step's function (symbols.py), with graphify's id for it when a graph is there. The page ignores the
    fields; the query tools read them."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import symbols  # noqa: E402

    path = graph_path or repo / "graphify-out/graph.json"
    graph = symbols.load_graph(path)
    if graph_path and not graph:
        sys.exit(f"--graph {graph_path}: no such file")
    note = ""
    if graph:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        built = str(graph.get("built_at_commit") or "")
        if built and head and not head.startswith(built) and not built.startswith(head):
            note = f"; the graph was built at {built[:12]}, the repo is at {head[:12]}: ids may be off (run graphify update)"
    counts = symbols.tag(traces, repo, graph)
    print(f"symbols: {counts['tagged']} of {counts['code steps']} code steps tagged, {counts['with id']} with a graphify id"
          + ("" if graph else " (no graph)") + note)


def safe(script: str) -> str:
    return script.replace("</", "<\\/").replace("<!--", "<\\!--")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--atlas", required=True, type=pathlib.Path, help="the Atlas clone (the folder holding skills/atlas)")
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--flows", type=pathlib.Path)
    ap.add_argument("--name", default="code-map")
    ap.add_argument("--no-history", action="store_true", help="leave the commit timeline and its diffs out of the files")
    ap.add_argument("--timelapse", action="store_true", help="add the time-lapse player: the whole history, one step per first-parent commit")
    ap.add_argument("--require-review", action="store_true", help="leave out groups whose traces lack a second reader's verdict (review.py)")
    ap.add_argument("--proposals", type=pathlib.Path, help="proposals.json from plan/proposal_build.py: planned boxes' details and planned flows")
    ap.add_argument("--graph", type=pathlib.Path, help="graphify's graph.json, for symbol ids on steps (default: <repo>/graphify-out/graph.json if it exists)")
    args = ap.parse_args()
    tool, repo = args.atlas.resolve() / "skills/atlas", args.repo.resolve()
    patch_viewer(tool)
    if args.timelapse and args.no_history:
        sys.exit("--timelapse needs the history: leave out --no-history")
    command = ["node", str(tool / "build.mjs"), ".atlas/model.json", "--summary"] + (["--no-history"] if args.no_history else [])
    if args.timelapse:
        command += ["--commits", "1000000"]  # the commit timeline must hold every step the time-lapse can open
    build = subprocess.run(command, cwd=repo, capture_output=True, text=True)
    if build.returncode:
        sys.exit(build.stderr or build.stdout)
    print(build.stdout.split("\n")[0])

    traces = load_flows(args.flows.resolve(), repo, args.require_review) if args.flows else []
    if traces:
        tag_symbols(traces, repo, args.graph)
    page = (repo / ".atlas/atlas.html").read_text()
    if page.count(ELK_TAG) != 1 or page.count("const FLOWS=/*__FLOWS__*/null") != 1 or page.count("const TIMELINE=/*__TIMELINE__*/null") != 1 \
            or page.count("const PROPOSALS=/*__PROPOSALS__*/null") != 1:
        sys.exit("the built page doesn't have the expected script tags")
    if args.proposals:  # planned parts and flows: checked by plan/proposal_check.py, and they carry no code
        planned = json.loads(args.proposals.read_text())
        page = page.replace("const PROPOSALS=/*__PROPOSALS__*/null", "const PROPOSALS=" + safe(json.dumps(planned["proposals"], separators=(",", ":"))))
        traces += planned["traces"]
        print(f"proposals: {len(planned['proposals'])} ({', '.join(p['name'] for p in planned['proposals'])}), {len(planned['traces'])} planned flows")
    if args.timelapse:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import timeline  # noqa: E402

        data = json.loads(re.search(r"const DATA=(\{.*?\})</script>", page, re.S).group(1))
        model = json.loads((repo / ".atlas/model.json").read_text())
        frames = timeline.build(data, timeline.first_parent_log(repo), {t["id"]: {s["file"] for s in t["steps"] if "file" in s} for t in traces if not t.get("planned")}, model, repo)
        page = page.replace("const TIMELINE=/*__TIMELINE__*/null", "const TIMELINE=" + safe(json.dumps({"frames": frames}, separators=(",", ":"))))
        print(f"time-lapse: {len(frames)} steps, 0 -> {frames[-1]['files']} files, flows possible at {sum(1 for f in frames if f['flows_born'])} steps")
    elk_cache = pathlib.Path.home() / ".cache/atlas-flows/elk.bundled.js"
    if not elk_cache.exists():
        elk_cache.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(ELK_URL, elk_cache)
    names = ["source.json"] + ([] if args.no_history else ["diffs.json"])
    files = {n: json.loads((repo / ".atlas" / n).read_text()) for n in names if (repo / ".atlas" / n).exists()}
    shim = (  # answer the viewer's fetch() of its data files from inside the page
        "<script>(function(){var files=" + safe(json.dumps(files, separators=(",", ":")))
        + ";var real=window.fetch;window.fetch=function(url){var name=String(url).split('?')[0].split('/').pop();"
        "if(files[name]!==undefined)return Promise.resolve(new Response(JSON.stringify(files[name]),"
        "{status:200,headers:{'Content-Type':'application/json'}}));return real.apply(this,arguments);};})();</script>\n"
    )
    variants = [(f"{args.name}.html", page)]
    if traces:
        with_flows = page.replace("const FLOWS=/*__FLOWS__*/null", "const FLOWS=" + safe(json.dumps(traces, separators=(",", ":"))))
        (repo / ".atlas/atlas.html").write_text(with_flows)  # a served copy shows the flows version
        variants.append((f"{args.name}-flows.html", with_flows))
    args.out.mkdir(parents=True, exist_ok=True)
    for name, body in variants:
        body = body.replace(ELK_TAG, "<script>" + safe(elk_cache.read_text()) + "</script>")
        first = body.index("<script>")
        body = (body[:first] + shim + body[first:]).replace(str(repo), repo.name)
        if str(pathlib.Path.home()) in body:
            sys.exit(f"{name} still holds a local path ({pathlib.Path.home()}); not written")
        (args.out / name).write_text(body)
        print(args.out / name, f"{(args.out / name).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
