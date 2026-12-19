"""Split entries.json into groups (one per worker) and record the names a trace may end in.

Usage:
  python make_groups.py --flows <flows dir> --atlas-html <repo>/.atlas/atlas.html [--max 16]

Writes <flows dir>/groups.json:
  {"_tables": [...], "_outside": [...], "_areas": {group: "Area title"},
   "<group>": {"entries": [...], "full": []}, ...}

Groups follow the file each entry point lives in (all commands together); a group bigger than --max
is split in two, and files with fewer than --min (4) are pooled into one "other" group. Fill each group's "full" list by hand: the main flows that get a full six-step trace,
e.g. {"title": "Approve a proposal", "entries": ["POST /api/proposals/{id}/approve"]}. Several entry
points may share one full trace (edit, then propose).
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re


def atlas_names(html: pathlib.Path) -> tuple[list[str], list[str]]:
    data = json.loads(re.search(r"const DATA=(\{.*?\})</script>", html.read_text(), re.S).group(1))
    tables = sorted(n["name"] for n in data["nodes"] if n["kind"] == "table")
    outside = sorted(n["name"] for n in data["nodes"] if n["kind"] == "external")
    return tables, outside


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flows", required=True, type=pathlib.Path)
    ap.add_argument("--atlas-html", required=True, type=pathlib.Path)
    ap.add_argument("--max", type=int, default=16)
    ap.add_argument("--min", type=int, default=4, help="files with fewer entry points are pooled into one group")
    args = ap.parse_args()
    entries = json.loads((args.flows / "entries.json").read_text())
    by_file: dict[str, list[str]] = collections.defaultdict(list)
    for entry in entries:
        key = "commands" if entry["kind"] == "command" else pathlib.Path(entry["file"]).stem
        by_file[key].append(entry["id"])
    # Files with only a few entry points share one group, so each worker gets a real amount of work.
    small = [k for k, ids in by_file.items() if len(ids) < args.min and k != "commands"]
    if len(small) > 1:
        by_file["other"] = [i for k in small for i in by_file.pop(k)]
    groups: dict = {}
    for key, ids in by_file.items():
        chunks = [ids] if len(ids) <= args.max else [ids[: len(ids) // 2], ids[len(ids) // 2 :]]
        for number, chunk in enumerate(chunks, 1):
            name = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") + (f"-{number}" if len(chunks) > 1 else "")
            groups[name] = {"entries": chunk, "full": []}
    tables, outside = atlas_names(args.atlas_html)
    out = {"_tables": tables, "_outside": outside, "_areas": {g: g.replace("-", " ").capitalize() for g in groups}, **groups}
    path = args.flows / "groups.json"
    if path.exists():
        old = json.loads(path.read_text())
        for g, body in old.items():  # keep hand-written full flows and area titles
            if g in out and not g.startswith("_") and body.get("full"):
                out[g]["full"] = body["full"]
        out["_areas"].update({g: t for g, t in old.get("_areas", {}).items() if g in groups})
    path.write_text(json.dumps(out, indent=1))
    print(f"{len(groups)} groups -> {path}")
    for g, body in groups.items():
        print(f"  {g}: {len(body['entries'])} entry points")
    print(f"tables: {len(tables)}, outside services: {outside}")


if __name__ == "__main__":
    main()
