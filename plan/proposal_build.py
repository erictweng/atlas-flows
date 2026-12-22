"""Draw checked proposals (planned modules, not built) onto a real code map. Nothing planned carries code.

    python plan/proposal_build.py --proposal <p.json> [--proposal <q.json> ...] --host <real repo> \\
        --entries <host entries.json> --spec-root <dir> --atlas <atlas clone> --out <dir> --name <name> \\
        [--flows <host flows dir>] [--require-review] [--openapi <openapi.json>] [--built <compare.json>]

--built takes plan/proposal_compare.py's report: the map then marks each planned part built, different or missing.

1. Runs proposal_check.py on each proposal; stops on any problem.
2. Copies the host's tracked files and its `.atlas/model.json` to `<out>/.work/host` (the real repo is never
   written), adds one top-level box per proposal ("proposal: <name> · <status>") holding one file-less box per
   planned part, and adds arrows: part to part, in the order the flows use them, and each attachment from its
   part to the real file that holds its route, labelled with the route.
3. Writes the planned flows (planned steps = a box and a sentence; real steps = real file:line) and the
   proposals' summary (quoted / assumed counts, questions) to `<out>/.work/proposals.json`.
4. Runs build_map.py on the copy with `--proposals` and `--no-history`: the map, search, the host's traced
   flows, the planned flows, the proposal banner and its show/hide switch.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import proposal_check  # noqa: E402


def box_id(name: str, part: str) -> str:
    return f"p:{name}:{part}"


def system_id(name: str) -> str:
    return f"proposal:{name}"


def store_id(name: str, store: str) -> str:
    return f"store:{name}:{store}"


STORE_KINDS = {"memory": "in memory", "table": "a database table", "file": "a file", "browser": "the browser"}


def holder_of(node: dict, path: str, parent: dict | None = None) -> dict | None:
    """The box that holds the box owning this file (where its storage is drawn)."""
    if path in node.get("paths", []):
        return parent
    for child in node.get("children", []):
        found = holder_of(child, path, node)
        if found:
            return found
    return None


def add_to_model(model: dict, proposal: dict) -> dict:
    """The host model plus this proposal's boxes and arrows (a new dict; the input is left alone)."""
    model = json.loads(json.dumps(model))
    name = proposal["name"]
    # The layout keeps boxes in model order (ELK's model-order cycle breaking turns an arrow against it around), so
    # the parts that call the real system go first: they then sit on the side facing it and their arrows into it
    # don't cross the other planned parts. The rest follow in the order the flows first use them.
    calling = [a["from"] for a in proposal.get("attachments", [])]
    used = [s["part"] for f in proposal.get("flows", []) for s in f.get("steps", []) if "part" in s]
    rank = {pid: i for i, pid in enumerate(dict.fromkeys(calling + used + [p["id"] for p in proposal["parts"]]))}
    parts = sorted(proposal["parts"], key=lambda p: rank[p["id"]])
    status = proposal.get("status", "draft") + (f" · {proposal['branch']}" if proposal.get("branch") else "")
    model["root"].setdefault("children", []).append({
        "id": system_id(name), "kind": "system", "name": f"proposal: {name} · {status}", "proposal": name,
        "summary": f"Planned, not built. {proposal.get('title', '')}".strip(),
        "children": [{"id": box_id(name, p["id"]), "name": p["name"], "summary": p.get("summary", ""), "proposal": name}
                     for p in parts],
    })
    links, seen = model.setdefault("links", []), set()

    def link(a: str, b: str, label: str) -> None:
        if a != b and (a, b) not in seen:
            seen.add((a, b))
            links.append({"from": a, "to": b, "label": label})

    for flow in proposal.get("flows", []):
        steps = flow.get("steps", [])
        for before, after in zip(steps, steps[1:]):
            if "part" in before and "part" in after:
                link(box_id(name, before["part"]), box_id(name, after["part"]), "")  # the boxes say PLANNED; a label on every arrow is noise
    # One arrow per (part, real file). Several routes on one arrow: say how many; the part's details list them.
    routes: dict[tuple[str, str], list[str]] = {}
    for att in proposal.get("attachments", []):
        routes.setdefault((box_id(name, att["from"]), att["to"]["file"]), []).append(att.get("host_route") or att.get("route") or att.get("label", ""))
    for (a, b), names in routes.items():
        link(a, b, names[0] if len(names) == 1 else f"{len(names)} routes")
    # Where the host keeps data: one box per store, next to the file that holds it, pointing at its real line.
    for store in proposal.get("stores", []):
        spot = store["real"]
        home = holder_of(model["root"], spot["file"]) or model["root"]
        sid = store_id(name, store["id"])
        if not any(c.get("id") == sid for c in home.setdefault("children", [])):
            home["children"].append({"id": sid, "kind": "datastore", "name": store["name"], "ref": f"{spot['file']}:{spot['line']}",
                                     "summary": f"Holds {', '.join(store['holds'])} · {STORE_KINDS.get(store['kind'], store['kind'])}"})
            links.append({"from": spot["file"], "to": sid, "label": "keeps"})
    if model.get("open") is not None and system_id(name) not in model["open"]:
        model["open"].append(system_id(name))
    return model


DATA_KEYS = ("in", "out", "uses", "changes", "store", "example", "picture")


def planned_traces(proposal: dict) -> list[dict]:
    """The proposal's flows in the shape the page plays: planned steps name a box, real steps a file:line."""
    name, traces = proposal["name"], []
    for flow in proposal.get("flows", []):
        steps = []
        for step in flow.get("steps", []):
            if "part" in step:
                steps.append({"layer": step["layer"], "does": step["does"], "box": box_id(name, step["part"]), "planned": True,
                              **{k: step[k] for k in ("source", "quote", "assumed", *DATA_KEYS) if k in step}})
            else:  # a real step that touches a store is numbered on the store's box; its code is still its real line
                steps.append({"layer": step["layer"], "does": step["does"], **step["real"], **{k: step[k] for k in DATA_KEYS if k in step},
                              **({"contract": True} if pathlib.PurePath(step["real"]["file"]).name == "openapi.json" else {}),
                              **({"box": store_id(name, step["store"])} if step.get("store") else {})})
        crossed = [a.get("host_route") or a.get("route") for a in proposal.get("attachments", [])
                   if a["id"] in {s.get("attachment") for s in flow.get("steps", [])}]
        sentence = flow.get("sentence") or " ".join(s["does"] for s in flow.get("steps", [])[:3])
        traces.append({
            "id": f"{name}--{flow['id']}", "title": flow["title"], "level": flow.get("level", "short"), "planned": True,
            "proposal": name, "entries": crossed or [f"planned: {name}"], "sentence": sentence, "steps": steps,
            "area": f"Proposal: {name}", "why": flow.get("why"), "source": flow.get("source"), "quote": flow.get("quote"), "assumed": flow.get("assumed"),
            "ends": {"tables": [], "outside": [], "returns": ("Writes " + ", ".join(flow["writes"])) if flow.get("writes")
                     else ("Reads " + ", ".join(flow["reads"])) if flow.get("reads") else "Nothing stored."},
        })
    return traces


def summary(proposal: dict, stats: dict) -> dict:
    """What the page's proposal banner and details panels show (no code)."""
    name = proposal["name"]
    return {
        "name": name, "title": proposal.get("title", ""), "status": proposal.get("status", "draft"), "branch": proposal.get("branch"),
        "spec": proposal.get("spec", []), "system": system_id(name), "quoted": stats["quoted"], "assumed": stats["assumed"],
        "questions": [{k: q.get(k) for k in ("id", "q", "why", "answer")} for q in proposal.get("questions", [])],
        "not_drawn": proposal.get("not_drawn", []),
        "overview": proposal.get("overview") or {}, "unused": proposal.get("unused", []), "sample": proposal.get("sample"),
        "types": [{k: t.get(k) for k in ("name", "origin", "summary", "fields", "source", "quote", "assumed")} for t in proposal.get("types", [])],
        "state": [{**{k: s.get(k) for k in ("name", "type", "initial", "derived", "from", "source", "quote", "assumed")}, "box": box_id(name, s["part"])}
                  for s in proposal.get("state", [])],
        "stores": {store_id(name, s["id"]): {"name": s["name"], "kind": STORE_KINDS.get(s["kind"], s["kind"]), "holds": s["holds"],
                                              "file": s["real"]["file"], "line": s["real"]["line"]} for s in proposal.get("stores", [])},
        "contract_only": not proposal.get("stores"),
        "flows": [{"id": f"{name}--{f['id']}", "title": f["title"], "n": f.get("spec_flow"), "why": (f.get("why") or {}).get("text")} for f in proposal.get("flows", [])],
        "parts": {box_id(name, p["id"]): {k: p.get(k) for k in ("name", "kind", "summary", "files", "source", "quote", "assumed")}
                  for p in proposal["parts"]},
        "attachments": [{"from": box_id(name, a["from"]), "file": a["to"]["file"], "line": a["to"]["line"],
                         "route": a.get("host_route") or a.get("route"), "label": a.get("label"),
                         **{k: a.get(k) for k in ("source", "quote", "assumed")}} for a in proposal.get("attachments", [])],
    }


def copy_host(host: pathlib.Path, work: pathlib.Path) -> None:
    """The host's tracked files (plus its Atlas model) in a fresh one-commit repo, so Atlas can list them."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    listed = subprocess.run(["git", "-C", str(host), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True, check=True).stdout.decode().split("\0")
    for rel in filter(None, listed):
        if (host / rel).is_file():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(host / rel, work / rel)
    (work / ".atlas").mkdir(exist_ok=True)
    for git in (["init", "-q"], ["add", "-A"], ["-c", "user.name=atlas", "-c", "user.email=atlas@localhost", "commit", "-qm", "host copy"]):
        subprocess.run(["git", *git], cwd=work, check=True, capture_output=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proposal", required=True, action="append", type=pathlib.Path)
    ap.add_argument("--host", required=True, type=pathlib.Path)
    ap.add_argument("--entries", required=True, type=pathlib.Path)
    ap.add_argument("--spec-root", required=True, type=pathlib.Path)
    ap.add_argument("--atlas", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--name", default="plan-map")
    ap.add_argument("--flows", type=pathlib.Path, help="the host's traced flows (atlas-flows), shown next to the planned ones")
    ap.add_argument("--require-review", action="store_true")
    ap.add_argument("--openapi", type=pathlib.Path, help="the host API's openapi.json (api types are checked against it)")
    ap.add_argument("--built", type=pathlib.Path, action="append", default=[], help="a proposal_compare.py report, one per proposal")
    args = ap.parse_args()
    host, work = args.host.resolve(), args.out.resolve() / ".work"
    model = json.loads((host / ".atlas/model.json").read_text())
    entries = json.loads(args.entries.read_text())
    built, traces = [], []
    for path in args.proposal:
        proposal = json.loads(path.read_text())
        checker = proposal_check.Proposal(proposal, host, entries, args.spec_root, json.loads(args.openapi.read_text()) if args.openapi else None)
        problems = [p for run in proposal_check.CHECKS for p in run(checker)]
        if problems:
            print("\n".join("  - " + p for p in problems))
            sys.exit(f"{path}: {len(problems)} problems; fix them first (plan/proposal_check.py)")
        model = add_to_model(model, proposal)
        built.append(summary(proposal, checker.stats))
        for report in map(lambda f: json.loads(f.read_text()), args.built):
            if report.get("proposal") == proposal["name"]:
                built[-1]["built"] = {**report, "parts": {box_id(proposal["name"], k): v for k, v in report.get("parts", {}).items()}}
        traces += planned_traces(proposal)
    copy_host(host, work / "host")
    (work / "host/.atlas/model.json").write_text(json.dumps(model, indent=1))
    (work / "proposals.json").write_text(json.dumps({"proposals": built, "traces": traces}, indent=1))
    command = [sys.executable, str(HERE.parent / "scripts/build_map.py"), "--atlas", str(args.atlas), "--repo", str(work / "host"),
               "--out", str(args.out), "--name", args.name, "--no-history", "--proposals", str(work / "proposals.json")]
    if args.flows:
        command += ["--flows", str(args.flows)] + (["--require-review"] if args.require_review else [])
    sys.exit(subprocess.run(command).returncode)


if __name__ == "__main__":
    main()
