"""Write a big repo's Atlas model in parallel: one sketch of the top levels, then one worker per area.

Atlas's model.json is written by one agent. On a big repo most of that time goes into the groups and
file notes inside each container, and those don't depend on each other. So:

1. One agent writes a skeleton, <repo>/.atlas/skeleton.json: a normal Atlas model with the top two
   levels (people, the system, its containers, outside services, links, labels, exclude). Each
   container a worker should fill in is marked "area": true and given "paths" that claim its files.
   Small containers can stay as they are. The skeleton must place every file (0 unplaced).
2. split: builds the skeleton and lists each area's files; writes <work>/areas.json and <work>/AREA.md.
3. One worker per area writes <work>/<area>.json:
     {"children": [<groups>], "notes": {"<file>": "..."}, "links": [...], "labels": [...]}
   and runs check <area> until it prints OK.
4. merge: puts every area's groups into the skeleton, builds the whole model and checks it again
   (two areas' globs can fight over a file only when both are in), then writes the model.

Usage:
  python atlas_areas.py split --atlas <atlas clone> --skeleton <repo>/.atlas/skeleton.json --work <dir>
  python atlas_areas.py check --atlas <atlas clone> --skeleton <...> --work <dir> <area>
  python atlas_areas.py merge --atlas <atlas clone> --skeleton <...> --work <dir> --out <repo>/.atlas/model.json

A check fails when: an area file is unplaced or lands outside its area, a file from elsewhere lands in
it, a group owns no files, an id is used twice, a name is over 3 words or a summary over 10, or an area
file still has no summary (no opening comment and no note).
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shlex
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent


def walk(node: dict, parents: tuple = ()):
    yield node, parents
    for child in node.get("children", []):
        yield from walk(child, parents + (node,))


def areas_of(model: dict) -> dict[str, dict]:
    return {n["id"]: n for n, _ in walk(model["root"]) if n.get("area")}


def build(atlas: pathlib.Path, model: dict, repo: pathlib.Path, folder: pathlib.Path) -> tuple[dict, dict]:
    """Build a model into <folder>; return (file -> owning box, lists from the build's report)."""
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    model = dict(model, repo=str(repo))
    (folder / "model.json").write_text(json.dumps(model, indent=1))
    command = ["node", str(atlas / "skills/atlas/build.mjs"), str(folder / "model.json"), "--no-history", "--no-source",
               "--summary", "--out", str(folder / "atlas.html")]
    run = subprocess.run(command, capture_output=True, text=True)
    if run.returncode:
        sys.exit(f"the Atlas build failed:\n{run.stderr or run.stdout}")
    lists, current = {"unplaced": [], "no summary": [], "warnings": [], "connections": []}, None
    for line in run.stdout.split("\n"):
        if line.startswith("  ") and current:
            lists[current].append(line.strip())
        else:
            current = next((k for k in lists if line.startswith(k)), None)
    return json.loads((folder / "index.json").read_text()), lists


def area_owner(model: dict) -> dict[str, str]:
    """Every box id -> the area it sits in (or itself, for boxes outside any area)."""
    owner = {}
    for node, parents in walk(model["root"]):
        area = next((p["id"] for p in parents + (node,) if p.get("area")), node["id"])
        owner[node["id"]] = area
    return owner


def words(text: str) -> int:
    return len(str(text).split())


def load_part(work: pathlib.Path, area: str) -> dict:
    path = work / f"{area}.json"
    if not path.exists():
        sys.exit(f"{path} does not exist")
    part = json.loads(path.read_text())
    if not isinstance(part.get("children"), list) or not part["children"]:
        sys.exit(f"{path.name}: needs a non-empty 'children' list of groups")
    return part


def merged(skeleton: dict, parts: dict[str, dict]) -> dict:
    model = copy.deepcopy(skeleton)
    for node, _ in walk(model["root"]):
        if node["id"] in parts:
            node.pop("paths", None)
            node["children"] = copy.deepcopy(parts[node["id"]]["children"])
    for part in parts.values():
        model["notes"] = {**model.get("notes", {}), **part.get("notes", {})}
        model["links"] = model.get("links", []) + part.get("links", [])
        model["labels"] = model.get("labels", []) + part.get("labels", [])
    return model


def problems_for(skeleton: dict, parts: dict[str, dict], index_before: dict, index_after: dict, lists: dict, model: dict) -> list[str]:
    found = []
    skeleton_ids = {n["id"] for n, _ in walk(skeleton["root"])}
    seen: dict[str, str] = {}
    for area, part in parts.items():
        area_files = {f for f, box in index_before.items() if box == area}
        for node, _ in walk({"id": area, "children": part["children"]}):
            if node["id"] == area:
                continue
            if node["id"] in skeleton_ids or node["id"] in seen:
                found.append(f"{area}: id {node['id']!r} is already used{' in ' + seen[node['id']] if node['id'] in seen else ''}")
            seen[node["id"]] = area
            if not node.get("name") or words(node["name"]) > 3:
                found.append(f"{area}: {node['id']}: name is 1 to 3 words, got {node.get('name')!r}")
            if not node.get("summary") or words(node["summary"]) > 10:
                found.append(f"{area}: {node['id']}: summary is 10 words or fewer, got {node.get('summary')!r}")
            if node.get("paths") and node.get("children"):
                found.append(f"{area}: {node['id']}: a group either owns files (paths) or holds groups (children), not both")
        for key in part.get("notes", {}):
            if not any(f == key or f.endswith("/" + key) for f in area_files):
                found.append(f"{area}: note for {key!r}, which isn't one of this area's files")
            elif words(part["notes"][key]) > 10:
                found.append(f"{area}: the note for {key} is over 10 words")
    owner = area_owner(model)
    for file, box in index_before.items():
        before = box if box in parts else None
        after = owner.get(index_after.get(file, ""), None)
        if before and file not in index_after:
            found.append(f"{before}: {file} is unplaced")
        elif before and after != before:
            found.append(f"{before}: {file} now lands in {index_after[file]} (area {after}), outside this area")
        elif not before and after in parts:
            found.append(f"{after}: takes {file} from {box}; narrow the glob in {index_after[file]}")
    used = set(index_after.values())
    for node, _ in walk(model["root"]):
        if owner.get(node["id"]) in parts and node.get("paths") and node["id"] not in used:
            found.append(f"{owner[node['id']]}: {node['id']} owns no files")
    for file in lists["no summary"]:
        area = owner.get(index_after.get(file, ""))
        if area in parts:
            found.append(f"{area}: {file} has no summary (no opening comment): add a note")
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["split", "check", "merge"])
    ap.add_argument("area", nargs="?")
    ap.add_argument("--atlas", required=True, type=pathlib.Path, help="the Atlas clone (the folder holding skills/atlas)")
    ap.add_argument("--skeleton", required=True, type=pathlib.Path)
    ap.add_argument("--work", required=True, type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path, help="merge: where the whole model goes")
    args = ap.parse_args()
    atlas, work, skeleton_path = args.atlas.resolve(), args.work.resolve(), args.skeleton.resolve()
    skeleton = json.loads(skeleton_path.read_text())
    repo = (skeleton_path.parent / skeleton.get("repo", "..")).resolve()
    areas = areas_of(skeleton)
    if not areas:
        sys.exit('the skeleton marks no container "area": true')
    for area, node in areas.items():
        if not node.get("paths") or node.get("children"):
            sys.exit(f"area {area}: give it 'paths' that claim its files, and no children (its worker writes those)")
    work.mkdir(parents=True, exist_ok=True)
    index_before, lists = build(atlas, skeleton, repo, work / ".build" / "skeleton")
    if lists["unplaced"]:
        sys.exit(f"the skeleton leaves {len(lists['unplaced'])} files unplaced; claim them first: {lists['unplaced'][:10]}")

    if args.action == "split":
        table = {}
        for area, node in areas.items():
            files = sorted(f for f, box in index_before.items() if box == area)
            table[area] = {"name": node["name"], "summary": node.get("summary", ""), "files": files,
                           "no summary yet": [f for f in lists["no summary"] if f in files]}
        outline = "\n".join(f"{'  ' * len(parents)}- `{n['id']}` {n.get('name', '')}: {n.get('summary', '')}"
                            + ("  **(an area)**" if n.get("area") else "") for n, parents in walk(skeleton["root"]) if parents)
        (work / "areas.json").write_text(json.dumps(table, indent=1))
        check = shlex.join([sys.executable, str(HERE / "atlas_areas.py"), "check", "--atlas", str(atlas),
                            "--skeleton", str(skeleton_path), "--work", str(work)])
        text = (HERE.parent / "templates/AREA.md").read_text()
        for key, value in {"{NAME}": skeleton.get("name", repo.name), "{REPO}": str(repo), "{WORK}": str(work),
                           "{OUTLINE}": outline, "{CHECK}": check, "{ATLAS_SKILL}": str(atlas / "skills/atlas/SKILL.md")}.items():
            text = text.replace(key, value)
        (work / "AREA.md").write_text(text)
        print(f"{len(areas)} areas -> {work / 'areas.json'}, brief {work / 'AREA.md'}")
        for area, row in table.items():
            print(f"  {area}: {len(row['files'])} files, {len(row['no summary yet'])} without a summary")
        return

    names = [args.area] if args.action == "check" else list(areas)
    if args.action == "check" and args.area not in areas:
        sys.exit(f"no area {args.area!r}; areas: {sorted(areas)}")
    parts = {area: load_part(work, area) for area in names}
    model = merged(skeleton, parts)
    index_after, after_lists = build(atlas, model, repo, work / ".build" / ("all" if args.action == "merge" else args.area))
    found = problems_for(skeleton, parts, index_before, index_after, after_lists, model)
    for problem in found:
        print("  -", problem)
    if found:
        sys.exit(f"{len(found)} problems")
    if args.action == "check":
        owner = area_owner(model)
        mine = [c for c in after_lists["connections"] if any(owner.get(side.strip()) == args.area for side in c.rsplit(" ", 1)[0].split(" -> "))]
        print(f"connections of {args.area}'s groups, strongest first:\n  " + "\n  ".join(mine[:25]) if mine else f"{args.area}'s groups connect to nothing")
        print(f"{args.area}: OK")
        return
    for node, _ in walk(model["root"]):
        node.pop("area", None)
    out = args.out or skeleton_path.parent / "model.json"
    out.write_text(json.dumps(model, indent=1))
    print(f"merged {len(parts)} areas: {len(index_after)} files placed, 0 unplaced -> {out}")


if __name__ == "__main__":
    main()
