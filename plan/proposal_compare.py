"""Compare a proposal with the code that was built from it: what is built as planned, different, or missing.

    python plan/proposal_compare.py --proposal <proposal.json> --built <the built app's folder> \\
        --entries <host entries.json> --out <report.json>

It reads the built files as text (nothing is run) and judges four things by name:
  parts    every file the plan names exists (built); some exist, or one sits in another folder (differs); none (missing)
  types    the type is declared (interface / type / class / enum, or a key of generated API types) and every
           planned field name appears in the file that declares it (built); declared with fields missing (differs)
  state    the state item's name appears in its part's files
  routes   the built code calls the route (the same matching the code map uses for front-end callers)
plus `extra`: source files the plan never named. It is a name check, not proof the code behaves as planned;
after the build, map the real code with atlas-flows for that.

Pass the report to plan/proposal_build.py --built to mark the plan map.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import list_entries  # noqa: E402

SOURCE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".py", ".vue", ".svelte", ".go", ".rb"}
SKIP_DIRS = {"node_modules", "dist", "build", ".git", ".next", "__pycache__", ".venv", "coverage"}
NOT_PLANNED_OK = re.compile(r"(^|/)(main|index|vite-env\.d|setupTests)\.[a-z.]+$|\.config\.[a-z]+$")


def source_files(root: pathlib.Path) -> dict[str, str]:
    found = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in SOURCE and not SKIP_DIRS & set(path.relative_to(root).parts):
            found[str(path.relative_to(root))] = path.read_text(errors="replace")
    return found


def word(name: str, text: str) -> bool:
    return re.search(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])", text) is not None


def compare(proposal: dict, built: pathlib.Path, entries: list[dict]) -> dict:
    files = source_files(built) if built.is_dir() else {}
    by_name: dict[str, list[str]] = {}
    for rel in files:
        by_name.setdefault(pathlib.PurePath(rel).name, []).append(rel)
    report = {"proposal": proposal["name"], "built_from": built.name, "parts": {}, "types": {}, "state": {}, "routes": {}, "extra": []}
    planned_files, part_files = set(), {}
    for part in proposal.get("parts", []):
        names = part.get("files") or []
        here = [f for f in names if f in files]
        moved = {f: by_name[pathlib.PurePath(f).name][0] for f in names if f not in files and by_name.get(pathlib.PurePath(f).name)}
        planned_files |= set(here) | set(moved.values())
        part_files[part["id"]] = here + list(moved.values())
        if not names:
            continue  # the plan names no file for it, so there is nothing to look for
        gone = [f for f in names if f not in files and f not in moved]
        status = "built" if len(here) == len(names) else "missing" if not here and not moved else "differs"
        note = "; ".join([f"{a} is at {b}" for a, b in moved.items()] + ([f"no {', '.join(gone)}"] if gone and status == "differs" else []))
        report["parts"][part["id"]] = {"status": status, "note": note}
    for t in proposal.get("types", []):
        names = [t["name"]] + ([t["schema"]] if t.get("schema") else [])
        declared = [rel for rel, text in files.items() for n in names
                    if re.search(r"\b(?:interface|type|class|enum)\s+" + re.escape(n) + r"\b", text) or re.search(r"(?<![\w$])[\"']?" + re.escape(n) + r"[\"']?\s*:\s*\{", text)]
        if not declared:
            report["types"][t["name"]] = {"status": "missing", "note": ""}
            continue
        absent = [f["name"] for f in t.get("fields", []) if not any(word(f["name"], files[rel]) for rel in declared)]
        report["types"][t["name"]] = {"status": "differs" if absent else "built", "note": f"in {declared[0]}" + (f"; no {', '.join(absent)}" if absent else "")}
    for s in proposal.get("state", []):
        texts = [files[f] for f in part_files.get(s.get("part"), [])]
        report["state"][s["name"]] = {"status": "built" if any(word(s["name"], text) for text in texts) else "missing", "note": ""}
    copies = [dict(e, web_calls=[]) for e in entries if e.get("kind") == "route"]
    if files:
        list_entries.callers(copies, [built], built)
    called = {e["id"] for e in copies if e.get("web_calls")}
    for att in proposal.get("attachments", []):
        route = str(att.get("host_route") or att.get("route"))
        match = next((e["id"] for e in copies if e["id"] == route), None) or next(
            (e["id"] for e in copies if e["id"].split(" ")[0] == str(route).split(" ")[0]
             and re.sub(r"\{[^}]*\}", "{}", e["id"]) == re.sub(r"\{[^}]*\}", "{}", str(route))), None)
        if str(route).startswith("WS "):  # a socket is opened by URL, not fetched
            path = str(route).split(" ", 1)[1]
            is_called = any(re.search(r"WebSocket\([^)]*" + re.escape(path) + r"\b", text) for text in files.values())
        else:
            is_called = match in called
        report["routes"][att["id"]] = {"status": "built" if is_called else "missing", "note": str(route)}
    report["extra"] = [rel for rel in files if rel not in planned_files and not NOT_PLANNED_OK.search(rel)]
    judged = [x["status"] for group in ("parts", "types", "state", "routes") for x in report[group].values()]
    report["counts"] = {k: judged.count(k) for k in ("built", "differs", "missing")}
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proposal", required=True, type=pathlib.Path)
    ap.add_argument("--built", required=True, type=pathlib.Path)
    ap.add_argument("--entries", required=True, type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()
    report = compare(json.loads(args.proposal.read_text()), args.built, json.loads(args.entries.read_text()))
    if args.out:
        args.out.write_text(json.dumps(report, indent=1))
    c = report["counts"]
    print(f"{report['proposal']} vs {args.built}: {c['built']} built as planned, {c['differs']} different, {c['missing']} missing, {len(report['extra'])} files not in the plan")
    for group in ("parts", "types", "state", "routes"):
        for name, item in report[group].items():
            if item["status"] != "built":
                print(f"  {item['status']:8} {group[:-1] if group != 'state' else 'state'} {name}" + (f"  ({item['note']})" if item["note"] else ""))
    for rel in report["extra"]:
        print(f"  not planned  {rel}")


if __name__ == "__main__":
    main()
