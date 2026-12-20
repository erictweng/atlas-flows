"""Split entries.json into groups (one per worker) and record the names a trace may end in.

Usage:
  python make_groups.py --flows <flows dir> [--atlas-html <repo>/.atlas/atlas.html] [--max 16] [--split-full]

Writes <flows dir>/groups.json:
  {"_tables": [...], "_outside": [...], "_areas": {group: "Area title"},
   "<group>": {"entries": [...], "full": []}, ...}

Groups follow the file each entry point lives in (all commands together); a group bigger than --max
is split in two, and files with fewer than --min (4) are pooled into one "other" group. Fill each group's
"full" list by hand: the main flows that get a full six-step trace,
e.g. {"title": "Approve a proposal", "entries": ["POST /api/proposals/{id}/approve"]}. Several entry
points may share one full trace (edit, then propose).

Running it again keeps groups.json's groups as they are (you may have renamed or merged them by
hand): entry points that are gone are dropped, new ones go into a group "new". --regroup rebuilds the
groups from entries.json instead, keeping the full flows of groups whose names still exist.

The map is needed only for the table and service names. Without --atlas-html (Atlas is still running)
the groups are written with the names marked as waiting, so the owner can pick the full flows while
the map builds. Run again with --atlas-html when it's done; workers can't pass verify.py before that.

--split-full gives every full flow a group (so a worker) of its own, named <group>--<flow title>,
with "area": <group> so the map still files it under its area. Its entry points leave the parent
group, which keeps the short traces. Once on, it stays on when the script runs again. Every run keeps
the hand-written full flows (also those already split off) and the area titles.
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re

WAITING = "waiting for the Atlas map: run make_groups.py again with --atlas-html"


def atlas_names(html: pathlib.Path) -> tuple[list[str], list[str]]:
    data = json.loads(re.search(r"const DATA=(\{.*?\})</script>", html.read_text(), re.S).group(1))
    tables = sorted(n["name"] for n in data["nodes"] if n["kind"] == "table")
    outside = sorted(n["name"] for n in data["nodes"] if n["kind"] == "external")
    return tables, outside


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


GENERIC_STEMS = {"route", "page", "index", "app", "main", "handler", "server", "+server", "+page", "views", "urls"}
FRAMEWORK_DIRS = {"app", "api", "src", "routes", "pages", "service", "services", "server"}


def group_key(entry: dict) -> str:
    """Which group an entry point goes in: its file's name, or (for file names a framework makes up, like
    Next.js route.ts) the first folder that means something, so /api/party and /api/party/boss share one."""
    if entry["kind"] == "command":
        return "commands"
    if entry["kind"] == "page":
        return "pages"
    path = pathlib.Path(entry["file"])
    if path.stem not in GENERIC_STEMS:
        return path.stem
    parts = [p for p in path.parent.parts if p not in FRAMEWORK_DIRS and not p.startswith(("[", "(", "@"))]
    return parts[0] if parts else path.stem


def base_groups(entries: list[dict], most: int, least: int) -> dict:
    by_file: dict[str, list[str]] = collections.defaultdict(list)
    for entry in entries:
        by_file[group_key(entry)].append(entry["id"])
    # Files with only a few entry points share one group, so each worker gets a real amount of work.
    small = [k for k, ids in by_file.items() if len(ids) < least and k != "commands"]
    if len(small) > 1:
        by_file["other"] = [i for k in small for i in by_file.pop(k)]
    groups: dict = {}
    for key, ids in by_file.items():
        chunks = [ids] if len(ids) <= most else [ids[: len(ids) // 2], ids[len(ids) // 2 :]]
        for number, chunk in enumerate(chunks, 1):
            groups[slug(key) + (f"-{number}" if len(chunks) > 1 else "")] = {"entries": chunk, "full": []}
    return groups


def split_full(groups: dict) -> dict:
    """Each full flow becomes its own group; the parent keeps the rest of its entry points."""
    out: dict = {}
    for name, body in groups.items():
        taken = {e for flow in body["full"] for e in flow["entries"]}
        rest = [e for e in body["entries"] if e not in taken]
        if rest:
            out[name] = {"entries": rest, "full": []}
        for flow in body["full"]:
            split = f"{name}--{slug(flow['title'])}"
            if split in out:
                raise SystemExit(f"two full flows in {name} share the title {flow['title']!r}; give one another title")
            out[split] = {"area": name, "entries": list(flow["entries"]), "full": [flow]}
    return out


def unsplit(groups: dict) -> dict:
    """Undo split_full: fold each full-flow group back into the group it came from."""
    out: dict = {}
    for name, body in groups.items():
        target = out.setdefault(body.get("area", name), {"entries": [], "full": []})
        if not body.get("area"):
            target["entries"] = body["entries"] + target["entries"]
            target["full"] = [f for f in body.get("full", []) if f not in target["full"]] + target["full"]
        else:
            target["full"] += [f for f in body["full"] if f not in target["full"]]
    in_place = {e for name, body in groups.items() if not body.get("area") for e in body["entries"]}
    for name, body in groups.items():
        if body.get("area"):  # entry points the split took out of their group go back to it
            out[body["area"]]["entries"] += [e for e in body["entries"] if e not in in_place and e not in out[body["area"]]["entries"]]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--atlas-html", type=pathlib.Path, help="the built map; leave it out while Atlas is still running")
    ap.add_argument("--max", type=int, default=16)
    ap.add_argument("--min", type=int, default=4, help="files with fewer entry points are pooled into one group")
    ap.add_argument("--split-full", action="store_true", help="one group per full flow (stays on once set)")
    ap.add_argument("--regroup", action="store_true", help="rebuild the groups from entries.json, dropping hand-made groups")
    args = ap.parse_args()
    entries = json.loads((args.flows / "entries.json").read_text())
    known = [e["id"] for e in entries]
    path = args.flows / "groups.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    kept = unsplit({g: b for g, b in old.items() if not g.startswith("_")})
    if kept and not args.regroup:
        # Keep the groups as they are (they may be hand-made); only follow entry points that came or went.
        groups = kept
        grouped = {e for body in groups.values() for e in body["entries"]}
        gone = sorted(grouped - set(known))
        for body in groups.values():
            body["entries"] = [e for e in body["entries"] if e in known]
        new = [e for e in known if e not in grouped]
        if new:
            groups.setdefault("new", {"entries": [], "full": []})["entries"] += new
        if gone or new:
            print(f"entry points gone: {gone or 'none'}; new ones, in group 'new': {new or 'none'}")
    else:
        groups = base_groups(entries, args.max, args.min)
        for name, body in groups.items():
            body["full"] = kept.get(name, {}).get("full", [])
    lost = [f["title"] for g, body in kept.items() for f in body["full"] if g not in groups or set(f["entries"]) - set(known)]
    for body in groups.values():
        body["full"] = [f for f in body["full"] if not set(f["entries"]) - set(known)]
    areas = {g: g.replace("-", " ").capitalize() for g in groups}
    areas.update({g: t for g, t in old.get("_areas", {}).items() if g in groups})

    split = args.split_full or bool(old.get("_split_full"))
    if split:
        groups = split_full(groups)
    waiting = None
    if args.atlas_html:
        tables, outside = atlas_names(args.atlas_html)
    elif old and not old.get("_names"):
        tables, outside = old["_tables"], old["_outside"]
    else:
        tables, outside, waiting = [], [], WAITING

    out: dict = {"_tables": tables, "_outside": outside}
    if waiting:
        out["_names"] = waiting
    if split:
        out["_split_full"] = True
    out["_areas"] = areas
    out.update(groups)
    path.write_text(json.dumps(out, indent=1))
    print(f"{len(groups)} groups -> {path}")
    for g, body in groups.items():
        what = f"full flow {body['full'][0]['title']!r}" if body.get("area") else f"{len(body['full'])} full" if body["full"] else ""
        print(f"  {g}: {len(body['entries'])} entry points" + (f", {what}" if what else ""))
    print(f"tables and services: {waiting}" if waiting else f"tables: {len(tables)}, outside services: {outside}")
    if lost:
        print(f"WARNING: full flows whose group or entry points no longer exist, add them again by hand: {lost}")


if __name__ == "__main__":
    main()
